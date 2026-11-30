# AI Code Reader 核心架构文档

> 智能代码解析与链路图生成平台。核心能力：Git 仓库克隆解析 → 符号/调用图构建 → 接口链路图可视化 → 基于链路上下文的智能问答 → 接口 Wiki 文档生成 → 整体架构分析（领域架构图 + 数据流向图，支持跨多仓库）；用户登录鉴权（JWT）与项目分享（组织/部门/用户组/个人，多级权限）；数据统计（大盘/操作记录/Token 消耗）。

## 1. 总体架构

```
┌─────────────────────────────────────────────────────────────────┐
│                        前端 (React + TS)                         │
│  Login / RepoList / RepoDetail / ChainGraph(ReactFlow) / Wiki    │
│  Chat / Admin(用户·组织·用户组) / Stats · ShareDialog(项目分享)    │
│  路由守卫 · Zustand · Axios(Bearer拦截) · WebSocket              │
└───────────────┬──────────────────────────────┬──────────────────┘
                │ REST (Bearer JWT)            │ WebSocket (?token=)
┌───────────────▼──────────────────────────────▼──────────────────┐
│                     后端 (FastAPI, 全异步)                        │
│  ┌──────────┐  ┌───────────┐  ┌──────────────────────────────┐  │
│  │ API 路由层│→│ 服务层     │→│ 核心引擎 core/               │  │
│  │ api/     │  │ services/ │  │ parser(解析) analyzer(建图)  │  │
│  └──────────┘  └─────┬─────┘  │ tracer(链路追踪)             │  │
│                      │        └──────────────┬───────────────┘  │
│                      │                       │ subprocess(JSON) │
│  认证鉴权: JWT(core/security) · 依赖注入(deps) · 权限计算         │
│  (perm_service: 项目分享 → viewer/editor/manager)                │
│                LLMService (LangChain, OpenAI 兼容)              │
│         stats_service 埋点（操作日志 + Token usage 落库）          │
└──────┬─────────┬──────────────┬─────────────┬───────────────────┘
       │         │              │             │
┌──────▼──────┐ ┌▼────────────┐ ┌▼─────────────┐ ┌▼─────────────────┐
│ SQLite/PG   │ │ 共享存储    │ │ LLM          │ │ Spoon Analyzer    │
│ SQLAlchemy  │ │ 解析 worker │ │ (DeepSeek 等) │ │ (Java 子进程)     │
│ (async)     │ │ 文件锁      │ │ 问答/Wiki    │ │ JDK21 · fat JAR  │
│             │ │ (任务互斥)│ │ (usage 回传) │ │ Java 深度语义分析 │
└─────────────┘ └─────────────┘ └──────────────┘ └──────────────────┘
```

分层职责：

| 层 | 目录 | 职责 |
|----|------|------|
| 路由层 | `backend/app/api/` | HTTP/WS 端点定义、参数校验，薄逻辑，委托服务层 |
| 服务层 | `backend/app/services/` | 业务编排：克隆调度、解析流程、链路构建、问答、Wiki |
| 核心引擎 | `backend/app/core/` | 语言无关的解析/分析/追踪算法实现 |
| 数据层 | `backend/app/models/` | SQLAlchemy ORM 模型 + 异步会话 |
| 异步任务 | `backend/app/tasks/` | 持久化解析任务的消费循环 |

## 2. 后端架构

### 2.1 应用入口

[main.py](../backend/app/main.py) 完成：日志初始化 → `LoggingMiddleware` → CORS → 注册 11 组路由 → 启动时 `Base.metadata.create_all` 建表，并附带**手写增量迁移**（为 `category_nodes`、`api_endpoints`、`repos` 补充历史列），无引入 Alembic；首次启动无用户时自动创建管理员账号（随机密码打印到日志）。

路由一览（前缀 `/api`）：

| 前缀 | 模块 | 主要端点 |
|------|------|---------|
| `/auth` | [auth.py](../backend/app/api/auth.py) | 登录、`/me`、修改密码（JWT Bearer） |
| `/admin` | [admin.py](../backend/app/api/admin.py) | 管理后台：组织/部门/用户组/用户管理（仅管理员） |
| `/orgs` `/departments` `/roles` `/users` | [org.py](../backend/app/api/org.py) | 分享目标下拉数据源（登录即可，供 ShareDialog） |
| `/repos` | [repo.py](../backend/app/api/repo.py) | 仓库 CRUD（按权限过滤，附带 `my_perm`）、`POST /{id}/parse` 触发解析、`/status` 轮询进度、`/my-perm`、`GET|PUT /{id}/shares` 分享配置、`PATCH /{id}/claim` 认领 |
| `/chains` | [chain.py](../backend/app/api/chain.py) | 接口列表、`/endpoints/{id}/graph` 链路图、符号级链路图 |
| `/chat` | [chat.py](../backend/app/api/chat.py) | WebSocket `/api/chat/ws` 流式问答（token 鉴权） |
| `/wiki` | [wiki.py](../backend/app/api/wiki.py) | `POST /generate` 生成、按接口查询文档 |
| `/conversations` | [conversation.py](../backend/app/api/conversation.py) | 会话管理、消息反馈（positive/negative） |
| `/categories` | [category.py](../backend/app/api/category.py) | 分类树（最多 5 级）增删改查与移动 |
| `/stats` | [stats.py](../backend/app/api/stats.py) | 数据统计：`/overview` 大盘、`/trends` 趋势、`/operations` 操作记录 |
| `/architecture` | [architecture.py](../backend/app/api/architecture.py) | 架构分析：`POST /analyze` 发起（未就绪仓库返回 202）、按 repo_ids 查询结果、`/progress` 解析进度轮询 |

### 2.2 核心引擎（core/）

核心引擎是平台的算法主体，分三个子模块：

#### parser/ —— 多语言解析器

