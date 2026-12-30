"""Model health checks for ASR/diarization/summary providers.

2026-05-13 重构：实时 ASR 不再走 ``REALTIME_ASR_ENDPOINT`` (Qwen3-ASR + 网关 HTTP)，
改为直连 FunASR 单进程的 ``paraformer-zh-streaming`` 流式 WebSocket。本模块的
``realtime_asr`` 健康项相应改为探活 FunASR ``/health`` 端点中 ``streaming.status``
字段，避免引入新的 WS 客户端探活依赖。
"""
from __future__ import annotations

import base64
import io
import json
import os
import time
import wave
from typing import Any
from urllib import error, request


def _post_json(url: str, payload: dict[str, Any], timeout_sec: int = 5) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url=url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with request.urlopen(req, timeout=timeout_sec) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def _silent_wav_base64(duration_ms: int = 300, sample_rate: int = 16000) -> str:
    frames = max(1, int(sample_rate * duration_ms / 1000))
    pcm = b"\x00\x00" * frames
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav_fp:
        wav_fp.setnchannels(1)
        wav_fp.setsampwidth(2)
        wav_fp.setframerate(sample_rate)
        wav_fp.writeframes(pcm)
    return base64.b64encode(buf.getvalue()).decode("utf-8")


def _status_from_probe(ok: bool, is_mock: bool, detail: str) -> dict[str, Any]:
    if not ok:
        return {"status": "down", "ok": False, "detail": detail}
    if is_mock:
        return {"status": "degraded", "ok": False, "detail": detail}
    return {"status": "healthy", "ok": True, "detail": detail}


def _summary_health_url() -> str:
    explicit = (os.getenv("SUMMARY_HEALTH_ENDPOINT") or "").strip()
    if explicit:
        return explicit
    base = (os.getenv("SUMMARY_HTTP_ENDPOINT") or "http://127.0.0.1:8001/summary").strip().rstrip("/")
    if base.endswith("/summary"):
        return base[:-len("/summary")] + "/health"
    return base + "/health"


def _probe_http(name: str, provider_env: str, endpoint_env: str, payload: dict[str, Any] | None = None, *, method: str = 'POST', endpoint: str | None = None) -> dict[str, Any]:
    provider = (os.getenv(provider_env) or "http").strip().lower()
    endpoint = (endpoint or os.getenv(endpoint_env) or "").strip()
    timeout = int(os.getenv("MODEL_HEALTH_TIMEOUT_SEC") or 15)

    if provider == "mock":
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "down",
            "ok": False,
            "detail": "mock 已禁用，生产环境请使用 http 并配置真实模型服务",
            "latency_ms": 0,
        }
    if provider != "http":
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "unknown",
            "ok": False,
            "detail": "unsupported provider for health probe",
            "latency_ms": 0,
        }
    if not endpoint:
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "down",
            "ok": False,
            "detail": "endpoint missing",
            "latency_ms": 0,
        }

    start = time.time()
    try:
        if method.upper() == "GET":
            with request.urlopen(endpoint, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                data = json.loads(raw) if raw else {}
            if not isinstance(data, dict) or data.get("status") != "ok":
                raise RuntimeError("服务健康状态非 ok")
        else:
            data = _post_json(endpoint, payload or {}, timeout_sec=timeout)
        latency_ms = int((time.time() - start) * 1000)
        upstream_provider = str(data.get("provider") or provider).strip().lower()
        is_mock = bool(data.get("is_mock")) or upstream_provider in {"mock", "mock_fallback"}
        info = _status_from_probe(True, is_mock, "probe success")
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "latency_ms": latency_ms,
            "upstream_provider": upstream_provider,
            **info,
        }
    except Exception as exc:
        latency_ms = int((time.time() - start) * 1000)
        if isinstance(exc, error.HTTPError):
            try:
                body = exc.read().decode("utf-8", errors="replace")
                err_obj = json.loads(body) if body.strip().startswith("{") else {}
                detail = err_obj.get("error") or f"HTTP {exc.code}: {exc.reason}"
            except Exception:
                detail = f"HTTP {exc.code}: {exc.reason}"
        else:
            detail = str(exc)
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "down",
            "ok": False,
            "detail": detail,
            "latency_ms": latency_ms,
        }


