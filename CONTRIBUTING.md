# 贡献指南

感谢你对 AI Code Reader 的关注！欢迎提交 Issue 与 Pull Request。

## 开发环境搭建

```bash
# 后端
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
pytest                      # 跑通测试再开始改动

# 前端
cd frontend
npm install
npm run dev
```

后端依赖 Redis 启动 Celery worker；本地不启动 Redis 时，解析任务会通过进程内 `asyncio.create_task` 执行，功能不受影响。

## 提交 Pull Request

1. Fork 本仓库并创建分支，分支名建议：`feat/xxx`、`fix/xxx`、`docs/xxx`
2. 完成改动后确认：
   - 后端：`pytest` 全部通过
   - 前端：`npm run lint` 与 `npx tsc --noEmit` 无报错
3. 补充或更新测试。修改解析引擎、鉴权、权限相关逻辑时**必须**附带测试
4. 提交信息使用 Conventional Commits 格式，例如：
   ```
   feat(parser): 支持 Kotlin 数据类的字段提取
   fix(auth): 修正 token 过期后仍返回 200 的问题
   ```
5. 在 PR 描述中说明改动动机、实现方式与验证结果

## 代码规范

- 后端遵循 PEP 8，注释与文档字符串使用简体中文（与现有代码保持一致）
- 前端使用 TypeScript 严格模式，组件放在 `src/components/<Name>/index.tsx`
- 新增配置项需同步更新 `backend/.env.example` 与 `部署文档.md` 的配置表
- 新增数据库字段需同时在 `backend/app/models/models.py` 与 `main.py` 的启动迁移中声明

## 提交 Issue

- Bug 反馈请附带：复现步骤、期望与实际行为、后端日志中的 `X-Trace-ID`、运行环境（OS / Python / Node 版本）
- 功能建议请说明使用场景与期望效果

## 行为准则

参与本项目即表示你同意遵守 [Contributor Covenant](https://www.contributor-covenant.org/version/2/1/code_of_conduct/) 行为准则。
