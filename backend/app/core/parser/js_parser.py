import tree_sitter_javascript as tsjs
import tree_sitter_typescript as tstypescript
from tree_sitter import Language

from app.core.parser.tree_sitter_base import TreeSitterBaseParser


# TypeScript 需要特殊处理: 有 TSX 和 TS 两种方言
_ts_language = Language(tstypescript.language_typescript())
_tsx_language = Language(tstypescript.language_tsx())
_js_language = Language(tsjs.language())


class JavaScriptParser(TreeSitterBaseParser):
    """JavaScript / TypeScript 代码解析器 - 基于 tree-sitter"""

    language = "javascript"

    # 根据扩展名动态切换语言
    extension_map = {
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
    }

    # 需要覆盖 parse_file 以支持多语言
    def parse_file(self, file_path: str, rel_path: str, repo_id: int) -> list[dict]:
        source = self.read_file(file_path)
        if not source:
            return []

        lang_name = self._get_language_name(rel_path)
        source_bytes = source.encode("utf-8")

        # 根据扩展名选择 tree-sitter 语言
        if rel_path.endswith((".ts", ".tsx")):
            ts_lang = _tsx_language if rel_path.endswith(".tsx") else _ts_language
        else:
            ts_lang = _js_language

        import tree_sitter
        parser = tree_sitter.Parser(ts_lang)
        tree = parser.parse(source_bytes)

        return self._extract_symbols(tree.root_node, source_bytes, repo_id, rel_path, lang_name)

    def _extract_symbols(self, root, source_bytes, repo_id, rel_path, language):
        symbols = []

        # 提取类声明
        for node in self.find_descendants_by_type(root, "class_declaration", max_depth=6):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": "class",
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": None,
            })

        # 提取函数声明: function foo() {}
        for node in self.find_descendants_by_type(root, "function_declaration", max_depth=6):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1

            parent = self._find_parent_class(symbols, start_line)
            kind = "method" if parent else "function"

            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": kind,
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": parent,
            })

        # 提取箭头函数: const foo = () => {} / const foo = async () => {}
        for node in self.find_descendants_by_type(root, "variable_declarator", max_depth=6):
            name_node = node.child_by_field_name("name")
            value_node = node.child_by_field_name("value")
            if not name_node or not value_node:
                continue
            # value 是箭头函数
            if value_node.type != "arrow_function":
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1

            parent = self._find_parent_class(symbols, start_line)
            kind = "method" if parent else "function"

            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": kind,
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": parent,
            })

        # 提取方法定义: class 中的 method() {}
        for node in self.find_descendants_by_type(root, "method_definition", max_depth=6):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1

            parent = self._find_parent_class(symbols, start_line)

            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": "method",
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": parent,
            })

        # TypeScript: 提取 interface / type_alias / enum
        for node in self.find_descendants_by_type(root, "interface_declaration", max_depth=5):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": "class",
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": None,
            })

        return symbols

    @staticmethod
    def _find_parent_class(class_symbols, func_line):
        """判断函数是否属于某个类"""
        for sym in class_symbols:
            if sym["kind"] == "class" and sym["start_line"] <= func_line <= sym["end_line"]:
                return sym["name"]
        return None
