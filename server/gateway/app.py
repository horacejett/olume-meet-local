"""Local model gateway: routes to FunASR, Aligner, Summary.

Endpoints
---------
/asr/offline    – offline ASR via FunASR
/asr/align      – forced alignment via Qwen3-ForcedAligner-0.6B
/summary        – meeting summary via LLM
/template_analyze – Word summary template placeholder analysis via LLM
/health         – liveness check

注意：实时 ASR 已于 2026-05-13 全面切换到 FunASR ``paraformer-zh-streaming``，
后端 ``services/realtime_asr_funasr.py`` **直连 FunASR ``/ws/asr/streaming``**，
不再经本网关。``/asr/realtime`` 路由及所有 Qwen3-ASR 适配代码已下线。
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib import error, request

from flask import Flask, jsonify, request as flask_request

SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


def _load_env_file() -> None:
    env_path = SERVER_DIR / ".env"
    if not env_path.exists():
        return
    with env_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env_file()
app = Flask(__name__)


def _log_err(route: str, endpoint: str, exc: Exception) -> None:
    try:
        import traceback
        app.logger.warning("[gateway] %s -> %s 失败: %s: %s", route, endpoint, type(exc).__name__, exc)
        app.logger.debug(traceback.format_exc())
    except Exception:
        pass


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 20) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(url=url, data=body, headers=headers, method="POST")
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except error.HTTPError as exc:
        if exc.code != 422:
            raise
        raw = exc.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def _local_call(endpoint: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    token = (os.getenv("LOCAL_MODEL_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return _post_json(endpoint, payload, headers=headers, timeout=timeout)


def _extract_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


# ── /asr/offline ──────────────────────────────────────────────────────────────

@app.route("/asr/offline", methods=["POST"])
def asr_offline():
    payload = flask_request.get_json(silent=True) or {}
    endpoint = (os.getenv("LOCAL_OFFLINE_ASR_ENDPOINT") or "").strip()
    if endpoint:
        try:
            timeout = int(os.getenv("LOCAL_OFFLINE_ASR_TIMEOUT_SEC") or os.getenv("LOCAL_MODEL_TIMEOUT_SEC") or "600")
            data = _local_call(endpoint, payload, timeout=timeout)
            # A silent health sample can legitimately produce an empty list.
            # Preserve the old priority for non-empty aliases, but reject errors.
            lists = [data[key] for key in ("segments", "data", "results") if isinstance(data.get(key), list)]
            if lists and not data.get("error"):
                segments = next((rows for rows in lists if rows), [])
                return jsonify({"segments": segments, "provider": "local", "is_mock": False})
            _log_err("/asr/offline", endpoint, Exception(data.get("error") or "格式异常"))
        except Exception as e:
            _log_err("/asr/offline", endpoint, e)
    return jsonify({"error": "离线 ASR 服务不可用"}), 503


# ── /asr/align ────────────────────────────────────────────────────────────────

@app.route("/asr/align", methods=["POST"])
def asr_align():
    """Proxy to Qwen3-ForcedAligner-0.6B service."""
    payload = flask_request.get_json(silent=True) or {}
    endpoint = (os.getenv("FORCED_ALIGNER_ENDPOINT") or "").strip()
    if not endpoint:
        return jsonify({"error": "FORCED_ALIGNER_ENDPOINT 未配置", "alignment": []}), 503
    try:
        timeout = int(os.getenv("LOCAL_MODEL_TIMEOUT_SEC") or "30")
        data = _local_call(endpoint, payload, timeout=timeout)
        return jsonify(data)
    except Exception as e:
        _log_err("/asr/align", endpoint, e)
        return jsonify({"error": str(e), "alignment": []}), 500


# ── /summary ──────────────────────────────────────────────────────────────────

@app.route("/summary", methods=["POST"])
def summary():
    payload = flask_request.get_json(silent=True) or {}
    transcripts = payload.get("transcripts") or []
    focus_segments = payload.get("focusSegments") or []
    if not isinstance(transcripts, list):
        return jsonify({"error": "transcripts must be list"}), 400
    if not isinstance(focus_segments, list):
        return jsonify({"error": "focusSegments must be list"}), 400

    endpoint = (os.getenv("LOCAL_SUMMARY_ENDPOINT") or "").strip()
    if endpoint:
        try:
            timeout = int(
                os.getenv("LOCAL_SUMMARY_TIMEOUT_SEC")
                or os.getenv("SUMMARY_HTTP_TIMEOUT_SEC")
                or os.getenv("LOCAL_MODEL_TIMEOUT_SEC")
                or "600"
            )
            data = _local_call(endpoint, payload, timeout=timeout)
            quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
            all_part = data.get("all") or data.get("summary") or {}
            focus_part = data.get("focus")
            if not all_part and "choices" in data:
                content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
                all_part = _extract_json_object(content) or {}
            has_content = False
            if isinstance(all_part, dict):
                has_content = any(
                    (isinstance(all_part.get(key), list) and any(str(item).strip() for item in all_part.get(key) or []))
                    for key in ("conclusions", "decisions", "todos")
                )
            if has_content:
                if quality.get("status") and quality.get("status") != "passed":
                    _log_err(
                        "/summary",
                        endpoint,
                        Exception(
                            "会议总结质量门禁未通过但仍返回可用结果: "
                            + ", ".join(str(item) for item in (quality.get("issues") or []))
                        ),
                    )
                return jsonify(
                    {
                        "all": all_part,
                        "focus": focus_part,
                        "quality": quality,
                        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                        "provider": "local",
                        "is_mock": False,
                    }
                )
            if quality.get("status") != "passed":
                issues = quality.get("issues") if isinstance(quality.get("issues"), list) else []
                detail = ", ".join(str(item) for item in issues) or "quality_gate_missing"
                _log_err("/summary", endpoint, Exception(f"会议总结需要人工核查: {detail}"))
                return jsonify({"error": f"会议总结需要人工核查: {detail}", "quality": quality}), 422
            if isinstance(all_part, dict):
                return jsonify(
                    {
                        "all": all_part,
                        "focus": focus_part,
                        "quality": quality,
                        "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else {},
                        "provider": "local",
                        "is_mock": False,
                    }
                )
            err = data.get("error") or "总结模型返回空结果"
            _log_err("/summary", endpoint, Exception(err))
            return jsonify({"error": err}), 503
        except Exception as e:
            _log_err("/summary", endpoint, e)
            return jsonify({"error": f"总结服务调用失败: {e}"}), 503

    return jsonify({"error": "会议总结服务不可用"}), 503


@app.route("/qa", methods=["POST"])
def qa():
    payload = flask_request.get_json(silent=True) or {}
    endpoint = (os.getenv("LOCAL_SUMMARY_ENDPOINT") or "").strip()
    if endpoint.endswith("/summary"):
        endpoint = endpoint.rsplit("/", 1)[0] + "/qa"
    elif endpoint:
        endpoint = endpoint.rstrip("/") + "/qa"
    if endpoint:
        try:
            timeout = int(os.getenv("LOCAL_MODEL_TIMEOUT_SEC") or os.getenv("SUMMARY_HTTP_TIMEOUT_SEC") or "600")
            data = _local_call(endpoint, payload, timeout=timeout)
            return jsonify(data)
        except Exception as e:
            _log_err("/qa", endpoint, e)
            return jsonify({"error": f"会议问答服务调用失败: {e}"}), 503

    return jsonify({"error": "会议问答服务不可用"}), 503


@app.route("/template_analyze", methods=["POST"])
def template_analyze():
    payload = flask_request.get_json(silent=True) or {}
    endpoint = (os.getenv("LOCAL_SUMMARY_ENDPOINT") or "").strip()
    if endpoint.endswith("/summary"):
        endpoint = endpoint.rsplit("/", 1)[0] + "/template_analyze"
    elif endpoint:
        endpoint = endpoint.rstrip("/") + "/template_analyze"
    if endpoint:
        try:
            timeout = int(os.getenv("LOCAL_MODEL_TIMEOUT_SEC") or os.getenv("SUMMARY_HTTP_TIMEOUT_SEC") or "120")
            data = _local_call(endpoint, payload, timeout=timeout)
            return jsonify(data)
        except Exception as e:
            _log_err("/template_analyze", endpoint, e)
            return jsonify({"error": f"模板识别服务调用失败: {e}"}), 503

    return jsonify({"error": "模板识别服务不可用"}), 503


# ── /health ───────────────────────────────────────────────────────────────────

@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "gateway"})


if __name__ == "__main__":
    host = os.getenv("GATEWAY_HOST") or "0.0.0.0"
    port = int(os.getenv("GATEWAY_PORT") or "8787")
    app.run(host=host, port=port, debug=True)
