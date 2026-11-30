"""架构模块划分与度量的纯逻辑测试（不依赖数据库）

可直接执行: python tests/test_architecture_cluster.py
也可被 pytest 收集。
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import settings
from app.services.architecture_service import ArchitectureService


def _sym(id: int, repo_id: int, name: str, file_path: str, language: str = "java"):
    return SimpleNamespace(
        id=id, repo_id=repo_id, name=name, kind="method",
        file_path=file_path, language=language,
        framework_tags="", annotations="", signature=None,
    )


def _edge(repo_id: int, caller_id: int, callee_id: int):
    return SimpleNamespace(repo_id=repo_id, caller_id=caller_id, callee_id=callee_id)


def _service() -> ArchitectureService:
    # 聚类/度量均不触碰 db，绕过 __init__
    return object.__new__(ArchitectureService)


def _make_repo_symbols(repo_id: int = 1):
    """com/user 与 com/order 两目录强耦合，com/report 独立"""
    symbols = []
    sid = 0
    for d, count in (("com/user", 5), ("com/order", 5), ("com/report", 5)):
        for i in range(count):
            sid += 1
            symbols.append(_sym(sid, repo_id, f"{d.split('/')[-1]}Svc{i}", f"src/main/java/{d}/S{i}.java"))
    return symbols


def test_graph_cluster_merges_coupled_dirs():
    settings.ARCH_CLUSTER_MODE = "graph"
    svc = _service()
    symbols = _make_repo_symbols()
    # user(1-5) <-> order(6-10) 大量互调，report(11-15) 无边
    edges = []
    for i in range(10):
        edges.append(_edge(1, 1 + i % 5, 6 + i % 5))
        edges.append(_edge(1, 6 + i % 5, 1 + i % 5))

    modules, symbol_module = svc._cluster_modules(symbols, edges, {1: "demo"})

    assert len(modules) == 2, f"期望 user+order 合并 + report 独立，实际 {sorted(modules)}"
    merged = [m for m in modules.values() if len(m.member_dirs) > 1]
    assert len(merged) == 1, "应有一个图聚类合并模块"
    assert merged[0].member_dirs == {"com/user", "com/order"}
    assert len(merged[0].symbol_ids) == 10
    # 所有符号仍被映射
    assert len(symbol_module) == len(symbols)
    print("PASS test_graph_cluster_merges_coupled_dirs")


def test_dir_mode_fallback_and_no_edges():
    svc = _service()
    symbols = _make_repo_symbols()

    # 显式 dir 模式
    settings.ARCH_CLUSTER_MODE = "dir"
    modules, _ = svc._cluster_modules(symbols, [], {1: "demo"})
    assert len(modules) == 3, f"dir 模式不应合并，实际 {sorted(modules)}"

    # graph 模式但无调用边 -> 回退目录聚类
    settings.ARCH_CLUSTER_MODE = "graph"
    modules2, _ = svc._cluster_modules(symbols, [], {1: "demo"})
    assert len(modules2) == 3, f"无边时应回退目录聚类，实际 {sorted(modules2)}"
    print("PASS test_dir_mode_fallback_and_no_edges")


def test_module_metrics_cycle_and_fan():
    svc = _service()
    symbols = _make_repo_symbols()
    edges = [
        _edge(1, 1, 6),   # user -> order
        _edge(1, 6, 1),   # order -> user（循环）
        _edge(1, 6, 11),  # order -> report
    ]
    settings.ARCH_CLUSTER_MODE = "dir"  # 保留 3 个独立模块便于断言
    modules, _ = svc._cluster_modules(symbols, edges, {1: "demo"})

    key_of = {}
    for k, m in modules.items():
        key_of[m.dir] = k
    graph_edges = [
        {"source": key_of["com/user"], "target": key_of["com/order"], "weight": 1},
        {"source": key_of["com/order"], "target": key_of["com/user"], "weight": 1},
        {"source": key_of["com/order"], "target": key_of["com/report"], "weight": 1},
    ]
    name_map = {k: modules[k].dir for k in modules}
    metrics, node_extra, cycle_edges = svc._build_module_metrics(modules, graph_edges, name_map)

    assert len(metrics["cycles"]) == 1, f"应检测到 1 组循环依赖: {metrics}"
    assert set(metrics["cycles"][0]["modules"]) == {"com/user", "com/order"}
    assert node_extra[key_of["com/user"]]["inCycle"] is True
    assert node_extra[key_of["com/report"]]["inCycle"] is False
    assert node_extra[key_of["com/order"]]["fanOut"] == 2
    assert node_extra[key_of["com/user"]]["fanIn"] == 1
    assert cycle_edges == {
        (key_of["com/user"], key_of["com/order"]),
        (key_of["com/order"], key_of["com/user"]),
    }
    print("PASS test_module_metrics_cycle_and_fan")


if __name__ == "__main__":
    test_graph_cluster_merges_coupled_dirs()
    test_dir_mode_fallback_and_no_edges()
    test_module_metrics_cycle_and_fan()
    print("ALL TESTS PASSED")
