"""仓库架构分析服务

整体分析一个或多个仓库，生成：
1. 领域架构图（模块划分 + 模块内分层 + 模块间/跨仓库依赖 + 架构度量）
2. 数据流向图（入口 → 处理层 → 存储/中间件/跨仓库出口）

模块划分（ARCH_CLUSTER_MODE）：
- graph：目录聚类作先验，再用 Louvain 社区发现按真实调用关系合并目录模块，
  模块边界反映依赖结构而非包约定；异常/无边时自动回退 dir
- dir：仅按目录聚类（旧行为）

确定性聚合为主，LLM 仅用于模块业务命名与整体摘要。
"""
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

import networkx as nx
from networkx.algorithms.community import louvain_communities
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logger import get_logger
from app.models import (
    ApiEndpoint, ArchitectureAnalysis, CallEdge, CrossRepoCallSite, Repo, Symbol,
)
from app.services.llm_service import LLMService
from app.services.repo_service import RepoService

logger = get_logger("architecture_service")

# 模块数上限，超出时按符号数升序合并最小模块
MAX_MODULES = 30
# 碎目录并入「其他」的阈值
MIN_MODULE_SYMBOLS = 3
# 数据流向 BFS 最大深度
MAX_FLOW_DEPTH = 6
# 图聚类输出超上限时的降分辨率重试次数（resolution 减半，社区更大更少）
CLUSTER_RETRY_TIMES = 2

# 方法签名中的类型词（排除基本类型与集合）
_PRIMITIVE_TYPES = {
    "void", "int", "long", "float", "double", "boolean", "string", "object",
    "integer", "char", "byte", "short", "list", "map", "set", "response",
    "result", "pair", "optional",
}
_ENTITY_PATTERN = re.compile(r'\b([A-Z][A-Za-z0-9]{1,30})\b')


# ===== 路径归一化与匹配 =====

def _path_segments(path: str | None) -> list[str]:
    """URL/路由路径 -> 有序段列表（去 query、去空、去参数括号）"""
    if not path:
        return []
    path = path.split("?")[0].strip().strip("/")
    return [seg for seg in path.split("/") if seg]


def _is_param_segment(seg: str) -> bool:
    return seg.startswith("{") or seg.startswith("<") or seg.startswith(":")


def _paths_match(a: str | None, b: str | None) -> bool:
    """路径模糊匹配：参数段（{id}/:id/<id>）与任意非空段匹配"""
    sa, sb = _path_segments(a), _path_segments(b)
    if not sa or not sb:
        return False
    if len(sa) != len(sb):
        return False
    for x, y in zip(sa, sb):
        if _is_param_segment(x) or _is_param_segment(y):
            continue
        if x.lower() != y.lower():
            return False
    return True


def _service_matches_repo(service: str | None, repo_name: str) -> bool:
    """Feign 服务名与仓库名模糊匹配（去符号后互相包含）"""
    if not service:
        return False

    def norm(s: str) -> str:
        return re.sub(r'[^a-z0-9]', '', s.lower())

    s, r = norm(service), norm(repo_name)
    if len(s) < 3 or len(r) < 3:
        return s == r
    return s in r or r in s


def _module_dir(file_path: str, language: str | None) -> str | None:
    """从符号文件路径提取模块目录

    - Java 单模块工程：取包路径前 2 级（如 com/award）
    - Java 多模块构建工程（Maven/Gradle 子模块，src/main/java 不在根目录）：
      取「子模块名/包前 2 级」。子模块边界（如 award-center-activity-app）是
      天然的领域边界，仅按包前 2 级会把整个 monorepo 抹平成一个模块
    - 其他语言：取根下前 2 级目录
    """
    parts = [p for p in (file_path or "").replace("\\", "/").split("/") if p]
    if len(parts) <= 1:
        return None  # 根目录文件
    dirs = parts[:-1]
    if language == "java":
        # 定位 src/main/java
        for i in range(len(dirs) - 2):
            if dirs[i:i + 3] == ["src", "main", "java"]:
                pkg = [d for d in dirs[i + 3:] if d]
                pkg_prefix = "/".join(pkg[:2]) if pkg else None
                if i > 0:
                    build_module = dirs[i - 1]
                    return f"{build_module}/{pkg_prefix}" if pkg_prefix else build_module
                return pkg_prefix or "/".join(dirs[:2])
    return "/".join(dirs[:2])


