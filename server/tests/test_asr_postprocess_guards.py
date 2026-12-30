"""Guards for Qwen ASR hotword prompt, Chinese text correction and summary kind routing."""
from types import SimpleNamespace

from model_services import funasr_server as fun
from model_services import summary_server as ss
from services.asr_hotwords import HotwordEntry
from services.asr_hotwords import qwen_hotword_prompt
from services.meeting_summary_module import MeetingSummaryModule


def test_hotword_prompt_modes(monkeypatch):
    monkeypatch.delenv("QWEN_HOTWORD_PROMPT_MAX_TERMS", raising=False)
    monkeypatch.delenv("QWEN_HOTWORD_PROMPT_MAX_CHARS", raising=False)
    monkeypatch.delenv("QWEN_HOTWORD_SCENE_TEXT", raising=False)
    entries = [HotwordEntry(word=f"术语{i}", weight=100 - i) for i in range(50)]
    terms_prompt = qwen_hotword_prompt(entries, mode="terms")
    assert "(" not in terms_prompt and "权重" not in terms_prompt and "请优先" not in terms_prompt
    assert len(terms_prompt) <= 170 and terms_prompt.startswith("会议领域术语：")

    scene_prompt = qwen_hotword_prompt(entries, mode="scene")
    assert scene_prompt.startswith("以下是一段中文会议录音") and scene_prompt.endswith("相关。")
    assert "(" not in scene_prompt and "术语8、" not in scene_prompt
    assert qwen_hotword_prompt(entries, mode="off") == ""

    monkeypatch.setenv("QWEN_HOTWORD_PROMPT_MODE", "scene")
    assert qwen_hotword_prompt(entries) == scene_prompt


def test_english_segment_skips_hotword_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("QWEN_ASR_LANGUAGE", "auto")
    monkeypatch.setattr(fun, "_qwen_hotwords", lambda: [HotwordEntry("掘进头", 100)])
    calls = []

    def fake_call(path, *, hotword_prompt=None):
        calls.append(hotword_prompt)
        return "Baking experience is limited to eating raw cookie dough."

    monkeypatch.setattr(fun, "_call_qwen_asr", fake_call)
    monkeypatch.setattr(fun, "_vad_split_for_qwen", lambda *a, **k: [(0, 3000)])
    monkeypatch.setattr(fun, "_concat_wav_ranges", lambda *a, **k: str(tmp_path / "s.wav"))
    (tmp_path / "s.wav").write_bytes(b"RIFF")

    segs = [{"start_ms": 0, "end_ms": 3000, "speaker": "甲", "content": "my backing experience"}]
    out = fun._transcribe_segments_with_qwen("/tmp/full.wav", segs)
    assert calls == [""]
    assert "raw cookie dough" in out[0]["content"]
    assert out[0]["qwen_asr_applied"] is True


def test_chinese_segment_keeps_hotword_prompt(tmp_path, monkeypatch):
    monkeypatch.setenv("QWEN_ASR_LANGUAGE", "auto")
    monkeypatch.setattr(fun, "_qwen_hotwords", lambda: [HotwordEntry("掘进头", 100)])
    calls = []

    def fake_call(path, *, hotword_prompt=None):
        calls.append(hotword_prompt)
        return "今天讨论掘进头的支护安排"

    monkeypatch.setattr(fun, "_call_qwen_asr", fake_call)
    monkeypatch.setattr(fun, "_vad_split_for_qwen", lambda *a, **k: [(0, 3000)])
    monkeypatch.setattr(fun, "_concat_wav_ranges", lambda *a, **k: str(tmp_path / "s.wav"))
    (tmp_path / "s.wav").write_bytes(b"RIFF")

    segs = [{"start_ms": 0, "end_ms": 3000, "speaker": "甲", "content": "今天讨论掘进头"}]
    fun._transcribe_segments_with_qwen("/tmp/full.wav", segs)
    assert len(calls) == 1 and "掘进头" in calls[0] and "100" not in calls[0]


def test_accept_correction_blocks_antonym_and_non_chinese():
    ok, _ = ss._accept_correction("我怕那个人流量有点少", "我怕那个人流量有点多")
    assert not ok
    ok, reason = ss._accept_correction("Baking experience is limited to eating", "Baking experience is limited")
    assert not ok and reason == "non_chinese"
    ok, _ = ss._accept_correction("今天煤矿的徽议很重要", "今天煤矿的会议很重要")
    assert ok


def test_proposed_todo_reclassified_to_conclusion():
    module = MeetingSummaryModule(None)
    anchors = {
        "S0001": SimpleNamespace(text="操场的话这段时间太热了，人流量有点少。", segment_id="seg1", asr_context_risk=False),
        "S0002": SimpleNamespace(text="需要张三明天提交采购清单。", segment_id="seg2", asr_context_risk=False),
    }
    warnings = []
    cands = module._build_ledger([
        {
            "anchor_ids": ["S0001"],
            "evidence_quote": "操场的话这段时间太热了，人流量有点少。",
            "claim": "操场天气热且人流量偏少",
            "kind": "todo",
            "decision_status": "proposed",
            "action_status": "pending",
        },
        {
            "anchor_ids": ["S0002"],
            "evidence_quote": "需要张三明天提交采购清单。",
            "claim": "张三明天提交采购清单",
            "kind": "todo",
            "decision_status": "not_applicable",
            "action_status": "pending",
        },
    ], anchors, warnings)
    assert cands[0].kind == "conclusion"
    assert cands[1].kind == "todo"
