"""Offline contracts adapted from olume-meet@b53e100 test_cloud_adapters.py."""
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from flask import Flask
import pytest
import urllib3

from extensions import db
from models import SpeakerProfile, User, VoiceprintSetting
from services import volc_audio, volcengine as volc


OWNER = "vp_" + "a" * 32
OTHER = "vp_" + "b" * 32
TASK = str(uuid4())
RESULT = {"result": {"utterances": [
    {"text": "开始", "begin_time": 0, "end_time": 100, "speaker_id": 0},
    {"text": "收到", "start_time": 110, "end_time": 300, "additions": {"speaker": OWNER}},
    {"text": "继续", "start_time": 400, "end_time": 600, "speaker_id": 0},
    {"text": "继续", "start_time": 600, "end_time": 800, "speaker_id": OTHER},
]}}


def reply(code="20000000", data=None, *, status=200, message=""):
    return SimpleNamespace(
        status=status, headers={"X-Api-Status-Code": code, "X-Api-Message": message},
        data=json.dumps(data or {}, ensure_ascii=False).encode(),
    )


@pytest.fixture
def meeting(monkeypatch, tmp_path):
    app = Flask(__name__)
    uploads = tmp_path / "uploads"
    app.config.update(
        SECRET_KEY="x" * 32, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, UPLOAD_DIR=str(uploads),
    )
    db.init_app(app)
    for name, value in {
        "VOLC_ASR_ENABLED": "1", "VOLC_APP_ID": "test-app", "VOLC_VOICE_API_KEY": "test-key",
        "VOLC_AUDIO_DELIVERY": "relay", "MEETING_RELAY_BASE_URL": "https://relay.example",
        "MEETING_RELAY_DIR": str(tmp_path / "asr-relay"),
        "MEETING_FILE_ASR_TIMEOUT": "60", "VOLC_ASR_HOTWORDS_ENABLED": "0",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(volc_audio.shutil, "which", lambda _: "mock-ffmpeg")
    monkeypatch.setattr(volc_audio, "_convert", lambda _, path, **kw: path.write_bytes(b"ID3-test"))
    monkeypatch.setattr(volc.time, "sleep", lambda _: None)
    volc.register_routes(app)
    calls, replies = [], []

    def fake_http(method, url, **kwargs):
        assert method == "POST" and kwargs["redirect"] is False and kwargs["retries"] is False
        assert kwargs["headers"]["X-Api-Key"] == "test-key"
        calls.append((url, kwargs["headers"], json.loads(kwargs["body"])))
        assert replies, "Unexpected network operation"
        response = replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(volc._HTTP, "request", fake_http)
    source = uploads / "meetings" / "123" / "recording.wav"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"test-source")
    with app.app_context():
        db.create_all()
        db.session.add_all([User(id=i, username=f"test{i}", password_hash="") for i in [1, 2]])
        db.session.add_all([
            SpeakerProfile(user_id=1, cloud_app_id="test-app", cloud_speak_id="id1",
                           cloud_alias=OWNER, name="李四"),
            SpeakerProfile(user_id=2, cloud_app_id="test-app", cloud_speak_id="id2",
                           cloud_alias=OTHER, name="王五"),
            SpeakerProfile(user_id=1, cloud_app_id="other-app", cloud_speak_id="id3",
                           cloud_alias="vp_" + "c" * 32, name="张三"),
            SpeakerProfile(user_id=1, name="本地档案", embedding_json="[0, 1]"),
        ])
        db.session.commit()
        yield SimpleNamespace(source=str(source), calls=calls, replies=replies)
        db.session.remove()


def run(meeting, resume=False):
    return volc.transcribe(meeting.source, user_id=1, request_id=TASK, resume=resume)


