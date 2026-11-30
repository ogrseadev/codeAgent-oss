# 仓库领域架构图与数据流向图 — 设计文档

日期：2026-09-02
状态：已与用户确认设计，待实现

## 1. 背景与目标

现有系统以「单接口」为维度提供调用链路图（ChainGraph）和 LLM Wiki 文档。本功能将分析能力上升到「整个仓库 / 多个仓库」维度：

- **领域架构图**：整体展示仓库的模块划分（业务域）、模块内技术分层、模块间调用依赖
- **数据流向图**：展示「外部请求 → 接口 → 服务层 → 存储/中间件/外部服务」的数据流动路径
- **跨仓库分析**：支持同时选择多个仓库合并分析，自动识别跨仓库 HTTP/Feign 调用关系
- **数据就绪保障**：分析时若仓库未解析/解析失败，自动拉取最新代码并触发解析，前端轮询进度直至完成后继续分析

### 已确认的关键决策

| 决策点 | 结论 |
|---|---|
| 领域划分方式 | 目录聚类 + LLM 语义归纳（模块内按框架角色分层） |
| 跨仓库关系识别 | HTTP/Feign 客户端调用与目标仓库 ApiEndpoint 路由自动匹配 |
| 数据流向图内容 | 入口→处理→存储链路（确定性算法为主，LLM 仅做摘要） |
| 未解析仓库处理 | 自动触发解析 + 前端轮询进度 |
| 前端形态 | 新独立页面 `/architecture`，双 Tab（领域架构图 / 数据流向图） |

### 技术路线（方案 A）

确定性聚合为主 + LLM 语义增强：图的节点/边全部由已解析数据（Symbol / CallEdge / ApiEndpoint）确定性计算得出，LLM 仅用于模块业务命名与整体摘要，保证结果稳定、可重复、成本低。

## 2. 数据模型（backend/app/models/models.py）

### 2.1 ArchitectureAnalysis — 分析结果持久化

```python
class ArchitectureAnalysis(Base):
    __tablename__ = "architecture_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_ids = Column(String(255), nullable=False, comment="参与分析的仓库 ID 列表, 逗号分隔, 升序")
    graph_type = Column(String(20), nullable=False, comment="architecture / dataflow")
    graph_json = Column(Text, nullable=False, comment="ReactFlow 节点+边 JSON")
    summary = Column(Text, nullable=True, comment="LLM 生成的架构/数据流摘要")
    version = Column(Integer, default=1, comment="文档版本")
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
```

- 业务键：`(repo_ids 排序后拼接, graph_type)`
- 重新分析时 version+1，旧版本保留（对齐 WikiDocument 模式）

### 2.2 CrossRepoCallSite — 跨仓库调用点（解析阶段产出）

```python
class CrossRepoCallSite(Base):
    __tablename__ = "cross_repo_call_sites"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repo_id = Column(Integer, nullable=False, index=True, comment="发起调用的仓库 ID")
    symbol_id = Column(Integer, nullable=False, comment="发起调用的符号 ID")
    client_type = Column(String(30), nullable=False, comment="feign / rest_template / web_client / okhttp")
    target_service = Column(String(255), nullable=True, comment="目标服务名 (Feign name / URL host)")
    target_path = Column(String(512), nullable=True, comment="目标路径模式")
    created_at = Column(DateTime, server_default=func.now())
```

**设计要点：解析时只落库调用点，匹配延迟到分析时。** 分析时才拿调用点与其余所选仓库的 `ApiEndpoint.route_path` 做匹配（路径归一化：`/users/{id}` 与 `/users/1` 视为相同），这样新增仓库到分析组合时无需重新解析旧仓库。

## 3. 后端设计

### 3.1 解析器增强：跨仓库调用点检测

新增 `backend/app/core/analyzer/cross_repo_detector.py`：

- 挂载点：`ParserService.parse_repo` 在 API 检测完成之后（进度 95% 处）追加一步
- 输入：`all_symbols`（含注解、代码片段）
- 识别：
  - Feign：`@FeignClient(name="xxx", url="...")` 注解的接口，其方法路径（`@GetMapping` 等）拼接为 target_path
  - RestTemplate / WebClient / OkHttp：在代码片段中正则匹配调用点，提取 URL 字符串与变量（变量无法解析时 target_path 置空）
