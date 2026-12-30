"""No model process, ports or real network required."""
from unittest.mock import Mock

import pytest

from model_services import funasr_server as fun
from services.asr_hotwords import HotwordEntry
from services import model_controller as control, model_health, qwen_asr_config as qwen


@pytest.fixture
def clip(monkeypatch, tmp_path):
    monkeypatch.setenv("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "https://asr.test:8991/quant/v1/audio/transcriptions?tenant=a")
    monkeypatch.setenv("QWEN_ASR_MODEL_NAME", "qwen-asr-int4")
    monkeypatch.setenv("QWEN_ASR_API_KEY", "private-asr-key")
    monkeypatch.setenv("LOCAL_MODEL_TOKEN", "legacy")
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "openai")
    monkeypatch.setenv("QWEN_ASR_LANGUAGE", "zh")
    monkeypatch.delenv("QWEN_ASR_HEALTH_ENDPOINT", raising=False)
    monkeypatch.setattr(fun, "_qwen_hotwords", lambda: [HotwordEntry("会议", 100)])
    path = tmp_path / "clip.wav"
    path.write_bytes(b"RIFF" + bytes(200))
    return str(path)


def test_probe_and_inference_share_credentials_and_origin(clip, monkeypatch):
    client = Mock()
    monkeypatch.setattr(qwen.http.client, "HTTPSConnection", client)
    conn = client.return_value
    response = conn.getresponse.return_value
    response.status = 200
    response.read.side_effect = [
        b'{"data":[{"id":"other"}]}', b'{"data":[{"id":"qwen-asr-int4"}]}',
        b'{"text":"<asr_text>done</asr_text>"}',
    ]
    assert not control._qwen_api_ready()
    assert control._qwen_api_ready()
    assert fun._call_qwen_asr(clip) == "done"
    assert all(call.args == ("asr.test", 8991) for call in client.call_args_list)
    get, _, post = conn.request.call_args_list
    assert get.args == ("GET", "/quant/v1/models?tenant=a")
    assert post.args == ("POST", "/quant/v1/audio/transcriptions?tenant=a")
    assert post.kwargs["headers"]["Authorization"] == get.kwargs["headers"]["Authorization"] == "Bearer private-asr-key"
    body = post.kwargs["body"]
    assert all(field in body for field in (b"qwen-asr-int4", b"language", b"temperature", b"prompt", b"RIFF"))
    assert b"penalty" not in body and b"max_tokens" not in body
    assert conn.close.call_count == 3


@pytest.mark.parametrize("status", [302, 403, 503])
def test_openai_error_never_replays_audio_to_default_port(clip, monkeypatch, status):
    client = Mock()
    monkeypatch.setattr(qwen.http.client, "HTTPSConnection", client)
    conn = client.return_value
    conn.getresponse.return_value.status = status
    with pytest.raises(RuntimeError, match=f"HTTP {status}"):
        fun._call_qwen_asr(clip)
    conn.request.assert_called_once()
    conn.close.assert_called_once()


def test_vllm_fallback_uses_configured_base_only(clip, monkeypatch):
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "vllm")
    monkeypatch.setenv("VLLM_ASR_ENDPOINT", "http://127.0.0.1:8000/v1/chat/completions")
    request = Mock(side_effect=[OSError(), b'{"choices":[{"message":{"content":"done"}}]}'])
    monkeypatch.setattr(qwen, "request", request)
    assert fun._call_qwen_asr(clip) == "done"
    first, second = request.call_args_list
    assert b"max_completion_tokens" in first.kwargs["body"]
    assert second.args[0] == "https://asr.test:8991/quant/v1/chat/completions?tenant=a"


def test_custom_health_and_non_standard_endpoint(clip, monkeypatch):
    monkeypatch.setenv("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "http://asr.test:9090/transcribe")
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "vllm")
    assert not qwen.chat_endpoint()
    assert not qwen.ready()
    monkeypatch.setenv("QWEN_ASR_HEALTH_ENDPOINT", "http://asr.test:9090/health")
    request = Mock(return_value=b"ready")
    monkeypatch.setattr(qwen, "request", request)
    assert qwen.ready()
    assert request.call_args.args == ("http://asr.test:9090/health",)


@pytest.mark.parametrize("free,expected", [(250, "error"), (4000, "ok"), (None, "ok")])
def test_vram_threshold_cannot_kill_external_service(free, expected, monkeypatch):
    monkeypatch.setenv("SUMMARY_MIN_FREE_VRAM_MIB", "2048")
    monkeypatch.setenv("SUMMARY_VRAM_WAIT_SEC", "0")
    monkeypatch.setattr(control, "_CURRENT_MODE", None)
    monkeypatch.setattr(control, "_gpu_free_mib", lambda: free)
    monkeypatch.setattr(control, "_port_in_use", lambda port: False)
    start, kill, shell = Mock(return_value=True), Mock(), Mock()
    monkeypatch.setattr(control, "_ensure_summary_service_started", start)
    monkeypatch.setattr(control, "_stop_child", kill)
    monkeypatch.setattr(control.subprocess, "run", shell)
    result = control._ensure_summary()
    assert result["status"] == expected
    assert start.call_count == (1 if expected == "ok" else 0)
    kill.assert_not_called()
    shell.assert_not_called()


def test_disabled_stream_does_not_load_or_probe_streaming_model(monkeypatch):
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "0")
    forbidden = Mock(side_effect=AssertionError("real-time model should be idle"))
    monkeypatch.setattr(fun, "_get_streaming_model", forbidden)
    monkeypatch.setattr(fun, "_get_model", Mock())
    monkeypatch.setattr(fun, "_speaker_embedding_health", lambda: {"status": "ok"})
    assert fun.app.test_client().get("/health").json["streaming"]["status"] == "disabled"
    monkeypatch.setattr(model_health, "_probe_funasr_streaming", forbidden)
    probe = Mock(return_value={"status": "healthy"})
    monkeypatch.setattr(model_health, "_probe_http", probe)
    result = model_health.get_model_health()
    assert result["overall"] == "healthy"
    assert any(item["status"] == "disabled" for item in result["items"])
    assert [call.kwargs["name"] for call in probe.call_args_list] == ["offline_asr", "summary"]
    probe.reset_mock()
    assert model_health.get_model_health(engine="volcengine")["overall"] == "down"
    assert [call.kwargs["name"] for call in probe.call_args_list] == ["summary"]
    forbidden.assert_not_called()


def test_no_signal_to_recycled_pid():
    exited = Mock()
    exited.poll.return_value = 0
    control._stop_child(exited)
    exited.terminate.assert_not_called()
    exited.kill.assert_not_called()
