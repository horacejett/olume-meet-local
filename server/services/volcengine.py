"""Optional Volcengine file ASR. No streaming, text model or workspace switch.

Adapted from horacejett/olume-meet@b53e100 server/services/cloud_api.py,
cloud_file_asr.py, cloud_voiceprints.py and offline_asr.py. Meeting ownership,
consent and durable request IDs are enforced by recognition.py and task_runner.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from uuid import UUID

from flask import current_app
import urllib3

from services.asr_hotwords import load_hotword_entries
from services.offline_asr import _format_timestamp
from services.realtime_speaker import speaker_label
from services.volc_audio import (
    VolcError, app_id, check_access, check_config, private_audio_url, register_routes, require_env,
)

__all__ = [
    "VolcError", "app_id", "is_ready", "transcribe", "register_sample",
    "rename_sample", "remove_sample", "register_routes",
]

_BASE = "https://openspeech.bytedance.com"
_FILE = f"{_BASE}/api/v3/auc/bigmodel"
_VOICE = f"{_BASE}/api/proxy/invoke/?Action=UpdateVoiceprint"
_ALIAS = re.compile(r"vp_[0-9a-f]{32}")
_HTTP = urllib3.PoolManager()
_PENDING = {"20000001", "20000002"}


def _timeout() -> int:
    try:
        value = int(os.getenv("MEETING_FILE_ASR_TIMEOUT") or 10800)
        if not 1 <= value <= 86400:
            raise ValueError
        return value
    except ValueError:
        raise VolcError("请检查 MEETING_FILE_ASR_TIMEOUT（1 至 86400 秒）") from None


def is_ready() -> bool:
    """Cheap configuration check only. Never send audio or a live health probe."""
    try:
        check_config()
        _timeout()
    except (OSError, ValueError, VolcError):
        return False
    return True


def json_request(
    url: str, *, payload: dict, headers: dict | None = None, timeout: float = 30,
) -> tuple[dict, str, str]:
    check_access()
    # Never forward the key on a redirect or replay a possibly billed POST.
    try:
        response = _HTTP.request(
            "POST", url, body=json.dumps(payload, ensure_ascii=False).encode(),
            headers={
                "X-Api-Key": require_env("VOLC_VOICE_API_KEY"),
                "Accept": "application/json", "Content-Type": "application/json",
                **(headers or {}),
            }, retries=False, redirect=False, timeout=timeout,
        )
    except (urllib3.exceptions.HTTPError, OSError, ValueError):
        raise VolcError("火山语音连接失败，请检查网络后重试", retryable=True) from None
    code = response.headers.get("X-Api-Status-Code", "")
    message = response.headers.get("X-Api-Message", "")
    if response.status in (401, 403):
        raise VolcError("火山语音鉴权失败，请核对应用和服务权限", retryable=True)
    if response.status == 429 or response.status == 408 or response.status >= 500:
        raise VolcError("火山语音服务繁忙，请稍后重试", retryable=True)
    if url == f"{_FILE}/query" and response.status in {400, 404} and _not_found(message):
        # Some gateways return a diagnostic header with a non-JSON HTTP body.
        return {}, code, message
    if response.status != 200:
        raise VolcError(f"火山语音请求失败（HTTP {response.status}）")
    try:
        value = json.loads(response.data) if response.data else {}
        if not isinstance(value, dict):
            raise ValueError
    except ValueError:
        raise VolcError("火山语音返回格式异常", retryable=True) from None
    return value, code, message


def _not_found(message: str) -> bool:
    # 45000001 by itself can also mean malformed or duplicate request.
    return bool(re.search(
        r"(?:task|request)[ _-]*(?:id)?[ _-]*(?:is |does )?not[ _-]*(?:found|exist)|任务不存在|未找到任务",
        message, re.I,
    ))


def _status_error(code: str) -> VolcError:
    if code in {"20000003", "45000002"}:
        return VolcError("未识别到清晰语音，请先回听录音")
    if code == "45000151":
        return VolcError("火山无法读取音频，请检查格式和签名链接的可访问性")
    if code == "45000132":
        return VolcError("录音超过火山文件大小限制，请先分段")
    if code == "45000131":
        return VolcError("火山语音额度暂时不足，请稍后重试")
    if code == "45000001":
        return VolcError("火山任务参数无效，请核对服务配置")
    return VolcError("火山转写服务异常，请稍后查询原任务", retryable=True)


def _registered_profiles(user_id: int) -> dict[str, tuple[str, str]]:
    """Only the meeting owner's opt-in profiles in this app may be used."""
    from models.voiceprint_setting import SpeakerProfile, VoiceprintSetting

    setting = VoiceprintSetting.query.populate_existing().filter_by(user_id=user_id).first()
    if setting is not None and not setting.auto_label_enabled:
        return {}
    rows = SpeakerProfile.query.populate_existing().filter(
        SpeakerProfile.user_id == user_id,
        SpeakerProfile.cloud_app_id == app_id(),
        SpeakerProfile.cloud_speak_id.is_not(None),
        SpeakerProfile.cloud_alias.is_not(None),
    ).order_by(SpeakerProfile.id).limit(50)
    return {
        row.cloud_speak_id: (row.cloud_alias, row.name) for row in rows
        if row.cloud_speak_id and _ALIAS.fullmatch(row.cloud_alias)
    }


