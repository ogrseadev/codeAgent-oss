"""实时探索分析服务（路线3：LLM Agentic 探索）

LLM 作为主导者，通过工具在解析产物与源码中自由探索，回答开放式问题。
与路线4（功能流程切片）互补：切片管"可复现的流程提取"，本服务管"自由问答与推理"。

工具集（全部基于解析产物 + 仓库源码，只读）：
- search_endpoints / search_symbols / search_code：检索定位
- read_symbol / read_file：读源码事实
- get_callers / get_callees：沿调用图上下游跳转

事件流（供 WebSocket 层逐条推送）：
  {"type": "step",  "tool": ..., "args": ..., "summary": ...}  每次工具调用
  {"type": "chunk", "content": ...}                            最终回答分片
  {"type": "done"}                                             结束
"""
import json
from pathlib import Path
from typing import AsyncGenerator

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool as lc_tool
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logger import get_logger
from app.models import ApiEndpoint, CallEdge, Repo, Symbol
from app.services.llm_service import LLMService
from app.services.stats_service import record_llm_usage

logger = get_logger("explore_service")

# Agent 循环上限（防失控）
MAX_AGENT_ITERS = 10
# 单次工具返回的最大字符数（控制上下文体积）
MAX_TOOL_RESULT_CHARS = 2000
# 工具返回条数上限
MAX_TOOL_ITEMS = 10
# read_file 单次最大行数
MAX_READ_LINES = 150

SYSTEM_PROMPT = """你是一个代码架构分析专家，正在通过工具实时探索代码库，回答用户关于功能实现与架构的问题。

可用工具：
- get_feature_flow：按功能描述直接生成确定性流程切片（入口/执行步骤/模块交互），"某功能流程/链路是怎样的"类问题优先使用
- search_endpoints：按关键词搜索 API 入口（路由路径/类名/接口描述）
- search_symbols：按名称/签名/描述搜索类、方法等符号
- read_symbol：读取符号（类/方法）的完整源码
- get_callees / get_callers：查看某符号的下游被调 / 上游调用方
- search_code：在代码内容中全文搜索关键词
- read_file：按文件相对路径 + 行范围读取源码

工作方式：
1. 先用 search_endpoints / search_symbols 定位与问题相关的入口或核心类
2. 沿 get_callees 逐层深入，关键节点用 read_symbol 读源码确认事实
3. 只陈述工具返回的事实，禁止臆造不存在的类、方法、字段或调用关系；无法确定时明确说"未在代码中确认"
4. 探索充分后给出最终回答

最终回答格式（Markdown，中文）：
## 功能流程
按执行顺序分步骤（1. 2. 3. ...）描述，每步注明 类名#方法名（文件:行号）
## 数据流转
说明关键数据实体如何流转、在哪里持久化（表/缓存/MQ）
## 模块交互
说明涉及哪些模块/服务，交互方式（直接调用/HTTP/MQ/依赖注入）
如某章节无相关内容可省略该章节。"""


