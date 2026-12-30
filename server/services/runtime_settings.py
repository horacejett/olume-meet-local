"""Cross-process runtime model and realtime transcription settings (pure stdlib)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

BOOL_KEYS = ("realtimeAllowed", "realtimeDefault")
LOCAL_URL_KEYS = ("localSummaryBaseUrl", "localAsrEndpoint")
ONLINE_URL_KEYS = ("onlineSummaryBaseUrl", "onlineAsrEndpoint")
URL_KEYS = LOCAL_URL_KEYS + ONLINE_URL_KEYS
MODEL_NAME_KEYS = ("localSummaryModel", "localAsrModel", "onlineSummaryModel", "onlineAsrModel")
SECRET_KEYS = ("onlineSummaryApiKey", "onlineAsrApiKey")
PUBLIC_KEYS = (
    "modelMode",
    "realtimeAllowed",
    "realtimeDefault",
    "localSummaryBaseUrl",
    "localSummaryModel",
    "localAsrEndpoint",
    "localAsrModel",
    "onlineSummaryBaseUrl",
    "onlineSummaryModel",
    "onlineAsrEndpoint",
    "onlineAsrModel",
    "onlineAsrApiStyle",
    "onlineSummaryHasKey",
    "onlineAsrHasKey",
)
ALLOWED_KEYS = frozenset({
    "modelMode", *BOOL_KEYS, *URL_KEYS, *MODEL_NAME_KEYS, "onlineAsrApiStyle", *SECRET_KEYS,
})

ONLINE_FIELDS_INCOMPLETE_MSG = "请完整填写在线模型的总结接口和模型名，以及在线 ASR 接口地址和模型名"

_CACHE_LOCK = threading.RLock()
_CACHE_KEY: tuple | None = None
_CACHE_VALUE: dict = {}


def settings_path() -> Path:
    return Path(
        os.environ.get("RUNTIME_SETTINGS_PATH")
        or Path(__file__).resolve().parents[1] / ".run" / "model_runtime_settings.json"
    )


def _truthy(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _defaults() -> dict:
    legacy_asr_endpoint = (
        os.getenv("QWEN_ASR_ENDPOINT_FOR_OFFLINE")
        or os.getenv("VLLM_ASR_ENDPOINT", "").replace("/v1/chat/completions", "/v1/audio/transcriptions")
        or "http://127.0.0.1:8002/v1/audio/transcriptions"
    )
    return {
        "modelMode": "local",
        "realtimeAllowed": _truthy(os.getenv("REALTIME_TRANSCRIPTION_ALLOWED", "1"), True),
        "realtimeDefault": _truthy(os.getenv("REALTIME_TRANSCRIPTION_DEFAULT", "1"), True),
        "localSummaryBaseUrl": os.getenv("SUMMARY_OPENAI_BASE_URL") or "http://127.0.0.1:8000/v1",
        "localSummaryModel": os.getenv("SUMMARY_OPENAI_MODEL") or "qwen3.5-4b-awq",
        "localAsrEndpoint": legacy_asr_endpoint,
        "localAsrModel": os.getenv("QWEN_ASR_MODEL_NAME") or "qwen3-asr-1.7b-awq",
        "onlineSummaryBaseUrl": "",
        "onlineSummaryModel": "",
        "onlineAsrEndpoint": "",
        "onlineAsrModel": "",
        "onlineAsrApiStyle": "openai",
    }


def raw_overrides() -> dict:
    path = settings_path().resolve()
    try:
        st = path.stat()
        cache_key = (path, st.st_mtime_ns, st.st_size)
        exists = True
    except OSError:
        cache_key = (path, None, None)
        exists = False

    global _CACHE_KEY, _CACHE_VALUE
    with _CACHE_LOCK:
        if _CACHE_KEY == cache_key:
            return dict(_CACHE_VALUE)
        data: dict = {}
        if exists:
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                loaded = None
            if isinstance(loaded, dict):
                data = {k: v for k, v in loaded.items() if k in ALLOWED_KEYS}
        _CACHE_KEY = cache_key
        _CACHE_VALUE = data
        return dict(data)


def _url_label(key: str) -> str:
    return {
        "localSummaryBaseUrl": "本地总结服务地址",
        "localAsrEndpoint": "本地语音识别接口地址",
        "onlineSummaryBaseUrl": "在线总结服务地址",
        "onlineAsrEndpoint": "在线语音识别接口地址",
    }[key]


def _model_label(key: str) -> str:
    return {
        "localSummaryModel": "本地摘要模型名称",
        "localAsrModel": "本地语音识别模型名称",
        "onlineSummaryModel": "在线摘要模型名称",
        "onlineAsrModel": "在线语音识别模型名称",
    }[key]


def _validate_url(key: str, value, *, allow_empty: bool) -> str:
    label = _url_label(key)
    if not isinstance(value, str) or len(value) > 512:
        raise ValueError(f"{label}（{key}）必须为长度不超过 512 的字符串")
    if value == "" and allow_empty:
        return value
    if not value:
        raise ValueError(f"{label}（{key}）不能为空")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise ValueError(f"{label}不能包含空白或控制字符")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"{label}格式无效") from exc
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"{label}必须是有效的 http:// 或 https:// 地址")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError(f"{label}不能包含用户名或密码")
    return value


def _validate_model_name(key: str, value, *, allow_empty: bool) -> str:
    label = _model_label(key)
    if not isinstance(value, str):
        raise ValueError(f"{label}（{key}）必须为字符串")
    if value == "" and allow_empty:
        return value
    trimmed = value.strip()
    if not (1 <= len(trimmed) <= 200) or "\r" in trimmed or "\n" in trimmed:
        raise ValueError(f"{label}长度必须为 1-200 字符，且不能包含换行")
    if (trimmed.startswith('"') != trimmed.endswith('"')) or (
        trimmed.startswith("'") != trimmed.endswith("'")
    ):
        raise ValueError(f"{label}引号不匹配")
    return trimmed


def _validate_api_key(key: str, value) -> str:
    label = "在线总结接口 API Key" if key == "onlineSummaryApiKey" else "在线 ASR 接口 API Key"
    if not isinstance(value, str):
        raise ValueError(f"{label}必须为字符串")
    if value == "":
        return ""
    trimmed = value.strip()
    if not trimmed:
        raise ValueError(f"{label}不能为纯空白字符；清除密钥请传空字符串")
    if len(trimmed) > 512:
        raise ValueError(f"{label}长度不能超过 512 字符")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in trimmed):
        raise ValueError(f"{label}不能包含空白或控制字符")
    if (trimmed.startswith('"') != trimmed.endswith('"')) or (
        trimmed.startswith("'") != trimmed.endswith("'")
    ):
        raise ValueError(f"{label}引号不匹配")
    return trimmed


def validate_overrides(partial: dict, *, allow_secrets: bool = True) -> dict:
    if not isinstance(partial, dict):
        raise ValueError("请求体必须是 JSON 对象")
    allowed = ALLOWED_KEYS if allow_secrets else (ALLOWED_KEYS - set(SECRET_KEYS))
    unknown = sorted((str(k) for k in partial.keys() if k not in allowed))
    if unknown:
        raise ValueError(f"不支持的配置项: {', '.join(unknown)}")
    validated: dict = {}
    for key, value in partial.items():
        if key == "modelMode":
            if not isinstance(value, str) or value not in ("online", "local"):
                raise ValueError("modelMode 必须为 local（本地模型）或 online（在线/外部模型）")
            validated[key] = value
        elif key in BOOL_KEYS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} 必须为布尔值 true 或 false")
            validated[key] = value
        elif key in URL_KEYS:
            validated[key] = _validate_url(key, value, allow_empty=key in ONLINE_URL_KEYS)
        elif key in MODEL_NAME_KEYS:
            validated[key] = _validate_model_name(key, value, allow_empty=key.startswith("online"))
        elif key == "onlineAsrApiStyle":
            if not isinstance(value, str) or value not in ("openai", "vllm"):
                raise ValueError("onlineAsrApiStyle 必须为 openai 或 vllm")
            validated[key] = value
        elif key in SECRET_KEYS:
            validated[key] = _validate_api_key(key, value)
    return validated


def _clean_overrides(overrides: dict) -> dict:
    clean: dict = {}
    for key, value in overrides.items():
        try:
            clean.update(validate_overrides({key: value}))
        except ValueError:
            continue
    return clean


def _public_from_overrides(overrides: dict) -> dict:
    merged = _defaults()
    clean = _clean_overrides(overrides)
    for key, value in clean.items():
        if key in PUBLIC_KEYS:
            merged[key] = value
    for secret_key, flag_key in (
        ("onlineSummaryApiKey", "onlineSummaryHasKey"),
        ("onlineAsrApiKey", "onlineAsrHasKey"),
    ):
        secret = clean.get(secret_key) or ""
        merged[flag_key] = bool(secret.strip()) if isinstance(secret, str) else False
    return {key: merged[key] for key in PUBLIC_KEYS}


def get_settings() -> dict:
    return _public_from_overrides(raw_overrides())


def save_settings(partial: dict) -> dict:
    validated = validate_overrides(partial, allow_secrets=True)
    global _CACHE_KEY
    with _CACHE_LOCK:
        clean_existing = _clean_overrides(raw_overrides())
        merged_overrides = {**clean_existing, **validated}
        for secret_key in SECRET_KEYS:
            if not merged_overrides.get(secret_key):
                merged_overrides.pop(secret_key, None)
        next_public = _public_from_overrides(merged_overrides)
        if next_public["modelMode"] == "online" and not all(
            next_public[key].strip()
            for key in ("onlineSummaryBaseUrl", "onlineSummaryModel", "onlineAsrEndpoint", "onlineAsrModel")
        ):
            raise ValueError(ONLINE_FIELDS_INCOMPLETE_MSG)
        if not next_public["localSummaryBaseUrl"] or not next_public["localAsrEndpoint"]:
            raise ValueError("本地模型接口地址不能为空")

        path = settings_path()
        parent = path.parent
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(parent),
                prefix=".model_runtime_settings-",
                suffix=".tmp",
                delete=False,
            ) as fh:
                tmp_name = fh.name
                json.dump(merged_overrides, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, path)
            tmp_name = None
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
            _CACHE_KEY = None
    return next_public


def effective_model_mode() -> str:
    return get_settings()["modelMode"]


def effective_realtime_allowed() -> bool:
    return get_settings()["realtimeAllowed"]


def effective_realtime_default() -> bool:
    return get_settings()["realtimeDefault"]


def stored_online_summary_api_key() -> str:
    value = raw_overrides().get("onlineSummaryApiKey")
    return value.strip() if isinstance(value, str) else ""


def stored_online_asr_api_key() -> str:
    value = raw_overrides().get("onlineAsrApiKey")
    return value.strip() if isinstance(value, str) else ""


def effective_asr_api_key() -> str:
    overrides = raw_overrides()
    if overrides.get("modelMode") == "online":
        online_key = stored_online_asr_api_key()
        if online_key:
            return online_key
    return (os.getenv("QWEN_ASR_API_KEY") or os.getenv("LOCAL_MODEL_TOKEN") or "").strip()


def effective_summary_http_config() -> tuple[str, str, str] | None:
    settings = get_settings()
    overrides = raw_overrides()
    if "modelMode" in overrides:
        if settings["modelMode"] == "online":
            return (
                settings["onlineSummaryBaseUrl"],
                settings["onlineSummaryModel"],
                stored_online_summary_api_key(),
            )
        return (
            settings["localSummaryBaseUrl"],
            settings["localSummaryModel"],
            (os.getenv("SUMMARY_OPENAI_API_KEY") or "").strip(),
        )
    raw_backend = (os.getenv("SUMMARY_INFERENCE_BACKEND") or "local").strip().lower()
    if raw_backend in ("openai", "vllm", "remote"):
        return (
            settings["localSummaryBaseUrl"],
            settings["localSummaryModel"],
            (os.getenv("SUMMARY_OPENAI_API_KEY") or "").strip(),
        )
    if raw_backend in ("", "local", "transformers"):
        return None
    raise ValueError(f"不支持的 SUMMARY_INFERENCE_BACKEND 配置: {raw_backend!r}")


def effective_offline_use_qwen() -> bool:
    return _truthy(os.getenv("OFFLINE_ASR_USE_QWEN"), True)
