import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.forced_aligner import split_segment_by_boundaries  # noqa: E402
from services.meeting_finalize import plan_meeting_finalize  # noqa: E402
from services.realtime_clock import choose_focus_clock_ms, choose_focus_marker_ms, choose_realtime_clock_base_ms  # noqa: E402
from services.realtime_asr import (  # noqa: E402
    _ensure_wav,
    convert_full_and_trim,
    wav_duration_ms,
)
from services.realtime_commit import (  # noqa: E402
    can_append_transcript,
    defer_max_retries,
    is_strict_speaker_commit,
    normalize_punctuation,
    parse_merge_max_gap_ms,
    should_fallback_to_default_speaker,
    should_update_canonical,
    strip_asr_weak_terminator,
)
from services import realtime_punc  # noqa: E402
from services.realtime_speaker import (  # noqa: E402
    MIN_SEGMENT_MS_FOR_NEW_SPEAKER,
    SpeakerEmbeddingError,
    assign_speaker_to_segment,
    backfill_diarization_segment_embeddings,
    extract_speaker_embedding,
    match_segment_to_canonical,
)


class RealtimeHelperTests(unittest.TestCase):
    @staticmethod
    def _pcm_silence(duration_ms: int, sample_rate: int = 16000) -> bytes:
        samples = sample_rate * duration_ms // 1000
        return b"\x00\x00" * samples

    def test_can_append_same_speaker_within_3_seconds(self):
        base = SimpleNamespace(speaker_id="spk_1", is_highlight=False, end_ms=1000, start_ms=0)
        next_piece = {"speaker_id": "spk_1", "is_highlight": False, "start_ms": 4000}
        self.assertTrue(
            can_append_transcript(
                base,
                next_piece,
                merge_max_gap_ms=3000,
                has_boundary_between=False,
            )
        )

    def test_can_append_same_speaker_merges(self):
        """Same canonical speaker within gap should merge."""
        base = SimpleNamespace(speaker_id="spk_0", speaker="发言人A", is_highlight=False, end_ms=5000, start_ms=0)
        next_piece = {"speaker_id": "spk_0", "speaker": "发言人A", "is_highlight": False, "start_ms": 5200}
        self.assertTrue(
            can_append_transcript(base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False)
        )

    def test_can_append_different_speaker_no_merge(self):
        """Different canonical speakers should NOT merge."""
        base = SimpleNamespace(speaker_id="spk_0", speaker="发言人A", is_highlight=False, end_ms=5000, start_ms=0)
        next_piece = {"speaker_id": "spk_1", "speaker": "发言人B", "is_highlight": False, "start_ms": 5200}
        self.assertFalse(
            can_append_transcript(base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False)
        )

    def test_can_append_highlight_mismatch_no_merge(self):
        """Different is_highlight flags should NOT merge (focus boundary)."""
        base = SimpleNamespace(speaker_id="spk_0", speaker="发言人A", is_highlight=False, end_ms=5000, start_ms=0)
        next_piece = {"speaker_id": "spk_0", "speaker": "发言人A", "is_highlight": True, "start_ms": 5200}
        self.assertFalse(
            can_append_transcript(base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False)
        )

    def test_boundary_or_large_gap_forces_new_card(self):
        base = SimpleNamespace(speaker_id="spk_1", is_highlight=False, end_ms=1000, start_ms=0)
        next_piece = {"speaker_id": "spk_1", "is_highlight": False, "start_ms": 4001}
        self.assertFalse(
            can_append_transcript(
                base,
                next_piece,
                merge_max_gap_ms=3000,
                has_boundary_between=False,
            )
        )
        self.assertFalse(
            can_append_transcript(
                base,
                {"speaker_id": "spk_1", "is_highlight": False, "start_ms": 3500},
                merge_max_gap_ms=3000,
                has_boundary_between=True,
            )
        )

    def test_can_append_blocked_by_hard_terminator_when_card_is_long(self):
        """base.content 末尾是句末标点 + 已积累足够字数 时不应再 append。

        英文 ``.`` 故意不计入强终结标点：ASR 输出 ``"3.14"`` / 缩写时
        会出现 ``.``，把它当截断会过度拆行。
        """
        long_body = "刚才说完一句话很长很长很长很长很长很长很长很长很长很长" * 4  # ~120 chars
        for tail in ("。", "！", "？", "；", "…", "!", "?", ";"):
            base = SimpleNamespace(
                speaker_id="spk_0", is_highlight=False,
                end_ms=1000, start_ms=0, content=f"{long_body}{tail}",
            )
            next_piece = {"speaker_id": "spk_0", "is_highlight": False, "start_ms": 1500}
            self.assertFalse(
                can_append_transcript(
                    base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
                ),
                msg=f"末尾标点 {tail!r}（长卡片）应阻止 append",
            )

    def test_can_append_terminator_softened_for_short_card_short_gap(self):
        """m_132 修复：短卡片 + 短停顿，即使尾部句号也允许继续 append。

        Qwen3-ASR 在每个流式窗口（~6s）输出末尾几乎都会自动加「。」，但这只是
        模型习惯而非真正的句子终止。若卡片仍然很短（< 80 字）且实际停顿 < 1.2s，
        应当继续合并而非每 6s 开一张新卡。
        """
        base = SimpleNamespace(
            speaker_id="spk_1", is_highlight=False,
            end_ms=17140, start_ms=16320,
            content="牛低温。",  # 4 字短卡片
        )
        # 实际下一段距离 1.16s（gap < 1.2s）
        next_piece = {"speaker_id": "spk_1", "is_highlight": False, "start_ms": 18300}
        self.assertTrue(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_can_append_terminator_split_when_pause_is_long(self):
        """短卡片但真实停顿 ≥ 1.2s 时仍然开新行（真停顿了，不再算 Qwen 习惯性句号）。"""
        base = SimpleNamespace(
            speaker_id="spk_1", is_highlight=False,
            end_ms=1000, start_ms=0, content="短句一。",
        )
        next_piece = {"speaker_id": "spk_1", "is_highlight": False, "start_ms": 2300}  # gap = 1.3s
        self.assertFalse(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_can_append_incomplete_sentence_uses_soft_gap(self):
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0,
            content="为了个人安全、为了家庭幸福",
        )
        next_piece = {
            "speaker_id": "spk_0",
            "is_highlight": False,
            "start_ms": 6500,
            "content": "我宣誓尊章守纪。",
        }

        with mock.patch.dict(
            os.environ,
            {
                "REALTIME_MERGE_MAX_GAP_MS": "3000",
                "REALTIME_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "REALTIME_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            self.assertTrue(
                can_append_transcript(
                    base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
                )
            )

    def test_can_append_complete_sentence_does_not_use_soft_gap(self):
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0,
            content="第一句已经结束。",
        )
        next_piece = {
            "speaker_id": "spk_0",
            "is_highlight": False,
            "start_ms": 6500,
            "content": "第二句重新开始。",
        }

        with mock.patch.dict(
            os.environ,
            {
                "REALTIME_MERGE_MAX_GAP_MS": "3000",
                "REALTIME_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "REALTIME_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            self.assertFalse(
                can_append_transcript(
                    base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
                )
            )

    def test_can_append_weak_terminator_bridge_for_juejing_tou(self):
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=71520, start_ms=49130,
            content="瓦斯浓度正常。但要注意绝境。",
        )
        next_piece = {
            "speaker_id": "spk_0",
            "is_highlight": False,
            "start_ms": 71520,
            "content": "头前方三十米处探放水钻探，发现含水层有渗水迹象。",
        }

        self.assertTrue(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_normalize_punctuation_strips_leading_dangling_punct(self):
        # 卡片开头悬空标点应被剥掉（Qwen 跨窗口中间片段重转的典型瑕疵）
        self.assertEqual(normalize_punctuation("，没毛病，就看他要改"), "没毛病，就看他要改")
        self.assertEqual(normalize_punctuation("。结束会议"), "结束会议")
        self.assertEqual(normalize_punctuation("、那就得调一下。"), "那就得调一下。")

    def test_normalize_punctuation_collapses_repeated_punct(self):
        # 连续重复标点折叠：逗号串保留逗号，含强终结时保留强终结
        self.assertEqual(normalize_punctuation("那就得调一下，，，再看看"), "那就得调一下，再看看")
        self.assertEqual(normalize_punctuation("结束会议，。结束。"), "结束会议。结束。")
        self.assertEqual(normalize_punctuation("好的。。"), "好的。")
        self.assertEqual(normalize_punctuation("等一下。，然后呢"), "等一下。然后呢")

    def test_normalize_punctuation_handles_empty_and_punct_only(self):
        self.assertEqual(normalize_punctuation(""), "")
        self.assertEqual(normalize_punctuation(None), "")
        self.assertEqual(normalize_punctuation("，。，"), "")
        self.assertEqual(normalize_punctuation("   ，  "), "")

    def test_normalize_punctuation_keeps_normal_text_unchanged(self):
        self.assertEqual(normalize_punctuation("这边是红色，它也是红色。"), "这边是红色，它也是红色。")
        # 成对符号不受影响
        self.assertEqual(normalize_punctuation("（备注）继续"), "（备注）继续")

    def test_strip_asr_weak_terminator_removes_false_period(self):
        left = strip_asr_weak_terminator("瓦斯浓度正常。但要注意绝境。", "头前方三十米处探放水钻探")

        self.assertEqual(left, "瓦斯浓度正常。但要注意绝境")

    def test_can_append_hard_gap_still_splits_incomplete_sentence(self):
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0,
            content="为了个人安全、为了家庭幸福",
        )
        next_piece = {
            "speaker_id": "spk_0",
            "is_highlight": False,
            "start_ms": 14000,
            "content": "我宣誓尊章守纪。",
        }

        with mock.patch.dict(
            os.environ,
            {
                "REALTIME_INCOMPLETE_SENTENCE_GAP_MS": "8000",
                "REALTIME_CARD_HARD_GAP_MS": "12000",
            },
            clear=False,
        ):
            self.assertFalse(
                can_append_transcript(
                    base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
                )
            )

    def test_can_append_soft_length_does_not_split_unfinished_sentence(self):
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0,
            content="为了个人安全" * 18,
        )
        next_piece = {
            "speaker_id": "spk_0",
            "is_highlight": False,
            "start_ms": 1500,
            "content": "我宣誓尊章守纪。",
        }

        with mock.patch.dict(
            os.environ,
            {
                "REALTIME_CARD_SOFT_MAX_CHARS": "80",
                "REALTIME_CARD_HARD_MAX_CHARS": "400",
            },
            clear=False,
        ):
            self.assertTrue(
                can_append_transcript(
                    base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
                )
            )

    def test_can_append_allows_english_period_to_avoid_breaking_decimals(self):
        """英文 ``.`` 不计入强终结，避免 ``3.14`` / 缩写被错误截断。"""
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0, content="数据看 3.",
        )
        next_piece = {"speaker_id": "spk_0", "is_highlight": False, "start_ms": 1500}
        self.assertTrue(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_can_append_allowed_when_base_ends_with_comma(self):
        """逗号不是强终结标点，下一段仍应 append（避免误伤短句续讲）。"""
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0, content="先讲一下背景，",
        )
        next_piece = {"speaker_id": "spk_0", "is_highlight": False, "start_ms": 1500}
        self.assertTrue(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_can_append_blocked_by_soft_length_cap(self):
        """单卡片字数达到软上限（200）后强制开新行。"""
        base = SimpleNamespace(
            speaker_id="spk_0", is_highlight=False,
            end_ms=1000, start_ms=0, content="嗯" * 200,
        )
        next_piece = {"speaker_id": "spk_0", "is_highlight": False, "start_ms": 1500}
        self.assertFalse(
            can_append_transcript(
                base, next_piece, merge_max_gap_ms=3000, has_boundary_between=False,
            )
        )

    def test_split_segment_by_boundaries_prefers_alignment(self):
        alignment = [
            {"char": "你", "start_ms": 0, "end_ms": 450},
            {"char": "好", "start_ms": 450, "end_ms": 900},
            {"char": "世", "start_ms": 900, "end_ms": 1350},
            {"char": "界", "start_ms": 1350, "end_ms": 1800},
        ]
        parts, _ = split_segment_by_boundaries(
            {"content": "你好世界", "start_ms": 0, "end_ms": 1800},
            [950],
            alignment=alignment,
        )
        self.assertEqual([part["content"] for part in parts], ["你好", "世界"])
        self.assertEqual(parts[0]["start_ms"], 0)
        self.assertEqual(parts[0]["end_ms"], 900)
        self.assertEqual(parts[1]["start_ms"], 900)
        self.assertEqual(parts[1]["end_ms"], 1800)

    def test_split_segment_by_boundaries_falls_back_to_ratio(self):
        parts, _ = split_segment_by_boundaries(
            {"content": "重点内容继续", "start_ms": 0, "end_ms": 4000},
            [2000],
            alignment=[],
        )
        self.assertEqual(len(parts), 2)
        self.assertEqual("".join(part["content"] for part in parts), "重点内容继续")

    def test_clock_base_prefers_wall_time_when_latest_drift_is_too_large(self):
        self.assertEqual(
            choose_realtime_clock_base_ms(131091, 89850),
            89850,
        )
        self.assertEqual(
            choose_realtime_clock_base_ms(90200, 89850),
            90200,
        )

    def test_focus_marker_rejects_drifted_client_offset(self):
        self.assertEqual(
            choose_focus_marker_ms(89850, 91000),
            91000,
        )
        self.assertEqual(
            choose_focus_marker_ms(89850, 131091),
            89850,
        )

    def test_focus_clock_prefers_transcript_timeline_when_it_is_ahead(self):
        self.assertEqual(
            choose_focus_clock_ms(57000, 74000, 74120),
            74120,
        )
        self.assertEqual(
            choose_focus_clock_ms(57000, 74000, 0),
            74000,
        )

    def test_focus_clock_stays_on_audio_timeline_when_wall_runs_ahead(self):
        """设备缓冲 / 上传延迟使音频滞后墙钟时，marker 必须跟随音频时间轴，
        否则结束重点会框不到刚说完的最后一句（墙钟 9:13 但音频才 8:40）。"""
        # wall=553s 领先，但音频时间轴只到 520s → 取音频时间轴 520s
        self.assertEqual(
            choose_focus_clock_ms(553000, 520000, 520000),
            520000,
        )

    def test_focus_clock_falls_back_to_wall_before_any_audio(self):
        """会议刚开始、还没有任何音频进度时回退墙钟，避免 marker 卡在 0。"""
        self.assertEqual(
            choose_focus_clock_ms(1200, 0, 0),
            1200,
        )

    def test_realtime_finalize_keeps_existing_transcripts(self):
        plan = plan_meeting_finalize("REALTIME", True)
        self.assertFalse(plan.run_offline_processing)
        self.assertEqual(plan.status, "COMPLETED")
        self.assertEqual(plan.processing_progress, 100)
        self.assertEqual(plan.summary_status, "GENERATING")

    def test_upload_finalize_still_allows_offline_processing(self):
        plan = plan_meeting_finalize("UPLOAD", True)
        self.assertTrue(plan.run_offline_processing)
        self.assertEqual(plan.status, "TRANSCRIBING")
        self.assertEqual(plan.processing_progress, 0)
        self.assertEqual(plan.summary_status, "IDLE")

    def test_ensure_wav_wraps_pcm_stream(self):
        pcm = self._pcm_silence(1000)
        wav = _ensure_wav(
            pcm,
            audio_format="pcm_s16le",
            sample_rate=16000,
            channels=1,
            bits_per_sample=16,
        )
        self.assertIsNotNone(wav)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertEqual(wav_duration_ms(wav), 1000)

    def test_convert_full_and_trim_supports_pcm_stream(self):
        pcm = self._pcm_silence(1000)
        trimmed, total_ms = convert_full_and_trim(
            pcm,
            trim_start_ms=250,
            trim_end_ms=750,
            audio_format="pcm_s16le",
            sample_rate=16000,
            channels=1,
            bits_per_sample=16,
        )
        self.assertEqual(total_ms, 1000)
        self.assertIsNotNone(trimmed)
        self.assertEqual(wav_duration_ms(trimmed), 500)

    def test_match_segment_to_canonical_returns_best_above_threshold(self):
        registry = [
            {"speaker_id": "spk_0", "speaker": "发言人A", "embedding": [1.0, 0.0]},
            {"speaker_id": "spk_1", "speaker": "发言人B", "embedding": [0.0, 1.0]},
        ]
        matched, score = match_segment_to_canonical([0.99, 0.01], registry)
        self.assertIsNotNone(matched)
        self.assertEqual(matched["speaker_id"], "spk_0")
        self.assertGreater(score, 0.9)

    def test_match_segment_to_canonical_returns_none_below_threshold(self):
        registry = [
            {"speaker_id": "spk_0", "speaker": "发言人A", "embedding": [1.0, 0.0]},
        ]
        matched, score = match_segment_to_canonical([0.0, 1.0], registry, threshold=0.9)
        self.assertIsNone(matched)

    def test_match_segment_to_canonical_empty_embedding_returns_none(self):
        registry = [
            {"speaker_id": "spk_0", "speaker": "发言人A", "embedding": [1.0, 0.0]},
        ]
        matched, score = match_segment_to_canonical([], registry)
        self.assertIsNone(matched)
        self.assertEqual(score, -1.0)

    def test_match_segment_to_canonical_empty_registry(self):
        matched, score = match_segment_to_canonical([1.0, 0.0], [])
        self.assertIsNone(matched)
        self.assertEqual(score, -1.0)

    def test_match_segment_to_canonical_skips_merged_speakers(self):
        registry = [
            {"speaker_id": "spk_0", "speaker": "发言人A", "embedding": [1.0, 0.0],
             "merged_into_speaker_id": "spk_1"},
            {"speaker_id": "spk_1", "speaker": "发言人B", "embedding": [0.99, 0.01]},
        ]
        matched, score = match_segment_to_canonical([0.99, 0.01], registry)
        self.assertIsNotNone(matched)
        self.assertEqual(matched["speaker_id"], "spk_1")

    def test_min_segment_ms_for_new_speaker_is_1500(self):
        self.assertEqual(MIN_SEGMENT_MS_FOR_NEW_SPEAKER, 1500)

    def test_assign_speaker_to_segment_returns_none_without_overlap(self):
        speaker = assign_speaker_to_segment(
            1000,
            2000,
            [{"start_ms": 3000, "end_ms": 4000, "speaker_id": "spk_0", "speaker": "发言人A"}],
        )
        self.assertIsNone(speaker)

    def test_assign_speaker_fallback_nearest_when_no_overlap(self):
        """fallback_nearest=True should pick the nearest speaker when no overlap exists."""
        segs = [
            {"start_ms": 5000, "end_ms": 6000, "speaker_id": "spk_0", "speaker": "发言人A"},
            {"start_ms": 10000, "end_ms": 11000, "speaker_id": "spk_1", "speaker": "发言人B"},
        ]
        result = assign_speaker_to_segment(7000, 8000, segs, fallback_nearest=True)
        self.assertIsNotNone(result)
        self.assertEqual(result["speaker_id"], "spk_0")
        result_none = assign_speaker_to_segment(7000, 8000, segs, fallback_nearest=False)
        self.assertIsNone(result_none)

    def test_assign_speaker_to_segment_prefers_largest_overlap(self):
        speaker = assign_speaker_to_segment(
            1000,
            2000,
            [
                {"start_ms": 1000, "end_ms": 1600, "speaker_id": "spk_0", "speaker": "发言人A"},
                {"start_ms": 1500, "end_ms": 2000, "speaker_id": "spk_1", "speaker": "发言人B"},
            ],
        )
        self.assertEqual(speaker["speaker_id"], "spk_0")

    def test_assign_speaker_to_segment_rejects_ambiguous_overlap(self):
        speaker = assign_speaker_to_segment(
            1000,
            2000,
            [
                {"start_ms": 1000, "end_ms": 1700, "speaker_id": "spk_0", "speaker": "发言人A", "local_speaker_id": "local_0"},
                {"start_ms": 1300, "end_ms": 2000, "speaker_id": "spk_1", "speaker": "发言人B", "local_speaker_id": "local_1"},
            ],
        )
        self.assertIsNone(speaker)

    def test_assign_speaker_same_canonical_not_ambiguous(self):
        """Different local IDs resolved to the same canonical speaker should not trigger ambiguity."""
        speaker = assign_speaker_to_segment(
            1000,
            2000,
            [
                {"start_ms": 1000, "end_ms": 1700, "speaker_id": "spk_0", "speaker": "发言人A", "local_speaker_id": "local_0"},
                {"start_ms": 1300, "end_ms": 2000, "speaker_id": "spk_0", "speaker": "发言人A", "local_speaker_id": "local_1"},
            ],
        )
        self.assertIsNotNone(speaker)
        self.assertEqual(speaker["speaker_id"], "spk_0")

    @staticmethod
    def _build_silence_wav(duration_ms: int) -> bytes:
        """Build a mono 16-bit 16kHz silence WAV of the requested duration."""
        import struct

        sample_rate = 16000
        n = sample_rate * duration_ms // 1000
        hdr = bytearray(44)
        hdr[0:4] = b"RIFF"
        struct.pack_into("<I", hdr, 4, 36 + n * 2)
        hdr[8:12] = b"WAVE"
        hdr[12:16] = b"fmt "
        struct.pack_into("<I", hdr, 16, 16)
        struct.pack_into("<H", hdr, 20, 1)
        struct.pack_into("<H", hdr, 22, 1)
        struct.pack_into("<I", hdr, 24, sample_rate)
        struct.pack_into("<I", hdr, 28, sample_rate * 2)
        struct.pack_into("<H", hdr, 32, 2)
        struct.pack_into("<H", hdr, 34, 16)
        hdr[36:40] = b"data"
        struct.pack_into("<I", hdr, 40, n * 2)
        return bytes(hdr) + b"\x00\x00" * n

    def test_backfill_diarization_segment_embeddings_calls_extractor(self):
        # 段时长必须 >= min_slice_ms (500ms 默认守卫)，否则会被静默跳过 → 旧测试因此长期 fail。
        wav = self._build_silence_wav(duration_ms=2000)
        segs = [{"start_ms": 1000, "end_ms": 2000, "local_speaker_id": "spk_0"}]
        with mock.patch("services.realtime_speaker.extract_speaker_embedding", return_value=[1.0, 0.0, 0.5]):
            result = backfill_diarization_segment_embeddings(wav, segs, timeline_base_ms=1000)
        self.assertEqual(segs[0]["spk_embedding"], [1.0, 0.0, 0.5])
        self.assertEqual(result["rawEmbeddedSegments"], 0)
        self.assertEqual(result["backfilledSegments"], 1)
        self.assertEqual(result["missingSegments"], 0)

    def test_backfill_diarization_segment_embeddings_reports_missing_embedding(self):
        wav = self._build_silence_wav(duration_ms=2000)
        segs = [{"start_ms": 1000, "end_ms": 2000, "local_speaker_id": "spk_0"}]
        with mock.patch(
            "services.realtime_speaker.extract_speaker_embedding",
            side_effect=SpeakerEmbeddingError("empty embedding"),
        ):
            result = backfill_diarization_segment_embeddings(wav, segs, timeline_base_ms=1000)
        self.assertEqual(result["missingSegments"], 1)
        self.assertIn("empty embedding", result["errors"][0])

    def test_extract_speaker_embedding_rejects_empty_payload(self):
        with mock.patch("services.realtime_speaker._post_json", return_value={"embedding": []}):
            with self.assertRaises(SpeakerEmbeddingError):
                extract_speaker_embedding(b"wav")

    def test_embedding_list_handles_2d_numpy_array(self):
        """FunASR cam++ returns 2D np.array([[...]]); _embedding_list must flatten."""
        from services.realtime_speaker import _embedding_list

        emb_2d = [[0.1, 0.2, 0.3]]
        result = _embedding_list(emb_2d)
        self.assertEqual(result, [0.1, 0.2, 0.3])

        emb_1d = [0.1, 0.2, 0.3]
        result = _embedding_list(emb_1d)
        self.assertEqual(result, [0.1, 0.2, 0.3])

        self.assertEqual(_embedding_list(None), [])
        self.assertEqual(_embedding_list([]), [])

    def test_embedding_list_handles_numpy_tolist(self):
        """numpy ndarray .tolist() produces nested list for 2D; _embedding_list must handle."""
        from services.realtime_speaker import _embedding_list

        class FakeNdarray:
            def __init__(self, data):
                self._data = data
            def tolist(self):
                return self._data

        arr_2d = FakeNdarray([[1.0, 2.0, 3.0]])
        self.assertEqual(_embedding_list(arr_2d), [1.0, 2.0, 3.0])

        arr_1d = FakeNdarray([1.0, 2.0, 3.0])
        self.assertEqual(_embedding_list(arr_1d), [1.0, 2.0, 3.0])

    def test_match_segment_to_canonical_with_2d_embedding(self):
        """2D embeddings (from FunASR cam++) are handled by _embedding_list in registry."""
        from services.realtime_speaker import _embedding_list
        registry = [
            {"speaker_id": "spk_0", "speaker": "发言人A", "embedding": [0.5, 0.5]},
        ]
        emb = _embedding_list([[0.49, 0.51]])
        matched, score = match_segment_to_canonical(emb, registry)
        self.assertIsNotNone(matched)
        self.assertEqual(matched["speaker_id"], "spk_0")


class ParseMergeMaxGapMsTests(unittest.TestCase):
    """问题 4 修复：``REALTIME_MERGE_MAX_GAP_MS`` 解析的鲁棒性。

    旧实现把 ``<= 0`` 解释为"无限大 gap"（赋值 ``10**9``），导致同一发言人
    跨任意长静默都会被合并到同一张卡片。本组测试确保 0 / 负值 / 非法输入
    都被兜底为默认 3000，避免合并语义被静默扭曲。
    """

    def test_returns_value_when_positive(self):
        self.assertEqual(parse_merge_max_gap_ms("5000"), 5000)
        self.assertEqual(parse_merge_max_gap_ms("1"), 1)

    def test_zero_falls_back_to_default(self):
        # 这是核心回归：旧实现会把 0 变成 10^9，新实现退回 default
        self.assertEqual(parse_merge_max_gap_ms("0"), 3000)
        self.assertEqual(parse_merge_max_gap_ms("0", default=1234), 1234)

    def test_negative_falls_back_to_default(self):
        self.assertEqual(parse_merge_max_gap_ms("-1"), 3000)
        self.assertEqual(parse_merge_max_gap_ms("-9999", default=500), 500)

    def test_empty_or_whitespace_uses_default(self):
        self.assertEqual(parse_merge_max_gap_ms(""), 3000)
        self.assertEqual(parse_merge_max_gap_ms("   "), 3000)
        self.assertEqual(parse_merge_max_gap_ms(None), 3000)

    def test_non_integer_uses_default(self):
        self.assertEqual(parse_merge_max_gap_ms("abc"), 3000)
        self.assertEqual(parse_merge_max_gap_ms("1.5"), 3000)
        self.assertEqual(parse_merge_max_gap_ms(object()), 3000)

    def test_can_append_actually_blocks_long_gap_after_fix(self):
        """端到端验证：默认 3000ms gap 上限下，10 分钟静默不再触发合并。"""
        gap = parse_merge_max_gap_ms("0")  # 用户误配 0 → 实际 3000
        base = SimpleNamespace(speaker_id="spk_0", is_highlight=False, end_ms=0, start_ms=0)
        # 10 分钟后继续讲话
        next_piece = {"speaker_id": "spk_0", "is_highlight": False, "start_ms": 600_000}
        self.assertFalse(
            can_append_transcript(base, next_piece, merge_max_gap_ms=gap, has_boundary_between=False)
        )


class ShouldUpdateCanonicalTests(unittest.TestCase):
    """问题 3 修复：EMA 更新幂等守卫。

    30s 滑窗会让同一段 speaker segment 在多次 enrich 中重复进入
    ``_resolve_canonical_speakers``。should_update_canonical 通过 last_seen_ms
    比较防止旧段被反复叠加进 canonical embedding。
    """

    def test_new_segment_should_update(self):
        # 新段（end_ms > last_seen_ms）应当更新
        self.assertTrue(should_update_canonical(last_seen_ms=10_000, seg_end_ms=12_000))

    def test_already_processed_segment_should_skip(self):
        # 旧段（end_ms <= last_seen_ms）应当跳过
        self.assertFalse(should_update_canonical(last_seen_ms=10_000, seg_end_ms=10_000))
        self.assertFalse(should_update_canonical(last_seen_ms=10_000, seg_end_ms=5_000))

    def test_first_segment_for_canonical_should_update(self):
        # row.last_seen_ms 初始为 0 / None → 永远更新
        self.assertTrue(should_update_canonical(last_seen_ms=0, seg_end_ms=1_000))
        self.assertTrue(should_update_canonical(last_seen_ms=None, seg_end_ms=1_000))

    def test_invalid_inputs_default_to_zero(self):
        # 类型异常 → 不抛错，按 0 处理
        self.assertTrue(should_update_canonical(last_seen_ms="abc", seg_end_ms=1_000))
        self.assertFalse(should_update_canonical(last_seen_ms=1_000, seg_end_ms="abc"))
        self.assertFalse(should_update_canonical(last_seen_ms=None, seg_end_ms=None))


class ShouldFallbackToDefaultSpeakerTests(unittest.TestCase):
    """问题 5 修复：cam++ 失败时何时走 default speaker 兜底。

    设计：首次失败让 chunk defer 重试；只有当本批次已存在 _defer_count >= max-1
    的 chunk（再 defer 就会被 _MAX_DEFER_RETRIES 丢弃）时，才 fallback 落库。
    """

    def test_first_failure_should_not_fallback(self):
        # 全新批次没有 defer 历史 → 应该让它 defer 一次
        items = [{"chunk_key": 1, "content": "a"}, {"chunk_key": 2, "content": "b"}]
        self.assertFalse(should_fallback_to_default_speaker(items, max_defer_retries=2))

    def test_at_last_chance_should_fallback(self):
        # max_defer_retries=2 时，_defer_count=1 已是最后机会 → fallback（非严格模式）
        items = [{"chunk_key": 1, "content": "a", "_defer_count": 1}]
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "0"}, clear=False):
            self.assertTrue(should_fallback_to_default_speaker(items, max_defer_retries=2))

    def test_mixed_batch_uses_max_defer_count(self):
        # 批次中任意一个 chunk 到达最后机会，整批就要 fallback
        items = [
            {"chunk_key": 1, "content": "fresh"},
            {"chunk_key": 2, "content": "deferred-once", "_defer_count": 1},
        ]
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "0"}, clear=False):
            self.assertTrue(should_fallback_to_default_speaker(items, max_defer_retries=2))

    def test_empty_batch_does_not_fallback(self):
        # 空批次（cam++ 没东西可处理）不应触发 fallback
        self.assertFalse(should_fallback_to_default_speaker([], max_defer_retries=2))

    def test_higher_retry_budget_delays_fallback(self):
        # 把 max_defer_retries 调到 3，_defer_count=1 还有重试空间
        items = [{"chunk_key": 1, "content": "a", "_defer_count": 1}]
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "0"}, clear=False):
            self.assertFalse(should_fallback_to_default_speaker(items, max_defer_retries=3))
            items[0]["_defer_count"] = 2
            self.assertTrue(should_fallback_to_default_speaker(items, max_defer_retries=3))

    def test_strict_mode_never_fallback_even_at_last_chance(self):
        items = [{"chunk_key": 1, "content": "a", "_defer_count": 99}]
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "1"}, clear=False):
            self.assertFalse(should_fallback_to_default_speaker(items, max_defer_retries=2))


