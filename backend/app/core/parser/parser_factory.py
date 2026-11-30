from app.core.parser.base_parser import BaseParser
from app.core.parser.python_parser import PythonParser
from app.core.parser.java_dual_engine_parser import JavaDualEngineParser
from app.core.parser.go_parser import GoParser
from app.core.parser.js_parser import JavaScriptParser


# Java 使用双引擎解析器 (JavaParser + Spoon)
_java_parser = JavaDualEngineParser()

_parser_registry: dict[str, BaseParser] = {
    "python": PythonParser(),
    "java": _java_parser,
    "go": GoParser(),
    "javascript": JavaScriptParser(),
    "typescript": JavaScriptParser(),  # TS 使用 JS 解析器
}


class ParserFactory:
    @staticmethod
    def get_parser(language: str) -> BaseParser | None:
        return _parser_registry.get(language)

    @staticmethod
    def supported_languages() -> list[str]:
        return list(_parser_registry.keys())

    @staticmethod
    def get_java_parser() -> JavaDualEngineParser:
        """获取 Java 双引擎解析器实例，用于调用 post_parse_expand / run_spoon_analysis"""
        return _java_parser
