#!/bin/bash
# Print current resource usage for local model services.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVER_DIR="${ROOT_DIR}/server"

if [[ -f "${SERVER_DIR}/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  . "${SERVER_DIR}/.env"
  set +a
fi

FUNASR_PORT="${FUNASR_PORT:-10095}"
ALIGNER_PORT="${ALIGNER_PORT:-10096}"
SUMMARY_SERVER_PORT="${SUMMARY_SERVER_PORT:-8001}"

MODEL_NAMES=(
  "Qwen3-ASR"
  "FunASR"
  "ForcedAligner"
  "Summary"
)

MODEL_PORTS=(
  "8000"
  "${FUNASR_PORT}"
  "${ALIGNER_PORT}"
  "${SUMMARY_SERVER_PORT}"
)

MODEL_PATTERNS=(
  "qwen-asr-serve|Qwen3-ASR-1.7B"
  "model_services[.]funasr_server|model_services/funasr_server[.]py|funasr_server[.]py"
  "model_services[.]aligner_server|model_services/aligner_server[.]py|aligner_server[.]py"
  "model_services[.]summary_server|model_services/summary_server[.]py|summary_server[.]py"
)

human_mb() {
  local mb="${1:-0}"
  if (( mb >= 1024 )); then
    awk -v value="${mb}" 'BEGIN { printf "%.2f GiB", value / 1024 }'
  else
    printf "%d MiB" "${mb}"
  fi
}

join_by_comma() {
  local IFS=","
  echo "$*"
}

find_pids_by_pattern() {
  local pattern="$1"
  ps -eo pid=,args= \
    | awk -v pattern="${pattern}" -v self="$$" '
        $1 != self && $0 ~ pattern {
          print $1
        }
      '
}

find_pids_by_port() {
  local port="$1"
  local pids=""

  if command -v lsof >/dev/null 2>&1; then
    pids="$(lsof -tiTCP:"${port}" -sTCP:LISTEN 2>/dev/null || true)"
  fi

  if [[ -z "${pids}" ]] && command -v ss >/dev/null 2>&1; then
    pids="$(ss -ltnp "sport = :${port}" 2>/dev/null \
      | sed -nE 's/.*pid=([0-9]+).*/\1/p' \
      | sort -n \
      | uniq || true)"
  fi

  echo "${pids}"
}

children_of() {
  local parent="$1"
  ps -eo pid=,ppid= \
    | awk -v parent="${parent}" '$2 == parent { print $1 }'
}

collect_process_tree() {
  local pending=("$@")
  local seen=""
  local all=()

  while ((${#pending[@]} > 0)); do
    local pid="${pending[0]}"
    pending=("${pending[@]:1}")

    [[ -n "${pid}" ]] || continue
    if [[ " ${seen} " == *" ${pid} "* ]]; then
      continue
    fi
    if ! kill -0 "${pid}" 2>/dev/null; then
      continue
    fi

    seen="${seen} ${pid}"
    all+=("${pid}")

    while IFS= read -r child; do
      [[ -n "${child}" ]] && pending+=("${child}")
    done < <(children_of "${pid}")
  done

  printf "%s\n" "${all[@]}"
}

collect_model_pids() {
  local port="$1"
  local pattern="$2"
  local roots=()

  while IFS= read -r pid; do
    [[ -n "${pid}" ]] && roots+=("${pid}")
  done < <(find_pids_by_port "${port}")

  while IFS= read -r pid; do
    [[ -n "${pid}" ]] && roots+=("${pid}")
  done < <(find_pids_by_pattern "${pattern}")

  if ((${#roots[@]} == 0)); then
    return 0
  fi

  collect_process_tree "${roots[@]}" | sort -n | uniq
}

sum_ps_field() {
  local field="$1"
  shift
  local pids=("$@")

  if ((${#pids[@]} == 0)); then
    echo "0"
    return 0
  fi

  ps -o "${field}=" -p "$(join_by_comma "${pids[@]}")" 2>/dev/null \
    | awk '{ sum += $1 } END { printf "%.1f", sum + 0 }'
}

command_summary() {
  local pid="$1"
  ps -o args= -p "${pid}" 2>/dev/null \
    | awk '{ if (length($0) > 90) print substr($0, 1, 87) "..."; else print }'
}

load_gpu_process_rows() {
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    return 0
  fi

  nvidia-smi \
    --query-compute-apps=gpu_uuid,pid,process_name,used_memory \
    --format=csv,noheader,nounits 2>/dev/null || true
}

gpu_memory_for_pids() {
  local gpu_rows="$1"
  shift
  local pids_csv
  pids_csv="$(join_by_comma "$@")"

  awk -F',' -v pids="${pids_csv}" '
    BEGIN {
      split(pids, pid_values, ",")
      for (idx in pid_values) {
        wanted[pid_values[idx]] = 1
      }
    }
    {
      pid = $2
      mem = $4
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", pid)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", mem)
      if (pid in wanted) {
        sum += mem
      }
    }
    END { printf "%d", sum + 0 }
  ' <<< "${gpu_rows}"
}

print_gpu_overview() {
  if ! command -v nvidia-smi >/dev/null 2>&1; then
    echo "GPU: 未检测到 nvidia-smi，跳过 GPU 统计"
    return 0
  fi

  echo "GPU 概览:"
  nvidia-smi \
    --query-gpu=index,name,utilization.gpu,memory.used,memory.total \
    --format=csv,noheader,nounits 2>/dev/null \
    | awk -F',' '{
        for (i = 1; i <= NF; i++) {
          gsub(/^[[:space:]]+|[[:space:]]+$/, "", $i)
        }
        printf "  GPU %s | %s | 利用率 %s%% | 显存 %s MiB / %s MiB\n", $1, $2, $3, $4, $5
      }'
}

print_model_table() {
  local gpu_rows="$1"
  printf "%-15s %-8s %-18s %-10s %-12s %-12s %s\n" \
    "模型" "端口" "PID" "CPU%" "内存RSS" "GPU显存" "命令"
  printf "%-15s %-8s %-18s %-10s %-12s %-12s %s\n" \
    "---------------" "--------" "------------------" "----------" "------------" "------------" "----------------"

  for idx in "${!MODEL_NAMES[@]}"; do
    local name="${MODEL_NAMES[$idx]}"
    local port="${MODEL_PORTS[$idx]}"
    local pattern="${MODEL_PATTERNS[$idx]}"
    local pids=()

    while IFS= read -r pid; do
      [[ -n "${pid}" ]] && pids+=("${pid}")
    done < <(collect_model_pids "${port}" "${pattern}")

    if ((${#pids[@]} == 0)); then
      printf "%-15s %-8s %-18s %-10s %-12s %-12s %s\n" \
        "${name}" "${port}" "-" "-" "-" "-" "未运行"
      continue
    fi

    local cpu
    local rss_kb
    local rss_mb
    local gpu_mb
    local pid_text
    local root_command

    cpu="$(sum_ps_field "%cpu" "${pids[@]}")"
    rss_kb="$(sum_ps_field "rss" "${pids[@]}")"
    rss_mb="$(awk -v kb="${rss_kb}" 'BEGIN { printf "%d", kb / 1024 }')"
    gpu_mb="$(gpu_memory_for_pids "${gpu_rows}" "${pids[@]}")"
    pid_text="$(join_by_comma "${pids[@]}")"
    root_command="$(command_summary "${pids[0]}")"

    printf "%-15s %-8s %-18s %-10s %-12s %-12s %s\n" \
      "${name}" "${port}" "${pid_text}" "${cpu}" "$(human_mb "${rss_mb}")" "$(human_mb "${gpu_mb}")" "${root_command}"
  done
}

main() {
  local now
  local gpu_rows
  now="$(date '+%Y-%m-%d %H:%M:%S')"
  gpu_rows="$(load_gpu_process_rows)"

  echo "模型资源使用情况 - ${now}"
  echo "项目目录: ${ROOT_DIR}"
  echo
  print_gpu_overview
  echo
  print_model_table "${gpu_rows}"
}

main "$@"
