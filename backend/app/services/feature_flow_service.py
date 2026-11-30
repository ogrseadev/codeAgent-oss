"""功能流程切片服务（路线4：确定性切片 + LLM 叙事）

从一句功能描述还原功能内部架构流程：
1. 锚点匹配：功能描述 -> API 入口（字符二元组 + 词级命中，无向量依赖）
2. 前向切片：入口沿调用图 BFS，业务调用优先，按源码顺序裁剪扇出，预算受限
3. 跳级标注：切片节点分层（controller/service/data/infra/other）
4. 数据流标注：每跳从被调方签名提取流转实体
5. 模块交互：切片节点归并到目录模块，产出模块级交互序列
6. LLM 叙事：结构化输出功能标题/阶段划分/数据流/模块交互说明（失败降级纯切片）
"""
import json
import re
from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logger import get_logger
from app.models import (
    ApiEndpoint, CallEdge, FeatureFlow, Repo, Symbol,
)
from app.services.architecture_service import (
    _classify_layer, _extract_entities, _module_dir,
)
from app.services.llm_service import LLMService
from app.services.chain_service import ChainService
from app.services.repo_service import RepoService

logger = get_logger("feature_flow_service")

# 切片预算
MAX_SLICE_NODES = 80      # 切片总节点数上限
MAX_SLICE_DEPTH = 8       # BFS 最大深度
MAX_FANOUT = 6            # 每节点保留的下游边上限（按调用类型与源码顺序裁剪）
# 切片噪声边：getter/setter 等 DTO 访问器不进入切片（纯数据读写，非流程步骤）
NOISE_CALL_TYPES = {"accessor"}
# 低优先级边：构造器/静态工具调用排在扇出裁剪末尾
LOW_PRIORITY_CALL_TYPES = {"constructor", "static"}
MAX_LIST_FLOWS = 50       # 历史流程列表上限
# 锚点匹配最低得分（中文短查询单个二元组命中约 0.14，阈值需低于该值；
# 误报风险由 Top-K 排序控制，锚点得分会透传前端展示）
MIN_ANCHOR_SCORE = 0.10

_TOKEN_SPLIT = re.compile(r'[^0-9A-Za-z一-鿿]+')
_CJK_RE = re.compile(r'[一-鿿]')
# 测试文件路径模式（切片只关注生产代码流程）
_TEST_PATH_RE = re.compile(
    r'(^|/)(tests?|__tests__|spec)(/|$)|(^|/)test_[^/]+\.py$|[^/]+_test\.(py|go)$|[^/]+Tests?\.java$',
    re.IGNORECASE,
)


def _cjk_bigrams(text: str | None) -> set[str]:
    """文本 -> 含 CJK 字符的二元组集合（纯拉丁二元组如 er/or 噪声大，不计入）"""
    text = re.sub(r'\s+', '', (text or '').lower())
    return {
        text[i:i + 2] for i in range(len(text) - 1)
        if _CJK_RE.search(text[i:i + 2])
    }


def _anchor_score(query: str, candidate: str | None) -> float:
    """锚点匹配得分：CJK 二元组覆盖率 与 拉丁词级命中率 两通道取最大值

    - 中文功能描述（"下单支付流程"）：靠 CJK 二元组覆盖候选文本
    - 英文/混合查询（"OrderService 创建逻辑"）：靠拉丁词子串命中（兼容驼峰）
    """
    qb = _cjk_bigrams(query)
    cb = _cjk_bigrams(candidate)
    cjk_score = len(qb & cb) / len(qb) if qb else 0.0
    words = [
        w for w in _TOKEN_SPLIT.split(query.lower())
        if len(w) >= 2 and not _CJK_RE.search(w)
    ]
    cand_l = (candidate or '').lower()
    word_score = sum(1 for w in words if w in cand_l) / len(words) if words else 0.0
    return max(cjk_score, word_score)


