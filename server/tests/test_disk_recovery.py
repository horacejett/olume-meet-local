"""Restart the Flask application in fresh interpreters without binding any ports."""
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from unittest.mock import patch


def test_restart_and_concurrent_recording_retries(tmp_path):
    # Unlike the other Flask fixtures, deliberately keep a file DB across three
    # processes. No model, provider, queue thread or HTTP listener is started.
    env = dict(os.environ, SQLITE_DB_PATH=str(tmp_path / "test.db"),
               UPLOAD_DIR=str(tmp_path / "uploads"), REALTIME_TRANSCRIPTION_ALLOWED="0")
    for phase in ("interrupted", "upload", "verify"):
        subprocess.run(
            [sys.executable, "-B", "-c",
             "from tests.test_disk_recovery import _run_phase; _run_phase()"],
            cwd=Path(__file__).resolve().parents[1], env=dict(env, TEST_PHASE=phase),
            check=True, timeout=30,
        )


def _run_phase():
    import config
    config.DevelopmentConfig.SQLALCHEMY_ECHO = False
    assert config.Config.SQLALCHEMY_DATABASE_URI == "sqlite:///" + os.environ["SQLITE_DB_PATH"]
    from app import app
    from extensions import db
    from flask_jwt_extended import create_access_token
    from models import AudioFile, Meeting, User
    from routes import meetings
    from utils.timezone import now_china

    app.config.update(TESTING=True)
    phase = os.environ["TEST_PHASE"]
    rid = "4118f62b-753a-4173-9d05-4f67bfc24687"
    with app.app_context():
        if phase == "interrupted":
            db.session.add(User(username="test", password_hash="unused"))
            db.session.flush()
            db.session.add(Meeting(user_id=1, title="断线", source_type="REALTIME", status="TRANSCRIBING",
                                   recognition_engine="local", realtime_transcription=True,
                                   started_at=now_china(), recording_id=rid))
            db.session.commit()
            return
        m = db.session.get(Meeting, 1)
        assert m.recording_id == rid
        headers = {"Authorization": "Bearer " + create_access_token(identity="1")}
        if phase == "verify":
            # Simulate losing the in-memory queue during restart after upload.
            assert m.status == "FAILED" and m.recording_digest and m.ended_at
            assert AudioFile.query.count() == 1
            assert m.resume_offset_ms == 1800
        else:
            assert m.status == "INTERRUPTED" and not m.ended_at

    path = "/api/meetings/m_1/"
    client = app.test_client()
    with patch.object(meetings, "enqueue_offline_processing") as enqueue:
        if phase == "verify":
            assert client.post(path + "resume", headers=headers, json={"recordingId": rid}).status_code == 409
            for _ in range(2):
                assert client.post(path + "start-processing", headers=headers).status_code == 200
            enqueue.assert_called_once_with(app, 1)
            return
        resume = client.post(path + "resume", headers=headers, json={"recordingId": rid, "elapsedMs": 1800})
        assert resume.json["meeting"]["status"] == "RECORDING"
        barrier = Barrier(6, timeout=10)

        def race(index):
            http = app.test_client()
            barrier.wait()
            if index == 5:
                return http.post(path + "end", headers=headers, json={"recordingId": rid}).status_code
            return http.post(path + "upload-realtime-audio", headers=headers,
                             data={"file": (io.BytesIO(b"RIFF" + bytes(8000)), "sample.wav"),
                                   "durationSec": "2", "recordingId": rid}).status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(race, range(6)))
        assert sorted(results[:5]) == [200, 200, 200, 200, 201]
        assert results[-1] in (200, 409)  # /end before the first upload may ask to save first.
        enqueue.assert_called_once_with(app, 1)
        with app.app_context():
            assert AudioFile.query.count() == 1
            assert db.session.get(Meeting, 1).status == "TRANSCRIBING"
        assert len(list(Path(os.environ["UPLOAD_DIR"]).rglob("*.wav"))) == 1
