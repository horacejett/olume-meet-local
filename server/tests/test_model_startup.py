"""Deployment regressions using only disposable launchers and simulated services."""
import json
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from services import model_controller as control


ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")
SHELL = pytest.mark.skipif(not BASH, reason="requires Bash")


@SHELL
@pytest.mark.parametrize("mode", ["models", "app"])
def test_wrapper_when_start_script_absent_or_operator_supplied(tmp_path, mode):
    wrapper = tmp_path / f"start-{mode}.sh"
    shutil.copyfile(ROOT / wrapper.name, wrapper)
    command = [BASH, str(wrapper), "--example", "two words"]
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    missing = subprocess.run(command, capture_output=True, text=True, env=env, timeout=5)
    assert missing.returncode and "README.md" in missing.stderr
    (tmp_path / "start.sh").write_text('printf "%s\\n" "$@"\n')
    forwarded = subprocess.run(command, capture_output=True, text=True, env=env, timeout=5)
    assert not forwarded.returncode
    assert forwarded.stdout.splitlines() == [mode, "--example", "two words"]


@SHELL
def test_split_model_installer_includes_voice_embedding_dependencies(tmp_path):
    # No real pip, virtual environment, model download or Python module is run.
    script = tmp_path / "scripts" / "install_models.sh"
    script.parent.mkdir()
    shutil.copyfile(ROOT / "scripts" / script.name, script)
    for folder in ("venv", "venv_summary"):
        bindir = tmp_path / "server" / folder / "bin"
        bindir.mkdir(parents=True)
        python = bindir / "python"
        python.write_text('#!/bin/sh\n[ "$1" != "-" ] || cat >/dev/null\necho 3.11\n')
        python.chmod(0o700)
        pip = bindir / "pip"
        pip.write_text('#!/bin/sh\nprintf "%s\\n" "$@" >> "$0.args"\n')
        pip.chmod(0o700)
    result = subprocess.run(
        [BASH, str(script), "--split-summary-venv"], input="n\n", timeout=5,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}, text=True, capture_output=True,
    )
    packages = (tmp_path / "server/venv/bin/pip.args").read_text().splitlines()
    assert "modelscope[framework]" in packages and "soundfile" in packages
    assert "funasr[all]>=1.0.0" in packages
    assert not result.returncode, result.stderr


@pytest.fixture
def occupied(monkeypatch):
    monkeypatch.setenv("SUMMARY_SERVER_PORT", "8001")
    monkeypatch.setenv("FUNASR_PORT", "10095")
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "1")
    monkeypatch.setattr(control, "_CURRENT_MODE", "realtime")
    monkeypatch.setattr(control, "_port_in_use", lambda port: True)
    monkeypatch.setattr(control, "_qwen_api_ready", lambda: False)
    monkeypatch.setattr(control, "_stop_child", lambda proc: pytest.fail("never stop an unrelated process"))
    monkeypatch.setattr(control.subprocess, "Popen", lambda *a, **k: pytest.fail("no process should start"))
    conn = Mock()
    monkeypatch.setattr(control, "HTTPConnection", conn)
    return conn


@pytest.mark.parametrize("status, body", [
    (200, b'{"status":"ok"}'), (503, b'{"status":"error"}'),
    (200, b"unrelated application"), (302, b'{"status":"ok","backend":"transformers"}'),
])
def test_foreign_or_broken_listener_is_not_a_model(occupied, status, body):
    response = occupied.return_value.getresponse.return_value
    response.status = status
    response.read.return_value = body
    for ensure in (control._ensure_realtime, control._ensure_offline, control._ensure_summary):
        assert ensure()["status"] == "error"
    state = control.get_status()
    assert not state["funasr"] and not state["summary"]
    assert occupied.return_value.close.call_count > 0


@pytest.mark.parametrize("streaming", ["disabled", "ok"])
def test_ready_workers_distinguish_offline_and_streaming(occupied, streaming):
    def service(host, port, **kwargs):
        assert host == "127.0.0.1"
        conn = Mock()
        response = conn.getresponse.return_value
        response.status = 200
        payload = ({"backend": "transformers"} if port == 8001 else {
            "model": "paraformer", "streaming": {"status": streaming}, "speakerEmbedding": {"status": "ok"},
        })
        response.read.return_value = json.dumps({"status": "ok", **payload}).encode()
        return conn

    occupied.side_effect = service
    assert control._ensure_offline()["status"] == "ok"
    assert control._ensure_summary()["status"] == "already_running"
    assert (control._ensure_realtime()["status"] == "error") == (streaming == "disabled")
    state = control.get_status()
    assert state["funasr"] and state["summary"]


def test_slow_bind_and_first_health_request_share_warmup_budget(monkeypatch):
    start = [0.0]
    clock = Mock()
    clock.monotonic.side_effect = lambda: start[0]
    clock.sleep.side_effect = lambda seconds: start.__setitem__(0, start[0] + seconds)
    monkeypatch.setattr(control, "time", clock)
    monkeypatch.setattr(control, "_port_in_use", lambda port: start[0] >= 71)
    process = Mock()
    process.poll.return_value = None
    check = Mock(return_value=True)
    monkeypatch.setattr(control, "_worker_ready", check)
    assert control._wait_for_worker(process, 8001, "summary", 120)
    check.assert_called_once_with(8001, "summary", timeout=49)
    check.reset_mock()
    start[0] = 0
    assert not control._wait_for_worker(process, 8001, "summary", 30)
    check.assert_not_called()


@pytest.mark.parametrize("upstream, expected", [
    ({"segments": []}, []), ({"data": []}, []), ({"results": []}, []),
    ({"segments": [{"text": "成功"}]}, [{"text": "成功"}]),
    ({"segments": [], "data": [{"text": "备用"}]}, [{"text": "备用"}]),
    ({"error": "failed", "segments": []}, None),
    ({"error": "failed", "segments": [{"text": "不完整"}]}, None),
    ({"unexpected": True}, None),
])
def test_gateway_preserves_silence_and_rejects_real_errors(monkeypatch, upstream, expected):
    from gateway import app as gateway

    monkeypatch.setenv("LOCAL_OFFLINE_ASR_ENDPOINT", "http://model.invalid/asr/offline")
    monkeypatch.setattr(gateway, "_local_call", Mock(return_value=upstream))
    result = gateway.app.test_client().post("/asr/offline", json={"audio_base64": "test"})
    if expected is None:
        assert result.status_code == 503
        assert "error" in result.json
    else:
        assert result.status_code == 200
        assert result.json == {"segments": expected, "provider": "local", "is_mock": False}


def test_silent_health_check_never_runs_hybrid_retranscription(monkeypatch):
    from services import model_health

    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "0")
    monkeypatch.setenv("OFFLINE_ASR_USE_QWEN", "1")
    probe = Mock(return_value={"status": "healthy"})
    monkeypatch.setattr(model_health, "_probe_http", probe)
    model_health.get_model_health()
    offline = probe.call_args_list[0].kwargs
    assert offline["name"] == "offline_asr"
    assert offline["payload"]["use_qwen"] is False
