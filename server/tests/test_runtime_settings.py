"""Runtime settings file + API tests. No real network or model loads."""
from __future__ import annotations

import json
import os
import stat
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from flask_jwt_extended import create_access_token
import pytest

from app import create_app
from extensions import db
from model_services import summary_server
from models import User
from services import qwen_asr_config, recognition, runtime_settings, task_runner


EXPECTED_KEYS = {
    "modelMode",
    "realtimeAllowed",
    "realtimeDefault",
    "localSummaryBaseUrl",
    "localSummaryModel",
    "localAsrEndpoint",
    "localAsrModel",
    "onlineSummaryBaseUrl",
    "onlineSummaryModel",
    "onlineAsrEndpoint",
    "onlineAsrModel",
    "onlineAsrApiStyle",
    "onlineSummaryHasKey",
    "onlineAsrHasKey",
}

ONLINE_PAYLOAD = {
    "modelMode": "online",
    "onlineSummaryBaseUrl": "https://summary.example.com/v1",
    "onlineSummaryModel": "online-summary-model",
    "onlineAsrEndpoint": "https://asr.example.com/v1/audio/transcriptions",
    "onlineAsrModel": "online-asr-model",
    "onlineAsrApiStyle": "openai",
    "onlineSummaryApiKey": "sk-online-summary-secret",
    "onlineAsrApiKey": "sk-online-asr-secret",
}


@pytest.fixture
def settings_file(monkeypatch, tmp_path):
    path = tmp_path / "runtime" / "model_runtime_settings.json"
    monkeypatch.setenv("RUNTIME_SETTINGS_PATH", str(path))
    monkeypatch.delenv("SUMMARY_INFERENCE_BACKEND", raising=False)
    monkeypatch.delenv("SUMMARY_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("SUMMARY_OPENAI_MODEL", raising=False)
    monkeypatch.delenv("SUMMARY_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("QWEN_ASR_ENDPOINT_FOR_OFFLINE", raising=False)
    monkeypatch.delenv("QWEN_ASR_MODEL_NAME", raising=False)
    monkeypatch.delenv("QWEN_ASR_API_STYLE", raising=False)
    monkeypatch.delenv("QWEN_ASR_API_KEY", raising=False)
    monkeypatch.delenv("LOCAL_MODEL_TOKEN", raising=False)
    monkeypatch.delenv("QWEN_ASR_HEALTH_ENDPOINT", raising=False)
    monkeypatch.delenv("OFFLINE_ASR_USE_QWEN", raising=False)
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "1")
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_DEFAULT", "0")
    return path


@pytest.fixture
def api(settings_file, monkeypatch, tmp_path):
    app = create_app("production")
    app.config.update(TESTING=True, UPLOAD_DIR=str(tmp_path / "uploads"))
    with app.app_context():
        user = User(username="runtime-owner", password_hash="x")
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id))
    headers = {"Authorization": f"Bearer {token}"}
    client = app.test_client()
    yield SimpleNamespace(app=app, client=client, headers=headers, path=settings_file)
    with app.app_context():
        db.session.remove()
        db.drop_all()


