# 数据库表结构文档

> 本文档描述项目所有数据库表结构及对应的 Pydantic Schema，方便后期维护。
> 模型定义：`backend/app/models/models.py` ｜ Schema 定义：`backend/app/schemas/schemas.py`

---

## 表关系概览

```
repos ──────────────────────────────────────────┐
  │ 1:N                                         │
  ├─► symbols ──► call_edges (caller/callee)    │
  │       │                                     │
  │       └─► api_endpoints ──► wiki_documents │
  │                                             │
  ├─► conversations ──► chat_message_records    │
  │                                             │
  └─► category_nodes (repo_id) ◄───────────────┘
```

---

## 1. repos — 仓库表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| name | VARCHAR(255) | NOT NULL | - | 仓库名称 |
| git_url | VARCHAR(1024) | NOT NULL | - | Git 仓库 URL |
| branch | VARCHAR(255) | | `main` | 分支 |
| local_path | VARCHAR(1024) | NULL | - | 本地存储路径 |
| language | VARCHAR(50) | NULL | - | 主要语言 |
| status | VARCHAR(20) | | `pending` | 解析状态 |
| progress | INTEGER | | `0` | 解析进度 0-100 |
| api_count | INTEGER | | `0` | 接口数量 |
| error_message | TEXT | NULL | - | 错误信息 |
| created_at | DATETIME | | `now()` | 创建时间 |
| updated_at | DATETIME | | `now()` | 更新时间 |

**status 枚举值（RepoStatus）：**

| 值 | 说明 |
|---|---|
| `pending` | 待解析 |
| `cloning` | 克隆中 |
| `parsing` | 解析中 |
| `completed` | 已完成 |
| `failed` | 解析失败 |

**对应 Schema：**
- `RepoCreate` — 创建：`git_url`, `branch?=main`, `name?=None`
- `RepoResponse` — 响应：全部字段

---

## 2. symbols — 符号表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| repo_id | INTEGER | NOT NULL, INDEX | - | 仓库 ID |
| name | VARCHAR(255) | NOT NULL | - | 符号名称 |
| kind | VARCHAR(50) | NOT NULL | - | 符号类型 |
| file_path | VARCHAR(1024) | NOT NULL | - | 文件路径 |
| start_line | INTEGER | NOT NULL | - | 起始行号 |
| end_line | INTEGER | NOT NULL | - | 结束行号 |
| code_snippet | TEXT | NULL | - | 代码片段 |
| language | VARCHAR(50) | NULL | - | 语言 |
| parent_name | VARCHAR(255) | NULL | - | 父级类名 |
| created_at | DATETIME | | `now()` | 创建时间 |

**kind 枚举值：**

| 值 | 说明 |
|---|---|
| `function` | 函数 |
| `class` | 类 |
| `method` | 方法 |

**对应 Schema：**
- `SymbolResponse` — 响应：全部字段

---

## 3. call_edges — 调用边表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| repo_id | INTEGER | NOT NULL, INDEX | - | 仓库 ID |
| caller_id | INTEGER | NOT NULL | - | 调用方符号 ID |
| callee_id | INTEGER | NOT NULL | - | 被调用方符号 ID |
| call_type | VARCHAR(20) | | `direct` | 调用类型 |
| created_at | DATETIME | | `now()` | 创建时间 |

**call_type 枚举值：**

| 值 | 说明 |
|---|---|
| `direct` | 直接调用 |
| `conditional` | 条件调用 |
| `async` | 异步调用 |

**对应 Schema：**
- `CallEdgeResponse` — 响应：全部字段

---

## 4. api_endpoints — API 接口表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| repo_id | INTEGER | NOT NULL, INDEX | - | 仓库 ID |
| symbol_id | INTEGER | NOT NULL | - | 关联符号 ID |
| http_method | VARCHAR(10) | NULL | - | HTTP 方法 |
| route_path | VARCHAR(512) | NULL | - | 路由路径 |
| description | TEXT | NULL | - | 接口描述 |
| created_at | DATETIME | | `now()` | 创建时间 |

**对应 Schema：**
- `ApiEndpointResponse` — 响应：全部字段

---

