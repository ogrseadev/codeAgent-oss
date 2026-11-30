"""WebSocket 端到端：历史问答复用链路

直接驱动 /api/chat/ws 的处理函数（不经过 ASGI 传输层），验证命中本接口历史问答时
的完整协议：先发 source 标记 -> 分片回放历史答案 -> done 带 source=history -> 消息落库。
全过程不调用 LLM，测试环境无需真实 API Key。
"""
import json

from fastapi import WebSocketDisconnect
from sqlalchemy import select

from app.api import chat as chat_api
from app.core.security import create_access_token
from app.models import User, Conversation, ChatMessageRecord, ApiEndpoint
from app.models.database import async_session


class FakeWebSocket:
    """最小 WebSocket 替身：喂入一条提问后抛出断开，让处理循环自然结束"""

    def __init__(self, token: str, payloads: list[str]):
        self.query_params = {"token": token}
        self._inbox = list(payloads)
        self.sent: list[dict] = []

    async def accept(self):
        return None

    async def close(self):
        return None

    async def receive_text(self) -> str:
        if not self._inbox:
            raise WebSocketDisconnect()
        return self._inbox.pop(0)

    async def send_text(self, text: str):
        self.sent.append(json.loads(text))


async def _seed_user_and_history():
    async with async_session() as db:
        db.add(User(
            id=1, username="tester", password_hash="not-used",
            display_name="测试用户", is_active=True,
        ))
        db.add(ApiEndpoint(id=101, repo_id=1, symbol_id=1, route_path="/api/order"))
        db.add(Conversation(id=1, title="历史会话", api_endpoint_id=101))
        await db.flush()
        db.add(ChatMessageRecord(conversation_id=1, role="user", content="下单接口的调用流程是什么"))
        await db.flush()
        db.add(ChatMessageRecord(conversation_id=1, role="assistant", content="历史答案：A → B → C"))
        await db.commit()


def _pick(sent: list[dict], msg_type: str):
    return [m for m in sent if m["type"] == msg_type]


async def test_ws_reuses_history_answer_without_llm():
    await _seed_user_and_history()

    ws = FakeWebSocket(create_access_token(1), [json.dumps({
        "question": "下单接口的调用流程是怎样的",
        "api_endpoint_id": 101,
    })])
    await chat_api.websocket_chat(ws)  # type: ignore[arg-type]

    # 1. 先于内容下发来源标记：命中历史（未调用 LLM）
    source_msgs = _pick(ws.sent, "source")
    assert len(source_msgs) == 1
    assert source_msgs[0]["source"] == "history"
    assert source_msgs[0]["score"] >= 0.85

    # 2. 分片回放内容与历史答案完全一致
    chunks = _pick(ws.sent, "chunk")
    assert "".join(c["content"] for c in chunks) == "历史答案：A → B → C"

    # 3. done 携带来源与会话 ID
    done_msgs = _pick(ws.sent, "done")
    assert len(done_msgs) == 1
    assert done_msgs[0]["source"] == "history"
    conversation_id = done_msgs[0]["conversation_id"]
    assert conversation_id != 1  # 新会话，不是历史会话

    # 4. 复用结果同样落库，保证会话历史与统计完整
    async with async_session() as db:
        recs = (await db.execute(
            select(ChatMessageRecord)
            .where(ChatMessageRecord.conversation_id == conversation_id)
            .order_by(ChatMessageRecord.id)
        )).scalars().all()
    assert [(r.role, r.content) for r in recs] == [
        ("user", "下单接口的调用流程是怎样的"),
        ("assistant", "历史答案：A → B → C"),
    ]


async def test_ws_rejects_unauthenticated_connection():
    ws = FakeWebSocket("", [json.dumps({"question": "任意问题"})])
    await chat_api.websocket_chat(ws)  # type: ignore[arg-type]

    errors = _pick(ws.sent, "error")
    assert len(errors) == 1
    assert "登录" in errors[0]["content"]
    assert _pick(ws.sent, "done") == []
