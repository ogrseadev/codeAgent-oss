from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    """应用配置"""

    # 应用
    APP_NAME: str = "AI Code Reader"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = False

    # 数据库
    DATABASE_URL: str = "sqlite:///./codeagent.db"

    # 认证
    AUTH_SECRET: str = "change-me-in-production"
    AUTH_TOKEN_EXPIRE_HOURS: int = 24

    # CORS：逗号分隔的允许来源，留空表示使用安全默认值（仅本机开发端口）
    CORS_ORIGINS: str = ""

    # 限流
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 120          # 全局默认：每个 IP 每分钟请求数
    RATE_LIMIT_AUTH_PER_MINUTE: int = 10      # 登录类接口，防爆破
    RATE_LIMIT_EXPENSIVE_PER_MINUTE: int = 20  # 触发 LLM 调用 / git clone 的重接口
    # 部署在反向代理之后时开启，限流将依据 X-Forwarded-For 识别客户端 IP。
    # 注意：仅在确实位于可信代理之后时开启，否则该请求头可被伪造用于绕过限流。
    TRUST_PROXY: bool = False

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    EMBED_PARSE_WORKER: bool = True

    # 仓库存储（必须位于 backend 目录之外，否则克隆产生的文件会触发
    # uvicorn --reload 自动重启，杀死正在运行的解析任务）
    REPO_STORAGE_PATH: str = "../repo_storage"

    # LLM 配置
    LLM_API_BASE: str = "https://api.deepseek.com/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "deepseek-chat"
    LLM_MAX_TOKENS: int = 4096
    LLM_TEMPERATURE: float = 0.3

    # 会话保留期：问答数据（会话 + 消息）仅保留最近 N 天，过期由后台任务清理。
    # <=0 表示禁用保留策略（不清理也不过滤，库会持续增长）
    CHAT_RETENTION_DAYS: int = 7

    # 历史问答复用（跨会话全局生效）：提问先在当前接口的历史问答中检索，
    # 关联度达标直接复用答案；否则检索整个服务的相似问答，交给 LLM 结合上下文作答
    QA_MEMORY_ENABLED: bool = True
    # 阈值口径（实测）：同义改写（「…是什么」/「…是怎样的」）归一化后为 1.0；
    # 意图不同的近似问法（「下单接口的调用流程」vs「支付接口的调用流程」）约 0.76。
    # 命中判定宁缺勿滥——误命中会直接给出错误答案，误放过只是多调一次 LLM。
    QA_HIT_THRESHOLD: float = 0.85         # 本接口内相似度 ≥ 该值直接复用历史答案
    QA_CONTEXT_THRESHOLD: float = 0.55     # 全局检索时作为参考上下文的最低相似度
    QA_CONTEXT_MAX_ITEMS: int = 3          # 注入 prompt 的相似问答条数上限
    QA_SCAN_LIMIT: int = 500               # 单次检索扫描的历史问题条数上限

    # 解析配置
    SUPPORTED_LANGUAGES: list[str] = ["python", "java", "go", "javascript", "typescript"]
    # tests/test 目录不参与解析：测试代码不应进入业务链路图（同名方法噪声、测试符号边）
    IGNORE_DIRS: list[str] = ["node_modules", ".git", "__pycache__", "venv", ".venv", "dist", "build", "test", "tests"]

    # 链路图下钻深度（接口粒度）：1=接口内部直接调用，2=再下钻一层，
    # 3=再下钻两层；<=0 表示「所有深度」——渲染完整调用链不做深度截断。
    # 链路图以「接口内部执行顺序」为主线，深度越大越能深入被调方法内部
    CHAIN_MAX_DEPTH: int = 0
    # 链路图节点上限（与深度配套，避免深度放开后被旧上限截断导致链路不完整）；
    # <=0 表示不限节点数
    CHAIN_MAX_NODES: int = 200
    # 链路图噪音方法名正则（接口维度观测时隐藏，不影响调用边入库）：
    # 可观测框架、缓冲刷新、指标上报、基础设施获取器等不承载接口执行逻辑/业务规则
    CHAIN_NOISE_PATTERNS: list[str] = [
        r"langfuse|langchain|telemetry|opentelemetry",
        r"^flush",
        r"^record_(agent_run|agent_timeout|fallback_rate|badcase|rubric_score)$",
        r"^_?get_\w*(store|checkpointer|callback|client|session)$",
        # 极泛名方法：无业务语义（无法从名字判断其业务作用）且极易误连，
        # 接口维度观测接口执行逻辑/业务规则时隐藏（带限定词的 get_conversation 等保留）
        r"^(get|list|add|set|put|update|delete|load|save|count|exists|avg|close)$",
    ]

    # 架构分析模块划分：graph=目录先验+Louvain 图聚类（按真实调用关系合并目录模块），
    # dir=仅按目录聚类（旧行为）；graph 模式异常时自动回退 dir
    ARCH_CLUSTER_MODE: str = "graph"
    # Louvain 分辨率：>1 社区更碎（模块多），<1 社区更大（模块少）
    ARCH_CLUSTER_RESOLUTION: float = 1.0

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()


def get_cors_origins() -> list[str]:
    """解析 CORS 白名单。

    未显式配置时回退到本机开发端口，绝不使用 "*" —— 本项目的鉴权基于
    Authorization 头，配合 allow_credentials 开放通配来源会导致跨站请求伪造。
    """
    raw = (settings.CORS_ORIGINS or "").strip()
    if not raw:
        return [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ]
    return [item.strip() for item in raw.split(",") if item.strip()]


# 校验必要配置
if not settings.LLM_API_KEY:
    raise ValueError("LLM_API_KEY 未配置，请在 .env 文件中设置有效的 API Key")

# 确保仓库存储目录存在
Path(settings.REPO_STORAGE_PATH).mkdir(parents=True, exist_ok=True)
