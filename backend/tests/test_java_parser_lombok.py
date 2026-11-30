"""Java 解析器 Lombok 展开与注解解析单元测试

覆盖:
- 注解参数中的类字面量 (Xxx.class) 解析
- Lombok @Data/@EqualsAndHashCode/@Slf4j/@Accessors(chain=true) 隐式符号生成
- 第三方注解 (Dubbo/MyBatis-Plus) framework_tags 标注
"""

import pytest

from app.core.parser.java_dual_engine_parser import (
    JavaDualEngineParser,
    LombokExpander,
)


@pytest.fixture
def parser():
    return JavaDualEngineParser()


def _parse_src(parser, source: str, repo_id: int = 1, rel_path: str = "Test.java"):
    import tempfile
    import os
    with tempfile.NamedTemporaryFile(mode="w", suffix=".java", delete=False) as f:
        f.write(source)
        path = f.name
    try:
        return parser.parse_file(path, rel_path, repo_id)
    finally:
        os.unlink(path)


class TestAnnotationElementParsing:
    """注解参数值解析"""

    def test_class_literal_annotation(self, parser):
        """类字面量参数 (Exception.class) 不再输出 Python repr"""
        src = (
            "public class Foo {\n"
            "    @Transactional(rollbackFor = Exception.class)\n"
            "    public void bar() {}\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        method = next(s for s in syms if s["name"] == "bar")
        assert method["annotations"] == "@Transactional(rollbackFor=Exception.class)"

    def test_class_literal_single_value(self, parser):
        """单值类字面量参数 (@WebMvcTest(Xxx.class))"""
        src = (
            "public class Foo {\n"
            "    @WebMvcTest(ActivityController.class)\n"
            "    public void bar() {}\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        method = next(s for s in syms if s["name"] == "bar")
        assert method["annotations"] == "@WebMvcTest(ActivityController.class)"

    def test_string_and_enum_annotation(self, parser):
        """字符串 / 枚举参数正常"""
        src = (
            "public class Foo {\n"
            '    @RequestMapping(value = "/api", method = RequestMethod.GET)\n'
            "    public void bar() {}\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        method = next(s for s in syms if s["name"] == "bar")
        assert '"/api"' in method["annotations"]
        assert "GET" in method["annotations"]

    def test_custom_annotation_declaration(self, parser):
        """自定义注解 @interface 声明被解析为 annotation 符号"""
        src = (
            "public @interface MyCustom {\n"
            '    String value() default "";\n'
            "}\n"
        )
        syms = _parse_src(parser, src)
        ann_sym = next(s for s in syms if s["name"] == "MyCustom")
        assert ann_sym["kind"] == "annotation"

    def test_custom_annotation_usage_recorded(self, parser):
        """方法上的自定义注解完整记录在 annotations 字段"""
        src = (
            "public class Foo {\n"
            '    @MyCustom("test")\n'
            "    public void bar() {}\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        method = next(s for s in syms if s["name"] == "bar")
        assert method["annotations"] == '@MyCustom("test")'


class TestLombokExpansion:
    """Lombok 隐式符号生成"""

    def _class_sym(self, annotations: str, name="Dto"):
        return {
            "repo_id": 1, "name": name, "kind": "class", "file_path": "t.java",
            "start_line": 1, "end_line": 10, "annotations": annotations,
            "parent_name": None, "language": "java",
        }

    def _field_sym(self, parent, name, ftype):
        return {
            "repo_id": 1, "name": name, "kind": "field", "file_path": "t.java",
            "start_line": 2, "end_line": 2, "parent_name": parent,
            "signature": f"{ftype}:{name}", "language": "java",
        }

    def test_slf4j_generates_log_field(self):
        symbols = [self._class_sym("@Slf4j"), self._field_sym("Dto", "id", "Long")]
        out = LombokExpander.expand(symbols)
        log_fields = [s for s in out if s["name"] == "log" and s["kind"] == "field"]
        assert len(log_fields) == 1
        assert log_fields[0]["parent_name"] == "Dto"
        assert log_fields[0]["framework_tags"] == "lombok_logger"
        assert log_fields[0]["signature"] == "Logger:log"

    def test_slf4j_with_topic_argument(self):
        """带参 @Slf4j(topic = "x") 也能生成 log 字段"""
        symbols = [self._class_sym('@Slf4j(topic = "x)")')]
        out = LombokExpander.expand(symbols)
        assert any(s["name"] == "log" for s in out)

    def test_equals_and_hashcode_generated(self):
        symbols = [self._class_sym("@EqualsAndHashCode"), self._field_sym("Dto", "id", "Long")]
        out = LombokExpander.expand(symbols)
        methods = {s["name"]: s for s in out if s["kind"] == "method"}
        assert "equals" in methods and "hashCode" in methods
        assert methods["equals"]["signature"] == "equals(Object):boolean"
        assert methods["hashCode"]["signature"] == "hashCode(Object):int"

    def test_data_generates_all(self):
        symbols = [self._class_sym("@Data"), self._field_sym("Dto", "name", "String")]
        out = LombokExpander.expand(symbols)
        names = {s["name"] for s in out}
        assert "getName" in names and "setName" in names
        assert "equals" in names and "hashCode" in names
        setter = next(s for s in out if s["name"] == "setName")
        assert setter["signature"] == "setName(String):void"

    def test_accessors_chain_setter_returns_this(self):
        symbols = [
            self._class_sym("@Data,@Accessors(chain = true)"),
            self._field_sym("Dto", "id", "Long"),
        ]
        out = LombokExpander.expand(symbols)
        setter = next(s for s in out if s["name"] == "setId")
        assert setter["signature"] == "setId(Long):Dto"

    def test_accessors_without_chain_keeps_void(self):
        symbols = [
            self._class_sym("@Data,@Accessors(fluent = false)"),
            self._field_sym("Dto", "id", "Long"),
        ]
        out = LombokExpander.expand(symbols)
        setter = next(s for s in out if s["name"] == "setId")
        assert setter["signature"] == "setId(Long):void"


class TestThirdPartyFrameworkTags:
    """第三方注解 framework_tags 标注"""

    def test_mybatis_plus_tags(self, parser):
        src = (
            'public class Foo {\n'
            '    @TableName("t_award")\n'
            "    private Long id;\n"
            "}\n"
        )
        # 类级注解在类符号上
        src = (
            '@TableName("t_award")\n'
            "public class Foo {\n"
            "    @TableId\n"
            "    private Long id;\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        cls = next(s for s in syms if s["name"] == "Foo")
        assert "mybatis_plus" in cls["framework_tags"]

    def test_dubbo_tags(self, parser):
        src = (
            "@DubboService\n"
            "public class FooImpl implements IFoo {\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        cls = next(s for s in syms if s["name"] == "FooImpl")
        assert "dubbo_rpc" in cls["framework_tags"]

    def test_transactional_tag(self, parser):
        src = (
            "public class Foo {\n"
            "    @Transactional(rollbackFor = Exception.class)\n"
            "    public void bar() {}\n"
            "}\n"
        )
        syms = _parse_src(parser, src)
        method = next(s for s in syms if s["name"] == "bar")
        assert "spring_transactional" in method["framework_tags"]
