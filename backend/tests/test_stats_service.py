"""stats_service 埋点服务单元测试：写入正确性、截断、异常吞没"""
import pytest

from app.services.stats_service import log_operation, record_llm_usage
from tests.conftest import seed_stats_data


async def _fetch_all(model):
    from sqlalchemy import select
    from app.models.database import async_session

    async with async_session() as db:
        result = await db.execute(select(model))
        return result.scalars().all()


async def test_log_operation_writes_record():
    await log_operation("repo_create", repo_id=1, api_endpoint_id=101, detail="创建仓库 repo-a")

    from app.models import OperationLog
    records = await _fetch_all(OperationLog)
    assert len(records) == 1
    rec = records[0]
    assert rec.action == "repo_create"
    assert rec.repo_id == 1
    assert rec.api_endpoint_id == 101
    assert rec.detail == "创建仓库 repo-a"
    assert rec.created_at is not None


async def test_log_operation_truncates_long_detail():
    long_detail = "x" * 800
    await log_operation("chat_message", detail=long_detail)

    from app.models import OperationLog
    records = await _fetch_all(OperationLog)
    assert len(records[0].detail) == 500


async def test_record_llm_usage_writes_fields():
    usage = {"input_tokens": 120, "output_tokens": 80, "total_tokens": 200}
    await record_llm_usage("wiki_generate", usage, model="deepseek-chat")

    from app.models import LlmUsageRecord
    records = await _fetch_all(LlmUsageRecord)
    assert len(records) == 1
    rec = records[0]
    assert rec.scene == "wiki_generate"
    assert rec.model == "deepseek-chat"
    assert rec.prompt_tokens == 120
    assert rec.completion_tokens == 80
    assert rec.total_tokens == 200


async def test_record_llm_usage_none_usage_no_write():
    await record_llm_usage("chat", None, model="deepseek-chat")

    from app.models import LlmUsageRecord
    assert await _fetch_all(LlmUsageRecord) == []


async def test_record_llm_usage_swallows_db_error(monkeypatch):
    """数据库异常时仅记警告，不影响主业务流程"""
    import app.models.database as database_module

    class _Boom:
        def __call__(self, *args, **kwargs):
            raise RuntimeError("db down")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(database_module, "async_session", _Boom())

    # 不应抛出异常
    await record_llm_usage("chat", {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2})
    await log_operation("repo_create", detail="should not raise")

    # 恢复真实 session 后验证确实没有数据写入
    monkeypatch.undo()

    from app.models import LlmUsageRecord, OperationLog
    assert await _fetch_all(LlmUsageRecord) == []
    assert await _fetch_all(OperationLog) == []


async def test_seed_helper_writes_expected_counts():
    """验证测试数据准备函数本身（供后续 API 测试复用的信心保证）"""
    await seed_stats_data()

    from app.models import Repo, OperationLog, LlmUsageRecord
    assert len(await _fetch_all(Repo)) == 2
    assert len(await _fetch_all(OperationLog)) == 4
    assert len(await _fetch_all(LlmUsageRecord)) == 3
