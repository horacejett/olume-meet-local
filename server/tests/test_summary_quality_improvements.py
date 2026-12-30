"""Quality improvements: anti over-compression, overlap dedup, thin fallback and topic."""
from unittest import mock

from services.meeting_summary_module import MeetingSummaryModule, SummaryRequest
from model_services import summary_server


class _StaticAdapter:
    def __init__(self, items):
        self.items = items

    def generate(self, stage, prompt, max_output_tokens):
        return {"items": self.items}


def _cand(cid):
    return {"candidate_ids": [cid], "text": cid}


def test_adjudicate_atomizes_three_plus_candidate_conclusion_merge():
    from services.meeting_summary_module import _Candidate

    module = MeetingSummaryModule(_StaticAdapter([
        {"candidate_ids": ["C0001", "C0002", "C0003", "C0004"], "text": "事实一；事实二；事实三；事实四"},
    ]))
    candidates = [
        _Candidate(
            candidate_id=f"C000{i}", anchor_ids=[f"S000{i}"], evidence_quote=f"原文{i}",
            claim=f"独立事实{i}", kind="conclusion", decision_status="not_applicable",
            action_status="not_applicable", owner="", owner_quote="", deadline="", deadline_quote="",
            importance="high", asr_risk="low",
        )
        for i in range(1, 5)
    ]
    with mock.patch.object(MeetingSummaryModule, "_adjudication_prompt", return_value="p"):
        drafts = module._adjudicate(None, candidates, {}, "conclusion")
    assert len(drafts) == 4
    assert all(len(d.candidate_ids) == 1 for d in drafts)


def test_chunk_overlap_and_subset_dedup():
    module = MeetingSummaryModule(None, chunk_target_chars=150, chunk_max_chars=180, chunk_overlap_anchors=1)
    anchors = [
        type("A", (), {"anchor_id": f"S{i}", "text": "短句"})()
        for i in range(1, 9)
    ]
    chunks = module._build_chunks(anchors)
    assert len(chunks) >= 2
    assert chunks[0][-1].anchor_id == chunks[1][0].anchor_id

    cands = module._build_ledger([
        {"anchor_ids": ["S0001", "S0002"], "evidence_quote": "同一句引文", "claim": "甲", "kind": "conclusion"},
        {"anchor_ids": ["S0001"], "evidence_quote": "同一句引文", "claim": "乙", "kind": "conclusion"},
        {"anchor_ids": ["S0003"], "evidence_quote": "同一句引文", "claim": "丙", "kind": "conclusion"},
    ], {
        f"S000{i}": type("N", (), {"text": "同一句引文", "segment_id": f"seg{i}", "asr_context_risk": False})()
        for i in (1, 2, 3)
    }, [])
    # S0001 is subset of (S0001,S0002) with same kind+quote -> skipped; S0003 adds new anchor -> kept
    assert [c.claim for c in cands] == ["甲", "丙"]


def _outcome(summary):
    return summary_server.SummaryOutcome(
        summary=summary,
        quality={"status": "passed", "issues": [], "warnings": []},
        metadata={"pipeline": "evidence_ledger_v2"},
    )


def test_thin_summary_triggers_richer_detailed_fallback():
    ledger = _outcome({"topic": "会议20261230171659", "conclusions": ["只有一句概括"], "decisions": [], "todos": []})
    transcripts = [{"content": "字" * 1200}]
    rich = {"topic": "讲解", "conclusions": [f"要点{i}" for i in range(6)], "decisions": ["决定甲"], "todos": []}
    with mock.patch.object(summary_server, "_generate_summary_from_transcripts", return_value=rich) as m:
        out = summary_server._fallback_empty_evidence_summary(ledger, "会议20261230171659", transcripts, None, "full")
    assert m.called
    assert len(out.summary["conclusions"]) == 6
    assert "thin_summary_prompt_fallback" in out.quality["warnings"]


