"""pytest 全局配置：测试环境隔离

必须在导入任何 app.* 模块之前设置环境变量：
- DATABASE_URL 指向临时 SQLite 文件，避免污染开发库 codeagent.db
- LLM_API_KEY 提供占位值，绕过 config.py 的启动校验（测试不发真实 LLM 请求）
- AUTH_SECRET 提供固定值，绕过出厂默认密钥的启动校验
- RATE_LIMIT_ENABLED 关闭全局限流，避免批量用例互相干扰；
  限流行为由 tests/test_rate_limit.py 单独覆盖
"""
import os
import tempfile

_TEST_DB = os.path.join(tempfile.gettempdir(), "codeagent_stats_test.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB}"
os.environ["LLM_API_KEY"] = "test-key-no-real-llm-call"
os.environ["AUTH_SECRET"] = "test-auth-secret-not-for-production"
os.environ["RATE_LIMIT_ENABLED"] = "false"

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport


@pytest_asyncio.fixture(autouse=True)
async def fresh_db():
    """每个测试前重建所有表，保证数据隔离"""
    from app.models.database import engine, Base

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


def make_test_user():
    from app.models import User

    return User(id=1, username="test", display_name="测试用户",
                is_admin=True, is_active=True)


@pytest_asyncio.fixture
async def client():
    """带鉴权 override 的 HTTP 测试客户端（当前用户固定为 id=1）"""
    from app.main import app
    from app.api.deps import get_current_user

    app.dependency_overrides[get_current_user] = lambda: make_test_user()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def anon_client():
    """未登录客户端：用于验证 401 鉴权拦截"""
    from app.main import app

    app.dependency_overrides.clear()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


async def seed_stats_data():
    """写入一组固定数据供统计接口测试断言

    - 2 个仓库（1 个 completed）
    - 3 个接口、2 篇文档
    - 1 个会话、3 条消息（2 user / 1 assistant）
    - 4 条操作日志（不同 action）
    - 3 条 LLM Token 记录（不同场景）
    """
    from app.models.database import async_session
    from app.models import (
        Repo, ApiEndpoint, WikiDocument, Conversation,
        ChatMessageRecord, OperationLog, LlmUsageRecord,
    )

    async with async_session() as db:
        db.add_all([
            Repo(id=1, name="repo-a", git_url="https://a.git", status="completed", api_count=2),
            Repo(id=2, name="repo-b", git_url="https://b.git", status="failed"),
        ])
        db.add_all([
            ApiEndpoint(id=101, repo_id=1, symbol_id=1, route_path="/api/users"),
            ApiEndpoint(id=102, repo_id=1, symbol_id=2, route_path="/api/orders"),
            ApiEndpoint(id=103, repo_id=2, symbol_id=3, route_path="/api/items"),
        ])
        db.add_all([
            WikiDocument(repo_id=1, api_endpoint_id=101, content="doc-1", version=1),
            WikiDocument(repo_id=1, api_endpoint_id=101, content="doc-1-v2", version=2),
        ])
        db.add(Conversation(id=1, title="会话1"))
        db.add_all([
            ChatMessageRecord(conversation_id=1, role="user", content="问题1"),
            ChatMessageRecord(conversation_id=1, role="assistant", content="回答1"),
            ChatMessageRecord(conversation_id=1, role="user", content="问题2"),
        ])
        db.add_all([
            OperationLog(action="repo_create", repo_id=1, detail="创建仓库 repo-a"),
            OperationLog(action="parse_trigger", repo_id=1, detail="触发解析"),
            OperationLog(action="wiki_generate", repo_id=1, api_endpoint_id=101, detail="生成文档"),
            OperationLog(action="chat_message", api_endpoint_id=101, detail="提问: xxx"),
        ])
        db.add_all([
            LlmUsageRecord(scene="chat", model="deepseek-chat",
                           prompt_tokens=100, completion_tokens=50, total_tokens=150),
            LlmUsageRecord(scene="chat", model="deepseek-chat",
                           prompt_tokens=200, completion_tokens=100, total_tokens=300),
            LlmUsageRecord(scene="wiki_generate", model="deepseek-chat",
                           prompt_tokens=400, completion_tokens=600, total_tokens=1000),
        ])
        await db.commit()