class StrictSpeakerCommitTests(unittest.TestCase):
    def test_is_strict_speaker_commit_defaults_on(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("REALTIME_STRICT_SPEAKER_COMMIT", None)
            self.assertTrue(is_strict_speaker_commit())

    def test_is_strict_speaker_commit_can_disable(self):
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "0"}, clear=False):
            self.assertFalse(is_strict_speaker_commit())

    def test_defer_max_retries_zero_means_unlimited(self):
        with mock.patch.dict(os.environ, {"REALTIME_DEFER_MAX_RETRIES": "0"}, clear=False):
            self.assertEqual(defer_max_retries(), 0)

    def test_assign_speaker_no_overlap_defers_without_fallback_nearest(self):
        segs = [
            {"start_ms": 5000, "end_ms": 6000, "speaker_id": "spk_0", "speaker": "甲"},
            {"start_ms": 10000, "end_ms": 11000, "speaker_id": "spk_1", "speaker": "乙"},
        ]
        result = assign_speaker_to_segment(7000, 8000, segs, fallback_nearest=False)
        self.assertIsNone(result)

    def test_session_end_flush_uses_force_full_audio(self):
        ws_source = (SERVER_ROOT / "routes" / "realtime_ws.py").read_text(encoding="utf-8")
        self.assertIn("def _flush_pending_at_session_end", ws_source)
        self.assertIn("_trigger_enrich(force_full_audio=True)", ws_source)
        self.assertIn("def _trigger_enrich(*, force_full_audio: bool = False)", ws_source)

    def test_speaker_pending_ws_event_present(self):
        ws_source = (SERVER_ROOT / "routes" / "realtime_ws.py").read_text(encoding="utf-8")
        self.assertIn('"type": "speaker_pending"', ws_source)