def test_offline_rows_preserve_zero_timestamp_and_speaker_identity(meeting):
    # Original test extended to verify opaque aliases and user/app isolation.
    meeting.replies.extend([reply(), reply("20000002"), reply("20000001"), reply(data=RESULT)])
    output = run(meeting)
    rows = output["rows"]
    assert output["provider"] == "volcengine"
    assert rows[0]["start_ms"] == rows[0]["offset_ms"] == 0
    assert rows[0]["timestamp"] == "00:00"
    assert rows[1]["speaker"] == "李四"
    assert rows[0]["speaker_id"] == rows[2]["speaker_id"] != rows[1]["speaker_id"]
    assert rows[3]["speaker"] == "丙"
    assert len(meeting.calls) == 4
    assert all(headers["X-Api-Request-Id"] == TASK for _, headers, _ in meeting.calls)
    url, headers, body = meeting.calls[0]
    assert url.endswith("/submit") and headers["X-Api-Sequence"] == "-1"
    assert headers["X-Api-Resource-Id"] == "volc.seedasr.auc"
    assert body["request"]["voiceprints"] == [{"id": "id1"}]
    assert body["request"]["ssd_version"] == "300"
    assert "language" not in body["audio"] and "corpus" not in body["request"]
    assert body["audio"]["url"].startswith("https://relay.example/__meeting_asr/audio/")
    assert not list(volc_audio.relay_directory().iterdir())
    assert "李四" not in str(meeting.calls) and "test-source" not in str(meeting.calls)


def test_disable_auto_labels_and_allow_hotwords(meeting, monkeypatch):
    db.session.add(VoiceprintSetting(user_id=1, auto_label_enabled=False))
    db.session.commit()
    monkeypatch.setenv("VOLC_ASR_HOTWORDS_ENABLED", "1")
    monkeypatch.setattr(volc, "load_hotword_entries", lambda: [SimpleNamespace(word="热词")])
    meeting.replies.extend([reply(), reply(data=RESULT)])
    assert run(meeting)["rows"][1]["speaker"] == "乙"
    options = meeting.calls[0][2]["request"]
    assert "voiceprints" not in options
    assert json.loads(options["corpus"]["context"]) == {"hotwords": [{"word": "热词"}]}


@pytest.mark.parametrize("key", [
    "VOLC_ASR_ENABLED", "VOLC_VOICE_API_KEY", "VOLC_APP_ID", "MEETING_RELAY_BASE_URL",
])
def test_disabled_or_incomplete_never_calls_out(meeting, monkeypatch, key):
    monkeypatch.delenv(key)
    monkeypatch.setenv("MEETING_CLOUD", "1")
    assert not volc.is_ready()
    with pytest.raises(volc.VolcError):
        run(meeting, resume=True)
    with pytest.raises(volc.VolcError):
        volc.register_sample(b"audio", OWNER)
    assert not meeting.calls


def test_no_arbitrary_files_or_urls(meeting, tmp_path):
    other = tmp_path / "other.wav"
    other.write_bytes(b"must-not-leave")
    link = Path(meeting.source).with_name("link.wav")
    link.symlink_to(other)
    for path in [str(other), str(link), "https://example.com/recording.wav"]:
        with pytest.raises(volc.VolcError):
            volc.transcribe(path, user_id=1, request_id=TASK)
    assert not meeting.calls


def test_resume_queries_existing_job_without_staging(meeting, monkeypatch):
    monkeypatch.setattr(volc, "private_audio_url", lambda *_: pytest.fail("unexpected re-upload"))
    meeting.replies.extend([reply("20000002"), reply(data=RESULT)])
    assert len(run(meeting, resume=True)["rows"]) == 4
    assert all(url.endswith("/query") for url, _, _ in meeting.calls)


def test_interrupted_before_submit_reuses_uuid_only_on_explicit_missing_task(meeting):
    meeting.replies.extend([
        reply("45000001", message="task not found"), reply(), reply(data=RESULT),
    ])
    run(meeting, resume=True)
    assert [url.rsplit("/", 1)[1] for url, *_ in meeting.calls] == ["query", "submit", "query"]
    assert all(headers["X-Api-Request-Id"] == TASK for _, headers, _ in meeting.calls)


@pytest.mark.parametrize("failure", [
    reply("55000031"), reply(status=429), reply(status=503), reply(status=403),
    urllib3.exceptions.HTTPError("private URL test-key"),
])
def test_temporary_failure_keeps_request_id_and_hides_details(meeting, failure):
    meeting.replies.append(failure)
    with pytest.raises(volc.VolcError) as err:
        run(meeting)
    assert err.value.retryable and "test-key" not in str(err.value)
    assert not list(volc_audio.relay_directory().iterdir())
    meeting.replies.append(reply(data=RESULT))
    run(meeting, resume=True)
    assert len(meeting.calls) == 2 and meeting.calls[-1][0].endswith("/query")