def _classify_layer(sym: Symbol) -> str:
    """符号归入模块内技术分层

    方法符号的 name 是方法名，分层特征主要在父类名上（如 ActivityAppService#seckill），
    因此类名后缀同时检查 parent_name；路径特征覆盖 DDD 目录约定（domain/service 等）。
    """
    tags = (getattr(sym, "framework_tags", None) or "").lower()
    anns = getattr(sym, "annotations", None) or ""
    name = getattr(sym, "name", None) or ""
    cls = getattr(sym, "parent_name", None) or ""
    path = (getattr(sym, "file_path", None) or "").lower().replace("\\", "/")
    if "controller" in tags or "@RestController" in anns or "@Controller" in anns or "/controller/" in path:
        return "controller"
    if ("mapper" in tags or "mybatis" in tags
            or name.endswith(("Mapper", "Repository", "Repo", "Dao", "RepositoryImpl"))
            or cls.endswith(("Mapper", "Repository", "Repo", "Dao", "RepositoryImpl"))):
        return "data"
    if ("service" in tags or "@Service" in anns or "/domain/service/" in path
            or name.endswith(("Service", "ServiceImpl", "Manager"))
            or cls.endswith(("Service", "ServiceImpl", "Manager"))):
        return "service"
    if ("feign" in tags or "@FeignClient" in anns or "redis" in tags or "kafka" in tags
            or "rocketmq" in tags or "rabbitmq" in tags or "rabbit" in tags
            or name.endswith(("Producer", "Consumer", "Client", "Config", "Listener", "Cache", "Gateway"))
            or cls.endswith(("Producer", "Consumer", "Client", "Config", "Listener", "Cache", "Gateway"))):
        return "infra"
    return "other"


def _extract_entities(signature: str | None) -> list[str]:
    """从方法签名提取数据实体名（如 User/OrderDTO）"""
    if not signature:
        return []
    found = []
    for m in _ENTITY_PATTERN.finditer(signature):
        name = m.group(1)
        if name.lower() in _PRIMITIVE_TYPES:
            continue
        if name not in found:
            found.append(name)
    return found[:3]


@dataclass
class _Module:
    key: str                       # 唯一键（目录模块 m{repo}_{dir}，图聚类模块 m{repo}_g{n}）
    repo_id: int
    repo_name: str
    dir: str                       # 主目录名（聚类模块取符号最多成员的目录），"其他" 表示合并模块
    symbol_ids: set = field(default_factory=set)
    layers: dict = field(default_factory=lambda: defaultdict(int))
    layer_symbols: dict = field(default_factory=lambda: defaultdict(list))  # 层 -> [符号名]
    annotations: set = field(default_factory=set)
    member_dirs: set = field(default_factory=set)  # 图聚类合并的全部成员目录

    def absorb(self, other: "_Module", max_names: int = 12):
        """把另一个模块合并进本模块"""
        self.symbol_ids.update(other.symbol_ids)
        for layer, cnt in other.layers.items():
            self.layers[layer] += cnt
        for layer, names in other.layer_symbols.items():
            self.layer_symbols[layer] = (self.layer_symbols[layer] + names)[:max_names]
        self.annotations.update(other.annotations)
        self.member_dirs.update(other.member_dirs or {other.dir})


