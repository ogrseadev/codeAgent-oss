"""ChainService 接口方法 -> 实现类方法 解析单元测试

Dubbo RPC 端点指向接口方法（无方法体、无出边），链路追踪需跳转到
实现类方法，并补 接口 -> 实现 的 implements 边。
"""

import pytest

from app.services.chain_service import ChainService
from app.core.analyzer.call_graph_builder import CallGraphBuilder


@pytest.fixture
async def seeded_symbols(db_session):
    """接口 + 实现类 + 双方方法 + 调用边"""
    from app.models import Symbol, CallEdge

    symbols = [
        Symbol(repo_id=1, name="IExampleService", kind="interface",
               file_path="api/IExampleService.java", start_line=1, end_line=10),
        Symbol(repo_id=1, name="createExample", kind="abstract_method",
               file_path="api/IExampleService.java", start_line=5, end_line=5,
               parent_name="IExampleService"),
        Symbol(repo_id=1, name="ExampleAppService", kind="class",
               file_path="app/ExampleAppService.java", start_line=1, end_line=100,
               parent_name=None, annotations="@DubboService", implements_list="IExampleService"),
        Symbol(repo_id=1, name="createExample", kind="method",
               file_path="app/ExampleAppService.java", start_line=50, end_line=80,
               parent_name="ExampleAppService"),
        Symbol(repo_id=1, name="IActivityRepository", kind="interface",
               file_path="repo/IActivityRepository.java", start_line=1, end_line=10),
    ]
    db_session.add_all(symbols)
    await db_session.flush()

    impl_method = next(s for s in symbols if s.parent_name == "ExampleAppService")
    repo_iface = next(s for s in symbols if s.name == "IActivityRepository")
    db_session.add(CallEdge(repo_id=1, caller_id=impl_method.id, callee_id=repo_iface.id))
    await db_session.commit()

    iface_method = next(s for s in symbols if s.parent_name == "IExampleService")
    return {
        "iface_method": iface_method,
        "impl_method": impl_method,
        "repo_iface": repo_iface,
    }


@pytest.fixture
async def db_session():
    from app.models.database import async_session
    async with async_session() as session:
        yield session


class TestResolveInterfaceImpl:
    async def test_interface_method_resolves_to_impl(self, db_session, seeded_symbols):
        service = ChainService(db_session)
        impls = await service._resolve_interface_impls(seeded_symbols["iface_method"])
        assert len(impls) == 1
        assert impls[0].id == seeded_symbols["impl_method"].id
        assert impls[0].parent_name == "ExampleAppService"

    async def test_impl_method_returns_empty(self, db_session, seeded_symbols):
        """实现类方法（父类型是类）不需要跳转"""
        service = ChainService(db_session)
        assert await service._resolve_interface_impls(seeded_symbols["impl_method"]) == []

    async def test_non_method_symbol_returns_empty(self, db_session, seeded_symbols):
        """类/接口符号不做解析"""
        service = ChainService(db_session)
        from app.models import Symbol
        cls = (await db_session.execute(
            __import__("sqlalchemy").select(Symbol).where(Symbol.name == "IExampleService")
        )).scalars().first()
        assert await service._resolve_interface_impls(cls) == []

    async def test_multiple_impls_all_resolved(self, db_session, seeded_symbols):
        """接口的每个实现类方法都要解析出来（多实现全部下钻）"""
        from app.models import Symbol

        db_session.add_all([
            Symbol(repo_id=1, name="CouponAwardSendService", kind="class",
                   file_path="app/CouponAwardSendService.java", start_line=1, end_line=50,
                   implements_list="IAwardSendService"),
            Symbol(repo_id=1, name="sendAward", kind="method",
                   file_path="app/CouponAwardSendService.java", start_line=10, end_line=20,
                   parent_name="CouponAwardSendService"),
            Symbol(repo_id=1, name="RedPacketAwardSendService", kind="class",
                   file_path="app/RedPacketAwardSendService.java", start_line=1, end_line=50,
                   implements_list="IAwardSendService"),
            Symbol(repo_id=1, name="sendAward", kind="method",
                   file_path="app/RedPacketAwardSendService.java", start_line=10, end_line=20,
                   parent_name="RedPacketAwardSendService"),
            Symbol(repo_id=1, name="IAwardSendService", kind="interface",
                   file_path="api/IAwardSendService.java", start_line=1, end_line=10),
            Symbol(repo_id=1, name="sendAward", kind="abstract_method",
                   file_path="api/IAwardSendService.java", start_line=5, end_line=5,
                   parent_name="IAwardSendService"),
        ])
        await db_session.flush()

        iface_method = (await db_session.execute(
            __import__("sqlalchemy").select(Symbol).where(
                Symbol.name == "sendAward", Symbol.parent_name == "IAwardSendService")
        )).scalars().first()

        service = ChainService(db_session)
        impls = await service._resolve_interface_impls(iface_method)
        impl_parents = {s.parent_name for s in impls}
        assert impl_parents == {"CouponAwardSendService", "RedPacketAwardSendService"}


