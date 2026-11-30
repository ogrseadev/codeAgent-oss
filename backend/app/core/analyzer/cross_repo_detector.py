"""跨仓库调用点检测器

解析阶段扫描符号中的 HTTP 客户端调用（Feign / RestTemplate / WebClient / OkHttp），
提取目标服务名与路径模式并落库到 cross_repo_call_sites。
分析阶段再与所选其他仓库的 ApiEndpoint 做匹配（延迟匹配，新增仓库无需重解析旧仓库）。
"""
import os
import re
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logger import get_logger
from app.models import CrossRepoCallSite, Symbol

logger = get_logger("cross_repo_detector")

# RestTemplate / WebClient / OkHttp 常见调用方法后的 URL 字符串
_HTTP_CLIENT_URL_PATTERNS = [
    # RestTemplate: getForObject("http://...") / exchange("/api/x", ...) 等
    re.compile(
        r'\.(?:getForObject|getForEntity|postForObject|postForEntity|exchange|delete|put|get|post|headForHeaders|patchForObject)'
        r'\s*\(\s*["\']([^"\']+)["\']'
    ),
    # OkHttp / HttpURLConnection: .url("http://...")
    re.compile(r'\.url\s*\(\s*["\']([^"\']+)["\']'),
    # WebClient: .uri("/api/x")
    re.compile(r'\.uri\s*\(\s*["\'](/[^"\']*)["\']'),
]

# URL 形式的路径（http://host/path 或 https://host/path）
_ABSOLUTE_URL = re.compile(r'^https?://[^/\s]+(/.*)?$', re.IGNORECASE)

# Feign @FeignClient 注解中的 name / value / url 属性
_FEIGN_NAME = re.compile(
    r'@FeignClient\s*\([^)]*?\b(?:name|value)\s*=\s*["\']([^"\']+)["\']', re.DOTALL
)
_FEIGN_URL = re.compile(
    r'@FeignClient\s*\([^)]*?\burl\s*=\s*["\']([^"\']+)["\']', re.DOTALL
)

# 方法级路由注解（Feign 接口方法上的 @GetMapping 等）
_MAPPING_ANN = re.compile(
    r'@(?:Get|Post|Put|Delete|Patch|Request)Mapping\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']'
)


class CrossRepoDetector:
    """跨仓库调用点检测器"""

    def __init__(self, db: AsyncSession, repo_path: str = ""):
        self.db = db
        self.repo_path = repo_path
        # 源文件全文缓存（code_snippet 有 30 行截断，长函数后半的 HTTP 调用会漏检）
        self._cached_path = None
        self._cached_lines = []

    def _function_source(self, sym: dict) -> str:
        """获取符号完整源码：优先读原文件按行切出，读不到回退截断的 code_snippet"""
        start_line, end_line = sym.get("start_line"), sym.get("end_line")
        file_path = sym.get("file_path") or ""
        if not (start_line and end_line and end_line >= start_line and self.repo_path and file_path):
            return sym.get("code_snippet", "") or ""
        if file_path != self._cached_path:
            root = os.path.normpath(self.repo_path)
            full = os.path.normpath(os.path.join(root, file_path))
            self._cached_path = file_path
            self._cached_lines = []
            if full == root or full.startswith(root + os.sep):
                try:
                    with open(full, "r", encoding="utf-8", errors="ignore") as f:
                        self._cached_lines = f.read().split("\n")
                except OSError:
                    pass
        lines = self._cached_lines
        if not lines:
            return sym.get("code_snippet", "") or ""
        start = max(0, start_line - 1)
        end = min(len(lines), end_line)
        if start >= end:
            return sym.get("code_snippet", "") or ""
        return "\n".join(lines[start:end])

    async def detect_call_sites(self, repo_id: int, symbols: list[dict]) -> int:
        """扫描符号列表，识别 HTTP 客户端调用点并写入 cross_repo_call_sites"""
        call_sites: list[dict] = []

        # Feign 接口：interface + @FeignClient，记录服务名，方法上的路由注解作为路径
        feign_service_by_class: dict[str, str] = {}
        for sym in symbols:
            if sym.get("kind") != "interface":
                continue
            anns = sym.get("annotations") or ""
            if "@FeignClient" not in anns:
                continue
            service = None
            m_url = _FEIGN_URL.search(anns)
            if m_url:
                # url 属性优先，取 host 作为服务名
                service = urlparse(m_url.group(1)).netloc or m_url.group(1)
            if not service:
                m_name = _FEIGN_NAME.search(anns)
                if m_name:
                    service = m_name.group(1)
            if service:
                feign_service_by_class[sym["name"]] = service

        # 符号 -> DB id 索引（此时 symbols 已入库）
        result = await self.db.execute(select(Symbol.id, Symbol.parent_name, Symbol.name, Symbol.file_path)
                                       .where(Symbol.repo_id == repo_id))
        identity_to_id: dict[tuple, int] = {}
        for s in result:
            identity_to_id.setdefault((s.parent_name, s.name, s.file_path), s.id)

        def _resolve_symbol_id(sym: dict) -> int:
            return identity_to_id.get(
                (sym.get("parent_name"), sym["name"], sym.get("file_path")), 0
            )

        for sym in symbols:
            if sym["kind"] not in ("function", "method", "abstract_method"):
                continue

            symbol_id = _resolve_symbol_id(sym)

            # --- Feign 接口方法：父接口是 Feign 客户端 ---
            parent = sym.get("parent_name")
            if parent and parent in feign_service_by_class:
                m = _MAPPING_ANN.search(sym.get("annotations") or "")
                target_path = m.group(1) if m else None
                call_sites.append({
                    "repo_id": repo_id,
                    "symbol_id": symbol_id,
                    "client_type": "feign",
                    "target_service": feign_service_by_class[parent],
                    "target_path": target_path,
                })
                continue

            # --- RestTemplate / WebClient / OkHttp：完整函数源码中的 URL 字符串 ---
            snippet = self._function_source(sym)
            if not snippet:
                continue
            for pattern in _HTTP_CLIENT_URL_PATTERNS:
                for m in pattern.finditer(snippet):
                    raw = m.group(1).strip()
                    service, path = self._split_url(raw)
                    if not service and not path:
                        continue
                    client_type = (
                        "web_client" if pattern.pattern.startswith(r'\.uri') else "rest_template"
                    )
                    call_sites.append({
                        "repo_id": repo_id,
                        "symbol_id": symbol_id,
                        "client_type": client_type,
                        "target_service": service,
                        "target_path": path,
                    })

        if not call_sites:
            logger.info(f"未检测到跨仓库调用点, repo_id={repo_id}")
            return 0

        self.db.add_all([CrossRepoCallSite(**cs) for cs in call_sites])
        await self.db.flush()
        logger.info(f"检测到 {len(call_sites)} 个跨仓库调用点, repo_id={repo_id}")
        return len(call_sites)

    @staticmethod
    def _split_url(raw: str) -> tuple[str | None, str | None]:
        """拆分 URL 字符串为 (服务名, 路径)。绝对 URL 取 host+path，相对路径只保留 path"""
        m = _ABSOLUTE_URL.match(raw)
        if m:
            parsed = urlparse(raw)
            return parsed.netloc or None, parsed.path or None
        if raw.startswith("/"):
            return None, raw
        # 无法识别的形式（变量名等）
        return None, None
