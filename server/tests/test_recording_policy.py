"""Exercise Flask, SQLite, scheduling and worker boundaries without starting any service."""
import base64
from datetime import timedelta
import io
import json
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from unittest.mock import Mock
from uuid import UUID

from flask_jwt_extended import create_access_token
import pytest
from sqlalchemy import text

from app import create_app, _ensure_legacy_columns, _recover_stale_meeting_jobs
from extensions import db
from models import Meeting, MeetingSummary, SpeakerProfile, TranscriptSegment, TranscriptSegmentHistory, User
from routes import meetings as api, realtime_ws
from services import task_runner as worker, volcengine as volc
from services.volcengine import transcribe as transcribe_recording
from services.task_runner import _finalize_audio_for_playback as convert_for_playback
from services.meeting_recovery import recover_stale_recordings
from utils.timezone import now_china


ROOT = "/api/meetings"
CLOUD = {"recognitionEngine": "volcengine", "cloudConsent": True}
AUDIO = b"RIFF" + bytes(8000)


@pytest.fixture
def session(monkeypatch, tmp_path):
    monkeypatch.setenv("VOLC_APP_ID", "app-test")
    monkeypatch.setenv("OFFLINE_ASR_USE_QWEN", "1")
    monkeypatch.setenv("REALTIME_REFINE_ENABLED", "0")
    monkeypatch.setattr(api, "upload_bytes", None)
    app = create_app("production")
    app.config.update(TESTING=True, UPLOAD_DIR=str(tmp_path))
    with app.app_context():
        db.session.add_all([User(username=name, password_hash="x") for name in ("owner", "other")])
        db.session.commit()
        headers = [{"Authorization": "Bearer " + create_access_token(identity=str(i))} for i in (1, 2)]
    client = app.test_client()
    def post(suffix="", payload=None, owner=0):
        return client.post(ROOT + suffix, headers=headers[owner], json=payload or {})
    def create(source="REALTIME", **extra):
        response = post("", {"title": "测试会议", "sourceType": source, **extra})
        assert response.status_code == 201, response.get_json()
        return "/" + response.json["id"]
    def upload(key, data=AUDIO, imported=False, owner=0):
        path = "/upload-audio" if imported else "/upload-realtime-audio"
        return client.post(ROOT + key + path, headers=headers[owner],
                           data={"file": (io.BytesIO(data), "会议.wav"), "durationSec": "10"})
    def detail(key):
        return client.get(ROOT + key + "/detail", headers=headers[0]).json
    def mock(target, name, value=None):
        fn = Mock(return_value=value)
        monkeypatch.setattr(target, name, fn)
        return fn
    rows = volc.asr_rows([
        {"text": "第一句话。", "start_time": 0, "end_time": 1500, "speaker_id": 0},
        {"text": "第二句话。", "start_time": 2000, "end_time": 3500, "speaker_id": "vp_x"},
    ], {"S1": ("vp_x", "陈同事")})
    ctx = SimpleNamespace(
        app=app, client=client, headers=headers, post=post, create=create, upload=upload, detail=detail,
        ready=mock(volc, "is_ready", True), cloud=mock(volc, "transcribe", {"rows": rows}),
        local=mock(worker, "call_offline_asr", {"rows": rows}), queue=mock(api, "enqueue_offline_processing"),
        summary=mock(api, "enqueue_summary_generation"), correction=mock(worker, "correct_transcript_rows", {}),
        playback=mock(worker, "_finalize_audio_for_playback"), later=mock(worker, "enqueue_summary_generation"),
        warmup=mock(worker, "_ensure_summary", {"status": "ok"}),
        summarize=mock(worker, "call_summary_provider", {"all": {"topic": "会议", "conclusions": ["已完成"]}}),
    )
    mock(api, "enqueue_realtime_refine")
    mock(api, "enqueue_playback_conversion")
    yield ctx
    with app.app_context():
        db.session.remove()
        db.drop_all()
    worker.finish_realtime_session(1)