def test_duplicate_submission_continues_polling_same_job(meeting):
    meeting.replies.extend([reply("45000001", message="duplicate request"), reply(data=RESULT)])
    assert len(run(meeting)["rows"]) == 4
    assert [url.rsplit("/", 1)[1] for url, *_ in meeting.calls] == ["submit", "query"]


def test_timeout_is_resumable_and_never_resubmits(meeting, monkeypatch):
    now = [0]
    monkeypatch.setattr(volc.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(volc.time, "sleep", lambda _: now.__setitem__(0, 61))
    meeting.replies.extend([reply(), reply("20000001")])
    with pytest.raises(volc.VolcError, match="超时") as err:
        run(meeting)
    assert err.value.retryable
    assert len(meeting.calls) == 2


@pytest.mark.parametrize("response", [
    reply("20000003"), reply("45000151"), reply("45000001"),
    reply(data={"result": {"utterances": []}}),
])
def test_reject_empty_or_bad_audio_without_overwriting_transcript(meeting, response):
    meeting.replies.append(response)
    with pytest.raises(volc.VolcError) as err:
        run(meeting, resume=True)
    assert not err.value.retryable and len(meeting.calls) == 1


def test_voiceprint_uses_opaque_alias_and_cleans_up(meeting):
    meeting.replies.extend([
        reply(data={"Result": {"Code": 1000, "SpeakId": "id1"}}),
        reply(data={"Result": {"Code": "1000"}}), reply(data={"Result": {"Code": 1000}}),
    ])
    with pytest.raises(volc.VolcError):
        volc.register_sample(b"audio", "李四")
    assert not meeting.calls
    assert volc.register_sample(b"audio", OWNER) == "id1"
    volc.rename_sample("id1", OTHER)
    volc.remove_sample("id1")
    assert [body["Action"] for _, _, body in meeting.calls] == [0, 1, 2]
    assert meeting.calls[0][2]["SpeakerName"] == OWNER
    assert meeting.calls[2][2] == {"Action": 2, "SpeakId": "id1"}
    assert not list(volc_audio.relay_directory().iterdir())


def test_voiceprint_rejects_business_error_without_leaking_server_response(meeting):
    meeting.replies.append(reply(data={"Result": {"Code": 1002, "Message": "private"}}))
    with pytest.raises(volc.VolcError) as err:
        volc.register_sample(b"audio", OWNER)
    assert "private" not in str(err.value)
    assert not list(volc_audio.relay_directory().iterdir())


def test_voiceprint_revoked_while_polling_is_not_applied(meeting, monkeypatch):
    meeting.replies.extend([reply(), reply("20000001"), reply(data=RESULT)])

    def revoke(_):
        db.session.add(VoiceprintSetting(user_id=1, auto_label_enabled=False))
        db.session.commit()

    monkeypatch.setattr(volc.time, "sleep", revoke)
    assert run(meeting)["rows"][1]["speaker"] == "乙"
    assert meeting.calls[0][2]["request"]["voiceprints"] == [{"id": "id1"}]


def test_confirmed_missing_request_without_json_body_can_resume(meeting):
    missing = reply("45000001", message="task does not exist", status=404)
    missing.data = b"not found"
    meeting.replies.extend([missing, reply(), reply(data=RESULT)])
    assert run(meeting, resume=True)["rows"][1]["speaker"] == "李四"


def test_unknown_speaker_names_are_not_echoed_and_alias_wins_over_cluster():
    source = [
        {"text": "一", "start_time": 0, "end_time": 50, "speaker_id": OWNER, "additions": {"speaker": 1}},
        {"text": "二", "start_time": 50, "end_time": 100, "speaker_id": "未授权姓名"},
    ]
    rows = volc.asr_rows(source, {"id1": (OWNER, "李四")})
    assert [row["speaker"] for row in rows] == ["李四", "乙"]
    assert "未授权姓名" not in str(rows)
