"""会话保留期管理：问答数据仅持久化最近 N 天（CHAT_RETENTION_DAYS）

两层机制：
- 查询侧：会话列表只返回保留期内活跃（updated_at）的会话，
  保证清理任务运行前过期数据也不可见
- 清理侧：后台任务（main._conversation_cleanup_loop）周期性清理，控制库体积
  - 活跃但过期的会话：软删除 + 硬删消息 + 清内存对话记忆
  - 已软删除会话（含用户手动删除）的残留消息：硬删（会话壳保留）

时间口径：库内 created_at/updated_at 由 server_default=func.now() 写入，
SQLite 下为 UTC（同 stats 时区修复的坑），比较必须用 UTC naive。
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.logger import get_logger
from app.models import ChatMessageRecord, Conversation

# 注意：不要在模块顶层 import chat_service —— chat_service 依赖
# qa_memory_service，后者又要用到本模块的 retention_cutoff，顶层导入会成环。
# 需要清理内存对话记忆时在函数内延迟导入。

logger = get_logger("conversation_service")

# 后台清理任务的运行间隔（小时）
CLEANUP_INTERVAL_HOURS = 24


def retention_cutoff() -> datetime | None:
    """保留期截止时间（UTC naive）；CHAT_RETENTION_DAYS <= 0 时返回 None 表示禁用"""
    if settings.CHAT_RETENTION_DAYS <= 0:
        return None
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    return now_utc - timedelta(days=settings.CHAT_RETENTION_DAYS)


async def cleanup_expired_conversations(db: AsyncSession) -> int:
    """清理保留期外的会话数据，返回本次处理的会话数

    - is_active 且 updated_at < cutoff：软删除会话 + 硬删消息 + 清内存记忆
    - 已软删除的会话：硬删残留消息（壳保留，列表本就不展示）
    """
    cutoff = retention_cutoff()
    if cutoff is None:
        return 0

    expired_ids = list((await db.execute(
        select(Conversation.id).where(
            Conversation.is_active == True,  # noqa: E712
            Conversation.updated_at < cutoff,
        )
    )).scalars())
    inactive_ids = list((await db.execute(
        select(Conversation.id).where(Conversation.is_active == False)  # noqa: E712
    )).scalars())

    if not expired_ids and not inactive_ids:
        return 0

    targets = expired_ids + inactive_ids
    await db.execute(
        delete(ChatMessageRecord).where(ChatMessageRecord.conversation_id.in_(targets))
    )
    if expired_ids:
        await db.execute(
            update(Conversation)
            .where(Conversation.id.in_(expired_ids))
            .values(is_active=False)
        )
    await db.commit()

    # 同步清理内存中的对话记忆（LangChain 历史）
    from app.services.chat_service import clear_session_history

    for cid in targets:
        clear_session_history(str(cid))

    logger.info(
        f"会话保留期清理完成: 软删过期会话 {len(expired_ids)} 个, "
        f"清除已删会话残留消息 {len(inactive_ids)} 个, 共删除 {len(targets)} 个会话的消息"
    )
    return len(targets)