- [base_parser.py](../backend/app/core/parser/base_parser.py)：抽象基类，定义 `parse_file` 契约。
- [tree_sitter_base.py](../backend/app/core/parser/tree_sitter_base.py)：tree-sitter 公共基类，封装 CST 节点遍历工具。
- 语言实现：`python_parser` / `go_parser` / `js_parser`（TS 复用 JS 解析）。
- [java_dual_engine_parser.py](../backend/app/core/parser/java_dual_engine_parser.py)：**Java 双引擎**是本工程的核心设计（详见 §2.2.1）：
  - Phase 1（javalang）：快速语法扫描，产出类/接口/方法/注解等基础符号，并内置 Lombok 隐式方法展开、Spring/MyBatis/Feign 注解 → 框架标签映射；
  - Phase 2（Spoon 子进程）：深度语义分析，补充类型解析、完整调用边、Spring DI 链路、MyBatis 绑定；
  - 融合策略：以 javalang 结果为基础，Spoon 结果做增量补充与修正。
- [parser_factory.py](../backend/app/core/parser/parser_factory.py)：工厂 + 注册表，按语言分发（支持 python/java/go/javascript/typescript）。

#### 2.2.1 Java 解析技术架构（双引擎 + Spoon 深度分析）

Java 工程解析采用「javalang 快扫 + Spoon 深度分析」两阶段架构，核心数据流：

```
repo_path (Java 源码)
   │
   ├─ Phase 1: JavaParser(javalang) ──── Python 进程内 ──────────────┐
   │    逐文件语法树扫描 → 基础 Symbol（类/接口/方法/字段/注解）      │
   │    Lombok 隐式方法展开 · 注解 → framework_tags 映射              │
   │                                                                ▼
   │                                              all_symbols (JSON 临时文件)
   │                                                        │
   └─ Phase 2: Spoon Analyzer ──── Java 子进程 ────────────────┐   │
        java -jar spoon-analyzer.jar --source <repo> --symbols <file>
        │                                                     ▼   │
        │  ┌──────────── Spoon 源码级 AST 分析（no-classpath 模式）─────┐
        │  │ buildTypeResolutions      简名 → 全限定名                  │
        │  │ collectCallEdges          调用边（含多态分发/继承链查找）   │
        │  │ collectSpringDiEdges      @Autowired/@Resource 注入边    │
        │  │ collectMyBatisBindings    XML mapper + @Select 注解式 SQL │
        │  │ collectBranchConditions   if/switch 分支条件（规则逻辑）  │
        │  └──────────────────────────┬──────────────────────────────┘
        │                             │ stdout: JSON
        ▼                             ▼
   CallGraphBuilder 融合入库（Spoon 边优先级 > 启发式边）
        │
        ├─ expand_mapper_methods：为 BaseMapper 泛型方法（selectById/insert 等
        │  源码无声明）合成 Symbol，保证 mybatis 边可达持久层
        └─ CallEdge 落库（call_type 语义分类）
```

**Spoon Analyzer 子工程**（[spoon-analyzer/](../spoon-analyzer)）：独立 Maven 工程，`mvn package` 经 shade 插件产出 14MB fat JAR（`spoon-analyzer.jar`），入口 `Main` 以 `--source <repo> --symbols <file>` 命令行交互，stdout 输出 JSON。三个核心类：

| 类 | 职责 |
|----|------|
| [Main.java](../spoon-analyzer/src/main/java/com/codeagent/spoonanalyzer/Main.java) | 入口：Launcher 建模（no-classpath、compliance 17）、参数解析、JSON 输出 |
| [CallGraphAnalyzer.java](../spoon-analyzer/src/main/java/com/codeagent/spoonanalyzer/CallGraphAnalyzer.java) | 核心分析器：类型索引、调用边收集（`handleInvocation` 多态分发 / `handleExternalDeclaration` no-classpath 回退 / `findDispatchTargets` 接口全实现下钻 / `isLombokAccessor` 隐式访问器）、Spring DI、分支条件 |
| [MyBatisScanner.java](../spoon-analyzer/src/main/java/com/codeagent/spoonanalyzer/MyBatisScanner.java) | MyBatis 绑定：XML mapper（namespace↔接口、id↔方法）+ `@Select/@Insert/@Update/@Delete` 注解式 SQL |

**调用边 call_type 语义分类**（Spoon 产出，取代启发式猜测）：

| call_type | 语义 | 产出场景 |
|-----------|------|---------|
| `virtual` | 实例方法调用 | 多态分发：接口调用下钻到**所有**实现类方法 |
| `static` | 静态方法调用 | 沿继承链定位实际目标 |
| `super` | 父类调用 | super.xxx() |
| `constructor` | 构造调用 | new ClassName() |
| `accessor` | 属性访问 | Lombok @Data 隐式 getter/setter、普通访问器 |
| `mybatis` | 持久层调用 | Mapper 接口方法（BaseMapper 泛型方法经接收者类型回退产出） |
| `spring_di` | 依赖注入边 | @Autowired/@Resource 注入的接口 → 实现 |
| `direct` / `conditional` / `async` | 启发式兜底 | JavaParser 正则匹配（Spoon 不可用时降级） |

**关键解析策略**：

- **多态下钻**：`findDispatchTargets` 对接口/抽象类型调用沿 implements 树收集**全部**实现类方法并各产出一条边（策略模式、Dubbo RPC 多实现场景全覆盖）；
- **no-classpath 回退**（`handleExternalDeclaration`）：依赖库类型（如 MyBatis-Plus `BaseMapper`）在源码模型中无声明时，按调用目标静态类型回退——mapper 接口归 `mybatis`、访问器形态归 `accessor`，保证外部依赖调用不丢失；
- **Lombok 识别**（`isLombokAccessor`）：类带 `@Data/@Getter/@Setter` 时按命名约定合成隐式访问器边，弥补源码无方法声明的缺口；
- **边融合优先级**：`CallGraphBuilder` 去重时 Spoon 精确 call_type 覆盖启发式分类（如同一条边 JavaParser 猜 `conditional`、Spoon 判 `accessor`，取后者）；
- **mapper 符号合成**（`expand_mapper_methods`）：`selectById/insert` 等 BaseMapper 方法源码无声明，为被调用的方法合成 Symbol，链路图得以穿透到持久层；
- **Java 环境探测**（`SpoonEngine._resolve_java`）：`JAVA_HOME → PATH（验证可执行，排除 macOS 桩程序）→ Homebrew keg-only（openjdk*）→ /Library/Java 系统目录`，逐级回退；不可用时优雅降级为纯 javalang 引擎（无深度分析，基础功能完整）；
- **路径规约**：`SpoonEngine` 将 repo_path 转绝对路径，规避 subprocess `cwd` 与 `--source` 相对路径双重解析指向错误目录的问题。

