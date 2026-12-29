#!/bin/bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ ! -f "$ROOT_DIR/start.sh" ]]; then
  echo "当前目录缺少 start.sh，请按 README.md 的「本地模型」分进程启动。" >&2
  exit 1
fi
exec bash "${ROOT_DIR}/start.sh" models "$@"
