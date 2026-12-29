"""Temporary, private audio delivery for file ASR and voice enrollment.

Adapted from horacejett/olume-meet@b53e100 server/services/cloud_audio_relay.py
and cloud_media.py. COS uses the SDK already used by utils/uploadcos.py, with
separate credentials so enabling it never opts the recorder into CDN uploads.
"""
from __future__ import annotations

from contextlib import contextmanager
from importlib.util import find_spec
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Iterator
from urllib.parse import urlsplit
from uuid import uuid4

from flask import abort, current_app, has_app_context, send_from_directory
from itsdangerous import BadData, URLSafeSerializer

DOWNLOAD_PREFIX = "/__meeting_asr/audio/"
_STAGED_FILE = re.compile(r"([0-9]{1,12})-[0-9a-f]{32}\.mp3")
_PARTIAL_FILE = re.compile(r"part-[0-9a-f]{32}\.mp3")
_PARTIAL_TTL = 900
_LOG = logging.getLogger(__name__)


class VolcError(RuntimeError):
    """Only sanitized errors cross the interface to the local meeting worker."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or "\n" in value or "\r" in value:
        raise VolcError(f"请检查服务端配置 {name}")
    return value


def app_id() -> str:
    return os.getenv("VOLC_APP_ID", "").strip()


def check_access() -> None:
    if os.getenv("VOLC_ASR_ENABLED") != "1":
        raise VolcError("管理员未启用火山语音服务")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", app_id()):
        raise VolcError("请检查服务端配置 VOLC_APP_ID")
    require_env("VOLC_VOICE_API_KEY")


def delivery_mode() -> str:
    return os.getenv("VOLC_AUDIO_DELIVERY", "relay").strip().lower()


def relay_directory() -> Path:
    configured = os.getenv("MEETING_RELAY_DIR", "").strip()
    upload = Path(current_app.config["UPLOAD_DIR"] if has_app_context()
                  else os.getenv("UPLOAD_DIR") or Path(__file__).resolve().parents[1] / "uploads").resolve()
    directory = Path(configured).expanduser().resolve() if configured else upload.parent / "asr-relay"
    if directory.is_relative_to(upload) or upload.is_relative_to(directory):
        raise VolcError("中转目录与录音上传目录必须相互独立")
    return directory


def _relay_origin() -> str:
    base = require_env("MEETING_RELAY_BASE_URL").rstrip("/")
    try:
        parsed = urlsplit(base)
        if not (parsed.scheme == "https" and parsed.hostname and not parsed.path and not parsed.query
                and not parsed.fragment and parsed.username is None and not any(c.isspace() for c in base)):
            raise ValueError
        _ = parsed.port
    except ValueError:
        raise VolcError("MEETING_RELAY_BASE_URL 必须是有效的 HTTPS 源地址") from None
    secret = current_app.config.get("SECRET_KEY") if has_app_context() else os.getenv("SECRET_KEY")
    if not secret or len(secret) < 32 or secret == "dev-secret-key-change-in-production":
        raise VolcError("请配置独立随机的 Flask SECRET_KEY 以签发临时音频链接")
    return base


def check_config() -> None:
    check_access()
    if not shutil.which("ffmpeg"):
        raise VolcError("火山语音需要本机 FFmpeg 转换音频")
    relay_directory()
    if delivery_mode() == "relay":
        _relay_origin()
    elif delivery_mode() == "cos":
        for suffix in ("BUCKET", "REGION", "SECRET_ID", "SECRET_KEY"):
            require_env("VOLC_COS_" + suffix)
        if find_spec("qcloud_cos") is None:
            raise VolcError("请安装 requirements-volc.txt 中的私有存储依赖")
    else:
        raise VolcError("VOLC_AUDIO_DELIVERY 仅支持 relay 或 cos")


def _signer() -> URLSafeSerializer:
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="meeting-volc-audio-v1")


def _convert(source: str, target: Path, *, sample: bool) -> None:
    # Exclude playlist/concat demuxers. Uploaded media may never cause FFmpeg
    # to fetch another file or URL. Remove embedded metadata before delivery.
    try:
        converted = subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-nostats", "-progress", "pipe:1",
             "-protocol_whitelist", "file", "-format_whitelist", "wav,mp3,ogg,flac,aac,mov,matroska",
             "-i", source, "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
             "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
             "-t", "31" if sample else "18001", str(target)],
            check=True, capture_output=True, timeout=30 if sample else 600,
        )
        times = re.findall(rb"^out_time_us=(\d+)$", converted.stdout, flags=re.M)
        if not times or not target.stat().st_size:
            raise VolcError("无法读取录音时长，请检查文件")
    except (OSError, subprocess.SubprocessError):
        raise VolcError("音频转换失败，请检查录音格式及 FFmpeg") from None
    seconds = int(times[-1]) / 1_000_000
    # MP3 encoders may pad the final frame by a few milliseconds.
    if sample and not 4.95 <= seconds <= 30.05:
        raise VolcError("火山声纹样本应为 5 至 30 秒的单人清晰语音")
    if seconds >= 18000:
        raise VolcError("单段录音须短于 5 小时，请分段后再转写")


@contextmanager
def _cos_url(source: Path, ttl: int) -> Iterator[str]:
    bucket = require_env("VOLC_COS_BUCKET")
    key = f"meeting-asr/{uuid4().hex}.mp3"
    try:
        from qcloud_cos import CosConfig, CosS3Client
        client = CosS3Client(CosConfig(
            Region=require_env("VOLC_COS_REGION"),
            SecretId=require_env("VOLC_COS_SECRET_ID"),
            SecretKey=require_env("VOLC_COS_SECRET_KEY"),
            Token=os.getenv("VOLC_COS_TOKEN") or None,
            Scheme="https", Timeout=60, Retry=1,
        ))
    except Exception:
        raise VolcError("私有存储初始化失败，请检查 COS 依赖和凭据") from None
    check_access()
    try:
        try:
            with source.open("rb") as audio:
                client.put_object(Bucket=bucket, Key=key, Body=audio, ACL="private", ContentType="audio/mpeg")
            url = client.get_presigned_download_url(Bucket=bucket, Key=key, Expired=ttl)
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or not parsed.query:
                raise ValueError
        except Exception:
            raise VolcError("私有存储临时上传或签名失败，请检查 COS 配置") from None
        yield url
    finally:
        # Never log SDK output: it may include signed URLs and request headers.
        try:
            client.delete_object(Bucket=bucket, Key=key)
        except Exception:
            _LOG.warning("COS 临时音频清理失败，请核查 meeting-asr/ 的自动过期规则")


@contextmanager
def private_audio_url(audio_source: str, ttl: int, *, sample: bool = False) -> Iterator[str]:
    check_config()
    try:
        directory = relay_directory()
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        cleanup_relay(directory)
    except OSError:
        raise VolcError("无法准备私有音频中转目录") from None
    file_id = uuid4().hex
    partial = directory / f"part-{file_id}.mp3"
    staged = None
    try:
        _convert(audio_source, partial, sample=sample)
        check_access()
        if delivery_mode() == "cos":
            with _cos_url(partial, ttl) as url:
                yield url
        else:
            expires = int(time.time()) + ttl
            staged = directory / f"{expires}-{file_id}.mp3"
            try:
                partial.replace(staged)
            except OSError:
                raise VolcError("无法暂存转码录音，请检查中转目录") from None
            token = _signer().dumps(staged.name)
            yield f"{_relay_origin()}{DOWNLOAD_PREFIX}{token}.mp3"
    finally:
        for path in (partial, staged):
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    _LOG.warning("音频临时文件清理失败，请检查中转目录权限")


def download_cloud_audio(token: str):
    if len(token) > 200 or delivery_mode() != "relay":
        abort(404)
    try:
        check_access()
        _relay_origin()
        name = _signer().loads(token)
    except (BadData, VolcError):
        abort(404)
    match = _STAGED_FILE.fullmatch(name) if isinstance(name, str) else None
    if not match or int(match.group(1)) <= int(time.time()):
        abort(404)
    directory = relay_directory()
    if (directory / name).is_symlink():
        abort(404)
    response = send_from_directory(
        directory, name, mimetype="audio/mpeg", download_name="audio.mp3", conditional=True,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


def cleanup_relay(directory: Path) -> int:
    now = time.time()
    removed = 0
    if not directory.is_dir():
        return removed
    for path in directory.iterdir():
        match = _STAGED_FILE.fullmatch(path.name)
        if match:
            expired = int(match.group(1)) <= now
        elif _PARTIAL_FILE.fullmatch(path.name):
            try:
                expired = now - path.stat().st_mtime > _PARTIAL_TTL
            except FileNotFoundError:
                continue
        else:
            continue
        if expired and path.is_file():
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def register_routes(app) -> None:
    app.add_url_rule(DOWNLOAD_PREFIX + "<token>.mp3", view_func=download_cloud_audio)
    if os.getenv("VOLC_ASR_ENABLED") == "1":
        with app.app_context():
            try:
                cleanup_relay(relay_directory())
            except (OSError, VolcError):
                _LOG.warning("无法检查临时音频过期文件，请核查中转目录")
