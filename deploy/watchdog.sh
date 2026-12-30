#!/usr/bin/env bash
# Periodic health watchdog: restarts persistently unhealthy managed units only.
set -u
LOCK=/tmp/olome-watchdog.lock
exec 9>"$LOCK"
flock -n 9 || exit 0

STATE_DIR=/run/olome-watchdog
mkdir -p "$STATE_DIR" 2>/dev/null || STATE_DIR=/tmp/olome-watchdog
mkdir -p "$STATE_DIR" 2>/dev/null || exit 0

COOLDOWN_SEC=180
FAIL_THRESHOLD=3

now_epoch=$(date +%s)

http_ok() {
  local url=$1 timeout_s=$2
  curl -fsS --noproxy "*" --max-time "$timeout_s" "$url" >/dev/null 2>&1
}

active_recording() {
  python3 - <<'PY'
import sqlite3, time
try:
    con = sqlite3.connect('file:/home/super/文档/install-meeting/olume-meet-local/server/meeting_assistant.db?mode=ro', uri=True, timeout=2)
    rows = con.execute("SELECT recording_heartbeat, updated_at FROM meetings WHERE status='RECORDING' AND source_type='REALTIME'").fetchall()
    import datetime
    now = datetime.datetime.now()
    for hb, upd in rows:
        raw = hb or upd
        if not raw:
            continue
        try:
            dt = datetime.datetime.fromisoformat(str(raw)[:26])
            if (now - dt).total_seconds() < 120:
                raise SystemExit(0)
        except ValueError:
            continue
except Exception:
    pass
raise SystemExit(1)
PY
}

check_unit() {
  local unit=$1 check_kind=$2
  # Respect intentional admin stop (inactive and not failed).
  if ! systemctl is-active --quiet "$unit" && ! systemctl is-failed --quiet "$unit"; then
    echo 0 > "$STATE_DIR/$unit.fails" 2>/dev/null || true
    return 0
  fi

  local active_state
  active_state=$(systemctl show -p ActiveState --value "$unit" 2>/dev/null || true)
  if [ "$active_state" = "activating" ] || [ "$active_state" = "reloading" ]; then
    echo 0 > "$STATE_DIR/$unit.fails" 2>/dev/null || true
    return 0
  fi

  local start_str start_epoch age
  start_str=$(systemctl show -p ActiveEnterTimestamp --value "$unit" 2>/dev/null || true)
  start_epoch=$(date -d "$start_str" +%s 2>/dev/null || echo "$now_epoch")
  case "$start_epoch" in ''|*[!0-9]*) start_epoch=$now_epoch ;; esac
  age=$((now_epoch - start_epoch))
  if [ "$age" -lt "${WATCHDOG_START_GRACE_SEC:-180}" ]; then
    echo 0 > "$STATE_DIR/$unit.fails" 2>/dev/null || true
    return 0
  fi

  local ok=1
  if [ "$check_kind" = "summary" ]; then
    http_ok http://127.0.0.1:8000/health 8 && http_ok http://127.0.0.1:8000/v1/models 8 || ok=0
  elif [ "$check_kind" = "asr" ]; then
    http_ok http://127.0.0.1:8002/health 8 && http_ok http://127.0.0.1:8002/v1/models 8 || ok=0
  elif [ "$check_kind" = "olome" ]; then
    http_ok http://127.0.0.1:9527/api/health 5 || ok=0
    http_ok http://127.0.0.1:8787/health 5 || ok=0
    http_ok http://127.0.0.1:5173/ 5 || ok=0
    http_ok http://127.0.0.1:8001/health 20 || ok=0
  fi

  if [ "$ok" -eq 1 ]; then
    echo 0 > "$STATE_DIR/$unit.fails" 2>/dev/null || true
    return 0
  fi

  local fails=0
  [ -f "$STATE_DIR/$unit.fails" ] && fails=$(cat "$STATE_DIR/$unit.fails" 2>/dev/null || echo 0)
  case "$fails" in ''|*[!0-9]*) fails=0 ;; esac
  fails=$((fails + 1))
  echo "$fails" > "$STATE_DIR/$unit.fails" 2>/dev/null || true
  echo "[watchdog] $unit unhealthy check #$fails"

  if [ "$fails" -lt "$FAIL_THRESHOLD" ]; then
    return 0
  fi

  local last=0
  [ -f "$STATE_DIR/$unit.last" ] && last=$(cat "$STATE_DIR/$unit.last" 2>/dev/null || echo 0)
  case "$last" in ''|*[!0-9]*) last=0 ;; esac
  if [ $((now_epoch - last)) -lt "$COOLDOWN_SEC" ]; then
    echo "[watchdog] $unit in restart cooldown, skipping restart"
    return 0
  fi

  if [ "$check_kind" = "olome" ] && active_recording; then
    echo "[watchdog] $unit unhealthy but a live recording is active; deferring restart to protect audio"
    return 0
  fi

  echo "[watchdog] restarting $unit after $fails failed checks"
  if systemctl reset-failed "$unit" >/dev/null 2>&1 && systemctl restart --no-block "$unit"; then
    echo "$now_epoch" > "$STATE_DIR/$unit.last"
    echo 0 > "$STATE_DIR/$unit.fails"
    echo "[watchdog] restart command succeeded for $unit"
  else
    echo "[watchdog] restart command FAILED for $unit" >&2
  fi
}

check_unit olome-vllm-summary.service summary
check_unit olome-vllm-asr.service asr
check_unit olome-meet.service olome
exit 0