def test_policy_legacy_defaults_and_disabled_socket(session, monkeypatch):
    s = session
    monkeypatch.setenv("RECOGNITION_ENGINE_DEFAULT", "volcengine")
    key = s.create()
    assert s.detail(key)["recognitionEngine"] == "local"
    assert s.detail(key)["realtimeTranscription"] is True
    monkeypatch.setenv("REALTIME_TRANSCRIPTION_ALLOWED", "0")
    options = s.client.get(ROOT + "/recognition-options", headers=s.headers[0]).json
    assert options == dict(realtimeAllowed=False, realtimeDefault=False, volcengineAvailable=True,
                           defaultEngine="volcengine")
    assert not s.detail(key)["realtimeTranscription"]
    assert s.client.post("/api/models/realtime/ensure", headers=s.headers[0]).status_code == 403
    assert s.post("", dict(title="x", sourceType="REALTIME", realtimeTranscription=True)).status_code == 400
    assert s.post("", dict(title="x", sourceType="REALTIME", realtimeTranscription="false")).status_code == 400
    with s.app.test_request_context("/?token=" + s.headers[0]["Authorization"].split()[1]):
        sock = Mock()
        s.app.view_functions["__flask_sock.ws_meeting_realtime"].__wrapped__(sock, key[1:])
        assert json.loads(sock.send.call_args.args[0])["code"] == "REALTIME_DISABLED"
        sock.receive.assert_not_called()


def test_capture_lease_is_separate_from_asr_and_recoverable(session):
    s = session
    key = s.create(realtimeTranscription=False)
    key2 = s.create()
    for _ in range(2):
        assert s.post(key + "/start-recording").json["meeting"]["status"] == "RECORDING"
    assert s.post(key + "/recording-heartbeat").status_code == 200
    assert s.post(key + "/recording-heartbeat", owner=1).status_code == 404
    assert s.post(key2 + "/start-recording").status_code == 409
    with s.app.app_context():
        assert not worker.has_active_realtime_session()
        assert not worker.realtime_session_conflict()
        assert worker.try_start_realtime_session(2)[0] is False
        db.session.get(Meeting, 1).recording_heartbeat = now_china() - timedelta(seconds=181)
        db.session.commit()
        assert recover_stale_recordings() == 1
        assert not worker.recording_conflict()
    assert s.detail(key)["status"] == "PAUSED"
    assert s.post(key2 + "/start-recording").status_code == 200
    assert s.upload(key).status_code == 201
    assert s.detail(key2)["status"] == "RECORDING"
    s.queue.assert_called_once()


def test_record_upload_out_of_order_focus_and_idempotence(session):
    s = session
    key = s.create(realtimeTranscription=False, taskType="TRANSCRIPT_ONLY")
    assert s.post(key + "/start-recording").status_code == 200
    assert s.post(key + "/focus-segments", {"segmentId": "focus", "startOffsetMs": 500}).status_code == 201
    assert s.upload(key, b"").status_code == 400
    assert s.upload(key, owner=1).status_code == 404
    assert s.post(key + "/end").status_code == 409
    assert s.post(key + "/generate-summary").status_code == 409
    s.queue.assert_not_called()
    assert s.upload(key).status_code == 201
    assert s.upload(key).json["duplicate"]
    assert s.upload(key, b"other").status_code == 409
    assert s.post(key + "/start-processing").status_code == 200
    for _ in range(2):
        assert s.post(key + "/end").json["meeting"]["status"] == "TRANSCRIBING"
    s.queue.assert_called_once_with(s.app, 1)
    s.summary.assert_not_called()
    assert s.post(key + "/start-recording").status_code == 409
    assert s.client.put(ROOT + key, headers=s.headers[0], json={"status": "FAILED"}).status_code == 400
    worker._run_offline_processing(s.app, 1)
    data = s.detail(key)
    assert data["status"] == "COMPLETED", data.get("errorMessage")
    assert data["focusSegments"][0]["endOffsetMs"] == 10000
    assert data["transcripts"][0]["isHighlight"]
    assert data["summaryStatus"] == "IDLE"
    assert s.local.call_args.kwargs["prefer_qwen"]
    s.later.assert_not_called()
    s.cloud.assert_not_called()


def test_downgrade_snapshot_and_late_socket_shutdown(session):
    s = session
    key = s.create()
    with s.app.app_context():
        assert worker.try_start_realtime_session(1)[0]
        meeting = db.session.get(Meeting, 1)
        meeting.status = "TRANSCRIBING"
        db.session.add(TranscriptSegment(meeting_id=1, content="半句", start_ms=0, end_ms=1000))
        db.session.commit()
    assert s.post(key + "/start-recording").status_code == 200
    assert not worker.has_active_realtime_session()
    with s.app.app_context():
        realtime_ws._finish_stream_if_live(1, "PAUSED")
    assert s.detail(key)["status"] == "RECORDING"
    assert s.upload(key).status_code == 201
    with s.app.app_context():
        realtime_ws._finish_stream_if_live(1, "FAILED")
    assert s.detail(key)["status"] == "TRANSCRIBING"
    worker._run_offline_processing(s.app, 1)
    assert s.detail(key)["transcriptCount"] == 2
    with s.app.app_context():
        snapshot = TranscriptSegmentHistory.query.one()
        assert json.loads(snapshot.payload_json)[0]["content"] == "半句"


