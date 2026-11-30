import tree_sitter
import tree_sitter_python as tspy
import tree_sitter_java as tsjava
import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tstypescript
import tree_sitter_go as tsgo
from tree_sitter import Language, Node

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models import Symbol, ApiEndpoint, Repo
from app.config import settings
from app.core.logger import get_logger
from typing import Optional
from collections import defaultdict
import os
import re

logger = get_logger("api_detector")


# ---- 接口描述提取（Javadoc/docstring/行注释 -> 简单描述） ----

def _clean_doc_text(text: str) -> Optional[str]:
    """清洗注释文本：去掉注释标记、跳过 @ 标签行（@param 等），截断到 120 字符"""
    parts = []
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("/**"):
            s = s[3:]
        elif s.startswith("/*"):
            s = s[2:]
        elif s.startswith("//"):
            s = s[2:]
        elif s.startswith("#"):
            s = s[1:]
        if s.endswith("*/"):
            s = s[:-2]
        if s.startswith("*"):
            s = s.lstrip("*").strip()
        if s.startswith("@"):  # Javadoc 标签行（@param/@return 等）
            continue
        if s:
            parts.append(s)
    text = " ".join(parts).strip()
    if len(text) > 120:
        text = text[:117] + "..."
    return text or None


def _extract_python_docstring(snippet: str) -> Optional[str]:
    """从函数代码片段中提取 docstring 文本"""
    m = re.search(r'"""(.*?)"""', snippet, re.DOTALL) or re.search(r"'''(.*?)'''", snippet, re.DOTALL)
    if not m:
        return None
    return _clean_doc_text(m.group(1))


def _extract_leading_comment(lines: list[str], def_idx: int) -> Optional[str]:
    """从符号定义行（0 基下标）向上提取紧邻注释块（先跳过注解/装饰器行）"""
    i = def_idx
    depth = 0  # 未闭合括号数（用于跳过跨行注解参数）
    while i > 0:
        prev = lines[i - 1].strip()
        if depth > 0:
            depth += prev.count(")") - prev.count("(")
            i -= 1
            continue
        if prev.startswith("@"):
            depth += prev.count(")") - prev.count("(")
            i -= 1
            continue
        # 跨行注解的收尾行（如 MyBatis @Select 多行 SQL 的 `""")`）
        if prev and set(prev) <= set('), \t"'):
            depth += prev.count(")")
            i -= 1
            continue
        break
    # 向上收集连续注释行
    comment_lines = []
    while i > 0:
        prev = lines[i - 1].strip()
        if prev.startswith(("//", "/*", "*", "#")):
            comment_lines.insert(0, prev)
            i -= 1
        else:
            break
    if not comment_lines:
        return None
    return _clean_doc_text("\n".join(comment_lines))


# 语言注册
_LANGUAGES = {
    "python": Language(tspy.language()),
    "java": Language(tsjava.language()),
    "javascript": Language(tsjs.language()),
    "typescript": Language(tstypescript.language_typescript()),
    "go": Language(tsgo.language()),
}


def _get_parser(language: str) -> Optional[tree_sitter.Parser]:
    lang = _LANGUAGES.get(language)
    if not lang:
        return None
    return tree_sitter.Parser(lang)


