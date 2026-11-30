import tree_sitter
import tree_sitter_python as tspy
import tree_sitter_java as tsjava
import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tstypescript
import tree_sitter_go as tsgo
from tree_sitter import Language, Node

from typing import Optional


# 语言注册
_LANGUAGES = {
    "python": Language(tspy.language()),
    "java": Language(tsjava.language()),
    "javascript": Language(tsjs.language()),
    "typescript": Language(tstypescript.language_typescript()),
    "tsx": Language(tstypescript.language_tsx()),
    "go": Language(tsgo.language()),
}

# Parser 实例缓存（按语言复用，避免每次调用重新构造）
_PARSERS: dict[str, tree_sitter.Parser] = {}


def _get_parser(language: str) -> Optional[tree_sitter.Parser]:
    """获取指定语言的 tree-sitter 解析器（缓存复用）"""
    parser = _PARSERS.get(language)
    if parser is None:
        lang = _LANGUAGES.get(language)
        if not lang:
            return None
        parser = tree_sitter.Parser(lang)
        _PARSERS[language] = parser
    return parser


# 图/工具注册 API（LangGraph 等）：其实参中的方法引用是框架回调，静态调用
# 分析需补一条调用边，否则被注册的节点方法无入边、整条子链从链路图缺失
# （如 graph.add_node("plan", self._node_plan) 中的 _node_plan）
_GRAPH_REGISTRARS = {
    "add_node", "add_edge", "add_conditional_edges", "add_conditional_edge",
    "add_sequence", "add_router",
}


