"""Playback tickets adapted from olume-meet@b53e100 server/services/cloud_media.py."""
from urllib.parse import quote

from flask import current_app
from itsdangerous import BadData, URLSafeTimedSerializer


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="meeting-audio-v1")


def signed_meeting_audio(value: str | None, meeting_id: int) -> str | None:
    if not value or not value.startswith("/uploads/meetings/"):
        return value
    prefix = f"/uploads/meetings/{meeting_id}/"
    if not value.startswith(prefix):
        return None
    path = value.removeprefix("/uploads/")
    if any(part in {"", ".", ".."} for part in path.split("/")):
        return None
    token = _serializer().dumps(path)
    return "/uploads/" + quote(path, safe="/") + "?play=" + token


def valid_playback_token(path: str, token: str) -> bool:
    if not token or not path.startswith("meetings/"):
        return False
    try:
        return _serializer().loads(token, max_age=3600) == path
    except BadData:
        return False
