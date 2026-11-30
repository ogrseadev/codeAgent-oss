"""历史问答复用（qa_memory_service）测试

覆盖：
1. 相似度算法：完全相同 / 近义改写 / 无关问题 的区分度
2. 本接口优先：同接口历史可复用，跨接口历史不复用（交由 LLM 作答）
3. 全局兜底：跨接口的相似问答可被检索为 LLM 参考上下文
4. 质量护栏：被点「踩」的回答不参与复用；软删除 / 过期会话不参与匹配
5. 问答配对：user 消息与其后紧跟的 assistant 消息配对
6. ChatService 接入：命中复用落库 + 未命中时参考上下文注入
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.config import settings
from app.models import Conversation, ChatMessageRecord
from app.models.database import async_session
from app.services.chat_service import ChatService, _session_histories, clear_session_history
from app.services.qa_memory_service import (
    find_reusable_answer, find_similar_qa, format_reference_context, question_similarity,
)


@pytest.fixture(autouse=True)
def clean_memory_histories():
    """内存会话历史是模块级全局字典（chat_service._session_histories），
    用例之间必须清空，否则跨用例的会话 ID 撞车会互相污染断言。"""
    _session_histories.clear()
    yield
    _session_histories.clear()


async def _seed_qa(conv_id, api_endpoint_id, pairs, is_active=True, updated_at=None, feedback=None):
    """写入一个会话及其问答记录，返回 None"""
    async with async_session() as db:
        db.add(Conversation(
            id=conv_id, title=f"会话{conv_id}", api_endpoint_id=api_endpoint_id,
            is_active=is_active, updated_at=updated_at,
        ))
        await db.flush()
        for q, a in pairs:
            db.add(ChatMessageRecord(conversation_id=conv_id, role="user", content=q))
            await db.flush()
            db.add(ChatMessageRecord(
                conversation_id=conv_id, role="assistant", content=a, feedback=feedback,
            ))
            await db.flush()
        await db.commit()


async def _messages(conv_id, role=None):
    async with async_session() as db:
        stmt = select(ChatMessageRecord).where(ChatMessageRecord.conversation_id == conv_id)
        if role:
            stmt = stmt.where(ChatMessageRecord.role == role)
        return (await db.execute(stmt.order_by(ChatMessageRecord.id))).scalars().all()


# ---------------------------------------------------------------------------
# 1. 相似度算法
# ---------------------------------------------------------------------------
def test_similarity_identical_after_normalization():
    """标点 / 大小写 / 空格差异不影响判定"""
    assert question_similarity("下单接口的调用流程是什么？", "下单接口的调用流程是什么") == 1.0
    assert question_similarity("GetUserById 的作用", "getuserbyid 的作用") == 1.0


def test_similarity_paraphrase_hits_threshold():
    """同义改写（疑问词尾缀不同）归一化后应完全一致"""
    score = question_similarity("下单接口的调用流程是什么", "下单接口的调用流程是怎样的")
    assert score >= settings.QA_HIT_THRESHOLD


def test_similarity_different_intent_below_hit_but_above_context():
    """意图不同的近似问法：不直接复用，但仍值得作为 LLM 的参考上下文

    这正是「本接口关联度不高 -> 检索整个服务 -> LLM 交互」要覆盖的区间。
    """
    score = question_similarity("下单接口的调用流程", "支付接口的调用流程")
    assert settings.QA_CONTEXT_THRESHOLD <= score < settings.QA_HIT_THRESHOLD


def test_similarity_irrelevant_is_low():
    score = question_similarity("下单接口的调用流程是什么", "数据库连接池的最大连接数怎么配置")
    assert score < settings.QA_CONTEXT_THRESHOLD


def test_similarity_empty_is_zero():
    assert question_similarity("", "任意问题") == 0.0
    assert question_similarity("任意问题", "") == 0.0


# ---------------------------------------------------------------------------
# 2. 本接口优先
# ---------------------------------------------------------------------------
async def test_reusable_answer_hits_same_endpoint():
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "入口 createOrder → 校验 → 落库")])

    async with async_session() as db:
        match = await find_reusable_answer(db, "下单接口的调用流程是怎样的", 101)

    assert match is not None
    assert match.scope == "endpoint"
    assert match.answer == "入口 createOrder → 校验 → 落库"
    assert match.score >= settings.QA_HIT_THRESHOLD


async def test_reusable_answer_ignores_other_endpoint():
    """同接口无历史时，不得拿别的接口的答案直接作答（应走 LLM）"""
    await _seed_qa(1, 102, [("下单接口的调用流程是什么", "别的接口的答案")])

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是怎样的", 101) is None


async def test_reusable_answer_none_without_endpoint():
    """未绑定接口时不存在「本接口」范围，交由 LLM 处理"""
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "历史答案")])

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是怎样的", None) is None


# ---------------------------------------------------------------------------
# 3. 全局兜底（跨接口检索作为 LLM 参考）
# ---------------------------------------------------------------------------
async def test_global_scope_retrieves_cross_endpoint_qa():
    await _seed_qa(1, 102, [("下单接口的调用流程是什么", "跨接口的历史答案")])

    async with async_session() as db:
        matches = await find_similar_qa(db, "下单接口的调用流程是怎样的", 101, scope="global")

    assert len(matches) == 1
    assert matches[0].scope == "global"
    assert matches[0].conversation_id == 1
    assert "跨接口的历史答案" in matches[0].answer


async def test_global_scope_excludes_current_conversation():
    """当前会话的历史已在内存上下文中，不应重复注入 prompt"""
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "当前会话的历史答案")])

    async with async_session() as db:
        matches = await find_similar_qa(
            db, "下单接口的调用流程是怎样的", 101, scope="global", exclude_conversation_id=1,
        )

    assert matches == []


async def test_global_scope_respects_context_threshold():
    await _seed_qa(1, 102, [("数据库连接池的最大连接数怎么配置", "连接池配置答案")])

    async with async_session() as db:
        # 与问题无关，低于参考阈值，不应进入上下文
        matches = await find_similar_qa(db, "下单接口的调用流程是怎样的", 101, scope="global")

    assert matches == []


def test_format_reference_context_marks_similarity_and_truncates():
    from app.services.qa_memory_service import QaMatch

    long_answer = "很长的答案" * 1000
    matches = [QaMatch("问题", long_answer, 0.7, "global", 1, 1)]
    text = format_reference_context(matches)

    assert "相似度 0.70" in text
    assert "会话 #1" in text
    assert "已截断" in text
    assert len(text) < len(long_answer)
    assert format_reference_context([]) == ""


# ---------------------------------------------------------------------------
# 4. 质量护栏
# ---------------------------------------------------------------------------
async def test_negative_feedback_answer_not_reused():
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "被否定的答案")], feedback="negative")

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是怎样的", 101) is None


async def test_soft_deleted_conversation_excluded():
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "已删除会话的答案")], is_active=False)

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是怎样的", 101) is None


async def test_expired_conversation_excluded():
    """超出保留期的会话即使尚未被清理任务删除，也不参与匹配"""
    expired = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=settings.CHAT_RETENTION_DAYS + 1
    )
    await _seed_qa(
        1, 101, [("下单接口的调用流程是什么", "过期会话的答案")], updated_at=expired,
    )

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是怎样的", 101) is None


# ---------------------------------------------------------------------------
# 5. 问答配对
# ---------------------------------------------------------------------------
async def test_answer_pairs_with_following_assistant_message():
    await _seed_qa(1, 101, [
        ("第一个问题是什么", "第一个答案"),
        ("下单接口的调用流程是什么", "第二个答案"),
    ])

    async with async_session() as db:
        match = await find_reusable_answer(db, "下单接口的调用流程是什么", 101)

    # 必须取紧随其后的答案，而非前一条 assistant 消息
    assert match is not None
    assert match.answer == "第二个答案"


async def test_user_message_without_answer_is_skipped():
    """流式中断导致的无答案提问不参与匹配"""
    async with async_session() as db:
        db.add(Conversation(id=1, api_endpoint_id=101))
        await db.flush()
        db.add(ChatMessageRecord(conversation_id=1, role="user", content="下单接口的调用流程是什么"))
        await db.commit()

    async with async_session() as db:
        assert await find_reusable_answer(db, "下单接口的调用流程是什么", 101) is None


# ---------------------------------------------------------------------------
# 6. ChatService 接入
# ---------------------------------------------------------------------------
async def test_lookup_reusable_answer_hit_and_disabled(monkeypatch):
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "历史答案A")])

    async with async_session() as db:
        svc = ChatService(db=db)
        match = await svc.lookup_reusable_answer("下单接口的调用流程是怎样的", 101)
        assert match is not None and match.answer == "历史答案A"

        monkeypatch.setattr(settings, "QA_MEMORY_ENABLED", False)
        assert await svc.lookup_reusable_answer("下单接口的调用流程是怎样的", 101) is None


async def test_replay_history_answer_persists_and_feeds_memory():
    await _seed_qa(1, 101, [("下单接口的调用流程是什么", "历史答案A")])
    await _seed_qa(2, 101, [])

    try:
        async with async_session() as db:
            svc = ChatService(db=db)
            match = await svc.lookup_reusable_answer("下单接口的调用流程是怎样的", 101)
            assert match is not None

            chunks = [c async for c in svc.replay_history_answer("下单接口的调用流程是怎样的", 2, match)]

        assert "".join(chunks) == match.answer

        # 复用同样要落库，保证会话历史与统计完整
        msgs = await _messages(2)
        assert [m.role for m in msgs] == ["user", "assistant"]
        assert msgs[1].content == "历史答案A"

        # 内存历史同步写入，后续 LLM 轮次仍带上下文
        assert len(_session_histories["2"].messages) == 2
    finally:
        clear_session_history("2")


async def test_build_history_reference_injects_cross_endpoint_qa():
    await _seed_qa(1, 102, [("用户下单接口的完整调用流程是怎样的", "跨接口答案：Controller → Service → Mapper")])
    await _seed_qa(2, 101, [])

    async with async_session() as db:
        svc = ChatService(db=db)
        # 本接口（101）无命中 -> 全局检索
        assert await svc.lookup_reusable_answer("用户下单接口的完整调用流程是怎样的", 101) is None
        ctx = await svc._build_history_reference("用户下单接口的完整调用流程是怎样的", 101, 2)

    assert "参考1" in ctx
    assert "跨接口答案" in ctx