class FeatureFlowService:
    """功能流程切片服务"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.llm = LLMService()
        self.repo_service = RepoService(db)

    # ===== 对外入口 =====

    async def analyze(self, repo_ids: list[int], query: str, anchor_limit: int = 3) -> dict:
        """发起功能流程切片分析。

        返回:
          {"status": "parsing", "pending_repos": [...]}  存在未解析仓库，已触发解析
          {"status": "done", "flowId": ..., "anchors": ..., "slice": ..., "narrative": ...}
        """
        repo_ids = sorted(set(repo_ids))
        query = (query or "").strip()
        if not repo_ids:
            raise ValueError("请至少选择一个仓库")
        if not query:
            raise ValueError("请输入功能描述")

        repos, pending = [], []
        for rid in repo_ids:
            repo = await self.db.get(Repo, rid)
            if not repo:
                raise ValueError(f"仓库不存在: {rid}")
            repos.append(repo)
            if repo.status != "completed":
                pending.append(repo)
        if pending:
            for repo in pending:
                logger.info(f"仓库未就绪，自动触发解析, repo_id={repo.id}, status={repo.status}")
                await self.repo_service.trigger_parse(repo.id)
            return {
                "status": "parsing",
                "pending_repos": [
                    {"id": r.id, "name": r.name, "status": r.status,
                     "progress": r.progress or 0, "error_message": r.error_message}
                    for r in pending
                ],
            }

        # ---- 1~5. 锚点匹配 + 前向切片 + 标注聚合（确定性部分）----
        built = await self.build_slice(repo_ids, query, anchor_limit, repos=repos)
        anchors, result_slice = built["anchors"], built["slice"]

        # ---- 6. LLM 结构化叙事 ----
        context = self._narrative_context(
            query, anchors, result_slice["nodes"], result_slice["edges"], result_slice["modules"],
        )
        narrative = await self.llm.generate_feature_flow_narrative(context)
        title = narrative.get("title") or query

        # ---- 持久化（同一 query 版本递增）----
        flow_id = await self._persist(repo_ids, query, title, anchors, result_slice, narrative)

        logger.info(
            f"功能流程切片完成, repo_ids={repo_ids}, query={query[:30]}, "
            f"锚点={len(anchors)}, 切片节点={len(result_slice['nodes'])}, 边={len(result_slice['edges'])}"
        )
        return {
            "status": "done",
            "flowId": flow_id,
            "query": query,
            "title": title,
            "anchors": anchors,
            "slice": result_slice,
            "narrative": narrative,
        }

    async def list_flows(self, repo_ids: list[int]) -> list[dict]:
        """查询某仓库组合下的历史流程列表（不含大 JSON 字段）"""
        key = ",".join(str(r) for r in sorted(set(repo_ids)))
        rows = (await self.db.execute(
            select(FeatureFlow)
            .where(FeatureFlow.repo_ids == key)
            .order_by(FeatureFlow.created_at.desc())
            .limit(MAX_LIST_FLOWS)
        )).scalars().all()
        return [
            {
                "id": r.id, "query": r.query, "title": r.title or r.query,
                "version": r.version,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]

    async def get_flow(self, flow_id: int) -> dict | None:
        """查询单个流程的完整内容"""
        row = await self.db.get(FeatureFlow, flow_id)
        if not row:
            return None
        return {
            "status": "done",
            "flowId": row.id,
            "query": row.query,
            "title": row.title or row.query,
            "version": row.version,
            "anchors": json.loads(row.anchors_json),
            "slice": json.loads(row.slice_json),
            "narrative": json.loads(row.narrative_json) if row.narrative_json else {},
        }

    async def delete_flow(self, flow_id: int) -> bool:
        row = await self.db.get(FeatureFlow, flow_id)
        if not row:
            return False
        await self.db.delete(row)
        await self.db.commit()
        return True

    async def build_slice(
        self, repo_ids: list[int], query: str, anchor_limit: int = 3, repos: list | None = None,
    ) -> dict:
        """构建功能流程切片（确定性部分：无 LLM、无持久化）。

        供 analyze() 与路线3实时探索 Agent（作为工具）共用。
        返回 {"anchors": [...], "slice": {nodes, edges, modules, moduleEdges}}
        """
        repo_ids = sorted(set(repo_ids))
        if repos is None:
            repos = []
            for rid in repo_ids:
                repo = await self.db.get(Repo, rid)
                if repo:
                    repos.append(repo)

        symbols = (await self.db.execute(
            select(Symbol.id, Symbol.repo_id, Symbol.name, Symbol.kind, Symbol.file_path, Symbol.start_line,
                   Symbol.language, Symbol.annotations, Symbol.framework_tags, Symbol.description,
                   Symbol.signature, Symbol.parent_name, Symbol.implements_list).where(Symbol.repo_id.in_(repo_ids))
        )).all()
        if not symbols:
            raise ValueError("所选仓库暂无解析数据")
        endpoints = (await self.db.execute(
            select(ApiEndpoint).where(ApiEndpoint.repo_id.in_(repo_ids))
        )).scalars().all()

        sym_map = {s.id: s for s in symbols}
        repo_name_map = {r.id: r.name for r in repos}

        # 1. 锚点匹配（API / 消息消费 / 定时任务 / 符号兜底）
        anchors = self._match_anchors(query, endpoints, symbols, sym_map, repo_name_map, anchor_limit)
        if not anchors:
            raise ValueError(
                "未能从功能描述匹配到任何入口（API/消息消费/定时任务/符号），请换个更具体的描述"
            )

        # 2. 前向切片（按层查询的预算 BFS）
        # 锚点实现解析：接口方法（Dubbo RPC 等）下钻到实现类同名方法，否则切片在接口处断裂
        anchor_symbol_ids = list(dict.fromkeys(a["symbolId"] for a in anchors if a["symbolId"] in sym_map))
        chain_service = ChainService(self.db)
        for sid in anchor_symbol_ids.copy():
            implementations = await chain_service._resolve_interface_impls(sym_map[sid])
            anchor_symbol_ids.extend(s.id for s in implementations if s.id not in anchor_symbol_ids)
        slice_nodes, slice_edges = await self._forward_slice(
            anchor_symbol_ids, sym_map, repo_ids,
        )

        # 3~5. 分层/实体标注 + 模块归并 + 模块交互
        nodes, edges, modules, module_edges = self._annotate_and_aggregate(
            slice_nodes, slice_edges, sym_map, repo_name_map,
            anchor_symbol_ids=set(anchor_symbol_ids),
        )
        return {
            "anchors": anchors,
            "slice": {
                "analysisIds": {str(r.id): r.analysis_id for r in repos},
                "nodes": nodes, "edges": edges,
                "modules": modules, "moduleEdges": module_edges,
            },
        }

    @staticmethod
    def slice_to_text(anchors: list[dict], result_slice: dict, max_steps: int = 40) -> str:
        """切片结果压缩为文本（供路线3探索 Agent 作为工具结果消费）"""
        nodes = result_slice["nodes"]
        edges = result_slice["edges"]
        mod_name = {m["key"]: m["name"] for m in result_slice["modules"]}
        node_by_id = {n["id"]: n for n in nodes}
        type_labels = {"api": "API", "consumer": "消息消费", "scheduled": "定时任务", "symbol": "符号"}

        def _nm(n: dict) -> str:
            return f"{n['parentName'] + '#' if n['parentName'] else ''}{n['name']}"

        lines = ["功能入口:"]
        for a in anchors:
            label = type_labels.get(a["anchorType"], a["anchorType"])
            target = f"{a.get('httpMethod') or ''} {a['routePath']}" if a.get("routePath") else (a.get("name") or "")
            lines.append(f"- [{label}] {target.strip()} ({a.get('className') or ''}, {a.get('repoName') or ''})")

        lines.append("执行步骤（按 BFS 顺序）:")
        order_rank = {n["id"]: n["order"] for n in nodes}
        for e in sorted(edges, key=lambda x: order_rank.get(x["source"], 999))[:max_steps]:
            src, tgt = node_by_id.get(e["source"]), node_by_id.get(e["target"])
            if not src or not tgt:
                continue
            ents = f" 实体:{','.join(e['entities'])}" if e["entities"] else ""
            lines.append(
                f"- {_nm(src)} -> {_nm(tgt)} "
                f"[{tgt['layer']}/{mod_name.get(tgt['moduleKey'], '?')}/{e['callType']}{ents}] "
                f"({tgt['filePath']}:{tgt['startLine']})"
            )

        if result_slice["moduleEdges"]:
            lines.append("模块交互:")
            for me in result_slice["moduleEdges"][:10]:
                lines.append(
                    f"- {mod_name.get(me['source'], me['source'])} -> "
                    f"{mod_name.get(me['target'], me['target'])} ({me['count']}次调用)"
                )
        return "\n".join(lines)

    # ===== 1. 锚点匹配 =====

    # 消息消费 / 定时任务入口的注解与框架标签特征（小写匹配）
    _EVENT_HINTS = (
        "kafkalistener", "rabbitlistener", "rocketmqmessagelistener",
        "jmslistener", "streamlistener", "scheduled", "xxljob",
    )
    _SCHEDULED_HINTS = ("scheduled", "xxljob")

    def _match_anchors(
        self, query: str, endpoints, symbols, sym_map: dict, repo_name_map: dict, limit: int,
    ) -> list[dict]:
        """功能描述 -> 入口锚点（API + 消息消费/定时任务 + 符号兜底）"""
        anchors: list[dict] = []
        seen_symbols: set[int] = set()

        # API 入口（二元组覆盖率 + 词级命中）
        scored = []
        for ep in endpoints:
            sym = sym_map.get(ep.symbol_id)
            candidate = " ".join(filter(None, [
                ep.route_path, ep.class_name, ep.description,
                sym and sym.name, sym and sym.parent_name, sym and sym.description,
            ]))
            score = _anchor_score(query, candidate)
            if score >= MIN_ANCHOR_SCORE:
                scored.append((score, ep, sym))
        scored.sort(key=lambda x: -x[0])
        for score, ep, sym in scored[:limit]:
            anchors.append({
                "anchorType": "api",
                "endpointId": ep.id,
                "symbolId": ep.symbol_id,
                "name": sym.name if sym else ep.class_name,
                "httpMethod": ep.http_method,
                "routePath": ep.route_path,
                "className": ep.class_name or (sym.parent_name if sym else None),
                "description": ep.description or (sym.description if sym else None),
                "repoName": repo_name_map.get(ep.repo_id, ""),
                "score": round(score, 3),
            })
            seen_symbols.add(ep.symbol_id)

        # 消息消费 / 定时任务入口（补足剩余名额）
        remaining = limit - len(anchors)
        if remaining > 0:
            anchors.extend(self._match_event_anchors(query, symbols, repo_name_map, seen_symbols, remaining))

        # 兜底：无任何入口命中时按符号名/描述直接匹配（适用于工具类功能）
        if not anchors:
            anchors.extend(self._match_symbol_fallback(query, symbols, repo_name_map, 2))
        return anchors

    def _match_event_anchors(
        self, query: str, symbols, repo_name_map: dict, exclude: set[int], limit: int,
    ) -> list[dict]:
        """消息消费（Kafka/Rabbit/RocketMQ）与定时任务（@Scheduled/XxlJob）入口锚点"""
        scored = []
        for sym in symbols:
            if sym.id in exclude:
                continue
            anns = (sym.annotations or "").lower()
            tags = (sym.framework_tags or "").lower()
            haystack = f"{anns} {tags}"
            if not any(h in haystack for h in self._EVENT_HINTS):
                continue
            anchor_type = (
                "scheduled" if any(h in haystack for h in self._SCHEDULED_HINTS) else "consumer"
            )
            candidate = " ".join(filter(None, [
                sym.name, sym.parent_name, sym.description, sym.signature, sym.annotations,
            ]))
            score = _anchor_score(query, candidate)
            if score >= MIN_ANCHOR_SCORE:
                scored.append((score, sym, anchor_type))
        scored.sort(key=lambda x: -x[0])
        return [
            {
                "anchorType": atype,
                "endpointId": None,
                "symbolId": sym.id,
                "name": sym.name,
                "httpMethod": None,
                "routePath": None,
                "className": sym.parent_name,
                "description": sym.description,
                "repoName": repo_name_map.get(sym.repo_id, ""),
                "score": round(score, 3),
            }
            for score, sym, atype in scored[:limit]
        ]

    @staticmethod
    def _match_symbol_fallback(
        query: str, symbols, repo_name_map: dict, limit: int,
    ) -> list[dict]:
        """符号兜底锚点：无入口命中时按符号名/描述直接匹配"""
        words = [w for w in _TOKEN_SPLIT.split(query.lower()) if len(w) >= 2]
        if not words:
            return []
        scored = []
        for sym in symbols:
            if sym.kind not in ("method", "function", "class"):
                continue
            candidate = " ".join(filter(None, [sym.name, sym.parent_name, sym.description]))
            if not any(w in candidate.lower() for w in words):
                continue
            score = _anchor_score(query, candidate)
            if score >= MIN_ANCHOR_SCORE:
                scored.append((score, sym))
        scored.sort(key=lambda x: -x[0])
        return [
            {
                "anchorType": "symbol",
                "endpointId": None,
                "symbolId": sym.id,
                "name": sym.name,
                "httpMethod": None,
                "routePath": None,
                "className": sym.parent_name,
                "description": sym.description,
                "repoName": repo_name_map.get(sym.repo_id, ""),
                "score": round(score, 3),
            }
            for score, sym in scored[:limit]
        ]

    # ===== 2. 前向切片 =====

    async def _forward_slice(self, anchor_ids, symbols, repo_ids):
        visited = dict.fromkeys(anchor_ids[:MAX_SLICE_NODES])
        frontier = list(visited)
        edges = []
        for _ in range(MAX_SLICE_DEPTH):
            if not frontier:
                break
            rows = await self.db.execute(select(CallEdge.caller_id, CallEdge.callee_id, CallEdge.call_type)
                .where(CallEdge.repo_id.in_(repo_ids), CallEdge.caller_id.in_(frontier))
                .order_by(CallEdge.caller_id, CallEdge.call_site_line, CallEdge.id))
            grouped = defaultdict(dict)
            for caller, target, kind in rows:
                sym = symbols.get(target)
                if sym and kind not in NOISE_CALL_TYPES and not _TEST_PATH_RE.search(sym.file_path or ""):
                    grouped[caller].setdefault(target, kind or "direct")
            following = []
            for caller in frontier:
                ranked = sorted(grouped[caller].items(), key=lambda item: item[1] in LOW_PRIORITY_CALL_TYPES)
                for target, kind in ranked[:MAX_FANOUT]:
                    if target not in visited:
                        if len(visited) >= MAX_SLICE_NODES:
                            continue
                        visited[target] = None
                        following.append(target)
                    edges.append((caller, target, kind))
            frontier = following
        return list(visited), edges

    # ===== 3~5. 标注与模块聚合 =====

    @staticmethod
    def _annotate_and_aggregate(
        slice_order: list[int], slice_edges: list[tuple[int, int, str]],
        sym_map: dict, repo_name_map: dict, anchor_symbol_ids: set,
    ) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
        """切片节点分层/实体标注，归并目录模块，产出模块级交互边"""
        node_module: dict[int, str] = {}
        modules_acc: dict[str, dict] = {}
        nodes = []

        for idx, sid in enumerate(slice_order):
            sym = sym_map.get(sid)
            if not sym:
                continue
            layer = _classify_layer(sym)
            mod_dir = _module_dir(sym.file_path, sym.language) or "根目录"
            mod_key = f"m{sym.repo_id}_{mod_dir}"
            node_module[sid] = mod_key

            mod = modules_acc.get(mod_key)
            if not mod:
                # 显示名：多模块构建工程（award-center-activity-app/com/award）取构建模块名，
                # 否则取末段（com/award -> award）
                dir_parts = mod_dir.split("/")
                mod_name = dir_parts[0] if len(dir_parts) >= 2 and "-" in dir_parts[0] else dir_parts[-1]
                mod = modules_acc[mod_key] = {
                    "key": mod_key,
                    "name": mod_name,
                    "dir": mod_dir,
                    "repoId": sym.repo_id,
                    "repoName": repo_name_map.get(sym.repo_id, ""),
                    "symbolCount": 0,
                    "firstOrder": idx,
                }
            mod["symbolCount"] += 1

            nodes.append({
                "id": sid,
                "name": sym.name,
                "parentName": sym.parent_name,
                "kind": sym.kind,
                "layer": layer,
                "moduleKey": mod_key,
                "repoId": sym.repo_id,
                "repoName": repo_name_map.get(sym.repo_id, ""),
                "filePath": sym.file_path,
                "startLine": sym.start_line,
                "entities": _extract_entities(sym.signature),
                "description": (sym.description or "")[:120] or None,
                "isAnchor": sid in anchor_symbol_ids,
                "order": idx,
            })

        # 切片边（只保留两端都在切片内的）
        in_slice = {n["id"] for n in nodes}
        edges = []
        seen_edge: set[tuple] = set()
        for caller, callee, ctype in slice_edges:
            if caller not in in_slice or callee not in in_slice:
                continue
            if (caller, callee) in seen_edge:
                continue
            seen_edge.add((caller, callee))
            target_sym = sym_map.get(callee)
            edges.append({
                "source": caller,
                "target": callee,
                "callType": ctype,
                "entities": _extract_entities(target_sym.signature if target_sym else None),
            })

        # 模块级交互（切片内跨模块边聚合）
        mod_edge_counter: dict[tuple, int] = defaultdict(int)
        mod_edge_entities: dict[tuple, set] = defaultdict(set)
        for e in edges:
            src_mod, dst_mod = node_module.get(e["source"]), node_module.get(e["target"])
            if src_mod and dst_mod and src_mod != dst_mod:
                mod_edge_counter[(src_mod, dst_mod)] += 1
                mod_edge_entities[(src_mod, dst_mod)].update(e["entities"])
        module_edges = [
            {
                "source": s, "target": t, "count": c,
                "entities": sorted(mod_edge_entities[(s, t)])[:3],
            }
            for (s, t), c in sorted(mod_edge_counter.items(), key=lambda kv: -kv[1])
        ]

        modules = sorted(modules_acc.values(), key=lambda m: m["firstOrder"])
        for m in modules:
            m.pop("firstOrder", None)
        return nodes, edges, modules, module_edges

    # ===== 6. 叙事上下文 =====

    @staticmethod
    def _narrative_context(query, anchors, nodes, edges, modules) -> str:
        name_of = {n["id"]: f"{n['parentName'] + '#' if n['parentName'] else ''}{n['name']}" for n in nodes}
        mod_name = {m["key"]: m["name"] for m in modules}
        type_labels = {"api": "API", "consumer": "消息消费", "scheduled": "定时任务", "symbol": "符号"}
        lines = [f"功能描述: {query}", "入口锚点:"]
        for a in anchors:
            label = type_labels.get(a.get("anchorType") or "api", "API")
            target = f"{a.get('httpMethod') or ''} {a['routePath']}" if a.get("routePath") else (a.get("name") or "")
            lines.append(f"- [{label}] {target.strip()} ({a['className'] or ''}, {a['repoName']})")
        lines.append("涉及模块:")
        for m in modules:
            lines.append(f"- {m['name']}（目录 {m['dir']}，{m['symbolCount']} 个节点）")
        lines.append("调用流程（按执行顺序，格式: 调用方 -> 被调方 [层/模块/实体/调用类型]）:")
        order_rank = {n["id"]: n["order"] for n in nodes}
        node_by_id = {n["id"]: n for n in nodes}
        for e in sorted(edges, key=lambda x: order_rank.get(x["source"], 999))[:60]:
            tgt = node_by_id.get(e["target"], {})
            ents = f"/实体:{','.join(e['entities'])}" if e["entities"] else ""
            lines.append(
                f"- {name_of.get(e['source'])} -> {name_of.get(e['target'])} "
                f"[{tgt.get('layer', '?')}/{mod_name.get(tgt.get('moduleKey'), '?')}{ents}/{e['callType']}]"
            )
        return "\n".join(lines)

    # ===== 持久化 =====

    async def _persist(self, repo_ids, query, title, anchors, result_slice, narrative) -> int:
        key = ",".join(str(r) for r in repo_ids)
        latest = (await self.db.execute(
            select(FeatureFlow)
            .where(FeatureFlow.repo_ids == key, FeatureFlow.query == query)
            .order_by(FeatureFlow.version.desc())
            .limit(1)
        )).scalar_one_or_none()
        version = (latest.version + 1) if latest else 1
        row = FeatureFlow(
            repo_ids=key,
            query=query,
            title=title,
            anchors_json=json.dumps(anchors, ensure_ascii=False),
            slice_json=json.dumps(result_slice, ensure_ascii=False),
            narrative_json=json.dumps(narrative, ensure_ascii=False) if narrative else None,
            version=version,
        )
        self.db.add(row)
        await self.db.commit()
        await self.db.refresh(row)
        logger.info(f"功能流程已持久化, flow_id={row.id}, version={version}")
        return row.id
