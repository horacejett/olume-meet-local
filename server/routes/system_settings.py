"""系统配置 API：模型模式、实时转写开关与服务探活。"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from services import hotword_config, runtime_settings
from services.asr_hotwords import load_hotword_entries

system_bp = Blueprint("system", __name__)

_PROBE_TIMEOUT_SEC = 3.0


def _models_probe_url(raw_url: str, *, summary: bool) -> str:
    parsed = urlsplit(raw_url.strip())
    path = parsed.path.rstrip("/")
    if summary:
        if path.endswith("/chat/completions"):
            path = path[: -len("/chat/completions")].rstrip("/")
        models_path = f"{path}/models" if path else "/models"
    else:
        suffix = "/audio/transcriptions"
        if path.endswith(suffix):
            models_path = path[: -len(suffix)] + "/models"
        else:
            models_path = "/v1/models"
    return urlunsplit((parsed.scheme, parsed.netloc, models_path, "", ""))


def _http_get_json(url: str, api_key: str = "", timeout: float = _PROBE_TIMEOUT_SEC) -> tuple[int, object]:
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = int(getattr(resp, "status", 200) or 200)
        raw = resp.read()
    payload = None
    if raw:
        try:
            payload = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        except (ValueError, UnicodeDecodeError):
            payload = None
    return status, payload


def _error_detail(exc: Exception, api_key: str = "") -> str:
    if isinstance(exc, urllib.error.HTTPError):
        text = f"服务返回 HTTP {exc.code}"
    else:
        reason = getattr(exc, "reason", None) or exc
        text = str(reason) or type(exc).__name__
    if api_key:
        text = text.replace(api_key, "***")
    text = " ".join(text.split())
    return text[:200] or type(exc).__name__


def _probe_models(url: str, model: str, api_key: str, timeout: float = _PROBE_TIMEOUT_SEC) -> dict:
    start = time.monotonic()
    try:
        status, payload = _http_get_json(url, api_key, timeout)
        latency_ms = max(0, int(round((time.monotonic() - start) * 1000)))
        if not (200 <= status < 300):
            return {"ok": False, "model": model, "latencyMs": latency_ms, "detail": f"服务返回 HTTP {status}"}
        ids = []
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            ids = [row["id"] for row in payload["data"] if isinstance(row, dict) and isinstance(row.get("id"), str)]
        if model not in ids:
            return {
                "ok": False,
                "model": model,
                "latencyMs": latency_ms,
                "detail": f"服务在线，但模型列表中未找到 {model}",
            }
        return {"ok": True, "model": model, "latencyMs": latency_ms, "detail": "连接正常，模型可用"}
    except Exception as exc:
        latency_ms = max(0, int(round((time.monotonic() - start) * 1000)))
        return {
            "ok": False,
            "model": model,
            "latencyMs": latency_ms,
            "detail": _error_detail(exc, api_key),
        }


def _blank_online_probe(model: str) -> dict:
    return {"ok": False, "model": model, "latencyMs": 0, "detail": "请先配置在线模型接口地址"}


@system_bp.route("/settings", methods=["GET"])
@jwt_required()
def get_system_settings():
    return jsonify(runtime_settings.get_settings()), 200


@system_bp.route("/settings", methods=["PUT"])
@jwt_required()
def update_system_settings():
    partial = request.get_json(silent=True)
    try:
        settings = runtime_settings.save_settings(partial)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError:
        return jsonify({"error": "保存运行时配置失败，请检查目录权限"}), 500
    return jsonify(settings), 200


@system_bp.route("/settings/probe", methods=["POST"])
@jwt_required()
def probe_system_settings():
    body = request.get_json(silent=True)
    if body is not None and not isinstance(body, dict):
        return jsonify({"error": "请求体必须是 JSON 对象或为空"}), 400
    try:
        overrides = runtime_settings.validate_overrides(body or {}, allow_secrets=False)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    settings = {**runtime_settings.get_settings(), **overrides}

    if settings["modelMode"] == "local":
        summary = _probe_models(
            _models_probe_url(settings["localSummaryBaseUrl"], summary=True),
            settings["localSummaryModel"],
            (os.getenv("SUMMARY_OPENAI_API_KEY") or "").strip(),
        )
        asr = _probe_models(
            _models_probe_url(settings["localAsrEndpoint"], summary=False),
            settings["localAsrModel"],
            (os.getenv("QWEN_ASR_API_KEY") or os.getenv("LOCAL_MODEL_TOKEN") or "").strip(),
        )
    else:
        summary_base = settings["onlineSummaryBaseUrl"].strip()
        asr_endpoint = settings["onlineAsrEndpoint"].strip()
        summary = (
            _probe_models(
                _models_probe_url(summary_base, summary=True),
                settings["onlineSummaryModel"],
                runtime_settings.stored_online_summary_api_key(),
            )
            if summary_base
            else _blank_online_probe(settings["onlineSummaryModel"])
        )
        asr = (
            _probe_models(
                _models_probe_url(asr_endpoint, summary=False),
                settings["onlineAsrModel"],
                runtime_settings.stored_online_asr_api_key(),
            )
            if asr_endpoint
            else _blank_online_probe(settings["onlineAsrModel"])
        )

    return jsonify({"summary": summary, "asr": asr}), 200


@system_bp.route("/hotwords", methods=["GET"])
@jwt_required()
def get_hotwords():
    cfg = hotword_config.get_config()
    return jsonify({**cfg, "effectiveCount": len(load_hotword_entries())}), 200


@system_bp.route("/hotwords", methods=["PUT"])
@jwt_required()
def save_hotwords():
    try:
        cfg = hotword_config.save_config(request.get_json(silent=True))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify({**cfg, "effectiveCount": len(load_hotword_entries())}), 200
