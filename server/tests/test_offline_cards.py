import os
import sys
import unittest
from pathlib import Path
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.offline_cards import merge_offline_transcript_rows  # noqa: E402


class OfflineCardMergeTests(unittest.TestCase):
    @staticmethod
    def _row(start_ms: int, end_ms: int, content: str, speaker_id: str = "spk_0") -> dict:
        return {
            "speaker": "发言人A" if speaker_id == "spk_0" else "发言人B",
            "speaker_id": speaker_id,
            "role": "",
            "content": content,
            "timestamp": f"{start_ms // 60000:02d}:{(start_ms % 60000) // 1000:02d}",
            "offset_ms": start_ms,
            "start_ms": start_ms,
            "end_ms": end_ms,
        }

    def test_merges_short_same_speaker_rows_like_realtime_cards(self):
        rows = [
            self._row(170, 410, "好，"),
            self._row(570, 1550, "大家静一静啊。"),
            self._row(1710, 2850, "班前会开始了。"),
            self._row(3150, 10530, "首先点名张建国到李明辉到王志强到赵卫东，"),
        ]

        with mock.patch.dict(os.environ, {"OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000"}, clear=False):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["start_ms"], 170)
        self.assertEqual(merged[0]["end_ms"], 10530)
        self.assertIn("好，大家静一静啊。班前会开始了。", merged[0]["content"])

    def test_speaker_change_starts_new_card(self):
        rows = [
            self._row(0, 1000, "第一句，", "spk_0"),
            self._row(1200, 2200, "第二句。", "spk_1"),
        ]

        merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 2)

    def test_long_gap_starts_new_card(self):
        rows = [
            self._row(0, 1000, "第一句，"),
            self._row(10000, 11200, "第二句。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 2)

    def test_incomplete_sentence_can_merge_with_soft_gap(self):
        rows = [
            self._row(0, 1000, "为了个人安全、为了家庭幸福"),
            self._row(6500, 7600, "我宣誓尊章守纪。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "OFFLINE_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)
        self.assertIn("为了个人安全、为了家庭幸福，我宣誓尊章守纪。", merged[0]["content"])

    def test_complete_sentence_does_not_use_incomplete_soft_gap(self):
        rows = [
            self._row(0, 1000, "第一句已经结束。"),
            self._row(6500, 7600, "第二句重新开始。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "OFFLINE_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 2)

    def test_qwen_period_can_still_merge_when_next_piece_continues_sentence(self):
        rows = [
            self._row(0, 1000, "为了个人安全。"),
            self._row(6500, 7600, "以及家庭幸福，我宣誓尊章守纪。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "OFFLINE_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)
        self.assertIn("为了个人安全。以及家庭幸福", merged[0]["content"])

    def test_m182_asr_weak_period_before_juejing_tou_continues_sentence(self):
        rows = [
            self._row(49130, 71520, "瓦斯浓度正常。但要注意绝境。"),
            self._row(71520, 96220, "头前方三十米处探放水钻探，发现含水层有渗水迹象。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "OFFLINE_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)
        self.assertIn("但要注意绝境头前方三十米处探放水钻探", merged[0]["content"])

    def test_hard_gap_still_splits_incomplete_sentence(self):
        rows = [
            self._row(0, 1000, "为了个人安全、为了家庭幸福"),
            self._row(14000, 15000, "我宣誓尊章守纪。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "OFFLINE_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 2)

    def test_soft_length_does_not_split_unfinished_sentence(self):
        rows = [
            self._row(0, 1000, "为了个人安全" * 18),
            self._row(1500, 2400, "我宣誓尊章守纪。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_CARD_SOFT_MAX_CHARS": "80",
                "OFFLINE_CARD_HARD_MAX_CHARS": "400",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)

    def test_hard_length_still_splits_unfinished_sentence(self):
        rows = [
            self._row(0, 1000, "为了个人安全" * 18),
            self._row(1500, 2400, "我宣誓尊章守纪。"),
        ]

        with mock.patch.dict(
            os.environ,
            {
                "OFFLINE_CARD_MERGE_MAX_GAP_MS": "3000",
                "OFFLINE_CARD_SOFT_MAX_CHARS": "80",
                "OFFLINE_CARD_HARD_MAX_CHARS": "100",
            },
            clear=False,
        ):
            merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 2)


    def test_trailing_ellipsis_is_stripped_from_card(self):
        for tail in ("……", "…", "...", "......", "⋯", "。……", "，..."):
            rows = [self._row(0, 1000, f"然后AI就是像一个人{tail}")]
            merged = merge_offline_transcript_rows(rows)
            self.assertEqual(len(merged), 1)
            self.assertFalse(
                merged[0]["content"].endswith(("…", "⋯", ".")),
                f"tail={tail!r} 未被剥离: {merged[0]['content']!r}",
            )
            self.assertTrue(merged[0]["content"].startswith("然后AI就是像一个人"))

    def test_single_sentence_punctuation_is_preserved(self):
        for tail in ("。", "！", "？"):
            rows = [self._row(0, 1000, f"班前会结束了{tail}")]
            merged = merge_offline_transcript_rows(rows)
            self.assertEqual(merged[0]["content"], f"班前会结束了{tail}")

    def test_trailing_weak_punctuation_is_stripped_from_card(self):
        for tail in ("，", ",", "、", "：", ":", "；", ";", "，…", "、，"):
            rows = [self._row(0, 1000, f"首先点名张建国{tail}")]
            merged = merge_offline_transcript_rows(rows)
            self.assertEqual(len(merged), 1)
            self.assertEqual(
                merged[0]["content"], "首先点名张建国",
                f"tail={tail!r} 未被剥离: {merged[0]['content']!r}",
            )

    def test_midcard_ellipsis_removed_when_rows_merge(self):
        rows = [
            self._row(0, 1000, "然后AI就是像一个人……"),
            self._row(1200, 2200, "他可能讲究的就是这个事。"),
        ]

        merged = merge_offline_transcript_rows(rows)

        self.assertEqual(len(merged), 1)
        self.assertNotIn("…", merged[0]["content"])
        self.assertIn("然后AI就是像一个人，他可能讲究的就是这个事。", merged[0]["content"])


if __name__ == "__main__":
    unittest.main()