@pytest.mark.parametrize("only", [True, False])
def test_live_complete_no_extra_asr_when_refinement_off(session, only):
    s = session
    key = s.create(taskType="TRANSCRIPT_ONLY" if only else "REALTIME_SUMMARY")
    with s.app.app_context():
        db.session.add(TranscriptSegment(meeting_id=1, content="已经识别", start_ms=0, end_ms=500))
        db.session.commit()
    assert s.upload(key).status_code == 201
    for _ in range(2):
        assert s.post(key + "/end").json["meeting"]["status"] == "COMPLETED"
    assert s.summary.call_count == (0 if only else 1)
    s.queue.assert_not_called()


@pytest.mark.parametrize("extra", [
    {"recognitionEngine": "volcengine"}, {"recognitionEngine": "volcengine", "cloudConsent": "true"},
    {"recognitionEngine": "other"}, {**CLOUD, "realtimeTranscription": True},
])
def test_no_implicit_consent(session, extra):
    assert session.post("", {"title": "会议", "sourceType": "REALTIME", **extra}).status_code == 400
    session.cloud.assert_not_called()


@pytest.mark.parametrize("imported", [False, True])
def test_volc_end_to_end_and_summary_stays_local(session, imported):
    s = session
    key = s.create("UPLOAD" if imported else "REALTIME", **CLOUD, audioUrl="/uploads/meetings/5/other.wav")
    assert s.detail(key)["audioUrl"] is None
    assert not s.detail(key)["realtimeTranscription"]
    assert s.client.get(ROOT + key, headers=s.headers[1]).status_code == 404
    assert not s.client.get(ROOT, headers=s.headers[1]).json["items"]
    assert s.client.put(ROOT + key, headers=s.headers[0], json={"recognitionEngine": "local"}).status_code == 400
    assert s.upload(key, imported=imported).status_code == 201
    if imported:
        assert s.upload(key, imported=True).status_code == 409
        assert s.post(key + "/start-processing").status_code == 200
    s.queue.assert_called_once()
    worker._run_offline_processing(s.app, 1)
    data = s.detail(key)
    assert data["status"] == "COMPLETED", data["errorMessage"]
    assert data["speakerNames"] == ["甲", "陈同事"]
    s.local.assert_not_called()
    s.correction.assert_called_once()
    s.later.assert_called_once()
    s.cloud.assert_called_once()
    assert Path(s.cloud.call_args.args[0]).read_bytes() == AUDIO
    assert s.cloud.call_args.kwargs["user_id"] == 1
    url = data["audioUrl"]
    assert "?play=" in url
    assert s.client.get(url.split("?")[0]).status_code == 404
    assert s.client.get(url, headers={"Range": "bytes=0-3"}).data == b"RIFF"
    worker._run_summary_generation(s.app, 1)
    assert s.detail(key)["summaryStatus"] == "COMPLETED"
    s.summarize.assert_called_once()
    with s.app.app_context():
        assert MeetingSummary.query.filter_by(mode="all").one().topic == "会议"


def test_cloud_timeout_restart_and_retry_keep_original_job(session):
    s = session
    key = s.create(**CLOUD)
    s.upload(key)
    s.cloud.side_effect = volc.VolcError("查询超时", retryable=True)
    worker._run_offline_processing(s.app, 1)
    original = s.cloud.call_args.kwargs["request_id"]
    assert UUID(original)
    assert not s.cloud.call_args.kwargs["resume"]
    assert s.post(key + "/end").json["meeting"]["status"] == "FAILED"
    assert s.client.get(s.detail(key)["audioUrl"]).data == AUDIO
    assert s.post(key + "/start-processing").status_code == 200
    with s.app.app_context():
        _recover_stale_meeting_jobs(db)
        assert db.session.get(Meeting, 1).cloud_request_id == original
    assert s.detail(key)["status"] == "FAILED"
    s.cloud.side_effect = None
    assert s.post(key + "/start-processing").status_code == 200
    worker._run_offline_processing(s.app, 1)
    assert s.cloud.call_args.kwargs == dict(user_id=1, request_id=original, resume=True)
    assert s.detail(key)["status"] == "COMPLETED"
    s.local.assert_not_called()


