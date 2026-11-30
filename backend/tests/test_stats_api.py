"""统计接口测试：overview 汇总 / trends 补零与场景分布 / operations 分页过滤 / 鉴权"""
from datetime import datetime

from tests.conftest import seed_stats_data


async def test_overview_aggregates_all_counters(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/overview")
    assert resp.status_code == 200
    data = resp.json()

    assert data["repo_total"] == 2
    assert data["repo_completed"] == 1
    assert data["api_total"] == 3
    assert data["wiki_total"] == 2
    assert data["conversation_total"] == 1
    assert data["message_total"] == 3
    assert data["question_total"] == 2  # 仅 role=user
    assert data["operation_total"] == 4

    token = data["token"]
    assert token["prompt_tokens"] == 100 + 200 + 400
    assert token["completion_tokens"] == 50 + 100 + 600
    assert token["total_tokens"] == 150 + 300 + 1000
    assert token["calls"] == 3


async def test_overview_empty_db_returns_zeros(client):
    resp = await client.get("/api/stats/overview")
    assert resp.status_code == 200
    data = resp.json()
    assert data["repo_total"] == 0
    assert data["token"]["total_tokens"] == 0
    assert data["token"]["calls"] == 0


async def test_trends_fills_missing_days(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/trends", params={"days": 7})
    assert resp.status_code == 200
    data = resp.json()

    assert data["days"] == 7
    items = data["items"]
    assert len(items) == 7
    # 日期升序、连续、格式 YYYY-MM-DD
    dates = [item["date"] for item in items]
    assert dates == sorted(dates)
    assert dates[-1] == datetime.now().strftime("%Y-%m-%d")

    # 所有数据都落在今天：仅最后一项非零
    today = items[-1]
    assert today["operations"] == 4
    assert today["questions"] == 2
    assert today["tokens"] == 1450
    for item in items[:-1]:
        assert item["operations"] == 0
        assert item["questions"] == 0
        assert item["tokens"] == 0


async def test_trends_days_boundary(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/trends", params={"days": 1})
    assert resp.status_code == 200
    assert len(resp.json()["items"]) == 1

    # 超出范围的 days 参数被拒绝
    resp = await client.get("/api/stats/trends", params={"days": 91})
    assert resp.status_code == 422


async def test_trends_token_by_scene_ordered_desc(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/trends", params={"days": 7})
    scenes = resp.json()["token_by_scene"]

    # wiki_generate(1000) > chat(150+300)
    assert [s["scene"] for s in scenes] == ["wiki_generate", "chat"]
    assert scenes[0]["total_tokens"] == 1000
    assert scenes[1]["total_tokens"] == 450
    assert scenes[1]["calls"] == 2
    assert scenes[1]["prompt_tokens"] == 300
    assert scenes[1]["completion_tokens"] == 150


async def test_trends_excludes_old_records(client):
    """窗口期外的记录不参与趋势统计"""
    from sqlalchemy import update
    from app.models.database import async_session
    from app.models import LlmUsageRecord, OperationLog

    await seed_stats_data()
    async with async_session() as db:
        old = datetime(2020, 1, 1)
        await db.execute(update(LlmUsageRecord).values(created_at=old))
        await db.execute(update(OperationLog).values(created_at=old))
        await db.commit()

    resp = await client.get("/api/stats/trends", params={"days": 7})
    data = resp.json()
    assert all(item["tokens"] == 0 for item in data["items"])
    assert data["token_by_scene"] == []


async def test_operations_pagination(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/operations", params={"page": 1, "page_size": 2})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 4
    assert data["page"] == 1
    assert data["page_size"] == 2
    assert len(data["items"]) == 2

    # 第二页
    resp = await client.get("/api/stats/operations", params={"page": 2, "page_size": 2})
    data = resp.json()
    assert len(data["items"]) == 2

    # 越界页返回空列表而非报错
    resp = await client.get("/api/stats/operations", params={"page": 9, "page_size": 2})
    data = resp.json()
    assert data["items"] == []


async def test_operations_filter_by_action(client):
    await seed_stats_data()

    resp = await client.get("/api/stats/operations", params={"action": "chat_message"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    assert data["items"][0]["action"] == "chat_message"
    assert data["items"][0]["detail"] == "提问: xxx"


async def test_stats_requires_auth(anon_client):
    """未登录访问统计接口返回 401"""
    for path in ["/api/stats/overview", "/api/stats/trends", "/api/stats/operations"]:
        resp = await anon_client.get(path)
        assert resp.status_code == 401, f"{path} 应要求登录"