- 输出：批量写入 `CrossRepoCallSite`（解析前清理与 Symbol 等同步骤的旧数据）
- 纯文本/正则分析，不引入重依赖；无法识别的内容静默跳过

### 3.2 ArchitectureService（backend/app/services/architecture_service.py）

#### analyze(repo_ids) 主流程

1. **前置校验**：逐个检查仓库 `status`
   - `completed` → 跳过
   - 其他状态（pending/cloning/parsing/failed）→ 调用 `RepoService.trigger_parse`（内部拉取最新代码）
   - 若存在未完成仓库 → 返回 `{status: "parsing", pending_repos: [{id, name, status, progress}]}`，不继续
2. **领域架构图构建**（确定性算法）：
   - **模块聚类**：按 `Symbol.file_path` 目录前缀聚类。Java 取 `src/main/java` 下包路径前 2 级；其他语言取根下前 2 级目录。符号数 < 3 的目录并入「其他」模块
   - **模块内分层**：按 `framework_tags` / `kind` / `implements_list` 归入 Controller / Service / Data(Mapper·Repository) / Infra(Redis·MQ·HTTP Client) / Other 五层
   - **模块间边**：两模块 Symbol 间 CallEdge 聚合，权重 = 调用次数；同模块内部边不画
   - **跨仓库边**：CrossRepoCallSite 与所选其他仓库 ApiEndpoint 匹配（服务名/路径归一化），聚合为模块级虚线边
   - **规模控制**：模块数上限 30，超出时按符号数升序合并最小模块
3. **LLM 语义增强**（一次请求）：输入「模块目录名 + 代表性类名列表 + 注解摘要」，输出每个模块的业务命名（如「用户管理」）与一句话描述。解析失败或超时的模块回退用目录名。新增 `LLMService.generate_module_semantics()` 方法
4. **数据流向图构建**（确定性算法）：
   - **节点三类**：
     - 入口（绿）：ApiEndpoint 按模块分组聚合
     - 处理层（蓝）：服务层 Symbol 聚合（按模块）
     - 出口（橙）：Mapper/Repository→DB、Redis、MQ、跨仓库 HTTP（从 framework_tags 与 CrossRepoCallSite 识别）
   - **边**：沿 CallEdge 从每个入口 BFS 到出口的路径（深度上限 6 层，防环）
   - **数据实体标注**：从方法 `signature` 的参数/返回类型提取实体名（如 `User`、`OrderDTO`），标注在边上
5. **LLM 数据流摘要**（一次请求）：整体数据流走向的文字摘要，失败则置空
6. **持久化**：两张图分别 upsert 到 `ArchitectureAnalysis`（version+1），返回 graph JSON

#### 路径归一化匹配规则

- 去除 query string、trailing slash
- 路径参数段（`{id}`、`:id`、`<id>`）与任意非空段匹配
- Feign 的服务名优先与 `Repo.name` 模糊匹配（包含关系），匹配不到再走路径匹配

### 3.3 API（backend/app/api/architecture.py）

| 接口 | 说明 |
|---|---|
| `POST /api/architecture/analyze` | body: `{repo_ids: [int]}`。若有未解析仓库 → `202 {status: "parsing", pending_repos: [...]}`；否则同步执行分析返回 `200 {status: "done", architecture: {...}, dataflow: {...}}` |
| `GET /api/architecture?repo_ids=1,2` | 查询已生成的最新分析（两种 graph_type 都返回），无则 404 |
| `GET /api/architecture/progress?repo_ids=1,2` | 返回各仓库 `{id, name, status, progress, error_message}`，供前端轮询 |

### 3.4 graph JSON 结构（返回给前端）

