"""Offline CLI checks with synthetic audio. No DB, subprocesses or network."""
from __future__ import annotations

import os
import socket
import sqlite3
import subprocess
import wave

import pytest

from scripts import check_recognition as cli
from services import volc_audio, volcengine

ORIGIN = "https://quant.example:8443"
URL = ORIGIN + "/secret-path/v1/audio/transcriptions?key=secret-query"
MODELS = ORIGIN + "/secret-path/v1/models?key=secret-query"


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    def blocked(*args, **kwargs):
        pytest.fail("Unexpected external access")

    monkeypatch.setattr(cli, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(os, "environ", {
        "QWEN_ASR_ENDPOINT_FOR_OFFLINE": URL,
        "QWEN_ASR_API_KEY": "secret-token",
        "QWEN_ASR_MODEL_NAME": "quant",
        "QWEN_ASR_API_STYLE": "openai",
        "ASR_HOTWORDS_FILE": str(tmp_path / "words.txt"),
        "SQLITE_DB_PATH": str(tmp_path / "database" / "never.sqlite"),
        "RUNTIME_SETTINGS_PATH": str(tmp_path / "runtime-settings-test.json"),
    })
    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(sqlite3, "connect", blocked)
    monkeypatch.setattr(subprocess, "Popen", blocked)
    monkeypatch.setattr(cli.qwen, "request", blocked)
    monkeypatch.setattr(volcengine, "json_request", blocked)
    monkeypatch.setattr(volc_audio.shutil, "which", lambda name: "/mock/ffmpeg")
    yield
    assert not (tmp_path / "database").exists()


def report(capsys):
    output = capsys.readouterr()
    text = output.out + output.err
    assert "secret-" not in text
    return text


def make_wav(folder, count=16000, rate=16000):
    sample = folder / "secret-name.wav"
    with wave.open(str(sample), "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(b"\x01\x00" * count)
    return sample


def test_static_reads_env_without_probing(monkeypatch, capsys):
    cli.ENV_FILE.write_text(
        "# ignored\nREALTIME_TRANSCRIPTION_ALLOWED='0'\nQWEN_ASR_API_STYLE=vllm\n"
        "QWEN_ASR_ENDPOINT_FOR_OFFLINE=http://wrong.example/v1/audio/transcriptions\n"
    )
    assert cli.main([]) == 0
    out = report(capsys)
    assert ORIGIN in out and "openai" in out and "wrong.example" not in out
    assert "火山语音未启用" in out and "管理员已关闭" in out


def test_cloud_static_validation_only(monkeypatch, capsys):
    monkeypatch.setenv("VOLC_ASR_ENABLED", "1")
    assert cli.main([]) == 1
    assert "VOLC_APP_ID" in report(capsys)
    monkeypatch.setenv("VOLC_APP_ID", "secret-app")
    monkeypatch.setenv("VOLC_VOICE_API_KEY", "secret-volc")
    monkeypatch.setenv("SECRET_KEY", "secret-key" * 4)
    monkeypatch.setenv("MEETING_RELAY_BASE_URL", "https://relay.example")
    assert cli.main([]) == 0
    assert "火山语音静态检查通过" in report(capsys)
    monkeypatch.setenv("MEETING_FILE_ASR_TIMEOUT", "0")
    assert cli.main([]) == 1
    assert "MEETING_FILE_ASR_TIMEOUT" in report(capsys)


@pytest.mark.parametrize("key, bad_value", [
    ("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "https://secret-user:secret-pass@bad.example/v1/audio/transcriptions"),
    ("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "https://bad.example:99999/v1/audio/transcriptions"),
    ("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "https://bad.example/secret-path"),
    ("QWEN_ASR_HEALTH_ENDPOINT", "file:///secret-path"),
    ("QWEN_ASR_API_STYLE", "secret-unknown"),
    ("QWEN_ASR_HEALTH_TIMEOUT_SEC", "-1"),
])
def test_invalid_settings_never_probe(key, bad_value, monkeypatch, capsys):
    monkeypatch.setenv(key, bad_value)
    assert cli.main(["--probe-qwen"]) == 1
    assert "请检查" in report(capsys)


def test_probe_only_calls_health(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli.qwen, "request", lambda url, timeout: calls.append(url) or b'{"data":[{"id":"quant"}]}')
    assert cli.main(["--probe-qwen"]) == 0
    assert calls == [MODELS]
    assert "探活通过" in report(capsys)


def test_wav_requires_opt_in(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["--qwen-wav", str(make_wav(tmp_path))])
    assert exc.value.code == 2
    assert "--probe-qwen" in report(capsys)


@pytest.mark.parametrize("issue", ["long", "rate", "truncated", "oversize", "not_wave"])
def test_invalid_wav_never_leaves_machine(tmp_path, issue, capsys):
    path = make_wav(tmp_path, 480001 if issue == "long" else 16000, 8000 if issue == "rate" else 16000)
    if issue == "truncated":
        path.write_bytes(path.read_bytes()[:-1])
    if issue == "oversize":
        path.write_bytes(bytes(1024 * 1024 + 1))
    if issue == "not_wave":
        path.write_bytes(b"not a recognized format")
    assert cli.main(["--probe-qwen", "--qwen-wav", str(path)]) == 1
    assert "样本无效" in report(capsys)


def test_model_mismatch_blocks_upload(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli.qwen, "request", lambda url, timeout: b'{"data":[{"id":"other"}]}')
    assert cli.main(["--probe-qwen", "--qwen-wav", str(make_wav(tmp_path))]) == 1
    assert "未发送音频" in report(capsys)


@pytest.mark.parametrize("status", ["success", "empty", "error"])
def test_existing_qwen_adapter_sends_only_normalized_audio(monkeypatch, tmp_path, capsys, status):
    sample = make_wav(tmp_path)
    wav = sample.read_bytes()
    sample.write_bytes(wav + b"secret-metadata")
    calls = []

    def request(url, **kwargs):
        calls.append((url, kwargs))
        if url == MODELS:
            return b'{"data":[{"id":"quant"}]}'
        if status == "error":
            raise RuntimeError("secret-server-response")
        return b'{"text":"secret-transcript"}' if status == "success" else b'{"text":""}'

    monkeypatch.setattr(cli.qwen, "request", request)
    assert cli.main(["--probe-qwen", "--qwen-wav", str(sample)]) == (0 if status == "success" else 1)
    assert [url for url, _ in calls] == [MODELS, URL]
    assert "body" not in calls[0][1]
    body = calls[1][1]["body"]
    assert wav in body and b"secret-" not in body
    assert sample.read_bytes() == wav + b"secret-metadata"
    assert ("样本转写通过" in report(capsys)) == (status == "success")


def test_live_only_requires_no_delivery_or_file_credentials(monkeypatch, capsys):
    from services import volc_stream
    monkeypatch.setattr(volc_stream, "_client", lambda: object())
    monkeypatch.setenv("VOLC_REALTIME_ENABLED", "1")
    assert cli.main([]) == 1
    report(capsys)
    monkeypatch.setenv("VOLC_ASR_ENABLED", "1")
    monkeypatch.setenv("VOLC_APP_ID", "secret-app")
    monkeypatch.setenv("VOLC_VOICE_API_KEY", "secret-volc")
    assert cli.main([]) == 0
    out = report(capsys)
    assert "火山实时转写静态检查通过" in out and "不能整场补转" in out
    monkeypatch.setenv("SECRET_KEY", "secret-key" * 4)
    monkeypatch.setenv("MEETING_RELAY_BASE_URL", "https://relay.example")
    assert cli.main([]) == 0
    assert "会后文件投递方式 relay" in report(capsys)
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "0")
    assert cli.main([]) == 1
    assert "实时总开关" in report(capsys)
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "1")
    monkeypatch.setenv("VOLC_STREAM_RESOURCE", "secret-bad-resource")
    assert cli.main([]) == 1
    assert "VOLC_STREAM_RESOURCE" in report(capsys)