class ApiDetector:
    """API 入口检测器 - 基于 tree-sitter 从代码中识别 HTTP 接口"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def detect_api_endpoints(self, repo_id: int, symbols: list[dict]) -> list[dict]:
        """检测 API 入口点（支持 Spring/MyBatis/Feign）"""
        endpoints = []

        # 构建 Java 类级别的 @RequestMapping 前缀映射
        class_prefix_map = self._build_class_route_prefix(symbols)

        # 构建 Java Dubbo RPC 映射: @DubboService 实现类 -> 实现的接口列表, 接口名 -> 方法名集合
        dubbo_classes, dubbo_iface_methods = self._build_dubbo_mappings(symbols)

        repo = await self.db.get(Repo, repo_id)
        local_path = os.path.abspath(repo.local_path) if repo and repo.local_path else None

        # 构建 Python（FastAPI）多级 include_router 挂载前缀映射：文件 -> 累计前缀，
        # 避免不同子路由的同形本地路径（如 "@router.get(\"/\")"）碰撞成“重复接口”
        python_prefix_map: dict[str, str] = {}
        if local_path and os.path.isdir(local_path) and any(sym.get("language") == "python" for sym in symbols):
            python_prefix_map = self._build_python_route_prefixes(local_path)
            if python_prefix_map:
                logger.info(f"Python 路由前缀映射构建完成, repo_id={repo_id}, 覆盖 {len(python_prefix_map)} 个文件")

        # 源文件行缓存（按需读取，供接口描述提取用）
        file_lines_cache: dict[str, Optional[list[str]]] = {}

        def _file_lines(rel: str) -> Optional[list[str]]:
            if rel in file_lines_cache:
                return file_lines_cache[rel]
            lines = None
            if local_path and rel:
                abs_path = os.path.join(local_path, rel)
                if os.path.isfile(abs_path):
                    try:
                        with open(abs_path, encoding="utf-8", errors="ignore") as f:
                            lines = f.read().split("\n")
                    except OSError:
                        lines = None
            file_lines_cache[rel] = lines
            return lines

        def _endpoint_doc(sym: dict) -> Optional[str]:
            """提取接口简单描述：Python docstring / 方法上方注释（Javadoc/行注释）"""
            if sym.get("language") == "python":
                doc = _extract_python_docstring(sym.get("code_snippet") or "")
                if doc:
                    return doc
            lines = _file_lines(sym.get("file_path") or "")
            if not lines:
                return None
            start_line = sym.get("start_line") or 0
            if not (1 <= start_line <= len(lines)):
                return None
            return _extract_leading_comment(lines, start_line - 1)

        interfaces = {(s.get("file_path"), s["name"]) for s in symbols if s["kind"] == "interface"}
        contracts = defaultdict(list)
        for symbol in symbols:
            if (symbol.get("file_path"), symbol.get("parent_name")) in interfaces:
                contracts[symbol.get("parent_name"), symbol["name"]].append(symbol)

        for sym in symbols:
            if sym["kind"] not in ("function", "method", "abstract_method"):
                continue

            source = sym.get("code_snippet", "")
            language = sym.get("language", "")

            # --- Java: 优先从 annotations 字段提取（更精确） ---
            if language == "java":
                ep = self._detect_java_endpoint_from_annotations(
                    sym, class_prefix_map, dubbo_classes, dubbo_iface_methods
                )
                if ep:
                    # Dubbo RPC 端点: 描述优先取接口方法上的 Javadoc（接口契约注释，
                    # 如 /** 创建活动 */），接口无注释时回退实现方法注释
                    origin = sym
                    if ep.get("framework") == "dubbo_rpc":
                        candidates = contracts.get((ep.get("class_name"), sym["name"]), [])
                        signature = (sym.get("signature") or "").partition("):")[0]
                        matches = [c for c in candidates
                                   if (c.get("signature") or "").partition("):")[0] == signature]
                        if len(matches) == 1:
                            origin = matches[0]
                    doc = _endpoint_doc(origin) or _endpoint_doc(sym)
                    if doc:
                        ep["description"] = doc
                    endpoints.append((ep, origin))
                    continue

            # --- 通用: 从代码片段中检测 ---
            if not source:
                continue

            http_method, route_path = self._detect_route(source, language)
            # 无路由路径的候选一律丢弃：无法定位符号（必然 symbol_id=0，出图必 404），
            # 且多为误检（如 TS 中 Map.get()/searchParams.get() 被当成 Express 路由）
            if not route_path:
                continue
            if http_method or route_path:
                # 装饰器/注解里的原始路径，供后续符号匹配用（拼接前缀后代码里已找不到全路径文本）
                # Java 方法拼接类级别前缀
                if language == "java" and sym.get("parent_name"):
                    prefix = class_prefix_map.get(sym["parent_name"], "")
                    if prefix and route_path and not route_path.startswith(prefix):
                        route_path = prefix + route_path
                # Python 拼接 FastAPI 挂载前缀（文件维度，含多级 include_router 累计）
                elif language == "python" and route_path:
                    prefix = python_prefix_map.get(sym.get("file_path") or "", "")
                    if prefix and not route_path.startswith(prefix):
                        route_path = (prefix.rstrip("/") + "/" + route_path.lstrip("/"))

                endpoint = {
                    "repo_id": repo_id,
                    "symbol_id": 0,
                    "http_method": http_method,
                    "route_path": route_path,
                    "description": f"{http_method} {route_path}" if http_method and route_path else None,
                }
                # 用方法注释替换占位描述（METHOD /path）
                doc = _endpoint_doc(sym)
                if doc:
                    endpoint["description"] = doc
                endpoints.append((endpoint, sym))

        # Bind the endpoint to its declaration while the parser still has that identity.
        rows = await self.db.execute(select(Symbol.id, Symbol.file_path, Symbol.parent_name,
                                            Symbol.name, Symbol.start_line, Symbol.signature)
                                     .where(Symbol.repo_id == repo_id))
        identities = defaultdict(list)
        for sid, path, owner, name, line, signature in rows:
            identities[path, owner, name, line, signature].append(sid)
        saved_endpoints = []
        for ep, origin in endpoints:
            key = tuple(origin.get(field) for field in ("file_path", "parent_name", "name", "start_line", "signature"))
            ids = identities.get(key, [])
            if len(ids) == 1:
                ep["symbol_id"] = ids[0]
            api_endpoint = ApiEndpoint(**ep)
            self.db.add(api_endpoint)
            saved_endpoints.append(ep)

        await self.db.flush()
        return saved_endpoints

    def _build_class_route_prefix(self, symbols: list[dict]) -> dict[str, str]:
        """构建 Java 类级别的 @RequestMapping 前缀映射"""
        prefix_map = {}
        for sym in symbols:
            if sym["kind"] not in ("class", "abstract_class", "interface"):
                continue
            anns = sym.get("annotations") or ""
            import re
            # @RequestMapping("/api")
            m = re.search(r'@RequestMapping\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', anns)
            if m:
                prefix_map[sym["name"]] = m.group(1)
        return prefix_map

    def _build_dubbo_mappings(self, symbols: list[dict]) -> tuple[dict[str, list[str]], dict[str, set[str]]]:
        """构建 Dubbo RPC 映射

        Returns:
            dubbo_classes: @DubboService 实现类名 -> 实现的接口名列表
            iface_methods: 接口名 -> 该接口的方法名集合
        """
        # 先收集所有接口及其方法
        iface_names = {sym["name"] for sym in symbols if sym.get("kind") == "interface"}
        iface_methods: dict[str, set[str]] = {name: set() for name in iface_names}
        for sym in symbols:
            if sym.get("kind") in ("method", "abstract_method", "default_method") and sym.get("parent_name") in iface_names:
                iface_methods[sym["parent_name"]].add(sym["name"])

        # 收集 @DubboService 实现类（含旧版 @Service(group=...) 的 Dubbo Service 不区分，避免误伤 Spring @Service）
        dubbo_classes: dict[str, list[str]] = {}
        for sym in symbols:
            if sym.get("kind") in ("class", "abstract_class"):
                anns = sym.get("annotations") or ""
                if "@DubboService" in anns:
                    impls = [i.strip() for i in (sym.get("implements_list") or "").split(",") if i.strip()]
                    dubbo_classes[sym["name"]] = [i for i in impls if i in iface_names] or impls
        return dubbo_classes, iface_methods

    def _build_python_route_prefixes(self, local_path: str) -> dict[str, str]:
        """解析 FastAPI 多级路由挂载，返回“文件(相对路径) -> 累计路由前缀”映射。

        例：app.include_router(v1_router, prefix="/api/v1") 且
        v1_router.include_router(documents_router, prefix="/documents") 时，
        api/v1/documents.py 中 @router.get("/") 的实际前缀为 /api/v1/documents。
        只扫描静态文本，解析不到的文件保持无前缀（行为与原来一致）。
        """

        def norm(p: str) -> str:
            if not p:
                return ""
            if not p.startswith("/"):
                p = "/" + p
            return p.rstrip("/")

        def resolve_module_file(dotted: str, importer_rel_dir: str) -> Optional[str]:
            """模块路径（含相对导入）-> 仓库内文件相对路径，找不到返回 None"""
            up = 0
            while dotted.startswith("."):
                up += 1
                dotted = dotted[1:]
            parts = [p for p in dotted.split(".") if p]
            if up > 0:
                base = importer_rel_dir.split(os.sep) if importer_rel_dir else []
                if up - 1 > len(base):
                    return None
                parts = base[: len(base) - (up - 1)] + parts
            if not parts:
                return None
            candidate = os.path.join(*parts)
            if os.path.isfile(os.path.join(local_path, candidate + ".py")):
                return candidate + ".py"
            if os.path.isfile(os.path.join(local_path, candidate, "__init__.py")):
                return os.path.join(candidate, "__init__.py")
            # 回退：包根不在仓库根目录（如 backend/app/...，模块写作 app.xxx）时，
            # 在预收集的 .py 清单里按路径后缀匹配，唯一命中才采用（避免同名模块歧义）
            suffix_mod = candidate + ".py"
            suffix_pkg = os.path.join(candidate, "__init__.py")
            hits = [p for p in all_py_rel if p.endswith(suffix_mod) or p.endswith(suffix_pkg)]
            uniq = sorted(set(hits))
            return uniq[0] if len(uniq) == 1 else None

        # 预收集所有 .py 文件相对路径（后缀回退匹配用，避免逐个导入重复遍历）
        all_py_rel: list[str] = []
        py_files: list[str] = []
        for root, dirs, files in os.walk(local_path):
            dirs[:] = [d for d in dirs if d not in settings.IGNORE_DIRS]
            for fn in files:
                if fn.endswith(".py"):
                    fpath = os.path.join(root, fn)
                    py_files.append(fpath)
                    all_py_rel.append(os.path.relpath(fpath, local_path))

        router_base: dict[str, str] = {}       # 文件 -> 该文件 APIRouter 自带的 prefix
        edges: list[tuple[str, str, str]] = []   # (挂载方文件, 被挂载文件, include 的 prefix)
        total: dict[str, str] = {}               # 文件 -> 累计前缀（app 文件为根，前缀空）

        for fpath in py_files:
            rel = os.path.relpath(fpath, local_path)
            try:
                with open(fpath, encoding="utf-8", errors="ignore") as f:
                    text = f.read()
            except OSError:
                continue
            rel_dir = os.path.dirname(rel)

            # app = FastAPI(...) → 挂载根，累计前缀为空
            if re.search(r"\w+\s*=\s*FastAPI\s*\(", text):
                total[rel] = ""

            # router = APIRouter(prefix="/x") → 该文件路由的自身前缀
            for m in re.finditer(r"(\w+)\s*=\s*APIRouter\s*\(([^)]*)\)", text):
                pm = re.search(r"prefix\s*=\s*['\"]([^'\"]*)['\"]", m.group(2))
                router_base[rel] = pm.group(1) if pm else ""

            # from x.y import router as alias（含相对导入）→ 别名到文件的映射（仅本文件的 include_router 消歧用）
            file_imports: dict[str, str] = {}
            for m in re.finditer(r"from\s+([\w.]+)\s+import\s+\(?([^\n)]+)\)?", text):
                module_str = m.group(1)
                target = resolve_module_file(module_str, rel_dir)
                for item in m.group(2).split(","):
                    am = re.match(r"\s*(\w+)(?:\s+as\s+(\w+))?", item)
                    if not am:
                        continue
                    name = am.group(1)
                    alias = am.group(2) or name
                    # 导入对象可能是子模块（from app.api import repo → app/api/repo.py），优先按子模块解析
                    sub_target = resolve_module_file(f"{module_str}.{name}", rel_dir)
                    mapped = sub_target or target
                    if mapped:
                        file_imports[alias] = mapped
            # import x.y as alias / import x.y（属性导入，供 xxx.router 形式的 include_router 消歧）
            for m in re.finditer(r"^\s*import\s+([\w.]+)(?:\s+as\s+(\w+))?", text, re.MULTILINE):
                dotted = m.group(1)
                target = resolve_module_file(dotted, rel_dir)
                if target:
                    file_imports[m.group(2) or dotted.split(".")[-1]] = target

            # parent.include_router(child, prefix="/x") → 挂载边
            for m in re.finditer(r"\w+\s*\.\s*include_router\s*\(([^)]*)\)", text):
                args = m.group(1)
                cm = re.match(r"\s*(\w+)", args)
                if not cm:
                    continue
                child_file = file_imports.get(cm.group(1))
                if not child_file:
                    continue
                pm = re.search(r"prefix\s*=\s*['\"]([^'\"]*)['\"]", args)
                edges.append((rel, child_file, pm.group(1) if pm else ""))

        # 固定点迭代累计前缀：总前缀 = 挂载方总前缀 + include 前缀 + 自身 APIRouter 前缀（限次防环）
        for _ in range(10):
            changed = False
            for parent, child, extra in edges:
                if parent not in total:
                    continue
                cand = norm(norm(total[parent] + norm(extra)) + norm(router_base.get(child, "")))
                if total.get(child) != cand:
                    total[child] = cand
                    changed = True
            if not changed:
                break

        return {f: p for f, p in total.items() if p}

    def _detect_java_endpoint_from_annotations(
        self,
        sym: dict,
        class_prefix_map: dict,
        dubbo_classes: Optional[dict[str, list[str]]] = None,
        dubbo_iface_methods: Optional[dict[str, set[str]]] = None,
    ) -> dict | None:
        """从 Java 符号的 annotations 字段提取 API 端点（更精确）"""
        anns = sym.get("annotations") or ""
        import re

        http_method = None
        route_path = None
        framework = "spring_mvc"

        # Spring MVC: @GetMapping/@PostMapping 等
        method_map = {
            "GetMapping": "GET",
            "PostMapping": "POST",
            "PutMapping": "PUT",
            "DeleteMapping": "DELETE",
            "PatchMapping": "PATCH",
        }
        for mapping_name, method in method_map.items():
            pattern = re.compile(rf'@{mapping_name}\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']')
            m = pattern.search(anns)
            if m:
                http_method = method
                route_path = m.group(1)
                break

        # @RequestMapping
        if not http_method and "@RequestMapping" in anns:
            m = re.search(r'@RequestMapping\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']', anns)
            if m:
                route_path = m.group(1)
                # 尝试提取 method
                mm = re.search(r'method\s*=\s*RequestMethod\.(\w+)', anns)
                http_method = mm.group(1) if mm else "GET"

        # Feign: 也识别为端点
        if not http_method:
            for mapping_name, method in method_map.items():
                pattern = re.compile(rf'@{mapping_name}\s*\(\s*(?:value\s*=\s*)?["\']([^"\']+)["\']')
                m = pattern.search(anns)
                if m:
                    http_method = method
                    route_path = m.group(1)
                    framework = "spring_feign"
                    break

        # MyBatis: @Select/@Insert/@Update/@Delete 也作为端点
        if not http_method:
            mybatis_map = {"Select": "GET", "Insert": "POST", "Update": "PUT", "Delete": "DELETE"}
            for mybatis_name, method in mybatis_map.items():
                if f"@{mybatis_name}" in anns:
                    http_method = method
                    # MyBatis 的路径用 mapper名.方法名
                    route_path = f"/mybatis/{sym.get('parent_name', 'unknown')}/{sym['name']}"
                    framework = "mybatis"
                    break

        # @ExtensionPoint: SPI 扩展点
        if not http_method and "@ExtensionPoint" in anns:
            http_method = "EXT"
            # 尝试提取 code
            m = re.search(r'@ExtensionPoint\s*\(\s*(?:code\s*=\s*)?["\']?(\w+)["\']?', anns)
            code = m.group(1) if m else sym["name"]
            route_path = f"/extension/{sym.get('parent_name', 'unknown')}/{code}"
            framework = "extension_point"

        # @Bean: Spring Bean 入口
        if not http_method and "@Bean" in anns:
            http_method = "BEAN"
            # 尝试提取 bean 名称
            m = re.search(r'@Bean\s*\(\s*(?:name\s*=\s*)?["\']([^"\']+)["\']', anns)
            bean_name = m.group(1) if m else sym["name"]
            route_path = f"/bean/{sym.get('parent_name', 'unknown')}/{bean_name}"
            framework = "spring_bean"

        # @PostConstruct / @PreDestroy: 生命周期入口
        if not http_method and ("@PostConstruct" in anns or "@PreDestroy" in anns):
            lifecycle = "INIT" if "@PostConstruct" in anns else "DESTROY"
            http_method = lifecycle
            route_path = f"/lifecycle/{sym.get('parent_name', 'unknown')}/{sym['name']}"
            framework = "spring_lifecycle"

        # @EventListener / @TransactionalEventListener: 事件监听入口
        if not http_method and ("@EventListener" in anns or "@TransactionalEventListener" in anns):
            http_method = "EVENT"
            route_path = f"/event/{sym.get('parent_name', 'unknown')}/{sym['name']}"
            framework = "spring_event"

        # @Scheduled: 定时任务入口
        if not http_method and "@Scheduled" in anns:
            http_method = "CRON"
            route_path = f"/scheduled/{sym.get('parent_name', 'unknown')}/{sym['name']}"
            framework = "spring_scheduled"

        # Dubbo RPC: @DubboService 实现类中、覆盖了 RPC 接口方法的方法（如 IExampleService 的实现）
        dubbo_iface = None
        if not http_method and dubbo_classes:
            parent = sym.get("parent_name")
            impl_ifaces = dubbo_classes.get(parent) if parent else None
            if impl_ifaces:
                for iface in impl_ifaces:
                    methods = (dubbo_iface_methods or {}).get(iface) or set()
                    if sym["name"] in methods:
                        dubbo_iface = iface
                        http_method = "RPC"
                        route_path = f"/dubbo/{iface}/{sym['name']}"
                        framework = "dubbo_rpc"
                        break

        if not http_method:
            return None

        # 拼接类级别前缀
        if sym.get("parent_name") and framework == "spring_mvc":
            prefix = class_prefix_map.get(sym["parent_name"], "")
            if prefix and route_path and not route_path.startswith(prefix):
                route_path = prefix + route_path

        return {
            "repo_id": sym["repo_id"],
            "symbol_id": 0,
            "http_method": http_method,
            "route_path": route_path,
            "description": f"{http_method} {route_path}",
            "framework": framework,
            "bean_name": sym.get("bean_name"),
            "class_name": dubbo_iface or sym.get("parent_name"),
        }

    def _detect_route(self, source: str, language: str) -> tuple[str | None, str | None]:
        """使用 tree-sitter 从代码中检测路由信息"""
        parser = _get_parser(language)
        if not parser:
            return None, None

        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)
        result = self._walk_for_routes(tree.root_node, source_bytes, language)
        return result

    def _walk_for_routes(self, node: Node, source_bytes: bytes, language: str) -> tuple[str | None, str | None]:
        """遍历 CST 查找路由注解/装饰器"""

        if language == "python":
            # FastAPI/Flask: @app.get("/path") / @router.post("/path")
            if node.type == "decorator":
                return self._detect_python_route(node, source_bytes)

        elif language == "java":
            # Spring: @GetMapping("/path") / @RequestMapping("/path")
            if node.type == "marker_annotation" or node.type == "annotation":
                return self._detect_java_route(node, source_bytes)

        elif language == "go":
            # Gin/Echo: r.GET("/path") - 通过 call_expression
            if node.type == "call_expression":
                return self._detect_go_route(node, source_bytes)

        elif language in ("javascript", "typescript"):
            # Express: app.get("/path") / NestJS: @Get("/path")
            if node.type == "decorator":
                return self._detect_js_decorator_route(node, source_bytes)
            if node.type == "call_expression":
                return self._detect_js_call_route(node, source_bytes)

        # 递归搜索子节点
        for child in node.children:
            result = self._walk_for_routes(child, source_bytes, language)
            if result != (None, None):
                return result

        return None, None

    # ---- 语言特定路由检测 ----

    def _detect_python_route(self, node: Node, source_bytes: bytes) -> tuple[str | None, str | None]:
        """检测 Python 路由装饰器"""
        text = source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

        # FastAPI: @app.get("/path") / @router.post("/path")
        for method in ("get", "post", "put", "delete", "patch"):
            # 匹配 @xxx.method("path")
            import re
            pattern = re.compile(
                rf"@\s*(?:app|router|api|bp|blueprint)\s*\.\s*{method}\s*\(\s*['\"]([^'\"]+)['\"]",
                re.IGNORECASE,
            )
            m = pattern.search(text)
            if m:
                return method.upper(), m.group(1)

        # Flask: @app.route("/path", methods=["GET"])
        import re
        flask_pattern = re.compile(
            r"@\s*(?:app|blueprint)\s*\.route\s*\(\s*['\"]([^'\"]+)['\"],?\s*(?:methods\s*=\s*\[([^\]]+)\])?",
        )
        m = flask_pattern.search(text)
        if m:
            path = m.group(1)
            methods_str = m.group(2)
            if methods_str:
                http_method = methods_str.strip().strip("'\"").upper()
            else:
                http_method = "GET"
            return http_method, path

        return None, None

    def _detect_java_route(self, node: Node, source_bytes: bytes) -> tuple[str | None, str | None]:
        """检测 Java Spring 路由注解"""
        text = source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

        import re
        # @GetMapping("/path")
        method_map = {
            "GetMapping": "GET",
            "PostMapping": "POST",
            "PutMapping": "PUT",
            "DeleteMapping": "DELETE",
            "PatchMapping": "PATCH",
        }
        for annotation_name, http_method in method_map.items():
            pattern = re.compile(rf"@{annotation_name}\s*\(\s*(?:value\s*=\s*)?['\"]([^'\"]+)['\"]")
            m = pattern.search(text)
            if m:
                return http_method, m.group(1)

        # @RequestMapping(value="/path", method=RequestMethod.GET)
        request_mapping = re.compile(
            r"@RequestMapping\s*\(\s*(?:value\s*=\s*)?['\"]([^'\"]+)['\"].*?(?:method\s*=\s*RequestMethod\.(\w+))?",
            re.DOTALL,
        )
        m = request_mapping.search(text)
        if m:
            path = m.group(1)
            method = m.group(2) if m.group(2) else "GET"
            return method.upper(), path

        return None, None

    def _detect_go_route(self, node: Node, source_bytes: bytes) -> tuple[str | None, str | None]:
        """检测 Go 路由: r.GET("/path")"""
        func_node = node.child_by_field_name("function")
        if not func_node:
            return None, None

        func_text = source_bytes[func_node.start_byte:func_node.end_byte].decode("utf-8", errors="replace")

        import re
        pattern = re.compile(r"\.(GET|POST|PUT|DELETE|PATCH)\s*$")
        m = pattern.search(func_text)
        if not m:
            return None, None

        http_method = m.group(1)

        # 查找参数中的路径字符串
        args_node = node.child_by_field_name("arguments")
        if args_node:
            args_text = source_bytes[args_node.start_byte:args_node.end_byte].decode("utf-8", errors="replace")
            path_pattern = re.compile(r'["`]([^"`]+)["`]')
            pm = path_pattern.search(args_text)
            if pm:
                return http_method, pm.group(1)

        return http_method, None

    def _detect_js_decorator_route(self, node: Node, source_bytes: bytes) -> tuple[str | None, str | None]:
        """检测 NestJS 装饰器路由: @Get("/path")"""
        text = source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

        import re
        method_map = {
            "Get": "GET",
            "Post": "POST",
            "Put": "PUT",
            "Delete": "DELETE",
            "Patch": "PATCH",
        }
        for decorator_name, http_method in method_map.items():
            pattern = re.compile(rf"@{decorator_name}\s*\(\s*['\"]([^'\"]+)['\"]")
            m = pattern.search(text)
            if m:
                return http_method, m.group(1)

        return None, None

    def _detect_js_call_route(self, node: Node, source_bytes: bytes) -> tuple[str | None, str | None]:
        """检测 Express 风格路由: app.get("/path")"""
        func_node = node.child_by_field_name("function")
        if not func_node:
            return None, None

        func_text = source_bytes[func_node.start_byte:func_node.end_byte].decode("utf-8", errors="replace")

        import re
        # 限定 Express/axios 风格：接收者必须是 app/router/request/axios 等 HTTP 客户端标识，
        # 避免 Map.get()/URLSearchParams.get() 等同名方法被误判为路由注册；末尾不能带 ? 防可选链误匹配
        pattern = re.compile(r"(?:app|router|server|api|request|axios|http|instance)\s*\.\s*(get|post|put|delete|patch)\s*$")
        m = pattern.search(func_text)
        if not m:
            return None, None

        http_method = m.group(1).upper()

        # 查找参数中的路径字符串
        args_node = node.child_by_field_name("arguments")
        if args_node:
            args_text = source_bytes[args_node.start_byte:args_node.end_byte].decode("utf-8", errors="replace")
            path_pattern = re.compile(r'''["'`]([^"'`]+)["'`]''')
            pm = path_pattern.search(args_text)
            if pm:
                return http_method, pm.group(1)

        return http_method, None