class TestChainGraphBuild:
    async def test_endpoint_chain_includes_downstream(self, db_session, seeded_symbols):
        """接口方法入口的链路图应包含实现方法及其下游节点 + implements 边"""
        from app.models import ApiEndpoint

        iface_method = seeded_symbols["iface_method"]
        db_session.add(ApiEndpoint(
            repo_id=1, symbol_id=iface_method.id, http_method="RPC",
            route_path="/dubbo/IExampleService/createExample",
            framework="dubbo_rpc", class_name="IExampleService",
        ))
        await db_session.commit()

        endpoint = (await db_session.execute(
            __import__("sqlalchemy").select(ApiEndpoint)
        )).scalars().first()

        service = ChainService(db_session)
        graph = await service.build_chain_graph(endpoint.id)

        assert graph is not None
        node_ids = {n.id for n in graph.nodes}
        # 入口接口方法 + 实现方法 + 下游节点都在图中
        assert f"sym_{seeded_symbols['iface_method'].id}" in node_ids
        assert f"sym_{seeded_symbols['impl_method'].id}" in node_ids
        assert f"sym_{seeded_symbols['repo_iface'].id}" in node_ids
        # 存在 implements 边 接口 -> 实现
        impl_edges = [e for e in graph.edges if e.call_type == "implements"]
        assert len(impl_edges) == 1
        assert impl_edges[0].source == f"sym_{seeded_symbols['iface_method'].id}"
        assert impl_edges[0].target == f"sym_{seeded_symbols['impl_method'].id}"
        # 存在实现方法的下游调用边
        assert any(e.call_type != "implements" for e in graph.edges)

    async def test_symbol_chain_graph_from_interface_method(self, db_session, seeded_symbols):
        """从接口方法符号直接构建链路图同样跳转到实现"""
        service = ChainService(db_session)
        graph = await service.build_symbol_chain_graph(seeded_symbols["iface_method"].id, 1)
        assert graph is not None
        node_ids = {n.id for n in graph.nodes}
        assert f"sym_{seeded_symbols['impl_method'].id}" in node_ids
        assert any(e.call_type == "implements" for e in graph.edges)


