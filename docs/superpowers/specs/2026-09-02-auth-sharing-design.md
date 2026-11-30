# 用户登录鉴权与项目分享 · 设计文档

日期：2026-09-02
状态：已与用户确认设计，待实施

## 1. 背景与目标

当前系统（FastAPI + SQLAlchemy async 后端 / React Router + axios 前端）无任何用户体系，所有接口开放访问。本设计新增：

1. **用户登录鉴权模块**：账号仅由管理员创建，JWT Bearer 认证。
2. **项目分享**：项目创建者可将项目分享给 **组织 / 部门 / 用户组（角色）/ 个人**（多选），每个被分享目标可独立设置权限级别（多级细粒度）。

关键决策（已确认）：

| 决策点 | 结论 |
|---|---|
| 账号来源 | 仅管理员创建，无注册入口 |
| 组织架构 | 系统内维护（组织 → 树形部门 → 用户） |
| 「角色」含义 | 自定义用户组（如「架构师组」），多对多挂成员 |
| 权限级别 | 多级细粒度：权限点 + 预设级别（查看者/编辑者/管理者） |
| 技术方案 | 方案 A：JWT + 自研轻量权限模型，不引入 Casbin 等外部权限引擎 |

## 2. 数据模型

### 2.1 新增表

**users** — 用户

| 字段 | 类型 | 说明 |
|---|---|---|
| id | PK | |
| username | str, 唯一 | 登录名 |
| password_hash | str | bcrypt |
| display_name | str | 显示名 |
| email | str, nullable | |
| dept_id | FK → departments.id, nullable | 所属部门（单一归属） |
| is_admin | bool | 系统管理员，管理用户/组织/用户组 |
| is_active | bool | 启用/禁用 |
| created_at | datetime | |

**organizations** — 组织：id, name, code, created_at

**departments** — 部门（树形多级）

| 字段 | 说明 |
|---|---|
| id | PK |
| org_id | FK → organizations.id |
| parent_id | FK → departments.id, nullable | 父部门，构成树 |
| name | 部门名 |

**roles** — 自定义用户组：id, name, description, created_at

**role_members** — 用户组成员：role_id (FK), user_id (FK)，联合唯一

**repo_shares** — 项目分享

| 字段 | 说明 |
|---|---|
| id | PK |
| repo_id | FK → repos.id |
| target_type | enum: `org` / `dept` / `role` / `user` |
| target_id | 目标 id（按 target_type 解释） |
| perm_level | enum: `viewer` / `editor` / `manager` |
| created_by | FK → users.id |
| 唯一约束 | (repo_id, target_type, target_id) |

### 2.2 存量表改动

- `repos` 新增 `created_by`（FK → users.id, nullable）。
- 存量项目 `created_by` 为空视为「无主」：仅系统管理员可见，管理员可将其认领（设为自己创建）。

### 2.3 关系说明

- 用户属于一个部门（`users.dept_id`）；部门属于组织（`departments.org_id`）；组织归属由部门推导。
- 用户可在多个用户组中（多对多）。

## 3. 权限模型

### 3.1 权限点与预设级别

权限点为最小授权单元，预设级别是权限点集合（代码中定义，后续可扩展为 DB 可配置）：

| 权限点 | 含义 |
|---|---|
| `repo:view` | 查看项目详情、链路图、Wiki、问答 |
| `repo:edit` | 触发/重新解析、生成/编辑 Wiki |
| `repo:share` | 管理该项目的分享配置 |
| `repo:delete` | 删除该项目 |

| 级别 | 权限点集合 |
|---|---|
| viewer（查看者） | `repo:view` |
| editor（编辑者） | `repo:view`, `repo:edit` |
| manager（管理者） | `repo:view`, `repo:edit`, `repo:share`, `repo:delete` |

级别存在偏序：manager > editor > viewer。

### 3.2 权限计算规则

用户 U 对项目 R 的权限级别 = 以下各命中项的最大值：

1. U 是 R 的创建者（`repos.created_by == U.id`）→ manager。
2. 遍历 R 的 `repo_shares`，命中条件（任一满足即取该条 perm_level）：
   - `target_type=user` 且 `target_id == U.id`；
   - `target_type=role` 且 U ∈ 该用户组成员；
   - `target_type=dept` 且 U.dept_id 等于该部门或其**子树内任意部门**（递归向下）；
   - `target_type=org` 且 U 所在部门的 org_id 等于该 target_id。
3. 系统管理员（`is_admin`）不自动拥有项目业务权限，仅拥有后台管理权限。

判定「具备权限点 P」：计算出的级别集合包含 P。

### 3.3 可见性

- 项目列表：仅返回「我创建的」∪「被分享命中的」；系统管理员额外可见「无主」项目（`created_by` 为空），并可通过 `PATCH /api/repos/{id}/claim` 认领（将 `created_by` 设为自己）。
- 详情/链路图/Wiki/问答等读接口：要求 `repo:view`。
- 写接口（解析触发、Wiki 生成/编辑等）：要求 `repo:edit`。
- 删除：`repo:delete`；分享配置读写：`repo:share`。

## 4. 后端设计（FastAPI）

### 4.1 认证

- `POST /api/auth/login`：`{username, password}` → 校验 bcrypt → 签发 JWT（HS256，密钥与有效期 24h 读环境变量：`AUTH_SECRET`、`AUTH_TOKEN_EXPIRE_HOURS`，提供默认值）→ 返回 `{access_token, user}`。
- `GET /api/auth/me`：返回当前用户（含 `is_admin`），供前端初始化。
- `POST /api/auth/change-password`：`{old_password, new_password}`，登录用户修改自己的密码。
- 密码哈希：`passlib[bcrypt]`；JWT：`python-jose` 或 `pyjwt`（实施时按项目已有依赖选择，无则引入 `pyjwt`）。

