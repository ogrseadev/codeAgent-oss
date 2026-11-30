"""对指定仓库运行架构分析并打印结果概览

用法: cd backend && python scripts/run_arch_analysis.py REPO_ID
会真实调用 LLM（模块命名 + 两图摘要），结果持久化到 architecture_analyses。
"""
import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.models.database import async_session
from app.services.architecture_service import ArchitectureService

async def main(repo_id: int):
    async with async_session() as db:
        service = ArchitectureService(db)
        result = await service.analyze([repo_id])

    if result.get("status") != "done":
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    arch = result["architecture"]
    flow = result["dataflow"]

    print("=" * 60)
    print("领域架构图")
    print("=" * 60)
    print(f"模块数: {len(arch['nodes'])}, 边数: {len(arch['edges'])}, "
          f"跨仓库边: {arch.get('crossRepoEdgeCount')}")
    metrics = arch.get("metrics") or {}
    print(f"模块划分方式: {metrics.get('clusterMode')}")
    print("\n-- 模块明细 --")
    for n in sorted(arch["nodes"], key=lambda x: -x["symbolCount"]):
        merged = f" (合并 {len(n['memberDirs'])} 目录: {','.join(n['memberDirs'][:4])})" if n.get("memberDirs") else ""
        cycle = " [循环]" if n.get("inCycle") else ""
        fan = f" 入{n.get('fanIn', 0)}/出{n.get('fanOut', 0)}"
        layers = ",".join(f"{k}x{v}" for k, v in n["layers"].items() if v)
        print(f"  [{n['name']}] {n['repoName']}/{n['dirName']}{merged}{cycle}{fan}")
        print(f"      符号 {n['symbolCount']} ({layers})  {n.get('description', '')}")

    print("\n-- 循环依赖 --")
    for c in metrics.get("cycles", []):
        print(f"  {' ↔ '.join(c['modules'])} (size={c['size']})")
    print("\n-- 扇出 Top5 --")
    for t in metrics.get("topFanOut", []):
        print(f"  {t['name']}: {t['weight']}")
    print("-- 扇入 Top5 --")
    for t in metrics.get("topFanIn", []):
        print(f"  {t['name']}: {t['weight']}")

    print("\n-- 架构摘要 --")
    print(arch.get("summary", ""))

    print("\n" + "=" * 60)
    print("数据流向图")
    print("=" * 60)
    print(f"节点数: {len(flow['nodes'])}, 边数: {len(flow['edges'])}")
    print("\n-- 数据流摘要 --")
    print(flow.get("summary", ""))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="分析指定仓库的架构")
    parser.add_argument("repo_id", type=int)
    asyncio.run(main(parser.parse_args().repo_id))
