"""ApiDetector Dubbo RPC 接口检测单元测试

验证 @DubboService 实现类中覆盖 RPC 接口（如 IExampleService）的方法
能被识别为 dubbo_rpc 端点，且不影响既有注解端点检测。
"""

import pytest

from app.core.analyzer.api_detector import ApiDetector


@pytest.fixture
def detector():
    return ApiDetector(db=None)


def _iface_symbols():
    """IExampleService 接口符号"""
    return [
        {"repo_id": 1, "name": "IExampleService", "kind": "interface",
         "file_path": "api/IExampleService.java", "parent_name": None,
         "annotations": None, "implements_list": None},
        {"repo_id": 1, "name": "createExample", "kind": "abstract_method",
         "file_path": "api/IExampleService.java", "parent_name": "IExampleService",
         "annotations": None, "implements_list": None},
    ]


def _impl_symbols():
    """@DubboService 实现类符号"""
    return [
        {"repo_id": 1, "name": "ExampleAppService", "kind": "class",
         "file_path": "app/ExampleAppService.java", "parent_name": None,
         "annotations": "@Slf4j,@DubboService", "implements_list": "IExampleService"},
        {"repo_id": 1, "name": "createExample", "kind": "method",
         "file_path": "app/ExampleAppService.java", "parent_name": "ExampleAppService",
         "annotations": "@Override", "implements_list": None},
        # 实现类私有辅助方法（不在接口中，不应生成 RPC 端点）
        {"repo_id": 1, "name": "doValidate", "kind": "method",
         "file_path": "app/ExampleAppService.java", "parent_name": "ExampleAppService",
         "annotations": None, "implements_list": None},
    ]


class TestBuildDubboMappings:
    def test_dubbo_class_and_iface_methods(self, detector):
        symbols = _iface_symbols() + _impl_symbols()
        dubbo_classes, iface_methods = detector._build_dubbo_mappings(symbols)
        assert dubbo_classes == {"ExampleAppService": ["IExampleService"]}
        assert iface_methods["IExampleService"] == {"createExample"}

    def test_non_dubbo_class_not_collected(self, detector):
        symbols = [
            {"repo_id": 1, "name": "FooService", "kind": "class",
             "file_path": "a.java", "parent_name": None,
             "annotations": "@Service", "implements_list": "IFoo"},
            {"repo_id": 1, "name": "IFoo", "kind": "interface",
             "file_path": "b.java", "parent_name": None,
             "annotations": None, "implements_list": None},
        ]
        dubbo_classes, _ = detector._build_dubbo_mappings(symbols)
        assert dubbo_classes == {}


class TestDubboEndpointDetection:
    def test_impl_method_generates_rpc_endpoint(self, detector):
        symbols = _iface_symbols() + _impl_symbols()
        dubbo_classes, iface_methods = detector._build_dubbo_mappings(symbols)

        method_sym = next(
            s for s in symbols
            if s["parent_name"] == "ExampleAppService" and s["name"] == "createExample"
        )
        ep = detector._detect_java_endpoint_from_annotations(
            method_sym, {}, dubbo_classes, iface_methods
        )
        assert ep is not None
        assert ep["framework"] == "dubbo_rpc"
        assert ep["http_method"] == "RPC"
        assert ep["route_path"] == "/dubbo/IExampleService/createExample"
        assert ep["class_name"] == "IExampleService"

    def test_private_helper_not_exposed(self, detector):
        symbols = _iface_symbols() + _impl_symbols()
        dubbo_classes, iface_methods = detector._build_dubbo_mappings(symbols)

        helper = next(
            s for s in symbols
            if s["parent_name"] == "ExampleAppService" and s["name"] == "doValidate"
        )
        ep = detector._detect_java_endpoint_from_annotations(
            helper, {}, dubbo_classes, iface_methods
        )
        assert ep is None

    def test_spring_mvc_still_detected(self, detector):
        """既有 Spring MVC 检测不受影响"""
        sym = {"repo_id": 1, "name": "create", "kind": "method",
               "file_path": "Ctrl.java", "parent_name": "ActivityController",
               "annotations": '@PostMapping("/create")', "implements_list": None}
        ep = detector._detect_java_endpoint_from_annotations(sym, {}, {}, {})
        assert ep is not None
        assert ep["framework"] == "spring_mvc"
        assert ep["http_method"] == "POST"
        assert ep["route_path"] == "/create"
        assert ep["class_name"] == "ActivityController"