#### analyzer/ —— 语义分析

- [symbol_extractor.py](../backend/app/core/analyzer/symbol_extractor.py)：基于 tree-sitter 提取函数调用与 import（不支持的语言回退到正则）。
- [call_graph_builder.py](../backend/app/core/analyzer/call_graph_builder.py)：调用图构建器。普通调用边（名称匹配 + `parent_name` 精确匹配）+ Java 框架边（Spring DI / MyBatis / Feign）+ Spoon 深度分析边；调用类型标记为 `direct/conditional/async/spring_di/mybatis`。
- [api_detector.py](../backend/app/core/analyzer/api_detector.py)：HTTP 接口入口检测，识别 Spring `@RequestMapping` 系注解（含类级前缀拼接）、MyBatis、Feign 等。
- [cross_repo_detector.py](../backend/app/core/analyzer/cross_repo_detector.py)：跨仓库调用点检测。扫描符号中的 HTTP 客户端使用（Feign `@FeignClient` 接口 + 方法路由注解、RestTemplate/WebClient/OkHttp 调用点），提取目标服务名与路径模式落库 `cross_repo_call_sites`；纯文本/正则分析，**只落库不匹配**（延迟匹配，见 §5.2）。
- [java_framework_analyzer.py](../backend/app/core/analyzer/java_framework_analyzer.py)：Java 框架语义专项分析。

#### tracer/ —— 链路追踪

[chain_tracer.py](../backend/app/core/tracer/chain_tracer.py) 从接口或实现方法出发，按当前层的调用方 ID 分批查询出边，使用 `(repo_id, caller_id)` 索引。兄弟节点按调用点源码位置排序。并行提交、等待、提前返回和异常处理可在 Java 方法的控制流证据中查看。

接口图首屏请求 `depth=2`（入口加两层调用），继续展开时请求更深的子图。响应中的 `has_deeper` 表示还可向下请求，`depth_limited` 和 `node_limited` 分别表示深度和节点预算造成的省略。省略 depth 的既有调用沿用服务端配置。重新解析仓库后，新的 Java 调用点、控制流证据和未消歧的方法候选才会入库。

### 2.3 服务层（services/）

| 服务 | 职责 |
|------|------|
| [RepoService](../backend/app/services/repo_service.py) | 仓库 CRUD；`trigger_parse` 置状态为 `cloning` 后由 worker 领取；`_run_parse` 用独立会话完成克隆（`git.Repo.clone_from` 放线程池，已存在则增量 `fetch+pull`，失败回退全量克隆）→ 调用 `ParserService` → 状态流转 `cloning → parsing → completed/failed` |
| [ParserService](../backend/app/services/parser_service.py) | 解析编排（见 §2.4 流水线），CPU 密集操作统一 `asyncio.to_thread`，进度按 10% 粒度写库 |
| [ChainService](../backend/app/services/chain_service.py) | 由 `ApiEndpoint` 定位入口 `Symbol`（失效时按类名+方法名反查并回填），接口方法入口解析**全部实现类方法**（`_resolve_interface_impls`，Dubbo 多实现场景全下钻）后调用 `ChainTracer`，组装 `ChainGraphResponse`：节点类型分类（controller/service/mapper 等）+ **噪音边过滤**（构造器/日志/枚举转换剔除，重算可达性）+ **accessor 节点聚合**（getter/setter 按「调用方 × 属性类」读/写合并折叠为 `aggregate` 节点，如 `Activity 属性读写 ×4`，点击下钻面板按「写/读」徽标展示字段明细；被非 accessor 边引用的多用途方法保留原节点）+ `implements` 边（接口 → 各实现） |
| [ChatService](../backend/app/services/chat_service.py) | LangChain 链式问答：`ChatPromptTemplate → ChatOpenAI`（直接流式 `AIMessageChunk`，从末尾 chunk 捕获 `usage_metadata`），外层包 `RunnableWithMessageHistory` 管理会话记忆；特色能力见 §4 |
| [WikiService](../backend/app/services/wiki_service.py) | 拼接接口信息 + 调用链上下文，调 `LLMService.generate_wiki` 产出 Markdown，带版本持久化 |
| [ArchitectureService](../backend/app/services/architecture_service.py) | 整体/多仓库架构分析编排（见 §5）：数据就绪校验（自动触发解析）→ 模块聚类聚合 → 数据流追踪 → LLM 语义增强 → 版本化持久化 |
| [CategoryService](../backend/app/services/category_service.py) | 分类树节点管理 |
| [PermService](../backend/app/services/perm_service.py) | 项目权限计算：`get_user_repo_perm`（单仓库）、`get_visible_repo_ids`（列表过滤）、`user_has_perm`（权限点判定），设计见 §3 |
| [LLMService](../backend/app/services/llm_service.py) | LLM 统一封装（LangChain `ChatOpenAI`），流式/非流式、链路分析、Wiki 生成、架构模块语义归纳（`generate_module_semantics`）与图摘要（`generate_graph_summary`）；所有调用回传 token usage 供统计 |
| [stats_service](../backend/app/services/stats_service.py) | 统计埋点：`log_operation`（操作日志）/ `record_llm_usage`（Token 消耗），独立数据库会话写入，失败仅记警告不影响主业务（见 §6） |

### 2.4 仓库解析流水线

`ParserService.parse_repo` 的进度编排：