class PunctuateIfNeededTests(unittest.TestCase):
    """问题 1 / 问题 6：实时标点恢复客户端的回退与超时行为。

    任何异常 / 超时 / 已带标点 / 太短 都必须返回原文，绝不允许抛出。
    """

    def test_returns_text_unchanged_when_disabled(self):
        with mock.patch.dict(os.environ, {"REALTIME_PUNC_ENABLED": "0"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed("你好世界这是一段没有标点的中文"), "你好世界这是一段没有标点的中文")

    def test_skip_when_already_has_sentence_terminator(self):
        # 已有句末标点不应调用上游
        with mock.patch("services.realtime_punc.request.urlopen") as urlopen:
            text = "你好世界。"
            self.assertEqual(realtime_punc.punctuate_if_needed(text), text)
            urlopen.assert_not_called()

    def test_skip_when_too_short(self):
        with mock.patch("services.realtime_punc.request.urlopen") as urlopen, \
             mock.patch.dict(os.environ, {"REALTIME_PUNC_MIN_CHARS": "8", "REALTIME_PUNC_ENABLED": "1"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed("短"), "短")
            urlopen.assert_not_called()

    def test_falls_back_on_timeout(self):
        # 问题 6 关键回归：服务挂掉 / 超时时务必回退原文
        text = "这是一段足够长的没有标点的会议发言"
        with mock.patch("services.realtime_punc.request.urlopen", side_effect=TimeoutError("upstream slow")), \
             mock.patch.dict(os.environ, {"REALTIME_PUNC_ENABLED": "1"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed(text), text)

    def test_falls_back_on_http_error(self):
        from urllib import error as urllib_error
        text = "这是一段足够长的没有标点的会议发言"
        err = urllib_error.HTTPError(url="x", code=500, msg="upstream error", hdrs=None, fp=None)
        with mock.patch("services.realtime_punc.request.urlopen", side_effect=err), \
             mock.patch.dict(os.environ, {"REALTIME_PUNC_ENABLED": "1"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed(text), text)

    def test_falls_back_on_invalid_json(self):
        text = "这是一段足够长的没有标点的会议发言"

        class FakeResp:
            def read(self):
                return b"not-json"
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with mock.patch("services.realtime_punc.request.urlopen", return_value=FakeResp()), \
             mock.patch.dict(os.environ, {"REALTIME_PUNC_ENABLED": "1"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed(text), text)

    def test_uses_upstream_text_on_success(self):
        text = "这是一段足够长的没有标点的会议发言"
        punctuated = "这是一段足够长的，没有标点的会议发言。"

        class FakeResp:
            def read(self):
                return json.dumps({"text": punctuated, "applied": True}).encode("utf-8")
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with mock.patch("services.realtime_punc.request.urlopen", return_value=FakeResp()), \
             mock.patch.dict(os.environ, {"REALTIME_PUNC_ENABLED": "1"}, clear=False):
            self.assertEqual(realtime_punc.punctuate_if_needed(text), punctuated)

    def test_default_timeout_is_3_seconds(self):
        """问题 6：默认超时 3s（而非旧的 5s），避免拖慢 _commit_segments。"""
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("REALTIME_PUNC_TIMEOUT_SEC", None)
            self.assertEqual(realtime_punc._timeout_sec(), 3)


class DrainOptimizePunctuateRegressionTests(unittest.TestCase):
    """问题 1 关键回归：batch ASR 覆写前必须先经过 punctuate_if_needed。

    旧实现里 ``_drain_optimize`` 把 batch ASR 返回的纯文本直接覆盖 row.content，
    把 ``_commit_segments`` 阶段已经补好标点的内容擦掉，用户感知为"标点先出现
    再消失"。新代码必须在覆盖前再过一次 punctuate。
    """

    def test_drain_optimize_calls_punctuate_before_overwrite(self):
        """在 routes/realtime_ws.py 源码中验证 _drain_optimize 路径调用
        punctuate_if_needed —— 避免 batch ASR 覆写擦掉已补标点。

        采用源码静态检查而不是 mock 真实 WebSocket，是因为 _drain_optimize 是
        闭包，外部无法直接拿到/调用；但只要源码里调用顺序正确，运行时行为就
        是确定的（且 punctuate_if_needed 已有 mock 测试覆盖）。
        """
        ws_source = (SERVER_ROOT / "routes" / "realtime_ws.py").read_text(encoding="utf-8")

        # 定位 _drain_optimize 函数体
        drain_start = ws_source.index("def _drain_optimize")
        drain_end = ws_source.index("def _force_drain_optimize_until_empty", drain_start)
        drain_body = ws_source[drain_start:drain_end]

        # punctuate 可被进一步包裹（如 normalize_punctuation(punctuate_if_needed(text))），
        # 只要标点恢复仍在写回 row.content 之前发生即可。
        self.assertIn(
            "punctuate_if_needed(text)",
            drain_body,
            "_drain_optimize 必须在写回 row.content 前调 punctuate_if_needed",
        )
        # punctuate 必须出现在 row.content = text 之前
        punc_idx = drain_body.index("punctuate_if_needed(text)")
        assign_idx = drain_body.index("row.content = text")
        self.assertLess(punc_idx, assign_idx,
                        "punctuate 必须发生在 row.content 覆盖之前，否则就是回归")


class ForceDrainOptimizeStructureTests(unittest.TestCase):
    """问题 2 关键回归：cleanup 死循环已替换为带超时强制 cancel 的 helper。

    死循环本身依赖真实 ThreadPoolExecutor 难直接复现，这里采用源码结构断言：
    确保 ``_force_drain_optimize_until_empty`` 存在、调用了 ``cancel``、用 ``FuturesTimeoutError``
    捕获，且旧的 ``while optimize_future is not None or pending_optimize_jobs``
    死循环模式不再出现在 finally / end 事件里。
    """

    def setUp(self):
        self.ws_source = (SERVER_ROOT / "routes" / "realtime_ws.py").read_text(encoding="utf-8")

    def test_force_drain_helper_exists(self):
        self.assertIn("def _force_drain_optimize_until_empty", self.ws_source)

    def test_force_drain_uses_futures_timeout_and_cancel(self):
        helper_start = self.ws_source.index("def _force_drain_optimize_until_empty")
        helper_end = self.ws_source.index("\n    def _publish_keywords", helper_start)
        helper_body = self.ws_source[helper_start:helper_end]
        self.assertIn("FuturesTimeoutError", helper_body)
        self.assertIn(".cancel()", helper_body)
        self.assertIn("deadline = time.monotonic() + total_timeout", helper_body)

    def test_no_remaining_uncapped_optimize_loop(self):
        """两处旧死循环应已被 helper 调用取代。"""
        # 旧死循环的唯一字面特征
        bad_pattern = "while optimize_future is not None or pending_optimize_jobs:"
        # 仅出现在 _force_drain_optimize_until_empty 内一次
        self.assertEqual(
            self.ws_source.count(bad_pattern), 1,
            "旧的死循环模式应只剩 _force_drain_optimize_until_empty 内一处",
        )

    def test_end_and_finally_use_force_drain_helper(self):
        # end 事件块（session_ended = True 上下文）和 finally 块都应调用 helper
        helper_calls = self.ws_source.count("_force_drain_optimize_until_empty(ws_open=")
        self.assertGreaterEqual(
            helper_calls, 2,
            f"end 事件 + finally 块都应使用 helper，目前只有 {helper_calls} 处调用",
        )


class CamFailureFallbackIntegrationTests(unittest.TestCase):
    """问题 5：cam++ 失败 → 首次 defer，第二次才走 default 兜底。

    使用 should_fallback_to_default_speaker + 模拟的 items_snapshot 验证
    端到端决策逻辑，确保首次失败时整批 chunk 进入 defer 队列。
    """

    def test_first_enrich_defers_when_cam_fails(self):
        items = [
            {"chunk_key": 1, "content": "你好"},
            {"chunk_key": 2, "content": "世界"},
        ]
        # 第一次进入：没有 _defer_count，应该 defer 而不是 fallback
        self.assertFalse(should_fallback_to_default_speaker(items, max_defer_retries=2))

    def test_second_enrich_falls_back_when_cam_still_fails(self):
        # 非严格模式下第二次 enrich 仍失败才 fallback
        items = [
            {"chunk_key": 1, "content": "你好", "_defer_count": 1},
            {"chunk_key": 2, "content": "世界", "_defer_count": 1},
        ]
        with mock.patch.dict(os.environ, {"REALTIME_STRICT_SPEAKER_COMMIT": "0"}, clear=False):
            self.assertTrue(should_fallback_to_default_speaker(items, max_defer_retries=2))

    def test_drain_enrich_branches_present_in_source(self):
        """源码上验证 _drain_enrich 在 speakers=[] 时调用了 should_fallback_to_default_speaker
        并具备两条分支：True 才走 default，False 走 defer。"""
        ws_source = (SERVER_ROOT / "routes" / "realtime_ws.py").read_text(encoding="utf-8")
        block_start = ws_source.index("            if not speakers:")
        # 截取到下一个顶层缩进函数 / 控制流（保守地按行数取）
        block = ws_source[block_start:block_start + 2500]
        self.assertIn("should_fallback_to_default_speaker(", block)
        self.assertIn("cam++ persistently empty", block)  # fallback 分支日志
        self.assertIn("cam++ returned empty speakers", block)  # defer 分支日志


if __name__ == "__main__":
    unittest.main()
