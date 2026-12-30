"""Optional Volcengine file ASR. No streaming, text model or workspace switch.

Adapted from horacejett/olume-meet@b53e100 server/services/cloud_api.py,
cloud_file_asr.py, cloud_voiceprints.py and offline_asr.py. Meeting ownership,
consent and durable request IDs are enforced by recognition.py and task_runner.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from uuid import UUID, uuid5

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
_NO_SPEECH = "未识别到清晰语音，请先回听录音"
_SIZE_LIMIT_CODE = "45000132"
_MIN_CHUNK_SECONDS = 60
_MAX_CHUNK_SECONDS = 7200
_MAX_SPLIT_DEPTH = 3


def _timeout() -> int:
    try:
        value = int(os.getenv("MEETING_FILE_ASR_TIMEOUT") or 10800)
        if not 1 <= value <= 86400:
            raise ValueError
        return value
    except ValueError:
        raise VolcError("请检查 MEETING_FILE_ASR_TIMEOUT（1 至 86400 秒）") from None


def _chunk_seconds() -> int:
    try:
        value = int(os.getenv("VOLC_FILE_CHUNK_DURATION_SEC") or 1800)
        if not _MIN_CHUNK_SECONDS <= value <= _MAX_CHUNK_SECONDS:
            raise ValueError
        return value
    except ValueError:
        raise VolcError("请检查 VOLC_FILE_CHUNK_DURATION_SEC（60 至 7200 秒）") from None


def is_ready() -> bool:
    """Cheap configuration check only. Never send audio or a live health probe."""
    try:
        check_config()
        _timeout()
        _chunk_seconds()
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
        error = VolcError(_NO_SPEECH)
    elif code == "45000151":
        error = VolcError("火山无法读取音频，请检查格式和签名链接的可访问性")
    elif code == _SIZE_LIMIT_CODE:
        error = VolcError("录音超过火山文件大小限制，请先分段")
    elif code == "45000131":
        error = VolcError("火山语音额度暂时不足，请稍后重试")
    elif code == "45000001":
        error = VolcError("火山任务参数无效，请核对服务配置")
    else:
        error = VolcError("火山转写服务异常，请稍后查询原任务", retryable=True)
    error.code = code
    return error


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


def _run_local_tool(args: list[str], *, capture: bool) -> tuple[int, bytes]:
    # Drain stdout and use a blocking waitpid so callers patching time.sleep or
    # time.monotonic (timeout tests) never disturb child-process reaping.
    proc = subprocess.Popen(
        args, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        output = proc.stdout.read() if proc.stdout is not None else b""
        code = proc.wait()
        return code, output
    except BaseException:
        proc.kill()
        proc.wait()
        raise


def _probe_duration(path: Path) -> float | None:
    try:
        code, output = _run_local_tool(
            ["ffprobe", "-v", "error", "-protocol_whitelist", "file",
             "-show_entries", "format=duration", "-of", "json", str(path)],
            capture=True,
        )
        if code != 0:
            return None
        duration = float(json.loads(output)["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            return None
        return duration
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return None


def _split_segments(
    source: Path, seconds: float, directory: Path,
) -> list[tuple[Path, float, int]]:
    """Cut contiguous 16 kHz mono WAV pieces; return (path, seconds, offset_ms)."""
    pattern = directory / "segment-%04d.wav"
    try:
        code, _ = _run_local_tool(
            ["ffmpeg", "-nostdin", "-v", "error", "-nostats",
             "-protocol_whitelist", "file",
             "-format_whitelist", "wav,mp3,ogg,flac,aac,mov,matroska",
             "-i", str(source), "-map", "0:a:0", "-map_metadata", "-1",
             "-map_chapters", "-1", "-vn", "-ac", "1", "-ar", "16000",
             "-c:a", "pcm_s16le", "-f", "segment", "-segment_time", f"{seconds:.3f}",
             "-segment_format", "wav", "-reset_timestamps", "1", str(pattern)],
            capture=False,
        )
        if code != 0:
            raise VolcError("录音分段失败，请检查音频格式与存储空间")
    except OSError:
        raise VolcError("录音分段失败，请检查音频格式与存储空间") from None
    paths = sorted(directory.glob("segment-*.wav"))
    if not paths:
        raise VolcError("录音分段失败，未生成可用分段")
    pieces, offset_ms = [], 0
    for path in paths:
        measured = _probe_duration(path)
        piece_seconds = measured if measured is not None else float(seconds)
        pieces.append((path, piece_seconds, offset_ms))
        offset_ms += int(round(piece_seconds * 1000))
    return pieces


def _is_no_speech(error: VolcError) -> bool:
    return getattr(error, "code", None) in {"20000003", "45000002"} or (
        not error.retryable and str(error) == _NO_SPEECH
    )


def _shift_chunk_utterances(
    utterances: list[dict], offset_ms: int, key: str, profiles: dict,
) -> list[dict]:
    known = set(profiles) | {alias for alias, _ in profiles.values()}
    shifted = []
    for sentence in utterances:
        if not isinstance(sentence, dict):
            raise VolcError("火山分句格式异常", retryable=True)
        item = dict(sentence)
        try:
            if "start_time" in item:
                item["start_time"] = int(item["start_time"]) + offset_ms
            elif "begin_time" in item:
                item["begin_time"] = int(item["begin_time"]) + offset_ms
            item["end_time"] = int(item["end_time"]) + offset_ms
        except (TypeError, ValueError, OverflowError):
            pass  # asr_rows reports the sanitized timestamp error below.
        details = item.get("additions")
        details = dict(details) if isinstance(details, dict) else {}
        for field in ("speaker", "speaker_id"):
            value = details.get(field)
            if value is not None and str(value) not in known:
                details[field] = f"c{key}_s{value}"
        item["additions"] = details
        value = item.get("speaker_id")
        if value is not None and str(value) not in known:
            item["speaker_id"] = f"c{key}_s{value}"
        shifted.append(item)
    return shifted


def _run_chunk_piece(
    path: Path, *, key: str, duration: float | None, offset_ms: int, depth: int,
    chunk_seconds: int, base_uuid: UUID, base_headers: dict, timeout: int,
    user_id: int, temp_root: Path,
) -> list[dict]:
    headers = {**base_headers, "X-Api-Request-Id": str(uuid5(base_uuid, f"chunk:{key}"))}
    try:
        utterances = _poll(headers, timeout, resume=True)
        if utterances is None:
            with private_audio_url(str(path), timeout + 900) as url:
                _submit(url, headers, _registered_profiles(user_id))
                utterances = _poll(headers, timeout, resume=False)
    except VolcError as exc:
        if _is_no_speech(exc):
            return []
        if getattr(exc, "code", None) != _SIZE_LIMIT_CODE:
            raise
        piece_seconds = duration if duration is not None else _probe_duration(path)
        if depth >= _MAX_SPLIT_DEPTH or (
            piece_seconds is not None and piece_seconds <= _MIN_CHUNK_SECONDS
        ):
            raise
        next_seconds = max(
            _MIN_CHUNK_SECONDS,
            piece_seconds / 2 if piece_seconds is not None
            else chunk_seconds / (2 ** (depth + 1)),
        )
        if piece_seconds is not None and next_seconds >= piece_seconds:
            raise
        combined: list[dict] = []
        with TemporaryDirectory(prefix="sub-", dir=str(temp_root)) as sub_dir:
            pieces = _split_segments(path, next_seconds, Path(sub_dir))
            for index, (piece_path, piece_dur, rel_offset) in enumerate(pieces):
                combined.extend(_run_chunk_piece(
                    piece_path, key=f"{key}.{index}", duration=piece_dur,
                    offset_ms=offset_ms + rel_offset, depth=depth + 1,
                    chunk_seconds=chunk_seconds, base_uuid=base_uuid,
                    base_headers=base_headers, timeout=timeout, user_id=user_id,
                    temp_root=temp_root,
                ))
        return combined
    return _shift_chunk_utterances(
        utterances or [], offset_ms, key, _registered_profiles(user_id),
    )


def _transcribe_chunked(
    source: Path, *, initial_seconds: float, chunk_seconds: int, base_uuid: UUID,
    base_headers: dict, timeout: int, user_id: int,
) -> list[dict]:
    utterances: list[dict] = []
    with TemporaryDirectory(prefix="volc-chunks-") as temp_root:
        root = Path(temp_root)
        pieces = _split_segments(source, initial_seconds, root)
        for index, (piece_path, piece_dur, offset_ms) in enumerate(pieces):
            utterances.extend(_run_chunk_piece(
                piece_path, key=str(index), duration=piece_dur, offset_ms=offset_ms,
                depth=0, chunk_seconds=chunk_seconds, base_uuid=base_uuid,
                base_headers=base_headers, timeout=timeout, user_id=user_id,
                temp_root=root,
            ))
    return utterances


def transcribe(audio_source: str, *, user_id: int, request_id: str, resume: bool = False) -> dict:
    """Use the caller's committed UUID on submit, query and recovery."""
    check_config()
    timeout = _timeout()
    chunk_seconds = _chunk_seconds()
    try:
        base_uuid = UUID(request_id)
    except (ValueError, AttributeError, TypeError):
        raise VolcError("转写任务编号无效") from None
    folder = Path(current_app.config["UPLOAD_DIR"]).resolve() / "meetings"
    source = Path(audio_source).resolve()
    if not user_id or not source.is_relative_to(folder) or not source.is_file():
        raise VolcError("找不到可供本次转写的会议录音")
    headers = {"X-Api-Resource-Id": "volc.seedasr.auc", "X-Api-Request-Id": request_id}
    duration = _probe_duration(source)
    if duration is not None and duration > chunk_seconds:
        utterances = _transcribe_chunked(
            source, initial_seconds=chunk_seconds, chunk_seconds=chunk_seconds,
            base_uuid=base_uuid, base_headers=headers, timeout=timeout, user_id=user_id,
        )
        rows = asr_rows(utterances, _registered_profiles(user_id))
        return {"rows": rows, "provider": "volcengine"}
    try:
        utterances = _poll(headers, timeout, resume=True) if resume else None
        if utterances is None:
            with private_audio_url(str(source), timeout + 900) as url:
                _submit(url, headers, _registered_profiles(user_id))
                utterances = _poll(headers, timeout, resume=False)
    except VolcError as exc:
        if getattr(exc, "code", None) != _SIZE_LIMIT_CODE:
            raise
        if duration is not None and duration <= _MIN_CHUNK_SECONDS:
            raise
        initial_seconds = (
            max(_MIN_CHUNK_SECONDS, min(float(chunk_seconds), duration / 2))
            if duration is not None
            else float(max(_MIN_CHUNK_SECONDS, chunk_seconds // 2))
        )
        utterances = _transcribe_chunked(
            source, initial_seconds=initial_seconds, chunk_seconds=chunk_seconds,
            base_uuid=base_uuid, base_headers=headers, timeout=timeout, user_id=user_id,
        )
        rows = asr_rows(utterances, _registered_profiles(user_id))
        return {"rows": rows, "provider": "volcengine"}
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