```
克隆/增量拉取 (RepoService，私有仓库支持 Token 认证)
  │
  ├─ 0~70%   收集源文件 → 按语言分发 ParserFactory → 逐文件提取 Symbol
  │            [Java] Phase 1 javalang 快扫（Lombok 展开 · 注解 → framework_tags）
  ├─ 70~75%  [Java] Lombok 隐式方法展开 (post_parse_expand)
  ├─ 75~80%  [Java] Phase 2 Spoon 深度分析（Java 子进程，详见 §2.2.1）
  │            类型解析 · 调用边(virtual/static/accessor/mybatis/...) · Spring DI
  │            MyBatis 绑定(XML+注解) · 分支条件 + expand_mapper_methods 符号合成
  ├─ 80~90%  CallGraphBuilder 构建调用图（普通边 + 框架边 + Spoon 边，Spoon 优先）
  ├─ 90~95%  ApiDetector 检测接口入口（Spring MVC + Dubbo @DubboService RPC + MyBatis + Feign）→ api_count 回写
  ├─ 95%     CrossRepoDetector 检测跨仓库调用点（Feign/RestTemplate/WebClient/OkHttp）
  └─ 100%    状态置 completed
```

产物四件套：`symbols`（符号）、`call_edges`（调用边）、`api_endpoints`（接口入口）、`cross_repo_call_sites`（跨仓库调用点）。前端通过 `/repos/{id}/status` 轮询 `progress` 展示进度。

### 2.5 解析任务恢复

API 将请求持久化为仓库状态。开发启动内嵌 worker，Compose 使用独立的 `parse_worker`。所有 worker 必须共享数据库和支持操作系统文件锁的仓库目录。每个 worker 取得仓库锁后重新检查状态。进程退出时操作系统释放锁，其他 worker 可以接管中断的任务。

解析阶段保留已发布的数据，写入阶段在同一事务中替换符号、调用边、接口和跨仓库调用点，更新 Wiki 与最近成功解析的版本信息。成功提交后读者才会看到新结果；失败则保留上一次成功的产物。

## 3. 用户认证与项目分享设计

平台内置完整的用户体系与项目级权限控制，核心链路：**登录（JWT）→ 权限计算（perm_service）→ 路由依赖注入（deps）→ 前端权限驱动 UI**。

### 3.1 认证（JWT + Bearer）

- 凭证：[security.py](../backend/app/core/security.py) —— bcrypt 密码哈希校验、JWT（HS256，`AUTH_SECRET` 签名，`AUTH_TOKEN_EXPIRE_HOURS` 默认 24h）签发/解析；
- 端点（[auth.py](../backend/app/api/auth.py)）：`POST /api/auth/login` 校验用户名密码返回 token、`GET /api/auth/me` 当前用户信息、`POST /api/auth/change-password` 自助改密；
- 账号来源：**仅管理员在后台创建**，不开放注册；首次启动且 users 表为空时自动创建初始管理员 `admin`（随机密码打印到启动日志，提示立即修改）；
- 依赖注入（[deps.py](../backend/app/api/deps.py)）：
  - `get_current_user`：解析 `Authorization: Bearer <jwt>`，校验用户存在且启用，失败 401；
  - `require_admin`：叠加校验 `is_admin`，失败 403；
  - `require_repo_perm(perm)`：工厂依赖，处理函数声明 `repo_id` 路径参数即自动校验项目级权限点，失败 403；
- WebSocket 鉴权：浏览器 WS 无法自定义 Header，`/api/chat/ws` 从 query 参数 `?token=` 读取 JWT。

### 3.2 组织架构与用户组

```
Organization (组织)
  └── Department (部门，org 内 parent_id 树形)
        └── User (dept_id 挂在部门上)

RoleGroup (自定义用户组) ──< RoleMember >── User
```

- 「角色」定位为**自定义用户组**（非系统内置角色），由管理员按需创建（如「架构组」「外包团队」）并维护成员，仅作为分享目标使用；
- 管理接口（`/api/admin/*`，仅管理员）：用户 CRUD/重置密码/启停用、组织 CRUD、部门 CRUD（树形）、用户组 CRUD + 成员维护；
- 下拉数据源（`/api/orgs` `/departments` `/roles` `/users`，登录即可）：供分享弹窗枚举目标。

### 3.3 权限模型与分享记录

权限级别偏序：`manager(2) > editor(1) > viewer(0)`；操作权限点按最低级别门槛映射：

| 权限点 | 要求级别 | 覆盖操作 |
|--------|---------|---------|
| `repo:view` | viewer | 查看仓库/链路图/文档/问答 |
| `repo:edit` | editor | 触发/重新解析、生成文档 |
| `repo:share` | manager | 修改分享配置 |
| `repo:delete` | manager | 删除仓库 |

分享记录 `RepoShare`：`repo_id × target_type(org/dept/role/user) × target_id × perm_level`，一个项目可同时存在多条不同目标/级别的记录；`PUT /repos/{id}/shares` 以数组**全量覆盖**保存，每个目标独立设置级别。

### 3.4 权限计算（[perm_service.py](../backend/app/services/perm_service.py)）

```
用户对项目的权限 = max(创建者身份, 命中的所有分享记录级别)
```

- 创建者恒为 manager；**无主项目**（存量数据 `created_by` 为空）仅管理员可见可管理，admin 可 `PATCH /repos/{id}/claim` 认领后成为创建者；
- 分享命中规则：
  - `user`：直接命中用户 id；
  - `role`：用户所在的用户组；
  - `dept`：用户所在部门**及其祖先链**——分享给上级部门默认覆盖子部门；
  - `org`：用户部门所属组织（沿祖先链收集 org_id）；
- 多路命中取最高级别（如同时被组织 viewer、部门 editor 命中则取 editor）；无命中则项目不可见（列表过滤 + 详情 403）；
- 列表性能：`get_visible_repo_ids` 一次性取全部分享与用户上下文（用户组/部门祖先/组织）做内存过滤，避免逐仓库查询。

### 3.5 存量接口的鉴权接入

