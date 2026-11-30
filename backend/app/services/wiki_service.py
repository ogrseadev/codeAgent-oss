from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models import WikiDocument, ApiEndpoint
from app.services.llm_service import LLMService
from app.services.chain_service import ChainService
from app.schemas import WikiResponse, ChainGraphResponse

# 单节点代码片段截断长度，避免链路过长撑爆 LLM 上下文
MAX_SNIPPET_LEN = 1500
# 参与上下文的最大节点数
MAX_CONTEXT_NODES = 30


class WikiService:
    """Wiki 文档生成服务 - 基于接口调用链路图生成文档"""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.llm = LLMService()
        self.chain_service = ChainService(db)

    async def generate_wiki(self, api_endpoint_id: int) -> WikiDocument | None:
        """为接口生成 Wiki 文档（基于完整调用链路图）"""
        endpoint = await self.db.get(ApiEndpoint, api_endpoint_id)
        if not endpoint:
            return None

        # 构建完整链路图（含入口节点、下游节点与调用边）
        graph = await self.chain_service.build_chain_graph(api_endpoint_id)
        if not graph:
            return None

        # 入口节点（build_chain_graph 已回填 endpoint.symbol_id）
        entry_node = next(
            (n for n in graph.nodes if n.id == f"sym_{endpoint.symbol_id}"),
            graph.nodes[0] if graph.nodes else None,
        )

        api_info = self._build_api_info(endpoint, entry_node)
        chain_context = self._build_chain_context(graph, entry_node)

        # 调用 LLM 生成文档
        content = await self.llm.generate_wiki(api_info, chain_context)

        # 获取当前最新版本号
        result = await self.db.execute(
            select(WikiDocument)
            .where(WikiDocument.api_endpoint_id == api_endpoint_id)
            .order_by(WikiDocument.version.desc())
            .limit(1)
        )
        latest = result.scalar_one_or_none()
        version = (latest.version + 1) if latest else 1

        wiki = WikiDocument(
            repo_id=endpoint.repo_id,
            api_endpoint_id=api_endpoint_id,
            content=content,
            version=version,
        )
        self.db.add(wiki)
        await self.db.commit()
        await self.db.refresh(wiki)
        return wiki

    def _build_api_info(self, endpoint: ApiEndpoint, entry_node) -> str:
        """构建接口基础信息（用于出入参分析）"""
        parts = [
            f"接口路径: {endpoint.route_path or 'N/A'}",
            f"HTTP 方法: {endpoint.http_method or 'N/A'}",
            f"接口描述: {endpoint.description or 'N/A'}",
        ]
        if endpoint.class_name:
            parts.append(f"所属类: {endpoint.class_name}")
        if endpoint.framework:
            parts.append(f"来源框架: {endpoint.framework}")

        if entry_node:
            parts.append(f"处理函数: {entry_node.name}")
            parts.append(
                f"文件位置: {entry_node.file_path}:{entry_node.start_line}-{entry_node.end_line}"
            )
            if entry_node.signature:
                parts.append(f"方法签名: {entry_node.signature}")
            if entry_node.annotations:
                parts.append(f"注解: {entry_node.annotations}")
            parts.append(f"代码片段:\n```\n{self._clip(entry_node.code_snippet)}\n```")

        return "\n".join(parts)

    def _build_chain_context(self, graph: ChainGraphResponse, entry_node) -> str:
        """基于链路图构建上下文：节点清单 + 调用关系"""
        if not graph.nodes:
            return "无已知调用链路。"

        node_map = {n.id: n for n in graph.nodes}
        entry_id = entry_node.id if entry_node else None

        # 节点清单（跳过入口节点，限制数量）
        node_lines = []
        for node in graph.nodes:
            if node.id == entry_id:
                continue
            if len(node_lines) >= MAX_CONTEXT_NODES:
                node_lines.append(f"...（其余 {len(graph.nodes) - 1 - len(node_lines)} 个节点已省略）")
                break
            line = (
                f"- {node.name} [类型: {node.type}] "
                f"({node.file_path}:{node.start_line})"
            )
            if node.signature:
                line += f" 签名: {node.signature}"
            node_lines.append(
                line + f"\n  代码:\n  ```\n  {self._clip(node.code_snippet)}\n  ```"
            )

        # 调用关系（用节点名表示，便于 LLM 理解执行顺序）
        edge_lines = []
        for edge in graph.edges:
            source = node_map.get(edge.source)
            target = node_map.get(edge.target)
            if not source or not target:
                continue
            label = f"（{edge.label}）" if edge.label else ""
            edge_lines.append(
                f"- {source.name} -> {target.name} [调用方式: {edge.call_type}]{label}"
            )

        sections = []
        if node_lines:
            sections.append("链路节点清单：\n" + "\n".join(node_lines))
        if edge_lines:
            sections.append("调用关系：\n" + "\n".join(edge_lines))
        if not sections:
            return "该接口无下游调用，仅包含入口处理函数。"
        return "\n\n".join(sections)

    @staticmethod
    def _clip(snippet: str | None) -> str:
        """截断代码片段"""
        if not snippet:
            return "N/A"
        if len(snippet) <= MAX_SNIPPET_LEN:
            return snippet
        return snippet[:MAX_SNIPPET_LEN] + "\n...（已截断）"
