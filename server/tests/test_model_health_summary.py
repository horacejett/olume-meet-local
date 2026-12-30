"""Summary health probe uses lightweight GET /health without running full ledger."""
from unittest.mock import Mock
from urllib import error
import io
import json

from services import model_health


def _response(payload):
    body = json.dumps(payload).encode()
    m = Mock()
    m.read.return_value = body
    m.__enter__ = lambda self: self
    m.__exit__ = Mock(return_value=False)
    return m


def test_summary_health_url_derivation(monkeypatch):
    monkeypatch.delenv("SUMMARY_HEALTH_ENDPOINT", raising=False)
    monkeypatch.setenv("SUMMARY_HTTP_ENDPOINT", "http://127.0.0.1:8001/summary")
    assert model_health._summary_health_url() == "http://127.0.0.1:8001/health"
    monkeypatch.setenv("SUMMARY_HEALTH_ENDPOINT", "http://127.0.0.1:9000/health")
    assert model_health._summary_health_url() == "http://127.0.0.1:9000/health"


def test_get_health_ok_and_non_ok(monkeypatch):
    monkeypatch.setenv("SUMMARY_HTTP_ENDPOINT", "http://127.0.0.1:8001/summary")
    monkeypatch.delenv("SUMMARY_HEALTH_ENDPOINT", raising=False)
    opener = Mock(return_value=_response({"status": "ok", "backend": "transformers"}))
    monkeypatch.setattr(model_health.request, "urlopen", opener)
    item = model_health._probe_http(
        name="summary", provider_env="SUMMARY_PROVIDER", endpoint_env="SUMMARY_HTTP_ENDPOINT",
        endpoint=model_health._summary_health_url(), method="GET",
    )
    assert item["status"] == "healthy" and item["ok"] is True
    assert opener.call_args.args[0] == "http://127.0.0.1:8001/health"

    monkeypatch.setattr(model_health.request, "urlopen", Mock(return_value=_response({"status": "error"})))
    item2 = model_health._probe_http(
        name="summary", provider_env="SUMMARY_PROVIDER", endpoint_env="SUMMARY_HTTP_ENDPOINT",
        endpoint=model_health._summary_health_url(), method="GET",
    )
    assert item2["status"] == "down" and item2["ok"] is False

    err = error.HTTPError("http://x/health", 503, "Service Unavailable", {}, io.BytesIO(b'{"status":"error"}'))
    monkeypatch.setattr(model_health.request, "urlopen", Mock(side_effect=err))
    item3 = model_health._probe_http(
        name="summary", provider_env="SUMMARY_PROVIDER", endpoint_env="SUMMARY_HTTP_ENDPOINT",
        endpoint=model_health._summary_health_url(), method="GET",
    )
    assert item3["status"] == "down"


def test_get_model_health_uses_get_for_summary(monkeypatch):
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "0")
    monkeypatch.setenv("SUMMARY_HTTP_ENDPOINT", "http://127.0.0.1:8001/summary")
    monkeypatch.delenv("SUMMARY_HEALTH_ENDPOINT", raising=False)
    probe = Mock(return_value={"name": "summary", "status": "healthy", "ok": True})
    monkeypatch.setattr(model_health, "_probe_http", probe)
    model_health.get_model_health()
    calls = [c for c in probe.call_args_list if c.kwargs.get("name") == "summary"]
    assert calls and calls[0].kwargs.get("method") == "GET"
    assert calls[0].kwargs.get("endpoint") == "http://127.0.0.1:8001/health"