def _submit(url: str, headers: dict, profiles: dict) -> None:
    options = {
        "model_name": "bigmodel", "enable_punc": True, "enable_itn": True,
        "enable_speaker_info": True, "show_utterances": True, "ssd_version": "300",
    }
    if profiles:
        options["voiceprints"] = [{"id": item} for item in profiles]
    if os.getenv("VOLC_ASR_HOTWORDS_ENABLED") == "1":
        words = [{"word": entry.word} for entry in load_hotword_entries()]
        if words:
            options["corpus"] = {"context": json.dumps({"hotwords": words}, ensure_ascii=False)}
    _, code, message = json_request(
        f"{_FILE}/submit", headers={**headers, "X-Api-Sequence": "-1"},
        payload={"audio": {"url": url, "format": "mp3"}, "request": options},
    )
    if code == "45000001" and re.search("duplicate|重复", message, re.I):
        return  # Existing request ID, query it instead of sending another task.
    if code != "20000000":
        raise _status_error(code)


def _poll(headers: dict, timeout: int, *, resume: bool) -> list[dict] | None:
    """Return None only for an explicitly missing, previously persisted task."""
    deadline = time.monotonic() + timeout
    delay = 1.0
    while time.monotonic() < deadline:
        result, code, message = json_request(
            f"{_FILE}/query", headers=headers, payload={},
            timeout=max(0.1, min(30, deadline - time.monotonic())),
        )
        if code == "20000000":
            data = result.get("result")
            if not isinstance(data, dict) or not isinstance(data.get("utterances"), list):
                raise VolcError("火山返回的转写结果缺少分句", retryable=True)
            return data["utterances"]
        if code not in _PENDING:
            if _not_found(message):
                if resume:
                    return None
                raise VolcError("任务暂不可查，请稍后重试", retryable=True)
            raise _status_error(code)
        resume = False  # This request exists, even if a later lookup fails.
        time.sleep(max(0, min(delay, deadline - time.monotonic())))
        delay = min(delay * 1.4, 10.0)
    raise VolcError("火山转写超时，重试将继续查询原任务", retryable=True)


