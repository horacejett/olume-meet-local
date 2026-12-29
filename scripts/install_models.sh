#!/bin/bash
# 生产环境模型安装脚本：安装 Python 依赖并可选下载模型到本地
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
SERVER_DIR="${ROOT_DIR}/server"
VENV="${SERVER_DIR}/venv"
SUMMARY_VENV="${SUMMARY_VENV_PATH:-${SERVER_DIR}/venv_summary}"
SUMMARY_PYTHON_BIN="${SUMMARY_PYTHON_BIN:-python3}"
SUMMARY_TRANSFORMERS_SPEC="${SUMMARY_TRANSFORMERS_SPEC:-transformers>=5,<6}"
SUMMARY_TORCH_SPEC="${SUMMARY_TORCH_SPEC:-torch}"
SUMMARY_SERVER_FLASK_SPEC="${SUMMARY_SERVER_FLASK_SPEC:-Flask>=3,<4}"

if [[ ! -d "${VENV}" ]]; then
  echo "未找到虚拟环境: ${VENV}"
  echo "请先执行: cd ${SERVER_DIR} && python3 -m venv venv && ./venv/bin/pip install -r requirements.txt"
  exit 1
fi

PIP="${VENV}/bin/pip"
PYTHON="${VENV}/bin/python"
QWEN_ASR_MODEL_ID="${QWEN_ASR_MODEL_ID:-Qwen/Qwen3-ASR-1.7B}"
ALIGNER_MODEL_ID="${ALIGNER_MODEL_ID:-Qwen/Qwen3-ForcedAligner-0.6B}"
SUMMARY_MODEL_ID="${SUMMARY_MODEL:-Qwen/Qwen3.5-4B}"
if [[ "${SUMMARY_MODEL_ID}" != */* ]]; then
  SUMMARY_MODEL_ID="Qwen/${SUMMARY_MODEL_ID}"
fi

model_cache_exists() {
  local model_id="$1"
  local key="${model_id//\//--}"
  local hf_home="${HF_HOME:-$HOME/.cache/huggingface}"
  local ms_home="${MODELSCOPE_CACHE:-$HOME/.cache/modelscope}"
  is_valid_cache_dir() {
    local cache_dir="$1"
    [[ -d "${cache_dir}" ]] || return 1
    # HF/ModelScope 常见结构：snapshots 或 blobs 非空
    if compgen -G "${cache_dir}/snapshots/*" >/dev/null; then
      return 0
    fi
    if compgen -G "${cache_dir}/blobs/*" >/dev/null; then
      return 0
    fi
    # 兼容部分扁平结构：目录中存在典型模型文件
    if compgen -G "${cache_dir}/*.json" >/dev/null || \
       compgen -G "${cache_dir}/*.safetensors" >/dev/null || \
       compgen -G "${cache_dir}/*.bin" >/dev/null; then
      return 0
    fi
    return 1
  }

  # HuggingFace cache: ~/.cache/huggingface/hub/models--org--name
  if is_valid_cache_dir "${hf_home}/hub/models--${key}"; then
    return 0
  fi
  # ModelScope cache (多种路径布局)
  if is_valid_cache_dir "${ms_home}/hub/${model_id}"; then
    return 0
  fi
  if is_valid_cache_dir "${ms_home}/hub/models/${model_id}"; then
    return 0
  fi
  if is_valid_cache_dir "${ms_home}/hub/models--${key}"; then
    return 0
  fi
  # 兼容部分环境下扁平目录缓存
  if is_valid_cache_dir "${ms_home}/${model_id}" || is_valid_cache_dir "${ms_home}/models/${model_id}"; then
    return 0
  fi
  return 1
}

# 参数：
# --download-models      非交互式预下载模型
# --split-summary-venv      将会议总结(transformers)安装到独立虚拟环境
# --summary-venv-path PATH  指定会议总结独立虚拟环境路径（默认 server/venv_summary）
# --summary-python PY       指定创建会议总结独立虚拟环境的 Python（默认 python3）
AUTO_DOWNLOAD=0
SPLIT_SUMMARY_VENV=0
EXTERNAL_QWEN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --external-qwen)
      # install.sh owns download and verification, using server/.env.
      EXTERNAL_QWEN=1
      SPLIT_SUMMARY_VENV=1
      shift
      ;;
    --download-models)
      AUTO_DOWNLOAD=1
      shift
      ;;
    --split-summary-venv)
      SPLIT_SUMMARY_VENV=1
      shift
      ;;
    --summary-venv-path)
      SUMMARY_VENV="$2"
      shift 2
      ;;
    --summary-python)
      SUMMARY_PYTHON_BIN="$2"
      shift 2
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

get_python_mm() {
  local py_bin="$1"
  "${py_bin}" - <<'PY'
import sys
print(f"{sys.version_info.major}.{sys.version_info.minor}")
PY
}

python_ge_310() {
  local py_bin="$1"
  "${py_bin}" - <<'PY'
import sys
raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
PY
}

MAIN_PY_MM="$(get_python_mm "${PYTHON}")"

echo "使用主虚拟环境: ${VENV}"
echo "主虚拟环境 Python 版本: ${MAIN_PY_MM}"

if [[ "${SPLIT_SUMMARY_VENV}" -eq 0 ]] && ! python_ge_310 "${PYTHON}"; then
  echo ""
  echo "检测到主虚拟环境 Python<3.10，无法安装 ${SUMMARY_TRANSFORMERS_SPEC}。"
  if command -v python3.10 >/dev/null 2>&1; then
    SPLIT_SUMMARY_VENV=1
    SUMMARY_PYTHON_BIN="${SUMMARY_PYTHON_BIN:-python3.10}"
    if [[ "${SUMMARY_PYTHON_BIN}" == "python3" ]]; then
      SUMMARY_PYTHON_BIN="python3.10"
    fi
    echo "已自动切换为分离模式：ASR/FunASR 在主环境，Summary 在独立环境。"
    echo "将使用 ${SUMMARY_PYTHON_BIN} 创建 Summary 虚拟环境。"
  else
    echo "未找到 python3.10。请先安装 Python 3.10+，然后执行："
    echo "  ./scripts/install_models.sh --split-summary-venv --summary-python python3.10"
    echo "或使用不推荐的降级方案（可能不支持 Qwen3.5 总结模型）："
    echo "  SUMMARY_TRANSFORMERS_SPEC='transformers>=4,<5' ./scripts/install_models.sh --split-summary-venv"
    exit 1
  fi
fi

if [[ "${SPLIT_SUMMARY_VENV}" -eq 1 ]]; then
  echo "启用分离模式：ASR/FunASR 与 Summary(transformers) 使用不同虚拟环境"
  echo "安装 ASR/FunASR 依赖到主虚拟环境 ..."
  # Match requirements-models.txt. ERes2Net loads modelscope.pipelines on /health.
  if [[ "$EXTERNAL_QWEN" -eq 1 ]]; then
    constraints="$SERVER_DIR/constraints-gpu.txt"
    torch_install=(install -c "$constraints")
    if [[ -n "${TORCH_INDEX_URL:-}" ]]; then torch_install+=(--index-url "$TORCH_INDEX_URL"); fi
    "$PIP" "${torch_install[@]}" torch torchaudio torchvision
    "$PIP" install -c "$constraints" "funasr[all]>=1.0.0" "modelscope[framework]" soundfile
  else
    "$PIP" install "qwen-asr[vllm]>=0.0.6" "funasr[all]>=1.0.0" "modelscope[framework]" soundfile
  fi
else
  echo "安装模型相关依赖 (requirements-models.txt) ..."
  "${PIP}" install -r "${SERVER_DIR}/requirements-models.txt"
fi

if [[ "${SPLIT_SUMMARY_VENV}" -eq 1 ]]; then
  echo ""
  if [[ ! -x "${SUMMARY_VENV}/bin/python" ]]; then
    echo "创建 Summary 独立虚拟环境: ${SUMMARY_VENV}"
    "${SUMMARY_PYTHON_BIN}" -m venv "${SUMMARY_VENV}"
  fi

  SUMMARY_PIP="${SUMMARY_VENV}/bin/pip"
  SUMMARY_PYTHON="${SUMMARY_VENV}/bin/python"

  echo "安装 Summary(transformers) 依赖到独立虚拟环境 ..."
  "${SUMMARY_PIP}" install -U pip wheel setuptools
  if [[ "$EXTERNAL_QWEN" -eq 1 ]]; then
    "${SUMMARY_PIP}" "${torch_install[@]}" "${SUMMARY_TORCH_SPEC}"
    "${SUMMARY_PIP}" install -c "$constraints" "${SUMMARY_TRANSFORMERS_SPEC}" "${SUMMARY_SERVER_FLASK_SPEC}" accelerate bitsandbytes
  else
    "${SUMMARY_PIP}" install -U "${SUMMARY_TRANSFORMERS_SPEC}" "${SUMMARY_TORCH_SPEC}" "${SUMMARY_SERVER_FLASK_SPEC}" accelerate bitsandbytes
  fi
  if ! "${SUMMARY_PIP}" check; then
    echo ""
    echo "Summary 独立环境依赖存在冲突。"
    echo "可尝试调整以下环境变量后重试:"
    echo "  SUMMARY_TRANSFORMERS_SPEC='transformers>=5,<6'"
    echo "  SUMMARY_TORCH_SPEC='torch'"
    exit 1
  fi

  echo "验证 Summary 环境的 qwen3_5 支持 ..."
  "${SUMMARY_PYTHON}" - <<'PY'
import bitsandbytes
import torch
import transformers
from transformers.models.auto.configuration_auto import CONFIG_MAPPING
print(f"summary env transformers: {getattr(transformers, '__version__', 'unknown')}")
print(f"summary env torch: {getattr(torch, '__version__', 'unknown')}")
print(f"summary env bitsandbytes: {getattr(bitsandbytes, '__version__', 'unknown')}")
print(f"qwen3_5 supported: {'qwen3_5' in CONFIG_MAPPING}")
PY

  echo ""
  echo "请在 server/.env 中配置："
  echo "  SUMMARY_MODEL=${SUMMARY_MODEL_ID}"
  echo "  SUMMARY_SERVER_PYTHON=${SUMMARY_PYTHON}"
fi

if [[ "$EXTERNAL_QWEN" -eq 1 ]]; then
  exit 0
fi

MODELSCOPE_CACHE="${MODELSCOPE_CACHE:-$HOME/.cache/modelscope}"
export MODELSCOPE_CACHE
echo ""
if [[ "$AUTO_DOWNLOAD" -eq 1 ]]; then
  ans="y"
else
  echo "是否预下载模型到本地? (y/N)"
  echo "  - ${QWEN_ASR_MODEL_ID} (实时转写)"
  echo "  - ${ALIGNER_MODEL_ID} (精确时间戳对齐)"
  echo "  - ${SUMMARY_MODEL_ID} (会议总结 LLM)"
  read -r ans
fi
if [[ "$ans" == [Yy] || "$ans" == [Yy][Ee][Ss] ]]; then
  if model_cache_exists "${QWEN_ASR_MODEL_ID}"; then
    echo "检测到 Qwen3-ASR 模型缓存，跳过下载: ${QWEN_ASR_MODEL_ID}"
  else
    echo "下载 ${QWEN_ASR_MODEL_ID} 到 ${MODELSCOPE_CACHE} ..."
    "${PYTHON}" -c "
from modelscope.hub.snapshot_download import snapshot_download
snapshot_download('${QWEN_ASR_MODEL_ID}', cache_dir='${MODELSCOPE_CACHE}')
" 2>/dev/null || echo "  (若失败可忽略，首次启动 qwen-asr-serve 时会自动下载)"
  fi

  if model_cache_exists "${ALIGNER_MODEL_ID}"; then
    echo "检测到 ForcedAligner 模型缓存，跳过下载: ${ALIGNER_MODEL_ID}"
  else
    echo "下载 ${ALIGNER_MODEL_ID} 到 ${MODELSCOPE_CACHE} ..."
    "${PYTHON}" -c "
from modelscope.hub.snapshot_download import snapshot_download
snapshot_download('${ALIGNER_MODEL_ID}', cache_dir='${MODELSCOPE_CACHE}')
" 2>/dev/null || echo "  (若失败可忽略，首次启动 aligner_server 时会自动下载)"
  fi

  if model_cache_exists "${SUMMARY_MODEL_ID}"; then
    echo "检测到会议总结模型缓存，跳过下载: ${SUMMARY_MODEL_ID}"
  else
    echo "预下载 ${SUMMARY_MODEL_ID} (会议总结 LLM)..."
    if SUMMARY_MODEL="${SUMMARY_MODEL_ID}" "${PYTHON}" "${ROOT_DIR}/scripts/download_llm_model.py"; then
      echo "  会议总结 LLM 预下载成功。"
    else
      echo "  (若失败可忽略，首次启动 summary_server 时会自动下载；国内可设 HF_ENDPOINT=https://hf-mirror.com)"
    fi
  fi
fi

echo ""
echo "预下载并校验 FunASR paraformer-zh-diar（使用 CPU，首次较慢）..."
if "${PYTHON}" "${ROOT_DIR}/scripts/install_funasr_model.py"; then
  echo "FunASR 模型安装并校验成功。"
else
  echo "FunASR 模型预加载失败，请检查网络或依赖。首次启动服务时仍会尝试自动下载。" >&2
fi
echo ""
echo "安装完成。请按 README.md 分进程启动服务。"
