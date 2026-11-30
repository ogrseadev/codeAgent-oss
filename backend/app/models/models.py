from sqlalchemy import Column, Integer, String, DateTime, Text, Enum as SQLEnum, ForeignKey, Boolean, UniqueConstraint, Index, LargeBinary
from sqlalchemy.sql import func
from app.models.database import Base
import enum


class RepoStatus(str, enum.Enum):
    PENDING = "pending"
    CLONING = "cloning"
    PARSING = "parsing"
    COMPLETED = "completed"
    FAILED = "failed"


class Repo(Base):
    __tablename__ = "repos"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, comment="仓库名称")
    git_url = Column(String(1024), nullable=False, comment="Git 仓库 URL")
    branch = Column(String(255), default="main", comment="分支")
    local_path = Column(String(1024), nullable=True, comment="本地存储路径")
    language = Column(String(50), nullable=True, comment="主要语言")
    status = Column(String(20), default=RepoStatus.PENDING, comment="解析状态")
    progress = Column(Integer, default=0, comment="解析进度 0-100")
    api_count = Column(Integer, default=0, comment="接口数量")
    error_message = Column(Text, nullable=True, comment="错误信息")
    analysis_commit = Column(String(64), nullable=True)
    analysis_engines = Column(Text, nullable=True)
    analysis_id = Column(String(32), nullable=True)
    # --- 私有仓库认证 ---
    auth_type = Column(String(20), default="none", comment="认证方式: none/token（SSH 走本机密钥）")
    auth_username = Column(String(255), nullable=True, comment="认证用户名（GitHub 填 git 或留空）")
    auth_token = Column(String(1024), nullable=True, comment="访问令牌（Personal Access Token）")
    created_by = Column(Integer, nullable=True, index=True, comment="创建者用户 ID，空为无主")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class FileParseCache(Base):
    __tablename__ = "file_parse_cache"
    repo_id = Column(Integer, primary_key=True)
    path = Column(String(1024), primary_key=True)
    digest = Column(String(64), nullable=False)
    payload = Column(LargeBinary, nullable=False)
    calls = Column(LargeBinary, nullable=False)


class FlowBinding(Base):
    __tablename__ = "flow_bindings"
    __table_args__ = (Index("ix_flow_binding_channel", "transport", "channel", "direction"),)
    id = Column(Integer, primary_key=True)
    repo_id = Column(Integer, nullable=False, index=True)
    symbol_id = Column(Integer, nullable=False, index=True)
    transport = Column(String(32), nullable=False)
    channel = Column(String(255), nullable=False)
    direction = Column(String(8), nullable=False)
    line = Column(Integer, nullable=False)
    evidence = Column(String(255), nullable=False)


class CoreEntry(Base):
    __tablename__ = "core_entries"
    repo_id = Column(Integer, primary_key=True)
    entry_key = Column(String(64), primary_key=True)
    module = Column(String(120), nullable=False)


class Symbol(Base):
    __tablename__ = "symbols"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True, comment="仓库 ID")
    name = Column(String(255), nullable=False, comment="符号名称")
    kind = Column(String(50), nullable=False, comment="符号类型: function/class/method/interface/enum")
    file_path = Column(String(1024), nullable=False, comment="文件路径")
    start_line = Column(Integer, nullable=False)
    end_line = Column(Integer, nullable=False)
    code_snippet = Column(Text, nullable=True, comment="代码片段")
    language = Column(String(50), nullable=True)
    parent_name = Column(String(255), nullable=True, comment="父级类名")
    # --- 新增: Java 深度分析字段 ---
    annotations = Column(Text, nullable=True, comment="注解列表, 逗号分隔: @RestController,@Service")
    modifiers = Column(String(255), nullable=True, comment="修饰符: public,static,abstract 等")
    implements_list = Column(Text, nullable=True, comment="实现的接口列表, 逗号分隔")
    extends_name = Column(String(255), nullable=True, comment="继承的父类名")
    framework_tags = Column(String(512), nullable=True, comment="框架标签: spring_controller,mybatis_mapper 等")
    bean_name = Column(String(255), nullable=True, comment="Spring Bean 名称")
    signature = Column(Text, nullable=True, comment="方法签名, 如: getUser(Long):User")
    unresolved_calls = Column(Text, nullable=True)
    branch_conditions = Column(Text, nullable=True, comment="分支条件 JSON 数组（Spoon 提取的 if/case 规则逻辑）")
    description = Column(Text, nullable=True, comment="Javadoc/文档注释提取的类或方法说明")
    created_at = Column(DateTime, server_default=func.now())


