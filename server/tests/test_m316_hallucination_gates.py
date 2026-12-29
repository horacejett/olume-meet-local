"""Regression tests for m_316 Qwen semantic-hallucination gates."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from model_services.funasr_server import (  # noqa: E402
    _clamp_qwen_asr_text,
    _has_semantic_hallucination_markers,
    _is_overdense_asr_text,
    _is_unusable_qwen_asr_text,
    _transcribe_segments_with_qwen,
)
from services import task_runner as tr  # noqa: E402


# 截图同源片段：20.4s → 3041 字祝福语/成语墙（meeting 316 seg 13383 中后段）
_M316_HALLUCINATION = (
    "吗咱俩以后多联系行不行好好学习天天向上加油努力工作每天进步一点好不好"
    "明天早上八点准时开播哟大家晚安睡觉早点休息别熬夜注意身体健康身体健康"
    "平安幸福快乐每一天祝各位观众朋友们节日愉快万事如意阖家欢乐新年吉祥年"
    "到福星高照财源滚滚发大水发财致富顺风车好运连连走天下有钱花无烦恼"
) * 5  # ~1500+ 字，模拟真实超密输出


class OverdenseGateTests(unittest.TestCase):
    def test_m316_segment_is_overdense(self):
        # 20.44s / 3041 chars ≈ 148 cps
        text = _M316_HALLUCINATION[:3041]
        self.assertTrue(_is_overdense_asr_text(text, 20_440))
        self.assertTrue(_is_unusable_qwen_asr_text(text, 20_440))

    def test_normal_speech_density_is_ok(self):
        # ~5 cps over 20s → 100 chars，正常会议口语
        text = "然后这个排班规则就是不能连班，双带班机制也要明确一下。" * 2
        self.assertFalse(_is_overdense_asr_text(text, 20_000))
        self.assertFalse(_is_unusable_qwen_asr_text(text, 20_000))

    def test_short_text_not_flagged_even_if_dense(self):
        self.assertFalse(_is_overdense_asr_text("考核一下", 100))


class SemanticMarkerTests(unittest.TestCase):
    def test_m316_idiom_wall_hits_markers(self):
        self.assertTrue(_has_semantic_hallucination_markers(_M316_HALLUCINATION))

    def test_normal_meeting_text_no_markers(self):
        text = "值班和代班要分开，不能连班，周例会再核对一次排班表。" * 5
        self.assertFalse(_has_semantic_hallucination_markers(text))


class ClampTokenBudgetTests(unittest.TestCase):
    def test_clamp_respects_max_tokens(self):
        with mock.patch.dict(os.environ, {"QWEN_ASR_OFFLINE_MAX_TOKENS": "50"}):
            out = _clamp_qwen_asr_text("字" * 200)
        compact = "".join(out.split())
        self.assertLessEqual(len(compact), 50)
        self.assertGreater(len(compact), 0)


class TranscribeFallbackTests(unittest.TestCase):
    def test_overdense_qwen_output_falls_back_to_funasr(self):
        segs = [{
            "start_ms": 59_610,
            "end_ms": 80_050,
            "speaker": "甲",
            "speaker_id": "spk_0",
            "content": "对，就是考核一下下属效率。",
        }]
        with mock.patch(
            "model_services.funasr_server._vad_split_for_qwen",
            return_value=[(59_610, 80_050)],
        ), mock.patch(
            "model_services.funasr_server._concat_wav_ranges",
            return_value="/tmp/fake.wav",
        ), mock.patch(
            "model_services.funasr_server._call_qwen_asr",
            return_value=_M316_HALLUCINATION[:3041],
        ), mock.patch("os.unlink"):
            out = _transcribe_segments_with_qwen("/tmp/full.wav", segs)
        self.assertEqual(out[0]["content"], "对，就是考核一下下属效率。")
        self.assertFalse(out[0].get("qwen_asr_applied"))


class FolioPreferQwenTests(unittest.TestCase):
    def test_folio_defaults_to_false(self):
        meeting = SimpleNamespace(
            id=316,
            audio_file_name="316_folio_20260729231652.ogg",
            audio_url="/uploads/meetings/316/x_folio_y.mp3",
        )
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OFFLINE_FOLIO_USE_QWEN", None)
            self.assertTrue(tr._is_folio_meeting(meeting))
            self.assertFalse(tr._offline_prefer_qwen(meeting))

    def test_non_folio_respects_offline_asr_use_qwen(self):
        meeting = SimpleNamespace(
            id=1,
            audio_file_name="upload.wav",
            audio_url="/uploads/meetings/1/upload.wav",
        )
        with mock.patch.object(tr, "_is_folio_meeting", return_value=False), mock.patch.dict(
            os.environ, {"OFFLINE_ASR_USE_QWEN": "1"}
        ):
            self.assertTrue(tr._offline_prefer_qwen(meeting))
        with mock.patch.object(tr, "_is_folio_meeting", return_value=False), mock.patch.dict(
            os.environ, {"OFFLINE_ASR_USE_QWEN": "0"}
        ):
            self.assertFalse(tr._offline_prefer_qwen(meeting))


if __name__ == "__main__":
    unittest.main()
