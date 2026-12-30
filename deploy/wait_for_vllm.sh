#!/usr/bin/env bash
# Wait until both external vLLM endpoints are healthy before starting OLume.
set -u
timeout_s="${VLLM_WAIT_TIMEOUT_SEC:-180}"
deadline=$(( $(date +%s) + timeout_s ))
while [ "$(date +%s)" -lt "$deadline" ]; do
  if curl -fsS --noproxy "*" --max-time 5 http://127.0.0.1:8000/v1/models >/dev/null 2>&1 \
     && curl -fsS --noproxy "*" --max-time 5 http://127.0.0.1:8002/v1/models >/dev/null 2>&1; then
    echo "[wait_for_vllm] summary(8000) and ASR(8002) are ready"
    exit 0
  fi
  sleep 3
done
echo "[wait_for_vllm] timed out after ${timeout_s}s waiting for vLLM; starting main stack anyway (vLLM keeps auto-restarting)" >&2
exit 0