class TestAccessorAggregation:
    """accessor 调用边聚合为属性读写聚合节点"""

    @pytest.fixture
    async def accessor_seeded(self, db_session):
        """实现方法 + 被调用的多个 setter/getter + accessor 调用边"""
        from app.models import Symbol, CallEdge

        symbols = [
            Symbol(repo_id=1, name="IExampleService", kind="interface",
                   file_path="api/IExampleService.java", start_line=1, end_line=10),
            Symbol(repo_id=1, name="createExample", kind="abstract_method",
                   file_path="api/IExampleService.java", start_line=5, end_line=5,
                   parent_name="IExampleService"),
            Symbol(repo_id=1, name="ExampleAppService", kind="class",
                   file_path="app/ExampleAppService.java", start_line=1, end_line=100,
                   implements_list="IExampleService"),
            Symbol(repo_id=1, name="createExample", kind="method",
                   file_path="app/ExampleAppService.java", start_line=50, end_line=80,
                   parent_name="ExampleAppService"),
            Symbol(repo_id=1, name="Activity", kind="class",
                   file_path="domain/Activity.java", start_line=1, end_line=60),
            Symbol(repo_id=1, name="setActivityName", kind="method",
                   file_path="domain/Activity.java", start_line=30, end_line=30,
                   parent_name="Activity"),
            Symbol(repo_id=1, name="setActivityDesc", kind="method",
                   file_path="domain/Activity.java", start_line=31, end_line=31,
                   parent_name="Activity"),
            Symbol(repo_id=1, name="getActivityName", kind="method",
                   file_path="domain/Activity.java", start_line=32, end_line=32,
                   parent_name="Activity"),
        ]
        db_session.add_all(symbols)
        await db_session.flush()

        impl = next(s for s in symbols if s.parent_name == "ExampleAppService")
        setters = [s for s in symbols if s.name.startswith("set")]
        getter = next(s for s in symbols if s.name.startswith("get"))
        for setter in setters:
            db_session.add(CallEdge(repo_id=1, caller_id=impl.id, callee_id=setter.id,
                                    call_type="accessor"))
        db_session.add(CallEdge(repo_id=1, caller_id=impl.id, callee_id=getter.id,
                                call_type="accessor"))
        await db_session.commit()

        return {"impl": impl, "setters": setters, "getter": getter}

    async def test_accessors_aggregated_per_class(self, db_session, accessor_seeded):
        """同一调用方对同一类的读/写访问器合并为单个聚合节点，下钻明细分组展示"""
        service = ChainService(db_session)
        graph = await service.build_symbol_chain_graph(accessor_seeded["impl"].id, 1)

        agg_nodes = [n for n in graph.nodes if n.type == "aggregate"]

        # 2 个 setter + 1 个 getter -> 单个读/写合并聚合节点（去重后 2 个字段）
        assert len(agg_nodes) == 1
        agg = agg_nodes[0]
        assert "属性读写" in agg.name
        assert "×2" in agg.name

        # 下钻明细（code_snippet）为结构化 JSON：字段 + 读/写标记
        import json as _json
        detail = _json.loads(agg.code_snippet)
        by_field = {d["field"]: d for d in detail}
        assert set(by_field) == {"activityName", "activityDesc"}
        assert by_field["activityName"]["write"] is True
        assert by_field["activityName"]["read"] is True   # getActivityName
        assert by_field["activityDesc"]["write"] is True
        assert by_field["activityDesc"]["read"] is False

        # 原始 setter/getter 不再作为独立节点渲染
        node_ids = {n.id for n in graph.nodes}
        for s in accessor_seeded["setters"]:
            assert f"sym_{s.id}" not in node_ids
        assert f"sym_{accessor_seeded['getter'].id}" not in node_ids

        # 合并后单条聚合边: caller -> 聚合节点, call_type=accessor, label 含读写计数
        agg_edges = [e for e in graph.edges if e.call_type == "accessor"]
        assert len(agg_edges) == 1
        assert agg_edges[0].source == f"sym_{accessor_seeded['impl'].id}"
        assert "写2" in (agg_edges[0].label or "")

    def test_parse_class_fields_extracts_type_and_desc(self):
        """类源码字段解析：Javadoc/Swagger 注解 -> 描述，声明 -> 类型"""
        source = """
public class Activity {
    /** 活动名称 */
    private String activityName;

    // 活动状态
    private Integer state;

    @ApiModelProperty(value = "总库存")
    private Long totalStock;

    @Schema(description = "开始时间")
    private LocalDateTime startTime;

    private Map<String, List<Long>> ruleConfig;
}
"""
        fields = ChainService._parse_class_fields(source)
        assert fields["activityName"] == {"type": "String", "desc": "活动名称"}
        assert fields["state"] == {"type": "Integer", "desc": "活动状态"}
        assert fields["totalStock"] == {"type": "Long", "desc": "总库存"}
        assert fields["startTime"] == {"type": "LocalDateTime", "desc": "开始时间"}
        # 泛型类型完整保留
        assert fields["ruleConfig"]["type"] == "Map<String, List<Long>>"
        assert fields["ruleConfig"]["desc"] is None

    def test_extract_javadoc_all_forms(self):
        """Javadoc 提取（javalang documentation 原文 -> 首段描述）"""
        from app.core.parser.java_dual_engine_parser import JavaParserEngine
        jp = JavaParserEngine()

        # 多行 Javadoc：取首段描述，@param 前截断
        doc = """/**
 * 创建活动
 * @param dto 创建参数
 * @return 活动详情
 */"""
        assert jp._extract_doc_description(doc) == "创建活动"

        # 单行 Javadoc
        assert jp._extract_doc_description("/** 单行说明 */") == "单行说明"

        # 类注释
        assert jp._extract_doc_description("/**\n * 活动领域 RPC 接口\n */") == "活动领域 RPC 接口"

        # 无注释 / 空描述
        assert jp._extract_doc_description(None) is None
        assert jp._extract_doc_description("/** @param x 参数 */") is None

    async def test_mixed_usage_accessor_kept(self, db_session, accessor_seeded):
        """被非 accessor 边同时引用的方法不折叠（多用途符号保留原节点）"""
        from app.models import CallEdge
        getter = accessor_seeded["getter"]
        impl = accessor_seeded["impl"]
        db_session.add(CallEdge(repo_id=1, caller_id=impl.id, callee_id=getter.id,
                                call_type="virtual"))
        await db_session.commit()

        service = ChainService(db_session)
        graph = await service.build_symbol_chain_graph(impl.id, 1)

        node_ids = {n.id for n in graph.nodes}
        # getter 同时被 virtual 边引用：保留原始节点
        assert f"sym_{getter.id}" in node_ids


