import time
import uuid
import logging
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from app.core.logger import get_logger

logger = get_logger("api")


class LoggingMiddleware(BaseHTTPMiddleware):
    """请求日志中间件：记录每个 HTTP 请求的方法、路径、状态码、耗时和 Trace ID"""

    async def dispatch(self, request: Request, call_next):
        trace_id = request.headers.get("X-Trace-ID", uuid.uuid4().hex[:12])
        start = time.time()

        # 将 trace_id 注入 request.state，供后续接口使用
        request.state.trace_id = trace_id

        logger.info(f"[{trace_id}] --> {request.method} {request.url.path}")

        try:
            response: Response = await call_next(request)
        except Exception as exc:
            elapsed = (time.time() - start) * 1000
            logger.error(f"[{trace_id}] <-- {request.method} {request.url.path} 500 {elapsed:.0f}ms error={exc}")
            raise

        elapsed = (time.time() - start) * 1000
        level = logging.WARNING if response.status_code >= 400 else logging.INFO
        logger.log(level, f"[{trace_id}] <-- {request.method} {request.url.path} {response.status_code} {elapsed:.0f}ms")

        response.headers["X-Trace-ID"] = trace_id
        return response
