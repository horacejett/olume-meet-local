import json
import wave

from model_services import funasr_server as fun


def _wav(tmp_path):
    p = tmp_path / "a.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 1600)
    return str(p)


def test_auto_language_omits_language_field_and_neutral_penalties(tmp_path, monkeypatch):
    captured = {}
    def fake_request(url, *, timeout, body, content_type=""):
        captured["body"] = body
        return json.dumps({"text": "Hello world"}).encode()

    monkeypatch.setattr(fun.qwen_asr_config, "request", fake_request)
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "vllm")
    monkeypatch.setenv("QWEN_ASR_LANGUAGE", "auto")
    monkeypatch.setenv("QWEN_ASR_OFFLINE_TEMPERATURE", "0")
    monkeypatch.setenv("QWEN_ASR_OFFLINE_REPETITION_PENALTY", "1.0")
    monkeypatch.setenv("QWEN_ASR_OFFLINE_FREQUENCY_PENALTY", "0")
    monkeypatch.setenv("QWEN_ASR_OFFLINE_PRESENCE_PENALTY", "0")

    out = fun._call_qwen_asr(_wav(tmp_path))
    assert out == "Hello world"
    b = captured["body"]
    assert b'name="language"' not in b
    assert b'name="temperature"\r\n\r\n0.0\r\n' in b
    assert b"repetition_penalty" not in b and b"frequency_penalty" not in b and b"presence_penalty" not in b


def test_explicit_zh_language_still_sent(tmp_path, monkeypatch):
    captured = {}
    def fake_request(url, *, timeout, body, content_type=""):
        captured["body"] = body
        return json.dumps({"text": "你好"}).encode()
    monkeypatch.setattr(fun.qwen_asr_config, "request", fake_request)
    monkeypatch.setenv("QWEN_ASR_API_STYLE", "vllm")
    monkeypatch.setenv("QWEN_ASR_LANGUAGE", "zh")
    assert fun._call_qwen_asr(_wav(tmp_path)) == "你好"
    assert b'name="language"\r\n\r\nzh\r\n' in captured["body"]


def test_english_normal_density_not_flagged_and_not_clamped():
    text = (
        "Hi, my name is Mari Takahashi. I play video games for a living and I have been "
        "doing it for about five years now. Today I am really excited to be here with all "
        "of you and share some stories from my very first baking competition."
    )
    assert not fun._is_overdense_asr_text(text, 11_140)
    assert not fun._is_unusable_qwen_asr_text(text, 11_140)
    assert fun._clamp_qwen_asr_text(text) == text


def test_english_word_salad_still_flagged_and_clamped_on_word_boundary():
    runaway = " ".join(["actually"] * 400)
    assert fun._is_overdense_asr_text(runaway, 20_000)
    assert fun._is_unusable_qwen_asr_text(runaway, 20_000)
    clipped = fun._clamp_qwen_asr_text(runaway)
    assert len(clipped.split()) < 400
    assert all(w == "actually" for w in clipped.split())