class TestNoiseFiltering:
    """接口核心链路的噪音边过滤：构造器/日志/枚举转换"""

    @pytest.fixture
    async def noise_seeded(self, db_session):
        """调用方 + 噪音被调方（构造器/日志/枚举转换） + 业务被调方"""
        from app.models import Symbol, CallEdge

        symbols = [
            Symbol(repo_id=1, name="AwardAppService", kind="class",
                   file_path="app/AwardAppService.java", start_line=1, end_line=100),
            Symbol(repo_id=1, name="sendAward", kind="method",
                   file_path="app/AwardAppService.java", start_line=50, end_line=80,
                   parent_name="AwardAppService"),
            Symbol(repo_id=1, name="<init>", kind="method",
                   file_path="domain/BizException.java", start_line=10, end_line=10,
                   parent_name="BizException"),
            Symbol(repo_id=1, name="info", kind="method",
                   file_path="common/Result.java", start_line=20, end_line=20,
                   parent_name="Result"),
            Symbol(repo_id=1, name="of", kind="method",
                   file_path="enums/AwardTypeEnum.java", start_line=8, end_line=8,
                   parent_name="AwardTypeEnum"),
            Symbol(repo_id=1, name="send", kind="method",
                   file_path="domain/PointAwardSendService.java", start_line=30, end_line=50,
                   parent_name="PointAwardSendService"),
        ]
        db_session.add_all(symbols)
        await db_session.flush()

        caller = symbols[1]
        edges = [
            CallEdge(repo_id=1, caller_id=caller.id, callee_id=symbols[2].id, call_type="constructor"),
            CallEdge(repo_id=1, caller_id=caller.id, callee_id=symbols[3].id, call_type="virtual"),
            CallEdge(repo_id=1, caller_id=caller.id, callee_id=symbols[4].id, call_type="static"),
            CallEdge(repo_id=1, caller_id=caller.id, callee_id=symbols[5].id, call_type="virtual"),
        ]
        db_session.add_all(edges)
        await db_session.commit()
        return {"caller": caller, "symbols": symbols}

    async def test_noise_edges_filtered(self, db_session, noise_seeded):
        """构造器/日志/枚举转换边被剔除，业务方法保留"""
        service = ChainService(db_session)
        graph = await service.build_symbol_chain_graph(noise_seeded["caller"].id, 1)

        names = {n.name for n in graph.nodes}
        # 噪音节点剔除
        assert "<init>" not in names
        assert "info" not in names
        assert "of" not in names
        # 业务方法保留
        assert "send" in names
        # 无 constructor 边
        assert all(e.call_type != "constructor" for e in graph.edges)


