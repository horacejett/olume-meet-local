"""Pre-deployment regressions. Reuse the in-process SQLite and fake audio providers."""
from pathlib import Path
from unittest.mock import Mock

import pytest

from extensions import db
from models import Meeting
from services import focus_boundary, task_runner as worker
from tests.test_recording_policy import AUDIO, CLOUD, LIVE, ROOT, live, run_stream, session


@pytest.mark.parametrize("mode", ["file", "interrupted", "live"])
def test_cloud_focus_never_runs_local_speech_again(live, monkeypatch, mode):
    s = live
    key = s.create(**CLOUD) if mode == "file" else s.create(**LIVE, cloudFileFallback=True)
    assert s.post(key + "/focus-segments", {"segmentId": "pending", "startOffsetMs": 300}).status_code == 201
    if mode == "live":
        assert run_stream(s, key, [AUDIO, {"type": "end"}])[-1]["type"] == "session_closed"
    if mode == "interrupted":
        run_stream(s, key, [AUDIO])
        assert s.post(key + "/start-recording").status_code == 200
    assert s.upload(key).status_code == 201
    if mode != "live":
        worker._run_offline_processing(s.app, 1)
    extract = Mock(return_value=None)
    asr = Mock(return_value={"rows": []})
    monkeypatch.setattr(focus_boundary, "_extract_audio_window", extract)
    monkeypatch.setattr(focus_boundary, "call_offline_asr", asr)
    worker._run_summary_generation(s.app, 1)
    detail = s.detail(key)
    assert detail["summaryStatus"] == "COMPLETED"
    assert detail["focusSegments"][0]["boundaryStatus"] == "resolved"
    assert any(row["isHighlight"] for row in detail["transcripts"])
    if mode == "live":
        assert not detail["transcripts"][0]["isHighlight"]
        assert detail["focusSegments"][0]["startOffsetMs"] == 300
    else:
        assert detail["focusSegments"][0]["startOffsetMs"] == 0
    asr.assert_not_called()
    extract.assert_not_called()
    s.local.assert_not_called()
    assert s.cloud.call_count == int(mode != "live")


def test_local_focus_keeps_original_reconciliation(session, monkeypatch):
    s = session
    key = s.create(realtimeTranscription=False)
    assert s.post(key + "/focus-segments", {"segmentId": "local", "startOffsetMs": 300}).status_code == 201
    assert s.upload(key).status_code == 201
    worker._run_offline_processing(s.app, 1)
    monkeypatch.setattr(focus_boundary, "_extract_audio_window", lambda *args: None)
    monkeypatch.setattr(focus_boundary, "call_offline_asr", s.local)
    worker._run_summary_generation(s.app, 1)
    assert s.local.call_count == 2
    assert not s.local.call_args.kwargs["prefer_qwen"]


def test_folio_mapping_cannot_follow_a_reused_database_id(session):
    s = session
    key = s.create("UPLOAD")
    payload = dict(deviceId="device-a", fileName="meeting.mp3", fileSize=1245, fileIndex=3,
                   status="TRANSCRIBED", meetingId=key[1:])
    assert s.post("/folio/records", payload).status_code == 201
    assert s.client.delete(ROOT + key, headers=s.headers[0]).status_code == 200
    # A new SQLite table can recycle the integer key of its last deleted row.
    with s.app.app_context():
        db.session.add(Meeting(id=1, user_id=2, title="另一场会议", recognition_engine="volcengine"))
        db.session.commit()
    records = s.client.get(ROOT + "/folio/records?deviceId=device-a", headers=s.headers[0]).json
    assert all(not r["meetingId"] and not r["meetingTitle"] for r in records)


@pytest.mark.parametrize("kind", ["offline", "summary", "playback", "refine"])
def test_cannot_delete_a_meeting_still_owned_by_queue(session, monkeypatch, kind):
    s = session
    key = s.create("UPLOAD")
    monkeypatch.setattr(worker, "_OFFLINE_QUEUE_KEYS", {(kind, 1)})
    assert s.client.delete(ROOT + key, headers=s.headers[0]).status_code == 409
    monkeypatch.setattr(worker, "_OFFLINE_QUEUE_KEYS", set())
    monkeypatch.setattr(worker, "_ACTIVE_OFFLINE_TASK", (kind, 1))
    assert s.client.delete(ROOT + key, headers=s.headers[0]).status_code == 409
    monkeypatch.setattr(worker, "_ACTIVE_OFFLINE_TASK", (kind, 2))
    assert s.client.delete(ROOT + key, headers=s.headers[0]).status_code == 200


def test_playback_error_does_not_trigger_paid_asr_retry(live):
    s = live
    key = s.create(**LIVE, cloudFileFallback=True, taskType="TRANSCRIPT_ONLY")
    assert run_stream(s, key, [AUDIO, {"type": "end"}])[-1]["type"] == "session_closed"
    assert s.upload(key).status_code == 201
    worker._fail_serial_task(s.app, "playback", 1, RuntimeError("playback conversion failed"))
    assert s.detail(key)["status"] == "COMPLETED"
    assert s.post(key + "/start-processing").status_code == 200
    s.queue.assert_not_called()


