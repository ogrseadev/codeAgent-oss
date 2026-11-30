"""统计埋点服务：操作日志与 LLM Token 消耗记录

统一使用独立数据库会话写入，失败仅记录警告，不影响主业务流程。
"""
from app.core.logger import get_logger

logger = get_logger("stats")


async def log_operation(
    action: str,
    repo_id: int | None = None,
    api_endpoint_id: int | None = None,
    detail: str | None = None,
):
    """记录一次用户操作（独立会话写入）"""
    try:
        from app.models.database import async_session
        from app.models import OperationLog

        async with async_session() as db:
            db.add(OperationLog(
                action=action,
                repo_id=repo_id,
                api_endpoint_id=api_endpoint_id,
                detail=detail[:500] if detail else None,
            ))
            await db.commit()
    except Exception as e:
        logger.warning(f"写入操作日志失败: action={action}, error={e}")


async def record_llm_usage(scene: str, usage: dict | None, model: str | None = None):
    """记录一次 LLM 调用的 token 消耗

    usage 为 LangChain 的 usage_metadata: {input_tokens, output_tokens, total_tokens}
    """
    if not usage:
        return
    try:
        from app.models.database import async_session
        from app.models import LlmUsageRecord

        async with async_session() as db:
            db.add(LlmUsageRecord(
                scene=scene,
                model=model,
                prompt_tokens=usage.get("input_tokens", 0),
                completion_tokens=usage.get("output_tokens", 0),
                total_tokens=usage.get("total_tokens", 0),
            ))
            await db.commit()
    except Exception as e:
        logger.warning(f"写入 Token 记录失败: scene={scene}, error={e}")