- 仓库域：列表按可见性过滤并附带 `my_perm`；详情/删除/解析/分享/认领挂 `require_repo_perm` 对应权限点；
- 接口/文档/会话/分类/统计：挂 `get_current_user`（登录即可）或仓库级权限依赖（如链路图经 endpoint → repo 归属校验）；
- 前端配套（详见 §8）：登录页 + 路由守卫（未登录 → `/login`，`/admin` 仅 `is_admin`）、axios 拦截器自动附带 Bearer 且 401 时清凭证跳登录、UI 按 `my_perm` 条件渲染操作按钮。

## 4. 智能问答设计（ChatService）

问答是本平台的差异化能力，围绕「链路上下文 + 记忆 + 自进化」三点构建：

1. **链路上下文注入**：`_build_context` 从 `ApiEndpoint → Symbol → CallEdge` 递归（深度 3）拼装真实调用链文本，注入 system prompt，保证回答基于真实代码而非臆测。
2. **历史记忆**：内存 `InMemoryChatMessageHistory` 按 `conversation_id` 隔离，由 `RunnableWithMessageHistory` 自动拼接；同时 `ChatMessageRecord` 持久化，支持跨重启恢复（`load_history_from_records`）。
3. **自进化**：
   - 用户对消息打 `positive/negative` 反馈；
   - `_build_evolution_hint` 聚合反馈样本，生成「继续保持 / 请避免」指引注入 prompt；
   - 每 5 轮对话由小参数调用生成会话摘要（`Conversation.summary`）维持长程上下文。
4. **传输通道**：前端通过 WebSocket（`/api/chat/ws`）收 `chunk/done/error` 消息，实现流式渲染。

## 5. 架构分析设计（ArchitectureService）

与链路图（单接口维度）互补的**整体仓库/多仓库**分析能力，产出「领域架构图」与「数据流向图」两张 ReactFlow 图。技术路线：**确定性聚合为主 + LLM 语义增强**——图的节点/边全部由已解析数据（Symbol/CallEdge/ApiEndpoint/调用点）确定性计算，LLM 仅做模块业务命名与整体摘要，保证结果稳定可重复、成本可控。

### 5.1 分析流水线

```
POST /architecture/analyze {repo_ids}
  │
  ├─ ① 数据就绪校验：逐仓检查 Repo.status
  │     未完成 → 自动 trigger_parse（拉取最新代码）→ 返回 202 + pending_repos
  │     前端轮询 /architecture/progress（3s），全部完成后自动重发 analyze
  │
  ├─ ② 领域架构图（确定性聚合）
  │     模块聚类：Java 取 src/main/java 下包路径前 2 级 / 其他语言取根下前 2 级目录
  │               （<3 符号目录并入「其他」，模块数上限 30 超出合并最小模块）
  │     模块内分层：按 framework_tags/注解/命名归入 Controller/Service/Data/Infra/Other
  │     模块间边：CallEdge 聚合，权重 = 调用次数
  │     跨仓库边：调用点 × 其他仓库 ApiEndpoint 匹配 → 虚线边
  │
  ├─ ③ 数据流向图（确定性追踪）
  │     从每个 ApiEndpoint 沿 CallEdge BFS（深度 6 + visited 防环）
  │     入口(绿) → 处理层(蓝) → 出口(橙：DB/Redis/MQ/HTTP/跨仓库)
  │     边标注数据实体（从方法 signature 参数/返回类型提取，如 User/OrderDTO）
  │
  ├─ ④ LLM 语义增强（失败自动降级，不影响出图）
  │     generate_module_semantics：一次请求批量归纳模块业务命名（回退目录名）
  │     generate_graph_summary：整体摘要（失败置空）
  │
  └─ ⑤ 持久化：architecture_analyses（repo_ids + graph_type 业务键，version+1 保留历史）
```

### 5.2 跨仓库调用识别（延迟匹配设计）

- **解析期落库**：`CrossRepoDetector`（挂在解析流水线 95% 处）识别 Feign（`@FeignClient` 接口 + 方法路由注解）、RestTemplate/WebClient/OkHttp 调用点，提取 `target_service`（服务名/URL host）与 `target_path` 写入 `cross_repo_call_sites`——**只落库不匹配**；
- **分析期匹配**：analyze 时才拿调用点与所选其他仓库的端点做匹配，因此新增仓库加入分析组合**无需重新解析旧仓库**；
- 匹配规则：路径归一化（`/users/{id}` ≡ `/users/:id` ≡ `/users/1`，忽略 query/trailing slash/大小写，段数需一致）；Feign 服务名与仓库名去符号归一化后**互相包含**即命中。

### 5.3 前端（/architecture 独立页面）

- 顶部仓库多选下拉（含解析状态徽章）→「开始分析」；未就绪仓库显示进度条，失败 toast `error_message` 并可重试；
- 双 Tab（领域架构图/数据流向图）+ LLM 摘要条；`ArchitectureGraph` 基于 ReactFlow：模块卡片带分层统计徽标、点击展开内部分层子节点（符号清单）；数据流三色节点；边粗细映射调用量、跨仓库虚线；横竖布局切换 + 全屏（Safari 兼容），与链路图交互一致；
- 降级提示：跨仓库匹配 0 条时提示「未检测到跨仓库调用关系（可能需要重新解析以识别调用点）」。

### 5.4 测试

[test_architecture_service.py](../backend/tests/test_architecture_service.py) 24 例覆盖：路径归一化匹配（参数段/query/trailing slash/大小写/段数）、服务名-仓库名匹配（归一化包含）、Java/Python 模块目录提取、签名实体提取、analyze 前置校验（仓库不存在报错）。

## 6. 数据统计设计（stats）

### 6.1 总体思路

统计采用**埋点落库 + 聚合查询**的轻量方案，不引入消息队列或时序数据库：

```
操作埋点 (API 层显式调用 log_operation)          Token 采集 (LLM 调用侧)
   repo_create / repo_delete / parse_trigger        chat / wiki_generate /
   wiki_generate / chat_message / endpoint_view     chain_analyze / summary
        │                                                │
        ▼                                                ▼
  stats_service（独立 DB 会话，失败仅告警不影响主业务）
        │                                                │
        ▼                                                ▼
  OperationLog 表                                LlmUsageRecord 表
        └───────────────────┬────────────────────────┘
                            ▼
              GET /api/stats/*（实时聚合查询）
                            ▼
              前端 /stats 页面（卡片 + 趋势图 + 记录表）
```

