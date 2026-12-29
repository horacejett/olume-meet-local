"""Regression tests for the m_132 fixes: offline pipeline + transcript snapshot."""
from __future__ import annotations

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

from model_services.funasr_server import (  # noqa: E402
    _is_degenerate_asr_text,
    _merge_same_speaker_segments,
)


class DegenerateAsrTextTests(unittest.TestCase):
    """单元覆盖 Qwen3-ASR 复读病态检测（m_132 故障核心）。"""

    def test_normal_text_is_not_degenerate(self):
        self.assertFalse(_is_degenerate_asr_text(""))
        self.assertFalse(_is_degenerate_asr_text("这是一段正常的会议讨论文本，包含多种字符。"))
        self.assertFalse(_is_degenerate_asr_text("好的好的好的，我明白了。"))  # 偶发重复但内容多样
        # 极短文本不判病态
        self.assertFalse(_is_degenerate_asr_text("好的。"))
        self.assertFalse(_is_degenerate_asr_text("是的。"))

    def test_single_char_repetition_loop_is_degenerate(self):
        """m_132 实例：1500+ 字"你"。"""
        self.assertTrue(_is_degenerate_asr_text("你" * 100))
        self.assertTrue(_is_degenerate_asr_text("你" * 50 + "一个，一个，个。"))

    def test_two_char_repetition_loop_is_degenerate(self):
        self.assertTrue(_is_degenerate_asr_text("好的" * 50))
        self.assertTrue(_is_degenerate_asr_text("是的" * 20 + "明白。"))

    def test_three_char_repetition_loop_is_degenerate(self):
        self.assertTrue(_is_degenerate_asr_text("我觉得" * 30))

    def test_long_text_with_few_unique_chars_is_degenerate(self):
        # 长 + 唯一字符 ≤ 3
        self.assertTrue(_is_degenerate_asr_text("啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯啊嗯"))

    def test_dominant_single_char_is_degenerate(self):
        # 70%+ 单字符占比
        text = "嗯" * 80 + "对的。"
        self.assertTrue(_is_degenerate_asr_text(text))


class MergeSameSpeakerSegmentsTests(unittest.TestCase):
    """覆盖把幽灵发言人零散爆点拼成长 chunk 的 m_132 bug。"""

    @staticmethod
    def _seg(start_ms: int, end_ms: int, spk: str = "spk_2") -> dict:
        return {"start_ms": start_ms, "end_ms": end_ms, "speaker_id": spk, "speaker": "X", "content": "x"}

    def test_short_gap_normal_merge(self):
        segs = [self._seg(0, 1000), self._seg(1500, 2500), self._seg(2700, 3700)]
        merged = _merge_same_speaker_segments(segs, gap_threshold_ms=1200, max_chunk_ms=25_000)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["start_ms"], 0)
        self.assertEqual(merged[0]["end_ms"], 3700)

    def test_long_gap_force_split(self):
        # 间隔 2s > 1.2s 阈值 → 不合并
        segs = [self._seg(0, 1000), self._seg(3000, 4000)]
        merged = _merge_same_speaker_segments(segs, gap_threshold_ms=1200, max_chunk_ms=25_000)
        self.assertEqual(len(merged), 2)

    def test_speaker_change_force_split(self):
        segs = [self._seg(0, 1000, "spk_0"), self._seg(1100, 2100, "spk_1")]
        merged = _merge_same_speaker_segments(segs, gap_threshold_ms=1200, max_chunk_ms=25_000)
        self.assertEqual(len(merged), 2)

    def test_max_chunk_cap_breaks_ghost_speaker_chain(self):
        """m_132 关键场景：spk_2 在 51s 内有 ~25 个 0.1~0.4s 爆点，每个之间 ~1.9s 静音。

        旧代码 gap=3000 + 无 max_chunk → 拼成 1 个 51s chunk → Qwen 复读病态。
        新代码 gap=1200 + max_chunk=25000 → 至少拆 ≥ 2 个 chunk。
        """
        segs = []
        cursor = 166_660
        # 25 个 200ms 爆点，每两个之间留 1.9s 间隔
        for _ in range(25):
            segs.append(self._seg(cursor, cursor + 200))
            cursor += 200 + 1_900
        # 此时 gap=1.9s > 1.2s 阈值，无论 max_chunk 怎么设都不会合并；
        # 这正是修复后的正确行为：1.9s 静音不再被错误地认为是同一段。
        merged = _merge_same_speaker_segments(segs, gap_threshold_ms=1200, max_chunk_ms=25_000)
        self.assertEqual(len(merged), 25, "1.9s 间隔在 1.2s 阈值下应该全部独立")

    def test_max_chunk_cap_breaks_truly_continuous_long_run(self):
        """另一面：即使 gap 都很短（< 1.2s），单段持续时间也不应该超过 max_chunk_ms。

        防止"一个人连讲 60s+"被合成一段后送 Qwen，触发复读。
        """
        segs = []
        cursor = 0
        # 60 个 800ms 爆点，每个之间 200ms gap → 总持续约 60s
        for _ in range(60):
            segs.append(self._seg(cursor, cursor + 800))
            cursor += 800 + 200
        merged = _merge_same_speaker_segments(segs, gap_threshold_ms=1200, max_chunk_ms=25_000)
        # 每个合并段都不超过 max_chunk
        for chunk in merged:
            self.assertLessEqual(
                chunk["end_ms"] - chunk["start_ms"], 25_000,
                f"合并后片段时长 {chunk['end_ms'] - chunk['start_ms']}ms 超过 max_chunk",
            )
        self.assertGreaterEqual(len(merged), 2, "60s 连续音频应至少拆 ≥ 2 个 chunk")


