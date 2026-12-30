#!/usr/bin/env bash
# Install OLume + external vLLM systemd units, watchdog timer and enable autostart.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EXTERNAL_VLLM_DIR="${EXTERNAL_VLLM_DIR:-$(dirname "$REPO_DIR")}"
NVIDIA_LIBS_DIR="${NVIDIA_LIBS_DIR:-$EXTERNAL_VLLM_DIR/nvidia-580.178.04-libs}"
RUN_USER="${RUN_USER:-${SUDO_USER:-$(id -un)}}"
RUN_GROUP="$(id -gn "$RUN_USER")"

if [ ! -f "$EXTERNAL_VLLM_DIR/serve_vllm.sh" ] || [ ! -f "$EXTERNAL_VLLM_DIR/serve_asr_vllm.sh" ]; then
  echo "EXTERNAL_VLLM_DIR must contain serve_vllm.sh and serve_asr_vllm.sh" >&2
  exit 1
fi

SUDO=()
if [ "$(id -u)" -ne 0 ]; then SUDO=(sudo); fi

write_unit() {
  local name=$1 body=$2
  printf '%s\n' "$body" | "${SUDO[@]}" tee "/etc/systemd/system/$name" >/dev/null
}

write_unit olome-vllm-summary.service "[Unit]
Description=OLume Summary LLM vLLM (Qwen3.5-4B-AWQ, port 8000)
After=network.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$EXTERNAL_VLLM_DIR
Environment=HOME=$(getent passwd "$RUN_USER" | cut -d: -f6)
Environment=OLUME_REPO_DIR=$REPO_DIR
Environment=EXTERNAL_VLLM_DIR=$EXTERNAL_VLLM_DIR
ExecStartPre=/usr/bin/python3 $REPO_DIR/deploy/cleanup_stale.py summary-vllm
ExecStart=/bin/bash $EXTERNAL_VLLM_DIR/serve_vllm.sh
Restart=always
RestartSec=15
TimeoutStartSec=600
TimeoutStopSec=60
KillMode=control-group
LimitNOFILE=1048576
MemoryMax=20G
OOMScoreAdjust=200

[Install]
WantedBy=multi-user.target"

write_unit olome-vllm-asr.service "[Unit]
Description=OLume Offline ASR vLLM (Qwen3-ASR-1.7B-AWQ, port 8002)
After=network.target olome-vllm-summary.service
Wants=olome-vllm-summary.service
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$EXTERNAL_VLLM_DIR
Environment=HOME=$(getent passwd "$RUN_USER" | cut -d: -f6)
Environment=OLUME_REPO_DIR=$REPO_DIR
Environment=EXTERNAL_VLLM_DIR=$EXTERNAL_VLLM_DIR
ExecStartPre=/usr/bin/python3 $REPO_DIR/deploy/cleanup_stale.py asr-vllm
ExecStart=/bin/bash $EXTERNAL_VLLM_DIR/serve_asr_vllm.sh
Restart=always
RestartSec=15
TimeoutStartSec=600
TimeoutStopSec=60
KillMode=control-group
LimitNOFILE=1048576
MemoryMax=16G
OOMScoreAdjust=200

[Install]
WantedBy=multi-user.target"

write_unit olome-meet.service "[Unit]
Description=OLume Meeting Stack (FunASR, Summary bridge, Gateway, API, Web)
After=network.target olome-vllm-summary.service olome-vllm-asr.service nginx.service
Wants=olome-vllm-summary.service olome-vllm-asr.service nginx.service
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=$RUN_USER
Group=$RUN_GROUP
WorkingDirectory=$REPO_DIR
Environment=HOME=$(getent passwd "$RUN_USER" | cut -d: -f6)
Environment=USER=$RUN_USER
Environment=LANG=C.UTF-8
Environment=LC_ALL=C.UTF-8
Environment=OLUME_REPO_DIR=$REPO_DIR
Environment=EXTERNAL_VLLM_DIR=$EXTERNAL_VLLM_DIR
Environment=PATH=$REPO_DIR/server/.tools/node_modules/.bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=LD_LIBRARY_PATH=$NVIDIA_LIBS_DIR
ExecStartPre=/usr/bin/python3 $REPO_DIR/deploy/cleanup_stale.py olome
ExecStartPre=/bin/bash $REPO_DIR/deploy/wait_for_vllm.sh
ExecStart=/bin/bash $REPO_DIR/start.sh
Restart=always
RestartSec=15
TimeoutStartSec=900
TimeoutStopSec=60
KillMode=control-group
LimitNOFILE=1048576
MemoryMax=24G
OOMScoreAdjust=0

[Install]
WantedBy=multi-user.target"

write_unit olome-watchdog.service "[Unit]
Description=OLume health watchdog run

[Service]
Type=oneshot
Environment=OLUME_REPO_DIR=$REPO_DIR
Environment=EXTERNAL_VLLM_DIR=$EXTERNAL_VLLM_DIR
ExecStart=/bin/bash $REPO_DIR/deploy/watchdog.sh
Nice=10
TimeoutStartSec=120"

write_unit olome-watchdog.timer "[Unit]
Description=Run OLume health watchdog every 30 seconds

[Timer]
OnBootSec=120s
OnUnitActiveSec=30s
AccuracySec=5s
Unit=olome-watchdog.service

[Install]
WantedBy=timers.target"

"${SUDO[@]}" systemctl daemon-reload
"${SUDO[@]}" systemctl enable nginx.service olome-vllm-summary.service olome-vllm-asr.service olome-meet.service olome-watchdog.timer

if [ "${1:-}" = "--start" ]; then
  "${SUDO[@]}" systemctl start --no-block nginx.service
  "${SUDO[@]}" systemctl start --no-block olome-meet.service
  "${SUDO[@]}" systemctl start olome-watchdog.timer
fi

echo "Systemd units installed and enabled for user $RUN_USER."
