#!/bin/bash
# Shared foreground entry point for the app, models and systemd wrappers.
set -euo pipefail
cd "$(dirname "$0")/server"
export PATH="$PWD/.tools/node_modules/.bin:$PATH"
python_bin="$PWD/venv/bin/python"
if [[ ! -x "$python_bin" ]]; then
  case "${1:-}" in
    -h|--help) python_bin=python3 ;;
    *) echo '缺少 server/venv/bin/python。请按 README.md 的快速启动步骤准备环境。' >&2; exit 1 ;;
  esac
fi
exec "$python_bin" -B -u -m scripts.start_local "$@"
