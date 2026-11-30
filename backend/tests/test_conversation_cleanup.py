"""会话保留期（CHAT_RETENTION_DAYS）清理测试

时间口径：库内时间由 server_default=func.now() 写入，SQLite 下为 UTC，
测试造数与断言统一使用 UTC naive（与 stats 时区修复同口径）。
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.config import settings
from app.models import ChatMessageRecord, Conversation
from app.models.database import async_session


def utc_ago(days: float) -> datetime:
    """N 天前的 UTC naive 时间"""
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)


async def _seed(conv_id: int, *, is_active=True, updated_days_ago: float,
                created_days_ago: float = None, with_messages=True):
    """造一个会话（可选带消息），时间可控"""
    async with async_session() as db:
        db.add(Conversation(
            id=conv_id, title=f"会话{conv_id}", is_active=is_active,
            created_at=utc_ago(created_days_ago if created_days_ago is not None else updated_days_ago),
            updated_at=utc_ago(updated_days_ago),
        ))
        if with_messages:
            db.add(ChatMessageRecord(conversation_id=conv_id, role="user", content="q"))
            db.add(ChatMessageRecord(conversation_id=conv_id, role="assistant", content="a"))
        await db.commit()


async def _messages_of(conv_id: int) -> list:
    async with async_session() as db:
        return list((await db.execute(
            select(ChatMessageRecord).where(ChatMessageRecord.conversation_id == conv_id)
        )).scalars())


class TestCleanupExpiredConversations:

    async def test_expired_active_conversation_cleaned(self):
        """过期活跃会话：软删 + 消息硬删 + 内存记忆清除"""
        from langchain_core.chat_history import InMemoryChatMessageHistory

        from app.services.chat_service import _session_histories
        from app.services.conversation_service import cleanup_expired_conversations

        await _seed(1, updated_days_ago=10)
        # 预置内存对话记忆，验证清理时被同步移除
        _session_histories["1"] = InMemoryChatMessageHistory()

        async with async_session() as db:
            n = await cleanup_expired_conversations(db)

        assert n == 1
        async with async_session() as db:
            conv = await db.get(Conversation, 1)
            assert conv.is_active is False
        assert await _messages_of(1) == []
        assert "1" not in _session_histories

    async def test_recent_conversation_kept(self):
        """保留期内活跃会话不受影响"""
        from app.services.conversation_service import cleanup_expired_conversations

        await _seed(2, updated_days_ago=1)

        async with async_session() as db:
            await cleanup_expired_conversations(db)

        async with async_session() as db:
            conv = await db.get(Conversation, 2)
            assert conv.is_active is True
        assert len(await _messages_of(2)) == 2

    async def test_long_created_but_recently_active_kept(self):
        """创建很久但最近活跃（updated_at 新）的会话保留——保留期按最后活跃算"""
        from app.services.conversation_service import cleanup_expired_conversations

        await _seed(3, created_days_ago=30, updated_days_ago=0.1)

        async with async_session() as db:
            await cleanup_expired_conversations(db)

        async with async_session() as db:
            conv = await db.get(Conversation, 3)
            assert conv.is_active is True
        assert len(await _messages_of(3)) == 2

    async def test_inactive_conversation_messages_purged(self):
        """已软删会话：残留消息被清，会话壳保留"""
        from app.services.conversation_service import cleanup_expired_conversations

        await _seed(4, is_active=False, updated_days_ago=1)

        async with async_session() as db:
            await cleanup_expired_conversations(db)

        async with async_session() as db:
            conv = await db.get(Conversation, 4)
            assert conv is not None and conv.is_active is False
        assert await _messages_of(4) == []

    async def test_cleanup_disabled_when_retention_non_positive(self, monkeypatch):
        """CHAT_RETENTION_DAYS <= 0 时禁用清理"""
        monkeypatch.setattr(settings, "CHAT_RETENTION_DAYS", 0)

        from app.services.conversation_service import cleanup_expired_conversations

        await _seed(5, updated_days_ago=30)

        async with async_session() as db:
            n = await cleanup_expired_conversations(db)

        assert n == 0
        assert len(await _messages_of(5)) == 2


class TestConversationApi:

    async def test_list_filters_expired(self, client):
        """列表接口不返回过期会话（即使清理任务尚未运行）"""
        await _seed(6, updated_days_ago=10)    # 过期
        await _seed(7, updated_days_ago=0.5)   # 保留期内

        resp = await client.get("/api/conversations")

        assert resp.status_code == 200
        ids = [c["id"] for c in resp.json()]
        assert 7 in ids and 6 not in ids

    async def test_list_returns_all_when_disabled(self, client, monkeypatch):
        """禁用保留期时列表不过滤"""
        monkeypatch.setattr(settings, "CHAT_RETENTION_DAYS", 0)
        await _seed(8, updated_days_ago=30)

        resp = await client.get("/api/conversations")

        assert resp.status_code == 200
        assert 8 in [c["id"] for c in resp.json()]


class TestPersistTouchesUpdatedAt:

    async def test_persist_messages_refreshes_updated_at(self):
        """消息落库刷新会话 updated_at（不刷新则活跃会话会被过期清理误删）"""
        from app.services.chat_service import ChatService

        async with async_session() as db:
            db.add(Conversation(id=9, title="t", is_active=True,
                                created_at=utc_ago(30), updated_at=utc_ago(30)))
            await db.commit()

            service = ChatService(db=db)
            await service._persist_messages(9, "问题", "回答")

        async with async_session() as db:
            conv = await db.get(Conversation, 9)
            # 30 天前的 updated_at 已被刷新到 1 小时内
            assert conv.updated_at >= utc_ago(1 / 24)