## 5. wiki_documents — Wiki 文档表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| repo_id | INTEGER | NOT NULL, INDEX | - | 仓库 ID |
| api_endpoint_id | INTEGER | NOT NULL | - | 关联接口 ID |
| content | TEXT | NOT NULL | - | Markdown 文档内容 |
| version | INTEGER | | `1` | 文档版本 |
| created_at | DATETIME | | `now()` | 创建时间 |
| updated_at | DATETIME | | `now()` | 更新时间 |

**对应 Schema：**
- `WikiGenerateRequest` — 请求：`api_endpoint_id`
- `WikiResponse` — 响应：全部字段

---

## 6. conversations — 会话表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| title | VARCHAR(255) | NULL | - | 会话标题 |
| api_endpoint_id | INTEGER | NULL, INDEX | - | 关联 API 接口 ID |
| repo_id | INTEGER | NULL, INDEX | - | 关联仓库 ID |
| is_active | BOOLEAN | | `True` | 是否活跃 |
| summary | TEXT | NULL | - | 会话摘要（自进化用） |
| created_at | DATETIME | | `now()` | 创建时间 |
| updated_at | DATETIME | | `now()` | 更新时间 |

**对应 Schema：**
- `ConversationCreate` — 创建：`api_endpoint_id?`, `repo_id?`, `title?`
- `ConversationResponse` — 响应：全部字段
- `ConversationDetailResponse` — 详情：含 `messages` 列表

---

## 7. chat_message_records — 聊天消息记录表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| conversation_id | INTEGER | NOT NULL, INDEX | - | 所属会话 ID |
| role | VARCHAR(20) | NOT NULL | - | 角色 |
| content | TEXT | NOT NULL | - | 消息内容 |
| feedback | VARCHAR(20) | NULL | - | 用户反馈 |
| created_at | DATETIME | | `now()` | 创建时间 |

**role 枚举值：**

| 值 | 说明 |
|---|---|
| `user` | 用户消息 |
| `assistant` | 助手消息 |
| `system` | 系统消息 |

**feedback 枚举值：**

| 值 | 说明 |
|---|---|
| `positive` | 正向反馈 |
| `negative` | 负向反馈 |

**对应 Schema：**
- `ChatMessageRecordResponse` — 响应：全部字段
- `ChatMessageFeedback` — 反馈：`message_id`, `feedback`

---

## 8. category_nodes — 分类树节点表

| 字段 | 类型 | 约束 | 默认值 | 说明 |
|---|---|---|---|---|
| id | INTEGER | PK, AUTO | - | 主键 |
| name | VARCHAR(255) | NOT NULL | - | 节点名称 |
| description | TEXT | NULL | - | 节点描述 |
| type | VARCHAR(20) | NOT NULL | `folder` | 类型 |
| parent_id | INTEGER | NULL, INDEX | - | 父节点 ID，顶级为 null |
| level | INTEGER | NOT NULL | `1` | 层级深度 1-5 |
| sort_order | INTEGER | | `0` | 同级排序序号 |
| git_url | VARCHAR(1024) | NULL | - | Git 仓库地址 |
| branch | VARCHAR(255) | NULL | - | 分支 |
| repo_id | INTEGER | NULL | - | 绑定的仓库 ID |
| api_endpoint_id | INTEGER | NULL | - | 绑定的接口 ID |
| created_at | DATETIME | | `now()` | 创建时间 |
| updated_at | DATETIME | | `now()` | 更新时间 |

**type 枚举值：**

| 值 | 说明 |
|---|---|
| `folder` | 文件夹 |
| `repo` | 仓库节点 |

**对应 Schema：**
- `CategoryNodeCreate` — 创建：`name`, `description?`, `type?=folder`, `parent_id?`, `git_url?`, `branch?`, `repo_id?`, `api_endpoint_id?`, `sort_order?=0`
- `CategoryNodeUpdate` — 更新：所有字段可选
- `CategoryNodeResponse` — 树形响应：含 `children` 列表
- `CategoryNodeFlatResponse` — 平铺响应：无 `children`

---

## 链路图虚拟模型（非数据库表）

以下 Schema 用于链路图响应，数据从 `symbols` + `call_edges` 聚合生成，不对应独立表：

- `ChainNode` — 链路节点：`id`, `type`(api/service/dao/util/external), `name`, `file_path`, `start_line`, `end_line`, `code_snippet?`
- `ChainEdge` — 链路边：`source`, `target`, `call_type`(direct/conditional/async)
- `ChainGraphResponse` — 链路图：`nodes[]` + `edges[]`