class _FakeResponse:
    def __init__(self, payload, status: int = 200):
        self.status = status
        self._body = json.dumps(payload).encode("utf-8") if payload is not None else b""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def test_defaults_are_local_vllm_and_auth_required(api, monkeypatch):
    expected = {
        "modelMode": "local",
        "realtimeAllowed": True,
        "realtimeDefault": False,
        "localSummaryBaseUrl": "http://127.0.0.1:8000/v1",
        "localSummaryModel": "qwen3.5-4b-awq",
        "localAsrEndpoint": "http://127.0.0.1:8002/v1/audio/transcriptions",
        "localAsrModel": "qwen3-asr-1.7b-awq",
        "onlineSummaryBaseUrl": "",
        "onlineSummaryModel": "",
        "onlineAsrEndpoint": "",
        "onlineAsrModel": "",
        "onlineAsrApiStyle": "openai",
        "onlineSummaryHasKey": False,
        "onlineAsrHasKey": False,
    }
    assert runtime_settings.get_settings() == expected
    assert set(runtime_settings.get_settings()) == EXPECTED_KEYS

    resp = api.client.get("/api/system/settings")
    assert resp.status_code == 401
    assert api.client.put("/api/system/settings", json={"modelMode": "local"}).status_code == 401
    assert api.client.post("/api/system/settings/probe").status_code == 401

    resp = api.client.get("/api/system/settings", headers=api.headers)
    assert resp.status_code == 200
    assert resp.get_json() == expected
    assert not api.path.exists()

    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "openai")
    assert runtime_settings.get_settings()["modelMode"] == "local"
    assert summary_server._is_remote_backend() is True
    assert runtime_settings.effective_summary_http_config() == (
        "http://127.0.0.1:8000/v1", "qwen3.5-4b-awq", "",
    )

    monkeypatch.delenv("SUMMARY_INFERENCE_BACKEND")
    monkeypatch.setenv("VLLM_ASR_ENDPOINT", "http://127.0.0.1:9000/v1/chat/completions")
    assert runtime_settings.get_settings()["localAsrEndpoint"] == "http://127.0.0.1:9000/v1/audio/transcriptions"
    # Env-only legacy qwen_asr_config fallback order and model name stay intact.
    assert qwen_asr_config.endpoint() == "http://127.0.0.1:9000/v1/audio/transcriptions"
    assert qwen_asr_config.model_name() == "Qwen/Qwen3-ASR-1.7B"
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "openai")
    assert qwen_asr_config.api_style() == "openai"


