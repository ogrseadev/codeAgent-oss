import tree_sitter_python as tspy
from tree_sitter import Language

from app.core.parser.tree_sitter_base import TreeSitterBaseParser


class PythonParser(TreeSitterBaseParser):
    """Python 代码解析器 - 基于 tree-sitter"""

    language = "python"
    ts_language = Language(tspy.language())

    def _extract_symbols(self, root, source_bytes, repo_id, rel_path, language):
        symbols = []
        class_ranges = []  # 用于判断函数所属类

        # 提取类定义
        for class_node in root.children:
            if class_node.type == "class_definition":
                name_node = class_node.child_by_field_name("name")
                if not name_node:
                    continue
                name = self.get_node_text(name_node, source_bytes)
                start_line = class_node.start_point[0] + 1
                end_line = class_node.end_point[0] + 1
                class_ranges.append((start_line, end_line, name))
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
                    "description": self._extract_docstring(class_node, source_bytes),
                })

        # 递归提取函数定义（支持嵌套在类内部）
        self._extract_functions(root, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

        return symbols

    def _extract_functions(self, node, source_bytes, repo_id, rel_path, language, class_ranges, symbols):
        """递归提取函数/方法定义"""
        for child in node.children:
            if child.type == "function_definition":
                name_node = child.child_by_field_name("name")
                if not name_node:
                    continue
                name = self.get_node_text(name_node, source_bytes)
                start_line = child.start_point[0] + 1
                end_line = child.end_point[0] + 1

                # 片段起点向上扩展到装饰器行（如 @router.post("/x")），
                # 否则 API 端点检测器无法从片段中发现路由装饰器；
                # start_line 仍保持 def 行，不影响行号定位/类归属判断
                snippet_start = start_line
                if node.type == "decorated_definition":
                    snippet_start = node.start_point[0] + 1

                # 判断是否属于某个类
                parent = self._find_parent_class(class_ranges, start_line)
                kind = "method" if parent else "function"

                symbols.append({
                    "repo_id": repo_id,
                    "name": name,
                    "kind": kind,
                    "file_path": rel_path,
                    "start_line": start_line,
                    "end_line": end_line,
                    "code_snippet": self.get_code_snippet(
                        source_bytes.decode("utf-8", errors="replace"), snippet_start, end_line
                    ),
                    "language": language,
                    "parent_name": parent,
                    # docstring 首个非空行，作为方法/类功能说明展示
                    "description": self._extract_docstring(child, source_bytes),
                })

                # 递归处理嵌套函数（如方法内定义的内部函数）
                self._extract_functions(child, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

            elif child.type == "class_definition":
                # 类内部的方法在 class_definition 的 body 中
                body = child.child_by_field_name("body")
                if body:
                    self._extract_functions(body, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

            elif child.type in ("decorated_definition", "block", "module", "parenthesized_expression"):
                # decorated_definition 包含装饰器 + 实际定义
                self._extract_functions(child, source_bytes, repo_id, rel_path, language, class_ranges, symbols)

    @staticmethod
    def _find_parent_class(class_ranges, func_line):
        """找到函数所属的类"""
        for start, end, name in class_ranges:
            if start <= func_line <= end:
                return name
        return None

    @staticmethod
    def _extract_docstring(node, source_bytes) -> str | None:
        """提取函数/类的 docstring 首个非空行（作为功能说明展示）

        tree-sitter 结构：body(block) 的首个有效语句是 expression_statement
        且其唯一子节点为 string 时视为 docstring。截断到 200 字符。
        """
        body = node.child_by_field_name("body")
        if not body:
            return None
        for child in body.children:
            if child.type == "comment":
                continue
            if child.type != "expression_statement":
                return None
            parts = [c for c in child.children if c.type != "comment"]
            if len(parts) != 1 or parts[0].type != "string":
                return None
            raw = source_bytes[parts[0].start_byte:parts[0].end_byte].decode("utf-8", errors="replace")
            content = raw.strip()
            for quote in ('"""', "'''", '"', "'"):
                if content.startswith(quote) and content.endswith(quote) and len(content) >= 2 * len(quote):
                    content = content[len(quote):-len(quote)]
                    break
            for line in content.splitlines():
                line = line.strip()
                if line:
                    return line[:200]
            return None
        return None
