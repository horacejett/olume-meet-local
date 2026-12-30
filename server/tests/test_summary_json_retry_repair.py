"""JSON truncation salvage and greedy retry tests for summary stages."""
from unittest import mock

import pytest

from model_services import summary_server


def test_truncated_mid_key_salvages_complete_prefix_candidate():
    raw = (
        '{"reviewed_anchor_ids":["S0001","S0002"],'
        '"candidates":[{"anchor_ids":["S0001"],"evidence_quote":"已整改三十二条隐患",'
        '"claim":"隐患已整改32条","kind":"conclusion","owner":'
    )
    parsed = summary_server._extract_json(raw)
    assert isinstance(parsed, dict)
    cands = parsed["candidates"]
    assert len(cands) >= 1
    assert cands[0]["claim"] == "隐患已整改32条"
    assert "owner" not in cands[0] or isinstance(cands[0].get("owner"), str)


def test_adapter_retries_with_greedy_on_bad_json(monkeypatch):
    monkeypatch.setenv("SUMMARY_JSON_PARSE_RETRIES", "2")
    monkeypatch.delenv("SUMMARY_PRIMARY_ENABLE_THINKING", raising=False)
    monkeypatch.setenv("SUMMARY_ENABLE_THINKING", "0")
    good = '{"reviewed_anchor_ids":["S0001"],"candidates":[]}'
    calls = []

    def fake_call(prompt, **kwargs):
        calls.append(kwargs)
        return "不是 JSON" if len(calls) < 3 else good

    with mock.patch.object(summary_server, "_call_transformers", side_effect=fake_call):
        out = summary_server._LocalStructuredGenerationAdapter().generate("extract_evidence", "p", 4096)
    assert out == {"reviewed_anchor_ids": ["S0001"], "candidates": []}
    assert len(calls) == 3
    assert "temperature_override" not in calls[0]
    assert calls[1]["temperature_override"] == 0.0 and calls[2]["temperature_override"] == 0.0


def test_adapter_retry_survives_call_exception(monkeypatch):
    monkeypatch.setenv("SUMMARY_JSON_PARSE_RETRIES", "2")
    monkeypatch.delenv("SUMMARY_PRIMARY_ENABLE_THINKING", raising=False)
    monkeypatch.setenv("SUMMARY_ENABLE_THINKING", "0")
    good = '{"items":[{"text":"ok"}]}'

    def fake_call(prompt, **kwargs):
        if "temperature_override" not in kwargs:
            raise AssertionError("unexpected first-call form")
        if kwargs["temperature_override"] == 0.0 and fake_call.attempt == 1:
            fake_call.attempt += 1
            raise RuntimeError("timeout once")
        return good
    fake_call.attempt = 1

    with mock.patch.object(summary_server, "_call_transformers", side_effect=lambda p, **kw: "bad" if "temperature_override" not in kw else fake_call(p, **kw)):
        out = summary_server._LocalStructuredGenerationAdapter().generate("verify_summary", "p", 1024)
    assert out == {"items": [{"text": "ok"}]}


def test_adapter_raises_after_retries_exhausted(monkeypatch):
    monkeypatch.setenv("SUMMARY_JSON_PARSE_RETRIES", "1")
    monkeypatch.setenv("SUMMARY_ENABLE_THINKING", "0")
    monkeypatch.delenv("SUMMARY_PRIMARY_ENABLE_THINKING", raising=False)
    with mock.patch.object(summary_server, "_call_transformers", return_value="broken") as m:
        with pytest.raises(RuntimeError):
            summary_server._LocalStructuredGenerationAdapter().generate("extract_evidence", "p", 512)
        assert m.call_count == 2


def test_call_transformers_sends_temperature_zero_for_greedy(monkeypatch):
    monkeypatch.setenv("SUMMARY_ENABLE_THINKING", "0")
    captured = {}

    def fake_chat(messages, **kwargs):
        captured.update(kwargs)
        return '{"ok":1}'

    with mock.patch.object(summary_server, "_is_remote_backend", return_value=True), \
         mock.patch.object(summary_server, "_remote_openai_chat", side_effect=fake_chat):
        summary_server._call_transformers("hi", enable_thinking=False, temperature_override=0.0)
    assert captured["temperature"] == 0.0
    assert captured["top_p"] == 1.0