class ExploreService:
    """实时探索分析服务（一次问答一个实例）"""

    def __init__(self, db: AsyncSession, repo_ids: list[int]):
        self.db = db
        self.repo_ids = repo_ids
        self.llm = LLMService()
        self._repo_paths: dict[int, str] = {}

    async def explore(self, question: str) -> AsyncGenerator[dict, None]:
        """执行探索问答，异步产出事件流"""
        # 仓库本地路径（read_file 工具用）
        rows = (await self.db.execute(
            select(Repo).where(Repo.id.in_(self.repo_ids))
        )).scalars().all()
        self._repo_paths = {r.id: r.local_path for r in rows if r.local_path}

        tools = self._build_tools()
        tool_map = {t.name: t for t in tools}
        llm_with_tools = self.llm.llm.bind_tools(tools)

        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=question),
        ]

        final_content = ""
        for i in range(MAX_AGENT_ITERS):
            response = await llm_with_tools.ainvoke(messages)
            await record_llm_usage(
                "explore", getattr(response, "usage_metadata", None), settings.LLM_MODEL,
            )
            messages.append(response)

            if not response.tool_calls:
                final_content = response.content or ""
                break

            for call in response.tool_calls:
                name, args = call["name"], call["args"]
                logger.info(f"探索工具调用, iter={i}, tool={name}, args={args}")
                try:
                    result = await tool_map[name].ainvoke(args)
                    result_text = str(result)
                except Exception as e:
                    result_text = f"工具执行失败: {e}"
                    logger.warning(f"探索工具异常, tool={name}, error={e}")
                yield {
                    "type": "step",
                    "tool": name,
                    "args": {k: v for k, v in args.items()},
                    "summary": result_text[:120],
                }
                messages.append(ToolMessage(
                    content=result_text[:MAX_TOOL_RESULT_CHARS],
                    tool_call_id=call["id"],
                ))
        else:
            if not final_content:
                final_content = "已达到最大探索步数，请基于以上探索结果缩小问题范围后重试。"

        # 最终回答分片推送（回答已在循环内生成，切片仅为流式体验）
        for j in range(0, len(final_content), 30):
            yield {"type": "chunk", "content": final_content[j:j + 30]}
        yield {"type": "done"}

    # ===== 工具集 =====

    def _build_tools(self) -> list:
        service = self

        def _fmt_symbol(s: Symbol) -> str:
            sig = f" | 签名: {s.signature}" if s.signature else ""
            desc = f" | {s.description[:60]}" if s.description else ""
            return (
                f"[id={s.id}] {s.kind} {s.parent_name + '#' if s.parent_name else ''}{s.name}"
                f" | {s.file_path}:{s.start_line}{sig}{desc}"
            )

        @lc_tool
        async def get_feature_flow(query: str) -> str:
            """按功能描述做确定性流程切片：匹配功能入口，沿调用图还原执行步骤、数据实体与模块交互关系。
            适合"某功能的流程/链路/实现逻辑是怎样的"类问题，优先于手动逐跳追踪。"""
            from app.services.feature_flow_service import FeatureFlowService
            svc = FeatureFlowService(service.db)
            try:
                built = await svc.build_slice(service.repo_ids, query, anchor_limit=2)
            except ValueError as e:
                return f"切片未命中: {e}"
            except Exception as e:
                logger.warning(f"Agent 功能流程切片异常: {e}")
                return f"切片失败: {e}"
            return FeatureFlowService.slice_to_text(built["anchors"], built["slice"])

        @lc_tool
        async def search_endpoints(keyword: str) -> str:
            """按关键词搜索 API 入口（HTTP 路由）。输入关键词，返回匹配的入口列表（含符号 id 可继续追踪）。"""
            kw = f"%{keyword}%"
            rows = (await service.db.execute(
                select(ApiEndpoint)
                .where(
                    ApiEndpoint.repo_id.in_(service.repo_ids),
                    or_(
                        ApiEndpoint.route_path.like(kw),
                        ApiEndpoint.class_name.like(kw),
                        ApiEndpoint.description.like(kw),
                    ),
                )
                .limit(MAX_TOOL_ITEMS)
            )).scalars().all()
            if not rows:
                return "未找到匹配的 API 入口"
            lines = []
            for ep in rows:
                lines.append(
                    f"[symbol_id={ep.symbol_id}] {ep.http_method or ''} {ep.route_path or ''}"
                    f" | {ep.class_name or ''} | {ep.description or ''}"
                )
            return "\n".join(lines)

        @lc_tool
        async def search_symbols(keyword: str) -> str:
            """按关键词搜索代码符号（类/方法/接口的名称、签名、文档描述）。返回符号列表及 id。"""
            kw = f"%{keyword}%"
            rows = (await service.db.execute(
                select(Symbol)
                .where(
                    Symbol.repo_id.in_(service.repo_ids),
                    or_(
                        Symbol.name.like(kw),
                        Symbol.parent_name.like(kw),
                        Symbol.signature.like(kw),
                        Symbol.description.like(kw),
                    ),
                )
                .limit(MAX_TOOL_ITEMS)
            )).scalars().all()
            if not rows:
                return "未找到匹配的符号"
            return "\n".join(_fmt_symbol(s) for s in rows)

        @lc_tool
        async def read_symbol(symbol_id: int) -> str:
            """读取符号（类/方法）的完整源码与元信息。输入 search 结果中的符号 id。"""
            s = await service.db.get(Symbol, symbol_id)
            if not s or s.repo_id not in service.repo_ids:
                return "符号不存在"
            parts = [
                f"{s.kind} {s.parent_name + '#' if s.parent_name else ''}{s.name}",
                f"位置: {s.file_path}:{s.start_line}-{s.end_line}",
            ]
            if s.signature:
                parts.append(f"签名: {s.signature}")
            if s.annotations:
                parts.append(f"注解: {s.annotations}")
            if s.description:
                parts.append(f"文档: {s.description[:200]}")
            if s.code_snippet:
                parts.append(f"源码:\n{s.code_snippet[:MAX_TOOL_RESULT_CHARS]}")
            return "\n".join(parts)

        @lc_tool
        async def get_callees(symbol_id: int) -> str:
            """查看某符号调用的下游符号（沿调用链向下追踪）。返回被调方列表及 id。"""
            edges = (await service.db.execute(
                select(CallEdge)
                .where(CallEdge.repo_id.in_(service.repo_ids), CallEdge.caller_id == symbol_id)
                .limit(MAX_TOOL_ITEMS + 5)
            )).scalars().all()
            if not edges:
                return "该符号无下游调用记录"
            lines = []
            for e in edges[:MAX_TOOL_ITEMS]:
                s = await service.db.get(Symbol, e.callee_id)
                if s:
                    lines.append(f"-> ({e.call_type}) {_fmt_symbol(s)}")
            return "\n".join(lines) if lines else "下游符号信息缺失"

        @lc_tool
        async def get_callers(symbol_id: int) -> str:
            """查看调用某符号的上游符号（沿调用链向上回溯）。返回调用方列表及 id。"""
            edges = (await service.db.execute(
                select(CallEdge)
                .where(CallEdge.repo_id.in_(service.repo_ids), CallEdge.callee_id == symbol_id)
                .limit(MAX_TOOL_ITEMS + 5)
            )).scalars().all()
            if not edges:
                return "该符号无上游调用记录"
            lines = []
            for e in edges[:MAX_TOOL_ITEMS]:
                s = await service.db.get(Symbol, e.caller_id)
                if s:
                    lines.append(f"<- ({e.call_type}) {_fmt_symbol(s)}")
            return "\n".join(lines) if lines else "上游符号信息缺失"

        @lc_tool
        async def search_code(keyword: str) -> str:
            """在代码内容中全文搜索关键词（用于查找 SQL、配置项、字符串字面量等）。返回命中位置。"""
            kw = f"%{keyword}%"
            rows = (await service.db.execute(
                select(Symbol)
                .where(
                    Symbol.repo_id.in_(service.repo_ids),
                    Symbol.code_snippet.like(kw),
                )
                .limit(8)
            )).scalars().all()
            if not rows:
                return "代码内容中未找到该关键词"
            lines = []
            for s in rows:
                snippet = s.code_snippet or ""
                idx = snippet.find(keyword)
                start = max(0, idx - 80)
                excerpt = snippet[start:idx + 120].replace("\n", " ")
                lines.append(f"[id={s.id}] {s.file_path}:{s.start_line} | ...{excerpt}...")
            return "\n".join(lines)

        @lc_tool
        async def read_file(file_path: str, start_line: int = 1, end_line: int = 200) -> str:
            """按仓库相对路径读取源文件的指定行范围（start_line/end_line，单次最多 150 行）。"""
            end_line = min(end_line, start_line + MAX_READ_LINES - 1)
            for root in service._repo_paths.values():
                base = Path(root).resolve()
                candidate = (base / file_path).resolve()
                # 防路径穿越：必须位于仓库目录内
                if not str(candidate).startswith(str(base)) or not candidate.is_file():
                    continue
                try:
                    lines = candidate.read_text(encoding="utf-8", errors="replace").splitlines()
                except Exception as e:
                    return f"文件读取失败: {e}"
                chunk = lines[start_line - 1:end_line]
                numbered = [f"{start_line + i}: {line}" for i, line in enumerate(chunk)]
                return "\n".join(numbered) if numbered else "指定行范围无内容"
            return "文件不存在于所选仓库中"

        return [
            get_feature_flow, search_endpoints, search_symbols, read_symbol,
            get_callees, get_callers, search_code, read_file,
        ]
