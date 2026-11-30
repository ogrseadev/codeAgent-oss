from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_
from app.models import Symbol, ApiEndpoint, Repo
from app.schemas import ChainGraphResponse, ChainNode, ChainEdge
from app.core.tracer.chain_tracer import ChainTracer
from app.core.logger import get_logger
from app.config import settings
import json
import re

logger = get_logger("chain_service")

# 噪音方法：接口维度核心链路无需展示的细节调用
# - 日志方法（log.info/debug/... 及其误连边）
# - 枚举转换方法（ActivityTypeEnum.of 等）
NOISE_LOG_METHODS = {"info", "debug", "warn", "error", "trace"}
NOISE_ENUM_CONVERT_METHODS = {"of", "valueOf", "codeOf"}

# 链路图噪音方法名正则（可由 settings.CHAIN_NOISE_PATTERNS 配置）：
# 可观测框架/缓冲刷新/指标上报/基础设施获取器等不承载接口执行逻辑与业务规则
_NOISE_PATTERN_RE = None


def _noise_pattern_re():
    global _NOISE_PATTERN_RE
    if _NOISE_PATTERN_RE is None:
        patterns = list(settings.CHAIN_NOISE_PATTERNS or [])
        _NOISE_PATTERN_RE = re.compile("|".join(f"(?:{p})" for p in patterns)) if patterns else None
    return _NOISE_PATTERN_RE


