import tree_sitter_go as tsgo
from tree_sitter import Language

from app.core.parser.tree_sitter_base import TreeSitterBaseParser


class GoParser(TreeSitterBaseParser):
    """Go 代码解析器 - 基于 tree-sitter"""

    language = "go"
    ts_language = Language(tsgo.language())

    def _extract_symbols(self, root, source_bytes, repo_id, rel_path, language):
        symbols = []

        # 提取类型定义 (struct / interface)
        for node in self.find_descendants_by_type(root, "type_declaration", max_depth=5):
            for type_spec in self.find_children_by_type(node, "type_spec"):
                name_node = type_spec.child_by_field_name("name")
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

        # 提取函数定义: func foo() {}
        for node in self.find_descendants_by_type(root, "function_declaration", max_depth=5):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            symbols.append({
                "repo_id": repo_id,
                "name": name,
                "kind": "function",
                "file_path": rel_path,
                "start_line": start_line,
                "end_line": end_line,
                "code_snippet": self.get_code_snippet(
                    source_bytes.decode("utf-8", errors="replace"), start_line, end_line
                ),
                "language": language,
                "parent_name": None,
            })

        # 提取方法定义: func (s *Server) HandleGet() {}
        # Go 的 method_declaration 结构: func (receiver) Name(params) { body }
        # 接收者在第一个 parameter_list 中，类型为 parameter_declaration
        for node in self.find_descendants_by_type(root, "method_declaration", max_depth=5):
            name_node = node.child_by_field_name("name")
            if not name_node:
                continue
            name = self.get_node_text(name_node, source_bytes)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1

            # 接收者在第一个 parameter_list 中
            parent = self._extract_receiver_from_method(node, source_bytes)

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

        return symbols

    def _extract_receiver_from_method(self, method_node, source_bytes):
        """从 method_declaration 中提取接收者类型名

        Go method_declaration 结构:
          method_declaration -> parameter_list (第一个, 即接收者) -> parameter_declaration -> pointer_type -> type_identifier
        """
        for child in method_node.children:
            if child.type == "parameter_list":
                # 第一个 parameter_list 就是接收者
                for param in child.children:
                    if param.type == "parameter_declaration":
                        return self._extract_type_from_param_decl(param, source_bytes)
                # 只处理第一个 parameter_list（接收者）
                break
        return None

    def _extract_type_from_param_decl(self, param_decl_node, source_bytes):
        """从 parameter_declaration 节点中提取类型名"""
        for child in param_decl_node.children:
            if child.type == "pointer_type":
                # *Server -> 提取 type_identifier
                for sub in child.children:
                    if sub.type == "type_identifier":
                        return self.get_node_text(sub, source_bytes)
            elif child.type == "type_identifier":
                return self.get_node_text(child, source_bytes)
        return None