class ArchitectureService:
    """仓库架构分析服务"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.llm = LLMService()
        self.repo_service = RepoService(db)

    # ===== 对外入口 =====

    async def analyze(self, repo_ids: list[int]) -> dict:
        """发起架构分析。

        返回:
          {"status": "parsing", "pending_repos": [...]}  存在未解析仓库，已触发解析
          {"status": "done", "architecture": {...}, "dataflow": {...}}  分析完成
        """
        repo_ids = sorted(set(repo_ids))
        if not repo_ids:
            raise ValueError("请至少选择一个仓库")

        repos = []
        pending = []
        for rid in repo_ids:
            repo = await self.db.get(Repo, rid)
            if not repo:
                raise ValueError(f"仓库不存在: {rid}")
            repos.append(repo)
            if repo.status != "completed":
                pending.append(repo)

        # 未解析/失败的仓库自动触发解析（内部会拉取最新代码）
        if pending:
            for repo in pending:
                logger.info(f"仓库未就绪，自动触发解析, repo_id={repo.id}, status={repo.status}")
                await self.repo_service.trigger_parse(repo.id)
            return {
                "status": "parsing",
                "pending_repos": [self._repo_progress(r) for r in pending],
            }

        # ---- 加载解析数据 ----
        symbols = (await self.db.execute(
            select(Symbol.id, Symbol.repo_id, Symbol.name, Symbol.file_path, Symbol.language, Symbol.kind,
                   Symbol.annotations, Symbol.framework_tags, Symbol.parent_name, Symbol.signature).where(Symbol.repo_id.in_(repo_ids))
        )).all()
        if not symbols:
            raise ValueError("所选仓库暂无解析数据")

        call_edges = (await self.db.execute(
            select(CallEdge.caller_id, CallEdge.callee_id).where(CallEdge.repo_id.in_(repo_ids))
        )).all()
        endpoints = (await self.db.execute(
            select(ApiEndpoint).where(ApiEndpoint.repo_id.in_(repo_ids))
        )).scalars().all()
        call_sites = (await self.db.execute(
            select(CrossRepoCallSite).where(CrossRepoCallSite.repo_id.in_(repo_ids))
        )).scalars().all()

        repo_name_map = {r.id: r.name for r in repos}

        # ---- 模块划分（两张图共用同一份，保证模块 id/命名一致）----
        modules, symbol_module = self._cluster_modules(symbols, call_edges, repo_name_map)

        # ---- 领域架构图 ----
        arch_graph = await self._build_architecture_graph(
            symbols, call_edges, endpoints, call_sites, repo_ids, repo_name_map,
            modules, symbol_module,
        )

        # ---- 数据流向图 ----
        dataflow_graph = await self._build_dataflow_graph(
            symbols, call_edges, endpoints, call_sites, repo_ids, repo_name_map,
            modules, symbol_module,
        )

        # ---- 持久化 ----
        for graph_type, graph in (("architecture", arch_graph), ("dataflow", dataflow_graph)):
            await self._persist(repo_ids, graph_type, graph)

        logger.info(f"架构分析完成, repo_ids={repo_ids}")
        return {"status": "done", "architecture": arch_graph, "dataflow": dataflow_graph}

    async def get_analysis(self, repo_ids: list[int]) -> dict | None:
        """查询已生成的最新分析结果，无则返回 None"""
        repo_ids = sorted(set(repo_ids))
        key = ",".join(str(r) for r in repo_ids)
        result = {}
        for graph_type in ("architecture", "dataflow"):
            rows = (await self.db.execute(
                select(ArchitectureAnalysis)
                .where(
                    ArchitectureAnalysis.repo_ids == key,
                    ArchitectureAnalysis.graph_type == graph_type,
                )
                .order_by(ArchitectureAnalysis.version.desc())
                .limit(1)
            )).scalars().all()
            if not rows:
                return None
            row = rows[0]
            graph = json.loads(row.graph_json)
            graph["version"] = row.version
            result[graph_type] = graph
        return result

    async def get_progress(self, repo_ids: list[int]) -> list[dict]:
        """查询各仓库解析状态与进度"""
        repo_ids = sorted(set(repo_ids))
        items = []
        for rid in repo_ids:
            repo = await self.db.get(Repo, rid)
            if repo:
                items.append(self._repo_progress(repo))
        return items

    # ===== 领域架构图 =====

    async def _build_architecture_graph(
        self, symbols, call_edges, endpoints, call_sites, repo_ids, repo_name_map,
        modules: dict[str, "_Module"], symbol_module: dict[int, "_Module"],
    ) -> dict:
        # 1. 模块间边（同仓库 CallEdge 聚合）
        edge_counter: dict[tuple, int] = defaultdict(int)
        for e in call_edges:
            src_mod = symbol_module.get(e.caller_id)
            dst_mod = symbol_module.get(e.callee_id)
            if src_mod and dst_mod and src_mod.key != dst_mod.key:
                edge_counter[(src_mod.key, dst_mod.key)] += 1

        # 2. 跨仓库边（调用点与目标仓库端点匹配）
        cross_edges, matched_site_count = self._match_cross_repo(
            call_sites, endpoints, symbol_module, repo_ids, repo_name_map
        )

        edges = [
            {
                "source": s, "target": t, "weight": w,
                "crossRepo": False, "dashed": False, "label": None,
            }
            for (s, t), w in sorted(edge_counter.items(), key=lambda kv: -kv[1])
        ]
        edges.extend(cross_edges)

        # 3. LLM 语义归纳（按模块 key 关联，避免跨仓库同目录互相覆盖）
        llm_input = [
            {
                "id": m.key,
                "dir": m.dir,
                "dirs": sorted(d for d in m.member_dirs if d != m.dir)[:5],
                "repo": m.repo_name,
                "classes": m.layer_symbols.get("controller", [])[:5]
                + m.layer_symbols.get("service", [])[:5]
                + [s for layer in m.layer_symbols.values() for s in layer][:10],
                "annotations": ",".join(sorted(m.annotations)[:5]),
            }
            for m in modules.values()
        ]
        semantics = await self.llm.generate_module_semantics(llm_input)

        # 4. 架构度量（循环依赖 / 扇入扇出），名称用节点显示名
        name_map = {
            m.key: semantics.get(m.key, {}).get("name") or m.dir.split("/")[-1]
            for m in modules.values()
        }
        metrics, node_extra, cycle_edge_keys = self._build_module_metrics(
            modules, edges, name_map
        )
        metrics["clusterMode"] = "graph" if any(m.member_dirs for m in modules.values()) else "dir"

        # 5. 组装节点
        nodes = []
        for m in modules.values():
            extra = node_extra.get(m.key, {})
            member_dirs = sorted(d for d in m.member_dirs if d != m.dir)
            nodes.append({
                "id": m.key,
                "type": "module",
                "name": name_map[m.key],
                "dirName": m.dir,
                "memberDirs": member_dirs,
                "repoId": m.repo_id,
                "repoName": m.repo_name,
                "layers": {k: m.layers.get(k, 0) for k in ("controller", "service", "data", "infra", "other")},
                "layerSymbols": {k: v[:8] for k, v in m.layer_symbols.items()},
                "symbolCount": len(m.symbol_ids),
                "description": semantics.get(m.key, {}).get("description", ""),
                "fanIn": extra.get("fanIn", 0),
                "fanOut": extra.get("fanOut", 0),
                "inCycle": extra.get("inCycle", False),
            })

        for e in edges:
            e["inCycle"] = (e["source"], e["target"]) in cycle_edge_keys

        graph = {"nodes": nodes, "edges": edges, "summary": "", "metrics": metrics}
        # LLM 整体摘要
        context = self._arch_summary_context(nodes, edges, repo_name_map, metrics)
        graph["summary"] = await self.llm.generate_graph_summary("architecture", context)
        graph["crossRepoEdgeCount"] = matched_site_count
        return graph

    def _cluster_modules(
        self, symbols, call_edges, repo_name_map,
    ) -> tuple[dict[str, "_Module"], dict[int, "_Module"]]:
        """模块划分：目录聚类作先验，ARCH_CLUSTER_MODE=graph 时用 Louvain
        社区发现按真实调用关系合并目录模块；异常时自动回退目录聚类。

        返回 (模块表, symbol_id -> 模块 映射)
        """
        dir_modules = self._cluster_modules_by_dir(symbols, repo_name_map)
        modules = dir_modules
        if settings.ARCH_CLUSTER_MODE == "graph":
            try:
                refined = self._refine_modules_by_graph(dir_modules, symbols, call_edges)
                if refined is not None:
                    modules = refined
            except Exception as e:
                logger.warning(f"图聚类失败，回退目录聚类: {e}")
        symbol_module = self._map_symbol_modules(symbols, modules)
        return modules, symbol_module

    def _refine_modules_by_graph(
        self, dir_modules: dict[str, "_Module"], symbols, call_edges,
    ) -> dict[str, "_Module"] | None:
        """Louvain 社区发现合并目录模块。

        节点=目录模块，无向边权=双向调用计数之和。社区按仓库内聚类
        （CallEdge 均为同仓库边，跨仓库模块天然不会同社区）。
        输出模块数超上限时降分辨率重试；仍超/无有效边时返回 None（回退目录聚类）。
        """
        symbol_module = self._map_symbol_modules(symbols, dir_modules)

        # 模块间无向加权图
        pair_weight: dict[tuple, int] = defaultdict(int)
        for e in call_edges:
            src = symbol_module.get(e.caller_id)
            dst = symbol_module.get(e.callee_id)
            if src and dst and src.key != dst.key:
                pair_weight[tuple(sorted((src.key, dst.key)))] += 1
        if len(dir_modules) < 3 or not pair_weight:
            return None

        graph = nx.Graph()
        graph.add_nodes_from(dir_modules.keys())
        for (a, b), w in pair_weight.items():
            graph.add_edge(a, b, weight=w)

        resolution = settings.ARCH_CLUSTER_RESOLUTION
        communities = None
        for attempt in range(CLUSTER_RETRY_TIMES + 1):
            communities = louvain_communities(graph, weight="weight", resolution=resolution, seed=42)
            if len(communities) <= MAX_MODULES:
                break
            resolution /= 2
        if communities is None or len(communities) > MAX_MODULES:
            logger.info(f"图聚类输出模块数超上限({len(communities)}>{MAX_MODULES})，回退目录聚类")
            return None

        merged: dict[str, _Module] = {}
        for idx, community in enumerate(communities):
            members = sorted(community)
            if len(members) == 1:
                mod = dir_modules[members[0]]
                merged[mod.key] = mod
                continue
            # 多成员社区合并：主模块取符号数最多者
            primary = max(members, key=lambda k: len(dir_modules[k].symbol_ids))
            base = dir_modules[primary]
            mod = _Module(
                key=f"m{base.repo_id}_g{idx}",
                repo_id=base.repo_id,
                repo_name=base.repo_name,
                dir=base.dir,
                member_dirs=set(base.member_dirs or {base.dir}),
            )
            for mk in members:
                mod.absorb(dir_modules[mk])
            merged[mod.key] = mod

        logger.info(
            f"图聚类完成: 目录模块 {len(dir_modules)} 个 -> 领域模块 {len(merged)} 个, "
            f"resolution={resolution}"
        )
        return merged

    @staticmethod
    def _build_module_metrics(
        modules: dict[str, "_Module"], edges: list[dict], name_map: dict[str, str],
    ) -> tuple[dict, dict[str, dict], set[tuple]]:
        """架构度量：循环依赖（强连通分量）、扇入/扇出。

        返回 (图级 metrics, 节点附加信息, 处于循环中的边集合)
        """
        digraph = nx.DiGraph()
        digraph.add_nodes_from(modules.keys())
        fan_in: dict[str, int] = defaultdict(int)
        fan_out: dict[str, int] = defaultdict(int)
        for e in edges:
            s, t, w = e["source"], e["target"], e["weight"]
            digraph.add_edge(s, t, weight=w)
            fan_out[s] += w
            fan_in[t] += w

        sccs = sorted(
            (c for c in nx.strongly_connected_components(digraph) if len(c) > 1),
            key=len, reverse=True,
        )
        cycle_nodes = set().union(*sccs) if sccs else set()
        cycle_edge_keys = {
            (s, t) for c in sccs for s in c for t in c if digraph.has_edge(s, t)
        }

        node_extra = {
            key: {
                "fanIn": fan_in.get(key, 0),
                "fanOut": fan_out.get(key, 0),
                "inCycle": key in cycle_nodes,
            }
            for key in modules
        }
        metrics = {
            "cycles": [
                {"modules": [name_map.get(k, k) for k in sorted(c)], "size": len(c)}
                for c in sccs[:5]
            ],
            "topFanOut": [
                {"name": name_map.get(k, k), "weight": w}
                for k, w in sorted(fan_out.items(), key=lambda kv: -kv[1])[:5]
            ],
            "topFanIn": [
                {"name": name_map.get(k, k), "weight": w}
                for k, w in sorted(fan_in.items(), key=lambda kv: -kv[1])[:5]
            ],
        }
        return metrics, node_extra, cycle_edge_keys

    def _cluster_modules_by_dir(self, symbols, repo_name_map) -> dict[str, _Module]:
        """按目录聚类符号成模块，碎目录并入「其他」，超上限合并最小模块"""
        raw: dict[tuple, _Module] = {}
        for sym in symbols:
            d = _module_dir(sym.file_path, sym.language)
            if d is None:
                d = "其他"
            key = (sym.repo_id, d)
            mod = raw.get(key)
            if not mod:
                mod = _Module(
                    key=f"m{sym.repo_id}_{d.replace('/', '_')}",
                    repo_id=sym.repo_id,
                    repo_name=repo_name_map.get(sym.repo_id, str(sym.repo_id)),
                    dir=d,
                )
                raw[key] = mod
            mod.symbol_ids.add(sym.id)
            layer = _classify_layer(sym)
            mod.layers[layer] += 1
            if len(mod.layer_symbols[layer]) < 12:
                mod.layer_symbols[layer].append(sym.name)
            if sym.annotations:
                for ann in re.findall(r'@\w+', sym.annotations)[:3]:
                    mod.annotations.add(ann)

        # 按仓库分组处理：碎目录并入该仓库的「其他」模块
        by_repo: dict[int, list[_Module]] = defaultdict(list)
        for (rid, d), mod in raw.items():
            by_repo[rid].append(mod)

        merged: dict[str, _Module] = {}
        for rid, mods in by_repo.items():
            big = [m for m in mods if len(m.symbol_ids) >= MIN_MODULE_SYMBOLS or m.dir == "其他"]
            small = [m for m in mods if m not in big]
            if small:
                other = next((m for m in big if m.dir == "其他"), None)
                if not other:
                    other = _Module(
                        key=f"m{rid}_other", repo_id=rid,
                        repo_name=repo_name_map.get(rid, str(rid)), dir="其他",
                    )
                    big.append(other)
                for m in small:
                    other.absorb(m)
            # 模块数超上限：按符号数升序合并最小模块进「其他」
            if len(big) > MAX_MODULES:
                big.sort(key=lambda m: -len(m.symbol_ids))
                keep, drop = big[:MAX_MODULES - 1], big[MAX_MODULES - 1:]
                other = next((m for m in keep if m.dir == "其他"), None)
                if other is None:
                    other = _Module(
                        key=f"m{rid}_other", repo_id=rid,
                        repo_name=repo_name_map.get(rid, str(rid)), dir="其他",
                    )
                    keep.append(other)
                for m in drop:
                    other.symbol_ids.update(m.symbol_ids)
                    for layer, cnt in m.layers.items():
                        other.layers[layer] += cnt
                big = keep
            for m in big:
                merged[m.key] = m
        return merged

    @staticmethod
    def _map_symbol_modules(symbols, modules) -> dict[int, _Module]:
        """构建 symbol_id -> 模块 的映射（按模块内符号集合）"""
        id_to_key: dict[int, str] = {}
        for m in modules.values():
            for sid in m.symbol_ids:
                id_to_key[sid] = m.key
        return {sid: modules[key] for sid, key in id_to_key.items()}

    def _match_cross_repo(
        self, call_sites, endpoints, symbol_module, repo_ids, repo_name_map,
    ) -> tuple[list[dict], int]:
        """跨仓库调用点与目标仓库 ApiEndpoint 匹配，返回 (模块级边列表, 匹配到的调用点数)"""
        endpoints_by_repo: dict[int, list] = defaultdict(list)
        for ep in endpoints:
            endpoints_by_repo[ep.repo_id].append(ep)

        edge_counter: dict[tuple, int] = defaultdict(int)
        edge_labels: dict[tuple, str] = {}
        matched = 0
        for site in call_sites:
            target_repo_id = None
            target_mod_key = None
            # 优先按服务名匹配仓库
            for rid in repo_ids:
                if rid != site.repo_id and _service_matches_repo(site.target_service, repo_name_map.get(rid, "")):
                    target_repo_id = rid
                    break
            # 服务名未命中时按路径匹配端点
            if target_repo_id is None and site.target_path:
                for rid, eps in endpoints_by_repo.items():
                    if rid == site.repo_id:
                        continue
                    for ep in eps:
                        if _paths_match(site.target_path, ep.route_path):
                            target_repo_id = rid
                            dst_mod = symbol_module.get(ep.symbol_id)
                            target_mod_key = dst_mod.key if dst_mod else None
                            break
                    if target_repo_id is not None:
                        break
            if target_repo_id is None:
                continue

            matched += 1
            src_mod = symbol_module.get(site.symbol_id)
            if target_mod_key is None:
                # 服务名匹配时定位目标模块：优先该仓库被调用路径对应的端点模块，退化为仓库「其他」
                target_mod_key = f"m{target_repo_id}_other"
                for ep in endpoints_by_repo.get(target_repo_id, []):
                    if site.target_path and _paths_match(site.target_path, ep.route_path):
                        dst_mod = symbol_module.get(ep.symbol_id)
                        if dst_mod:
                            target_mod_key = dst_mod.key
                        break
            if src_mod and src_mod.key != target_mod_key:
                edge_counter[(src_mod.key, target_mod_key)] += 1
                edge_labels[(src_mod.key, target_mod_key)] = repo_name_map.get(target_repo_id, "")

        edges = [
            {
                "source": s, "target": t, "weight": w,
                "crossRepo": True, "dashed": True, "label": edge_labels.get((s, t)) or "跨仓库调用",
            }
            for (s, t), w in sorted(edge_counter.items(), key=lambda kv: -kv[1])
        ]
        return edges, matched

    @staticmethod
    def _arch_summary_context(nodes, edges, repo_name_map, metrics: dict | None = None) -> str:
        lines = [f"仓库: {', '.join(repo_name_map.values())}"]
        for n in nodes:
            layers = ", ".join(f"{k}x{v}" for k, v in n["layers"].items() if v)
            lines.append(f"- 模块[{n['name']}]({n['repoName']}/{n['dirName']}): {layers or '无分层符号'}, 共{n['symbolCount']}个符号")
        for e in edges[:40]:
            tag = "跨仓库" if e["crossRepo"] else "内部"
            lines.append(f"- 依赖: {e['source']} -> {e['target']} ({tag}, 调用{e['weight']}次)")
        if metrics and metrics.get("cycles"):
            cycle_desc = "；".join(
                f"{' ↔ '.join(c['modules'])}" for c in metrics["cycles"][:3]
            )
            lines.append(f"- 循环依赖（架构异味）: {cycle_desc}")
        return "\n".join(lines)

    # ===== 数据流向图 =====

    async def _build_dataflow_graph(
        self, symbols, call_edges, endpoints, call_sites, repo_ids, repo_name_map,
        modules: dict[str, "_Module"], symbol_module: dict[int, "_Module"],
    ) -> dict:
        sym_map = {s.id: s for s in symbols}

        # symbol -> 层分类缓存
        layer_cache: dict[int, str] = {s.id: _classify_layer(s) for s in symbols}

        # 邻接表（按仓库）
        adjacency: dict[int, list[int]] = defaultdict(list)
        for e in call_edges:
            adjacency[e.caller_id].append(e.callee_id)

        # 跨仓库匹配（复用逻辑，取调用点 -> 目标仓库）
        endpoints_by_repo: dict[int, list] = defaultdict(list)
        for ep in endpoints:
            endpoints_by_repo[ep.repo_id].append(ep)
        site_target: dict[int, tuple[int, str | None]] = {}  # site.id -> (target_repo_id, matched_path)
        for site in call_sites:
            for rid in repo_ids:
                if rid != site.repo_id and _service_matches_repo(site.target_service, repo_name_map.get(rid, "")):
                    site_target[site.id] = (rid, site.target_path)
                    break
            else:
                if site.target_path:
                    for rid, eps in endpoints_by_repo.items():
                        if rid == site.repo_id:
                            continue
                        if any(_paths_match(site.target_path, ep.route_path) for ep in eps):
                            site_target[site.id] = (rid, site.target_path)
                            break

        # 聚合容器
        entry_process: dict[tuple, dict] = defaultdict(lambda: {"weight": 0, "entities": set()})
        process_exit: dict[tuple, dict] = defaultdict(lambda: {"weight": 0, "entities": set()})
        entry_mods: set[str] = set()
        process_mods: set[str] = set()
        exit_nodes: dict[str, dict] = {}

        def _exit_node(node_id: str, name: str, exit_kind: str, repo_name: str = "") -> str:
            if node_id not in exit_nodes:
                exit_nodes[node_id] = {
                    "id": node_id, "type": "exit", "exitKind": exit_kind,
                    "name": name, "repoName": repo_name,
                }
            return node_id

        def _mod_display(mod_key: str) -> str:
            mod = modules.get(mod_key)
            return f"{mod.repo_name}/{mod.dir}" if mod else mod_key

        # 从每个 API 入口 BFS 追踪数据流
        for ep in endpoints:
            entry_mod = symbol_module.get(ep.symbol_id)
            if not entry_mod:
                continue
            entry_mods.add(entry_mod.key)
            visited = {ep.symbol_id}
            queue = [(ep.symbol_id, 0)]
            while queue:
                sid, depth = queue.pop(0)
                if depth >= MAX_FLOW_DEPTH:
                    continue
                for cid in adjacency.get(sid, []):
                    if cid in visited:
                        continue
                    visited.add(cid)
                    callee = sym_map.get(cid)
                    if not callee:
                        continue
                    layer = layer_cache.get(cid, "other")
                    callee_mod = symbol_module.get(cid)
                    callee_mod_key = callee_mod.key if callee_mod else entry_mod.key
                    entities = _extract_entities(callee.signature)

                    if layer == "controller":
                        # 入口层内部跳过（继续向下找）
                        queue.append((cid, depth + 1))
                        continue
                    if layer == "service":
                        if callee_mod_key != entry_mod.key:
                            process_mods.add(callee_mod_key)
                            key = (entry_mod.key, callee_mod_key)
                            entry_process[key]["weight"] += 1
                            entry_process[key]["entities"].update(entities)
                        queue.append((cid, depth + 1))
                    elif layer == "data":
                        exit_id = _exit_node(
                            f"exit_db_{callee_mod_key}", f"{_mod_display(callee_mod_key)} 数据库", "db",
                        )
                        process_exit[(callee_mod_key, exit_id)]["weight"] += 1
                        process_exit[(callee_mod_key, exit_id)]["entities"].update(entities)
                    elif layer == "infra":
                        name_l = (callee.name or "").lower()
                        tags = (callee.framework_tags or "").lower()
                        anns = callee.annotations or ""
                        if "feign" in tags or "@FeignClient" in anns:
                            # 跨仓库/外部 HTTP 出口
                            exit_id = _exit_node("exit_http", "外部 HTTP 服务", "http")
                            src_key = callee_mod_key
                            process_exit[(src_key, exit_id)]["weight"] += 1
                            process_exit[(src_key, exit_id)]["entities"].update(entities)
                        elif any(k in name_l or k in tags for k in ("redis", "cache", "kafka", "rocketmq", "rabbit", "mq", "message", "producer", "consumer")):
                            kind = "redis" if any(k in name_l or k in tags for k in ("redis", "cache")) else "mq"
                            exit_id = _exit_node(
                                f"exit_{kind}", "Redis 缓存" if kind == "redis" else "消息队列", kind,
                            )
                            process_exit[(callee_mod_key, exit_id)]["weight"] += 1
                            process_exit[(callee_mod_key, exit_id)]["entities"].update(entities)
                        else:
                            queue.append((cid, depth + 1))
                    else:
                        # other 层继续向下追踪
                        queue.append((cid, depth + 1))

        # 跨仓库调用点 -> 出口边（按模块聚合）
        for site in call_sites:
            tgt = site_target.get(site.id)
            if not tgt:
                continue
            target_repo_id = tgt[0]
            src_mod = symbol_module.get(site.symbol_id)
            if not src_mod:
                continue
            exit_id = _exit_node(
                f"exit_cr_{target_repo_id}",
                f"跨仓库: {repo_name_map.get(target_repo_id, target_repo_id)}",
                "cross_repo", repo_name_map.get(target_repo_id, ""),
            )
            process_mods.add(src_mod.key)
            src_key = src_mod.key
            process_exit[(src_key, exit_id)]["weight"] += 1
            if site.target_path:
                process_exit[(src_key, exit_id)]["entities"].update(_extract_entities(site.target_path))

        # 组装节点（入口模块 + 处理模块 + 出口边源模块，均需有对应节点）
        all_mod_keys = entry_mods | process_mods | {s for (s, _) in process_exit}
        nodes = []
        for key in sorted(all_mod_keys):
            mod = modules.get(key)
            if not mod:
                continue
            is_entry = key in entry_mods
            nodes.append({
                "id": key,
                "type": "entry" if is_entry else "process",
                "name": f"{mod.repo_name}/{mod.dir}",
                "repoId": mod.repo_id, "repoName": mod.repo_name, "dirName": mod.dir,
                "description": "API 入口" if is_entry else "服务处理层",
            })
        nodes.extend(exit_nodes.values())

        edges = []
        for (s, t), info in sorted(entry_process.items(), key=lambda kv: -kv[1]["weight"]):
            edges.append({
                "source": s, "target": t, "weight": min(info["weight"], 99),
                "entities": sorted(info["entities"])[:3],
                "crossRepo": False, "dashed": False,
            })
        for (s, t), info in sorted(process_exit.items(), key=lambda kv: -kv[1]["weight"]):
            edges.append({
                "source": s, "target": t, "weight": min(info["weight"], 99),
                "entities": sorted(info["entities"])[:3],
                "crossRepo": exit_nodes[t]["exitKind"] == "cross_repo",
                "dashed": exit_nodes[t]["exitKind"] in ("cross_repo", "http"),
            })

        graph = {"nodes": nodes, "edges": edges, "summary": ""}
        context_lines = [
            f"仓库: {', '.join(repo_name_map.values())}",
            f"入口模块: {len(entry_mods)}, 处理模块: {len(process_mods)}, 出口: {len(exit_nodes)}",
        ]
        for e in edges[:50]:
            ents = f", 数据实体: {','.join(e['entities'])}" if e.get("entities") else ""
            context_lines.append(f"- {e['source']} -> {e['target']} (流量{e['weight']}{ents})")
        graph["summary"] = await self.llm.generate_graph_summary("dataflow", "\n".join(context_lines))
        return graph

    # ===== 持久化与工具 =====

    async def _persist(self, repo_ids: list[int], graph_type: str, graph: dict):
        key = ",".join(str(r) for r in repo_ids)
        result = await self.db.execute(
            select(ArchitectureAnalysis)
            .where(
                ArchitectureAnalysis.repo_ids == key,
                ArchitectureAnalysis.graph_type == graph_type,
            )
            .order_by(ArchitectureAnalysis.version.desc())
            .limit(1)
        )
        latest = result.scalar_one_or_none()
        version = (latest.version + 1) if latest else 1
        row = ArchitectureAnalysis(
            repo_ids=key,
            graph_type=graph_type,
            graph_json=json.dumps(graph, ensure_ascii=False),
            summary=graph.get("summary"),
            version=version,
        )
        self.db.add(row)
        await self.db.commit()
        logger.info(f"架构分析结果已持久化, repo_ids={key}, graph_type={graph_type}, version={version}")

    @staticmethod
    def _repo_progress(repo: Repo) -> dict:
        return {
            "id": repo.id,
            "name": repo.name,
            "status": repo.status,
            "progress": repo.progress or 0,
            "error_message": repo.error_message,
        }