def _probe_funasr_streaming() -> dict[str, Any]:
    """探活 FunASR ``/health``，把 ``streaming.status`` 字段映射成实时 ASR 健康。

    与 :func:`_probe_http` 不同，本函数走 GET 而非 POST，且解析 FunASR 服务专属
    schema：``{"status": "ok", "streaming": {"status": "ok", "modelId": "..."}}``。
    """
    funasr_port = (os.getenv("FUNASR_PORT") or "10095").strip() or "10095"
    endpoint = f"http://127.0.0.1:{funasr_port}/health"
    timeout = int(os.getenv("MODEL_HEALTH_TIMEOUT_SEC") or 15)
    name = "realtime_asr"
    provider = "funasr"

    start = time.time()
    try:
        with request.urlopen(endpoint, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") if resp else ""
            data = json.loads(raw) if raw else {}
        latency_ms = int((time.time() - start) * 1000)
    except error.HTTPError as exc:
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "down",
            "ok": False,
            "detail": f"HTTP {exc.code}: {exc.reason}",
            "latency_ms": int((time.time() - start) * 1000),
        }
    except Exception as exc:
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "down",
            "ok": False,
            "detail": str(exc),
            "latency_ms": int((time.time() - start) * 1000),
        }

    streaming = data.get("streaming") if isinstance(data, dict) else None
    streaming_status = (streaming or {}).get("status") if isinstance(streaming, dict) else None
    if streaming_status == "ok":
        return {
            "name": name,
            "provider": provider,
            "endpoint": endpoint,
            "status": "healthy",
            "ok": True,
            "detail": f"streaming model: {(streaming or {}).get('modelId') or 'paraformer-zh-streaming'}",
            "latency_ms": latency_ms,
        }
    detail = (streaming or {}).get("detail") if isinstance(streaming, dict) else None
    return {
        "name": name,
        "provider": provider,
        "endpoint": endpoint,
        "status": "down",
        "ok": False,
        "detail": detail or "FunASR streaming model not ready",
        "latency_ms": latency_ms,
    }


def get_model_health(*, engine: str = "local") -> dict[str, Any]:
    from services.recognition import realtime_allowed
    from services import volcengine

    checks = []
    if engine == "volcengine":
        ready = volcengine.is_ready()
        checks.append({
            "name": "offline_asr", "provider": "volcengine", "endpoint": "", "latency_ms": 0,
            "status": "configured" if ready else "down", "ok": ready,
            "detail": "仅完成配置检查，尚未验证远端服务" if ready else "火山语音服务未配置",
        })
    else:
        wav_b64 = _silent_wav_base64()
        checks.append(
            _probe_http(
                name="offline_asr",
                provider_env="OFFLINE_ASR_PROVIDER",
                endpoint_env="OFFLINE_ASR_ENDPOINT",
                # No speech is expected. The external ASR has its own readiness probe.
                payload={"meeting_title": "health-check", "audio_base64": wav_b64, "format": "wav",
                         "language": "zh", "use_qwen": False},
            )
        )
        if realtime_allowed():
            checks.append(_probe_funasr_streaming())
            checks.append(_probe_http(
                name="realtime_speaker",
                provider_env="REALTIME_SPEAKER_PROVIDER",
                endpoint_env="REALTIME_DIARIZATION_ENDPOINT",
                payload={"audio_base64": wav_b64, "sample_rate": 16000, "language": "zh", "window_duration_ms": 300},
            ))
        else:
            checks.append({
                "name": "realtime_asr", "provider": "funasr", "endpoint": "", "latency_ms": 0,
                "status": "disabled", "ok": False, "detail": "管理员已关闭实时转写",
            })
    checks.append(
        _probe_http(
            name="summary",
            provider_env="SUMMARY_PROVIDER",
            endpoint_env="SUMMARY_HTTP_ENDPOINT",
            endpoint=_summary_health_url(),
            method="GET",
        )
    )

    healthy_count = len([c for c in checks if c["status"] == "healthy"])
    degraded_count = len([c for c in checks if c["status"] == "degraded"])
    down_count = len([c for c in checks if c["status"] == "down"])
    mock_count = len([c for c in checks if c["status"] == "mock"])

    overall = "healthy"
    if down_count > 0:
        overall = "down"
    elif degraded_count > 0 or mock_count > 0 or engine == "volcengine":
        overall = "degraded"

    return {
        "overall": overall,
        "updatedAt": int(time.time() * 1000),
        "items": checks,
        "counts": {
            "healthy": healthy_count,
            "degraded": degraded_count,
            "down": down_count,
            "mock": mock_count,
        },
    }
