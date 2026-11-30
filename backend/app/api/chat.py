from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.database import async_session
from app.services.chat_service import ChatService, load_history_from_records
from app.services.stats_service import log_operation
from app.models import ChatMessageRecord
from sqlalchemy import select
from app.core.logger import get_logger
import json

router = APIRouter()
logger = get_logger("chat")


@router.websocket("/ws")
async def websocket_chat(websocket: WebSocket):
    # WebSocket 鉴权：通过 query 参数传递 token（浏览器 WebSocket 无法自定义 Header）
    from app.core.security import decode_access_token
    from app.models import User

    token = websocket.query_params.get("token")
    user_id = decode_access_token(token) if token else None
    if not user_id:
        await websocket.accept()
        await websocket.send_text(json.dumps({
            "type": "error",
            "content": "未登录或登录已过期，请重新登录",
        }))
        await websocket.close()
        return

    async with async_session() as auth_db:
        user = await auth_db.get(User, user_id)
        if not user or not user.is_active:
            await websocket.accept()
            await websocket.send_text(json.dumps({
                "type": "error",
                "content": "账号不存在或已禁用",
            }))
            await websocket.close()
            return

    await websocket.accept()
    logger.info(f"WebSocket 连接建立, user_id={user_id}")

    async with async_session() as db:
        service = ChatService(db=db)

        try:
            while True:
                data = await websocket.receive_text()
                request = json.loads(data)
                question = request.get("question", "")
                api_endpoint_id = request.get("api_endpoint_id")
                conversation_id = request.get("conversation_id")
                history = request.get("history", [])

                logger.info(f"收到消息, conversation_id={conversation_id}, question={question[:50]}")

                # 会话兜底：客户端未指定/指定无效时自动创建。
                # 没有会话 ID 时消息不会落库，统计与自进化会全部失效。
                requested_conversation_id = conversation_id
                conversation_id = await service.ensure_conversation(
                    requested_conversation_id,
                    api_endpoint_id,
                    question[:50] if question else None,
                )
                if conversation_id is None:
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "content": "会话创建失败，请稍后重试",
                    }))
                    continue

                # 客户端指定了已存在的会话时，才需要从库里恢复历史
                if requested_conversation_id:
                    await _ensure_history_loaded(db, conversation_id)

                # 历史问答复用：命中本接口的高相似历史时直接回放答案，不调用 LLM
                reuse = await service.lookup_reusable_answer(question, api_endpoint_id)
                source = "history" if reuse else "llm"
                if reuse:
                    await websocket.send_text(json.dumps({
                        "type": "source",
                        "source": "history",
                        "score": reuse.score,
                        "scope": reuse.scope,
                    }))

                stream_iter = (
                    service.replay_history_answer(question, conversation_id, reuse)
                    if reuse
                    else service.chat_stream(
                        question=question,
                        api_endpoint_id=api_endpoint_id,
                        conversation_id=conversation_id,
                        history=history,
                    )
                )

                try:
                    async for chunk in stream_iter:
                        await websocket.send_text(json.dumps({
                            "type": "chunk",
                            "content": chunk,
                        }))

                    await websocket.send_text(json.dumps({
                        "type": "done",
                        "conversation_id": conversation_id,
                        "source": source,
                    }))
                    logger.info(f"消息处理完成, conversation_id={conversation_id}, source={source}")
                    # 统计埋点：记录一次智能问答交互
                    await log_operation(
                        "chat_message",
                        api_endpoint_id=api_endpoint_id,
                        detail=f"提问({source}): {question[:100]}",
                    )

                except Exception as e:
                    logger.error(f"消息处理异常, conversation_id={conversation_id}, error={e}")
                    await websocket.send_text(json.dumps({
                        "type": "error",
                        "content": str(e),
                    }))

        except WebSocketDisconnect:
            logger.info("WebSocket 连接断开")


async def _ensure_history_loaded(db: AsyncSession, conversation_id: int):
    """确保内存中有该会话的历史记录，如果没有则从数据库加载"""
    from app.services.chat_service import _session_histories

    session_key = str(conversation_id)
    if session_key in _session_histories and len(_session_histories[session_key].messages) > 0:
        return

    result = await db.execute(
        select(ChatMessageRecord).where(
            ChatMessageRecord.conversation_id == conversation_id,
        ).order_by(ChatMessageRecord.created_at)
    )
    records = result.scalars().all()
    if records:
        load_history_from_records(records, conversation_id)
        logger.info(f"从数据库加载会话历史, conversation_id={conversation_id}, 共 {len(records)} 条记录")
