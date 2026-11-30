from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from app.models import (
    Repo, ApiEndpoint, WikiDocument, Conversation, ChatMessageRecord,
    OperationLog, LlmUsageRecord, get_db,
)
from app.schemas import (
    StatsOverviewResponse, TokenSummaryResponse, StatsTrendsResponse,
    StatsTrendItem, TokenSceneResponse, OperationLogListResponse,
)
from app.core.logger import get_logger

router = APIRouter()
logger = get_logger("stats")


async def _count(db: AsyncSession, stmt) -> int:
    result = await db.execute(stmt)
    return result.scalar() or 0


def _trend_window(days: int) -> tuple[datetime, datetime]:
    """返回趋势窗口的 (本地零点, 对应 UTC naive 时间)。

    库内 created_at 由 server_default=func.now() 写入，SQLite 下取 UTC；
    若直接拿本地时间与它比较，UTC+8 环境下每天 00:00~08:00 的数据会被整体漏掉
    （不是错位到前一天，而是被 WHERE 直接过滤）。因此比较前先换算到 UTC。
    """
    local_start = (
        datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        - timedelta(days=days - 1)
    )
    return local_start, local_start.astimezone(timezone.utc).replace(tzinfo=None)


def _local_day(dt: datetime | None) -> str | None:
    """库内的 UTC naive 时间 → 本地日期字符串（YYYY-MM-DD）。

    在 Python 侧而非 SQL 侧做日期归组，避免依赖各数据库方言的日期函数，
    同时保证前端展示的日期与用户所在时区一致。
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().strftime("%Y-%m-%d")


@router.get("/overview", response_model=StatsOverviewResponse)
async def get_overview(db: AsyncSession = Depends(get_db)):
    """大盘统计：代码库、接口、文档、会话、操作、Token 消耗总览"""
    repo_total = await _count(db, select(func.count()).select_from(Repo))
    repo_completed = await _count(
        db, select(func.count()).select_from(Repo).where(Repo.status == "completed")
    )
    api_total = await _count(db, select(func.count()).select_from(ApiEndpoint))
    wiki_total = await _count(db, select(func.count()).select_from(WikiDocument))
    # 与会话列表接口口径一致：软删除的会话不计入
    conversation_total = await _count(
        db, select(func.count()).select_from(Conversation).where(Conversation.is_active == True)
    )
    message_total = await _count(db, select(func.count()).select_from(ChatMessageRecord))
    question_total = await _count(
        db, select(func.count()).select_from(ChatMessageRecord).where(ChatMessageRecord.role == "user")
    )
    operation_total = await _count(db, select(func.count()).select_from(OperationLog))

    token_result = await db.execute(
        select(
            func.coalesce(func.sum(LlmUsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(LlmUsageRecord.completion_tokens), 0),
            func.coalesce(func.sum(LlmUsageRecord.total_tokens), 0),
            func.count(),
        ).select_from(LlmUsageRecord)
    )
    prompt_sum, completion_sum, total_sum, calls = token_result.one()

    return StatsOverviewResponse(
        repo_total=repo_total,
        repo_completed=repo_completed,
        api_total=api_total,
        wiki_total=wiki_total,
        conversation_total=conversation_total,
        message_total=message_total,
        question_total=question_total,
        operation_total=operation_total,
        token=TokenSummaryResponse(
            prompt_tokens=prompt_sum,
            completion_tokens=completion_sum,
            total_tokens=total_sum,
            calls=calls,
        ),
    )


@router.get("/trends", response_model=StatsTrendsResponse)
async def get_trends(
    days: int = Query(7, ge=1, le=90, description="统计天数"),
    db: AsyncSession = Depends(get_db),
):
    """趋势统计：按天聚合操作数、提问数、Token 消耗，及 Token 场景分布"""
    start_local, start_utc = _trend_window(days)

    # 按本地日期归组（窗口过滤用 UTC，日期归组用本地，两者不可混用）
    ops_rows = await db.execute(
        select(OperationLog.created_at).where(OperationLog.created_at >= start_utc)
    )
    ops_by_day: dict[str, int] = {}
    for (created_at,) in ops_rows.all():
        day = _local_day(created_at)
        if day:
            ops_by_day[day] = ops_by_day.get(day, 0) + 1

    # 提问数（按天，仅用户消息）
    q_rows = await db.execute(
        select(ChatMessageRecord.created_at)
        .where(ChatMessageRecord.created_at >= start_utc, ChatMessageRecord.role == "user")
    )
    q_by_day: dict[str, int] = {}
    for (created_at,) in q_rows.all():
        day = _local_day(created_at)
        if day:
            q_by_day[day] = q_by_day.get(day, 0) + 1

    # Token 消耗（按天）
    token_rows = await db.execute(
        select(LlmUsageRecord.created_at, LlmUsageRecord.total_tokens)
        .where(LlmUsageRecord.created_at >= start_utc)
    )
    token_by_day: dict[str, int] = {}
    for created_at, total in token_rows.all():
        day = _local_day(created_at)
        if day:
            token_by_day[day] = token_by_day.get(day, 0) + (total or 0)

    # 补全日期区间（无数据的日期填 0）
    items = []
    for offset in range(days):
        day = (start_local + timedelta(days=offset)).strftime("%Y-%m-%d")
        items.append(StatsTrendItem(
            date=day,
            operations=ops_by_day.get(day, 0),
            questions=q_by_day.get(day, 0),
            tokens=token_by_day.get(day, 0),
        ))

    # Token 场景分布（窗口期内）
    scene_rows = await db.execute(
        select(
            LlmUsageRecord.scene,
            func.coalesce(func.sum(LlmUsageRecord.prompt_tokens), 0),
            func.coalesce(func.sum(LlmUsageRecord.completion_tokens), 0),
            func.coalesce(func.sum(LlmUsageRecord.total_tokens), 0),
            func.count(),
        )
        .where(LlmUsageRecord.created_at >= start_utc)
        .group_by(LlmUsageRecord.scene)
        .order_by(func.sum(LlmUsageRecord.total_tokens).desc())
    )
    token_by_scene = [
        TokenSceneResponse(
            scene=scene,
            prompt_tokens=p,
            completion_tokens=c,
            total_tokens=t,
            calls=n,
        )
        for scene, p, c, t, n in scene_rows.all()
    ]

    return StatsTrendsResponse(days=days, items=items, token_by_scene=token_by_scene)


@router.get("/operations", response_model=OperationLogListResponse)
async def list_operations(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    action: str | None = Query(None, description="按操作类型过滤"),
    db: AsyncSession = Depends(get_db),
):
    """操作记录分页列表"""
    base = select(OperationLog)
    if action:
        base = base.where(OperationLog.action == action)

    total = await _count(db, select(func.count()).select_from(base.subquery()))

    rows = await db.execute(
        base.order_by(OperationLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = rows.scalars().all()

    return OperationLogListResponse(total=total, page=page, page_size=page_size, items=items)