### 6.2 操作埋点

[stats_service.log_operation](../backend/app/services/stats_service.py) 在各 API 端点内**显式调用**（而非中间件全量拦截），语义清晰、按需埋点：

| 埋点位置 | action | detail 内容 |
|---------|--------|------------|
| `repo.py` 创建/删除仓库、触发解析 | `repo_create` / `repo_delete` / `parse_trigger` | 仓库名等摘要 |
| `wiki.py` 文档生成成功后 | `wiki_generate` | 文档版本 |
| `chat.py` WebSocket 问答完成后 | `chat_message` | 提问摘要（前 100 字符） |
| `chain.py` 查看接口链路图后 | `endpoint_view` | 路由路径 |

写入使用**独立数据库会话**（`async_session` 直开直关），与主业务事务解耦，写入失败仅记 warning 日志——统计故障不拖垮主流程。

### 6.3 Token 消耗采集

LangChain 响应对象自带 `usage_metadata`（`input_tokens/output_tokens/total_tokens`），采集点分两类：

- **非流式调用**（`llm_service.py` 的 chat / analyze_chain / generate_wiki、`chat_service.py` 的会话摘要）：`ainvoke` 后直接读 `response.usage_metadata`；
- **流式调用**（问答主链路）：LLM 客户端开启 `stream_usage=True`，OpenAI 兼容 API 会在流的**最后一个 chunk** 附带 usage；`chat_stream` 去掉 `StrOutputParser` 直接消费 `AIMessageChunk`，从末尾 chunk 捕获 usage（对上层 `yield str` 行为无影响）。

`record_llm_usage(scene, usage, model)` 按 scene 落库；usage 为 None（如未开启回传的调用方）静默跳过。**历史调用不回溯**，统计自埋点上线后开始。

### 6.4 统计查询接口

[stats.py](../backend/app/api/stats.py) 三个只读端点，均为实时聚合（无缓存层），登录即可访问：

| 端点 | 返回 | 实现 |
|------|------|------|
| `GET /api/stats/overview` | 代码库数/解析完成数/接口总数/文档数/会话数/消息数/提问数/操作总数 + Token 汇总（输入/输出/总量/调用次数） | 对各表 `count()` + `LlmUsageRecord` `sum()` 单条聚合查询 |
| `GET /api/stats/trends?days=7\|30` | 按天 items（operations/questions/tokens，**无数据日期补零**）+ 窗口期 Token 场景分布（按总量降序） | `func.date(created_at)` 分组聚合，Python 侧补全日期区间 |
| `GET /api/stats/operations?page=&page_size=&action=` | 操作记录分页列表 | `order_by created_at desc` + offset/limit，支持 action 过滤 |

### 6.5 前端统计页

路由 `/stats`（[pages/Stats](../frontend/src/pages/Stats/index.tsx)，侧边栏「数据统计」入口）：

- 8 张大盘卡片（Token 数值千分位格式化）；
- 近 7/30 天双折线趋势图（recharts：操作与问答次数 / Token 消耗）；
- Token 场景分布进度条（问答/文档生成/链路分析/会话摘要）；
- 操作记录表格（action 中文标签 + 分页）。

### 6.6 测试

[tests/](../backend/tests/) 基于 pytest + pytest-asyncio（`asyncio_mode=auto`），conftest 提供：临时 SQLite 环境隔离（导入 app 前设 `DATABASE_URL`）、每用例重建表的 `fresh_db`、鉴权 override 的 `client` 与未登录 `anon_client`。15 个用例覆盖埋点写入/截断/异常吞没、三端点聚合正确性（补零/边界/窗口过滤/分页）与 401 鉴权。

## 7. 数据模型

[models.py](../backend/app/models/models.py) 核心实体及关系：

```
Repo (1) ──< Symbol >── (1) ApiEndpoint ──< WikiDocument
  │            │                  │
  │            └──< CallEdge >────┘ (caller_id/callee_id → Symbol.id)
  │                               └──< Conversation ──< ChatMessageRecord
  ├──< CrossRepoCallSite（跨仓库调用点，symbol_id → Symbol.id，延迟匹配）
  └── CategoryNode（分类树，folder/repo，≤5 级，可绑定 repo_id/api_endpoint_id）

ArchitectureAnalysis（架构分析结果，repo_ids 逗号分隔字符串，弱关联）
统计（弱关联，repo_id/api_endpoint_id 可空）：
OperationLog（操作日志）   LlmUsageRecord（Token 消耗）

用户与权限（见 §3）：
User ── Department（org 内 parent_id 树形）── Organization
User ──< RoleMember >── RoleGroup（自定义用户组）
Repo ──< RepoShare >── 分享目标（org | dept | role | user，各带 perm_level）
```

要点：

- `Symbol` 携带 Java 深度分析扩展字段：`annotations / modifiers / implements_list / extends_name / framework_tags / bean_name / signature`；
- `CallEdge.call_type` 语义分类：Spoon 精确产出 `virtual/static/super/constructor/accessor/mybatis/spring_di`（见 §2.2.1），启发式兜底 `direct/conditional/async`；`label` 记录 Bean 名等语义；
- `Repo.status` 状态机：`pending → cloning → parsing → completed | failed`，`progress` 0~100；
- `CrossRepoCallSite`：解析期产出的 HTTP 客户端调用点（`client_type`: feign/rest_template/web_client/okhttp + `target_service`/`target_path`），分析期才与目标仓库端点匹配（见 §5.2）；
- `ArchitectureAnalysis`：`repo_ids`（升序逗号分隔）+ `graph_type`（architecture/dataflow）为业务键，`graph_json` 存 ReactFlow 节点+边，`summary` 存 LLM 摘要，重新分析 version+1 保留历史（模式对齐 WikiDocument）；
- `OperationLog`：`action / repo_id / api_endpoint_id / detail(截断 500) / created_at`（索引：action、created_at）；
- `LlmUsageRecord`：`scene / model / prompt_tokens / completion_tokens / total_tokens / created_at`（索引：scene、created_at）；
- `User`：`username / password_hash(bcrypt) / display_name / dept_id / is_admin / is_active`，账号仅管理员创建，无注册入口；
- `RepoShare`：`repo_id × target_type(org/dept/role/user) × target_id × perm_level`，权限计算取多路命中的最大级别（见 §3.4）；`Repo.created_by` 标识属主，空值为无主项目（仅 admin 可见可认领）；
- 权限字段用 String 列 + pydantic 应用层校验，而非 SQLEnum（SQLAlchemy Enum 按枚举**名**而非值落库，曾导致比较失败）；
- 数据库：开发用 SQLite（aiosqlite 异步），生产可切 PostgreSQL；启动时自动建表 + 手写增量迁移。

