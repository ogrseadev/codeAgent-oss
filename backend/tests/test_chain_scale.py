import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.core.parser.java_dual_engine_parser import SpoonEngine
from app.core.tracer.chain_tracer import ChainTracer
from app.models import ApiEndpoint, CallEdge, Repo, Symbol
from app.models.database import async_session
from app.services.chain_service import ChainService
from app.services.parser_service import ParserService


async def test_frontier_query_preserves_rules_and_reports_limits():
    async with async_session() as db:
        db.add_all(CallEdge(repo_id=1, caller_id=1, callee_id=n, call_site_line=n)
                   for n in range(2, 102))
        db.add(CallEdge(repo_id=1, caller_id=38, callee_id=102, call_site_line=5))
        db.add(CallEdge(repo_id=1, caller_id=102, callee_id=1, call_site_line=8))
        await db.flush()
        tracer = ChainTracer(db)
        nodes, _ = await tracer.trace(1, 1, max_depth=1, max_nodes=200)
        assert len(nodes) == 101 and tracer.depth_limited and not tracer.node_limited
        nodes, edges = await tracer.trace(1, 1, max_depth=2, max_nodes=200)
        assert len(nodes) == 102 and not tracer.depth_limited
        assert any(e["caller_id"] == 102 and e["callee_id"] == 1 for e in edges)
        nodes, edges = await tracer.trace(1, 1, max_depth=2, max_nodes=30)
        assert len(nodes) == 30 and tracer.node_limited
        assert all(e["callee_id"] in nodes for e in edges)
        plan = await db.execute(text(
            "EXPLAIN QUERY PLAN SELECT * FROM call_edges WHERE repo_id=1 AND caller_id IN (1, 38) ORDER BY caller_id, id"
        ))
        assert "ix_call_edges_repo_caller" in str(plan.all())


async def test_ambiguous_receiver_has_candidates_without_fabricated_edges(tmp_path):
    (tmp_path / "main.py").write_text("def route(service):\n    service.process()\n")
    for owner in ("Inventory", "Payment"):
        (tmp_path / f"{owner}.py").write_text(f"class {owner}:\n    def process(self):\n        pass\n")
    async with async_session() as db:
        db.add(Repo(id=1, name="test", git_url="fixture"))
        await db.commit()
        await ParserService(db).parse_repo(1, str(tmp_path))
        root = (await db.scalars(select(Symbol).where(Symbol.name == "route"))).one()
        graph = await ChainService(db).build_symbol_chain_graph(root.id, 1)
        assert not graph.edges
        assert len(graph.nodes[0].unresolved_calls[0]["candidates"]) == 2


async def test_payment_control_flow_and_overload_target():
    repo = Path(__file__).parent / "fixtures" / "payment"
    if not SpoonEngine(str(repo)).is_available():
        pytest.skip("requires Maven-built Spoon analyzer and Java")
    async with async_session() as db:
        db.add(Repo(id=1, name="payment", git_url="fixture"))
        await db.commit()
        await ParserService(db).parse_repo(1, str(repo))
        symbols = {s.id: s for s in await db.scalars(select(Symbol))}
        entry = next(s for s in symbols.values() if s.name == "settle")
        endpoint = (await db.scalars(select(ApiEndpoint).where(ApiEndpoint.route_path == "/settle"))).one()
        assert endpoint.symbol_id == entry.id
        graph = await ChainService(db).build_chain_graph(endpoint.id, depth=1)
        events = json.loads(entry.branch_conditions)
        assert {(e["kind"], e["line"]) for e in events} >= {
            ("异步提交", 11), ("异步提交", 12), ("全部完成条件", 14), ("等待结果", 14), ("返回", 9)
        }
        outgoing = list(await db.scalars(select(CallEdge).where(CallEdge.caller_id == entry.id)))
        charge = [e for e in outgoing if symbols[e.callee_id].name == "charge"]
        assert len(charge) == 1
        assert symbols[charge[0].callee_id].start_line == 19
        labels = {e.label for e in graph.edges}
        assert {"L6 if accepted", "L8 else !(accepted)", "L11 if accepted › 异步任务 L11",
                "L12 if accepted › 异步任务 L12", "L16 if accepted › catch java.lang.RuntimeException failure"} <= labels


async def test_go_receiver_switch_and_async_after_early_return(tmp_path):
    (tmp_path / "entry.go").write_text("""package fixture
type Scheduler struct{}
type Other struct{}
func (s *Scheduler) Start(v any) {
    switch v.(type) {
    case int:
        if !s.Ready() {
            s.Fail()
            return
        }
        go s.Bind(s.Argument())
    default:
        s.Fail()
    }
}
func (s *Other) Bind(i int) {}
""")
    (tmp_path / "methods.go").write_text("""package fixture
func (s *Scheduler) Bind(i int) {}
func (s *Scheduler) Ready() bool { return true }
func (s *Scheduler) Argument() int { return 0 }
func (s *Scheduler) Fail() {}
""")
    async with async_session() as db:
        db.add(Repo(id=1, name="scheduler", git_url="fixture"))
        await db.commit()
        await ParserService(db).parse_repo(1, str(tmp_path))
        nodes = {s.id: s for s in await db.scalars(select(Symbol))}
        root = next(s for s in nodes.values() if s.name == "Start")
        edges = list(await db.scalars(select(CallEdge).where(CallEdge.caller_id == root.id)))
        bind, = [e for e in edges if nodes[e.callee_id].name == "Bind"]
        assert nodes[bind.callee_id].parent_name == "Scheduler"
        assert (bind.call_site_line, bind.call_type) == (11, "async")
        assert "case int" in bind.condition and "Ready()" in bind.condition
        assert {e.call_site_line for e in edges if nodes[e.callee_id].name == "Fail"} == {8, 13}
        argument, = [e for e in edges if nodes[e.callee_id].name == "Argument"]
        assert argument.call_type == "conditional"


async def test_java_aliased_checkout_and_external_receiver(tmp_path):
    source = tmp_path / "checkout"
    source.mkdir()
    (source / "Job.java").write_text("""import java.util.concurrent.CompletableFuture;
class Job {
    void start(CompletableFuture<Void> future, Exception cause) {
        cause.getCause();
        future.thenAcceptAsync(value -> finish());
    }
    void finish() {}
}
class FailureContext {
    Throwable getCause() { return null; }
}
""")
    ignored = source / "test"
    ignored.mkdir()
    (ignored / "Job.java").write_text("class Job {}")
    alias = tmp_path / "checkout-alias"
    alias.symlink_to(source, target_is_directory=True)
    async with async_session() as db:
        db.add(Repo(id=1, name="job", git_url="fixture"))
        await db.commit()
        await ParserService(db).parse_repo(1, str(alias))
        entry = (await db.scalars(select(Symbol).where(Symbol.name == "start"))).one()
        graph = await ChainService(db).build_symbol_chain_graph(entry.id, 1)
        assert "getCause" not in {node.name for node in graph.nodes}
        if SpoonEngine(str(alias)).is_available():
            edge, = [edge for edge in graph.edges if edge.source == f"sym_{entry.id}"]
            assert any(site["line"] == 5 and "异步任务" in site["condition"] for site in edge.sites)
