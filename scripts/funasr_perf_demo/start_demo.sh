#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${ROOT}/server/venv/bin/python"
DEMO_DIR="${ROOT}/scripts/funasr_perf_demo"

if [[ ! -x "${PY}" ]]; then
  echo "未找到 ${PY}，请先创建 server/venv" >&2
  exit 1
fi

export FUNASR_DEMO_DEVICE="${FUNASR_DEMO_DEVICE:-cuda:0}"
export FUNASR_DEMO_PORT="${FUNASR_DEMO_PORT:-8898}"

echo "==> 预检模型（若未下载会自动拉取）"
"${PY}" "${DEMO_DIR}/install_models.py"

echo ""
echo "==> 启动演示页 http://127.0.0.1:${FUNASR_DEMO_PORT}/"
echo "    实时 streaming 需 funasr_server 在 10095 端口运行"
exec "${PY}" "${DEMO_DIR}/demo_server.py"
