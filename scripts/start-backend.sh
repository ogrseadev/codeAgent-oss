#!/usr/bin/env bash
# 后端一行启动：自动创建虚拟环境 -> 按需安装依赖 -> 启动 uvicorn
#
# 用法（仓库根目录执行）：
#   ./scripts/start-backend.sh              # 默认 8000 端口，开启 --reload
#   PORT=8080 ./scripts/start-backend.sh    # 指定端口
#   ./scripts/start-backend.sh --workers 4  # 额外参数透传给 uvicorn
#
# 首次运行请先在 backend/.env 配置 LLM_API_KEY（可参考 backend/.env.example）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
VENV_DIR="$BACKEND_DIR/venv"
PORT_VALUE="${PORT:-8000}"

cd "$BACKEND_DIR"

# 1. 虚拟环境（不存在才创建）
if [ ! -d "$VENV_DIR" ]; then
  echo "==> 创建虚拟环境: $VENV_DIR"
  python3 -m venv "$VENV_DIR"
fi
# shellcheck disable=SC1091
source "$VENV_DIR/bin/activate"

# 2. 依赖（首次或 requirements.txt 更新后才安装，重复启动秒开）
STAMP="$VENV_DIR/.requirements.stamp"
if [ ! -f "$STAMP" ] || [ requirements.txt -nt "$STAMP" ]; then
  echo "==> 安装依赖 requirements.txt"
  pip install --disable-pip-version-check -q -r requirements.txt
  touch "$STAMP"
fi

# 3. 环境文件提示（不阻断启动，缺少配置时后端自身会给出明确报错）
if [ ! -f .env ]; then
  echo "==> 提示：未找到 backend/.env，将使用默认配置；如需接入大模型请复制 .env.example 并填入 LLM_API_KEY"
fi

echo "==> 启动后端: http://localhost:$PORT_VALUE (API 文档 /docs)"
exec uvicorn app.main:app --reload --host 0.0.0.0 --port "$PORT_VALUE" "$@"