def test_focus_resolves_to_zero_and_keeps_raw_boundary(session):
    from models.focus_segment import FocusSegment
    focus = FocusSegment(meeting_id=1, segment_code="start", start_offset_ms=0,
                         end_offset_ms=800, raw_start_offset_ms=200, raw_end_offset_ms=700)
    assert focus.to_dict()["startOffsetMs"] == 0
    assert focus.to_dict()["rawStartOffsetMs"] == 200
    focus.raw_start_offset_ms, focus.start_offset_ms = 0, 100
    assert focus.to_dict()["rawStartOffsetMs"] == 0


def test_local_profile_samples_are_private(session):
    s = session
    path = Path(s.app.config["UPLOAD_DIR"]) / "voiceprints" / "1" / "1.wav"
    path.parent.mkdir(parents=True)
    path.write_bytes(AUDIO)
    assert s.client.get("/uploads/voiceprints/1/1.wav").status_code == 404


@pytest.mark.parametrize("endpoint", ["start-recording", "recording-heartbeat", "resume", "end"])
def test_stale_recording_request_cannot_mutate_new_meeting(session, endpoint):
    s = session
    key = s.create(realtimeTranscription=False)
    rid = s.detail(key)["recordingId"]
    assert s.post(key + "/start-recording", {"recordingId": rid}).status_code == 200
    rejected = s.post(key + "/" + endpoint, {"recordingId": "previous-meeting", "elapsedMs": 1000})
    assert rejected.status_code == 409
    current = s.detail(key)
    assert current["status"] == "RECORDING" and current["errorCode"] is None
    assert current["resumeOffsetMs"] is None


def test_stale_realtime_connection_rejected_before_asr(live):
    s = live
    key = s.create(**LIVE)
    token = s.headers[0]["Authorization"].split()[1]
    sock = Mock()
    sock.receive.side_effect = AssertionError("must not start capture")
    with s.app.test_request_context("/?token=" + token + "&recordingId=previous-meeting"):
        s.app.view_functions["__flask_sock.ws_meeting_realtime"].__wrapped__(sock, key[1:])
    s.connect.assert_not_called()
    sock.receive.assert_not_called()
    assert s.detail(key)["status"] == "CREATED" and not worker.has_active_realtime_session()


def test_stream_boot_failure_releases_capture_and_allows_resume(live, monkeypatch):
    from routes import realtime_ws
    s = live
    key = s.create(**LIVE)
    with monkeypatch.context() as scoped:
        scoped.setattr(realtime_ws, "_initial_speaker_registry", Mock(side_effect=RuntimeError("private-value")))
        events = run_stream(s, key)
        assert events[-1]["type"] == "error" and "private-value" not in str(events)
        assert s.detail(key)["status"] == "FAILED"
    assert s.post(key + "/resume", {"elapsedMs": 1500}).status_code == 200
    assert run_stream(s, key, [AUDIO, {"type": "end"}])[-1]["type"] == "session_closed"


def test_cloud_stream_independent_of_local_chunk_config(live, monkeypatch):
    s = live
    key = s.create(**LIVE)
    monkeypatch.setenv("REALTIME_ASR_INTERVAL_CHUNKS", "")
    monkeypatch.setenv("REALTIME_ASR_MIN_SUBMIT_INTERVAL_MS", "n/a")
    monkeypatch.setenv("REALTIME_ENRICH_INTERVAL_CHUNKS", "n/a")
    assert run_stream(s, key, [AUDIO, {"type": "end"}])[-1]["type"] == "session_closed"


def test_teardown_does_not_allow_old_socket_to_claim_a_new_session(live):
    s = live
    key = s.create(**LIVE)
    responses = []

    def while_closing():
        with s.app.app_context():
            # A downgrade releases the speech slot before the old WS has drained.
            responses.append(s.post(key + "/start-recording").status_code)
            responses.append(s.post(key + "/resume", {"elapsedMs": 750}).status_code)

    s.stream.close.side_effect = while_closing
    run_stream(s, key, [AUDIO])
    assert responses == [200, 409]
    assert s.post(key + "/resume", {"elapsedMs": 750}).status_code == 200
    assert s.detail(key)["status"] == "RECORDING"