class TranscriptSnapshotTests(unittest.TestCase):
    """覆盖 _snapshot_transcript_segments：refine 启动前快照实时数据。"""

    def setUp(self):
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret")
        # 用一个临时的 SQLite 内存库，避开真实数据库副作用
        os.environ["SQLITE_DB_PATH"] = ":memory:"
        from app import create_app
        from extensions import db
        self._db = db
        self._app = create_app()
        # 测试代码已经在 create_app 时把表建好
        self._ctx = self._app.app_context()
        self._ctx.push()

    def tearDown(self):
        try:
            self._db.session.remove()
            self._db.drop_all()
        finally:
            self._ctx.pop()

    def test_snapshot_saves_all_rows_and_meta(self):
        from models import Meeting, TranscriptSegment, TranscriptSegmentHistory, User
        from services.task_runner import _snapshot_transcript_segments

        user = User(username="t1", password_hash="x")
        self._db.session.add(user)
        self._db.session.commit()

        meeting = Meeting(
            user_id=user.id, title="T", status="COMPLETED", source_type="REALTIME",
            audio_url="/uploads/test.mp3", audio_duration_sec=120,
            refine_status="IDLE", transcript_count=2,
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        self._db.session.add_all([
            TranscriptSegment(
                meeting_id=meeting.id, speaker="发言人A", speaker_id="spk_0",
                content="第一句。", timestamp_label="00:00",
                offset_ms=0, start_ms=0, end_ms=2000, source_chunk_key=1,
                is_highlight=False,
            ),
            TranscriptSegment(
                meeting_id=meeting.id, speaker="发言人B", speaker_id="spk_1",
                content="第二句。", timestamp_label="00:02",
                offset_ms=2000, start_ms=2000, end_ms=4000, source_chunk_key=2,
                is_highlight=True,
            ),
        ])
        self._db.session.commit()

        count = _snapshot_transcript_segments(meeting, reason="pre_refine")
        self.assertEqual(count, 2)

        snaps = TranscriptSegmentHistory.query.filter_by(meeting_id=meeting.id).all()
        self.assertEqual(len(snaps), 1)
        snap = snaps[0]
        self.assertEqual(snap.snapshot_reason, "pre_refine")
        self.assertEqual(snap.row_count, 2)

        payload = json.loads(snap.payload_json)
        self.assertEqual(len(payload), 2)
        # 按 start_ms 升序
        self.assertEqual(payload[0]["content"], "第一句。")
        self.assertEqual(payload[1]["content"], "第二句。")
        self.assertEqual(payload[1]["is_highlight"], True)
        self.assertEqual(payload[1]["source_chunk_key"], 2)

        meta = json.loads(snap.meta_json)
        self.assertEqual(meta["source_type"], "REALTIME")
        self.assertEqual(meta["audio_duration_sec"], 120)
        self.assertEqual(meta["transcript_count_before"], 2)

    def test_snapshot_failure_does_not_break_caller(self):
        from models import Meeting, User
        from services import task_runner

        user = User(username="t2", password_hash="x")
        self._db.session.add(user)
        self._db.session.commit()
        meeting = Meeting(user_id=user.id, title="T", status="COMPLETED", source_type="REALTIME")
        self._db.session.add(meeting)
        self._db.session.commit()

        # 让 db.session.add 抛错来模拟"快照写库失败"的场景
        # （任何此类异常都应被 _snapshot_transcript_segments 吞掉，返回 0）
        with mock.patch.object(
            task_runner.db.session, "add",
            side_effect=RuntimeError("simulated DB failure"),
        ):
            result = task_runner._snapshot_transcript_segments(meeting, reason="pre_refine")
        self.assertEqual(result, 0)

    def test_snapshot_handles_empty_transcripts(self):
        from models import Meeting, TranscriptSegmentHistory, User
        from services.task_runner import _snapshot_transcript_segments

        user = User(username="t3", password_hash="x")
        self._db.session.add(user)
        self._db.session.commit()
        meeting = Meeting(user_id=user.id, title="T", status="COMPLETED", source_type="REALTIME")
        self._db.session.add(meeting)
        self._db.session.commit()

        count = _snapshot_transcript_segments(meeting, reason="pre_refine")
        self.assertEqual(count, 0)
        snaps = TranscriptSegmentHistory.query.filter_by(meeting_id=meeting.id).all()
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0].row_count, 0)
        self.assertEqual(json.loads(snaps[0].payload_json), [])