## 8. 前端架构

技术栈：React 18 + TypeScript + Vite + Tailwind CSS + ReactFlow + Zustand + recharts。

```
src/
├── pages/        RepoList / RepoDetail / ChainGraph / WikiDoc / Settings / Stats /
│                 Architecture（架构分析）/ Login（登录）/ Admin（管理后台）
├── components/   ChainGraph(ReactFlow 渲染) / ChatPanel / RightPanel /
│                 TreeView(分类树) / ApiList / NodeConfig / WikiViewer / Layout /
│                 ArchitectureGraph(架构分析双图渲染) / ShareDialog(项目分享) /
│                 UserMenu(侧边栏用户菜单) / EndpointSelect / CopyButton
├── store/        Zustand: repoStore / chainStore / chatStore / categoryStore /
│                 authStore(token+当前用户，localStorage 持久化)
├── api/          axios 客户端(baseURL=/api，请求附带 Bearer、401 清凭证跳登录) +
│                 按域拆分模块（auth/admin/org/repo/...）；chat 走 WebSocket(?token=)
└── types/        与后端 schema 对齐的 TS 类型（含 auth 用户与分享类型）
```

路由（[App.tsx](../frontend/src/App.tsx)）：`/login` 登录页 → `/` 仓库列表 → `/repo/:repoId` 详情（接口列表）→ `/repo/:repoId/chain` 链路图 → `/repo/:repoId/wiki` 文档 → `/settings` → `/stats` 数据统计 → `/architecture` 架构分析（独立顶层页，支持 `?repo_id=` 预选）→ `/admin` 管理后台。**路由守卫**：未登录访问任意页面重定向 `/login`；`/admin` 仅 `is_admin` 可入。

关键交互流：

- **链路图**：`chainStore` 请求 `/chains/endpoints/{id}/graph`，`ChainGraph` 组件用 ReactFlow 渲染（节点按 `type` 着色区分 controller/service/mapper），`NodeConfig` 展示节点代码与框架语义；
- **问答**：`chatStore` 维护 WebSocket 连接与流式消息状态，`ChatPanel` 渲染流式文本并支持反馈按钮（驱动后端自进化）；
- **分类树**：`categoryStore` 管理 5 级目录的展开/拖拽移动，可挂接仓库与接口；
- **数据统计**：Stats 页面并行拉取 overview + trends，`statsApi.getOperations` 分页加载操作记录，趋势窗口（7/30 天）切换时重新请求（详见 §6.5）；
- **架构分析**：Architecture 页面仓库多选 → `architectureApi.analyze`（300s 超时）→ 202 时轮询 `/architecture/progress` 至全部解析完成自动重发 → 双 Tab 渲染 `ArchitectureGraph`（详见 §5.3）；
- **认证与分享**：`RepoCard` 按后端附带的 `my_perm` 经 `utils/perm.hasPerm` 条件渲染分享/解析/删除按钮并显示权限徽章；`ShareDialog` 双栏弹窗——左侧组织/部门树/用户组/个人四 Tab 多选目标（数据来自 `/api/orgs|departments|roles|users`），右侧已选列表逐目标设置 viewer/editor/manager 级别，`PUT /repos/{id}/shares` 全量保存；`UserMenu` 提供修改密码与退出登录。

## 9. 部署架构

`docker-compose.yml` 定义四服务：

| 服务 | 说明 |
|------|------|
| `redis` | Celery broker/backend（开发态即使不用 Celery 也可启动） |
| `backend` | uvicorn，挂载 `./backend` 与 `repo_data` 卷（仓库克隆存储） |
| `frontend` | Vite dev server（5173） |
| `parse_worker` | 独立解析进程 |

关键配置集中在 `backend/.env`（pydantic-settings 加载）：`LLM_API_BASE/LLM_API_KEY/LLM_MODEL`、`DATABASE_URL`、`REDIS_URL`、`REPO_STORAGE_PATH`、`AUTH_SECRET`（JWT 签名密钥，生产必须改默认值）、`AUTH_TOKEN_EXPIRE_HOURS`（token 有效期，默认 24h）。`config.py` 启动时强制校验 `LLM_API_KEY`。

## 10. 关键设计决策小结

