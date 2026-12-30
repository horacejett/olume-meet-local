"""Meeting-scoped recognition policy. A default selection is never consent."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from flask import current_app
from services import volcengine, volc_stream
from services.runtime_settings import effective_realtime_allowed, effective_realtime_default


# Serialize HTTP saves/downgrades and the short WebSocket finalization transaction.
# Never hold these locks while waiting on the upstream provider.
_AUDIO_LOCKS = [threading.RLock() for _ in range(128)]

# Protected by audio_lock(pk). Downgrading releases the ASR scheduler slot
# immediately, but the old handler may still be closing or draining its queue.
OPEN_STREAM_HANDLERS: set[int] = set()


def audio_lock(meeting_id: int):
    return _AUDIO_LOCKS[meeting_id % len(_AUDIO_LOCKS)]


def enabled(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"true", "1", "yes", "on"}


def realtime_allowed() -> bool:
    return effective_realtime_allowed()


def recognition_options() -> dict:
    allowed = realtime_allowed()
    cloud = volcengine.is_ready()
    cloud_live = allowed and volc_stream.is_ready()
    prefer_cloud = (cloud or cloud_live) and os.getenv("RECOGNITION_ENGINE_DEFAULT", "local").strip() == "volcengine"
    return {
        "realtimeAllowed": allowed,
        "realtimeDefault": allowed and effective_realtime_default(),
        "volcengineAvailable": cloud,
        "volcengineRealtimeAvailable": cloud_live,
        "defaultEngine": "volcengine" if prefer_cloud else "local",
    }


def requested_engine(data: dict, *, streaming: bool = False) -> str:
    # Legacy clients are always local, regardless of the UI preference.
    engine = data.get("recognitionEngine", "local")
    if engine not in ("local", "volcengine"):
        raise ValueError("语音引擎无效")
    if engine == "volcengine":
        if data.get("cloudConsent") is not True:
            raise ValueError("请先确认允许将音频发送给火山引擎")
        if streaming:
            if data.get("cloudRealtimeConsent") is not True:
                raise ValueError("请先确认会议期间实时发送音频至火山引擎")
            if not realtime_allowed() or not volc_stream.is_ready():
                raise ValueError("火山实时转写未启用或配置不完整")
        elif not volcengine.is_ready():
            raise ValueError("火山语音服务未启用或配置不完整")
    return engine


def meeting_choices(data: dict, source: str) -> dict:
    requested = data.get("realtimeTranscription")
    if requested is not None and type(requested) is not bool:
        raise ValueError("实时转写开关必须为布尔值")
    if requested is True and (source != "REALTIME" or not realtime_allowed()):
        raise ValueError("当前配置仅支持会后转写，请关闭实时转写")
    engine = requested_engine(data, streaming=requested is True)
    cloud = engine == "volcengine"
    if cloud and source not in ("REALTIME", "UPLOAD"):
        raise ValueError("请选择实时会议或录音导入")
    # A file-only grant from an older client can never enable microphone streaming.
    live = requested if requested is not None else (
        not cloud and source == "REALTIME" and realtime_allowed() and effective_realtime_default()
    )
    fallback = data.get("cloudFileFallback", False)
    if type(fallback) is not bool or (fallback and not (cloud and live and volcengine.is_ready())):
        raise ValueError("请核对火山会后补转的配置和授权")
    return {
        "recognition_engine": engine,
        "realtime_transcription": live,
        "cloud_app_id": volcengine.app_id() if cloud else None,
        "cloud_realtime_consent": cloud and live,
        "cloud_file_fallback": fallback,
    }


def can_stream(meeting) -> bool:
    if (meeting.source_type != "REALTIME" or meeting.realtime_transcription is False
            or not realtime_allowed()):
        return False
    if meeting.recognition_engine != "volcengine":
        return meeting.recognition_engine in (None, "local")
    return bool(
        meeting.realtime_transcription and meeting.cloud_realtime_consent and meeting.cloud_app_id
        and meeting.cloud_app_id == volcengine.app_id() and volc_stream.is_ready()
    )


def file_authorized(meeting) -> bool:
    # The original grant of legacy cloud meetings was explicitly for file recognition.
    # A live meeting grants a whole-file upload only to repair an incomplete
    # transcript. A successful stream or fallback exhausts that permission.
    return (not meeting.cloud_realtime_consent
            or (meeting.cloud_file_fallback is True and meeting.status != "COMPLETED"))


def authorized_audio(meeting) -> str:
    """Only a file uploaded to this meeting by its owner can leave the machine."""
    if not file_authorized(meeting) or not meeting.user_id or not meeting.cloud_app_id or not volcengine.is_ready():
        raise RuntimeError("火山转写未获授权或服务已停用，录音已保留")
    if meeting.cloud_app_id != volcengine.app_id():
        raise RuntimeError("火山应用配置已变更，请确认原应用后重试")
    path = meeting.audio_url or ""
    prefix = f"/uploads/meetings/{meeting.id}/"
    if path.startswith(prefix) and meeting.audio_files.filter_by(file_path=path).first():
        folder = Path(current_app.config["UPLOAD_DIR"]).resolve() / "meetings" / str(meeting.id)
        target = (folder / path[len(prefix):]).resolve()
        if target.is_relative_to(folder) and target.is_file():
            return str(target)
    raise RuntimeError("没有可供本场会议转写的本地录音")
