import asyncio
import traceback
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text, inspect as sa_inspect

from app.config import get_cors_origins, settings
from app.core.logger import setup_logging, get_logger
from app.middleware.logging import LoggingMiddleware
from app.middleware.rate_limit import RateLimitMiddleware
from app.api import repo, chain, chat, wiki, conversation, category, auth, admin, org, stats, architecture, feature_flow, explore
from app.api.deps import get_current_user
from app.models.database import engine, Base

# 初始化日志
setup_logging()
logger = get_logger("main")


async def _conversation_cleanup_loop():
    """后台任务：周期性清理保留期外（CHAT_RETENTION_DAYS）的会话数据

    轻量实现：进程内 asyncio 循环，不依赖 Celery/Redis；单轮异常不中断循环。
    """
    from app.models.database import async_session
    from app.services.conversation_service import (
        CLEANUP_INTERVAL_HOURS, cleanup_expired_conversations,
    )

    # 启动后稍等片刻再执行首轮，避开建表/迁移/管理员引导的启动高峰
    await asyncio.sleep(60)
    while True:
        try:
            async with async_session() as db:
                await cleanup_expired_conversations(db)
        except Exception:
            logger.exception("会话保留期清理任务异常，将在下一周期重试")
        await asyncio.sleep(CLEANUP_INTERVAL_HOURS * 3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await startup()
    from app.tasks.parse_task import run_worker
    stop = asyncio.Event()
    worker = asyncio.create_task(run_worker(stop)) if settings.EMBED_PARSE_WORKER else None
    cleanup_task = asyncio.create_task(_conversation_cleanup_loop())
    try:
        yield
    finally:
        cleanup_task.cancel()
        stop.set()
        if worker:
            await worker


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI 代码解析与链路图生成平台 API",
    lifespan=lifespan,
)

# 中间件注册顺序：后注册的在外层先执行
#   Logging(最外层，注入 trace_id) -> CORS -> RateLimit -> 路由
# CORS 位于限流之外，确保 429 等错误响应同样携带 CORS 头。
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(LoggingMiddleware)


