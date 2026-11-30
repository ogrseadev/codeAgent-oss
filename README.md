# AI Code Reader - 智能代码解析与链路图生成平台

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Node](https://img.shields.io/badge/Node-18%2B-green.svg)](https://nodejs.org/)

从接口或普通方法出发，沿条件分支和异步回调阅读源码。调用图由静态分析生成，大模型用于基于图的问答和接口 Wiki。

[真实项目验收、同类工具对照与近期待办](TODO.md)

## 核心功能

- **代码仓库管理**：输入 Git 仓库 URL，自动克隆并解析代码工程
- **接口链路图生成**：选择具体接口，自动追踪调用链路，以可视化流程图展示
- **链路图智能问答**：基于当前链路图上下文，AI 回答代码相关问题
- **接口 Wiki 文档生成**：一键为接口生成结构化文档

## 技术栈

| 层级 | 技术 |
|------|------|
| 前端 | React 18 + TypeScript + Vite + Tailwind CSS + ReactFlow + Zustand |
| 后端 | Python 3.11+ + FastAPI + tree-sitter + SQLAlchemy + Celery + Redis |
| 大模型 | 兼容 OpenAI 格式 API（DeepSeek / 通义千问 / 智谱 GLM） |
| 数据库 | SQLite（开发）/ PostgreSQL（生产） |

## 快速开始

### 环境要求

- Node.js >= 18
- Python >= 3.11
- Redis（用于 Celery 异步任务）
- JDK 8+（可选，启用 Java 项目的 Spoon 双引擎解析时生效）

### 本地开发

```bash
# 1. 启动 Redis（Docker）
docker compose up redis -d

# 2. 启动后端（一行命令：自动创建虚拟环境、安装依赖并启动）
cp backend/.env.example backend/.env   # 首次运行，然后填入真实的 LLM_API_KEY
./scripts/start-backend.sh             # 端口：PORT=8080 ./scripts/start-backend.sh

# 3. 启动前端
cd frontend
npm install
npm run dev
```

> 后端启动脚本等价于手动执行 `cd backend && python -m venv venv && source venv/bin/activate && pip install -r requirements.txt && uvicorn app.main:app --reload --port 8000`；依赖仅在首次或 `requirements.txt` 变更后安装，重复启动秒开。

首次启动会自动创建管理员账号，**初始密码打印在后端启动日志中**，请登录后立即修改。

### Docker 一键启动

```bash
docker compose up -d
```

### 配置大模型

在 `backend/.env` 文件中配置：

```env
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=sk-your-api-key
LLM_MODEL=deepseek-chat
```

## 安全须知

部署到公网前**必须**完成以下配置，否则存在被未授权访问的风险：

| 配置项 | 说明 |
|--------|------|
| `AUTH_SECRET` | JWT 签名密钥。HS256 为对称算法，拿到该密钥即可签发任意用户（含管理员）的 token，**公网部署前必须修改默认值**。生成方式：`python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `DEBUG` | 生产环境必须为 `false`，否则异常响应会回显堆栈细节 |
| `CORS_ORIGINS` | 逗号分隔的来源白名单。默认仅放行 `localhost:5173` / `localhost:3000`，**不会**开放通配来源 |
| `TRUST_PROXY` | 部署在 Nginx 等反向代理之后需设为 `true`，限流才会依据真实客户端 IP；否则所有请求会被识别为代理 IP |

内置防护：全接口按 IP 滑动窗口限流（登录 / git clone / LLM 调用使用更严格配额）、全链路 Trace ID、鉴权失败不区分用户是否存在。

> 限流计数保存在进程内存中，适用于单实例部署。多实例部署时需改用 Redis 计数器。

## 项目结构

```
codeAgent/
├── frontend/          # React 前端
│   └── src/
│       ├── api/       # API 客户端
│       ├── components/# 通用组件
│       ├── pages/     # 页面组件
│       ├── store/     # Zustand 状态
│       └── types/     # TypeScript 类型
├── backend/           # FastAPI 后端
│   └── app/
│       ├── api/       # 路由层
│       ├── models/    # 数据模型
│       ├── schemas/   # Pydantic Schema
│       ├── services/  # 业务逻辑
│       ├── core/      # 解析引擎
│       ├── middleware/# 日志 / 限流中间件
│       ├── tasks/     # Celery 任务
│       └── tests/     # 测试
├── spoon-analyzer/    # Java 调用链分析器（Maven 工程，需本地构建）
├── docs/              # 架构文档
└── docker-compose.yml
```

## 测试

```bash
cd backend
pip install -r requirements-dev.txt
pytest
```

## 文档

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 核心架构梳理（分层设计、解析流水线、问答设计、数据模型、部署架构）
- [部署文档.md](部署文档.md) — 从零部署步骤与 .env 配置项全量表
- [CONTRIBUTING.md](CONTRIBUTING.md) — 参与贡献指南
- [SECURITY.md](SECURITY.md) — 安全漏洞披露方式

## 第三方组件

本项目依赖的第三方组件及其许可证见 [THIRD_PARTY.md](THIRD_PARTY.md)。
其中 `spoon-analyzer` 需自行执行 `mvn package` 构建，不会随仓库分发二进制产物。

## 许可证

本项目基于 [MIT License](LICENSE) 开源。

## 访问地址

- 前端：http://localhost:5173
- 后端 API：http://localhost:8000
- API 文档：http://localhost:8000/docs