@pytest.mark.parametrize("reason", ["disabled", "changed", "foreign_path"])
def test_authorization_rechecked_before_worker(session, monkeypatch, reason):
    s = session
    key = s.create(**CLOUD)
    s.upload(key)
    if reason == "disabled":
        s.ready.return_value = False
    elif reason == "changed":
        monkeypatch.setenv("VOLC_APP_ID", "different")
    else:
        with s.app.app_context():
            db.session.get(Meeting, 1).audio_url = "/uploads/meetings/2/other.wav"
            db.session.commit()
    worker._run_offline_processing(s.app, 1)
    assert s.detail(key)["status"] == "FAILED"
    s.cloud.assert_not_called()
    s.local.assert_not_called()
    s.later.assert_not_called()


def test_cloud_voiceprint_scope_rename_revoke(session, monkeypatch):
    s = session
    register = Mock(return_value="remote-id")
    remove = Mock(side_effect=volc.VolcError("删除未确认"))
    monkeypatch.setattr(volc, "register_sample", register)
    monkeypatch.setattr(volc, "remove_sample", remove)
    payload = {"name": "小林", "audio_base64": base64.b64encode(AUDIO).decode(), **CLOUD}
    assert s.post("/speakers/register", {**payload, "cloudConsent": False}).status_code == 400
    with s.app.app_context():
        db.session.add(SpeakerProfile(user_id=1, name="小林", embedding_json="[1]"))
        db.session.commit()
    result = s.post("/speakers/register", payload)
    assert result.status_code == 201
    assert result.json["recognitionEngine"] == "volcengine"
    assert "remote-id" not in result.text
    assert register.call_args.args[1].startswith("vp_")
    path = ROOT + "/speakers/" + str(result.json["id"])
    assert s.client.patch(path, json={"name": "林工"}, headers=s.headers[0]).status_code == 200
    assert s.client.delete(path, headers=s.headers[1]).status_code == 404
    assert s.client.delete(path, headers=s.headers[0]).status_code == 502
    with s.app.app_context():
        assert volc._registered_profiles(1)["remote-id"][1] == "林工"
        assert not volc._registered_profiles(2)
    remove.side_effect = None
    assert s.client.delete(path, headers=s.headers[0]).status_code == 200
    remove.assert_called_with("remote-id")
    assert len(s.client.get(ROOT + "/speakers", headers=s.headers[0]).json) == 1


def test_existing_sqlite_upgrade_is_repeatable(session):
    s = session
    key = s.create()
    with s.app.app_context():
        db.session.add(SpeakerProfile(user_id=1, name="原有档案", embedding_json="[1]"))
        db.session.add(TranscriptSegment(meeting_id=1, content="旧逐字稿", source="funasr_final"))
        db.session.commit()
        with db.engine.begin() as conn:
            for table, columns in {
                "meetings": ("realtime_transcription", "recognition_engine", "cloud_app_id",
                             "cloud_request_id", "recording_digest", "recording_heartbeat"),
                "speaker_profiles": ("cloud_app_id", "cloud_speak_id", "cloud_alias"),
            }.items():
                for col in columns:
                    conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {col}"))
        _ensure_legacy_columns(db)
        _ensure_legacy_columns(db)
        assert SpeakerProfile.query.one().embedding == [1]
    data = s.detail(key)
    assert data["realtimeTranscription"] and data["recognitionEngine"] == "local"
    assert data["transcripts"][0]["source"] == "funasr_final"


def test_empty_transcript_is_safe_and_summary_retry_only_retries_text(session):
    s = session
    key = s.create(**CLOUD)
    assert s.upload(key).status_code == 201
    worker._run_offline_processing(s.app, 1)
    s.warmup.return_value = {"status": "error", "error": "显存不足"}
    worker._run_summary_generation(s.app, 1)
    assert s.detail(key)["summaryStatus"] == "FAILED"
    s.post(key + "/start-processing")
    s.summary.assert_called_once()
    s.queue.assert_called_once()
    s.cloud.assert_called_once()
    s.warmup.reset_mock()
    with s.app.app_context():
        TranscriptSegment.query.delete()
        db.session.commit()
    worker._run_summary_generation(s.app, 1)
    s.warmup.assert_not_called()
    s.summarize.assert_not_called()
    assert s.detail(key)["errorCode"] == "NO_TRANSCRIPT"


