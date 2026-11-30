from datetime import datetime
from pydantic import BaseModel
from typing import Optional


# ===== Repo =====
class RepoCreate(BaseModel):
    git_url: str
    branch: str = "main"
    name: Optional[str] = None
    # 私有仓库认证
    auth_type: str = "none"  # none / token（SSH 地址走本机密钥，无需填写）
    auth_username: Optional[str] = None
    auth_token: Optional[str] = None


class RepoResponse(BaseModel):
    id: int
    name: str
    git_url: str
    branch: str
    local_path: Optional[str] = None
    language: Optional[str] = None
    status: str
    progress: int
    api_count: int
    error_message: Optional[str] = None
    analysis_commit: Optional[str] = None
    analysis_engines: Optional[str] = None
    analysis_id: Optional[str] = None
    auth_type: str = "none"  # 不返回 auth_token，避免泄漏
    created_by: Optional[int] = None
    my_perm: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ===== Symbol =====
class SymbolResponse(BaseModel):
    id: int
    repo_id: int
    name: str
    kind: str
    file_path: str
    start_line: int
    end_line: int
    code_snippet: Optional[str] = None
    language: Optional[str] = None
    parent_name: Optional[str] = None
    annotations: Optional[str] = None
    modifiers: Optional[str] = None
    implements_list: Optional[str] = None
    extends_name: Optional[str] = None
    framework_tags: Optional[str] = None
    bean_name: Optional[str] = None
    signature: Optional[str] = None

    model_config = {"from_attributes": True}


# ===== CallEdge =====
class CallEdgeResponse(BaseModel):
    id: int
    repo_id: int
    caller_id: int
    callee_id: int
    call_type: str
    label: Optional[str] = None

    model_config = {"from_attributes": True}


# ===== ApiEndpoint =====
class ApiEndpointResponse(BaseModel):
    core_module: Optional[str] = None
    id: int
    repo_id: int
    symbol_id: int
    http_method: Optional[str] = None
    route_path: Optional[str] = None
    description: Optional[str] = None
    framework: Optional[str] = None
    bean_name: Optional[str] = None
    class_name: Optional[str] = None

    model_config = {"from_attributes": True}


# ===== Chain =====
class ChainNode(BaseModel):
    id: str
    type: str  # api | service | dao | util | external | interface | mapper | feign | aggregate
    name: str
    file_path: str
    start_line: int
    end_line: int
    code_snippet: Optional[str] = None
    annotations: Optional[str] = None
    framework_tags: Optional[str] = None
    implements_list: Optional[str] = None
    extends_name: Optional[str] = None
    signature: Optional[str] = None
    unresolved_calls: Optional[list[dict]] = None
    branch_conditions: Optional[list[dict]] = None  # if/case 分支条件（规则逻辑）
    description: Optional[str] = None  # Javadoc/docstring 提取的方法功能说明
    call_condition: Optional[str] = None  # 该调用点的执行条件（多调用点实例节点，如 "L261 if ... › try"）


class ChainEdge(BaseModel):
    sites: list[dict] = []
    source: str
    target: str
    call_type: str  # direct | conditional | async | spring_di | mybatis | spring_feign | strategy_impl
    label: Optional[str] = None


class ChainGraphResponse(BaseModel):
    analysis_id: Optional[str] = None
    analysis_commit: Optional[str] = None
    has_deeper: bool = False
    depth_limited: bool = False
    node_limited: bool = False
    nodes: list[ChainNode]
    edges: list[ChainEdge]


# ===== Chat =====
class ChatRequest(BaseModel):
    question: str
    api_endpoint_id: int
    history: list[dict] = []
    conversation_id: Optional[int] = None


class ChatMessage(BaseModel):
    role: str
    content: str


# ===== Conversation =====
class ConversationCreate(BaseModel):
    api_endpoint_id: Optional[int] = None
    repo_id: Optional[int] = None
    title: Optional[str] = None


class ConversationResponse(BaseModel):
    id: int
    title: Optional[str] = None
    api_endpoint_id: Optional[int] = None
    repo_id: Optional[int] = None
    is_active: bool
    summary: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    # 会话所属接口的可读标识（如 "GET /api/foo"），仅列表/详情接口填充，
    # 用于前端区分不同接口下的历史会话
    api_endpoint_label: Optional[str] = None

    model_config = {"from_attributes": True}


class ChatMessageRecordResponse(BaseModel):
    id: int
    conversation_id: int
    role: str
    content: str
    feedback: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class ChatMessageFeedback(BaseModel):
    message_id: int
    feedback: str  # positive / negative


class ConversationDetailResponse(ConversationResponse):
    messages: list[ChatMessageRecordResponse] = []


# ===== Wiki =====
class WikiGenerateRequest(BaseModel):
    api_endpoint_id: int


