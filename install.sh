#!/bin/bash
# Bootstrap only. Never source .env as shell code and never run pip/npm through sudo.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
ROOT="$PWD"
PYTHON="${PYTHON_BIN:-python3}"
VENV="$ROOT/server/venv"
NODE_TOOLS="$ROOT/server/.tools"
export PATH="$NODE_TOOLS/node_modules/.bin:$PATH"
check=0
system=1
web=1
for arg in "$@"; do
  case "$arg" in
    --check) check=1 ;;
    --skip-system) system=0 ;;
    --no-client) web=0 ;;
    -h|--help)
      cat <<'HELP'
用法  ./install.sh [--check] [--skip-system] [--no-client]
适用 Ubuntu / Debian + NVIDIA。请先安装显卡驱动，量化 Qwen ASR 由外部提供。
  --check        只检查现有安装和配置，不安装、不下载、不启动服务
  --skip-system  系统依赖由管理员提供，跳过 apt
  --no-client    不安装或检查网页端
HELP
      exit 0 ;;
    *) echo "未知参数。请执行 ./install.sh --help" >&2; exit 2 ;;
  esac
done

die() { echo "$1" >&2; exit 1; }
node_ready() {
  command -v npm >/dev/null && command -v node >/dev/null &&
    node -e 'const [m,n]=process.versions.node.split(".").map(Number);process.exit(m>=24 || m===22 && n>=13 || m===20 && n>=19 ? 0 : 1)'
}

if [[ "$check" == 0 ]]; then
  [[ "$(uname -s)" == Linux && -f /etc/debian_version ]] || die "安装目标为 Ubuntu / Debian。"
  # The launcher owns these locks for its entire lifetime. Never replace a live
  # installation's environments or client/node_modules.
  command -v flock >/dev/null || die "请先安装 util-linux（flock）。"
  mkdir -p server/.run
  exec 7>>server/.run/install.lock 8>>server/.run/app.lock 9>>server/.run/models.lock
  flock -n 7 && flock -n 8 && flock -n 9 || die "安装器或会议服务正在运行。请先保存会议并正常退出。"
  command -v nvidia-smi >/dev/null && nvidia-smi -L | grep -q '^GPU ' ||
    die "未检测到可用 NVIDIA 驱动和 GPU。请先检查 nvidia-smi，再重试。"
  if [[ "$system" == 1 ]]; then
    packages=(ca-certificates git python3 python3-venv python3-dev build-essential pkg-config ffmpeg libsndfile1 libgomp1 libgl1)
    if [[ "$web" == 1 ]] && ! command -v npm >/dev/null; then packages+=(nodejs npm); fi
    missing=()
    for package in "${packages[@]}"; do
      if [[ "$(dpkg-query -W -f='${Status}' "$package" 2>/dev/null || true)" != 'install ok installed' ]]; then
        missing+=("$package")
      fi
    done
    if (( ${#missing[@]} )); then
      apt=(apt-get)
      if (( EUID != 0 )); then
        command -v sudo >/dev/null || die "系统包尚未安装，请管理员安装缺少的包后再执行 --skip-system。"
        apt=(sudo apt-get)
      fi
      echo "安装缺少的系统依赖：${missing[*]}"
      "${apt[@]}" update
      "${apt[@]}" install -y --no-install-recommends "${missing[@]}"
    fi
  fi
  "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3,10))' ||
    die "需要 Python 3.10 或以上版本。可用 PYTHON_BIN 指定解释器。"
  if [[ ! -x "$VENV/bin/python" ]]; then "$PYTHON" -m venv "$VENV"; fi
  "$VENV/bin/python" -m pip install --upgrade pip wheel setuptools
  "$VENV/bin/python" -m pip install -r server/requirements.txt
  if [[ "$web" == 1 ]]; then
    if ! node_ready; then
      command -v npm >/dev/null || die "缺少 npm，请准备 Node.js 和 npm 后重试。"
      echo "系统 Node.js 版本不满足网页锁文件要求，安装项目专用 Node.js 22。"
      npm install --no-save --no-package-lock --no-fund --no-audit --prefix "$NODE_TOOLS" node@22 npm@10
      hash -r
    fi
    node_ready || die "项目 Node.js 不可用。"
    bash install-client.sh --locked
  fi
fi
[[ -x "$VENV/bin/python" ]] || die "缺少主虚拟环境，请先执行 ./install.sh。"
if [[ "$web" == 1 ]]; then node_ready || die "网页端需要 Node.js 20.19+、22.13+ 或 24+ 及 npm。"; fi
cd server
exec "$VENV/bin/python" -B -u -m scripts.install_local "$@"
