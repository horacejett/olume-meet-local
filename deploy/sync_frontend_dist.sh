#!/usr/bin/env bash
# 构建前端生产包并同步到 nginx 静态目录 /var/www/olume（用于 80/443 生产静态服务）。
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLIENT_DIR="$REPO_ROOT/client"
WEB_ROOT="${1:-/var/www/olume}"

command -v node >/dev/null 2>&1 || { echo "缺少 node，无法构建前端" >&2; exit 1; }
cd "$CLIENT_DIR"
npm run build
mkdir -p "$WEB_ROOT"
find "$WEB_ROOT" -mindepth 1 -maxdepth 1 ! -name '.keep' -exec rm -rf {} +
cp -r "$CLIENT_DIR/dist/." "$WEB_ROOT/"
chmod -R a+rX "$WEB_ROOT"
echo "前端生产包已同步到 $WEB_ROOT"