```jsonc
{
  "nodes": [
    {
      "id": "mod_1",
      "type": "module",            // module / entry / process / exit / cross_repo
      "name": "用户管理",           // LLM 归纳的业务名
      "dirName": "user",
      "repoId": 1,
      "repoName": "backend",
      "layers": {"controller": 3, "service": 8, "data": 5, "infra": 2, "other": 4},
      "symbolCount": 22,
      "description": "用户注册、登录与个人信息管理"
    }
  ],
  "edges": [
    {
      "source": "mod_1", "target": "mod_2",
      "weight": 15,                 // 调用次数
      "crossRepo": false,
      "label": "User",              // 数据流向图: 流经实体
      "dashed": true                // 跨仓库边
    }
  ],
  "summary": "整体由 5 个业务域组成..."  // LLM 摘要
}
```

数据流向图复用相同结构，`type` 用 entry/process/exit，节点分组聚合。

## 4. 前端设计

### 4.1 新页面 pages/Architecture/index.tsx（路由 /architecture）

- **顶部选择区**：
  - 仓库多选（数据源：现有 `repo.ts` listRepos，多选下拉）
  - 「开始分析」按钮
  - 分析前的等待态：若有仓库在解析，显示每个仓库的名称 + 状态 + 进度条（轮询 `GET /api/architecture/progress`，间隔 3s），全部完成后自动重发 analyze
- **双 Tab**：「领域架构图」/「数据流向图」，各内嵌 `ArchitectureGraph` 组件
- **摘要展示**：图上方展示 LLM summary 文本

### 4.2 新组件 components/ArchitectureGraph/

基于 ReactFlow 封装（与 ChainGraph 同款交互）：

- **领域架构图视图**：节点 = 模块卡片（业务名 + 目录名 + 分层统计徽标），边粗细映射调用量；跨仓库边虚线 + 标注目标仓库名；点击模块展开内部分层子图（Controller/Service/Data/Infra/Other 分组子节点，复用链路图折叠展开交互模式）
- **数据流向图视图**：入口(绿)→处理(蓝)→存储/中间件(橙) 三色节点，边上标注数据实体名
- 保留**横竖布局切换**与**全屏按钮**（与链路图体验一致）

### 4.3 API 客户端与类型

- `frontend/src/api/architecture.ts`：analyze（**300s 超时**，对齐 wiki.ts 先例）、getArchitecture、getProgress
- `frontend/src/types/architecture.ts`：ArchitectureGraph 类型定义

### 4.4 入口

- Layout 侧边栏新增「架构分析」菜单项
- RepoDetail 页新增「架构分析」按钮，跳转 `/architecture?repo_id=x` 预选该仓库

## 5. 错误处理

| 场景 | 行为 |
|---|---|
| 仓库解析失败 | 中断分析，前端 toast 展示 `repo.error_message`，提供「重试」 |
| LLM 命名/摘要失败 | 降级：模块用目录名、summary 置空，不影响图生成 |
| 跨仓库匹配 0 条 | 正常出图，前端提示「未检测到跨仓库调用关系」 |
| 模块数超上限 | 按符号数升序合并最小模块至 ≤30 |
| analyze 超时（300s） | 前端提示重试；已完成的持久化结果可稍后通过 GET 查询获取 |
| BFS 环路/过深 | 深度上限 6 层 + visited 集合防环 |

## 6. 测试与验证

- **后端单测**（pytest）：
  - 目录聚类（Java 包路径、非 Java 目录、碎目录并入「其他」）
  - CallEdge 模块聚合与权重
  - 路径归一化匹配（`/users/{id}` vs `/users/1`、query string、trailing slash）
  - CrossRepoDetector 的 Feign 注解提取
- **前端**：本地跑通「选 2 个仓库 → 自动解析 → 双图渲染 → 布局/全屏/模块展开」完整链路
- **回归**：现有链路图 / wiki / 解析功能不受影响（无破坏性变更，仅追加 parse_repo 末尾一步检测）

## 7. 实施顺序

1. 数据模型 + migration（新增两张表）
2. CrossRepoDetector + parse_repo 挂载
3. ArchitectureService（聚类 → 聚合 → LLM → 持久化）
4. architecture API 路由
5. 前端类型 + API 客户端
6. ArchitectureGraph 组件 + Architecture 页面 + 路由/入口
7. 测试与 CHANGELOG.md 记录
