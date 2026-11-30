from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.runnables.history import RunnableWithMessageHistory
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import func, select, update
from app.models import Symbol, ApiEndpoint, CallEdge, Conversation, ChatMessageRecord, WikiDocument
from app.config import settings
from app.core.logger import get_logger
from app.services.qa_memory_service import (
    QaMatch, find_reusable_answer, find_similar_qa,
    format_reference_context, iter_answer_chunks,
)
from typing import AsyncGenerator
import re

logger = get_logger("chat_service")


# 内存中的会话历史存储（键: conversation_id -> InMemoryChatMessageHistory）
_session_histories: dict[str, InMemoryChatMessageHistory] = {}


def _get_session_history(conversation_id: str) -> InMemoryChatMessageHistory:
    """获取或创建内存中的会话历史"""
    if conversation_id not in _session_histories:
        _session_histories[conversation_id] = InMemoryChatMessageHistory()
    return _session_histories[conversation_id]


def clear_session_history(conversation_id: str) -> None:
    """清除指定会话的内存历史"""
    _session_histories.pop(conversation_id, None)


def _escape_template_braces(text: str) -> str:
    """转义文本中的花括号，避免被 LangChain ChatPromptTemplate 解析为模板变量

    代码上下文中常见 #{param}（MyBatis）、{key}（JSON/日志模板）等内容，
    若不转义会导致 "Invalid variable name" 错误。
    """
    return text.replace("{", "{{").replace("}", "}}")


def load_history_from_records(records: list[ChatMessageRecord], conversation_id: str) -> None:
    """从数据库记录加载历史到内存"""
    session_key = str(conversation_id)
    history = _get_session_history(session_key)
    for rec in records:
        if rec.role == "user":
            history.add_message(HumanMessage(content=rec.content))
        elif rec.role == "assistant":
            history.add_message(AIMessage(content=rec.content))