class StripBoundaryOverlapDedupTests(unittest.TestCase):
    """覆盖 m_132 实时跨窗口复读：相邻 ASR 窗口尾巴/头部重叠裁剪。"""

    def test_strip_overlap_real_m132_case(self):
        from routes.realtime_ws import _strip_boundary_overlap

        prev = "冠益乳、E C，冠益乳、E C这些产品。"
        curr = "这些产品，酸奶这些，酸奶这些。"
        # 裁掉 "这些产品" 之类的重叠前缀，至少不应原样保留整段重复内容
        cleaned = _strip_boundary_overlap(prev, curr, min_overlap=4, max_overlap=24)
        self.assertNotEqual(cleaned, curr)
        # 实际效果：裁掉 "这些产品，"，保留 "酸奶这些，酸奶这些。"
        self.assertTrue(cleaned.startswith("酸奶") or len(cleaned) < len(curr))

    def test_strip_overlap_short_overlap_kept(self):
        """重叠 < min_overlap 阈值时不裁剪（避免误伤正常语气词）。"""
        from routes.realtime_ws import _strip_boundary_overlap

        prev = "好的。"
        curr = "的我们继续。"
        cleaned = _strip_boundary_overlap(prev, curr, min_overlap=4, max_overlap=24)
        self.assertEqual(cleaned, curr)

    def test_strip_overlap_no_overlap_returns_curr(self):
        from routes.realtime_ws import _strip_boundary_overlap

        prev = "完全不同的内容。"
        curr = "另一段也完全不同。"
        self.assertEqual(
            _strip_boundary_overlap(prev, curr, min_overlap=4, max_overlap=24),
            curr,
        )


if __name__ == "__main__":
    unittest.main()
