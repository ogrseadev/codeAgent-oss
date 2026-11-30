"""历史问答复用：跨会话的相似问题检索

问答机器人的历史会话在**全局范围**内有效，不受当前会话限制。提问时的处理顺序：

1. 本接口优先：先在当前接口（api_endpoint_id 归属的会话）的历史问答里检索，
   关联度达到 QA_HIT_THRESHOLD 时直接复用历史答案，**不再调用 LLM**。
   同一接口的提问重复度很高，命中可省掉整轮 token 与等待时间。
2. 全局兜底：本接口内关联度不够时，在整个服务的历史问答里检索相似度较高的
   若干条，作为参考上下文注入 prompt，再由 LLM 结合当前链路上下文作答。

相似度算法（不引入向量库/embedding，零外部依赖）：
- 字符级 SequenceMatcher 比值：对中文短句的字面重合敏感
- 词元级 Dice 系数：英文单词 + 中文二元组（bigram）集合，对语序、助词不敏感
- 两者加权平均，并对「一方包含另一方」的包含关系给予加成

检索范围与会话保留期保持一致（conversation_service.retention_cutoff），
过期数据即使尚未被清理任务删除也不参与匹配。被用户点过「踩」（negative）
的历史回答既不复用、也不作为参考上下文。
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logger import get_logger
from app.models import ChatMessageRecord, Conversation
from app.services.conversation_service import retention_cutoff

logger = get_logger("qa_memory")

# 中文连续片段（用于 bigram 切分）
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
# 英文单词 / 数字
_WORD_RE = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*|\d+")
# 空白与中英文标点（相似度计算前统一剔除）
_PUNCT_RE = re.compile(
    r"[\s　!-/:-@\[-`{-~"
    r"，。！？；：、,.!?;:'\"“”‘’（）()《》< >【】\[\]{}…—\-_]+"
)
# 疑问词/礼貌用语噪声：长串在前，保证优先匹配
# 「调用流程是什么」与「调用流程是怎样的」剥掉尾缀后完全一致，
# 否则字面差异会让同义改写被判为低相似、白白多调一次 LLM
_QUESTION_NOISE_RE = re.compile(
    r"(请问一下|问一下|我想问|想问一下|麻烦你|能不能|能否|"
    r"是什么样子的|是什么样的|是什么样|什么样的|什么样|"
    r"是怎样的|怎么样|怎样|怎么|如何|是什么|哪些|哪个|"
    r"请问|麻烦|帮我|请|谢谢|吗|呢|吧|啊|呀)"
)

# 注入 prompt 时单条历史答案的最大长度，防止撑爆上下文窗口
_ANSWER_SNIPPET_LIMIT = 1200


@dataclass
class QaMatch:
    """一条历史问答的匹配结果"""

    question: str
    answer: str
    score: float
    scope: str                 # endpoint（本接口） / global（整个服务）
    conversation_id: int
    message_id: int            # 历史 user 消息 ID


def normalize_question(text: str) -> str:
    """归一化：剔除空白与标点、统一小写，并剥掉疑问词/礼貌用语噪声

    噪声剥离后为空（例如问题本身就是「是什么」）时退回未剥离的文本，
    避免归一化把问题整体抹掉。
    """
    if not text:
        return ""
    cleaned = _PUNCT_RE.sub("", text).lower()
    return _QUESTION_NOISE_RE.sub("", cleaned) or cleaned


def _tokens(text: str) -> set[str]:
    """词元切分：英文按单词、中文按二元组（单字片段保留自身）"""
    tokens = {w.lower() for w in _WORD_RE.findall(text)}
    for run in _CJK_RE.findall(text):
        if len(run) == 1:
            tokens.add(run)
            continue
        tokens.update(run[i:i + 2] for i in range(len(run) - 1))
    return tokens


def _dice(a: set[str], b: set[str]) -> float:
    """Dice 系数：对集合重合度敏感，忽略词序"""
    if not a or not b:
        return 0.0
    return 2 * len(a & b) / (len(a) + len(b))


def question_similarity(a: str, b: str) -> float:
    """计算两个问题的相似度，返回 0.0 ~ 1.0"""
    na, nb = normalize_question(a), normalize_question(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0

    char_score = SequenceMatcher(None, na, nb).ratio()
    token_score = _dice(_tokens(na), _tokens(nb))
    score = 0.4 * char_score + 0.6 * token_score

    # 包含关系加成：「下单流程」与「下单流程是怎样的」应视为高度相关
    short, long = (na, nb) if len(na) <= len(nb) else (nb, na)
    if short in long:
        score = max(score, 0.75 + 0.25 * len(short) / len(long))

    return round(min(score, 1.0), 4)


async def _pair_answers(
    db: AsyncSession, user_records: list[ChatMessageRecord],
) -> dict[int, ChatMessageRecord]:
    """把每条 user 消息与同一会话中紧随其后的 assistant 消息配对

    一对问答由 chat_service._persist_messages 在同一事务内写入（user 先、
    assistant 后），因此「同会话内 id 大于该 user 消息的第一条 assistant 消息」
    即为其答案。
    """
    conv_ids = {r.conversation_id for r in user_records}
    if not conv_ids:
        return {}

    result = await db.execute(
        select(ChatMessageRecord).where(
            ChatMessageRecord.conversation_id.in_(conv_ids),
            ChatMessageRecord.role == "assistant",
        ).order_by(ChatMessageRecord.conversation_id, ChatMessageRecord.id)
    )
    by_conv: dict[int, list[ChatMessageRecord]] = defaultdict(list)
    for msg in result.scalars():
        by_conv[msg.conversation_id].append(msg)

    pairs: dict[int, ChatMessageRecord] = {}
    for rec in user_records:
        candidates = by_conv.get(rec.conversation_id)
        if not candidates:
            continue
        idx = bisect_right([c.id for c in candidates], rec.id)
        if idx < len(candidates):
            pairs[rec.id] = candidates[idx]
    return pairs


async def find_similar_qa(
    db: AsyncSession,
    question: str,
    api_endpoint_id: int | None = None,
    scope: str = "endpoint",
    limit: int = 5,
    min_score: float | None = None,
    exclude_conversation_id: int | None = None,
    scan_limit: int | None = None,
) -> list[QaMatch]:
    """检索与 question 相似的历史问答

    :param scope: endpoint=仅当前接口的历史会话；global=整个服务
    :param min_score: 相似度下限，默认取对应阈值的配置值
    :param exclude_conversation_id: 排除指定会话（当前会话的历史已在内存上下文中，
        作为参考上下文时无需重复注入）
    :param scan_limit: 扫描的历史问题条数上限，避免全表比对
    """
    if not question or not question.strip():
        return []

    if min_score is None:
        min_score = (
            settings.QA_HIT_THRESHOLD if scope == "endpoint"
            else settings.QA_CONTEXT_THRESHOLD
        )
    scan_limit = scan_limit or settings.QA_SCAN_LIMIT

    stmt = (
        select(ChatMessageRecord, Conversation.api_endpoint_id)
        .join(Conversation, Conversation.id == ChatMessageRecord.conversation_id)
        .where(
            ChatMessageRecord.role == "user",
            Conversation.is_active == True,  # noqa: E712
        )
    )
    cutoff = retention_cutoff()
    if cutoff is not None:
        stmt = stmt.where(Conversation.updated_at >= cutoff)
    if scope == "endpoint":
        if not api_endpoint_id:
            return []
        stmt = stmt.where(Conversation.api_endpoint_id == api_endpoint_id)
    if exclude_conversation_id:
        stmt = stmt.where(ChatMessageRecord.conversation_id != exclude_conversation_id)

    stmt = stmt.order_by(ChatMessageRecord.id.desc()).limit(scan_limit)
    rows = (await db.execute(stmt)).all()
    if not rows:
        return []

    # 先算相似度再取答案：未过线的历史问题无需加载其所属会话的消息，
    # 避免每次提问都把扫描到的全部会话消息读进内存
    scored: list[tuple[float, ChatMessageRecord]] = []
    for (rec, _endpoint_id) in rows:
        score = question_similarity(question, rec.content)
        if score >= min_score:
            scored.append((score, rec))
    if not scored:
        return []

    scored.sort(key=lambda item: (-item[0], -item[1].id))
    # 多留一些候选再配对，避免个别「无答案 / 被踩」的记录占掉名额
    candidates = scored[: max(limit * 3, limit + 2)]
    answers = await _pair_answers(db, [rec for _score, rec in candidates])

    matches: list[QaMatch] = []
    for score, rec in candidates:
        answer_rec = answers.get(rec.id)
        # 无配对答案（流式中断等）或被用户否定过的回答不参与复用/参考
        if answer_rec is None or not answer_rec.content:
            continue
        if answer_rec.feedback == "negative":
            continue

        matches.append(QaMatch(
            question=rec.content,
            answer=answer_rec.content,
            score=score,
            scope=scope,
            conversation_id=rec.conversation_id,
            message_id=rec.id,
        ))
        if len(matches) >= limit:
            break
    return matches


async def find_reusable_answer(
    db: AsyncSession,
    question: str,
    api_endpoint_id: int | None = None,
) -> QaMatch | None:
    """本接口优先的历史答案复用，命中即可直接回答、无需 LLM

    无接口归属（api_endpoint_id 为空）时不存在「本接口」范围，返回 None 交由
    LLM 结合全局检索到的参考上下文作答。
    """
    matches = await find_similar_qa(
        db, question, api_endpoint_id, scope="endpoint", limit=1,
    )
    return matches[0] if matches else None


def format_reference_context(matches: list[QaMatch]) -> str:
    """把全局检索到的相似问答格式化为可注入 prompt 的参考片段"""
    if not matches:
        return ""

    parts = []
    for idx, m in enumerate(matches, 1):
        answer = m.answer.strip()
        if len(answer) > _ANSWER_SNIPPET_LIMIT:
            answer = answer[:_ANSWER_SNIPPET_LIMIT] + "\n...(历史答案过长已截断)"
        parts.append(
            f"[参考{idx}] 相似度 {m.score:.2f}（来自会话 #{m.conversation_id}）\n"
            f"问：{m.question.strip()}\n答：{answer}"
        )
    return "\n\n".join(parts)


def iter_answer_chunks(text: str, size: int = 32):
    """历史答案分片，模拟流式输出（复用场景下无 token 可流，仅还原打字效果）"""
    for i in range(0, len(text), size):
        yield text[i:i + size]
