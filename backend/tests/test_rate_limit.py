"""限流中间件测试

全局限流在 conftest 中默认关闭，本文件通过 monkeypatch 打开并压低阈值，
单独验证档位划分与 429 响应。
"""
import pytest
from httpx import AsyncClient, ASGITransport

from app.config import settings
from app.middleware.rate_limit import _WINDOWS


@pytest.fixture
def enable_rate_limit(monkeypatch):
    """开启限流并设置极小阈值，同时清空全局窗口避免用例互相影响"""
    _WINDOWS.clear()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(settings, "RATE_LIMIT_PER_MINUTE", 3)
    monkeypatch.setattr(settings, "RATE_LIMIT_AUTH_PER_MINUTE", 2)
    monkeypatch.setattr(settings, "RATE_LIMIT_EXPENSIVE_PER_MINUTE", 1)
    yield
    _WINDOWS.clear()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)


def _client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _auth_override(app):
    """绕过登录，固定当前用户为 id=1"""
    from app.api.deps import get_current_user
    from app.models import User

    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, username="test", display_name="测试用户", is_admin=True, is_active=True
    )


@pytest.mark.asyncio
async def test_health_bypass_rate_limit(enable_rate_limit):
    """健康检查不应被限流，否则容器存活探针会被误杀"""
    from app.main import app

    async with _client(app) as c:
        codes = [(await c.get("/api/health")).status_code for _ in range(10)]

    assert set(codes) == {200}


@pytest.mark.asyncio
async def test_global_limit_returns_429(enable_rate_limit):
    """普通接口超过默认配额后返回 429"""
    from app.main import app

    _auth_override(app)
    try:
        async with _client(app) as c:
            codes = [(await c.get("/api/stats/overview")).status_code for _ in range(6)]
    finally:
        app.dependency_overrides.clear()

    assert codes[:3] == [200, 200, 200], f"配额内请求应全部放行，实际: {codes}"
    assert codes[3] == 429, f"超出配额应立即返回 429，实际: {codes}"


@pytest.mark.asyncio
async def test_auth_endpoint_has_stricter_limit(enable_rate_limit):
    """登录接口使用更严格的配额，防暴力破解"""
    from app.main import app

    async with _client(app) as c:
        codes = [
            (await c.post("/api/auth/login", json={"username": "x", "password": "y"})).status_code
            for _ in range(4)
        ]

    assert codes[:2] == [401, 401], f"配额内应正常返回认证失败，实际: {codes}"
    assert 429 in codes[2:], f"登录接口应更快触发限流，实际: {codes}"


@pytest.mark.asyncio
async def test_expensive_endpoint_returns_429(enable_rate_limit):
    """触发 git clone / LLM 调用的重接口配额最低"""
    from app.main import app

    _auth_override(app)
    _WINDOWS.clear()
    try:
        async with _client(app) as c:
            payload = {"git_url": "https://example.com/a.git"}
            first = await c.post("/api/repos", json=payload)
            second = await c.post("/api/repos", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert first.status_code != 429, "首次请求应放行"
    assert second.status_code == 429, "重接口第二次请求即应被拦截"


@pytest.mark.asyncio
async def test_read_endpoints_under_heavy_prefix_use_default_quota(enable_rate_limit):
    """重接口前缀下的读操作（列表/状态查询）走默认配额，不与 git clone 抢额度"""
    from app.main import app

    _auth_override(app)
    _WINDOWS.clear()
    try:
        async with _client(app) as c:
            # expensive 档阈值=1，若读接口被误判为重接口，第 2 次请求即 429
            codes = [(await c.get("/api/repos")).status_code for _ in range(4)]
    finally:
        app.dependency_overrides.clear()

    assert codes[:3] == [200, 200, 200], f"读接口应走默认档(3/min)，实际: {codes}"
    assert codes[3] == 429


@pytest.mark.asyncio
async def test_429_response_contains_trace_id_and_retry_after(enable_rate_limit):
    """429 响应需携带 Trace ID 与 Retry-After，便于前端重试与日志排查"""
    from app.main import app

    _auth_override(app)
    _WINDOWS.clear()
    try:
        async with _client(app) as c:
            payload = {"git_url": "https://example.com/a.git"}
            await c.post("/api/repos", json=payload)
            resp = await c.post("/api/repos", json=payload)
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 429
    assert resp.headers.get("Retry-After"), "缺少 Retry-After 响应头"
    assert resp.json().get("trace_id"), "缺少 trace_id，无法与服务端日志对应"
    assert "detail" in resp.json()


@pytest.mark.asyncio
async def test_rate_limit_disabled_passes_through():
    """关闭限流（conftest 默认值）时不应拦截任何请求"""
    from app.main import app

    _auth_override(app)
    try:
        async with _client(app) as c:
            codes = [(await c.get("/api/stats/overview")).status_code for _ in range(10)]
    finally:
        app.dependency_overrides.clear()

    assert set(codes) == {200}, f"限流关闭时不应出现 429，实际: {codes}"
