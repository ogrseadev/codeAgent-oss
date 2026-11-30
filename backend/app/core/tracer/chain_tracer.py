from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models import CallEdge, Symbol
from collections import defaultdict
from sqlalchemy.orm import load_only


class ChainTracer:
    """调用链追踪器 - 从 API 入口出发 BFS 追踪调用链"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.depth_limited = False
        self.node_limited = False

    async def trace(
        self,
        entry_symbol_id: int | list[int],
        repo_id: int,
        max_depth: int = 10,
        max_nodes: int = 50,
    ) -> tuple[list[int], list[dict]]:
        """
        从入口符号（支持多个，如接口的多个实现类方法）出发，BFS 追踪调用链
        返回: (节点ID列表, 边数据列表)

        同一调用方的出边按「调用点在调用方源码中的出现位置」排序，
        保证同层兄弟节点按代码顺序展示（如 toEntity 先于 createActivity）。
        """
        entry_ids = entry_symbol_id if isinstance(entry_symbol_id, list) else [entry_symbol_id]

        visited = dict.fromkeys(entry_ids[:max_nodes])
        frontier = list(visited)
        edges = []
        self.node_limited = len(entry_ids) > len(visited)
        self.depth_limited = False
        for depth in range(max_depth + 1):
            if not frontier:
                break
            following = []
            for offset in range(0, len(frontier), 400):
                callers = frontier[offset:offset + 400]
                rows = await self.db.scalars(
                    select(CallEdge).where(CallEdge.repo_id == repo_id, CallEdge.caller_id.in_(callers))
                    .order_by(CallEdge.caller_id, CallEdge.id)
                )
                grouped = defaultdict(list)
                fallback_ids = set()
                for edge in rows:
                    grouped[edge.caller_id].append(edge)
                    if edge.call_site_line is None and depth < max_depth:
                        fallback_ids.update((edge.caller_id, edge.callee_id))
                symbols = {}
                ids = list(fallback_ids)
                for start in range(0, len(ids), 400):
                    batch = await self.db.scalars(select(Symbol).options(load_only(
                        Symbol.name, Symbol.code_snippet, Symbol.parent_name, Symbol.start_line
                    )).where(Symbol.repo_id == repo_id, Symbol.id.in_(ids[start:start + 400])))
                    symbols.update((s.id, s) for s in batch)
                for caller in callers:
                    outgoing = grouped[caller]
                    if caller in symbols:
                        outgoing.sort(key=lambda e: (
                            e.call_site_line is None,
                            e.call_site_line or self._call_position(symbols[caller], symbols.get(e.callee_id))
                        ))
                    else:
                        outgoing.sort(key=lambda e: e.call_site_line or 0)
                    for edge in outgoing:
                        if edge.callee_id not in visited:
                            if depth == max_depth:
                                self.depth_limited = True
                                continue
                            if len(visited) >= max_nodes:
                                self.node_limited = True
                                continue
                            visited[edge.callee_id] = None
                            following.append(edge.callee_id)
                        edges.append({
                            "caller_id": caller, "callee_id": edge.callee_id,
                            "call_type": edge.call_type, "call_site_line": edge.call_site_line,
                            "condition": edge.condition, "label": edge.label, "depth": depth,
                        })
            frontier = following
        return list(visited), edges

    @staticmethod
    def _call_position(caller: Symbol, callee: Symbol | None) -> int:
        """调用点在调用方源码片段中的位置（用于兄弟节点按代码顺序展示）

        - 方法调用: 查找 name( 首次出现（从方法体开始，跳过签名行避免自匹配）
        - 构造调用: 查找 new ClassName(
        - 未找到（片段截断等）: 排在已找到的之后，按被调方起始行兜底
        """
        if callee is None:
            return 10**9
        snippet = caller.code_snippet or ""
        # 从方法体开始搜索，排除签名行的自匹配（如 createActivity( 声明）
        body_start = snippet.find("{")
        search_from = body_start + 1 if body_start >= 0 else 0

        if callee.name == "<init>":
            pos = snippet.find(f"new {callee.parent_name}(", search_from) if callee.parent_name else -1
        else:
            pos = snippet.find(f"{callee.name}(", search_from)
            if pos < 0:
                pos = snippet.find(callee.name, search_from)
        if pos >= 0:
            return pos
        # 未命中：排到最后，按被调方起始行稳定兜底
        return 10**9 + (callee.start_line or 0)