class SymbolExtractor:
    """从源码中提取符号引用 - 基于 tree-sitter"""

    @staticmethod
    def extract_calls(source: str, language: str) -> list[str]:
        """提取代码中的函数调用"""
        return [c["name"] for c in SymbolExtractor.extract_calls_detailed(source, language)]

    @staticmethod
    def extract_calls_detailed(source: str, language: str) -> list[dict]:
        """提取函数调用及调用点信息（行号 / 条件上下文 / await）

        返回: [{name, start_line(片段内相对行号), conditions: [if/elif/else/try 条件文本], is_await}]
        同名同行去重；tree-sitter 不可用时回退 regex（无位置/条件信息）。
        """
        parser = _get_parser(language)
        if not parser:
            names = SymbolExtractor._extract_calls_regex(source, language)
            return [{"name": n, "start_line": None, "conditions": [], "is_await": False} for n in names]

        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)
        out: list[dict] = []
        if language == "go":
            SymbolExtractor._walk_go_calls(tree.root_node, [], None, out)
        else:
            SymbolExtractor._walk_calls_detailed(tree.root_node, source_bytes, language, [], False, out)

        seen: set[tuple] = set()
        result = []
        for c in out:
            key = (c["name"], c["start_line"])
            if key in seen:
                continue
            seen.add(key)
            result.append(c)
        return result

    @staticmethod
    def _walk_go_calls(node, conditions, receiver, out):
        def walk(child, guards):
            SymbolExtractor._walk_go_calls(child, guards, receiver, out)

        def text(child):
            return child.text.decode("utf-8", errors="replace")

        if node.type == "method_declaration":
            receiver_node = node.child_by_field_name("receiver")
            params = receiver_node.named_children if receiver_node else []
            name = params[0].child_by_field_name("name") if params else None
            receiver = text(name) if name else None

        if node.type == "statement_list":
            for statement in node.named_children:
                walk(statement, conditions)
                if statement.type != "if_statement" or statement.child_by_field_name("alternative"):
                    continue
                block = statement.child_by_field_name("consequence")
                statements = next((c for c in block.named_children if c.type == "statement_list"), None) if block else None
                condition = statement.child_by_field_name("condition")
                if condition and statements and statements.named_children and statements.named_children[-1].type == "return_statement":
                    conditions = [*conditions, "!(" + text(condition) + ")"]
            return

        if node.type == "if_statement" and node.child_by_field_name("condition"):
            condition = node.child_by_field_name("condition")
            for child in node.named_children:
                guards = conditions
                if child == node.child_by_field_name("consequence"):
                    guards = [*conditions, text(condition)]
                elif child == node.child_by_field_name("alternative"):
                    guards = [*conditions, "!(" + text(condition) + ")"]
                walk(child, guards)
            return

        if node.type in ("type_case", "expression_case", "default_case"):
            label = text(node).split(":", 1)[0]
            for child in node.named_children:
                walk(child, [*conditions, label] if child.type == "statement_list" else conditions)
            return

        if node.type == "call_expression":
            target = node.child_by_field_name("function")
            if target:
                operand = target.child_by_field_name("operand")
                out.append({
                    "name": text(target), "start_line": node.start_point[0] + 1,
                    "conditions": conditions, "is_await": node.parent.type == "go_statement",
                    "receiver_method": bool(receiver and operand and text(operand) == receiver),
                })
        for child in node.named_children:
            walk(child, conditions)

    @staticmethod
    def extract_imports(source: str, language: str) -> list[str]:
        """提取 import 语句"""
        ts_lang_key = language
        if language == "typescript":
            ts_lang_key = "typescript"

        parser = _get_parser(ts_lang_key)
        if not parser:
            return SymbolExtractor._extract_imports_regex(source, language)

        source_bytes = source.encode("utf-8")
        tree = parser.parse(source_bytes)
        imports = SymbolExtractor._walk_imports(tree.root_node, source_bytes, language)
        return imports

    # ---- tree-sitter 遍历实现 ----

    @staticmethod
    def _walk_calls_detailed(
        node: Node, source_bytes: bytes, language: str,
        conditions: list[str], is_await: bool, out: list[dict],
    ) -> None:
        """遍历 CST 提取调用及调用点上下文（行号 / 条件 / await / 链式接收者抑制）"""
        if language == "python":
            if node.type == "call":
                func_expr = node.child_by_field_name("function")
                if func_expr:
                    name = source_bytes[func_expr.start_byte:func_expr.end_byte].decode("utf-8", errors="replace")
                    if "." in name or not name.startswith("__"):
                        out.append({
                            "name": name,
                            "start_line": node.start_point[0] + 1,
                            "conditions": list(conditions),
                            "is_await": is_await,
                        })

                    # 图注册 API（LangGraph 等）：实参中的方法引用是框架回调，
                    # 补记为一次调用，避免被注册节点无入边导致子链缺失
                    if func_expr.type == "attribute":
                        method_node = func_expr.child_by_field_name("attribute")
                        if (
                            method_node is not None
                            and source_bytes[method_node.start_byte:method_node.end_byte]
                            .decode("utf-8", errors="replace") in _GRAPH_REGISTRARS
                        ):
                            args = node.child_by_field_name("arguments")
                            if args:
                                for arg in args.children:
                                    cand = (
                                        arg.child_by_field_name("value")
                                        if arg.type == "keyword_argument"
                                        else arg
                                    )
                                    if cand is not None and cand.type == "attribute":
                                        out.append({
                                            "name": source_bytes[cand.start_byte:cand.end_byte]
                                            .decode("utf-8", errors="replace"),
                                            "start_line": node.start_point[0] + 1,
                                            "conditions": list(conditions),
                                            "is_await": is_await,
                                        })

            # 子树条件上下文：if/elif/else/try（兼容新旧两版 grammar：
            # 旧版 if_statement 直接带 condition 字段，新版拆出 if_clause/elif_clause）
            child_conditions = conditions
            if node.type == "if_statement":
                cond = node.child_by_field_name("condition")
                if cond is not None:
                    child_conditions = conditions + [
                        "if " + source_bytes[cond.start_byte:cond.end_byte].decode("utf-8", errors="replace")[:80]
                    ]
            elif node.type in ("if_clause", "elif_clause"):
                cond = node.child_by_field_name("condition")
                prefix = "if" if node.type == "if_clause" else "elif"
                if cond is not None:
                    child_conditions = conditions + [
                        f"{prefix} " + source_bytes[cond.start_byte:cond.end_byte].decode("utf-8", errors="replace")[:80]
                    ]
                else:
                    child_conditions = conditions + [prefix]
            elif node.type == "else_clause":
                child_conditions = conditions + ["else"]
            elif node.type == "try_statement":
                child_conditions = conditions + ["try"]
            child_await = is_await or node.type == "await_expression"

            # 链式接收者抑制：f().m(...) 中的 f() 不单独记录（完整链名已携带）
            receiver_ids: set[int] = set()
            if node.type == "attribute":
                obj = node.child_by_field_name("object")
                if obj is not None and obj.type == "call":
                    receiver_ids.add(obj.id)

            for child in node.children:
                if child.id in receiver_ids:
                    for grandchild in child.children:
                        SymbolExtractor._walk_calls_detailed(grandchild, source_bytes, language, child_conditions, child_await, out)
                else:
                    SymbolExtractor._walk_calls_detailed(child, source_bytes, language, child_conditions, child_await, out)

        elif language in ("java", "go", "javascript", "typescript"):
            call_type = {
                "java": "method_invocation",
                "go": "call_expression",
                "javascript": "call_expression",
                "typescript": "call_expression",
            }[language]
            if node.type == call_type:
                func_node = node.child_by_field_name("function") or node.child_by_field_name("name")
                if func_node:
                    name = source_bytes[func_node.start_byte:func_node.end_byte].decode("utf-8", errors="replace")
                    if language == "java":
                        receiver = node.child_by_field_name("object")
                        if receiver:
                            name = receiver.text.decode("utf-8", errors="replace") + "." + name
                    if name:
                        out.append({
                            "name": name,
                            "start_line": node.start_point[0] + 1,
                            "conditions": [],
                            "is_await": is_await or node.type == "await_expression",
                        })

            for child in node.children:
                SymbolExtractor._walk_calls_detailed(child, source_bytes, language, conditions, is_await, out)

    @staticmethod
    def _clause_label(node: Node, source_bytes: bytes) -> str:
        """if/elif/else 子句的条件标签：取子句首行源码，去掉结尾冒号

        如 "if db_ok and result.answer:" -> "if db_ok and result.answer"；"else:" -> "else"
        """
        line_start = source_bytes.rfind(b"\n", 0, node.start_byte) + 1
        line_end = source_bytes.find(b"\n", node.start_byte)
        if line_end == -1:
            line_end = len(source_bytes)
        line = source_bytes[line_start:line_end].decode("utf-8", errors="replace").strip()
        return line.rstrip(":").strip() or node.type.replace("_clause", "")

    @staticmethod
    def _walk_calls(node: Node, source_bytes: bytes, language: str) -> list[str]:
        """遍历 CST 提取函数调用"""
        calls = []

        if language == "python":
            # Python: call 节点
            if node.type == "call":
                func_expr = node.child_by_field_name("function")
                if func_expr:
                    name = source_bytes[func_expr.start_byte:func_expr.end_byte].decode("utf-8", errors="replace")
                    # 处理 self.method() / obj.method()
                    if "." in name:
                        calls.append(name)
                    else:
                        if not name.startswith("__"):
                            calls.append(name)

            # 链式接收者抑制：f().m(...) 中的 f() 是纯接收者，完整链名（f().m）
            # 已携带调用信息，不再为 f() 单独产生调用边——避免工厂函数
            # （get_audit_logger/get_main_agent 等）成为链路图中间节点，
            # 让调用方直连真正的业务方法（record/run 等）
            receiver_ids: set[int] = set()
            if node.type == "attribute":
                obj = node.child_by_field_name("object")
                if obj is not None and obj.type == "call":
                    receiver_ids.add(obj.id)

            for child in node.children:
                if child.id in receiver_ids:
                    # 接收者 call 本身不记录，其实参中的调用照常提取
                    for grandchild in child.children:
                        calls.extend(SymbolExtractor._walk_calls(grandchild, source_bytes, language))
                else:
                    calls.extend(SymbolExtractor._walk_calls(child, source_bytes, language))

        elif language == "java":
            # Java: method_invocation
            if node.type == "method_invocation":
                obj = node.child_by_field_name("object")
                method = node.child_by_field_name("name")
                if obj and method:
                    obj_name = source_bytes[obj.start_byte:obj.end_byte].decode("utf-8", errors="replace")
                    method_name = source_bytes[method.start_byte:method.end_byte].decode("utf-8", errors="replace")
                    calls.append(f"{obj_name}.{method_name}")
                elif method:
                    method_name = source_bytes[method.start_byte:method.end_byte].decode("utf-8", errors="replace")
                    calls.append(method_name)

            for child in node.children:
                calls.extend(SymbolExtractor._walk_calls(child, source_bytes, language))

        elif language == "go":
            # Go: call_expression
            if node.type == "call_expression":
                func_node = node.child_by_field_name("function")
                if func_node:
                    name = source_bytes[func_node.start_byte:func_node.end_byte].decode("utf-8", errors="replace")
                    calls.append(name)

            for child in node.children:
                calls.extend(SymbolExtractor._walk_calls(child, source_bytes, language))

        elif language in ("javascript", "typescript"):
            # JS/TS: call_expression
            if node.type == "call_expression":
                func_node = node.child_by_field_name("function")
                if func_node:
                    name = source_bytes[func_node.start_byte:func_node.end_byte].decode("utf-8", errors="replace")
                    # 过滤关键字
                    _js_keywords = {"if", "for", "while", "switch", "return", "new", "typeof", "console", "require", "import"}
                    parts = name.split(".")
                    if parts[-1] not in _js_keywords:
                        calls.append(name)

            for child in node.children:
                calls.extend(SymbolExtractor._walk_calls(child, source_bytes, language))

        return calls

    @staticmethod
    def _walk_imports(node: Node, source_bytes: bytes, language: str) -> list[str]:
        """遍历 CST 提取 import 语句"""
        imports = []

        if language == "python":
            # import_statement / import_from_statement
            if node.type == "import_statement":
                for child in node.children:
                    if child.type in ("dotted_name", "aliased_import"):
                        if child.type == "aliased_import":
                            name_child = child.child_by_field_name("name")
                            if name_child:
                                imports.append(source_bytes[name_child.start_byte:name_child.end_byte].decode("utf-8", errors="replace"))
                        else:
                            imports.append(source_bytes[child.start_byte:child.end_byte].decode("utf-8", errors="replace"))
            elif node.type == "import_from_statement":
                module_name = node.child_by_field_name("module_name")
                if module_name:
                    imports.append(source_bytes[module_name.start_byte:module_name.end_byte].decode("utf-8", errors="replace"))

        elif language == "java":
            if node.type == "import_declaration":
                for child in node.children:
                    if child.type == "scoped_identifier" or child.type == "identifier":
                        imports.append(source_bytes[child.start_byte:child.end_byte].decode("utf-8", errors="replace"))

        elif language == "go":
            # import_declaration
            if node.type == "import_declaration":
                for child in node.children:
                    if child.type == "import_spec":
                        path_node = child.child_by_field_name("path")
                        if path_node:
                            path = source_bytes[path_node.start_byte:path_node.end_byte].decode("utf-8", errors="replace").strip('"')
                            imports.append(path)
                    elif child.type == "import_spec_list":
                        for spec in child.children:
                            if spec.type == "import_spec":
                                path_node = spec.child_by_field_name("path")
                                if path_node:
                                    path = source_bytes[path_node.start_byte:path_node.end_byte].decode("utf-8", errors="replace").strip('"')
                                    imports.append(path)

        elif language in ("javascript", "typescript"):
            # import_statement / import_clause
            if node.type == "import_statement":
                source_node = node.child_by_field_name("source")
                if source_node:
                    path = source_bytes[source_node.start_byte:source_node.end_byte].decode("utf-8", errors="replace").strip("'\"")
                    imports.append(path)

        for child in node.children:
            imports.extend(SymbolExtractor._walk_imports(child, source_bytes, language))

        return imports

    # ---- regex 回退实现（当 tree-sitter 不可用时） ----

    @staticmethod
    def _extract_calls_regex(source: str, language: str) -> list[str]:
        import re
        calls = []

        if language == "python":
            pattern = re.compile(r"(?:(?:self|cls)\.(\w+)|(\w+)\s*\(")
            for match in pattern.finditer(source):
                name = match.group(1) or match.group(2)
                if name and not name.startswith("__"):
                    calls.append(name)
        elif language == "java":
            pattern = re.compile(r"(\w+)\s*\.\s*(\w+)\s*\(")
            for match in pattern.finditer(source):
                calls.append(f"{match.group(1)}.{match.group(2)}")
        elif language == "go":
            pattern = re.compile(r"(\w+)\s*\.\s*(\w+)\s*\(")
            for match in pattern.finditer(source):
                calls.append(f"{match.group(1)}.{match.group(2)}")
        elif language in ("javascript", "typescript"):
            pattern = re.compile(r"(\w+)\s*\.\s*(\w+)\s*\(")
            for match in pattern.finditer(source):
                calls.append(f"{match.group(1)}.{match.group(2)}")
            pattern2 = re.compile(r"(?<!\.\s)(\w+)\s*\(")
            for match in pattern2.finditer(source):
                name = match.group(1)
                if name not in ("if", "for", "while", "switch", "return", "new", "typeof", "console", "require"):
                    calls.append(name)

        return list(set(calls))

    @staticmethod
    def _extract_imports_regex(source: str, language: str) -> list[str]:
        import re
        imports = []

        if language == "python":
            pattern = re.compile(r"(?:from|import)\s+([\w.]+)")
            for match in pattern.finditer(source):
                imports.append(match.group(1))
        elif language == "java":
            pattern = re.compile(r"import\s+([\w.]+)")
            for match in pattern.finditer(source):
                imports.append(match.group(1))
        elif language == "go":
            pattern = re.compile(r'import\s+(?:"([^"]+)"|\(([^)]+)\))', re.DOTALL)
            for match in pattern.finditer(source):
                if match.group(1):
                    imports.append(match.group(1))
                elif match.group(2):
                    for imp in re.findall(r'"([^"]+)"', match.group(2)):
                        imports.append(imp)
        elif language in ("javascript", "typescript"):
            pattern = re.compile(r"(?:import.*from\s+['\"]([^'\"]+)['\"]|require\s*\(\s*['\"]([^'\"]+)['\"]\s*\))")
            for match in pattern.finditer(source):
                imports.append(match.group(1) or match.group(2))

        return imports