class CallEdge(Base):
    __tablename__ = "call_edges"
    __table_args__ = (Index("ix_call_edges_repo_caller", "repo_id", "caller_id"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True)
    caller_id = Column(Integer, nullable=False, comment="调用方符号 ID")
    callee_id = Column(Integer, nullable=False, comment="被调用方符号 ID")
    call_type = Column(String(20), default="direct", comment="调用类型: direct/conditional/async/spring_di/mybatis")
    label = Column(String(255), nullable=True, comment="调用标签, 如 Bean 名、Mapper 方法名")
    call_site_line = Column(Integer, nullable=True, comment="调用点在调用方源码中的行号（同一 callee 多次调用区分）")
    condition = Column(String(512), nullable=True, comment="调用条件描述（if/elif/else/try 上下文拼接）")
    created_at = Column(DateTime, server_default=func.now())


class ApiEndpoint(Base):
    __tablename__ = "api_endpoints"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True)
    symbol_id = Column(Integer, nullable=False, comment="关联符号 ID")
    http_method = Column(String(10), nullable=True, comment="HTTP 方法")
    route_path = Column(String(512), nullable=True, comment="路由路径")
    description = Column(Text, nullable=True, comment="接口描述")
    # --- 新增: Java 框架扩展字段 ---
    framework = Column(String(50), nullable=True, comment="来源框架: spring_mvc/feign/mybatis")
    bean_name = Column(String(255), nullable=True, comment="对应 Bean 名称")
    class_name = Column(String(255), nullable=True, comment="Controller/Mapper 类名")
    created_at = Column(DateTime, server_default=func.now())


class WikiDocument(Base):
    __tablename__ = "wiki_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True)
    api_endpoint_id = Column(Integer, nullable=False, comment="关联接口 ID")
    content = Column(Text, nullable=False, comment="Markdown 文档内容")
    version = Column(Integer, default=1, comment="文档版本")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ArchitectureAnalysis(Base):
    """仓库架构分析结果（领域架构图 / 数据流向图）"""
    __tablename__ = "architecture_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_ids = Column(String(255), nullable=False, index=True, comment="参与分析的仓库 ID 列表, 逗号分隔, 升序")
    graph_type = Column(String(20), nullable=False, comment="architecture / dataflow")
    graph_json = Column(Text, nullable=False, comment="ReactFlow 节点+边 JSON")
    summary = Column(Text, nullable=True, comment="LLM 生成的架构/数据流摘要")
    version = Column(Integer, default=1, comment="文档版本")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class FeatureFlow(Base):
    """功能流程切片结果（路线4：功能描述 -> 入口锚点 -> 前向切片 -> LLM 叙事）"""
    __tablename__ = "feature_flows"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_ids = Column(String(255), nullable=False, index=True, comment="参与分析的仓库 ID 列表, 逗号分隔, 升序")
    query = Column(String(512), nullable=False, comment="功能描述（用户输入）")
    title = Column(String(255), nullable=True, comment="LLM 归纳的功能名称")
    anchors_json = Column(Text, nullable=False, comment="匹配到的入口锚点 JSON")
    slice_json = Column(Text, nullable=False, comment="切片子图 JSON（节点/边/模块/模块交互）")
    narrative_json = Column(Text, nullable=True, comment="LLM 结构化叙事 JSON（阶段/数据流/模块交互说明）")
    version = Column(Integer, default=1, comment="同一 query 的分析版本")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class CrossRepoCallSite(Base):
    """跨仓库调用点（解析阶段产出，分析时与目标仓库 ApiEndpoint 匹配）"""
    __tablename__ = "cross_repo_call_sites"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True, comment="发起调用的仓库 ID")
    symbol_id = Column(Integer, nullable=False, comment="发起调用的符号 ID")
    client_type = Column(String(30), nullable=False, comment="feign / rest_template / web_client / okhttp")
    target_service = Column(String(255), nullable=True, comment="目标服务名 (Feign name / URL host)")
    target_path = Column(String(512), nullable=True, comment="目标路径模式")
    created_at = Column(DateTime, server_default=func.now())


class Conversation(Base):
    """对话会话"""
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(255), nullable=True, comment="会话标题")
    api_endpoint_id = Column(Integer, nullable=True, index=True, comment="关联 API 接口 ID")
    repo_id = Column(Integer, nullable=True, index=True, comment="关联仓库 ID")
    is_active = Column(Boolean, default=True, comment="是否活跃")
    summary = Column(Text, nullable=True, comment="会话摘要（自进化用）")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class CategoryNode(Base):
    """分类树节点（支持最多5级目录）"""
    __tablename__ = "category_nodes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, comment="节点名称")
    description = Column(Text, nullable=True, comment="节点描述")
    type = Column(String(20), nullable=False, default="folder", comment="类型: folder / repo")
    parent_id = Column(Integer, nullable=True, index=True, comment="父节点 ID，顶级为 null")
    level = Column(Integer, nullable=False, default=1, comment="层级深度 1-5")
    sort_order = Column(Integer, default=0, comment="同级排序序号")
    git_url = Column(String(1024), nullable=True, comment="Git 仓库地址")
    branch = Column(String(255), nullable=True, comment="分支")
    repo_id = Column(Integer, nullable=True, comment="绑定的仓库 ID（解析后自动填充）")
    api_endpoint_id = Column(Integer, nullable=True, comment="绑定的接口 ID（选填）")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ChatMessageRecord(Base):
    """对话消息持久化记录"""
    __tablename__ = "chat_message_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, nullable=False, index=True, comment="所属会话 ID")
    role = Column(String(20), nullable=False, comment="角色: user/assistant/system")
    content = Column(Text, nullable=False, comment="消息内容")
    feedback = Column(String(20), nullable=True, comment="用户反馈: positive/negative")
    created_at = Column(DateTime, server_default=func.now())