def test_local_unavailable_after_recording_does_not_delete_original(session):
    s = session
    key = s.create(realtimeTranscription=False)
    s.post(key + "/start-recording")
    s.upload(key)
    s.local.side_effect = RuntimeError("暂时无法连接语音服务")
    worker._run_offline_processing(s.app, 1)
    data = s.detail(key)
    assert data["status"] == "FAILED"
    assert s.client.get(data["audioUrl"]).data == AUDIO
    s.cloud.assert_not_called()
    s.later.assert_not_called()


def test_live_socket_failed_on_start_can_continue_recording(session, monkeypatch):
    s = session
    key = s.create()
    engine = Mock()
    engine.return_value.start.return_value = False
    monkeypatch.setattr(realtime_ws, "FunASRStreamingSession", engine)
    with s.app.test_request_context("/?token=" + s.headers[0]["Authorization"].split()[1]):
        sock = Mock()
        s.app.view_functions["__flask_sock.ws_meeting_realtime"].__wrapped__(sock, key[1:])
        assert json.loads(sock.send.call_args.args[0])["type"] == "error"
    assert not worker.has_active_realtime_session()
    assert s.post(key + "/start-recording").status_code == 200
    assert s.upload(key).status_code == 201
    s.queue.assert_called_once()


def test_live_upgrade_preserves_source_even_when_table_is_rebuilt(session):
    from app import _sqlite_rebuild_transcript_segments_with_autoincrement
    s = session
    key = s.create()
    with s.app.app_context():
        db.session.add(TranscriptSegment(meeting_id=1, content="保留来源", source="funasr_final"))
        db.session.commit()
        _sqlite_rebuild_transcript_segments_with_autoincrement(db.engine)
    assert s.detail(key)["transcripts"][0]["source"] == "funasr_final"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not present")
def test_real_wav_to_signed_handoff_and_replay_after_mock_asr(session, monkeypatch, tmp_path):
    """Exercise both real MP3 conversions and the HTTP download route in process."""
    s = session
    s.app.config["UPLOAD_DIR"] = str(tmp_path / "uploads")
    for name, value in {
        "VOLC_ASR_ENABLED": "1", "VOLC_VOICE_API_KEY": "test-key", "VOLC_AUDIO_DELIVERY": "relay",
        "MEETING_RELAY_BASE_URL": "https://relay.example", "MEETING_RELAY_DIR": str(tmp_path / "relay"),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(volc, "transcribe", transcribe_recording)
    monkeypatch.setattr(worker, "_finalize_audio_for_playback", convert_for_playback)
    calls, temporary = [], []

    def handle_http(method, url, *, headers, body, **kwargs):
        calls.append((url.rsplit("/", 1)[1], headers["X-Api-Request-Id"]))
        if url.endswith("/submit"):
            path = urlsplit(json.loads(body)["audio"]["url"]).path
            temporary.append(path)
            assert s.client.get(path).data.startswith(b"ID3")
            result = {}
        else:
            result = {"result": {"utterances": [
                {"text": "已确认。", "start_time": 0, "end_time": 980, "speaker_id": 0},
            ]}}
        return SimpleNamespace(status=200, headers={"X-Api-Status-Code": "20000000"},
                               data=json.dumps(result).encode())

    monkeypatch.setattr(volc._HTTP, "request", handle_http)
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(32000))
    key = s.create(**CLOUD)
    s.post(key + "/start-recording")
    assert not calls
    assert s.upload(key, data.getvalue()).status_code == 201
    assert not calls
    worker._run_offline_processing(s.app, 1)
    detail = s.detail(key)
    assert detail["status"] == "COMPLETED", detail.get("errorMessage")
    assert [action for action, _ in calls] == ["submit", "query"]
    assert calls[0][1] == calls[1][1]
    assert s.client.get(temporary[0]).status_code == 404
    assert not list((tmp_path / "relay").iterdir())
    assert ".mp3?play=" in detail["audioUrl"]
    assert s.client.get(detail["audioUrl"]).data.startswith(b"ID3")
    assert s.upload(key, data.getvalue()).json["duplicate"]
    s.queue.assert_called_once()


def test_upload_while_live_socket_still_draining_cannot_finalize_partial_text(session):
    s = session
    key = s.create(taskType="TRANSCRIPT_ONLY")
    with s.app.app_context():
        db.session.get(Meeting, 1).status = "TRANSCRIBING"
        db.session.add(TranscriptSegment(meeting_id=1, content="未说完", start_ms=0, end_ms=500))
        db.session.commit()
    assert s.upload(key).json["offlineTriggered"]
    s.queue.assert_called_once()
    s.summary.assert_not_called()