@pytest.mark.parametrize("kind,endpoint", [
    ("offline", "start-processing"),
    ("summary", "start-processing"),
    ("summary", "generate-summary"),
    ("refine", "refine"),
])
def test_retry_during_worker_teardown_does_not_leave_phantom_jobs(session, monkeypatch, kind, endpoint):
    s = session
    key = s.create(realtimeTranscription=False)
    assert s.upload(key).status_code == 201
    worker._run_offline_processing(s.app, 1)
    with s.app.app_context():
        m = db.session.get(Meeting, 1)
        m.status = "FAILED" if kind == "offline" else "COMPLETED"
        m.summary_status = "FAILED" if kind == "summary" else "IDLE"
        m.refine_status = "FAILED" if kind == "refine" else "IDLE"
        db.session.commit()
    before = s.detail(key)
    monkeypatch.setattr(worker, "_ACTIVE_OFFLINE_TASK", (kind, 1))
    assert s.post(key + "/" + endpoint).status_code == 409
    after = s.detail(key)
    for field in ("status", "summaryStatus", "refineStatus"):
        assert after[field] == before[field]
    monkeypatch.setattr(worker, "_ACTIVE_OFFLINE_TASK", None)
    assert s.post(key + "/" + endpoint).status_code == 200


def test_resume_without_cached_audio_cannot_displace_a_live_capture(session):
    from datetime import timedelta
    from utils.timezone import now_china
    s = session
    key = s.create(realtimeTranscription=False)
    assert s.post(key + "/start-recording").status_code == 200
    assert s.post(key + "/focus-segments", {"segmentId": "still-open", "startOffsetMs": 500}).status_code == 201
    assert s.post(key + "/resume", {"elapsedMs": 0}).status_code == 409
    assert s.detail(key)["focusSegments"][0]["endOffsetMs"] is None
    with s.app.app_context():
        db.session.get(Meeting, 1).recording_heartbeat = now_china() - timedelta(seconds=181)
        db.session.commit()
    assert s.post(key + "/resume", {"elapsedMs": 0}).status_code == 200


def test_summary_retry_only_releases_the_lock_it_acquired(session, monkeypatch):
    s = session
    key = s.create(realtimeTranscription=False)
    assert s.upload(key).status_code == 201
    worker._run_offline_processing(s.app, 1)
    lock = Mock()
    lock.acquire.return_value = True
    monkeypatch.setattr(worker, "_meeting_lock", lambda _: lock)
    monkeypatch.setattr(worker.time, "sleep", lambda _: None)
    s.summarize.side_effect = [TimeoutError("timed out"), s.summarize.return_value]
    worker._run_summary_generation(s.app, 1)
    assert s.detail(key)["summaryStatus"] == "COMPLETED"
    assert lock.release.call_count == lock.acquire.call_count == 2


def test_unsaved_new_recording_never_uses_orphan_audio_from_reused_id(session):
    s = session
    key = s.create(realtimeTranscription=False)
    orphan = Path(s.app.config["UPLOAD_DIR"]) / "meetings/1/realtime/old.wav"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(AUDIO)
    with s.app.app_context():
        meeting = db.session.get(Meeting, 1)
        meeting.audio_file_name = "new.wav"
        db.session.commit()
        assert worker._resolve_audio_source(meeting) is None
    assert s.post(key + "/refine").status_code == 400


@pytest.mark.parametrize("interrupted", [False, True])
def test_live_fallback_grant_expires_after_success(live, interrupted):
    from routes import meetings
    from services.recognition import authorized_audio
    s = live
    key = s.create(**LIVE, cloudFileFallback=True, taskType="TRANSCRIPT_ONLY")
    if interrupted:
        run_stream(s, key, [AUDIO])
    else:
        assert run_stream(s, key, [AUDIO, {"type": "end"}])[-1]["type"] == "session_closed"
    assert s.upload(key).status_code == 201
    if interrupted:
        worker._run_offline_processing(s.app, 1)
    assert s.detail(key)["status"] == "COMPLETED"
    assert s.post(key + "/start-processing").status_code == 200
    assert s.post(key + "/refine").status_code == 409
    meetings.enqueue_realtime_refine.assert_not_called()
    assert s.cloud.call_count == int(interrupted)
    with s.app.app_context(), pytest.raises(RuntimeError):
        authorized_audio(db.session.get(Meeting, 1))


def test_file_only_recognition_still_allows_explicit_refine(session):
    s = session
    key = s.create(**CLOUD, taskType="TRANSCRIPT_ONLY")
    assert s.upload(key).status_code == 201
    worker._run_offline_processing(s.app, 1)
    assert s.detail(key)["status"] == "COMPLETED"
    assert s.post(key + "/refine").status_code == 200


def test_worker_cannot_drop_slot_between_ws_reservation_and_commit(session):
    from concurrent.futures import ThreadPoolExecutor
    s = session
    s.create()
    with ThreadPoolExecutor(max_workers=1) as pool, s.app.app_context(), worker.CAPTURE_LOCK:
        assert worker.try_start_realtime_session(1)[0]
        # In production the WS holds CAPTURE_LOCK until TRANSCRIBING is committed.
        # Meanwhile the queue worker still sees CREATED in its own DB session.
        def check_slot():
            with s.app.app_context():
                worker._release_stale_realtime_slot()
                return worker.has_active_realtime_session()

        assert pool.submit(check_slot).result(timeout=3)
        db.session.get(Meeting, 1).status = "TRANSCRIBING"
        db.session.commit()
    with s.app.app_context():
        assert worker.realtime_session_conflict()
