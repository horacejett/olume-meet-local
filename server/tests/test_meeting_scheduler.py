import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))


class MeetingSchedulerTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret")
        os.environ["SQLITE_DB_PATH"] = ":memory:"
        from app import create_app
        from extensions import db
        from services import task_runner

        self._db = db
        self._task_runner = task_runner
        self._app = create_app()
        self._ctx = self._app.app_context()
        self._ctx.push()
        self._reset_scheduler()

    def tearDown(self):
        try:
            self._reset_scheduler()
            self._db.session.remove()
            self._db.drop_all()
        finally:
            self._ctx.pop()

    def _reset_scheduler(self):
        tr = self._task_runner
        with tr._SCHEDULER_CONDITION:
            tr._ACTIVE_REALTIME_MEETING_ID = None
            tr._ACTIVE_OFFLINE_TASK = None
            tr._OFFLINE_QUEUE.clear()
            tr._OFFLINE_QUEUE_KEYS.clear()
            tr._SCHEDULER_CONDITION.notify_all()

    def test_realtime_slot_rejects_second_active_session(self):
        tr = self._task_runner

        ok, _ = tr.try_start_realtime_session(1, user_id=1)
        self.assertTrue(ok)

        ok, conflict = tr.try_start_realtime_session(2, user_id=1)
        self.assertFalse(ok)
        self.assertEqual(conflict["code"], tr.MEETING_IN_PROGRESS_ERROR_CODE)

        tr.finish_realtime_session(1)
        ok, _ = tr.try_start_realtime_session(2, user_id=1)
        self.assertTrue(ok)

    def test_db_active_realtime_blocks_new_session_after_restart(self):
        from models.meeting import Meeting
        from utils.timezone import now_china

        tr = self._task_runner
        self._db.session.add(
            Meeting(
                title="正在进行的实时会议",
                status="TRANSCRIBING",
                source_type="REALTIME",
                started_at=now_china(),
            )
        )
        self._db.session.commit()

        conflict = tr.realtime_session_conflict()
        self.assertIsNotNone(conflict)
        self.assertEqual(conflict["code"], tr.MEETING_IN_PROGRESS_ERROR_CODE)

        ok, _ = tr.try_start_realtime_session(99, user_id=1)
        self.assertFalse(ok)

    def test_unfinished_realtime_does_not_block_new_realtime_creation(self):
        from models.meeting import Meeting

        tr = self._task_runner
        self._db.session.add(
            Meeting(
                title="已创建但未完成的实时会议",
                status="CREATED",
                source_type="REALTIME",
            )
        )
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())

    def test_queued_realtime_does_not_block_new_realtime_creation(self):
        from models.meeting import Meeting

        tr = self._task_runner
        self._db.session.add(
            Meeting(
                title="排队中的实时会议",
                status="QUEUED",
                source_type="REALTIME",
            )
        )
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())

    def test_stale_memory_slot_is_released_when_meeting_is_not_live(self):
        from models.meeting import Meeting

        tr = self._task_runner
        meeting = Meeting(
            title="已排队但仍占内存槽位",
            status="QUEUED",
            source_type="REALTIME",
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        ok, _ = tr.try_start_realtime_session(meeting.id, user_id=1)
        self.assertTrue(ok)
        meeting.status = "QUEUED"
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())
        ok, _ = tr.try_start_realtime_session(meeting.id + 1, user_id=1)
        self.assertTrue(ok)

    def test_startup_marks_queued_meetings_failed_immediately(self):
        from app import _recover_stale_meeting_jobs
        from models.meeting import Meeting
        from services.meeting_recovery import QUEUE_ORPHANED_CODE
        from utils.timezone import now_china

        meeting = Meeting(
            title="重启后遗留的排队会议",
            status="QUEUED",
            source_type="REALTIME",
            started_at=now_china(),
            updated_at=now_china(),
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        _recover_stale_meeting_jobs(self._db)

        refreshed = self._db.session.get(Meeting, meeting.id)
        self.assertEqual(refreshed.status, "FAILED")
        self.assertEqual(refreshed.error_code, QUEUE_ORPHANED_CODE)
        self.assertIsNone(self._task_runner.realtime_creation_conflict())

    def test_wait_realtime_idle_times_out_instead_of_blocking(self):
        import time
        from models.meeting import Meeting
        from utils.timezone import now_china

        tr = self._task_runner
        meeting = Meeting(
            title="正在进行的实时会议",
            status="TRANSCRIBING",
            source_type="REALTIME",
            started_at=now_china(),
        )
        self._db.session.add(meeting)
        self._db.session.commit()
        ok, _ = tr.try_start_realtime_session(meeting.id, user_id=1)
        self.assertTrue(ok)

        started = time.monotonic()
        with mock.patch.dict(os.environ, {"OFFLINE_WAIT_REALTIME_IDLE_SEC": "0.2"}, clear=False):
            tr._wait_until_realtime_idle(self._app, meeting_id=meeting.id + 1)
        self.assertLess(time.monotonic() - started, 2.0)

    def test_classify_unavailable_and_timeout_errors(self):
        tr = self._task_runner
        self.assertEqual(
            tr._classify_process_error(RuntimeError("离线 ASR 服务不可用")),
            "ASR_UNAVAILABLE",
        )
        self.assertEqual(
            tr._classify_process_error(RuntimeError("离线ASR服务返回 503: 服务不可用")),
            "ASR_UNAVAILABLE",
        )
        self.assertEqual(
            tr._classify_process_error(TimeoutError("timed out")),
            "PROCESS_TIMEOUT",
        )

    def test_completed_realtime_does_not_block_new_realtime_creation(self):
        from models.meeting import Meeting

        tr = self._task_runner
        self._db.session.add(
            Meeting(
                title="已完成的实时会议",
                status="COMPLETED",
                source_type="REALTIME",
            )
        )
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())

    def test_ended_paused_realtime_does_not_block_new_realtime_creation(self):
        from models.meeting import Meeting
        from utils.timezone import now_china

        tr = self._task_runner
        self._db.session.add(
            Meeting(
                title="已结束但历史状态为暂停",
                status="PAUSED",
                source_type="REALTIME",
                ended_at=now_china(),
            )
        )
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())

    def test_stale_paused_realtime_does_not_block_new_realtime_creation(self):
        from datetime import timedelta
        from models.meeting import Meeting
        from utils.timezone import now_china

        tr = self._task_runner
        stale_time = now_china() - timedelta(hours=2)
        self._db.session.add(
            Meeting(
                title="长期无更新的暂停实时会议",
                status="PAUSED",
                source_type="REALTIME",
                started_at=stale_time,
                updated_at=stale_time,
            )
        )
        self._db.session.commit()

        self.assertIsNone(tr.realtime_creation_conflict())

    def test_archive_marks_empty_stale_paused_realtime_failed(self):
        from datetime import timedelta
        from app import _archive_ended_realtime_paused_meetings
        from models.meeting import Meeting
        from utils.timezone import now_china

        stale_time = now_china() - timedelta(hours=2)
        meeting = Meeting(
            title="无产物的过期实时会议",
            status="PAUSED",
            source_type="REALTIME",
            started_at=stale_time,
            updated_at=stale_time,
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        _archive_ended_realtime_paused_meetings(self._db)

        refreshed = self._db.session.get(Meeting, meeting.id)
        self.assertEqual(refreshed.status, "FAILED")
        self.assertEqual(refreshed.error_code, "REALTIME_STALE_EMPTY")
        self.assertIsNone(self._task_runner.realtime_creation_conflict())

    def test_archive_marks_stale_paused_realtime_with_transcripts_completed(self):
        from datetime import timedelta
        from app import _archive_ended_realtime_paused_meetings
        from models.meeting import Meeting
        from utils.timezone import now_china

        stale_time = now_china() - timedelta(hours=2)
        meeting = Meeting(
            title="有转录的过期实时会议",
            status="PAUSED",
            source_type="REALTIME",
            started_at=stale_time,
            updated_at=stale_time,
            transcript_count=1,
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        _archive_ended_realtime_paused_meetings(self._db)

        refreshed = self._db.session.get(Meeting, meeting.id)
        self.assertEqual(refreshed.status, "COMPLETED")
        self.assertIsNone(refreshed.error_code)

    def test_startup_marks_stale_empty_upload_created_failed(self):
        from datetime import timedelta
        from app import _recover_stale_meeting_jobs
        from models.meeting import Meeting
        from utils.timezone import now_china

        stale_time = now_china() - timedelta(hours=2)
        meeting = Meeting(
            title="长期未上传音频的上传会议",
            status="CREATED",
            source_type="UPLOAD",
            started_at=stale_time,
            updated_at=stale_time,
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        _recover_stale_meeting_jobs(self._db)

        refreshed = self._db.session.get(Meeting, meeting.id)
        self.assertEqual(refreshed.status, "FAILED")
        self.assertEqual(refreshed.error_code, "AUDIO_UPLOAD_INCOMPLETE")
        self.assertEqual(refreshed.error_message, "音频未完整上传")

    def test_recover_incomplete_upload_respects_grace_and_skips_realtime(self):
        from datetime import timedelta
        from models.meeting import Meeting
        from services.meeting_recovery import recover_incomplete_upload_meetings
        from utils.timezone import now_china

        fresh = Meeting(
            title="刚创建仍在上传",
            status="CREATED",
            source_type="UPLOAD",
            started_at=now_china(),
            updated_at=now_china(),
        )
        stale = Meeting(
            title="超时未上传",
            status="CREATED",
            source_type="UPLOAD",
            started_at=now_china() - timedelta(minutes=5),
            updated_at=now_china() - timedelta(minutes=5),
        )
        realtime = Meeting(
            title="实时会议刚创建",
            status="CREATED",
            source_type="REALTIME",
            started_at=now_china() - timedelta(minutes=5),
            updated_at=now_china() - timedelta(minutes=5),
        )
        self._db.session.add_all([fresh, stale, realtime])
        self._db.session.commit()

        marked = recover_incomplete_upload_meetings(grace_sec=120)
        self.assertEqual(marked, 1)
        self.assertEqual(self._db.session.get(Meeting, fresh.id).status, "CREATED")
        self.assertEqual(self._db.session.get(Meeting, stale.id).status, "FAILED")
        self.assertEqual(self._db.session.get(Meeting, stale.id).error_message, "音频未完整上传")
        self.assertEqual(self._db.session.get(Meeting, realtime.id).status, "CREATED")

    def test_startup_marks_stale_summary_generation_failed(self):
        from datetime import timedelta
        from app import _recover_stale_meeting_jobs
        from models.meeting import Meeting
        from utils.timezone import now_china

        stale_time = now_china() - timedelta(hours=2)
        meeting = Meeting(
            title="长期卡在总结生成中",
            status="COMPLETED",
            source_type="UPLOAD",
            processing_progress=100,
            summary_status="GENERATING",
            transcript_count=3,
            audio_duration_sec=60,
            started_at=stale_time,
            ended_at=stale_time,
            updated_at=stale_time,
        )
        self._db.session.add(meeting)
        self._db.session.commit()

        _recover_stale_meeting_jobs(self._db)

        refreshed = self._db.session.get(Meeting, meeting.id)
        self.assertEqual(refreshed.status, "COMPLETED")
        self.assertEqual(refreshed.summary_status, "FAILED")
        self.assertEqual(refreshed.error_code, "SUMMARY_STALE")

    def test_offline_queue_runs_fifo(self):
        tr = self._task_runner
        done = threading.Event()
        seen: list[int] = []

        def run_offline(_app, meeting_id):
            seen.append(meeting_id)
            if len(seen) == 2:
                done.set()

        with (
            mock.patch.object(tr, "_wait_until_realtime_idle", side_effect=lambda *args, **kwargs: None),
            mock.patch.object(tr, "_run_offline_processing", side_effect=run_offline),
        ):
            tr.enqueue_offline_processing(self._app, 101)
            tr.enqueue_offline_processing(self._app, 102)
            self.assertTrue(done.wait(timeout=2.0))

        self.assertEqual(seen, [101, 102])

    def test_summary_uses_same_heavy_task_queue(self):
        tr = self._task_runner
        done = threading.Event()
        seen: list[tuple[str, int]] = []

        def run_offline(_app, meeting_id):
            seen.append(("offline", meeting_id))

        def run_summary(_app, meeting_id):
            seen.append(("summary", meeting_id))
            if len(seen) == 2:
                done.set()

        with (
            mock.patch.object(tr, "_wait_until_realtime_idle", side_effect=lambda *args, **kwargs: None),
            mock.patch.object(tr, "_run_offline_processing", side_effect=run_offline),
            mock.patch.object(tr, "_run_summary_generation", side_effect=run_summary),
        ):
            tr.enqueue_offline_processing(self._app, 201)
            tr.enqueue_summary_generation(self._app, 201)
            self.assertTrue(done.wait(timeout=2.0))

        self.assertEqual(seen, [("offline", 201), ("summary", 201)])


if __name__ == "__main__":
    unittest.main()
