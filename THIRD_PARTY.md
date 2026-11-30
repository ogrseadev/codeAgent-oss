# 第三方组件声明

本项目自身基于 [MIT License](LICENSE) 开源，同时依赖下列第三方组件。各组件遵循其自身的开源许可证，本项目不对这些组件主张任何权利。

## 后端运行时依赖（Python）

全部通过 `backend/requirements.txt` 声明，主要组件：

| 组件 | 许可证 |
|------|--------|
| FastAPI / Starlette / Uvicorn | MIT |
| SQLAlchemy | MIT |
| Pydantic / pydantic-settings | MIT |
| tree-sitter 及语言语法包 | MIT |
| langchain / langchain-core / langchain-openai | MIT |
| Celery | BSD-3-Clause |
| redis-py | MIT |
| GitPython | BSD-3-Clause |
| bcrypt | Apache-2.0 |
| PyJWT | MIT |
| javalang | MIT |

## 前端运行时依赖（Node.js）

全部通过 `frontend/package.json` 声明，主要组件：

| 组件 | 许可证 |
|------|--------|
| React / React DOM | MIT |
| React Router | MIT |
| @xyflow/react (ReactFlow) | MIT |
| Zustand | MIT |
| Recharts | MIT |
| react-markdown | MIT |
| lucide-react | ISC |
| axios | MIT |
| Tailwind CSS | MIT |
| Vite | MIT |

> 完整依赖树及其许可证可通过 `npm ci && npx license-checker --summary` 生成核对。

## Java 分析器（spoon-analyzer）

`spoon-analyzer/` 是本项目的 Java 侧子工程，用于 Java 源码的精确调用图分析。它**不由本仓库分发构建产物**，需使用者自行执行 `mvn package` 构建，因此其依赖在构建时才被拉取。

直接依赖：

| 组件 | 版本 | 许可证 |
|------|------|--------|
| [Spoon (spoon-core)](https://github.com/INRIA/spoon) | 11.2.0 | **CeCILL-C**（法国自由软件许可证，弱 copyleft，与 LGPL 性质类似） |
| [jackson-databind](https://github.com/FasterXML/jackson-databind) | 2.17.2 | Apache-2.0 |

传递依赖中需要特别注意的是 **Eclipse JDT Core（EPL-2.0）**，由 Spoon 引入用于 Java 源码解析。

### 合规提示

- `mvn package` 使用 maven-shade-plugin 打出 fat jar。若你**对外分发**该 jar，需同时满足：
  - CeCILL-C：保留 Spoon 的版权与许可声明
  - EPL-2.0：提供 Eclipse JDT Core 的源代码获取途径
- 若仅在内部部署使用、不对外分发 jar，则不触发上述分发义务。
- 本项目默认**不分发**该 jar（已在 `.gitignore` 中排除 `*.jar` 与 `target/`），以规避分发侧的许可义务。

## 被分析的目标仓库

运行时克隆到 `repo_storage/` 的代码仓库由使用者自行提供，其版权与许可证归各自所有者所有，不在本项目许可证覆盖范围内。使用者需自行确保对目标仓库拥有合法的访问与分析权利。