def _trace_id(request: Request) -> str:
    return getattr(request.state, "trace_id", None) or "-"


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """业务异常：返回结构化错误，附带 Trace ID 便于日志检索"""
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, "trace_id": _trace_id(request)},
        headers=getattr(exc, "headers", None),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """参数校验失败：不回显原始输入，避免把请求体内容反射回客户端"""
    errors = [
        {
            "field": ".".join(str(p) for p in err.get("loc", [])[1:]) or "body",
            "message": err.get("msg", "参数错误"),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={"detail": "请求参数校验失败", "errors": errors, "trace_id": _trace_id(request)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """兜底异常处理：记录完整堆栈到日志，仅向客户端返回 Trace ID。

    生产环境下绝不回显异常详情，避免泄露内部路径、SQL 片段与代码结构。
    """
    trace_id = _trace_id(request)
    logger.error(
        f"[{trace_id}] 未捕获异常 {request.method} {request.url.path}\n"
        + traceback.format_exc()
    )
    body = {"detail": "服务器内部错误", "trace_id": trace_id}
    if settings.DEBUG:
        body["error"] = f"{type(exc).__name__}: {exc}"
    return JSONResponse(status_code=500, content=body)

# 注册路由
app.include_router(auth.router, prefix="/api/auth", tags=["认证"])
app.include_router(admin.router, prefix="/api/admin", tags=["管理后台"])
app.include_router(org.router, prefix="/api", tags=["组织架构(只读)"])
app.include_router(repo.router, prefix="/api/repos", tags=["仓库管理"])
app.include_router(chain.router, prefix="/api/chains", tags=["链路图"])
app.include_router(chat.router, prefix="/api/chat", tags=["智能问答"])
app.include_router(wiki.router, prefix="/api/wiki", tags=["Wiki文档"])
# 会话/分类：登录即可访问
app.include_router(
    conversation.router, prefix="/api/conversations", tags=["会话管理"],
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    category.router, prefix="/api/categories", tags=["分类管理"],
    dependencies=[Depends(get_current_user)],
)
# 数据统计：登录即可访问
app.include_router(
    stats.router, prefix="/api/stats", tags=["数据统计"],
    dependencies=[Depends(get_current_user)],
)
# 架构分析：登录即可访问
app.include_router(
    architecture.router, prefix="/api/architecture", tags=["架构分析"],
    dependencies=[Depends(get_current_user)],
)
# 功能流程切片：登录即可访问
app.include_router(
    feature_flow.router, prefix="/api/feature-flow", tags=["功能流程切片"],
    dependencies=[Depends(get_current_user)],
)
# 实时探索分析：WebSocket 内部鉴权（query token）
app.include_router(explore.router, prefix="/api/explore", tags=["实时探索分析"])


async def _bootstrap_admin():
    """首次启动：无用户时创建初始管理员，随机密码打印到日志"""
    import secrets
    from sqlalchemy.ext.asyncio import AsyncSession
    from app.models.database import async_session
    from app.models import User
    from app.core.security import hash_password

    async with async_session() as db:  # type: AsyncSession
        result = await db.execute(text("SELECT COUNT(*) FROM users"))
        count = result.scalar()
        if count:
            return
        password = secrets.token_urlsafe(12)
        admin_user = User(
            username="admin",
            password_hash=hash_password(password),
            display_name="系统管理员",
            is_admin=True,
            is_active=True,
        )
        db.add(admin_user)
        await db.commit()
        logger.warning(
            "=" * 60 + "\n"
            "首次启动：已创建初始管理员账号\n"
            "  用户名: admin\n"
            f"  初始密码: {password}\n"
            "  请立即登录并修改密码！\n" + "=" * 60
        )


async def startup():
    """启动初始化：建表、增量迁移、重置中断状态、引导管理员账号"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

        # 增量迁移：为已有 repos 表添加私有仓库认证列
        def _migrate_repos(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'repos' in insp.get_table_names():
                existing = {col['name'] for col in insp.get_columns('repos')}
                new_cols = {
                    'auth_type': "ALTER TABLE repos ADD COLUMN auth_type VARCHAR(20) DEFAULT 'none'",
                    'auth_username': 'ALTER TABLE repos ADD COLUMN auth_username VARCHAR(255)',
                    'auth_token': 'ALTER TABLE repos ADD COLUMN auth_token VARCHAR(1024)',
                }
                for col_name, alter_sql in new_cols.items():
                    if col_name not in existing:
                        sync_conn.execute(text(alter_sql))
        await conn.run_sync(_migrate_repos)

        # 增量迁移：为已有 symbols 表添加分支条件列
        def _migrate_symbols(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'symbols' in insp.get_table_names():
                existing = {col['name'] for col in insp.get_columns('symbols')}
                if 'branch_conditions' not in existing:
                    sync_conn.execute(text('ALTER TABLE symbols ADD COLUMN branch_conditions TEXT'))
                if 'description' not in existing:
                    sync_conn.execute(text('ALTER TABLE symbols ADD COLUMN description TEXT'))
        await conn.run_sync(_migrate_symbols)

        # 增量迁移：为已有 category_nodes 表添加新列
        def _migrate(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'category_nodes' in insp.get_table_names():
                existing = {col['name'] for col in insp.get_columns('category_nodes')}
                new_cols = {
                    'git_url': 'ALTER TABLE category_nodes ADD COLUMN git_url VARCHAR(1024)',
                    'branch': 'ALTER TABLE category_nodes ADD COLUMN branch VARCHAR(255)',
                    'api_endpoint_id': 'ALTER TABLE category_nodes ADD COLUMN api_endpoint_id INTEGER',
                }
                for col_name, alter_sql in new_cols.items():
                    if col_name not in existing:
                        sync_conn.execute(text(alter_sql))
        await conn.run_sync(_migrate)

        # 增量迁移：为已有 api_endpoints 表添加新列
        def _migrate_endpoints(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'api_endpoints' in insp.get_table_names():
                existing = {col['name'] for col in insp.get_columns('api_endpoints')}
                new_cols = {
                    'framework': 'ALTER TABLE api_endpoints ADD COLUMN framework VARCHAR(50)',
                    'bean_name': 'ALTER TABLE api_endpoints ADD COLUMN bean_name VARCHAR(255)',
                    'class_name': 'ALTER TABLE api_endpoints ADD COLUMN class_name VARCHAR(255)',
                }
                for col_name, alter_sql in new_cols.items():
                    if col_name not in existing:
                        sync_conn.execute(text(alter_sql))
        await conn.run_sync(_migrate_endpoints)

        # 增量迁移：为已有 repos 表添加 created_by 列
        def _migrate_repos(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'repos' in insp.get_table_names():
                existing = {col['name'] for col in insp.get_columns('repos')}
                for name, col_type in (("analysis_commit", "VARCHAR(64)"), ("analysis_engines", "TEXT"), ("analysis_id", "VARCHAR(32)")):
                    if name not in existing:
                        sync_conn.execute(text(f"ALTER TABLE repos ADD COLUMN {name} {col_type}"))
                if 'created_by' not in existing:
                    sync_conn.execute(text('ALTER TABLE repos ADD COLUMN created_by INTEGER'))
        await conn.run_sync(_migrate_repos)

        # 增量迁移：为已有 call_edges 表添加调用点列（同一 callee 多次调用区分 + 条件描述）
        def _migrate_call_edges(sync_conn):
            insp = sa_inspect(sync_conn)
            if 'call_edges' in insp.get_table_names():
                sync_conn.execute(text('CREATE INDEX IF NOT EXISTS ix_call_edges_repo_caller ON call_edges (repo_id, caller_id)'))
                existing = {col['name'] for col in insp.get_columns('call_edges')}
                if 'call_site_line' not in existing:
                    sync_conn.execute(text('ALTER TABLE call_edges ADD COLUMN call_site_line INTEGER'))
                if 'condition' not in existing:
                    sync_conn.execute(text('ALTER TABLE call_edges ADD COLUMN condition VARCHAR(512)'))
        await conn.run_sync(_migrate_call_edges)
        def migrate_symbol_calls(sync_conn):
            if "unresolved_calls" not in {c["name"] for c in sa_inspect(sync_conn).get_columns("symbols")}:
                sync_conn.execute(text("ALTER TABLE symbols ADD COLUMN unresolved_calls TEXT"))
        await conn.run_sync(migrate_symbol_calls)

    # 初始管理员引导
    await _bootstrap_admin()


@app.get("/api/health")
async def health_check():
    return {"status": "ok", "version": settings.APP_VERSION}
