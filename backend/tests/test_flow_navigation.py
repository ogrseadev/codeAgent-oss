import json
from unittest.mock import patch

from sqlalchemy import select
from app.core.parser.parser_factory import ParserFactory
from app.models import Repo, Symbol, CallEdge, ApiEndpoint
from app.models.database import async_session
from app.models.models import FileParseCache, FlowBinding
from app.services.parser_service import ParserService


async def test_rule_search_pagination_and_deep_sites(client):
    async with async_session() as db:
        db.add(Repo(id=1, name="rules", git_url="fixture", created_by=1))
        db.add_all(Symbol(id=i, repo_id=1, name=f"rule{i}", kind="function", file_path="rules.py",
                          start_line=i, end_line=i) for i in range(1, 106))
        db.add(ApiEndpoint(id=1, repo_id=1, symbol_id=1, route_path="/rules"))
        db.add_all(CallEdge(repo_id=1, caller_id=3, callee_id=i, call_site_line=i, condition=f"case {i-3}")
                   for i in range(4, 104))
        db.add_all([CallEdge(repo_id=1, caller_id=1, callee_id=2), CallEdge(repo_id=1, caller_id=2, callee_id=3),
                    CallEdge(repo_id=1, caller_id=3, callee_id=104, call_site_line=110, condition="库存失败"),
                    CallEdge(repo_id=1, caller_id=3, callee_id=104, call_site_line=111, condition="支付超时")])
        await db.commit()
    path = "/api/chains/repos/1/symbols/3/calls"
    first = (await client.get(path)).json()
    second = (await client.get(path, params={"offset":20})).json()
    stale = await client.get(path, params={"analysis_id":"old-batch"})
    assert stale.status_code == 409
    assert first["total"] == 102 and len(first["items"]) == 20
    assert not {e["id"] for e in first["items"]}.intersection(e["id"] for e in second["items"])
    result = (await client.get(path, params={"search":"case 37"})).json()
    assert result["total"] == 1 and result["items"][0]["name"] == "rule40"
    graph = (await client.get("/api/chains/endpoints/1/graph")).json()
    edge = next(e for e in graph["edges"] if e["target"] == "sym_104")
    assert [(s["line"], s["condition"]) for s in edge["sites"]] == [(110,"库存失败"), (111,"支付超时")]
    from unittest.mock import AsyncMock
    from app.services.feature_flow_service import FeatureFlowService
    async with async_session() as db:
        repo = await db.get(Repo, 1)
        repo.status = "completed"
        await db.commit()
        service = FeatureFlowService(db)
        with patch.object(service.llm, "generate_feature_flow_narrative", new=AsyncMock(return_value={"title":"rules"})):
            overview = await service.analyze([1], "rules")
        outgoing = [e for e in overview["slice"]["edges"] if e["source"] == 3]
        assert len(outgoing) == 6
        assert (await service.get_flow(overview["flowId"]))["slice"] == overview["slice"]


async def test_core_entry_and_file_cache_survive_reparse(client, tmp_path):
    (tmp_path / "entry.py").write_text("from fastapi import FastAPI\napp=FastAPI()\n@app.get('/pay')\ndef pay():\n    pass\n")
    extra = tmp_path / "other.py"
    extra.write_text("def other():\n    pass\n")
    async with async_session() as db:
        db.add(Repo(id=1, name="payment", git_url="fixture", created_by=1))
        await db.commit()
        await ParserService(db).parse_repo(1, str(tmp_path))
        await db.commit()
    url = "/api/chains/repos/1/endpoints"
    ep = (await client.get(url)).json()[0]
    assert (await client.put(f"{url}/{ep['id']}/core", json={"module":"结算"})).status_code == 200
    parser = ParserFactory.get_parser("python")
    extra.write_text("def changed():\n    pass\n")
    async with async_session() as db:
        with patch.object(parser, "parse_file", wraps=parser.parse_file) as parse:
            await ParserService(db).parse_repo(1, str(tmp_path))
            assert [call.args[1] for call in parse.call_args_list] == ["other.py"]
        await db.commit()
        extra.unlink()
        await ParserService(db).parse_repo(1, str(tmp_path))
        await db.commit()
        assert not await db.get(FileParseCache, (1, "other.py"))
    ep = (await client.get(url)).json()[0]
    assert ep["core_module"] == "结算"
    assert (await client.put(f"{url}/{ep['id']}/core", json={"module":""})).status_code == 200
    assert (await client.get(url)).json()[0]["core_module"] is None


async def test_boundaries_filter_inaccessible_receivers(client, tmp_path):
    folder = tmp_path / ".codeagent"
    folder.mkdir()
    (tmp_path / "Sender.java").write_text("class Sender {\n void sendRefund() {}\n}\n")
    (folder / "flow-links.json").write_text(json.dumps([dict(file="Sender.java", signature="sendRefund():void",
                                                            transport="callback", channel="refund", direction="send")]))
    async with async_session() as db:
        db.add_all(Repo(id=i, name=f"repo{i}", git_url="fixture", created_by=1 if i<3 else 7) for i in (1,2,3))
        await db.commit()
        await ParserService(db).parse_repo(1,str(tmp_path))
        sender = await db.scalar(select(Symbol.id).where(Symbol.name == "sendRefund"))
        for rid in (2,3):
            db.add(Symbol(id=rid*100, repo_id=rid,name="refund",kind="function",file_path="receiver.py",start_line=5,end_line=6))
            db.add(FlowBinding(repo_id=rid,symbol_id=rid*100,transport="callback",channel="refund",direction="receive",
                               line=5,evidence=".codeagent/flow-links.json"))
        await db.commit()
    page=(await client.get(f"/api/chains/repos/1/symbols/{sender}/calls")).json()
    assert [t["repo_id"] for t in page["boundaries"][0]["targets"]] == [2]


async def test_kafka_literals_are_bound_but_dynamic_topics_are_not(tmp_path):
    import pytest
    from app.core.parser.java_dual_engine_parser import SpoonEngine
    if not SpoonEngine(str(tmp_path)).is_available():
        pytest.skip("requires Spoon")
    (tmp_path / "Refund.java").write_text('''import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.kafka.annotation.KafkaListener;
class Refund {
    KafkaTemplate<String,String> kafka;
    void publish(String channel) {
        kafka.send("refund.requested", "event");
        kafka.send(channel, "event");
    }
    @KafkaListener(topics="refund.requested")
    void consume(String event) {}
}
''')
    async with async_session() as db:
        db.add(Repo(id=1, name="refund", git_url="fixture"))
        await db.commit()
        await ParserService(db).parse_repo(1,str(tmp_path))
        await db.flush()
        bindings = await db.execute(select(FlowBinding.direction, FlowBinding.channel))
        assert set(bindings) == {("send","refund.requested"), ("receive","refund.requested")}
