#!/bin/bash
# 安装并启用 airecording systemd 开机自启服务
#
# 用法:
#   ./scripts/install-systemd-service.sh          # 安装系统级服务（需 sudo）
#   ./scripts/install-systemd-service.sh --user # 安装用户级服务（登录后自启，可配合 linger 实现开机自启）
#   ./scripts/install-systemd-service.sh --uninstall
#
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVICE_NAME="airecording"
SERVICE_USER="${SERVICE_USER:-$(whoami)}"
SERVICE_HOME="${SERVICE_HOME:-$(eval echo "~${SERVICE_USER}")}"
TEMPLATE="${ROOT_DIR}/scripts/airecording.service"
SCOPE="system"
ACTION="install"

usage() {
  cat <<EOF
用法:
  $0 [--user] [--uninstall] [--start] [--no-start]

选项:
  --user        安装到 ~/.config/systemd/user/（用户服务，无需 sudo）
  --uninstall   卸载并禁用服务
  --start       安装后立即启动
  --no-start    仅安装/启用，不启动（默认）
  -h, --help    显示帮助

开机自启（用户服务）:
  loginctl enable-linger ${SERVICE_USER}

常用命令:
  sudo systemctl status ${SERVICE_NAME}     # 系统服务状态
  sudo systemctl restart ${SERVICE_NAME}    # 重启
  sudo journalctl -u ${SERVICE_NAME} -f     # 查看日志

  systemctl --user status ${SERVICE_NAME}   # 用户服务状态
  systemctl --user restart ${SERVICE_NAME}
  journalctl --user -u ${SERVICE_NAME} -f
EOF
}

START_AFTER_INSTALL=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --user) SCOPE="user" ;;
    --uninstall) ACTION="uninstall" ;;
    --start) START_AFTER_INSTALL=1 ;;
    --no-start) START_AFTER_INSTALL=0 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知参数: $1"; usage; exit 1 ;;
  esac
  shift
done

build_path() {
  local node_dir=""
  if command -v node >/dev/null 2>&1; then
    node_dir="$(dirname "$(command -v node)")"
  fi
  local extras=()
  [[ -n "${node_dir}" ]] && extras+=("${node_dir}")
  extras+=(
    "${SERVICE_HOME}/.local/bin"
    "/usr/local/sbin"
    "/usr/local/bin"
    "/usr/sbin"
    "/usr/bin"
    "/sbin"
    "/bin"
  )
  local seen="" path=""
  for dir in "${extras[@]}"; do
    [[ -d "${dir}" ]] || continue
    if [[ ":${seen}:" != *":${dir}:"* ]]; then
      seen="${seen}:${dir}"
      path="${path}${path:+:}${dir}"
    fi
  done
  echo "${path}"
}

render_service_file() {
  local dest="$1"
  local wanted_by="$2"
  local scope="$3"
  local service_path user_directives=""
  service_path="$(build_path)"
  if [[ "${scope}" == "system" ]]; then
    user_directives=$'User='"${SERVICE_USER}"$'\nGroup='"${SERVICE_USER}"
  fi
  sed \
    -e "s|@PROJECT_ROOT@|${ROOT_DIR}|g" \
    -e "s|@SERVICE_HOME@|${SERVICE_HOME}|g" \
    -e "s|@SERVICE_PATH@|${service_path}|g" \
    -e "s|@WANTED_BY@|${wanted_by}|g" \
    -e "s|@USER_DIRECTIVES@|${user_directives}|g" \
    "${TEMPLATE}" > "${dest}"
}

install_system_service() {
  local unit_path="/etc/systemd/system/${SERVICE_NAME}.service"
  echo "安装系统服务: ${unit_path}"
  local tmp
  tmp="$(mktemp)"
  render_service_file "${tmp}" "multi-user.target" "system"
  sudo cp "${tmp}" "${unit_path}"
  rm -f "${tmp}"
  sudo systemctl daemon-reload
  sudo systemctl enable "${SERVICE_NAME}.service"
  echo "已启用开机自启: ${SERVICE_NAME}.service"
  if [[ "${START_AFTER_INSTALL}" -eq 1 ]]; then
    sudo systemctl restart "${SERVICE_NAME}.service"
    sudo systemctl status "${SERVICE_NAME}.service" --no-pager || true
  fi
}

install_user_service() {
  local unit_dir="${SERVICE_HOME}/.config/systemd/user"
  local unit_path="${unit_dir}/${SERVICE_NAME}.service"
  mkdir -p "${unit_dir}"
  echo "安装用户服务: ${unit_path}"
  render_service_file "${unit_path}" "default.target" "user"
  systemctl --user daemon-reload
  systemctl --user enable "${SERVICE_NAME}.service"
  echo "已启用用户服务自启: ${SERVICE_NAME}.service"
  echo "若需未登录也开机启动，请执行: loginctl enable-linger ${SERVICE_USER}"
  if [[ "${START_AFTER_INSTALL}" -eq 1 ]]; then
    systemctl --user restart "${SERVICE_NAME}.service"
    systemctl --user status "${SERVICE_NAME}.service" --no-pager || true
  fi
}

uninstall_system_service() {
  sudo systemctl disable "${SERVICE_NAME}.service" 2>/dev/null || true
  sudo systemctl stop "${SERVICE_NAME}.service" 2>/dev/null || true
  sudo rm -f "/etc/systemd/system/${SERVICE_NAME}.service"
  sudo systemctl daemon-reload
  echo "已卸载系统服务: ${SERVICE_NAME}"
}

uninstall_user_service() {
  systemctl --user disable "${SERVICE_NAME}.service" 2>/dev/null || true
  systemctl --user stop "${SERVICE_NAME}.service" 2>/dev/null || true
  rm -f "${SERVICE_HOME}/.config/systemd/user/${SERVICE_NAME}.service"
  systemctl --user daemon-reload
  echo "已卸载用户服务: ${SERVICE_NAME}"
}

[[ -f "${TEMPLATE}" ]] || { echo "缺少模板: ${TEMPLATE}"; exit 1; }
[[ -x "${ROOT_DIR}/start.sh" ]] || { echo "start.sh 不可执行: ${ROOT_DIR}/start.sh"; exit 1; }

case "${ACTION}:${SCOPE}" in
  install:system) install_system_service ;;
  install:user) install_user_service ;;
  uninstall:system) uninstall_system_service ;;
  uninstall:user) uninstall_user_service ;;
esac

echo
echo "项目目录: ${ROOT_DIR}"
echo "执行命令: ${ROOT_DIR}/start.sh"
echo "应用日志: ${ROOT_DIR}/server/logs/"
