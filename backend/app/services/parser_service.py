from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, insert, delete
from app.models import Symbol, CallEdge, ApiEndpoint, Repo, WikiDocument, CrossRepoCallSite
from app.core.parser.parser_factory import ParserFactory
from app.core.analyzer.api_detector import ApiDetector
from app.core.analyzer.call_graph_builder import CallGraphBuilder
from app.core.analyzer.cross_repo_detector import CrossRepoDetector
from app.core.logger import get_logger
from pathlib import Path
from app.config import settings
from app.services.flow_binding_service import rebuild_bindings
from app.models.models import FileParseCache
import hashlib
import json
import zlib
from functools import lru_cache
from importlib.metadata import version
import asyncio
import os

logger = get_logger("parser")


@lru_cache(maxsize=1)
def parser_version():
    digest = hashlib.sha256()
    for path in sorted((Path(__file__).resolve().parents[1] / "core/parser").glob("*.py")):
        digest.update(path.read_bytes())
    analyzer = Path(__file__).resolve().parents[1] / "core/analyzer"
    for name in ("symbol_extractor.py", "call_graph_builder.py"):
        digest.update((analyzer / name).read_bytes())
    for package in ("tree-sitter", "tree-sitter-python", "tree-sitter-java", "tree-sitter-go",
                    "tree-sitter-javascript", "tree-sitter-typescript", "javalang"):
        digest.update(version(package).encode())
    return digest.digest()


