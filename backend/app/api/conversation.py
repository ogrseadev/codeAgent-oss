from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import or_, select
from app.models import get_db, ApiEndpoint, Conversation, ChatMessageRecord
from app.schemas import (
    ConversationCreate, ConversationResponse,
    ConversationDetailResponse, ChatMessageRecordResponse,
    ChatMessageFeedback,
)
from app.core.logger import get_logger
from app.services.conversation_service import retention_cutoff

router = APIRouter()
logger = get_logger("conversation")


def _endpoint_label(endpoint: ApiEndpoint | None, endpoint_id: int | None) -> str | None:
    """接口可读标识：优先 "METHOD /path"，缺失时退化为 "接口 #id" """
    if endpoint is None:
        return f"接口 #{endpoint_id}" if endpoint_id else None
    label = f"{(endpoint.http_method or '').upper()} {endpoint.route_path or ''}".strip()
    return label or f"接口 #{endpoint.id}"


async def _attach_endpoint_labels(
    db: AsyncSession, conversations: list[Conversation],
) -> list[ConversationResponse]:
    """为会话补充所属接口标识（一次批量查询，避免 N+1）"""
    endpoint_ids = {c.api_endpoint_id for c in conversations if c.api_endpoint_id}
    endpoints: dict[int, ApiEndpoint] = {}
    if endpoint_ids:
        rows = (await db.execute(
            select(ApiEndpoint).where(ApiEndpoint.id.in_(endpoint_ids))
        )).scalars().all()
        endpoints = {e.id: e for e in rows}

    responses: list[ConversationResponse] = []
    for conv in conversations:
        resp = ConversationResponse.model_validate(conv)
        if conv.api_endpoint_id:
            resp.api_endpoint_label = _endpoint_label(
                endpoints.get(conv.api_endpoint_id), conv.api_endpoint_id,
            )
        responses.append(resp)
    return responses


@router.get("", response_model=list[ConversationResponse])
async def list_conversations(
    api_endpoint_id: int = None,
    repo_id: int = None,
    db: AsyncSession = Depends(get_db),
):
    """获取会话列表，可按 api_endpoint_id 或 repo_id 筛选

    repo_id 维度用于「同一仓库下所有接口」的历史会话：早期会话只落了
    api_endpoint_id 未落 repo_id，这里按接口归属一并纳入，避免旧会话查不到。
    """
    logger.info(f"获取会话列表, api_endpoint_id={api_endpoint_id}, repo_id={repo_id}")
    query = select(Conversation).where(Conversation.is_active == True)
    # 保留期过滤：即使清理任务尚未运行，过期会话也不展示
    cutoff = retention_cutoff()
    if cutoff is not None:
        query = query.where(Conversation.updated_at >= cutoff)
    if api_endpoint_id:
        query = query.where(Conversation.api_endpoint_id == api_endpoint_id)
    if repo_id:
        query = query.where(or_(
            Conversation.repo_id == repo_id,
            Conversation.api_endpoint_id.in_(
                select(ApiEndpoint.id).where(ApiEndpoint.repo_id == repo_id)
            ),
        ))
    query = query.order_by(Conversation.updated_at.desc())

    result = await db.execute(query)
    conversations = list(result.scalars().all())
    responses = await _attach_endpoint_labels(db, conversations)
    logger.info(f"获取会话列表完成, 共 {len(responses)} 个")
    return responses


@router.post("", response_model=ConversationResponse)
async def create_conversation(
    data: ConversationCreate,
    db: AsyncSession = Depends(get_db),
):
    """创建新会话"""
    logger.info(f"创建会话, title={data.title}, api_endpoint_id={data.api_endpoint_id}")
    conv = Conversation(
        title=data.title,
        api_endpoint_id=data.api_endpoint_id,
        repo_id=data.repo_id,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    logger.info(f"创建会话成功, conversation_id={conv.id}")
    return conv


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
):
    """获取会话详情（含消息历史）"""
    logger.info(f"获取会话详情, conversation_id={conversation_id}")
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        logger.warning(f"会话不存在, conversation_id={conversation_id}")
        raise HTTPException(status_code=404, detail="会话不存在")

    result = await db.execute(
        select(ChatMessageRecord).where(
            ChatMessageRecord.conversation_id == conversation_id,
        ).order_by(ChatMessageRecord.created_at)
    )
    messages = result.scalars().all()

    response = ConversationDetailResponse.model_validate(conv)
    if conv.api_endpoint_id:
        endpoint = await db.get(ApiEndpoint, conv.api_endpoint_id)
        response.api_endpoint_label = _endpoint_label(endpoint, conv.api_endpoint_id)
    response.messages = [ChatMessageRecordResponse.model_validate(m) for m in messages]
    logger.info(f"获取会话详情完成, conversation_id={conversation_id}, 共 {len(messages)} 条消息")
    return response


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
):
    """软删除会话"""
    logger.info(f"删除会话, conversation_id={conversation_id}")
    conv = await db.get(Conversation, conversation_id)
    if not conv:
        logger.warning(f"删除会话失败, 会话不存在, conversation_id={conversation_id}")
        raise HTTPException(status_code=404, detail="会话不存在")

    conv.is_active = False
    await db.commit()

    # 清除内存中的历史
    from app.services.chat_service import clear_session_history
    clear_session_history(str(conversation_id))

    logger.info(f"删除会话成功, conversation_id={conversation_id}")
    return {"status": "ok"}


@router.post("/feedback", response_model=ChatMessageRecordResponse)
async def feedback_message(
    data: ChatMessageFeedback,
    db: AsyncSession = Depends(get_db),
):
    """为消息添加反馈（自进化核心接口）"""
    logger.info(f"消息反馈, message_id={data.message_id}, feedback={data.feedback}")
    record = await db.get(ChatMessageRecord, data.message_id)
    if not record:
        logger.warning(f"消息不存在, message_id={data.message_id}")
        raise HTTPException(status_code=404, detail="消息不存在")

    if data.feedback not in ("positive", "negative"):
        logger.warning(f"反馈值无效, feedback={data.feedback}")
        raise HTTPException(status_code=400, detail="反馈值必须为 positive 或 negative")

    record.feedback = data.feedback
    await db.commit()
    await db.refresh(record)
    logger.info(f"消息反馈成功, message_id={data.message_id}")
    return record
