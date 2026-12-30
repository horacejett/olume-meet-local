"""Deterministic pinyin hotword alignment tests."""
from services.asr_hotwords import HotwordEntry
from services.hotword_pinyin_fix import apply_pinyin_hotword_fix, fix_transcript_rows


def test_homophone_and_near_final_fixes():
    text = "我们下周检查一下炭放水和探放谁的落实情况，掘井头要及时支护。"
    entries = [HotwordEntry("探放水", 90), HotwordEntry("掘进头", 100)]
    out, fixes = apply_pinyin_hotword_fix(text, entries=entries)
    assert "探放水" in out and "炭放水" not in out
    assert "掘进头" in out and "掘井头" not in out
    assert ("炭放水", "探放水") in fixes
    assert ("掘井头", "掘进头") in fixes


def test_dictionary_word_and_negation_protected():
    assert apply_pinyin_hotword_fix("他瞪着一双大眼吓人", entries=[HotwordEntry("打眼", 90)])[0] == "他瞪着一双大眼吓人"
    assert apply_pinyin_hotword_fix("我们步开这个隐患不谈", entries=[HotwordEntry("不开", 90)])[0] == "我们步开这个隐患不谈"


def test_antonym_never_swapped_and_unrelated_text_untouched():
    text = "我怕那个人流量有点少，今天讨论新生社团招新地点。"
    entries = [HotwordEntry("探放水", 90), HotwordEntry("掘进头", 100)]
    out, fixes = apply_pinyin_hotword_fix(text, entries=entries)
    assert out == text and fixes == []


def test_hotword_off_and_non_chinese_skip(monkeypatch):
    monkeypatch.setenv("ASR_PINYIN_HOTWORD_FIX", "0")
    assert apply_pinyin_hotword_fix("炭放水检查", entries=[HotwordEntry("探放水", 90)])[0] == "炭放水检查"
    monkeypatch.setenv("ASR_PINYIN_HOTWORD_FIX", "1")
    assert apply_pinyin_hotword_fix("Baking experience is limited", entries=[HotwordEntry("探放水", 90)])[0] == "Baking experience is limited"


def test_master_hotword_switch_disables_default_lookup(monkeypatch, tmp_path):
    from services import hotword_config

    monkeypatch.setenv("HOTWORD_CONFIG_PATH", str(tmp_path / "hw.json"))
    hotword_config.save_config({"enabled": False, "lists": [{"name": "煤", "enabled": True, "content": "探放水 100"}]})
    rows = [{"content": "检查炭放水进度"}]
    stat = fix_transcript_rows(rows)
    assert stat["applied"] == 0
    assert rows[0]["content"] == "检查炭放水进度"


def test_weight_threshold_filters_low_weight_hotword():
    out, _ = apply_pinyin_hotword_fix("炭放水检查", entries=[HotwordEntry("探放水", 50)])
    assert out == "炭放水检查"
