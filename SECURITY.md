# 安全策略

## 支持的版本

| 版本 | 是否支持 |
|------|----------|
| main 分支 | ✅ |
| 历史 tag | ❌ |

## 报告漏洞

**请勿通过公开 Issue 披露安全漏洞。**

请通过 GitHub 的 [Private vulnerability reporting](https://docs.github.com/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability) 私下提交，或在 Issue 中仅描述现象并留下联系方式，由维护者转为私有讨论。

报告中请尽量包含：

- 漏洞类型与影响范围
- 复现步骤或 PoC
- 受影响的版本 / 提交号
- 可能的修复建议（如有）

我们会在 7 天内确认收到，并在修复后协调公开时间。

## 部署者的安全责任

本项目会克隆并解析用户提供的 Git 仓库，并调用大模型 API。部署到公网时请务必确认：

1. **修改 `AUTH_SECRET`** — 默认值 `change-me-in-production` 已明文写在仓库中。HS256 为对称算法，任何人拿到它都能签发任意用户（含管理员）的 JWT，无需密码
2. **设置 `DEBUG=false`** — 避免异常响应回显堆栈与内部路径
3. **配置 `CORS_ORIGINS`** — 默认仅放行本机开发端口
4. **限制网络出口** — 克隆仓库功能可被用于探测内网（`git_url` 由用户输入），建议在容器网络层面限制可访问的目标地址
5. **保管 LLM API Key** — 产生费用由部署者承担，建议为本项目单独创建低额度 Key
6. **反向代理后置时开启 `TRUST_PROXY`** — 否则限流会失效

## 已知非安全问题的设计取舍

- 限流计数默认保存在进程内存中，多实例部署时各实例独立计数。需要精确全局限流时请改用 Redis 计数器。
- 初始管理员密码在首次启动时打印到后端日志，这是为了简化首次部署，生产环境请在登录后立即修改。
