# AI Code Reader Backend

## 快速开始

```bash
# 一行启动：自动创建虚拟环境、安装依赖并启动服务
../scripts/start-backend.sh
```

等价于手动执行：

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

## 配置

复制 `.env.example` 为 `.env` 并填入配置：

```env
LLM_API_BASE=https://api.deepseek.com/v1
LLM_API_KEY=sk-your-api-key
LLM_MODEL=deepseek-chat
```