### 4.2 依赖注入

- `get_current_user`：解析 `Authorization: Bearer <token>`，失效/缺失 → 401。挂到全部现有路由。
- `require_repo_perm(level)`：按 3.2 计算权限，不足 → 403。
- `require_admin`：校验 `is_admin`，管理接口专用。

### 4.3 管理接口（仅 is_admin）

- 用户：`GET/POST /api/admin/users`、`PATCH /api/admin/users/{id}`（改部门/启用禁用/重置密码/改管理员标记）。
- 组织：`GET/POST/PATCH/DELETE /api/admin/organizations`。
- 部门：`GET /api/admin/organizations/{org_id}/departments`（返回树）、`POST/PATCH/DELETE /api/admin/departments`。
- 用户组：`GET/POST/PATCH/DELETE /api/admin/roles`，成员管理 `PUT /api/admin/roles/{id}/members`。

### 4.4 分享接口

- `GET /api/repos/{repo_id}/shares`：当前分享配置（要求 `repo:share`）。
- `PUT /api/repos/{repo_id}/shares`：全量覆盖保存 `[{target_type, target_id, perm_level}]`（要求 `repo:share`，校验目标存在）。
- `GET /api/repos/{repo_id}/my-perm`：返回当前用户对该项目的权限级别（前端用于按钮显隐）。

### 4.5 初始化

- 应用启动时若 `users` 表为空，自动创建 `admin`（`is_admin=true`），初始密码随机生成并打印到启动日志，提示登录后修改。

### 4.6 错误处理

- 401（未登录/token 过期）、403（无权限）、400（参数错误）统一 JSON 格式 `{detail: ...}`。
- 全局 exception handler 保持现有格式兼容。

## 5. 前端设计（React）

### 5.1 登录与守卫

- `/login` 登录页：用户名 + 密码表单，错误提示。
- axios 拦截器（现有 `frontend/src/api/client.ts`）：请求自动附带 `Authorization`；响应 401 → 清除本地 token → 跳转 `/login`。
- 路由守卫：无 token 访问任意页面 → 重定向 `/login`。
- 顶部栏：显示当前用户 display_name；管理员显示「后台管理」入口；用户下拉含「修改密码」（弹窗表单，调 `/api/auth/change-password`）与「退出登录」。

### 5.2 管理后台 `/admin`（仅 is_admin 可见）

三个页签：

1. **用户管理**：列表（用户名/姓名/部门/状态），创建用户（含初始密码）、编辑、启用/禁用、重置密码。
2. **组织架构**：组织列表 → 每个组织下的部门树（增删改、选父部门）。
3. **用户组管理**：用户组列表、创建/编辑/删除、成员多选（从用户列表挑选）。

### 5.3 分享弹窗

- 入口：项目卡片操作区 + 项目详情页「分享」按钮（仅 `repo:share` 显示）。
- 布局：左侧目标选择区（Tab 切换：组织 / 部门 / 用户组 / 个人；组织与部门为树形多选，用户组与个人为列表多选），右侧已选目标列表（每项含类型标签 + 名称 + 权限级别下拉：查看者/编辑者/管理者 + 移除按钮）。
- 保存：全量提交 `PUT /shares`；再次打开时回显已有配置。
- 目标去重：同一目标只能存在一条分享记录（唯一约束兜底）。

### 5.4 权限驱动 UI

- 无 `repo:edit`：隐藏「解析」「生成文档」「重新生成」等写操作按钮。
- 无 `repo:share`：隐藏「分享」；无 `repo:delete`：隐藏「删除」。
- 项目列表页只展示有 `repo:view` 的项目（后端已过滤，前端直接渲染）。

## 6. 边界与降级

| 场景 | 处理 |
|---|---|
| 部门/用户组/组织/用户被删除 | 级联删除关联 `repo_shares` / `role_members` |
| 用户被禁用 | 登录即拒；已签发 token 不做黑名单，24h 自然过期（内部系统可接受） |
| 存量项目无 created_by | 仅管理员可见；管理员可认领 |
| 同一用户命中多条分享 | 取最大权限级别 |
| token 过期 | 401 → 前端跳登录，重新登录后回到原页面 |

## 7. 测试计划

### 后端（pytest）

- 登录：成功、密码错误、禁用用户、token 过期/伪造。
- 权限矩阵：4 种 target_type × 3 级别，多命中取 max。
- 部门子树：分享给父部门，孙部门用户命中。
- 可见性：项目列表过滤（创建者 / 被分享者 / 无关用户）。
- 401/403：未带 token 访问、无权限访问写接口。

### 前端（浏览器手工验证）

- 登录 → 管理员配置组织/部门/用户/用户组 → 创建者分享（多选 + 分级）→ 被分享者登录验证可见性与按钮显隐 → 移除分享后失效。

## 8. 实施拆分建议

1. 后端：模型 + 登录认证 + 依赖注入 + 存量接口加鉴权。
2. 后端：管理接口 + 分享接口 + 权限计算。
3. 前端：登录页 + 拦截器 + 路由守卫 + 顶部栏。
4. 前端：管理后台三页。
5. 前端：分享弹窗 + 权限驱动 UI。
6. 测试与联调。
