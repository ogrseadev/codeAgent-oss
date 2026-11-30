from abc import abstractmethod
from typing import Optional

import tree_sitter
from tree_sitter import Language, Node

from app.core.parser.base_parser import BaseParser


class TreeSitterBaseParser(BaseParser):
    """基于 tree-sitter 的代码解析器基类"""

    language: str = "unknown"

    # 子类必须设置: tree-sitter Language 对象
    ts_language: Optional[Language] = None

    # 子类可覆盖: 文件扩展名 -> 语言名 映射
    extension_map: dict[str, str] = {}

    def _get_language_name(self, rel_path: str) -> str:
        """根据文件扩展名返回语言名称"""
        for ext, lang in self.extension_map.items():
            if rel_path.endswith(ext):
                return lang
        return self.language

    def _create_parser(self) -> tree_sitter.Parser:
        """创建 tree-sitter 解析器实例"""
        if self.ts_language is None:
            raise ValueError(f"{self.__class__.__name__} 未设置 ts_language")
        parser = tree_sitter.Parser(self.ts_language)
        return parser

    def parse_file(self, file_path: str, rel_path: str, repo_id: int) -> list[dict]:
        source = self.read_file(file_path)
        if not source:
            return []

        source_bytes = source.encode("utf-8")
        parser = self._create_parser()
        tree = parser.parse(source_bytes)

        lang_name = self._get_language_name(rel_path)
        symbols = self._extract_symbols(tree.root_node, source_bytes, repo_id, rel_path, lang_name)

        return symbols

    @abstractmethod
    def _extract_symbols(
        self,
        root: Node,
        source_bytes: bytes,
        repo_id: int,
        rel_path: str,
        language: str,
    ) -> list[dict]:
        """从 CST 中提取符号，子类实现"""
        ...

    # ---- 通用工具方法 ----

    @staticmethod
    def get_node_text(node: Node, source_bytes: bytes) -> str:
        """获取节点的文本内容"""
        return source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")

    @staticmethod
    def find_child_by_type(node: Node, type_name: str) -> Optional[Node]:
        """查找第一个指定类型的子节点"""
        for child in node.children:
            if child.type == type_name:
                return child
        return None

    @staticmethod
    def find_children_by_type(node: Node, type_name: str) -> list[Node]:
        """查找所有指定类型的子节点"""
        return [c for c in node.children if c.type == type_name]

    @staticmethod
    def find_descendants_by_type(node: Node, type_name: str, max_depth: int = 10) -> list[Node]:
        """递归查找指定类型的后代节点"""
        results = []
        if max_depth <= 0:
            return results
        for child in node.children:
            if child.type == type_name:
                results.append(child)
            results.extend(TreeSitterBaseParser.find_descendants_by_type(child, type_name, max_depth - 1))
        return results

    @staticmethod
    def get_identifier_name(node: Node, source_bytes: bytes) -> str:
        """从节点中提取标识符名称"""
        # 直接是标识符节点
        if node.type == "identifier" or node.type == "property_identifier":
            return TreeSitterBaseParser.get_node_text(node, source_bytes)
        # 查找子节点中的标识符
        for child in node.children:
            if child.type in ("identifier", "property_identifier", "type_identifier"):
                return TreeSitterBaseParser.get_node_text(child, source_bytes)
        return TreeSitterBaseParser.get_node_text(node, source_bytes)
