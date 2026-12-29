#!/usr/bin/env bash
# Client 前端依赖安装脚本（需已安装 Node.js 与 npm）
set -e
cd "$(dirname "$0")/client"

if ! command -v npm &>/dev/null; then
  if [ -s "$HOME/.nvm/nvm.sh" ]; then
    echo "未找到 npm，尝试加载 nvm..."
    . "$HOME/.nvm/nvm.sh"
    nvm use default 2>/dev/null || nvm use node 2>/dev/null || true
  fi
fi

if ! command -v npm &>/dev/null; then
  echo "错误: 未找到 npm。请先安装 Node.js 18+ (https://nodejs.org 或 nvm)。"
  exit 1
fi

echo "使用 Node: $(node -v) 与 npm: $(npm -v)"
if [[ "${1:-}" == "--locked" ]]; then
  npm ci --include=dev --no-audit --no-fund
else
  npm install
fi
echo "Client 依赖安装完成。可运行: cd client && npm run dev"
