from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, insert
from sqlalchemy.orm import load_only
from app.models import Symbol, CallEdge
from app.core.analyzer.symbol_extractor import SymbolExtractor
from app.core.analyzer.java_framework_analyzer import JavaFrameworkAnalyzer
from app.core.logger import get_logger
from collections import defaultdict
import json
import zlib
from pathlib import Path
import os
import re

logger = get_logger("call_graph")

# 框架惯例接收者名：其方法调用是框架 API（session.execute、request.get 等），
# 不与仓库内同名业务方法建边（Python 多候选全连曾把 session.execute 误连到各 Agent 的 execute）
FRAMEWORK_RECEIVERS = {"session", "conn", "cursor", "connection", "db", "request", "response", "app"}


class CallGraphBuilder:
    """调用图构建器（支持 Spring DI / MyBatis / Feign / Spoon 深度分析）"""

    def __init__(self, db: AsyncSession, repo_path: str = ""):
        self.db = db
        self.repo_path = repo_path
        # Spoon 深度分析结果（可选，由 ParserService 设置）
        self._spoon_call_edges: list[dict] = []
        self._spoon_di_edges: list[dict] = []
        # 源文件全文缓存: file_path -> source（调用提取需完整函数体，code_snippet 有截断）
        self._source_cache: dict[str, str | None] = {}
        # Python 文件 from-import 解析缓存: file_path -> {别名: (模块, 原名)}
        self._py_import_cache: dict[str, dict[str, tuple[str, str]]] = {}

    def set_spoon_call_edges(self, edges: list[dict]):
        """设置 Spoon 分析产生的调用边"""
        self._spoon_call_edges = edges or []

    def set_spring_di_edges(self, edges: list[dict]):
        """设置 Spoon 分析产生的 Spring DI 边"""
        self._spoon_di_edges = edges or []

    @staticmethod
    def file_calls(file_path, symbols):
        lines = Path(file_path).read_text(encoding="utf-8", errors="ignore").split("\n")
        calls = {}
        for sym in symbols:
            if sym["kind"] not in ("function", "method", "constructor"):
                continue
            start, end = sym.get("start_line"), sym.get("end_line")
            if start and end and 0 < start <= end <= len(lines):
                body = "\n".join(lines[start - 1:end])
            else:
                body = sym.get("code_snippet") or ""
            key = (start, sym["name"], sym.get("signature"))
            calls[json.dumps(key)] = SymbolExtractor.extract_calls_detailed(body, sym.get("language", "python"))
        return zlib.compress(json.dumps(calls, ensure_ascii=False).encode())

    async def build_call_graph(self, repo_id: int, symbols: list[dict], file_calls=None):
        """基于符号列表构建调用图"""
        # 构建名称到符号的映射
        name_to_symbols: dict[str, list[dict]] = {}
        for sym in symbols:
            key = sym["name"]
            if key not in name_to_symbols:
                name_to_symbols[key] = []
            name_to_symbols[key].append(sym)

        go_methods = defaultdict(list)
        language_names = defaultdict(list)
        for symbol in symbols:
            language_names[symbol.get("language"), symbol["name"]].append(symbol)
            if symbol.get("language") == "go" and symbol["kind"] == "method":
                go_methods[os.path.dirname(symbol["file_path"]), symbol["parent_name"], symbol["name"]].append(symbol)

        # Java 类型索引：字段类型 / 接口实现关系 / 类方法，用于接收者类型精确解析
        java_index = self._build_java_type_index(symbols)

        # --- 1. 普通调用边 ---
        edges = []
        ambiguous = defaultdict(list)
        current_path = None
        cached_calls = {}
        for sym in symbols:
            if sym["kind"] not in ("function", "method", "constructor"):
                continue

            path = sym.get("file_path")
            if path != current_path:
                current_path = path
                cached_calls = json.loads(zlib.decompress(file_calls[path])) if file_calls and path in file_calls else {}
            calls = cached_calls.get(json.dumps((sym.get("start_line"), sym["name"], sym.get("signature"))))
            if calls is None:
                calls = SymbolExtractor.extract_calls_detailed(self._function_source(sym), sym.get("language", "python"))

            for call_info in calls:
                call_name = call_info["name"]
                # 框架惯例接收者（session.execute / request.get 等）：
                # 框架 API 调用不与仓库内同名业务方法建边
                if sym.get("language") not in ("java", "go") and "." in call_name:
                    receiver = call_name.split("(", 1)[0].split(".", 1)[0]
                    if receiver in FRAMEWORK_RECEIVERS:
                        continue
                # Java: 优先按接收者声明类型解析（字段或局部变量，接口调用下钻到每个实现类方法）
                resolved = None
                if sym.get("language") == "java" and "." in call_name:
                    obj_name, method_name = call_name.rsplit(".", 1)
                    resolved = self._resolve_receiver_callees(sym, obj_name, method_name, java_index)

                if call_info.get("receiver_method"):
                    method = call_name.rsplit(".", 1)[-1]
                    resolved = go_methods.get((os.path.dirname(path), sym.get("parent_name"), method))
                    if not resolved:
                        continue
                if resolved:
                    callees = resolved
                else:
                    # 尝试匹配被调用函数
                    language = sym.get("language")
                    method = call_name.rsplit(".", 1)[-1]
                    if language:
                        callee_list = language_names.get((language, call_name)) or language_names.get((language, method))
                    else:
                        callee_list = name_to_symbols.get(call_name) or name_to_symbols.get(method)
                    if not callee_list:
                        continue

                    # 非精确解析时按调用上下文缩小同名候选（import 归属 / 接收者归属）
                    if sym.get("language") not in ("go", "java") and len(callee_list) > 1:
                        callee_list = self._narrow_py_callees(sym, call_name, callee_list, name_to_symbols) or callee_list

                    callees = callee_list
                    if language == "java" and "." in call_name:
                        # A qualified call needs receiver evidence even for a unique method name.
                        callees = []
                    elif len(callees) > 1:
                        # Only a bare call has lexical same-file evidence.
                        local = [] if "." in call_name else [c for c in callees if c.get("file_path") == sym.get("file_path")
                                 and c.get("parent_name") == sym.get("parent_name")]
                        if len(local) == 1:
                            callees = local
                        else:
                            callees = []

                if resolved:
                    owners = [(c.get("file_path"), c.get("parent_name")) for c in resolved]
                    if len(set(owners)) != len(owners):
                        # Spoon can resolve overloaded dispatch using the reference signature.
                        callee_list, callees = resolved, []
                if not callees:
                    key = (sym.get("file_path"), sym.get("parent_name"), sym["name"], sym["start_line"])
                    ambiguous[key].append({
                        "name": call_name,
                        "line": sym["start_line"] + call_info["start_line"] - 1 if call_info.get("start_line") else None,
                        "candidates": [f"{c['file_path']}:{c['start_line']}" for c in callee_list[:8]],
                        "candidate_count": len(callee_list),
                    })
                    continue

                for callee in callees:
                    # 避免自调用
                    if callee["name"] == sym["name"] and callee["start_line"] == sym["start_line"]:
                        continue
                    # 调用类型：Python 用调用点真实上下文精确判定（await/条件），
                    # 仅用调用点自身的语法证据标记条件或 await
                    if call_info.get("is_await"):
                        call_type = "async"
                    elif call_info.get("conditions"):
                        call_type = "conditional"
                    else:
                        call_type = "direct"
                    # 调用点信息：相对行号换算为调用方源码绝对行号；条件上下文拼接
                    # Java 的调用点与条件由 Spoon 模型提供
                    site_line = call_info.get("start_line")
                    abs_line = (
                        sym["start_line"] + site_line - 1
                        if site_line and sym.get("start_line") and sym.get("language") in ("python", "go")
                        else None
                    )
                    condition = " › ".join(call_info.get("conditions") or []) or None
                    # 动态语言的类构造调用（如 AgentChatResponse(...)）：标记 constructor，
                    # 链路图侧按噪音过滤，避免 DTO/异常类节点淹没核心业务流程
                    if sym.get("language") != "java" and callee.get("kind") == "class":
                        call_type = "constructor"
                    edges.append({
                        "repo_id": repo_id,
                        "caller_id": 0,
                        "callee_id": 0,
                        "call_type": call_type,
                        # 调用者即当前方法符号自身，记录完整身份便于入库后精确定位
                        "caller_name": sym["name"],
                        "caller_line": sym["start_line"],
                        "caller_parent_name": sym.get("parent_name"),
                        "caller_file_path": sym.get("file_path"),
                        "callee_name": callee["name"],
                        "callee_line": callee["start_line"],
                        "callee_parent_name": callee.get("parent_name"),
                        # 被调方文件路径：用于符号 ID 精确回填（消歧结果不能只靠名称传递）
                        "callee_file_path": callee.get("file_path"),
                        # 调用点行号与条件（同一 callee 多次调用时区分各调用点）
                        "call_site_line": abs_line,
                        "condition": condition[:500] if condition else None,
                        "label": None,
                    })

        # --- 2. Java 框架分析（Spring DI / MyBatis / Feign） ---
        java_symbols = [s for s in symbols if s.get("language") == "java"]
        if java_symbols:
            framework_edges = self._build_java_framework_edges(repo_id, java_symbols, name_to_symbols)
            edges.extend(framework_edges)

        # --- 2.5 Spoon 深度分析调用边 ---
        if self._spoon_call_edges:
            spoon_edges = self._build_spoon_edges(repo_id, self._spoon_call_edges)
            edges.extend(spoon_edges)
            logger.info(f"Spoon 增量调用边: {len(self._spoon_call_edges)} 条")

        if self._spoon_di_edges:
            spoon_di_edges = self._build_spoon_edges(repo_id, self._spoon_di_edges, default_call_type="spring_di")
            edges.extend(spoon_di_edges)
            logger.info(f"Spoon 增量 DI 边: {len(self._spoon_di_edges)} 条")

        # --- 3. 接口多实现策略边 ---
        strategy_edges = self._build_strategy_edges(repo_id, symbols, name_to_symbols)
        edges.extend(strategy_edges)

        # 保存符号到数据库后，需要重新查询获取 ID
        result = await self.db.execute(
            select(Symbol).options(load_only(Symbol.id, Symbol.name, Symbol.parent_name, Symbol.start_line,
                                             Symbol.file_path)).where(Symbol.repo_id == repo_id)
        )
        db_symbols = result.scalars().all()

        # 构建索引：符号 ID / 方法名 / ClassName.methodName 复合键 / 方法完整身份，匹配时 O(1) 查表
        by_name = defaultdict(list)
        by_owner = defaultdict(list)
        by_file = defaultdict(list)
        for symbol in db_symbols:
            by_name[symbol.name].append(symbol)
            by_owner[symbol.parent_name, symbol.name].append(symbol)
            key = (symbol.file_path, symbol.parent_name, symbol.name)
            by_file[key].append(symbol)

        def resolve(edge, side):
            name = edge.get(f"{side}_name")
            owner = edge.get(f"{side}_parent_name")
            path = edge.get(f"{side}_file_path")
            line = edge.get(f"{side}_line")
            if path:
                candidates = by_file.get((path, owner, name), [])
            elif owner:
                candidates = by_owner.get((owner, name), [])
            else:
                candidates = by_name.get(name, [])
            if len(candidates) > 1 and line:
                candidates = [s for s in candidates if s.start_line == line]
            return candidates[0].id if len(candidates) == 1 else None

        edge_rows = []
        seen_pair_rows: dict[tuple, dict] = {}
        spoon_pairs = set()
        resolved_sites = set()
        for edge in edges:
            if edge.get("_spoon"):
                caller, callee = resolve(edge, "caller"), resolve(edge, "callee")
                if caller and callee:
                    spoon_pairs.add((caller, callee))
                    resolved_sites.add((caller, edge["callee_name"], edge.get("call_site_line")))
        for (path, owner, name, line), calls in ambiguous.items():
            for symbol in by_file[path, owner, name]:
                if symbol.start_line == line:
                    unresolved = [c for c in calls if (symbol.id, c["name"].rsplit(".", 1)[-1], c["line"])
                                  not in resolved_sites]
                    if unresolved:
                        symbol.unresolved_calls = json.dumps(unresolved, ensure_ascii=False)
        for edge_data in edges:
            caller_id = resolve(edge_data, "caller")
            callee_id = resolve(edge_data, "callee")
            if not edge_data.get("_spoon") and not edge_data.get("call_site_line") and (caller_id, callee_id) in spoon_pairs:
                continue
            if caller_id and callee_id and caller_id != callee_id:
                # 去重键：普通边按（符号对 + 调用点行号 + 条件）——同一 callee 的多次
                # 调用（不同位置/条件）各自保留；Spoon 边无调用点，仍按符号对合并
                pair = (caller_id, callee_id, edge_data.get("call_site_line") or 0,
                        edge_data.get("condition") or "")
                existing_row = seen_pair_rows.get(pair)
                if existing_row is not None:
                    # Spoon 边分类（virtual/accessor/static/super）基于精确模型解析，
                    # 优先于 javalang 的启发式分类（conditional/direct）
                    if edge_data.get("_spoon") and existing_row["call_type"] != edge_data["call_type"]:
                        existing_row["call_type"] = edge_data["call_type"]
                    continue
                row = {
                    "repo_id": repo_id,
                    "caller_id": caller_id,
                    "callee_id": callee_id,
                    "call_type": edge_data["call_type"],
                    "label": edge_data.get("label"),
                    "call_site_line": edge_data.get("call_site_line"),
                    "condition": edge_data.get("condition"),
                }
                seen_pair_rows[pair] = row
                edge_rows.append(row)

        logger.info(f"保存 {len(edge_rows)}/{len(edges)} 条调用边")
        if edge_rows:
            for start in range(0, len(edge_rows), 1000):
                await self.db.execute(insert(CallEdge), edge_rows[start:start + 1000])
        await self.db.flush()

    # ---- 源码加载与 Python 候选消歧 ----

    def _load_source(self, file_path: str) -> str | None:
        """读取仓库内源文件全文（带缓存）；file_path 为仓库相对路径"""
        if not self.repo_path or not file_path:
            return None
        if file_path in self._source_cache:
            return self._source_cache[file_path]
        source: str | None = None
        repo_root = os.path.normpath(self.repo_path)
        full = os.path.normpath(os.path.join(repo_root, file_path))
        # 防御：不允许越出仓库根目录
        if full == repo_root or full.startswith(repo_root + os.sep):
            try:
                with open(full, "r", encoding="utf-8", errors="ignore") as f:
                    source = f.read()
            except OSError:
                source = None
        self._source_cache[file_path] = source
        return source

    def _function_source(self, sym: dict) -> str:
        """获取符号的完整源码：优先读原文件按行切出；读不到时回退截断的 code_snippet"""
        start_line, end_line = sym.get("start_line"), sym.get("end_line")
        if start_line and end_line and end_line >= start_line:
            source = self._load_source(sym.get("file_path") or "")
            if source:
                lines = source.split("\n")
                start = max(0, start_line - 1)
                end = min(len(lines), end_line)
                if start < end:
                    return "\n".join(lines[start:end])
        return sym.get("code_snippet", "") or ""

    def _narrow_py_callees(
        self, caller_sym: dict, call_name: str, callee_list: list[dict], name_to_symbols: dict[str, list[dict]]
    ) -> list[dict] | None:
        """非 Java 同名候选消歧（仅返回唯一命中，无法消歧返回 None）

        1) import 归属：调用方文件 `from M import n` 时优先 M 中定义的符号
           （跟随包 __init__.py 的 re-export 一层，如 backend.agents -> orchestrator）
        2) 接收者归属：obj.method() / factory().method() 链式调用，
           优先与接收者（工厂函数/类）同文件的候选（如 get_audit_logger().record -> AuditLogger.record）
        """
        # 1) import 归属（short_name 取链尾方法名：get_audit_logger().record -> record）
        short_name = call_name.split(".")[-1]
        origin = self._py_import_origin(caller_sym.get("file_path") or "", short_name)
        if origin:
            origin_file = origin.replace(".", "/") + ".py"
            exact = [c for c in callee_list if c.get("file_path") == origin_file]
            if len(exact) == 1:
                return exact

        # 2) 接收者归属
        if "." in call_name:
            receiver = call_name.split("(", 1)[0].split(".", 1)[0]
            recv_files = {s.get("file_path") for s in name_to_symbols.get(receiver, [])}
            if recv_files:
                same_file = [c for c in callee_list if c.get("file_path") in recv_files]
                if len(same_file) == 1:
                    return same_file
        return None

    def _py_from_imports(self, file_path: str) -> dict[str, tuple[str, str]]:
        """解析文件全部 from-import: 别名 -> (模块点路径, 原名)"""
        if file_path in self._py_import_cache:
            return self._py_import_cache[file_path]
        imports: dict[str, tuple[str, str]] = {}
        source = self._load_source(file_path) or ""
        for m in re.finditer(
            r"^\s*from\s+([.\w]+)\s+import\s+(?:\(([^)]*)\)|([^\n#]+))", source, re.M
        ):
            module = m.group(1)
            names = (m.group(2) or m.group(3) or "").replace("\n", " ")
            for part in names.split(","):
                segs = part.strip().split(" as ")  # "a as b" -> 原名 a, 别名 b
                orig = segs[0].strip()
                alias = segs[-1].strip() if len(segs) > 1 else orig
                if orig and alias:
                    imports[alias] = (module, orig)
        self._py_import_cache[file_path] = imports
        return imports

    def _py_import_origin(self, caller_file: str, name: str) -> str | None:
        """name 的 import 来源模块（点路径）；包 __init__.py 的 re-export 跟随一层"""
        entry = self._py_from_imports(caller_file).get(name)
        if not entry:
            return None
        module, orig = entry

        def _defines(source: str, target: str) -> bool:
            return bool(re.search(
                rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(target)}\b|^{re.escape(target)}\s*=",
                source, re.M))

        mod_rel = module.replace(".", "/")
        mod_source = self._load_source(mod_rel + ".py")
        if mod_source is not None:
            return module if _defines(mod_source, orig) else None

        # 包：跟随 __init__.py 中对 orig 的 re-export（绝对或相对导入）
        init_rel = mod_rel + "/__init__.py"
        for sub_module, sub_orig in self._py_from_imports(init_rel).values():
            if sub_orig != orig:
                continue
            if sub_module.startswith("."):
                # 相对导入：.x -> 当前包；..x -> 上级包
                dots = len(sub_module) - len(sub_module.lstrip("."))
                base_parts = module.split(".")[: len(module.split(".")) - (dots - 1)]
                tail = sub_module.lstrip(".")
                return ".".join(base_parts + ([tail] if tail else []))
            return sub_module
        return None

    def _build_java_type_index(self, symbols: list[dict]) -> dict:
        """构建 Java 类型索引，用于按接收者字段声明类型精确解析调用

        返回:
        {
            "field_types": {(类名, 字段名): 声明类型},
            "interface_names": {接口名},
            "impl_classes": {接口名: [实现类名]},
            "class_methods": {(类名, 方法名): [方法符号]},
        }
        """
        field_types: dict[tuple, str] = {}
        interface_names: set[str] = set()
        impl_classes: dict[str, list[str]] = {}
        class_methods: dict[tuple, list[dict]] = {}

        for sym in symbols:
            if sym.get("language") != "java":
                continue
            kind = sym["kind"]
            if kind == "field":
                # 签名格式: "类型:字段名"，去掉泛型参数 RedisTemplate<String, Object> -> RedisTemplate
                sig = sym.get("signature") or ""
                if ":" in sig:
                    ftype = re.sub(r"<.*>", "", sig.split(":", 1)[0]).strip()
                    if ftype:
                        field_types[(sym.get("parent_name"), sym["name"])] = ftype
            elif kind == "interface":
                interface_names.add(sym["name"])
            elif kind in ("class", "abstract_class"):
                for iface in (sym.get("implements_list") or "").split(","):
                    iface = iface.strip()
                    if iface:
                        impl_classes.setdefault(iface, []).append(sym["name"])
            if kind in ("method", "abstract_method", "default_method"):
                class_methods.setdefault((sym.get("parent_name"), sym["name"]), []).append(sym)

        return {
            "field_types": field_types,
            "interface_names": interface_names,
            "impl_classes": impl_classes,
            "class_methods": class_methods,
        }

    def _resolve_receiver_callees(
        self, caller_sym: dict, obj_name: str, method_name: str, java_index: dict
    ) -> list[dict] | None:
        """按接收者的声明类型解析 obj.method() 调用的被调用方法

        接收者类型来源（按优先级）：
        1. 调用方类的字段声明（signature 格式 "类型:字段名"）
        2. 方法体内的局部变量声明（如 "IAwardSendService sendService = ..."）

        - 类型是接口：下钻到每个实现类的同名方法（多实现场景全部展开）
        - 类型是普通类：定位该类的同名方法
        - 找不到类型：返回 None（走通用回退逻辑）
        """
        if obj_name == "this":
            return java_index["class_methods"].get((caller_sym.get("parent_name"), method_name))
        obj_name = obj_name.removeprefix("this.")
        if not obj_name.isidentifier():
            return None
        if obj_name[:1].isupper():
            return java_index["class_methods"].get((obj_name, method_name))
        field_type = java_index["field_types"].get((caller_sym.get("parent_name"), obj_name))

        # 局部变量声明类型推断: "Type var = ..." / "Type var;"
        # （用完整函数源码——截断片段会让长方法后半的声明类型推断失败）
        if not field_type:
            source = self._function_source(caller_sym)
            m = re.search(
                r"\b([A-Z][\w.]*(?:<[^;=]*>)?)\s+" + re.escape(obj_name) + r"\s*[=;,)]",
                source,
            )
            if m:
                # 去掉泛型参数与包名前缀: com.x.IFoo<String> -> IFoo
                field_type = re.sub(r"<.*>", "", m.group(1)).split(".")[-1]

        if not field_type:
            return None

        if field_type in java_index["interface_names"]:
            # 接口类型：每个实现类下钻
            callees = []
            for impl_cls in java_index["impl_classes"].get(field_type, []):
                callees.extend(java_index["class_methods"].get((impl_cls, method_name), []))
            return callees or None

        return java_index["class_methods"].get((field_type, method_name)) or None

    def _build_spoon_edges(self, repo_id: int, spoon_edges: list[dict], default_call_type: str = "direct") -> list[dict]:
        """将 Spoon 分析的调用边转换为统一格式"""
        edges = []
        for edge in spoon_edges:
            edges.append({
                "repo_id": repo_id,
                "caller_id": 0,
                "callee_id": 0,
                "call_type": edge.get("call_type", default_call_type),
                "caller_name": edge.get("caller_name") or edge.get("caller_fqn", "").split(".")[-1],
                "callee_name": edge.get("callee_name") or edge.get("callee_fqn", "").split(".")[-1],
                # 透传精确匹配字段: 方法完整身份 (file_path, parent_name, name) 与 callee 复合键
                "call_site_line": edge.get("call_site_line"),
                "condition": edge.get("condition"),
                "caller_line": edge.get("caller_line"),
                "callee_line": edge.get("callee_line"),
                "callee_file_path": edge.get("callee_file_path"),
                "caller_parent_name": edge.get("caller_parent_name"),
                "caller_file_path": edge.get("caller_file_path"),
                "callee_parent_name": edge.get("callee_parent_name"),
                "label": edge.get("label"),
                # 标记为 Spoon 精确解析边: 去重时其 call_type 可覆盖启发式分类
                "_spoon": True,
            })
        return edges

    def _build_java_framework_edges(self, repo_id: int, java_symbols: list[dict], name_to_symbols: dict) -> list[dict]:
        """构建 Java 框架调用边（Spring DI / MyBatis / Feign）"""
        edges = []

        if not self.repo_path:
            return edges

        try:
            analyzer = JavaFrameworkAnalyzer(self.repo_path)
            result = analyzer.analyze(java_symbols)

            # Spring DI 边
            for di_edge in result.get("di_edges", []):
                edges.append({
                    "repo_id": repo_id,
                    "caller_id": 0,
                    "callee_id": 0,
                    "call_type": "spring_di",
                    "caller_name": di_edge.get("caller_name"),
                    "callee_name": di_edge.get("callee_name"),
                    "label": di_edge.get("label"),
                })

            # MyBatis Mapper 调用边
            for mapper_key, mapper_info in result.get("mapper_bindings", {}).items():
                mapper_name = mapper_info.get("mapper", "")
                method_name = mapper_info.get("method", "")
                # Service -> Mapper 方法的调用
                edges.append({
                    "repo_id": repo_id,
                    "caller_id": 0,
                    "callee_id": 0,
                    "call_type": "mybatis",
                    "caller_name": None,  # 需要从注入关系推导
                    "callee_name": mapper_name,
                    "label": f"{method_name}({mapper_info.get('sql_type', '')})",
                })

            # Feign 调用边
            for feign_edge in result.get("feign_calls", []):
                edges.append({
                    "repo_id": repo_id,
                    "caller_id": 0,
                    "callee_id": 0,
                    "call_type": "spring_feign",
                    "caller_name": feign_edge.get("caller_name"),
                    "callee_name": feign_edge.get("callee_name"),
                    "label": feign_edge.get("label"),
                })

        except Exception as e:
            import logging
            logging.getLogger("call_graph").warning(f"Java 框架分析失败: {e}")

        return edges

    def _build_strategy_edges(self, repo_id: int, symbols: list[dict], name_to_symbols: dict) -> list[dict]:
        """构建接口多实现的策略调用边"""
        edges = []

        # 查找所有接口及其实现
        interfaces = {}
        for sym in symbols:
            if sym.get("language") != "java":
                continue
            if sym["kind"] == "interface":
                interfaces[sym["name"]] = sym

        for sym in symbols:
            if sym.get("language") != "java":
                continue
            impl_list = sym.get("implements_list") or ""
            if not impl_list:
                continue

            for iface_name in impl_list.split(","):
                iface_name = iface_name.strip()
                if iface_name in interfaces:
                    # 接口 -> 实现类的边
                    edges.append({
                        "repo_id": repo_id,
                        "caller_id": 0,
                        "callee_id": 0,
                        "call_type": "strategy_impl",
                        "caller_name": iface_name,
                        "callee_name": sym["name"],
                        "label": f"implements:{iface_name}",
                    })

        return edges