| 决策 | 理由与权衡 |
|------|-----------|
| Java 双引擎（javalang + Spoon 子进程，详见 §2.2.1） | javalang 快但无语义；Spoon 源码级 AST 能拿到类型级调用边、多态分发、DI 链路、MyBatis 绑定。先快后深、增量融合，兼顾速度与精度；Java 环境缺失时优雅降级，基础功能不受影响 |
| Spoon 独立 Maven 子工程 + fat JAR（subprocess JSON 交互） | 进程隔离规避 JVM 嵌入复杂度与 GIL；命令行 + stdout JSON 接口稳定，Python 侧零依赖；重构 JAR 无需重启后端 |
| Spoon 边优先级 > 启发式边 | 同一条边去重时精确分类覆盖正则猜测（accessor 覆盖 conditional），保证 call_type 语义可信 |
| 接口调用下钻全部实现类（多态分发） | 策略模式/Dubbo 多实现是业务常态，只连第一个实现会丢链路；全下钻的边数量膨胀由 accessor 聚合抵消 |
| 链路图 accessor 节点聚合 | getter/setter 数量远超核心方法且无业务语义，按「调用方 × 属性类 × 读/写」折叠为聚合节点后，核心流程不被淹没（实测 51 → 21 节点）；点击聚合节点仍可展开字段列表 |
| 调用边 call_type 语义分类（virtual/accessor/mybatis/...） | 语义化类型驱动前端差异化渲染（聚合边青色虚线、DI 边、持久层边），也是聚合/排序策略的判定依据 |
| 数据库任务状态与仓库文件锁 | 单机开发支持内嵌执行；共享存储的 worker 可接管中断任务 |
| 全异步 + `asyncio.to_thread` | FastAPI 异步栈下，将克隆/解析等 CPU/IO 密集操作隔离到线程池，避免阻塞事件循环 |
| 调用图存库（Symbol + CallEdge） | 链路追踪、问答上下文、Wiki 生成均复用同一份图数据，避免重复解析 |
| LangChain 会话记忆 + 反馈自进化 | 低成本实现多轮记忆与用户偏好对齐，无需微调模型 |
| 统计采用显式埋点 + 独立会话写入，而非中间件拦截 | 语义精确可控；统计写入失败不影响主业务事务；表数据量可控，实时聚合查询即可满足，无需预聚合表或缓存 |
| Token 统计依赖 LLM 响应 usage_metadata（不自行估算） | 官方回传值精确；流式场景借 `stream_usage` 末尾 chunk 获取，代价是部分不回传 usage 的调用方无法统计（可接受） |
| 架构分析「确定性聚合 + LLM 增强」 | 图数据全部由已解析数据确定性计算，LLM 仅做模块命名/摘要——结果稳定可重复、token 成本可控，LLM 失败可降级出图 |
| 跨仓库调用「解析落库、分析匹配」的延迟匹配 | 调用点与端点的匹配推迟到分析时进行，新增仓库加入分析组合无需重新解析旧仓库 |
| JWT 无状态认证 + FastAPI 依赖注入 | 免去服务端会话存储，水平扩展无粘滞；`require_repo_perm` 工厂依赖使仓库权限校验一行挂载；WS 场景用 query token 绕过浏览器无法自定义 Header 的限制 |
| 权限字段用 String + 应用层校验（非 SQLEnum） | SQLAlchemy Enum 按枚举名而非值落库，曾导致比较失败；String + pydantic 校验直观可控 |
| 分享目标四类（org/dept/role/user）+ max 合并语义 | 同时覆盖组织架构与自定义用户组两类诉求；多路命中取最高权限，计算简单且符合直觉 |
| 「角色」实现为自定义用户组而非系统内置角色 | 用户组纯粹作为分享目标，无需预置权限语义，管理员按需自由组建 |
| 账号仅管理员创建（无自助注册）+ 首启引导管理员 | 内部工具定位，避免开放注册的账号治理成本；首启随机密码打印日志兼顾安全与可用 |
| 启动时手写增量迁移 | 模型迭代期轻量补列，避免引入 Alembic 的运维成本 |

### 大型仓库的流程核对

- 在仓库详情的接口列表中，具有编辑权限的成员可将入口固定到命名的业务模块。标记绑定到路由、HTTP 方法和符号声明身份；重新解析后按身份恢复，修改模块名或留空即可调整。
- 在接口图选中方法后点「浏览全部下游」，或在功能切片的节点选择框选择方法，可按方法名、类名、源码文件或条件检索，逐页查看所有已入库的直接调用。点击聚合边可查看各调用点的源码行和条件。切片概览受 6 路扇出预算限制，按业务调用优先和源码顺序展示。
- 解析器按文件内容和解析器版本缓存符号、调用表达式。每次发布重新执行跨文件符号解析和建图，因此新增接口实现也会影响未修改的调用方。Java 仓库仍运行仓库级 Spoon 语义分析。
- Spring Kafka 的字面量 topic 支持从 `KafkaTemplate.send` 与 `@KafkaListener(topics=...)` 提取。下游浏览器按传输类型、通道和仓库可见权限列出候选接收方。多个集群使用同一 topic 时需要结合部署配置或运行轨迹核实。
- 对配置驱动的回调、定时触发、规则或队列映射，可在被分析仓库中维护 `.codeagent/flow-links.json`。每条记录通过文件及签名（signature）或声明名（symbol）唯一匹配符号，发送方与接收方可以位于不同仓库。下例为退款回调的两个端点。

```json
[
  {"file":"src/RefundService.java","signature":"requestRefund():void","transport":"callback","channel":"billing.prod/refund","direction":"send"},
  {"file":"src/RefundHandler.java","signature":"onRefund():void","transport":"callback","channel":"billing.prod/refund","direction":"receive"}
]
```

- 在接口图的「运行轨迹」中导入 OTLP JSON，选择 trace 与当前仓库对应的服务。文件在浏览器内处理。工具按源码路径与方法名或行号匹配当前图中的唯一符号；如提供提交号，会校验已发布版本。匹配节点及对应的父子 span 关系显示为绿色，跨服务记录保留 span links。缺少代码位置的 span 仍可在运行记录中查看。

#### 大仓验收记录

本机以 Hermes Agent（`70e1571d8`）源码副本和临时 SQLite 数据库验收，包含测试目录，共 2,721 个被收集的源文件、1,124,619 行。默认部署仍按项目配置跳过测试目录。

| 测项 | 结果 |
|---|---:|
| 空库首次解析并提交 | 33.77 s |
| 在一个 Python 文件末尾添加注释后重新解析并提交 | 21.73 s |
| 两轮期间 Python 进程峰值 RSS | 1.04 GiB |
| 8 个不同接口并发、32 次入口两层调用图构造 P95 | 23.9 ms |
| 同样并发和次数，从浏览器导航到首个图节点可见 P95 | 1.56 s |

浏览器使用本机 Chrome、生产前端资源与回环地址上的后端。这里的重建时间包含全局目标解析和索引发布。部署环境、请求组合和变更内容都会影响结果。