def asr_rows(utterances: list[dict], profiles: dict[str, tuple[str, str]]) -> list[dict]:
    """Preserve speaker 0 and time 0. Never display unknown remote names."""
    aliases = {alias: name for alias, name in profiles.values()}
    speakers: dict[str, int] = {}
    rows = []
    for sentence in utterances:
        if not isinstance(sentence, dict):
            raise VolcError("火山分句格式异常", retryable=True)
        content = str(sentence.get("text") or "").strip()
        if not content:
            continue
        details = sentence.get("additions") or {}
        if not isinstance(details, dict):
            details = {}
        # A matched name may coexist with a numeric cluster. Prefer a known
        # alias, otherwise use the cluster without echoing untrusted names.
        ids = [str(value) for value in (
            details.get("speaker"), details.get("speaker_id"), sentence.get("speaker_id"),
        ) if value is not None]
        original_id = next((item for item in ids if item in aliases), ids[0] if ids else "")
        speaker_index = speakers.setdefault(original_id, len(speakers))
        try:
            start = int(sentence.get("start_time", sentence.get("begin_time")))
            end = int(sentence.get("end_time"))
            if start < 0 or end < start:
                raise ValueError
        except (TypeError, ValueError, OverflowError):
            raise VolcError("火山分句时间戳无效", retryable=True) from None
        rows.append({
            "content": content, "start_ms": start, "end_ms": end,
            "timestamp": _format_timestamp(start), "offset_ms": start,
            "speaker_id": f"spk_{speaker_index}", "role": "",
            "speaker": aliases.get(original_id) or speaker_label(speaker_index),
            "words": sentence.get("words") or [],
        })
    if not rows:
        raise VolcError("未识别到清晰语音，请先回听录音")
    return sorted(rows, key=lambda row: row["start_ms"])


def transcribe(audio_source: str, *, user_id: int, request_id: str, resume: bool = False) -> dict:
    """Use the caller's committed UUID on submit, query and recovery."""
    check_config()
    timeout = _timeout()
    try:
        UUID(request_id)
    except (ValueError, AttributeError, TypeError):
        raise VolcError("转写任务编号无效") from None
    folder = Path(current_app.config["UPLOAD_DIR"]).resolve() / "meetings"
    source = Path(audio_source).resolve()
    if not user_id or not source.is_relative_to(folder) or not source.is_file():
        raise VolcError("找不到可供本次转写的会议录音")
    headers = {"X-Api-Resource-Id": "volc.seedasr.auc", "X-Api-Request-Id": request_id}
    utterances = _poll(headers, timeout, resume=True) if resume else None
    if utterances is None:
        with private_audio_url(str(source), timeout + 900) as url:
            _submit(url, headers, _registered_profiles(user_id))
            utterances = _poll(headers, timeout, resume=False)
    # Enrollment or automatic labeling may have been revoked during a long job.
    rows = asr_rows(utterances or [], _registered_profiles(user_id))
    return {"rows": rows, "provider": "volcengine"}


def _update(payload: dict) -> dict:
    check_access()
    data, _, _ = json_request(_VOICE, payload=payload)
    result = data.get("Result")
    if not isinstance(result, dict) or str(result.get("Code")) != "1000":
        raise VolcError("火山声纹操作失败，请核对服务权限及样本")
    return result


def _check_alias(name: str) -> None:
    if not _ALIAS.fullmatch(name):
        raise VolcError("请以本地生成的匿名标识登记声纹")


def register_sample(audio: bytes, name: str) -> str:
    """name must be a random, opaque vp_ alias, never a display name."""
    check_config()
    _check_alias(name)
    try:
        with TemporaryDirectory(prefix="meeting-voiceprint-") as temp:
            source = Path(temp) / "sample"
            source.write_bytes(audio)
            with private_audio_url(str(source), 600, sample=True) as url:
                result = _update({"Action": 0, "AudioUrl": url, "SpeakerName": name})
    except OSError:
        raise VolcError("无法准备临时声纹样本，请检查存储空间和权限") from None
    speak_id = result.get("SpeakId")
    if not isinstance(speak_id, str) or not 1 <= len(speak_id) <= 128:
        raise VolcError("火山声纹注册未返回有效 ID")
    return speak_id


def rename_sample(speak_id: str, name: str) -> None:
    _check_alias(name)
    _update({"Action": 1, "SpeakId": speak_id, "SpeakerName": name})


def remove_sample(speak_id: str) -> None:
    _update({"Action": 2, "SpeakId": speak_id})
