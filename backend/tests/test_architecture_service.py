"""架构分析核心算法单测：路径归一化匹配 / 服务名匹配 / 模块目录提取 / 实体提取"""
from app.services.architecture_service import (
    ArchitectureService,
    _extract_entities,
    _module_dir,
    _paths_match,
    _service_matches_repo,
)


class TestPathsMatch:
    def test_exact(self):
        assert _paths_match("/api/users", "/api/users") is True

    def test_param_vs_literal(self):
        assert _paths_match("/users/{id}", "/users/1") is True
        assert _paths_match("/users/:id", "/users/123") is True
        assert _paths_match("/users/<id>", "/users/abc") is True

    def test_query_string_ignored(self):
        assert _paths_match("/api/list?size=10", "/api/list") is True

    def test_trailing_slash(self):
        assert _paths_match("/api/users/", "/api/users") is True

    def test_different_length(self):
        assert _paths_match("/a/b", "/a/b/c") is False

    def test_different_literal(self):
        assert _paths_match("/users/1", "/orders/1") is False

    def test_empty(self):
        assert _paths_match(None, "/x") is False
        assert _paths_match("", "") is False

    def test_case_insensitive(self):
        assert _paths_match("/API/Users", "/api/users") is True


class TestServiceMatchesRepo:
    def test_exact(self):
        assert _service_matches_repo("user-service", "user-service") is True

    def test_containment(self):
        assert _service_matches_repo("user-service", "user-service-backend") is True
        assert _service_matches_repo("svc-user", "user") is True  # 归一化后包含即匹配
        assert _service_matches_repo("order", "user") is False

    def test_separator_normalized(self):
        assert _service_matches_repo("user_service", "user-service") is True

    def test_too_short(self):
        assert _service_matches_repo("ab", "ab") is True
        assert _service_matches_repo("ab", "abc") is False

    def test_none(self):
        assert _service_matches_repo(None, "repo") is False


class TestModuleDir:
    def test_java_package(self):
        path = "src/main/java/com/foo/user/UserService.java"
        assert _module_dir(path, "java") == "com/foo"

    def test_java_deep_package_only_two_levels(self):
        path = "src/main/java/com/very/deep/pkg/Thing.java"
        assert _module_dir(path, "java") == "com/very"

    def test_java_without_src_layout(self):
        path = "some/other/dir/File.java"
        assert _module_dir(path, "java") == "some/other"

    def test_python(self):
        assert _module_dir("app/api/repo.py", "python") == "app/api"

    def test_root_file(self):
        assert _module_dir("main.py", "python") is None


class TestExtractEntities:
    def test_return_type(self):
        assert _extract_entities("getUser(Long):User") == ["User"]

    def test_param_type(self):
        assert "UserRequest" in _extract_entities("save(UserRequest):void")

    def test_primitives_excluded(self):
        assert _extract_entities("count():int") == []

    def test_none(self):
        assert _extract_entities(None) == []

    def test_max_three(self):
        sig = "f(A, B):C mentions D E F"
        assert len(_extract_entities(sig)) <= 3


class TestGraphPersistenceKey:
    """analyze 前置校验（仓库不存在时报错）"""

    def test_analyze_requires_repo(self):
        import pytest

        class _FakeDB:
            async def get(self, _, rid):
                return None

        service = ArchitectureService(_FakeDB())  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="仓库不存在"):
            import asyncio
            asyncio.run(service.analyze([999]))