def test_local_mode_uses_machine_vllm_http_and_funasr_switch(api, monkeypatch):
    monkeypatch.setenv("SUMMARY_OPENAI_API_KEY", "local-env-key")
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "openai")
    monkeypatch.setattr(task_runner, "_is_folio_meeting", lambda _m: False)
    fake_meeting = SimpleNamespace(id=987654, audio_file_name="normal.wav", audio_url="")

    resp = api.client.put("/api/system/settings", json={"modelMode": "local"}, headers=api.headers)
    assert resp.status_code == 200
    body = resp.get_json()
    assert set(body) == EXPECTED_KEYS and body["modelMode"] == "local"
    assert json.loads(api.path.read_text(encoding="utf-8")) == {"modelMode": "local"}
    assert stat.S_IMODE(api.path.stat().st_mode) == 0o600

    assert qwen_asr_config.endpoint() == "http://127.0.0.1:8002/v1/audio/transcriptions"
    assert qwen_asr_config.model_name() == "qwen3-asr-1.7b-awq"
    assert qwen_asr_config.api_style() == "vllm"
    assert qwen_asr_config.health_endpoint() == "http://127.0.0.1:8002/v1/models"
    assert qwen_asr_config.chat_endpoint() == "http://127.0.0.1:8002/v1/chat/completions"

    assert runtime_settings.effective_offline_use_qwen() is True
    assert task_runner._offline_prefer_qwen(fake_meeting) is True
    monkeypatch.setenv("OFFLINE_ASR_USE_QWEN", "0")
    assert runtime_settings.effective_offline_use_qwen() is False
    monkeypatch.delenv("OFFLINE_ASR_USE_QWEN")

    assert summary_server._is_remote_backend() is True
    assert summary_server._openai_base_url() == "http://127.0.0.1:8000/v1"
    assert summary_server._openai_model() == "qwen3.5-4b-awq"
    assert runtime_settings.effective_summary_http_config() == (
        "http://127.0.0.1:8000/v1", "qwen3.5-4b-awq", "local-env-key",
    )

    monkeypatch.setattr(
        summary_server,
        "_get_tf_components",
        lambda: (_ for _ in ()).throw(AssertionError("must not load local in-process transformers")),
    )
    monkeypatch.setenv("SUMMARY_PRELOAD", "1")
    summary_server._preload_on_startup()

    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((req.full_url, json.loads(req.data.decode("utf-8")), req.get_header("Authorization")))
        return _FakeResponse({"choices": [{"message": {"content": "本机总结"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert summary_server._call_transformers("你好", enable_thinking=False) == "本机总结"
    assert summary_server._call_transformers_with_system("规则", "正文", max_new_tokens=32) == "本机总结"
    health = summary_server.app.test_client().get("/health")
    assert health.status_code == 200
    assert health.get_json() == {"status": "ok", "backend": "transformers"}
    assert calls[0][0] == "http://127.0.0.1:8000/v1/chat/completions"
    assert calls[0][1]["model"] == "qwen3.5-4b-awq"
    assert calls[0][2] == "Bearer local-env-key"


def test_online_key_write_only_and_partial_semantics(api):
    resp = api.client.put("/api/system/settings", json=ONLINE_PAYLOAD, headers=api.headers)
    assert resp.status_code == 200
    data = resp.get_json()
    assert set(data) == EXPECTED_KEYS
    assert data["modelMode"] == "online"
    assert data["onlineSummaryHasKey"] is True and data["onlineAsrHasKey"] is True
    raw_text = resp.get_data(as_text=True)
    assert "sk-online-summary-secret" not in raw_text
    assert "sk-online-asr-secret" not in raw_text
    assert stat.S_IMODE(api.path.stat().st_mode) == 0o600
    stored = json.loads(api.path.read_text(encoding="utf-8"))
    assert stored["onlineSummaryApiKey"] == "sk-online-summary-secret"

    get_resp = api.client.get("/api/system/settings", headers=api.headers)
    assert get_resp.get_json() == data
    assert "sk-online-" not in get_resp.get_data(as_text=True)

    # Omitted keys keep stored secrets.
    resp = api.client.put(
        "/api/system/settings", json={"onlineSummaryModel": "renamed-summary"}, headers=api.headers
    )
    assert resp.status_code == 200
    assert resp.get_json()["onlineSummaryHasKey"] is True
    assert "onlineSummaryApiKey" not in resp.get_json()
    assert runtime_settings.stored_online_summary_api_key() == "sk-online-summary-secret"

    # Empty string clears one key only.
    resp = api.client.put(
        "/api/system/settings", json={"onlineSummaryApiKey": ""}, headers=api.headers
    )
    assert resp.status_code == 200
    assert resp.get_json()["onlineSummaryHasKey"] is False
    assert resp.get_json()["onlineAsrHasKey"] is True
    stored = json.loads(api.path.read_text(encoding="utf-8"))
    assert "onlineSummaryApiKey" not in stored
    assert stored["onlineAsrApiKey"] == "sk-online-asr-secret"

    # Whitespace-only / invalid keys rejected without touching file bytes.
    before = api.path.read_bytes()
    for bad_key in ("   ", "bad\nkey", '"unclosed', "x" * 513, 123, None):
        resp = api.client.put(
            "/api/system/settings", json={"onlineAsrApiKey": bad_key}, headers=api.headers
        )
        assert resp.status_code == 400, bad_key
        assert resp.get_json().get("error")
        assert api.path.read_bytes() == before


def test_local_and_online_groups_independent_and_online_requires_complete_fields(api, monkeypatch):
    resp = api.client.put("/api/system/settings", json={"modelMode": "online"}, headers=api.headers)
    assert resp.status_code == 400
    assert "请完整填写在线模型" in resp.get_json()["error"]
    assert not api.path.exists()

    # Online fields may be stored while still in local mode.
    partial_online = {k: v for k, v in ONLINE_PAYLOAD.items() if k != "modelMode"}
    resp = api.client.put("/api/system/settings", json=partial_online, headers=api.headers)
    assert resp.status_code == 200
    assert resp.get_json()["modelMode"] == "local"
    assert resp.get_json()["localSummaryBaseUrl"] == "http://127.0.0.1:8000/v1"

    # Incomplete merged online fields (one model cleared to "") cannot enable online mode; bytes unchanged.
    before = api.path.read_bytes()
    incomplete = {**ONLINE_PAYLOAD, "onlineAsrModel": ""}
    resp = api.client.put("/api/system/settings", json=incomplete, headers=api.headers)
    assert resp.status_code == 400
    assert "请完整填写在线模型" in resp.get_json()["error"]
    assert api.path.read_bytes() == before

    # Fresh file with omitted online field also fails merged completeness check.
    api.path.unlink()
    resp = api.client.put("/api/system/settings", json=dict(
        ONLINE_PAYLOAD, onlineSummaryModel=""
    ), headers=api.headers)
    assert resp.status_code == 400
    assert not api.path.exists()

    resp = api.client.put("/api/system/settings", json=ONLINE_PAYLOAD, headers=api.headers)
    assert resp.status_code == 200
    assert resp.get_json()["modelMode"] == "online"
    assert resp.get_json()["localSummaryBaseUrl"] == "http://127.0.0.1:8000/v1"
    assert resp.get_json()["onlineSummaryBaseUrl"] == "https://summary.example.com/v1"

    # Online resolution for ASR and summary.
    assert qwen_asr_config.endpoint() == "https://asr.example.com/v1/audio/transcriptions"
    assert qwen_asr_config.model_name() == "online-asr-model"
    assert qwen_asr_config.api_style() == "openai"
    assert qwen_asr_config.chat_endpoint() is None
    assert qwen_asr_config.health_endpoint() == "https://asr.example.com/v1/models"
    assert runtime_settings.effective_asr_api_key() == "sk-online-asr-secret"
    assert summary_server._is_remote_backend() is True
    assert runtime_settings.effective_summary_http_config() == (
        "https://summary.example.com/v1", "online-summary-model", "sk-online-summary-secret",
    )

    # Online summary HTTP calls carry stored Bearer key.
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append((req.full_url, json.loads(req.data.decode("utf-8")), req.get_header("Authorization")))
        return _FakeResponse({"choices": [{"message": {"content": "在线总结"}}]})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    assert summary_server._call_transformers("你好", enable_thinking=False) == "在线总结"
    assert calls[0][0] == "https://summary.example.com/v1/chat/completions"
    assert calls[0][1]["model"] == "online-summary-model"
    assert calls[0][2] == "Bearer sk-online-summary-secret"

    # Switch back to local keeps online group intact, and local fields unchanged.
    local_override = {
        "localSummaryBaseUrl": "http://127.0.0.1:18000/v1",
        "localSummaryModel": "local-model-x",
        "localAsrEndpoint": "http://127.0.0.1:18002/v1/audio/transcriptions",
        "localAsrModel": "local-asr-x",
        "modelMode": "local",
    }
    resp = api.client.put("/api/system/settings", json=local_override, headers=api.headers)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["onlineSummaryBaseUrl"] == "https://summary.example.com/v1"
    assert body["onlineAsrModel"] == "online-asr-model"
    assert qwen_asr_config.endpoint() == "http://127.0.0.1:18002/v1/audio/transcriptions"
    assert qwen_asr_config.model_name() == "local-asr-x"
    assert qwen_asr_config.api_style() == "vllm"
    assert runtime_settings.effective_summary_http_config() == (
        "http://127.0.0.1:18000/v1", "local-model-x", "",
    )

    # Switch online again without resending URLs or keys.
    resp = api.client.put("/api/system/settings", json={"modelMode": "online"}, headers=api.headers)
    assert resp.status_code == 200
    assert qwen_asr_config.endpoint() == "https://asr.example.com/v1/audio/transcriptions"
    assert runtime_settings.stored_online_summary_api_key() == "sk-online-summary-secret"


def test_online_asr_key_used_in_http_request(api, monkeypatch):
    api.client.put("/api/system/settings", json=ONLINE_PAYLOAD, headers=api.headers)
    captured = []

    class FakeConn:
        def __init__(self, host, port=None, timeout=None):
            self.host = host

        def request(self, method, target, body=None, headers=None):
            captured.append((method, target, headers))

        def getresponse(self):
            return SimpleNamespace(status=200, read=lambda: b"{}")

        def close(self):
            pass

    monkeypatch.setattr(qwen_asr_config.http.client, "HTTPSConnection", FakeConn)
    qwen_asr_config.request(qwen_asr_config.endpoint(), timeout=5, body=b"{}")
    assert captured[0][2]["Authorization"] == "Bearer sk-online-asr-secret"


def test_online_key_not_leaked_in_summary_http_error(api, monkeypatch):
    api.client.put("/api/system/settings", json=ONLINE_PAYLOAD, headers=api.headers)
    secret = "sk-online-summary-secret"

    def fail_urlopen(req, timeout=None):
        body = json.dumps({"error": {"message": f"invalid token {secret}"}}).encode("utf-8")
        import io
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", hdrs=None, fp=io.BytesIO(body))

    monkeypatch.setattr(summary_server.time, "sleep", lambda *_: None)
    monkeypatch.setattr(urllib.request, "urlopen", fail_urlopen)
    with pytest.raises(RuntimeError) as exc_info:
        summary_server._call_transformers("hi", enable_thinking=False)
    assert secret not in str(exc_info.value)


def test_external_file_change_and_path_switch_reload(api, tmp_path, monkeypatch):
    runtime_settings.save_settings({"modelMode": "local"})
    external = {"modelMode": "local", "localSummaryModel": "external-model"}
    api.path.write_text(json.dumps(external), encoding="utf-8")
    future_ns = time.time_ns() + 2_000_000_000
    os.utime(api.path, ns=(future_ns, future_ns))
    reloaded = runtime_settings.get_settings()
    assert reloaded["modelMode"] == "local"
    assert reloaded["localSummaryModel"] == "external-model"

    other_path = tmp_path / "other.json"
    other_path.write_text(
        json.dumps({
            "modelMode": "online",
            "onlineSummaryBaseUrl": "http://192.168.1.50:8000/v1",
            "onlineSummaryModel": "lan-summary",
            "onlineAsrEndpoint": "http://192.168.1.51:8002/v1/audio/transcriptions",
            "onlineAsrModel": "lan-asr",
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("RUNTIME_SETTINGS_PATH", str(other_path))
    assert runtime_settings.get_settings()["onlineAsrModel"] == "lan-asr"
    assert runtime_settings.get_settings()["modelMode"] == "online"

    monkeypatch.setenv("RUNTIME_SETTINGS_PATH", str(api.path))
    assert runtime_settings.get_settings()["localSummaryModel"] == "external-model"
    api.path.write_text("{broken json", encoding="utf-8")
    assert runtime_settings.raw_overrides() == {}


@pytest.mark.parametrize(
    "payload",
    [
        {"modelMode": "cloud"},
        {"modelMode": 1},
        {"realtimeAllowed": "true"},
        {"realtimeDefault": 1},
        {"localSummaryBaseUrl": "http://user:pass@127.0.0.1:8000/v1"},
        {"localAsrEndpoint": "ftp://127.0.0.1/asr"},
        {"localSummaryBaseUrl": "http://"},
        {"localAsrEndpoint": "http://127.0.0.1/has space"},
        {"localSummaryBaseUrl": "http://127.0.0.1/" + "a" * 520},
        {"localSummaryBaseUrl": ""},
        {"localAsrEndpoint": ""},
        {"onlineSummaryBaseUrl": "ftp://example.com/v1"},
        {"onlineAsrEndpoint": "http://user:pw@example.com/v1"},
        {"onlineSummaryModel": "   "},
        {"onlineAsrModel": "bad\nmodel"},
        {"onlineAsrApiStyle": "grpc"},
        {"localAsrModel": "   "},
        {"localSummaryModel": '"unclosed'},
        {"localSummaryModel": "bad\nmodel"},
        {"onlineAsrApiKey": "key\nwith-newline"},
        {"summaryBaseUrl": "http://127.0.0.1:8000/v1"},
        {"asrEndpoint": "http://127.0.0.1:8002/v1/audio/transcriptions"},
        {"summaryModel": "old"},
        {"asrModel": "old"},
        {"unknownKey": True},
        ["not", "a", "dict"],
    ],
)
def test_invalid_put_rejected_without_partial_write(api, payload):
    first = api.client.put(
        "/api/system/settings", json={"modelMode": "local", "localSummaryModel": "keep-me"}, headers=api.headers
    )
    assert first.status_code == 200
    before_bytes = api.path.read_bytes()
    before_mtime = api.path.stat().st_mtime_ns

    resp = api.client.put("/api/system/settings", json=payload, headers=api.headers)
    assert resp.status_code == 400
    data = resp.get_json()
    assert isinstance(data.get("error"), str) and data["error"]
    assert "Traceback" not in resp.get_data(as_text=True)
    assert api.path.read_bytes() == before_bytes
    assert api.path.stat().st_mtime_ns == before_mtime
    assert runtime_settings.get_settings()["localSummaryModel"] == "keep-me"
    assert runtime_settings.get_settings()["modelMode"] == "local"


def test_legacy_env_summary_backend_without_override_file(settings_file, monkeypatch):
    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "transformers")
    assert summary_server._is_remote_backend() is False
    assert runtime_settings.effective_summary_http_config() is None

    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "ollama")
    with pytest.raises(ValueError):
        summary_server._is_remote_backend()

    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "vllm")
    monkeypatch.setenv("SUMMARY_OPENAI_BASE_URL", "http://127.0.0.1:18888/v1")
    monkeypatch.setenv("SUMMARY_OPENAI_MODEL", "env-summary")
    monkeypatch.setenv("SUMMARY_OPENAI_API_KEY", "env-key")
    assert runtime_settings.effective_summary_http_config() == (
        "http://127.0.0.1:18888/v1", "env-summary", "env-key",
    )


def test_realtime_policy_saved_alongside_model_config(api):
    resp = api.client.put(
        "/api/system/settings",
        json={"realtimeAllowed": False, "realtimeDefault": True},
        headers=api.headers,
    )
    assert resp.status_code == 200
    assert recognition.realtime_allowed() is False
    options = api.client.get("/api/meetings/recognition-options", headers=api.headers).get_json()
    assert options["realtimeAllowed"] is False
    assert options["realtimeDefault"] is False
    create_resp = api.client.post(
        "/api/meetings",
        json={"title": "实时测试", "sourceType": "REALTIME", "realtimeTranscription": True},
        headers=api.headers,
    )
    assert create_resp.status_code == 400

    resp = api.client.put(
        "/api/system/settings",
        json={"realtimeAllowed": True, "realtimeDefault": True},
        headers=api.headers,
    )
    assert resp.status_code == 200
    options = api.client.get("/api/meetings/recognition-options", headers=api.headers).get_json()
    assert options["realtimeAllowed"] is True
    assert options["realtimeDefault"] is True
    create_resp = api.client.post(
        "/api/meetings",
        json={"title": "实时恢复", "sourceType": "REALTIME", "realtimeTranscription": True},
        headers=api.headers,
    )
    assert create_resp.status_code == 201


def test_probe_local_and_online_with_mocked_urlopen(api, monkeypatch):
    monkeypatch.setenv("SUMMARY_OPENAI_API_KEY", "local-summary-probe-key")
    requested = []

    def fake_urlopen(req, timeout=None):
        url = req.full_url
        requested.append((url, timeout, req.get_header("Authorization")))
        if url == "http://127.0.0.1:8000/v1/models":
            return _FakeResponse({"data": [{"id": "qwen3.5-4b-awq"}]})
        if url == "http://127.0.0.1:8002/v1/models":
            return _FakeResponse({"data": [{"id": "qwen3-asr-1.7b-awq"}]})
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    resp = api.client.post("/api/system/settings/probe", headers=api.headers)
    assert resp.status_code == 200
    data = resp.get_json()
    assert set(data) == {"summary", "asr"}
    assert data["summary"]["ok"] is True and data["summary"]["model"] == "qwen3.5-4b-awq"
    assert data["asr"]["ok"] is True and data["asr"]["model"] == "qwen3-asr-1.7b-awq"
    for section in data.values():
        assert isinstance(section["latencyMs"], int) and section["latencyMs"] >= 0
        assert isinstance(section["detail"], str) and "local-summary-probe-key" not in section["detail"]
    assert sorted(item[0] for item in requested) == [
        "http://127.0.0.1:8000/v1/models",
        "http://127.0.0.1:8002/v1/models",
    ]
    assert all(0 < item[1] <= 3.0 for item in requested)

    # Local failure path: model missing or URLError never leaks local key.
    def local_missing_model(req, timeout=None):
        return _FakeResponse({"data": [{"id": "other-model"}]})

    monkeypatch.setattr(urllib.request, "urlopen", local_missing_model)
    data = api.client.post("/api/system/settings/probe", json={}, headers=api.headers).get_json()
    assert data["summary"]["ok"] is False
    assert data["asr"]["ok"] is False

    def fail_urlopen(req, timeout=None):
        raise urllib.error.URLError("bad token local-summary-probe-key connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", fail_urlopen)
    data = api.client.post("/api/system/settings/probe", headers=api.headers).get_json()
    assert data["summary"]["ok"] is False
    assert "local-summary-probe-key" not in data["summary"]["detail"]

    # Save online config, then probe must hit only online URLs with online keys.
    resp = api.client.put("/api/system/settings", json=ONLINE_PAYLOAD, headers=api.headers)
    assert resp.status_code == 200
    requested.clear()

    def online_urlopen(req, timeout=None):
        url = req.full_url
        requested.append((url, timeout, req.get_header("Authorization")))
        if url == "https://summary.example.com/v1/models":
            return _FakeResponse({"data": [{"id": "online-summary-model"}]})
        if url == "https://asr.example.com/v1/models":
            return _FakeResponse({"data": [{"id": "online-asr-model"}]})
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(urllib.request, "urlopen", online_urlopen)
    data = api.client.post("/api/system/settings/probe", headers=api.headers).get_json()
    assert data["summary"]["ok"] is True and data["asr"]["ok"] is True
    assert all(item[1] <= 4.0 for item in requested)
    auth_by_url = {item[0]: item[2] for item in requested}
    assert auth_by_url == {
        "https://summary.example.com/v1/models": "Bearer sk-online-summary-secret",
        "https://asr.example.com/v1/models": "Bearer sk-online-asr-secret",
    }
    assert not any("127.0.0.1" in item[0] for item in requested)

    # Online error path redacts stored online keys.
    def online_fail(req, timeout=None):
        raise urllib.error.URLError(f"refused {req.get_header('Authorization')}")

    monkeypatch.setattr(urllib.request, "urlopen", online_fail)
    data = api.client.post("/api/system/settings/probe", headers=api.headers).get_json()
    assert data["summary"]["ok"] is False and data["asr"]["ok"] is False
    assert "sk-online-summary-secret" not in data["summary"]["detail"]
    assert "sk-online-asr-secret" not in data["asr"]["detail"]

    # Hand-edited external file with blank online URLs degrades gracefully without HTTP calls.
    api.path.write_text(json.dumps({"modelMode": "online"}), encoding="utf-8")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("blank online URLs must not be probed")),
    )
    resp = api.client.post("/api/system/settings/probe", headers=api.headers)
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["summary"]["ok"] is False and data["summary"]["detail"] == "请先配置在线模型接口地址"
    assert data["asr"]["ok"] is False and data["asr"]["detail"] == "请先配置在线模型接口地址"
