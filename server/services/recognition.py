"""Meeting-scoped recognition policy. A default selection is never consent."""
from __future__ import annotations

import os
from pathlib import Path

from flask import current_app
from services import volcengine


def enabled(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"true", "1", "yes", "on"}


def realtime_allowed() -> bool:
    return enabled("REALTIME_TRANSCRIPTION_ALLOWED", True)


def recognition_options() -> dict:
    allowed = realtime_allowed()
    cloud = volcengine.is_ready()
    prefer_cloud = cloud and os.getenv("RECOGNITION_ENGINE_DEFAULT", "local").strip() == "volcengine"
    return {
        "realtimeAllowed": allowed,
        "realtimeDefault": allowed and enabled("REALTIME_TRANSCRIPTION_DEFAULT", True),
        "volcengineAvailable": cloud,
        "defaultEngine": "volcengine" if prefer_cloud else "local",
    }


def requested_engine(data: dict) -> str:
    # Legacy clients are always local, regardless of the UI preference.
    engine = data.get("recognitionEngine", "local")
    if engine not in ("local", "volcengine"):
        raise ValueError("语音引擎无效")
    if engine == "volcengine":
        if data.get("cloudConsent") is not True:
            raise ValueError("请先确认允许将音频发送给火山引擎")
        if not volcengine.is_ready():
            raise ValueError("火山语音服务未启用或配置不完整")
    return engine


def meeting_choices(data: dict, source: str) -> dict:
    engine = requested_engine(data)
    requested = data.get("realtimeTranscription")
    if requested is not None and type(requested) is not bool:
        raise ValueError("实时转写开关必须为布尔值")
    if engine == "volcengine" and source not in ("REALTIME", "UPLOAD"):
        raise ValueError("请选择实时会议或录音导入")
    live = source == "REALTIME" and engine == "local" and realtime_allowed()
    if requested is True and not live:
        raise ValueError("当前配置仅支持会后转写，请关闭实时转写")
    return {
        "recognition_engine": engine,
        "realtime_transcription": live and (requested if requested is not None else enabled("REALTIME_TRANSCRIPTION_DEFAULT", True)),
        "cloud_app_id": volcengine.app_id() if engine == "volcengine" else None,
    }


def authorized_audio(meeting) -> str:
    """Only a file uploaded to this meeting by its owner can leave the machine."""
    if not meeting.user_id or not meeting.cloud_app_id or not volcengine.is_ready():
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