def test_thin_fallback_failure_keeps_ledger_summary():
    ledger = _outcome({"topic": "t", "conclusions": ["已有结论甲"], "decisions": [], "todos": []})
    transcripts = [{"content": "字" * 1200}]
    with mock.patch.object(summary_server, "_generate_summary_from_transcripts", side_effect=RuntimeError("timeout")):
        out = summary_server._fallback_empty_evidence_summary(ledger, "t", transcripts, None, "full")
    assert out.summary["conclusions"] == ["已有结论甲"]


def test_semantic_topic_only_replaces_auto_timestamp_title():
    base = _outcome({"topic": "会议20261230171659", "conclusions": ["陕西历史博物馆馆藏丰富"], "decisions": [], "todos": []})
    with mock.patch.object(summary_server, "_call_transformers", return_value="陕西历史博物馆讲解参观") as m:
        out = summary_server._ensure_semantic_topic_on_outcome(base)
    assert out.summary["topic"] == "陕西历史博物馆讲解参观"
    assert m.called

    new_fmt = _outcome({"topic": "会议 2026-12-30 17-16-59", "conclusions": ["煤矿安全例会讨论隐患"], "decisions": [], "todos": []})
    with mock.patch.object(summary_server, "_call_transformers", return_value="煤矿安全隐患讨论"):
        out_fmt = summary_server._ensure_semantic_topic_on_outcome(new_fmt)
    assert out_fmt.summary["topic"] == "煤矿安全隐患讨论"

    named = _outcome({"topic": "周例会", "conclusions": ["讨论排班"], "decisions": [], "todos": []})
    with mock.patch.object(summary_server, "_call_transformers") as m2:
        out2 = summary_server._ensure_semantic_topic_on_outcome(named)
    assert out2.summary["topic"] == "周例会"
    assert not m2.called


def test_adapter_initial_call_exception_retries_greedy(monkeypatch):
    monkeypatch.setenv("SUMMARY_JSON_PARSE_RETRIES", "2")
    monkeypatch.setenv("SUMMARY_ENABLE_THINKING", "0")
    monkeypatch.delenv("SUMMARY_PRIMARY_ENABLE_THINKING", raising=False)
    calls = []

    def fake(prompt, **kw):
        calls.append(kw)
        if len(calls) == 1:
            raise TimeoutError("30s timeout")
        return '{"ok": true}'

    with mock.patch.object(summary_server, "_call_transformers", side_effect=fake):
        out = summary_server._LocalStructuredGenerationAdapter().generate("extract_evidence", "p", 512)
    assert out == {"ok": True}
    assert calls[1]["temperature_override"] == 0.0


def test_latin_transcript_prefers_chinese_detailed_summary():
    ledger = _outcome({"topic": "English meeting", "conclusions": ["Hi, my name is A. I work on pies."] * 8, "decisions": [], "todos": []})
    transcripts = [{"content": "Hi, my name is Mari. I love pies and competition baking. " * 20}]
    rich_cn = {"topic": "英文访谈", "conclusions": ["嘉宾介绍了派制作经历"], "decisions": [], "todos": []}
    with mock.patch.object(summary_server, "_generate_summary_from_transcripts", return_value=rich_cn):
        out = summary_server._fallback_empty_evidence_summary(ledger, "English meeting", transcripts, None, "full")
    assert out.summary == rich_cn


def test_historical_or_third_party_decisions_demoted_but_current_kept():
    m = MeetingSummaryModule
    assert m._is_non_meeting_decision("建设新的博物馆，所以有了这座博物馆。", "陕西历史博物馆的建设源于周恩来总理陪同越南总理参观时要求陕西省政府建新馆的决策")
    assert m._is_non_meeting_decision("周恩来总理决定修建一座新馆", "周总理决定建馆")
    assert m._is_non_meeting_decision("一九七三年决定建设这座博物馆", "历史决定")
    assert not m._is_non_meeting_decision("我们决定三零一零八工作面本周每天产量压减到一千八百吨", "压产至1800吨")
    assert not m._is_non_meeting_decision("经讨论，会议决定下周三前完成风筒更换", "下周三换风筒")
    assert not m._is_non_meeting_decision("内部资料不能上传豆包等公有模型", "内部资料不上传公有模型")