class ChatService:
    """基于 LangChain 的链路图智能问答服务

    特性:
    - 历史记忆: 基于 LangChain RunnableWithMessageHistory 自动管理对话上下文
    - 自进化: 根据用户反馈(positive/negative)动态调整 system prompt，强化高质量回答模式
    - 链路图上下文: 从数据库获取真实调用链路数据注入 prompt
    - 持久化: 对话历史同步写入数据库，支持跨会话恢复
    """

    def __init__(self, db: AsyncSession = None):
        self.db = db
        self.llm = ChatOpenAI(
            model=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_API_BASE,
            max_tokens=settings.LLM_MAX_TOKENS,
            temperature=settings.LLM_TEMPERATURE,
            streaming=True,
            stream_usage=True,
        )

    async def ensure_conversation(
        self,
        conversation_id: int | None,
        api_endpoint_id: int | None = None,
        title: str | None = None,
    ) -> int | None:
        """确保存在一个可用会话并返回其 ID。

        前端未显式创建会话时（首次直接提问），conversation_id 为 None，
        若不兜底创建，消息将不落库 —— 这会导致统计（会话数/消息数/提问数）
        与自进化摘要全部失效。因此这里统一保证返回一个有效会话 ID。
        """
        if not self.db:
            return conversation_id

        if conversation_id:
            conv = await self.db.get(Conversation, conversation_id)
            if conv and conv.is_active:
                return conv.id
            # 传入的会话不存在或已软删除，继续走新建分支，避免消息丢失

        repo_id = None
        if api_endpoint_id:
            endpoint = await self.db.get(ApiEndpoint, api_endpoint_id)
            repo_id = endpoint.repo_id if endpoint else None

        conv = Conversation(
            title=(title or "新会话")[:255],
            api_endpoint_id=api_endpoint_id,
            repo_id=repo_id,
        )
        self.db.add(conv)
        await self.db.commit()
        await self.db.refresh(conv)
        logger.info(
            f"自动创建会话, conversation_id={conv.id}, api_endpoint_id={api_endpoint_id}"
        )
        return conv.id

    async def lookup_reusable_answer(
        self,
        question: str,
        api_endpoint_id: int | None = None,
    ) -> QaMatch | None:
        """历史问答复用：在当前接口的历史问答中检索高相似问题

        命中即由 replay_history_answer 直接回放答案，不再调用 LLM。
        检索失败时静默回退到 LLM 链路，不影响正常问答。
        """
        if not self.db or not settings.QA_MEMORY_ENABLED:
            return None
        try:
            match = await find_reusable_answer(self.db, question, api_endpoint_id)
        except Exception as e:
            logger.warning(f"历史问答检索失败，回退 LLM: {e}")
            return None

        if match:
            logger.info(
                f"命中历史问答, scope={match.scope}, score={match.score}, "
                f"来源会话={match.conversation_id}, 来源消息={match.message_id}"
            )
        return match

    async def replay_history_answer(
        self,
        question: str,
        conversation_id: int | None,
        match: QaMatch,
    ) -> AsyncGenerator[str, None]:
        """回放命中的历史答案：分片输出 + 落库 + 写入内存历史（与 LLM 链路等价）"""
        for piece in iter_answer_chunks(match.answer):
            yield piece

        if self.db and conversation_id:
            await self._persist_messages(conversation_id, question, match.answer)

        session_key = str(conversation_id) if conversation_id else "default"
        session_history = _get_session_history(session_key)
        session_history.add_message(HumanMessage(content=question))
        session_history.add_message(AIMessage(content=match.answer))

    async def _build_history_reference(
        self,
        question: str,
        api_endpoint_id: int | None,
        conversation_id: int | None,
    ) -> str:
        """全局兜底：检索整个服务的相似历史问答，作为参考上下文注入 prompt

        排除当前会话——其内容已在 LangChain 历史记忆中，重复注入只会挤占上下文。
        """
        if not self.db or not settings.QA_MEMORY_ENABLED:
            return ""
        try:
            matches = await find_similar_qa(
                self.db, question, api_endpoint_id,
                scope="global",
                limit=settings.QA_CONTEXT_MAX_ITEMS,
                exclude_conversation_id=conversation_id,
            )
        except Exception as e:
            logger.warning(f"全局历史问答检索失败: {e}")
            return ""

        if matches:
            logger.info(
                f"全局历史问答参考命中 {len(matches)} 条, "
                f"最高相似度={matches[0].score}, 来源会话={matches[0].conversation_id}"
            )
        return format_reference_context(matches)

    async def chat_stream(
        self,
        question: str,
        api_endpoint_id: int = None,
        conversation_id: int = None,
        history: list[dict] = None,
    ) -> AsyncGenerator[str, None]:
        """基于链路图上下文的流式问答，支持历史记忆和自进化"""
        # 构建链路图上下文
        chain_context = ""
        if api_endpoint_id and self.db:
            chain_context = await self._build_context(api_endpoint_id)

        # 构建自进化 system prompt
        evolution_hint = ""
        if conversation_id and self.db:
            evolution_hint = await self._build_evolution_hint(conversation_id)

        # 本接口未命中历史答案时，检索整个服务的相似问答作为参考
        history_reference = await self._build_history_reference(
            question, api_endpoint_id, conversation_id,
        )

        system_content = (
            "你是一个专业的代码分析助手，擅长分析代码调用链路和架构设计。\n"
            "用户正在查看一个代码调用链路图，请基于链路图上下文和接口文档（Wiki）回答问题。\n\n"
            "回答要求：\n"
            "1. 引用具体的函数名、文件路径和代码片段来支撑你的分析\n"
            "2. 如果涉及调用链路，按调用顺序逐步说明\n"
            "3. 对于复杂逻辑，给出清晰的分层解释\n"
            "4. 如果发现潜在问题（如循环依赖、过长调用链），主动指出\n"
            "5. 回答\"接口流程\"类问题时，按 入口 → 逐层调用 的顺序梳理完整执行路径\n"
            "6. 回答\"执行细节\"类问题时，结合上下文中的代码片段说明关键逻辑、参数与异常处理\n"
            "7. 优先依据提供的接口文档与链路上下文作答；上下文未覆盖的内容明确说明未知，不要臆造代码细节\n"
        )

        if chain_context:
            system_content += f"\n当前链路图上下文：\n{_escape_template_braces(chain_context)}\n"

        if evolution_hint:
            system_content += f"\n基于历史对话的自我改进指引：\n{_escape_template_braces(evolution_hint)}\n"

        if history_reference:
            system_content += (
                "\n以下是系统历史会话中与本问题相似的其他问答（相似度由检索给出，"
                "可能来自不同接口或不同版本的代码，仅供参考，须结合当前链路上下文判断适用性）：\n"
                f"{_escape_template_braces(history_reference)}\n"
            )

        # 使用 LangChain ChatPromptTemplate 构建 prompt
        prompt = ChatPromptTemplate.from_messages([
            ("system", system_content),
            MessagesPlaceholder(variable_name="history"),
            ("human", "{question}"),
        ])

        # 构建链式调用: prompt -> llm（直接流式输出消息 chunk，便于采集 usage）
        chain = prompt | self.llm

        # 包装为带历史记忆的链
        session_key = str(conversation_id) if conversation_id else "default"
        chain_with_history = RunnableWithMessageHistory(
            chain,
            _get_session_history,
            input_messages_key="question",
            history_messages_key="history",
        )

        # 如果内存中没有历史但传入了 history 参数（兼容前端），预填充
        session_history = _get_session_history(session_key)
        if len(session_history.messages) == 0 and history:
            for msg in history[-20:]:
                if msg.get("role") == "user":
                    session_history.add_message(HumanMessage(content=msg.get("content", "")))
                elif msg.get("role") == "assistant":
                    session_history.add_message(AIMessage(content=msg.get("content", "")))

        # 流式调用（chunk 为 AIMessageChunk，最后一个携带 usage_metadata）
        full_response = ""
        last_usage = None

        # 调试：打印发送给 LLM 的完整入参（system prompt + 历史 + 当前问题）
        try:
            prompt_value = await prompt.ainvoke({
                "question": question,
                "history": session_history.messages,
            })
            logger.info(
                "[LLM 入参] model=%s, temperature=%s, max_tokens=%s, 消息数=%d",
                settings.LLM_MODEL, settings.LLM_TEMPERATURE, settings.LLM_MAX_TOKENS,
                len(prompt_value.messages),
            )
            for i, msg in enumerate(prompt_value.messages):
                content = msg.content if isinstance(msg.content, str) else str(msg.content)
                logger.info(
                    "[LLM 入参] messages[%d] role=%s, 长度=%d:\n%s",
                    i, getattr(msg, "type", msg.__class__.__name__), len(content), content,
                )
        except Exception as e:
            logger.warning(f"[LLM 入参] 打印失败: {e}")

        async for chunk in chain_with_history.astream(
            {"question": question},
            config={"configurable": {"session_id": session_key}},
        ):
            content = chunk.content if isinstance(chunk.content, str) else ""
            if content:
                full_response += content
                yield content
            if getattr(chunk, "usage_metadata", None):
                last_usage = chunk.usage_metadata

        # 记录本次问答的 token 消耗（统计用）
        from app.services.stats_service import record_llm_usage
        await record_llm_usage("chat", last_usage, settings.LLM_MODEL)

        # 持久化消息到数据库
        if self.db and conversation_id:
            await self._persist_messages(conversation_id, question, full_response)

        # 自进化：更新会话摘要
        if self.db and conversation_id:
            await self._maybe_update_summary(conversation_id)

    async def _build_context(self, api_endpoint_id: int) -> str:
        """从数据库获取真实链路图上下文"""
        if not self.db:
            return f"接口 ID: {api_endpoint_id}，相关代码链路上下文将在此加载。"

        endpoint = await self.db.get(ApiEndpoint, api_endpoint_id)
        if not endpoint:
            return ""

        symbol = await self.db.get(Symbol, endpoint.symbol_id)
        if not symbol:
            return ""

        context_parts = [
            "## API 入口\n",
            f"- 路径: {endpoint.route_path or 'N/A'}",
            f"- 方法: {endpoint.http_method or 'N/A'}",
            f"- 处理函数: {symbol.name}",
            f"- 文件: {symbol.file_path}:{symbol.start_line}-{symbol.end_line}",
        ]

        # 接口元信息（过滤 "METHOD /path" 形式的占位描述）
        if endpoint.description and not re.match(r"^[A-Z]+\s+/", endpoint.description):
            context_parts.append(f"- 说明: {endpoint.description}")
        if endpoint.class_name:
            context_parts.append(f"- 所属类: {endpoint.class_name}")
        if endpoint.framework:
            context_parts.append(f"- 来源框架: {endpoint.framework}")
        if endpoint.bean_name:
            context_parts.append(f"- Bean 名称: {endpoint.bean_name}")

        if symbol.code_snippet:
            context_parts.append(f"- 代码:\n```\n{symbol.code_snippet}\n```")

        # 接口文档（Wiki）：问答的文档知识来源，过长时截断防止超出上下文窗口
        result = await self.db.execute(
            select(WikiDocument)
            .where(WikiDocument.api_endpoint_id == api_endpoint_id)
            .order_by(WikiDocument.version.desc())
            .limit(1)
        )
        wiki = result.scalar_one_or_none()
        if wiki and wiki.content and wiki.content.strip():
            wiki_content = wiki.content.strip()
            if len(wiki_content) > 6000:
                wiki_content = wiki_content[:6000] + "\n...(文档过长已截断)"
            context_parts.append(f"\n## 接口文档（Wiki）\n{wiki_content}\n")

        # 追踪调用链
        context_parts.append("\n## 调用链路\n")
        visited: set[int] = set()
        await self._trace_calls(symbol.id, endpoint.repo_id, context_parts, visited, depth=0, max_depth=3)

        return "\n".join(context_parts)

    async def _trace_calls(
        self, symbol_id: int, repo_id: int,
        parts: list[str], visited: set[int], depth: int, max_depth: int = 3,
    ):
        """递归追踪调用链路，构建上下文文本"""
        if depth >= max_depth or symbol_id in visited:
            return
        visited.add(symbol_id)

        result = await self.db.execute(
            select(CallEdge).where(
                CallEdge.repo_id == repo_id,
                CallEdge.caller_id == symbol_id,
            )
        )
        edges = result.scalars().all()

        indent = "  " * depth
        for edge in edges:
            callee = await self.db.get(Symbol, edge.callee_id)
            if not callee:
                continue
            parts.append(
                f"{indent}- {callee.name} ({callee.file_path}:{callee.start_line}) "
                f"[{edge.call_type}]"
            )
            if callee.signature:
                parts.append(f"{indent}  签名: {callee.signature}")
            if callee.code_snippet:
                # 保留足够行数以支撑"执行细节"类问答，同时控制上下文体积
                snippet_lines = callee.code_snippet.strip().split("\n")[:12]
                for line in snippet_lines:
                    parts.append(f"{indent}  {line}")
            await self._trace_calls(callee.id, repo_id, parts, visited, depth + 1, max_depth)

    async def _build_evolution_hint(self, conversation_id: int) -> str:
        """基于历史对话中的用户反馈构建自进化提示

        分析该会话中 positive/negative 反馈对应的回答模式，
        给出改进指引，使后续回答更符合用户偏好。
        """
        if not self.db:
            return ""

        result = await self.db.execute(
            select(ChatMessageRecord).where(
                ChatMessageRecord.conversation_id == conversation_id,
                ChatMessageRecord.feedback.isnot(None),
            ).order_by(ChatMessageRecord.created_at)
        )
        feedback_messages = result.scalars().all()

        if not feedback_messages:
            return ""

        positive_patterns = []
        negative_patterns = []

        for msg in feedback_messages:
            # 找到该 assistant 消息之前的 user 消息作为上下文
            prev_result = await self.db.execute(
                select(ChatMessageRecord).where(
                    ChatMessageRecord.conversation_id == conversation_id,
                    ChatMessageRecord.role == "user",
                    ChatMessageRecord.created_at < msg.created_at,
                ).order_by(ChatMessageRecord.created_at.desc()).limit(1)
            )
            user_msg = prev_result.scalar_one_or_none()
            question_summary = user_msg.content[:80] if user_msg else "..."
            answer_summary = msg.content[:120]

            if msg.feedback == "positive":
                positive_patterns.append(f"问题: {question_summary} → 好的回答: {answer_summary}")
            elif msg.feedback == "negative":
                negative_patterns.append(f"问题: {question_summary} → 需改进的回答: {answer_summary}")

        hints = []
        if positive_patterns:
            hints.append("用户认可的回答模式（请继续保持）：\n" + "\n".join(f"  - {p}" for p in positive_patterns[:3]))
        if negative_patterns:
            hints.append("用户不满意的回答模式（请避免）：\n" + "\n".join(f"  - {p}" for p in negative_patterns[:3]))

        return "\n".join(hints) if hints else ""

    async def _persist_messages(self, conversation_id: int, question: str, answer: str):
        """持久化对话消息到数据库"""
        user_record = ChatMessageRecord(
            conversation_id=conversation_id,
            role="user",
            content=question,
        )
        assistant_record = ChatMessageRecord(
            conversation_id=conversation_id,
            role="assistant",
            content=answer,
        )
        self.db.add(user_record)
        self.db.add(assistant_record)

        # 刷新会话活跃时间：消息 INSERT 不会触发 updated_at 的 onupdate
        # （该机制只对会话行自身的 UPDATE 生效），不刷新会导致按 updated_at
        # 判断的保留期清理误删仍在使用的会话
        await self.db.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(updated_at=func.now())
        )
        await self.db.commit()

    async def _maybe_update_summary(self, conversation_id: int):
        """当对话轮次较多时，使用 LLM 生成/更新会话摘要，用于自进化上下文"""
        if not self.db:
            return

        conv = await self.db.get(Conversation, conversation_id)
        if not conv:
            return

        # 每 5 轮对话更新一次摘要
        result = await self.db.execute(
            select(ChatMessageRecord).where(
                ChatMessageRecord.conversation_id == conversation_id,
                ChatMessageRecord.role == "user",
            )
        )
        user_msgs = result.scalars().all()
        if len(user_msgs) % 5 != 0:
            return

        # 构建对话摘要请求
        recent_messages = await self.db.execute(
            select(ChatMessageRecord).where(
                ChatMessageRecord.conversation_id == conversation_id,
            ).order_by(ChatMessageRecord.created_at.desc()).limit(10)
        )
        recent = list(reversed(recent_messages.scalars().all()))
        conversation_text = "\n".join(
            f"{m.role}: {m.content[:200]}" for m in recent
        )

        summary_prompt = (
            "请用 2-3 句话总结以下对话的核心内容和用户关注的代码领域，"
            "以便在后续对话中保持上下文连贯性。\n\n"
            f"对话内容：\n{conversation_text}"
        )

        summary_llm = ChatOpenAI(
            model=settings.LLM_MODEL,
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_API_BASE,
            max_tokens=256,
            temperature=0.1,
            streaming=False,
        )
        response = await summary_llm.ainvoke([HumanMessage(content=summary_prompt)])
        from app.services.stats_service import record_llm_usage
        await record_llm_usage("summary", getattr(response, "usage_metadata", None), settings.LLM_MODEL)
        conv.summary = response.content
        await self.db.commit()
