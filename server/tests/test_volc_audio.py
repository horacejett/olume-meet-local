"""Adapted from horacejett/olume-meet@b53e100 test_cloud_audio_relay.py."""
import os
from pathlib import Path
import time
from urllib.parse import urlsplit

from types import SimpleNamespace
import shutil
import sys
import wave

import pytest
from flask import Flask

from services import volc_audio as relay


@pytest.fixture(autouse=True)
def local_only(monkeypatch, tmp_path):
    monkeypatch.setenv("VOLC_ASR_ENABLED", "1")
    monkeypatch.setenv("VOLC_VOICE_API_KEY", "demo-key")
    monkeypatch.setenv("VOLC_APP_ID", "test-app")
    monkeypatch.setenv("VOLC_AUDIO_DELIVERY", "relay")
    monkeypatch.setenv("MEETING_RELAY_BASE_URL", "https://relay.invalid")
    monkeypatch.setenv("MEETING_RELAY_DIR", str(tmp_path / "relay"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("SECRET_KEY", "x" * 32)
    if not shutil.which("ffmpeg"):
        monkeypatch.setattr(relay.shutil, "which", lambda _: "mock-ffmpeg")


def test_relay_is_private_range_readable_and_deleted_after_use(monkeypatch, tmp_path):
    monkeypatch.setenv("MEETING_RELAY_DIR", str(tmp_path))
    monkeypatch.setenv("MEETING_RELAY_BASE_URL", "https://192.0.2.2")
    monkeypatch.setattr(relay, "_convert", lambda _, path, **kw: path.write_bytes(b"ID3-audio"))
    app = Flask(__name__)
    app.config.update(SECRET_KEY="x"*32, UPLOAD_DIR=str(tmp_path.parent / "uploads"))
    relay.register_routes(app)

    with app.app_context():
        with relay.private_audio_url("recording.wav", 60) as url:
            path = urlsplit(url).path
            client = app.test_client()
            assert client.head(path, buffered=True).status_code == 200
            ranged = client.get(path, headers={"Range": "bytes=0-2"}, buffered=True)
            assert (ranged.status_code, ranged.data, ranged.headers["Cache-Control"]) == (206, b"ID3", "private, no-store")
            assert client.get(path.replace(".mp3", "-changed.mp3")).status_code == 404
            monkeypatch.setenv("VOLC_ASR_ENABLED", "0")
            assert client.get(path).status_code == 404
            monkeypatch.setenv("VOLC_ASR_ENABLED", "1")
            real_time = time.time()
            monkeypatch.setattr(time, "time", lambda: real_time + 61)
            assert client.get(path).status_code == 404
        assert client.get(path).status_code == 404
    assert not list(tmp_path.iterdir())


def test_relay_cleanup_removes_only_expired_staged_or_abandoned_partial_files(tmp_path):
    now = int(time.time())
    expired = tmp_path / f"{now - 1}-{'a' * 32}.mp3"
    current = tmp_path / f"{now + 600}-{'b' * 32}.mp3"
    partial = tmp_path / f"part-{'c' * 32}.mp3"
    unrelated = tmp_path / "archive.mp3"
    for path in (expired, current, partial, unrelated):
        path.touch()
    os.utime(partial, (now - 1200, now - 1200))

    assert relay.cleanup_relay(tmp_path) == 2
    assert set(tmp_path.iterdir()) == {current, unrelated}


@pytest.mark.parametrize("origin", [
    "http://insecure.invalid", "https://private:secret@domain.invalid", "https://host.invalid/api",
    "https://host.invalid?token=private", "https://host.invalid:invalid",
])
def test_relay_requires_https_origin(monkeypatch, origin):
    monkeypatch.setenv("MEETING_RELAY_BASE_URL", origin)
    with pytest.raises(relay.VolcError):
        relay.check_config()


def test_relay_cannot_use_public_upload_directory(monkeypatch, tmp_path):
    monkeypatch.setenv("MEETING_RELAY_DIR", str(tmp_path / "uploads" / "public"))
    with pytest.raises(relay.VolcError):
        relay.check_config()


def test_relay_requires_strong_local_signing_key(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-in-production")
    with pytest.raises(relay.VolcError):
        relay.check_config()


@pytest.mark.parametrize("failure", [None, "upload", "sign", "downstream"])
def test_cos_is_private_short_lived_and_cleans_up_on_error(monkeypatch, tmp_path, failure):
    for name in ("BUCKET", "REGION", "SECRET_ID", "SECRET_KEY"):
        monkeypatch.setenv("VOLC_COS_" + name, "example-" + name)
    monkeypatch.setenv("VOLC_AUDIO_DELIVERY", "cos")
    calls = []

    class FakeCosClient:
        def __init__(self, config):
            assert config["Scheme"] == "https"
            assert config["SecretId"] == "example-SECRET_ID"

        def put_object(self, **args):
            calls.append(("upload", args["Key"]))
            assert args["ACL"] == "private" and args["ContentType"] == "audio/mpeg"
            assert args["Body"].read() == b"ID3-audio"
            if failure == "upload":
                raise OSError("test-key")

        def get_presigned_download_url(self, **args):
            calls.append(("sign", args["Key"]))
            assert args["Expired"] == 600
            if failure == "sign":
                raise OSError("test-key")
            return "https://private.example/audio.mp3?signature=short"

        def delete_object(self, **args):
            calls.append(("delete", args["Key"]))

    monkeypatch.setattr(relay, "_convert", lambda _, path, **kw: path.write_bytes(b"ID3-audio"))
    monkeypatch.setattr(relay, "find_spec", lambda _: True)
    monkeypatch.setitem(sys.modules, "qcloud_cos", SimpleNamespace(
        CosConfig=lambda **kwargs: kwargs, CosS3Client=FakeCosClient,
    ))

    def stage():
        with relay.private_audio_url("recording.wav", 600) as url:
            assert url == "https://private.example/audio.mp3?signature=short"
            if failure == "downstream":
                raise relay.VolcError("downstream")

    if failure:
        with pytest.raises(relay.VolcError) as err:
            stage()
        assert "test-key" not in str(err.value)
    else:
        stage()
    assert calls[-1][0] == "delete" and calls[0][0] == "upload"
    assert len(set(key for _, key in calls)) == 1 and calls[0][1].startswith("meeting-asr/")
    assert not list((tmp_path / "relay").iterdir())


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg unavailable")
@pytest.mark.parametrize("seconds", [1, 5, 30, 31])
def test_real_ffmpeg_on_generated_silence_and_enrollment_duration(tmp_path, seconds):
    original = tmp_path / "sample.wav"
    with wave.open(str(original), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        wav.writeframes(bytes(32000 * seconds))
    output = tmp_path / "converted.mp3"
    if 5 <= seconds <= 30:
        relay._convert(str(original), output, sample=True)
        assert output.read_bytes().startswith(b"ID3")
    else:
        with pytest.raises(relay.VolcError, match="5 至 30 秒"):
            relay._convert(str(original), output, sample=True)