# ===== 用户 / 组织 / 权限 =====

class User(Base):
    """用户"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), nullable=False, unique=True, comment="登录名")
    password_hash = Column(String(255), nullable=False, comment="bcrypt 哈希")
    display_name = Column(String(64), nullable=False, comment="显示名")
    email = Column(String(255), nullable=True, comment="邮箱")
    dept_id = Column(Integer, nullable=True, index=True, comment="所属部门 ID")
    is_admin = Column(Boolean, default=False, comment="系统管理员")
    is_active = Column(Boolean, default=True, comment="启用状态")
    created_at = Column(DateTime, server_default=func.now())


class Organization(Base):
    """组织（公司/事业部）"""
    __tablename__ = "organizations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, comment="组织名称")
    code = Column(String(64), nullable=True, comment="组织编码")
    created_at = Column(DateTime, server_default=func.now())


class Department(Base):
    """部门（树形多级，挂在组织下）"""
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    org_id = Column(Integer, nullable=False, index=True, comment="所属组织 ID")
    parent_id = Column(Integer, nullable=True, index=True, comment="父部门 ID，顶级为空")
    name = Column(String(255), nullable=False, comment="部门名称")
    created_at = Column(DateTime, server_default=func.now())


class Role(Base):
    """自定义用户组（分享目标之一）"""
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, comment="用户组名称")
    description = Column(String(512), nullable=True, comment="描述")
    created_at = Column(DateTime, server_default=func.now())


class RoleMember(Base):
    """用户组成员（多对多）"""
    __tablename__ = "role_members"

    id = Column(Integer, primary_key=True, autoincrement=True)
    role_id = Column(Integer, nullable=False, index=True, comment="用户组 ID")
    user_id = Column(Integer, nullable=False, index=True, comment="用户 ID")
    __table_args__ = (
        UniqueConstraint("role_id", "user_id", name="uq_role_member"),
    )


class ShareTargetType(str, enum.Enum):
    ORG = "org"
    DEPT = "dept"
    ROLE = "role"
    USER = "user"


class PermLevel(str, enum.Enum):
    VIEWER = "viewer"
    EDITOR = "editor"
    MANAGER = "manager"


class RepoShare(Base):
    """项目分享记录"""
    __tablename__ = "repo_shares"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True, comment="项目 ID")
    # target_type/perm_level 用 String 存储（值已在 schema 层校验），避免 SQLEnum 按成员名存储的坑
    target_type = Column(String(10), nullable=False, comment="目标类型: org/dept/role/user")
    target_id = Column(Integer, nullable=False, comment="目标 ID")
    perm_level = Column(String(10), nullable=False, comment="权限级别: viewer/editor/manager")
    created_by = Column(Integer, nullable=True, comment="分享人用户 ID")
    created_at = Column(DateTime, server_default=func.now())


class OperationLog(Base):
    """用户操作日志（统计用）"""
    __tablename__ = "operation_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    action = Column(String(50), nullable=False, index=True, comment="操作类型: repo_create/repo_delete/parse_trigger/wiki_generate/chat_message/endpoint_view/chain_analyze")
    repo_id = Column(Integer, nullable=True, index=True, comment="关联仓库 ID")
    api_endpoint_id = Column(Integer, nullable=True, index=True, comment="关联接口 ID")
    detail = Column(String(512), nullable=True, comment="操作描述")
    created_at = Column(DateTime, server_default=func.now(), index=True)


class LlmUsageRecord(Base):
    """LLM 调用 Token 消耗记录（统计用）"""
    __tablename__ = "llm_usage_records"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scene = Column(String(50), nullable=False, index=True, comment="调用场景: chat/wiki_generate/chain_analyze/summary")
    model = Column(String(100), nullable=True, comment="模型名称")
    prompt_tokens = Column(Integer, default=0, comment="输入 Token")
    completion_tokens = Column(Integer, default=0, comment="输出 Token")
    total_tokens = Column(Integer, default=0, comment="总 Token")
    created_at = Column(DateTime, server_default=func.now(), index=True)
