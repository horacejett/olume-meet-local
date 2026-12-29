"""
Qwen3-ForcedAligner-0.6B 本地服务（使用官方 qwen-asr 包）。

提供 /align 端点，接受 audio_base64 + text，返回字符级时间戳。
启动方式:
  python model_services/aligner_server.py
或在 start.sh 中集成。

环境变量:
  ALIGNER_PORT          – 监听端口（默认 10096）
  ALIGNER_HOST          – 监听地址（默认 0.0.0.0）
  ALIGNER_MODEL_NAME    – 模型 ID（默认 Qwen/Qwen3-ForcedAligner-0.6B）
  ALIGNER_DEVICE        – 设备（默认 cuda:0）
  MODELSCOPE_CACHE      – ModelScope 缓存目录
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("[%(name)s] %(levelname)s: %(message)s"))
    logger.addHandler(_h)

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from flask import Flask, jsonify, request as flask_request

app = Flask(__name__)

_ALIGNER = None


def _resolve_model_path() -> str:
    """Return the model path, preferring local ModelScope cache."""
    name = (os.getenv("ALIGNER_MODEL_NAME") or "Qwen/Qwen3-ForcedAligner-0.6B").strip()
    ms_cache = os.getenv("MODELSCOPE_CACHE") or os.path.expanduser("~/.cache/modelscope")
    safe_name = name.replace("/", "/").replace(".", "___").replace("-", "-")
    org, model = name.split("/", 1) if "/" in name else ("", name)
    escaped_model = model.replace(".", "___").replace("-", "-")
    candidates = [
        os.path.join(ms_cache, "hub", "models", org, escaped_model),
        os.path.join(ms_cache, "hub", "models", name),
        os.path.join(ms_cache, "hub", name),
    ]
    for p in candidates:
        if os.path.isdir(p) and os.path.isfile(os.path.join(p, "config.json")):
            return p
    return name


def _get_aligner():
    """Lazy-load the ForcedAligner model."""
    global _ALIGNER
    if _ALIGNER is not None:
        return _ALIGNER

    import torch
    from qwen_asr import Qwen3ForcedAligner

    model_path = _resolve_model_path()
    device = (os.getenv("ALIGNER_DEVICE") or "cuda:0").strip()
    logger.info("[Aligner] 加载模型 %s → %s ...", model_path, device)

    _ALIGNER = Qwen3ForcedAligner.from_pretrained(
        model_path,
        dtype=torch.bfloat16,
        device_map=device,
    )
    logger.info("[Aligner] 模型加载完成")
    return _ALIGNER


@app.route("/align", methods=["POST"])
def align():
    payload = flask_request.get_json(silent=True) or {}
    audio_b64 = payload.get("audio_base64") or ""
    text = str(payload.get("text") or "").strip()
    language = str(payload.get("language") or "Chinese").strip()

    if not audio_b64:
        return jsonify({"error": "audio_base64 required", "alignment": []}), 400
    if not text:
        return jsonify({"error": "text required", "alignment": []}), 400

    try:
        aligner = _get_aligner()
    except Exception as e:
        logger.exception("[Aligner] 模型加载失败")
        return jsonify({"error": str(e), "alignment": []}), 503

    try:
        audio_uri = f"data:audio/wav;base64,{audio_b64}"
        results = aligner.align(audio=audio_uri, text=text, language=language)

        items = []
        if results and len(results) > 0:
            for item in results[0]:
                items.append({
                    "char": item.text,
                    "start": float(item.start_time),
                    "end": float(item.end_time),
                })

        return jsonify({"alignment": items, "provider": "qwen_asr"})
    except Exception as e:
        logger.exception("[Aligner] 对齐推理失败")
        return jsonify({"error": str(e), "alignment": []}), 500


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "aligner"})


if __name__ == "__main__":
    port = int(os.getenv("ALIGNER_PORT", "10096"))
    host = os.getenv("ALIGNER_HOST", "0.0.0.0")
    logger.info("[Aligner] 预加载模型...")
    try:
        _get_aligner()
    except Exception as e:
        logger.warning("[Aligner] 预加载失败（首次请求时重试）: %s", e)
    app.run(host=host, port=port, debug=False, use_reloader=False)