class TestReceiverTypeResolution:
    """调用图构建：按接收者字段声明类型解析 obj.method() 调用"""

    @staticmethod
    def _java_symbols() -> list[dict]:
        return [
            # 接口 + 两个实现类（每个实现类一个 send 方法）
            {"name": "IAwardSendService", "kind": "interface", "language": "java",
             "file_path": "api/IAwardSendService.java"},
            {"name": "CouponAwardSendService", "kind": "class", "language": "java",
             "file_path": "app/CouponAwardSendService.java", "implements_list": "IAwardSendService"},
            {"name": "sendAward", "kind": "method", "language": "java", "start_line": 10,
             "file_path": "app/CouponAwardSendService.java", "parent_name": "CouponAwardSendService"},
            {"name": "send", "kind": "method", "language": "java", "start_line": 20,
             "file_path": "app/CouponAwardSendService.java", "parent_name": "CouponAwardSendService"},
            {"name": "RedPacketAwardSendService", "kind": "class", "language": "java",
             "file_path": "app/RedPacketAwardSendService.java", "implements_list": "IAwardSendService"},
            {"name": "sendAward", "kind": "method", "language": "java", "start_line": 10,
             "file_path": "app/RedPacketAwardSendService.java", "parent_name": "RedPacketAwardSendService"},
            {"name": "send", "kind": "method", "language": "java", "start_line": 20,
             "file_path": "app/RedPacketAwardSendService.java", "parent_name": "RedPacketAwardSendService"},
            # 普通类及其方法
            {"name": "ActivityAssembler", "kind": "class", "language": "java",
             "file_path": "app/ActivityAssembler.java"},
            {"name": "toDTO", "kind": "method", "language": "java", "start_line": 20,
             "file_path": "app/ActivityAssembler.java", "parent_name": "ActivityAssembler"},
            # 调用方：字段 awardSendService 类型为接口
            {"name": "AwardAppService", "kind": "class", "language": "java",
             "file_path": "app/AwardAppService.java"},
            {"name": "awardSendService", "kind": "field", "language": "java",
             "file_path": "app/AwardAppService.java", "parent_name": "AwardAppService",
             "signature": "IAwardSendService:awardSendService"},
            {"name": "assembler", "kind": "field", "language": "java",
             "file_path": "app/AwardAppService.java", "parent_name": "AwardAppService",
             "signature": "ActivityAssembler:assembler"},
        ]

    def test_interface_receiver_resolves_all_impls(self):
        """接口类型接收者：每个实现类的同名方法都解析出来"""
        builder = CallGraphBuilder(db=None)
        index = builder._build_java_type_index(self._java_symbols())
        caller = {"name": "send", "kind": "method", "language": "java",
                  "parent_name": "AwardAppService", "file_path": "app/AwardAppService.java"}
        callees = builder._resolve_receiver_callees(caller, "awardSendService", "sendAward", index)
        assert callees is not None
        assert {c["parent_name"] for c in callees} == {
            "CouponAwardSendService", "RedPacketAwardSendService"}

    def test_class_receiver_resolves_class_method(self):
        """普通类接收者：只定位该类的方法"""
        builder = CallGraphBuilder(db=None)
        index = builder._build_java_type_index(self._java_symbols())
        caller = {"name": "send", "kind": "method", "language": "java",
                  "parent_name": "AwardAppService", "file_path": "app/AwardAppService.java"}
        callees = builder._resolve_receiver_callees(caller, "assembler", "toDTO", index)
        assert callees is not None
        assert [c["parent_name"] for c in callees] == ["ActivityAssembler"]

    def test_unknown_receiver_returns_none(self):
        """未知接收者（本地变量等）返回 None，走通用回退"""
        builder = CallGraphBuilder(db=None)
        index = builder._build_java_type_index(self._java_symbols())
        caller = {"name": "send", "kind": "method", "language": "java",
                  "parent_name": "AwardAppService", "file_path": "app/AwardAppService.java"}
        assert builder._resolve_receiver_callees(caller, "localVar", "toDTO", index) is None

    def test_local_variable_receiver_resolves_declared_type(self):
        """局部变量接收者：从方法体声明推断类型（如工厂返回的接口变量）"""
        builder = CallGraphBuilder(db=None)
        index = builder._build_java_type_index(self._java_symbols())
        caller = {"name": "sendAward", "kind": "method", "language": "java",
                  "parent_name": "AwardAppService", "file_path": "app/AwardAppService.java",
                  "code_snippet": """
        public boolean sendAward(Long userId) {
            IAwardSendService sendService = awardSendFactory.getSendService(awardType);
            return sendService.send(userId, awardId, activityId);
        }
        """}
        callees = builder._resolve_receiver_callees(caller, "sendService", "send", index)
        assert callees is not None
        # 接口的所有实现类方法都解析出来
        assert {c["parent_name"] for c in callees} == {
            "CouponAwardSendService", "RedPacketAwardSendService"}