class WikiResponse(BaseModel):
    id: int
    repo_id: int
    api_endpoint_id: int
    content: str
    version: int

    model_config = {"from_attributes": True}


# ===== Architecture =====
class ArchitectureAnalyzeRequest(BaseModel):
    repo_ids: list[int]


class RepoProgressItem(BaseModel):
    id: int
    name: str
    status: str
    progress: int
    error_message: Optional[str] = None


# ===== CategoryNode =====
class CategoryNodeCreate(BaseModel):
    name: str
    description: Optional[str] = None
    type: str = "folder"  # folder | repo
    parent_id: Optional[int] = None
    git_url: Optional[str] = None
    branch: Optional[str] = None
    repo_id: Optional[int] = None
    api_endpoint_id: Optional[int] = None
    sort_order: int = 0


class CategoryNodeUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    git_url: Optional[str] = None
    branch: Optional[str] = None
    repo_id: Optional[int] = None
    api_endpoint_id: Optional[int] = None
    sort_order: Optional[int] = None


class CategoryNodeResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    type: str
    parent_id: Optional[int] = None
    level: int
    sort_order: int
    git_url: Optional[str] = None
    branch: Optional[str] = None
    repo_id: Optional[int] = None
    api_endpoint_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    children: list["CategoryNodeResponse"] = []

    model_config = {"from_attributes": True}


class CategoryNodeFlatResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    type: str
    parent_id: Optional[int] = None
    level: int
    sort_order: int
    git_url: Optional[str] = None
    branch: Optional[str] = None
    repo_id: Optional[int] = None
    api_endpoint_id: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


# ===== 用户 / 认证 =====
class LoginRequest(BaseModel):
    username: str
    password: str


class UserResponse(BaseModel):
    id: int
    username: str
    display_name: str
    email: Optional[str] = None
    dept_id: Optional[int] = None
    is_admin: bool
    is_active: bool
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class UserBriefResponse(BaseModel):
    """分享目标选择用：不含敏感字段"""
    id: int
    username: str
    display_name: str
    dept_id: Optional[int] = None

    model_config = {"from_attributes": True}


class LoginResponse(BaseModel):
    access_token: str
    user: UserResponse


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class UserCreate(BaseModel):
    username: str
    password: str
    display_name: str
    email: Optional[str] = None
    dept_id: Optional[int] = None
    is_admin: bool = False


class UserUpdate(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None
    dept_id: Optional[int] = None
    is_admin: Optional[bool] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None  # 重置密码


# ===== 组织 / 部门 =====
class OrganizationCreate(BaseModel):
    name: str
    code: Optional[str] = None


class OrganizationUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = None


class OrganizationResponse(BaseModel):
    id: int
    name: str
    code: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class DepartmentCreate(BaseModel):
    org_id: int
    parent_id: Optional[int] = None
    name: str


class DepartmentUpdate(BaseModel):
    name: Optional[str] = None
    parent_id: Optional[int] = None


class DepartmentResponse(BaseModel):
    id: int
    org_id: int
    parent_id: Optional[int] = None
    name: str
    children: list["DepartmentResponse"] = []

    model_config = {"from_attributes": True}


# ===== 用户组 =====
class RoleCreate(BaseModel):
    name: str
    description: Optional[str] = None


class RoleUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None


class RoleResponse(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    member_count: int = 0
    created_at: Optional[datetime] = None


class RoleMembersUpdate(BaseModel):
    user_ids: list[int]


# ===== 分享 =====
class ShareItem(BaseModel):
    target_type: str  # org / dept / role / user
    target_id: int
    perm_level: str  # viewer / editor / manager


class ShareResponse(ShareItem):
    target_name: Optional[str] = None


class MyPermResponse(BaseModel):
    perm_level: Optional[str] = None


# ===== 统计 =====
class TokenSummaryResponse(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0


class StatsOverviewResponse(BaseModel):
    repo_total: int
    repo_completed: int
    api_total: int
    wiki_total: int
    conversation_total: int
    message_total: int
    question_total: int
    operation_total: int
    token: TokenSummaryResponse


class TokenSceneResponse(BaseModel):
    scene: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    calls: int


class StatsTrendItem(BaseModel):
    date: str
    operations: int = 0
    questions: int = 0
    tokens: int = 0


class StatsTrendsResponse(BaseModel):
    days: int
    items: list[StatsTrendItem]
    token_by_scene: list[TokenSceneResponse]


class OperationLogResponse(BaseModel):
    id: int
    action: str
    repo_id: Optional[int] = None
    api_endpoint_id: Optional[int] = None
    detail: Optional[str] = None
    created_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class OperationLogListResponse(BaseModel):
    total: int
    page: int
    page_size: int
    items: list[OperationLogResponse]


class FeatureFlowAnalyzeRequest(BaseModel):
    """功能流程切片分析请求"""
    repo_ids: list[int]
    query: str
    anchor_limit: int = 3
