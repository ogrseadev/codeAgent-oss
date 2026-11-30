"""接口限流中间件。

对 /api/ 下的所有端点生效，按来源 IP 做滑动窗口限流，并针对高开销接口
（登录爆破、git clone、LLM 调用）施加更严格的配额。

档位划分：
- auth：登录/改密，防爆破（RATE_LIMIT_AUTH_PER_MINUTE）
- expensive：仓库/链路/Wiki/架构下的**写操作**，会触发 git clone、全量解析或
  LLM 生成（RATE_LIMIT_EXPENSIVE_PER_MINUTE）
- default：其余请求，含上述前缀下的读操作（列表查询、解析状态轮询等）
  （RATE_LIMIT_PER_MINUTE）

注意：读操作必须与写操作分开计数，否则页面轮询（2s/次）与多页面重复拉取列表
会迅速耗尽重接口配额，导致正常浏览被 429 拦截。

实现说明：
- 计数保存在进程内存中，适用于单实例部署。多实例部署时请将 `_WINDOWS`
  替换为 Redis 计数器（本项目已引入 Redis 作为 Celery broker）。
- 默认只信任直连 IP。部署在 Nginx 等反向代理之后时，需显式开启
  `TRUST_PROXY=true`，否则所有请求会被视为来自代理 IP，限流将失效。
"""
import time
from collections import defaultdict, deque
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import settings
from app.core.logger import get_logger

logger = get_logger("rate_limit")

# 限流键(档位:IP) -> 请求时间戳队列（滑动窗口）
_WINDOWS: dict[str, "deque[float]"] = defaultdict(deque)
_LAST_CLEANUP = [time.monotonic()]
_CLEANUP_INTERVAL = 300.0  # 每 5 分钟清理一次过期窗口，避免内存无界增长

# 路径前缀 -> 使用的限流档位
_STRICT_PREFIXES = ("/api/auth/login", "/api/auth/change-password")
_EXPENSIVE_PREFIXES = ("/api/repos", "/api/wiki", "/api/architecture", "/api/chains")

# 只有写操作才会触发 git clone / 全量解析 / LLM 生成；
# 读操作（列表查询、解析状态轮询）必须与写操作分开计数。
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _resolve_limit(path: str, method: str) -> tuple[int, str]:
    """返回 (每分钟上限, 桶名)。桶名用于隔离不同档位的计数。"""
    if any(path.startswith(p) for p in _STRICT_PREFIXES):
        return settings.RATE_LIMIT_AUTH_PER_MINUTE, "auth"

    # 仓库导入会触发 git clone 与全量解析，是开销最大的写操作
    if method in _WRITE_METHODS and any(
        path.startswith(p) for p in _EXPENSIVE_PREFIXES
    ):
        return settings.RATE_LIMIT_EXPENSIVE_PER_MINUTE, "expensive"

    return settings.RATE_LIMIT_PER_MINUTE, "default"


def _client_ip(request: Request) -> str:
    if settings.TRUST_PROXY:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _cleanup(now: float) -> None:
    """清理 1 分钟内无任何请求的窗口条目。"""
    if now - _LAST_CLEANUP[0] < _CLEANUP_INTERVAL:
        return
    _LAST_CLEANUP[0] = now
    for key in [k for k, v in _WINDOWS.items() if not v or now - v[-1] > 60]:
        del _WINDOWS[key]


class RateLimitMiddleware(BaseHTTPMiddleware):
    """滑动窗口限流，超限返回 429 并带 Retry-After 头"""

    async def dispatch(self, request: Request, call_next):
        if not settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        path = request.url.path
        # 健康检查、静态资源与 API 文档不参与限流
        if not path.startswith("/api/") or path == "/api/health":
            return await call_next(request)

        limit, bucket = _resolve_limit(path, request.method)
        if limit <= 0:
            return await call_next(request)

        now = time.monotonic()
        key = f"{bucket}:{_client_ip(request)}"
        window = _WINDOWS[key]

        # 丢弃窗口外的过期时间戳
        while window and now - window[0] > 60:
            window.popleft()

        if len(window) >= limit:
            retry_after = max(1, int(60 - (now - window[0])))
            trace_id = getattr(request.state, "trace_id", "-")
            logger.warning(
                f"[{trace_id}] 触发限流 IP={_client_ip(request)} bucket={bucket} "
                f"limit={limit}/min path={path}"
            )
            return JSONResponse(
                status_code=429,
                content={
                    "detail": f"请求过于频繁，请 {retry_after} 秒后重试",
                    "trace_id": trace_id,
                },
                headers={"Retry-After": str(retry_after)},
            )

        window.append(now)
        _cleanup(now)
        return await call_next(request)
