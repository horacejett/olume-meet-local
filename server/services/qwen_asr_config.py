"""Configuration shared by FunASR and the health probe for external Qwen ASR."""
from __future__ import annotations

import http.client
import json
import os
from urllib.parse import urlsplit, urlunsplit

from services import runtime_settings


def _explicit_mode_settings() -> dict | None:
    if "modelMode" in runtime_settings.raw_overrides():
        return runtime_settings.get_settings()
    return None


def endpoint() -> str:
    settings = _explicit_mode_settings()
    if settings is not None:
        if settings["modelMode"] == "online":
            return settings["onlineAsrEndpoint"].strip()
        return settings["localAsrEndpoint"].strip()
    port = os.getenv("QWEN_ASR_PORT") or "8000"
    return (
        os.getenv("QWEN_ASR_ENDPOINT_FOR_OFFLINE")
        or os.getenv("VLLM_ASR_ENDPOINT", "").replace("/v1/chat/completions", "/v1/audio/transcriptions")
        or f"http://127.0.0.1:{port}/v1/audio/transcriptions"
    ).strip()


def model_name() -> str:
    settings = _explicit_mode_settings()
    if settings is not None:
        if settings["modelMode"] == "online":
            return settings["onlineAsrModel"].strip()
        return settings["localAsrModel"].strip()
    return (os.getenv("QWEN_ASR_MODEL_NAME") or "Qwen/Qwen3-ASR-1.7B").strip()


def api_style() -> str:
    settings = _explicit_mode_settings()
    if settings is not None:
        return settings["onlineAsrApiStyle"] if settings["modelMode"] == "online" else "vllm"
    style = (os.getenv("QWEN_ASR_API_STYLE") or "vllm").strip().lower()
    if style not in ("vllm", "openai"):
        raise ValueError("QWEN_ASR_API_STYLE 仅支持 vllm 或 openai")
    return style


def _sibling(path: str) -> str | None:
    url = urlsplit(endpoint())
    suffix = "/audio/transcriptions"
    if not url.path.rstrip("/").endswith(suffix):
        return None
    base = url.path.rstrip("/")[:-len(suffix)]
    return urlunsplit(url._replace(path=base + path, fragment=""))


def health_endpoint() -> str | None:
    if "modelMode" not in runtime_settings.raw_overrides():
        configured = (os.getenv("QWEN_ASR_HEALTH_ENDPOINT") or "").strip()
        if configured:
            return configured
    return _sibling("/models")


def chat_endpoint() -> str | None:
    # No alternate host, port or unrelated realtime endpoint may receive a clip.
    return _sibling("/chat/completions") if api_style() == "vllm" else None


def request(url: str, *, timeout: int, body: bytes | None = None, content_type: str = "") -> bytes:
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("请配置有效的 Qwen ASR HTTP(S) 服务地址")
    headers = {}
    token = runtime_settings.effective_asr_api_key()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if content_type:
        headers["Content-Type"] = content_type
    client = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
    conn = client(parsed.hostname, parsed.port, timeout=timeout)
    try:
        target = urlunsplit(("", "", parsed.path or "/", parsed.query, ""))
        conn.request("GET" if body is None else "POST", target, body=body, headers=headers)
        resp = conn.getresponse()
        if not 200 <= resp.status < 300:
            raise RuntimeError(f"Qwen ASR HTTP {resp.status}")
        return resp.read()
    finally:
        conn.close()


def ready() -> bool:
    try:
        url = health_endpoint()
        if not url:
            return False
        raw = request(url, timeout=int(os.getenv("QWEN_ASR_HEALTH_TIMEOUT_SEC") or "5"))
        if urlsplit(url).path.rstrip("/").endswith("/models"):
            models = json.loads(raw).get("data", [])
            return any(row.get("id") == model_name() for row in models)
        return True
    except (OSError, ValueError, RuntimeError, http.client.HTTPException, TypeError, AttributeError):
        return False