def content_hash(path):
    digest = hashlib.sha256(parser_version())
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ParserService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def parse_repo(self, repo_id: int, local_path: str):
        """解析整个仓库"""
        logger.info(f"开始解析仓库, repo_id={repo_id}, local_path={local_path}")
        repo = await self.db.get(Repo, repo_id)
        if not repo:
            raise ValueError("仓库不存在")

        # 收集所有源文件（文件 I/O 放到线程池）
        source_files = await asyncio.to_thread(self._collect_source_files, local_path)
        total = len(source_files)
        logger.info(f"收集源文件完成, repo_id={repo_id}, 共 {total} 个文件")
        all_symbols = []
        file_calls = {}
        engines = set()

        # 检测是否为 Java 项目（用于双引擎后处理）
        is_java_project = self._is_java_project(source_files)

        # 每 10% 进度更新一次，避免频繁 commit
        progress_interval = max(1, total // 10)
        last_committed_progress = -1

        for i, file_path in enumerate(source_files):
            rel_path: str = os.path.relpath(file_path, local_path)
            language = self._detect_language(file_path)

            if language not in settings.SUPPORTED_LANGUAGES:
                continue

            parser = ParserFactory.get_parser(language)
            if not parser:
                continue

            # 解析文件（CPU 密集，放到线程池）
            digest = await asyncio.to_thread(content_hash, file_path)
            cached = await self.db.get(FileParseCache, (repo_id, rel_path))
            if cached and cached.digest == digest:
                symbols = json.loads(zlib.decompress(cached.payload))
            else:
                symbols = await asyncio.to_thread(parser.parse_file, file_path, rel_path, repo_id)
                payload = zlib.compress(json.dumps(symbols, ensure_ascii=False).encode())
                if cached is None:
                    cached = FileParseCache(repo_id=repo_id, path=rel_path)
                    self.db.add(cached)
                cached.digest, cached.payload = digest, payload
                cached.calls = await asyncio.to_thread(CallGraphBuilder.file_calls, file_path, symbols)
            file_calls[rel_path] = cached.calls
            all_symbols.extend(symbols)
            engines.add("javalang" if language == "java" else "tree-sitter")

            # 每 10% 进度更新一次
            progress = int((i + 1) / total * 70)
            if progress != last_committed_progress and (i + 1) % progress_interval == 0:
                repo.progress = min(progress, 70)
                last_committed_progress = progress
                await self.db.commit()
                logger.info(f"文件解析进度, repo_id={repo_id}, {i + 1}/{total}, progress={progress}%")
            # 让出事件循环，确保其他请求能被处理
            if (i + 1) % 50 == 0:
                await asyncio.sleep(0)

        # 最终更新一次进度
        repo.progress = 70
        await self.db.commit()
        logger.info(f"文件解析完成, repo_id={repo_id}, 共解析 {len(all_symbols)} 个符号")

        # --- Java 双引擎后处理 ---
        spoon_result = None
        if is_java_project:
            java_parser = ParserFactory.get_java_parser()

            # Phase 2: Lombok 展开（CPU 密集，放到线程池）
            logger.info(f"开始 Lombok 隐式方法展开, repo_id={repo_id}")
            all_symbols = await asyncio.to_thread(java_parser.post_parse_expand, all_symbols)
            logger.info(f"Lombok 展开完成, repo_id={repo_id}, 共 {len(all_symbols)} 个符号")

            # 更新进度 70%~75%
            repo.progress = 75
            await self.db.commit()

            # Phase 3: Spoon 深度语义分析（可选，CPU 密集，放到线程池）
            logger.info(f"开始 Spoon 深度语义分析, repo_id={repo_id}")
            java_paths = [path for path in file_calls if path.endswith(".java")]
            spoon_result = await asyncio.to_thread(
                java_parser.run_spoon_analysis, all_symbols, local_path, java_paths
            )
            if spoon_result:
                all_symbols = java_parser.merge_spoon_results(all_symbols, spoon_result)
                # 补齐被调用的 MyBatis-Plus BaseMapper 方法符号（源码中无声明）
                all_symbols = java_parser.expand_mapper_methods(all_symbols, spoon_result)
                # 回填分支条件（if/case 规则逻辑）到所属方法符号
                all_symbols = java_parser.attach_branch_conditions(all_symbols, spoon_result)
            logger.info(f"Spoon 分析完成, repo_id={repo_id}")

            # 更新进度 75%~80%
            repo.progress = 80
            await self.db.commit()

        # 清理该仓库旧的解析数据，避免重复解析时数据堆积/重复端点
        logger.info(f"清理旧解析数据, repo_id={repo_id}")
        await self.db.execute(delete(WikiDocument).where(WikiDocument.repo_id == repo_id))
        await self.db.execute(delete(ApiEndpoint).where(ApiEndpoint.repo_id == repo_id))
        await self.db.execute(delete(CallEdge).where(CallEdge.repo_id == repo_id))
        await self.db.execute(delete(CrossRepoCallSite).where(CrossRepoCallSite.repo_id == repo_id))
        await self.db.execute(delete(Symbol).where(Symbol.repo_id == repo_id))

        # 批量保存符号（列名集合只计算一次，批量 insert 替代逐条 add）
        symbol_columns = [col.name for col in Symbol.__table__.columns]
        valid_keys = set(symbol_columns)
        for start in range(0, len(all_symbols), 500):
            rows = [{k: symbol.get(k) for k in valid_keys} for symbol in all_symbols[start:start + 500]]
            await self.db.execute(insert(Symbol), rows)
        known_files = set(os.path.relpath(path, local_path) for path in source_files)
        cached_paths = await self.db.scalars(select(FileParseCache.path).where(FileParseCache.repo_id == repo_id))
        removed = [path for path in cached_paths if path not in known_files]
        for start in range(0, len(removed), 400):
            await self.db.execute(delete(FileParseCache).where(FileParseCache.repo_id == repo_id,
                                                               FileParseCache.path.in_(removed[start:start + 400])))
        await self.db.flush()

        await rebuild_bindings(self.db, repo_id, local_path)

        # 构建调用图（80%~90%）
        repo.progress = 80
        await self.db.flush()
        logger.info(f"开始构建调用图, repo_id={repo_id}")

        builder = CallGraphBuilder(self.db, repo_path=local_path)

        # 如果有 Spoon 调用边结果，传递给 CallGraphBuilder
        if is_java_project and spoon_result and spoon_result.get("call_edges"):
            builder.set_spoon_call_edges(spoon_result.get("call_edges", []))
            builder.set_spring_di_edges(spoon_result.get("spring_di_edges", []))

        await builder.build_call_graph(repo_id, all_symbols, file_calls)

        repo.progress = 90
        await self.db.flush()
        logger.info(f"调用图构建完成, repo_id={repo_id}, progress=90%")

        # 检测 API 入口（90%~95%）
        logger.info(f"开始检测API入口, repo_id={repo_id}")
        detector = ApiDetector(self.db)
        api_endpoints = await detector.detect_api_endpoints(repo_id, all_symbols)

        # 更新接口数量
        repo.api_count = len(api_endpoints)
        repo.language = self._detect_primary_language(source_files)
        repo.progress = 95
        await self.db.flush()
        logger.info(f"API检测完成, repo_id={repo_id}, 共 {len(api_endpoints)} 个接口, progress=95%")

        # 检测跨仓库调用点（Feign / RestTemplate / WebClient 等）
        logger.info(f"开始检测跨仓库调用点, repo_id={repo_id}")
        cross_repo_detector = CrossRepoDetector(self.db, repo_path=local_path)
        await cross_repo_detector.detect_call_sites(repo_id, all_symbols)

        repo.analysis_engines = " + ".join(sorted(engines))
        if is_java_project:
            reason = spoon_result.get("degraded_reason")
            repo.analysis_engines += f"（Spoon 降级：{reason}）" if reason else " + Spoon"

    def _collect_source_files(self, root_path: str) -> list[str]:
        """收集仓库中所有源代码文件"""
        extensions = {
            ".py", ".java", ".go", ".js", ".jsx", ".ts", ".tsx",
            ".kt", ".rs", ".c", ".cpp",
        }
        files = []
        for root, dirs, filenames in os.walk(root_path):
            # 跳过忽略目录
            dirs[:] = [d for d in dirs if d not in settings.IGNORE_DIRS]
            for filename in filenames:
                if Path(filename).suffix in extensions:
                    files.append(os.path.join(root, filename))
        return files

    def _detect_language(self, file_path: str) -> str:
        """根据文件扩展名检测语言"""
        ext_map = {
            ".py": "python",
            ".java": "java",
            ".go": "go",
            ".js": "javascript",
            ".jsx": "javascript",
            ".ts": "typescript",
            ".tsx": "typescript",
        }
        ext = Path(file_path).suffix
        return ext_map.get(ext, "unknown")

    def _detect_primary_language(self, files: list[str]) -> str:
        """检测仓库主要语言"""
        lang_count = {}
        for f in files:
            lang = self._detect_language(f)
            if lang != "unknown":
                lang_count[lang] = lang_count.get(lang, 0) + 1
        if lang_count:
            return max(lang_count, key=lang_count.get)
        return "unknown"

    def _is_java_project(self, files: list[str]) -> bool:
        """检测仓库是否为 Java 项目"""
        java_count = sum(1 for f in files if f.endswith(".java"))
        return java_count > 0