class ChainService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def build_chain_graph(self, endpoint_id: int, depth: int | None = None) -> ChainGraphResponse | None:
        """构建指定接口的调用链路图"""
        # 获取接口入口
        endpoint = await self.db.get(ApiEndpoint, endpoint_id)
        if not endpoint:
            return None

        # 获取入口符号
        entry_symbol = None
        if endpoint.symbol_id:
            entry_symbol = await self.db.get(Symbol, endpoint.symbol_id)

        # symbol_id 无效时，通过类名+方法名反查
        if not entry_symbol or entry_symbol.repo_id != endpoint.repo_id:
            entry_symbol = await self._find_symbol_by_endpoint(endpoint)
            if entry_symbol:
                # 回填 symbol_id
                endpoint.symbol_id = entry_symbol.id
                await self.db.commit()
                logger.info(f"回填 endpoint {endpoint_id} 的 symbol_id={entry_symbol.id}")

        if not entry_symbol:
            logger.warning(f"endpoint {endpoint_id} 找不到入口符号, symbol_id={endpoint.symbol_id}, class_name={endpoint.class_name}")
            return None

        # 接口方法入口（如 Dubbo RPC 端点指向接口方法）无方法体，调用链在实现类方法上：
        # 解析到每个实现类方法后分别开始追踪，并在图中补 接口 -> 各实现 的 implements 边
        impl_symbols = await self._resolve_interface_impls(entry_symbol)
        trace_entry_ids = [s.id for s in impl_symbols] or [entry_symbol.id]

        # 使用链路追踪器追踪调用链（接口粒度：按 CHAIN_MAX_DEPTH 限制下钻深度，
        # 超出深度的被调方法内部细节不展开；<=0 表示所有深度，渲染完整调用链）
        max_depth = settings.CHAIN_MAX_DEPTH if settings.CHAIN_MAX_DEPTH > 0 else 10**6
        max_nodes = settings.CHAIN_MAX_NODES if settings.CHAIN_MAX_NODES > 0 else 10**6
        if depth is not None:
            max_depth = min(depth, max_depth)
        tracer: ChainTracer = ChainTracer(self.db)
        nodes, edges = await tracer.trace(
            trace_entry_ids, endpoint.repo_id, max_depth=max_depth, max_nodes=max_nodes
        )

        graph = await self._build_graph_response(entry_symbol, impl_symbols, nodes, edges, endpoint.repo_id)
        repo = await self.db.get(Repo, endpoint.repo_id)
        if repo:
            graph.analysis_commit, graph.analysis_id = repo.analysis_commit, repo.analysis_id
        graph.has_deeper = tracer.depth_limited and depth is not None and depth < 256 and (
            settings.CHAIN_MAX_DEPTH <= 0 or max_depth < settings.CHAIN_MAX_DEPTH
        )
        graph.depth_limited = tracer.depth_limited
        graph.node_limited = tracer.node_limited
        return graph

    async def build_symbol_chain_graph(
        self, symbol_id: int, repo_id: int, max_depth: int = 10, max_nodes: int = 50
    ) -> ChainGraphResponse | None:
        """根据符号 ID 直接构建下游链路图（不依赖 ApiEndpoint）"""
        entry_symbol = await self.db.get(Symbol, symbol_id)
        if not entry_symbol or entry_symbol.repo_id != repo_id:
            return None

        # 接口方法入口无方法体：解析到每个实现类方法后分别追踪，并补 implements 边
        impl_symbols = await self._resolve_interface_impls(entry_symbol)
        trace_entry_ids = [s.id for s in impl_symbols] or [entry_symbol.id]

        # 使用链路追踪器追踪调用链
        tracer = ChainTracer(self.db)
        nodes, edges = await tracer.trace(trace_entry_ids, repo_id, max_depth, max_nodes)

        # 如果没有任何下游调用，至少返回入口节点本身
        if not nodes:
            nodes = [entry_symbol.id]

        graph = await self._build_graph_response(entry_symbol, impl_symbols, nodes, edges, repo_id)
        graph.depth_limited = tracer.depth_limited
        graph.node_limited = tracer.node_limited
        graph.has_deeper = tracer.depth_limited and max_depth < 256 and not tracer.node_limited
        repo = await self.db.get(Repo, repo_id)
        if repo:
            graph.analysis_id, graph.analysis_commit = repo.analysis_id, repo.analysis_commit
        return graph

    async def _build_graph_response(
        self, entry_symbol: Symbol, impl_symbols: list[Symbol], nodes: list[int], edges: list[dict],
        repo_id: int,
    ) -> ChainGraphResponse:
        """将追踪结果转换为链路图响应：入口节点 + 追踪节点 + 调用边 + implements 边

        节点聚合：accessor 调用边（getter/setter）按「调用方 × 属性类 × 读/写」聚合为
        单个聚合节点，避免大量 setter/getter 节点淹没核心业务流程；
        聚合节点 type=aggregate，code_snippet 为字段列表。

        噪音过滤：构造器、日志、枚举转换边剔除（接口核心链路不含对象创建/日志细节），
        过滤后重新计算可达性，剔除因此不可达的节点。
        """
        # 批量加载符号（追踪到的节点）
        symbol_objs: dict[int, Symbol] = {}
        for start in range(0, len(nodes), 400):
            rows = await self.db.scalars(select(Symbol).where(
                Symbol.repo_id == repo_id, Symbol.id.in_(nodes[start:start + 400])
            ))
            symbol_objs.update((s.id, s) for s in rows if s.id != entry_symbol.id)

        # --- 噪音边过滤（构造器 / 日志 / 枚举转换） ---
        edges = [e for e in edges if not self._is_noise_edge(e, symbol_objs.get(e["callee_id"]))]

        # --- 过滤后重算可达节点，剔除孤立噪音节点及其悬挂边 ---
        roots = [entry_symbol.id] + [s.id for s in impl_symbols]
        reachable = self._reachable_from(roots, edges)
        symbol_objs = {sid: sym for sid, sym in symbol_objs.items() if sid in reachable}
        edges = [e for e in edges if e["caller_id"] in reachable and e["callee_id"] in reachable]

        # --- accessor 边分组聚合（读/写合并为单节点，点击可下钻字段明细） ---
        accessor_edges = [e for e in edges if e.get("call_type") == "accessor"]
        other_edges = [e for e in edges if e.get("call_type") != "accessor"]

        # 被非 accessor 边引用的符号（多用途方法不能折叠删除）
        referenced_by_other = {e["callee_id"] for e in other_edges}
        referenced_by_other.update(s.id for s in impl_symbols)
        referenced_by_other.add(entry_symbol.id)

        # 分组: (caller_id, 属性类) -> {write: [字段], read: [字段], file_path}
        groups: dict[tuple, dict] = {}
        for e in accessor_edges:
            callee = symbol_objs.get(e["callee_id"])
            if not callee or not callee.parent_name:
                other_edges.append(e)  # 缺少归属类信息，退回普通边
                continue
            kind = "write" if callee.name.startswith("set") else "read"
            key = (e["caller_id"], callee.parent_name)
            group = groups.setdefault(key, {"write": [], "read": [], "file_path": callee.file_path})
            field = self._field_of_accessor(callee.name)
            if field not in group[kind]:
                group[kind].append(field)

        aggregated_callee_ids: set[int] = set()
        for e in accessor_edges:
            callee = symbol_objs.get(e["callee_id"])
            if callee and callee.parent_name and callee.id not in referenced_by_other:
                aggregated_callee_ids.add(callee.id)

        agg_nodes: list[ChainNode] = []
        agg_edges: list[ChainEdge] = []
        # 类源码字段信息缓存: file_path -> {字段名: {type, desc}}（Javadoc/Swagger 注释）
        field_info_cache: dict[str, dict[str, dict]] = {}
        repo_local_path = await self._get_repo_local_path(repo_id)
        for (caller_id, parent_name), group in groups.items():
            agg_id = f"agg_{caller_id}_{parent_name}"
            write_fields, read_fields = group["write"], group["read"]
            total = len(set(write_fields) | set(read_fields))
            # 从属性类源码提取字段类型与描述（点击下钻展示详细信息）
            if group["file_path"] not in field_info_cache and repo_local_path:
                field_info_cache[group["file_path"]] = await self._load_field_info(
                    repo_local_path, group["file_path"])
            field_info = field_info_cache.get(group["file_path"], {})
            detail = []
            for field in write_fields + [f for f in read_fields if f not in write_fields]:
                info = field_info.get(field) or {}
                detail.append({
                    "field": field,
                    "type": info.get("type"),
                    "desc": info.get("desc"),
                    "write": field in write_fields,
                    "read": field in read_fields,
                })
            agg_nodes.append(ChainNode(
                id=agg_id,
                type="aggregate",
                name=f"{parent_name} 属性读写 ×{total}",
                file_path=group["file_path"],
                start_line=0,
                end_line=0,
                code_snippet=json.dumps(detail, ensure_ascii=False),
                framework_tags="accessor_aggregate",
            ))
            agg_edges.append(ChainEdge(
                source=f"sym_{caller_id}",
                target=agg_id,
                call_type="accessor",
                label=f"写{len(write_fields)}·读{len(read_fields)}",
            ))

        # --- 调用点实例化分析 ---
        # 仅入口直接调用（BFS 深度 1）的同一 (caller, callee) 多调用点按调用点实例化，
        # 边附条件描述（如 save_message 的"持久化用户消息"与"持久化助手回复"两处）；
        # 更深层的多调用点按符号对合并（避免 get/list 等高频细节函数节点膨胀），
        # 仍被引用或多入口（entry/impl）的符号保留共享主节点
        INSTANCE_DEPTH = 1
        near_edges = [e for e in other_edges if (e.get("depth") or 1) <= INSTANCE_DEPTH]
        far_edges_raw = [e for e in other_edges if (e.get("depth") or 1) > INSTANCE_DEPTH]
        # 深层边按符号对去重合并（保留首条，其调用点信息作为该边的展示描述）
        far_sites: dict[tuple, list] = {}
        far_edges = []
        for e in far_edges_raw:
            k = (e["caller_id"], e["callee_id"])
            if k not in far_sites:
                far_edges.append(e)
                far_sites[k] = []
            far_sites[k].append(e)

        pair_sites: dict[tuple, list[dict]] = {}
        for e in near_edges:
            pair_sites.setdefault((e["caller_id"], e["callee_id"]), []).append(e)
        multi_pairs = {
            pair for pair, es in pair_sites.items()
            if len({(e.get("call_site_line"), e.get("condition")) for e in es}) > 1
        }
        multi_callees = {callee for (_, callee) in multi_pairs}
        single_edge_callees = {
            e["callee_id"] for e in near_edges + far_edges
            if (e["caller_id"], e["callee_id"]) not in multi_pairs
        }
        must_main = single_edge_callees | {entry_symbol.id} | {s.id for s in impl_symbols}
        must_main.update(e["caller_id"] for e in other_edges + accessor_edges)
        render_edges = near_edges + far_edges

        # --- 构建节点列表（入口 + 实现类方法 + 普通节点 + 聚合节点） ---
        chain_nodes = []
        symbol_map: dict[int, str] = {entry_symbol.id: f"sym_{entry_symbol.id}"}

        entry_node = ChainNode(
            id=f"sym_{entry_symbol.id}",
            type=self._classify_symbol(entry_symbol),
            name=entry_symbol.name,
            file_path=entry_symbol.file_path,
            start_line=entry_symbol.start_line,
            end_line=entry_symbol.end_line,
            code_snippet=entry_symbol.code_snippet,
            annotations=getattr(entry_symbol, "annotations", None),
            framework_tags=getattr(entry_symbol, "framework_tags", None),
            implements_list=getattr(entry_symbol, "implements_list", None),
            extends_name=getattr(entry_symbol, "extends_name", None),
            signature=getattr(entry_symbol, "signature", None),
            unresolved_calls=json.loads(entry_symbol.unresolved_calls or "null"),
            branch_conditions=self._parse_branch_conditions(entry_symbol),
            description=getattr(entry_symbol, "description", None),
        )
        chain_nodes.append(entry_node)

        for sym_id, sym in symbol_objs.items():
            if sym_id in aggregated_callee_ids:
                continue  # 已折叠进聚合节点
            if sym_id in multi_callees and sym_id not in must_main:
                continue  # 仅按调用点实例化（见边构建处），不建共享主节点
            node_type = self._classify_symbol(sym)
            chain_nodes.append(ChainNode(
                id=f"sym_{sym.id}",
                type=node_type,
                name=sym.name,
                file_path=sym.file_path,
                start_line=sym.start_line,
                end_line=sym.end_line,
                code_snippet=sym.code_snippet,
                annotations=getattr(sym, "annotations", None),
                framework_tags=getattr(sym, "framework_tags", None),
                implements_list=getattr(sym, "implements_list", None),
                extends_name=getattr(sym, "extends_name", None),
                signature=getattr(sym, "signature", None),
                unresolved_calls=json.loads(sym.unresolved_calls or "null"),
                branch_conditions=self._parse_branch_conditions(sym),
                description=getattr(sym, "description", None),
            ))
            symbol_map[sym.id] = f"sym_{sym.id}"

        chain_nodes.extend(agg_nodes)

        # --- 构建边（普通边 + 聚合边 + implements 边） ---
        # 多点 (caller, callee) 的每条边指向独立的调用点实例节点（懒创建）
        site_nodes: dict[tuple, str] = {}
        used_node_ids: set[str] = set()

        def _site_node(caller_id: int, callee_id: int, edge: dict) -> str | None:
            sym = symbol_objs.get(callee_id)
            if not sym:
                return None
            line = edge.get("call_site_line")
            cond = edge.get("condition")
            key = (caller_id, callee_id, line, cond)
            node_id = site_nodes.get(key)
            if node_id:
                return node_id
            # 实例 id：符号 + 调用点行号；不同 caller 同行号等罕见场景追加序号保证唯一
            base = f"sym_{callee_id}_cs{line if line is not None else len(site_nodes) + 1}"
            node_id = base
            suffix = 2
            while node_id in used_node_ids:
                node_id = f"{base}_{suffix}"
                suffix += 1
            used_node_ids.add(node_id)
            site_desc = f"L{line} {cond}" if (line and cond) else (f"L{line}" if line else cond)
            chain_nodes.append(ChainNode(
                id=node_id,
                type=self._classify_symbol(sym),
                name=sym.name,
                file_path=sym.file_path,
                start_line=sym.start_line,
                end_line=sym.end_line,
                code_snippet=sym.code_snippet,
                annotations=getattr(sym, "annotations", None),
                framework_tags=getattr(sym, "framework_tags", None),
                implements_list=getattr(sym, "implements_list", None),
                extends_name=getattr(sym, "extends_name", None),
                signature=getattr(sym, "signature", None),
                unresolved_calls=json.loads(sym.unresolved_calls or "null"),
                branch_conditions=self._parse_branch_conditions(sym),
                description=getattr(sym, "description", None),
                call_condition=site_desc,
            ))
            site_nodes[key] = node_id
            return node_id

        chain_edges = []
        for edge_data in render_edges:
            caller_map_id = symbol_map.get(edge_data["caller_id"])
            pair = (edge_data["caller_id"], edge_data["callee_id"])
            if pair in multi_pairs:
                callee_map_id = _site_node(edge_data["caller_id"], edge_data["callee_id"], edge_data)
            else:
                callee_map_id = symbol_map.get(edge_data["callee_id"])
            if caller_map_id and callee_map_id:
                # 边描述：调用点行号 + 条件上下文（如 "L288 if db_ok and result.answer"）
                line = edge_data.get("call_site_line")
                cond = edge_data.get("condition")
                label = edge_data.get("label")
                if cond and line:
                    label = f"L{line} {cond}"
                elif cond or line:
                    label = cond or f"L{line}"
                chain_edges.append(ChainEdge(
                    source=caller_map_id,
                    target=callee_map_id,
                    call_type=edge_data.get("call_type", "direct"),
                    label=f"{len(far_sites[pair])} 处调用" if len(far_sites.get(pair, [])) > 1 else label,
                    sites=[{"file": (symbol_objs.get(pair[0]) or entry_symbol).file_path,
                            "line": site.get("call_site_line"), "condition": site.get("condition"),
                            "type": site.get("call_type")} for site in far_sites.get(pair, [edge_data])],
                ))
        for (_, callee_id, _, _), site_id in site_nodes.items():
            if callee_id in symbol_map:
                chain_edges.append(ChainEdge(source=site_id, target=symbol_map[callee_id],
                                             call_type="direct", label="方法定义"))
        chain_edges.extend(agg_edges)

        # 接口 -> 各实现类方法 的实现边（Dubbo RPC 等接口方法入口场景）
        for impl_symbol in impl_symbols:
            if impl_symbol.id in symbol_map and impl_symbol.id != entry_symbol.id:
                chain_edges.append(ChainEdge(
                    source=symbol_map[entry_symbol.id],
                    target=symbol_map[impl_symbol.id],
                    call_type="implements",
                    label=f"impl {impl_symbol.parent_name}",
                ))

        # --- 按调用顺序重排节点 ---
        # 主节点在前面的符号循环创建、调用点实例节点在边处理时懒创建，
        # 数组顺序 ≠ 调用顺序（同层节点的前端布局顺序取决于本数组）。
        # 重排规则：入口/实现类方法最前，其余按首次作为边 target 出现的顺序（= BFS 调用顺序）。
        entry_ids = {f"sym_{entry_symbol.id}"} | {f"sym_{s.id}" for s in impl_symbols}
        target_order: dict[str, int] = {}
        for i, e in enumerate(chain_edges):
            if e.target not in target_order:
                target_order[e.target] = i
        chain_nodes.sort(
            key=lambda n: -1 if n.id in entry_ids else target_order.get(n.id, len(target_order))
        )

        return ChainGraphResponse(nodes=chain_nodes, edges=chain_edges)

    @staticmethod
    def _field_of_accessor(method_name: str) -> str:
        """从访问器方法名提取字段名: setActivityName -> activityName"""
        for prefix in ("set", "get"):
            if method_name.startswith(prefix) and len(method_name) > len(prefix):
                rest = method_name[len(prefix):]
                return rest[0].lower() + rest[1:]
        if method_name.startswith("is") and len(method_name) > 2:
            rest = method_name[2:]
            return rest[0].lower() + rest[1:]
        return method_name

    async def _get_repo_local_path(self, repo_id: int) -> str | None:
        """查询仓库本地路径（读取类源码提取字段信息用）"""
        from app.models import Repo
        repo = await self.db.get(Repo, repo_id)
        return repo.local_path if repo else None

    @staticmethod
    async def _load_field_info(repo_local_path: str, file_path: str) -> dict[str, dict]:
        """读取类源码文件并解析字段声明，返回 {字段名: {"type": 类型, "desc": 描述}}

        描述来源：字段上方 Javadoc 块注释、行注释、@ApiModelProperty/@Schema 注解值。
        文件不存在/读取失败时返回空 dict（聚合明细降级为仅字段名）。
        """
        import asyncio
        from pathlib import Path

        source_file = Path(repo_local_path) / file_path
        try:
            source = await asyncio.to_thread(source_file.read_text, "utf-8")
        except (OSError, ValueError):
            return {}
        return ChainService._parse_class_fields(source)

    @staticmethod
    def _parse_class_fields(source: str) -> dict[str, dict]:
        """逐行解析类源码中的字段声明与关联描述

        识别形态:
          /** 活动名称 */          -> Javadoc 块注释（支持多行）
          // 活动名称              -> 行注释
          @ApiModelProperty("活动名称") / @Schema(description = "活动名称")
          private String activityName;   -> 字段（类型 + 名称）
        """
        fields: dict[str, dict] = {}
        pending_desc: str | None = None
        in_block = False
        block_lines: list[str] = []
        # 字段声明: (private|protected|public) [static] [final] Type name [= init];
        field_re = re.compile(
            r'^\s*(?:private|protected|public)\s+(?:static\s+)?(?:final\s+)?'
            r'(.+?)\s+(\w+)\s*(?:=[^;]*)?;\s*$'
        )
        # Swagger/OpenAPI 注解描述: @ApiModelProperty("xx") / value= / @Schema(description = "xx")
        anno_re = re.compile(
            r'@(?:ApiModelProperty|Schema)\s*\(\s*(?:value\s*=\s*|description\s*=\s*)?"([^"]+)"'
        )

        for line in source.splitlines():
            stripped = line.strip()

            if in_block:
                text = stripped.rstrip('*/').lstrip('*').strip()
                if text:
                    block_lines.append(text)
                if '*/' in stripped:
                    in_block = False
                    merged = ' '.join(block_lines)
                    if merged:
                        pending_desc = merged
                    block_lines = []
                continue

            if stripped.startswith('/**'):
                body = stripped[3:].rstrip('*/').lstrip('*').strip()
                if '*/' in stripped:  # 单行 Javadoc
                    if body:
                        pending_desc = body
                else:
                    in_block = True
                    block_lines = [body] if body else []
                continue

            anno = anno_re.search(stripped)
            if anno:
                pending_desc = anno.group(1)
                continue

            if stripped.startswith('//'):
                comment = stripped[2:].strip()
                if comment:
                    pending_desc = comment
                continue

            fm = field_re.match(line)
            if fm:
                fields[fm.group(2)] = {"type": fm.group(1), "desc": pending_desc}
                pending_desc = None

        return fields

    @staticmethod
    def _is_noise_edge(edge: dict, callee: Symbol | None) -> bool:
        """判定接口核心链路中的噪音边：构造器、日志方法、枚举转换"""
        if edge.get("call_type") == "constructor":
            return True
        if callee is None:
            return False
        if callee.name in NOISE_LOG_METHODS:
            return True
        if callee.name in NOISE_ENUM_CONVERT_METHODS and (callee.parent_name or "").endswith("Enum"):
            return True
        # 可观测框架 / 指标上报 / 基础设施获取器（配置化）
        pattern = _noise_pattern_re()
        if pattern is not None and pattern.search(callee.name):
            return True
        return False

    @staticmethod
    def _reachable_from(roots: list[int], edges: list[dict]) -> set[int]:
        """从根节点沿边计算可达集合（用于噪音过滤后剔除孤立节点）"""
        adjacency: dict[int, set[int]] = {}
        for e in edges:
            adjacency.setdefault(e["caller_id"], set()).add(e["callee_id"])
        reachable = set(roots)
        stack = list(roots)
        while stack:
            cur = stack.pop()
            for nxt in adjacency.get(cur, ()):
                if nxt not in reachable:
                    reachable.add(nxt)
                    stack.append(nxt)
        return reachable

    @staticmethod
    def _parse_branch_conditions(symbol: Symbol) -> list[dict] | None:
        """解析符号的分支条件 JSON（Spoon 提取的 if/case 规则逻辑）"""
        raw = getattr(symbol, "branch_conditions", None)
        if not raw:
            return None
        try:
            conds = json.loads(raw)
            return conds if isinstance(conds, list) and conds else None
        except (ValueError, TypeError):
            return None

    async def _resolve_interface_impls(self, symbol: Symbol) -> list[Symbol]:
        """接口方法 -> 所有实现类方法解析

        Dubbo RPC 等场景下端点入口是接口方法（无方法体，无出边），
        真正的调用链挂在实现类方法上。查找实现了该接口的每个类中的同名方法，
        返回全部（多实现场景每个实现类都下钻）。
        """
        if symbol.kind not in ("method", "abstract_method", "default_method"):
            return []
        if not symbol.parent_name:
            return []
        # 父类型必须是接口
        parent = (await self.db.execute(
            select(Symbol).where(
                Symbol.repo_id == symbol.repo_id,
                Symbol.name == symbol.parent_name,
                Symbol.file_path == symbol.file_path,
                Symbol.kind == "interface",
            )
        )).scalars().first()
        if not parent:
            return []
        # 查找实现该接口的类（implements_list 为逗号分隔字符串，用 LIKE 匹配）
        impl_classes = (await self.db.execute(
            select(Symbol).where(
                Symbol.repo_id == symbol.repo_id,
                Symbol.kind.in_(("class", "abstract_class")),
                Symbol.implements_list.ilike(f"%{parent.name}%"),
            )
        )).scalars().all()
        impl_methods = []
        for cls in impl_classes:
            # 精确校验 implements_list 包含该接口名（避免 LIKE 前缀误匹配）
            impls = [i.strip() for i in (cls.implements_list or "").split(",")]
            if parent.name not in impls:
                continue
            methods = list(await self.db.scalars(select(Symbol).where(
                Symbol.repo_id == symbol.repo_id, Symbol.file_path == cls.file_path,
                Symbol.parent_name == cls.name, Symbol.name == symbol.name,
                Symbol.kind.in_(("method", "default_method")),
            )))
            if symbol.signature:
                params = symbol.signature.partition("):")[0]
                methods = [m for m in methods if (m.signature or "").partition("):")[0] == params]
            if len(methods) == 1:
                impl_methods.append(methods[0])
        return impl_methods

    def _classify_symbol(self, symbol) -> str:
        """根据符号的框架标签和文件路径分类节点类型"""
        # 优先使用框架标签
        tags = getattr(symbol, "framework_tags", None) or ""
        if "spring_controller" in tags or "spring_endpoint" in tags:
            return "api"
        if "spring_service" in tags:
            return "service"
        if "mybatis_mapper" in tags:
            return "mapper"
        if "spring_feign" in tags:
            return "feign"

        # 回退到 kind 判断
        kind = getattr(symbol, "kind", "")
        if kind == "interface":
            return "interface"

        # 回退到文件路径
        name = symbol.name.lower()
        file_path = symbol.file_path.lower()

        if any(kw in file_path for kw in ["controller", "router", "handler", "view"]):
            return "api"
        if any(kw in file_path for kw in ["service", "logic", "biz"]):
            return "service"
        if any(kw in file_path for kw in ["dao", "repository", "mapper", "model"]):
            return "dao"
        if any(kw in file_path for kw in ["util", "helper", "common", "lib"]):
            return "util"
        return "service"

    async def _find_symbol_by_endpoint(self, endpoint: ApiEndpoint) -> Symbol | None:
        """当 symbol_id 无效时，通过 route_path 中的类名和方法名反查符号"""
        route_path = endpoint.route_path or ""
        class_name = endpoint.class_name or ""

        # 从 route_path 提取方法名: /lifecycle/FlowHotDeployer/start -> start
        # /bean/ProcessEngineAutoConfiguration/processEngine -> processEngine
        # /extension/ClassOutput/EXT_CLASS_OUTPUT_CODE -> 按类名查找
        parts = route_path.strip("/").split("/")
        method_name = parts[-1] if len(parts) >= 3 else None

        # URL 风格命名转 camelCase 候选: full-reduction-lottery -> fullReductionLottery
        def _to_camel(s: str) -> str:
            segs = [w for w in re.split(r"[-_]", s) if w]
            return segs[0] + "".join(w[:1].upper() + w[1:] for w in segs[1:]) if segs else s

        method_candidates: list[str] = []
        if method_name:
            method_candidates.append(method_name)
            camel = _to_camel(method_name)
            if camel != method_name:
                method_candidates.append(camel)

        if not class_name and not method_name:
            return None

        async def unique(stmt):
            matches = list(await self.db.scalars(stmt.limit(2)))
            return matches[0] if len(matches) == 1 else None

        # 策略1: 类名 + 方法名精确匹配（优先用 parent_name）
        if class_name and method_name:
            stmt = select(Symbol).where(
                and_(
                    Symbol.repo_id == endpoint.repo_id,
                    Symbol.name.in_(method_candidates),
                    Symbol.parent_name == class_name,
                )
            )
            sym = await unique(stmt)
            if sym:
                return sym

            # 回退：file_path 包含类名
            stmt = select(Symbol).where(
                and_(
                    Symbol.repo_id == endpoint.repo_id,
                    Symbol.name.in_(method_candidates),
                    Symbol.file_path.contains(class_name),
                )
            )
            sym = await unique(stmt)
            if sym:
                return sym

        # 策略2: 只按类名查找类符号，然后找其方法
        if class_name:
            # 先找类
            stmt = select(Symbol).where(
                and_(
                    Symbol.repo_id == endpoint.repo_id,
                    Symbol.name == class_name,
                    Symbol.kind.in_(["class", "abstract_class", "interface"]),
                )
            )
            class_sym = await unique(stmt)
            if class_sym:
                # 如果 endpoint 是 Bean/ExtensionPoint 等，类本身就是入口
                if endpoint.framework in ("spring_bean", "spring_lifecycle", "spring_event", "spring_scheduled", "extension_point"):
                    return class_sym
                # 否则找类中的方法
                if method_name:
                    stmt = select(Symbol).where(
                        and_(
                            Symbol.repo_id == endpoint.repo_id,
                            Symbol.name.in_(method_candidates),
                            Symbol.file_path == class_sym.file_path,
                            Symbol.kind.in_(["method", "function", "abstract_method"]),
                        )
                    )
                    sym = await unique(stmt)
                    if sym:
                        return sym

        # 策略3: 只按方法名 + 注解匹配
        if method_name:
            stmt = select(Symbol).where(
                and_(
                    Symbol.repo_id == endpoint.repo_id,
                    Symbol.name.in_(method_candidates),
                    Symbol.kind.in_(["method", "function", "abstract_method"]),
                )
            )
            result = await self.db.execute(stmt)
            symbols = result.scalars().all()
            if len(symbols) == 1:
                return symbols[0]
            # 多个同名方法时，用 class_name 过滤文件路径
            if class_name and len(symbols) > 1:
                matches = [s for s in symbols if class_name in (s.file_path or "")]
                return matches[0] if len(matches) == 1 else None

        return None
