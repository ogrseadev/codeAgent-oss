"""数据统计模块修复回归测试

覆盖三处缺陷：
1. [P0] 首次提问未显式建会话时，后端自动创建会话并落库消息；
        否则会话数/消息数/提问数全为 0、且自进化摘要失效。
2. [P1] 会话总数口径：软删除（is_active=False）的会话不计入 overview。
3. [P0] 趋势图时区：库内 created_at 由 server_default=func.now() 写入（SQLite 下取 UTC），
        查询起点须换算到 UTC 再比较，否则 UTC+8 下每天 00:00~08:00 的操作会被整体漏掉。
"""
import os
import time
from datetime import datetime, timezone

from sqlalchemy import select

import pytest


async def _query(model, **filters):
    from app.models.database import async_session

    async with async_session() as db:
        stmt = select(model)
        for k, v in filters.items():
            stmt = stmt.where(getattr(model, k) == v)
        result = await db.execute(stmt)
        return result.scalars().all()


# ---------------------------------------------------------------------------
# P0: 自动建会话 + 消息落库 + 统计可见
# ---------------------------------------------------------------------------
async def test_ensure_conversation_autocreates_and_infers_repo(client):
    """未指定会话时后端必须兜底创建，并从接口推断 repo_id"""
    from app.models import Conversation, ApiEndpoint
    from app.services.chat_service import ChatService
    from app.models.database import async_session

    async with async_session() as db:
        db.add(ApiEndpoint(id=101, repo_id=7, symbol_id=1, route_path="/x"))
        await db.commit()

        svc = ChatService(db=db)
        new_id = await svc.ensure_conversation(None, api_endpoint_id=101, title="我的提问")
        await db.commit()

        conv = await db.get(Conversation, new_id)
        assert conv is not None
        assert conv.title == "我的提问"
        assert conv.api_endpoint_id == 101
        assert conv.repo_id == 7  # 由 endpoint 推断


async def test_ensure_conversation_creates_new_when_invalid(client):
    """客户端传了已软删除/不存在的会话 ID，也应新建，避免消息丢失"""
    from app.models import Conversation
    from app.services.chat_service import ChatService
    from app.models.database import async_session

    async with async_session() as db:
        db.add(Conversation(id=10, title="dead", is_active=False))
        await db.commit()

        svc = ChatService(db=db)
        new_id = await svc.ensure_conversation(10, api_endpoint_id=None, title="x")
        assert new_id != 10  # 不应复用已删除的会话


async def test_ensure_conversation_returns_existing_when_valid(client):
    from app.models import Conversation
    from app.services.chat_service import ChatService
    from app.models.database import async_session

    async with async_session() as db:
        db.add(Conversation(id=20, title="alive"))
        await db.commit()

        svc = ChatService(db=db)
        assert await svc.ensure_conversation(20) == 20


async def test_messages_persist_without_manual_session_and_stats_reflect(client):
    """核心回归：修复前，未手动建会话时 messages 不落库，
    会话数/消息数/提问数在 overview 中全为 0。"""
    from app.models import ChatMessageRecord
    from app.services.chat_service import ChatService
    from app.models.database import async_session

    async with async_session() as db:
        svc = ChatService(db=db)
        cid = await svc.ensure_conversation(None, api_endpoint_id=None, title="首次提问")
        await svc._persist_messages(cid, "问题文本", "回答文本")

        recs = await _query(ChatMessageRecord, conversation_id=cid)
        assert len(recs) == 2
        assert sum(1 for r in recs if r.role == "user") == 1
        assert sum(1 for r in recs if r.role == "assistant") == 1

    # overview 现在能统计到（修复前这里会是 0）
    resp = await client.get("/api/stats/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["conversation_total"] >= 1
    assert data["message_total"] >= 2
    assert data["question_total"] >= 1


# ---------------------------------------------------------------------------
# P1: 会话总数过滤软删除
# ---------------------------------------------------------------------------
async def test_overview_excludes_soft_deleted_conversation(client):
    from app.models import Conversation
    from app.models.database import async_session

    async with async_session() as db:
        db.add(Conversation(id=1, title="alive"))
        db.add(Conversation(id=2, title="dead", is_active=False))
        await db.commit()

    resp = await client.get("/api/stats/overview")
    # 仅活跃会话计入，删除的不应出现在总数里
    assert resp.json()["conversation_total"] == 1


# ---------------------------------------------------------------------------
# P0: 趋势图时区 —— UTC+8 下清晨数据不被漏掉
# ---------------------------------------------------------------------------
async def test_trends_counts_early_morning_local_records(monkeypatch):
    """强制非 UTC 时区，验证本地 03:00 的操作能落在「今天」而非被丢弃。

    若回归为「用本地零点直接比较 UTC 存储值」，该记录会被 start 过滤掉。
    """
    if not hasattr(time, "tzset"):
        pytest.skip("非 Unix 环境不支持 tzset，跳过")

    from app.api import stats as stats_module
    from app.api.deps import get_current_user
    from app.main import app
    from tests.conftest import make_test_user
    from app.models import OperationLog
    from app.models.database import async_session
    from httpx import AsyncClient, ASGITransport

    orig = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Shanghai"
    time.tzset()
    try:
        # 当前本地时间 03:00 的一条操作 -> 存为 UTC 前一天 19:00
        now_local = time.localtime()
        local_3am = datetime(now_local.tm_year, now_local.tm_mon, now_local.tm_mday, 3, 0, 0)
        utc_3am = local_3am.astimezone(timezone.utc).replace(tzinfo=None)

        async with async_session() as db:
            db.add(OperationLog(action="chat_message", created_at=utc_3am, detail="清晨提问"))
            await db.commit()

        # 窗口起点换算正确：该记录不应被 start_utc 过滤
        _, start_utc = stats_module._trend_window(days=1)
        assert utc_3am >= start_utc

        # 归组到本地今天（而非丢到昨天的桶）
        assert stats_module._local_day(utc_3am) == local_3am.strftime("%Y-%m-%d")

        # 端到端：trends 接口「今天」的操作数包含这条
        app.dependency_overrides[get_current_user] = make_test_user
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            resp = await c.get("/api/stats/trends", params={"days": 1})
        app.dependency_overrides.clear()

        assert resp.status_code == 200
        today = resp.json()["items"][-1]
        assert today["operations"] == 1
    finally:
        if orig is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = orig
        time.tzset()
