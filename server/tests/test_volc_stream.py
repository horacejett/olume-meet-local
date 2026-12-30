"""Offline SAUC tests, including horacejett/olume-meet@b53e100 test_cloud_adapters.py."""
from __future__ import annotations

import gzip
import json
import os
from queue import Queue
import shutil
import socket
import struct
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.fixtures.volc_socket import MockSocket, packet
from services import volc_stream
from services.realtime_asr import _pcm_to_wav
from services.volc_stream import DoubaoStreamingSession, decode_frame, encode_frame

FFMPEG = shutil.which("ffmpeg")
ALIAS = "vp_" + "a" * 32


@pytest.fixture(autouse=True)
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("No real network"))
    monkeypatch.setattr(os, "environ", {
        "PATH": os.getenv("PATH", ""),
        "ASR_HOTWORDS_FILE": str(tmp_path / "words.txt"),
        "VOLC_REALTIME_ENABLED": "1",
        "VOLC_ASR_ENABLED": "1",
        "VOLC_APP_ID": "local-app",
        "VOLC_VOICE_API_KEY": "private-token",
        "RUNTIME_SETTINGS_PATH": str(tmp_path / "runtime-settings-test.json"),
    })
    if not FFMPEG:
        monkeypatch.setattr(volc_stream.shutil, "which", lambda name: "/mock/ffmpeg")
    mod = SimpleNamespace(__version__="1.8.0", WebSocketTimeoutException=TimeoutError,
                          create_connection=Mock(return_value=MockSocket()))
    monkeypatch.setitem(sys.modules, "websocket", mod)
    return mod


@pytest.fixture
def session(client):
    s = DoubaoStreamingSession(
        token_queue=Queue(), base_offset_ms=5000, profiles={"voice-1": (ALIAS, "真实姓名")},
        audio_stream_config={"format": "pcm_s16le"}, hotwords=["内部词"],
    )
    yield s
    s.close()


def test_streaming_protocol_encodes_last_audio_and_decodes_final_response():
    packet_out = encode_frame(2, b"\0\0", -2)
    assert packet_out[:4] == b"\x11\x23\x01\x00"
    assert struct.unpack_from(">i", packet_out, 4)[0] == -2
    assert gzip.decompress(packet_out[12:]) == b"\0\0"

    payload = gzip.compress(b'{"result":{}}')
    server_packet = b"\x11\x93\x11\x00" + struct.pack(">iI", -2, len(payload)) + payload
    assert decode_frame(server_packet) == ({"result": {}}, True)


def test_streaming_repeated_full_results_commit_each_sentence_once():
    events = Queue()
    session = DoubaoStreamingSession(token_queue=events, base_offset_ms=5000, profiles={})
    payload = json.dumps({"result": {"utterances": [{
        "text": "测试", "start_time": 0, "end_time": 450, "definite": True,
        "additions": {"speaker": 0},
    }]}}).encode()
    response = b"\x11\x90\x10\x00" + struct.pack(">I", len(payload)) + payload

    session._handle_upstream_message(response)
    session._handle_upstream_message(response)

    segment = events.get_nowait()
    assert segment["cloud_speaker"] == "0"
    assert segment["start_ms"] == 5000
    assert segment["end_ms"] == 5450
    assert events.empty()


@pytest.mark.parametrize("config", [
    "VOLC_REALTIME_ENABLED", "VOLC_ASR_ENABLED", "VOLC_APP_ID", "VOLC_VOICE_API_KEY",
    "VOLC_STREAM_RESOURCE", "ffmpeg", "dependency", "version",
])
def test_bad_configuration_makes_no_connection(monkeypatch, client, session, config):
    if config == "ffmpeg":
        monkeypatch.setattr(volc_stream.shutil, "which", lambda name: None)
    elif config == "dependency":
        monkeypatch.setitem(sys.modules, "websocket", None)
    elif config == "version":
        client.__version__ = "1.7.0"
    else:
        monkeypatch.setenv(config, "")
    assert not volc_stream.is_ready()
    assert not session.start()
    client.create_connection.assert_not_called()


def test_initial_request_does_not_share_names_or_hotwords(session, client):
    assert volc_stream.is_ready()
    client.create_connection.assert_not_called()
    assert session.start()
    assert not session.start()
    client.create_connection.assert_called_once()
    args, kwargs = client.create_connection.call_args
    assert args == ("wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async",)
    assert kwargs["redirect_limit"] == 0
    headers = kwargs["header"]
    assert headers["X-Api-Key"] == "private-token"
    assert headers["X-Api-Resource-Id"] == "volc.seedasr.sauc.duration"
    frame = session._ws.sent[0]
    assert frame[:4] == b"\x11\x11\x11\x00"
    params = json.loads(gzip.decompress(frame[12:]))
    assert params["audio"]["rate"] == 16000
    request = params["request"]
    assert request["enable_nonstream"] and request["enable_speaker_info"] and request["show_utterances"]
    assert request["voiceprints"] == [{"id": "voice-1"}]
    assert "corpus" not in request
    assert all(s not in str(params) for s in ("真实姓名", ALIAS, "内部词", "private-token", "local-app"))


def test_hotwords_require_opt_in(session, monkeypatch):
    monkeypatch.setenv("VOLC_ASR_HOTWORDS_ENABLED", "1")
    assert session.start()
    request = json.loads(gzip.decompress(session._ws.sent[0][12:]))["request"]
    assert {"word": "内部词"} in json.loads(request["corpus"]["context"])["hotwords"]


@pytest.mark.parametrize("fmt", ["pcm_s16le", "pcm", "raw", "s16le"])
def test_incremental_pcm_preserves_fractional_samples_and_acks_once(session, fmt):
    session.update_audio_stream_config({"format": fmt})
    assert session.start()
    audio = bytes(range(250)) * 53
    for offset in range(0, len(audio), 351):
        session.submit_chunk(audio[offset:offset + 351])
    assert session.get_last_processed_pcm_ms() == len(audio) // 32
    assert session.flush_final() and session.flush_final()
    assert session._ws.audio() == audio
    assert [struct.unpack_from(">i", f, 4)[0] for f in session._ws.sent] == [1, 2, 3, -4]
    assert [len(gzip.decompress(f[12:])) for f in session._ws.sent[1:]] == [6400, 6400, 450]
    assert session.pop_last_error() is None
    assert session.submit_chunk(b"\0" * 6400) == 0


def test_snapshots_are_incremental(session):
    assert session.start()
    data = bytes(range(256)) * 50
    assert session.submit_segment(data[:6400]) == 200
    assert session.submit_segment(data[:6400]) == 0
    assert session.submit_segment(data) == 200
    assert session.flush_final()
    assert session._ws.audio() == data


@pytest.mark.parametrize("ack_contains_text", [False, True])
def test_final_provisional_utterance_becomes_complete(session, ack_contains_text):
    assert session.start()
    session.submit_chunk(bytes(8000))
    row = {"text": "你好", "start_time": 0, "end_time": 250, "definite": False,
           "speaker_id": ALIAS, "additions": {"speaker": 0},
           "words": [{"text": "你好", "start_time": 0, "end_time": 250, "punctuation": "！"}]}
    draft = packet({"result": {"utterances": [row]}})
    session._ws.incoming.put(TimeoutError())
    session._ws.incoming.put(draft)
    session._ws.incoming.put(draft)
    if ack_contains_text:
        session._ws.final = packet({"result": [{"utterances": [{**row, "text": "你好！"}]}]}, last=True)
    assert session.flush_final()
    assert session._queue.get_nowait() == {"type": "partial", "text": "你好"}
    committed = session._queue.get_nowait()
    assert committed["text"] == ("你好！" if ack_contains_text else "你好")
    assert committed["type"] == "complete" and committed["cloud_speaker"] == ALIAS
    assert committed["alignment"][-1] == {"char": "！", "start_ms": 5250, "end_ms": 5250}
    assert session._queue.get_nowait() == {"type": "partial", "text": ""}
    assert session._queue.empty()


@pytest.mark.parametrize("failure", [
    b"", "private-token", b"\x11\xf0\x10\x00" + b"private-token", ConnectionError("private-token"),
    packet({"code": 45000001, "message": "private-token"}, last=True),
    packet({"error": "private-token"}, last=True),
    packet({}, last=True), packet({"result": {}}, last=True)[:-1],
    b"\x11\xb2\x10\x00\x00\x00\x00\x02{}", b"\x11\x93\x10\x00" + struct.pack(">iI", 1, 2) + b"{}",
])
def test_no_false_ack_or_secret_disclosure(session, failure, caplog):
    assert session.start()
    session.submit_chunk(bytes(3200))
    session._ws.final = failure
    assert not session.flush_final()
    assert not session.is_alive() and not session.flush_final()
    error = session.pop_last_error()
    assert error and "private-token" not in str(error) + caplog.text
    assert not session.pop_last_error()


def test_ack_timeout_and_late_packet(session, monkeypatch):
    monkeypatch.setattr(volc_stream, "_FINAL_TIMEOUT", 0.02)
    assert session.start()
    session.submit_chunk(bytes(3200))
    session._ws.final = None
    assert not session.flush_final()
    session._handle_upstream_message(packet({"result": {}}, last=True))
    assert not session.flush_final() and session.pop_last_error()


def test_revoked_access_stops_audio(session, monkeypatch):
    assert session.start()
    monkeypatch.setenv("VOLC_REALTIME_ENABLED", "0")
    session.submit_chunk(bytes(8000))
    assert not session.is_alive()
    assert not session.flush_final()
    assert len(session._ws.sent) == 1


def test_send_failure(session):
    assert session.start()
    session._ws.send_binary = Mock(side_effect=ConnectionError("private-token"))
    session.submit_chunk(bytes(8000))
    assert not session.is_alive() and not session.flush_final()
    assert "private-token" not in str(session.pop_last_error())


def test_early_final_cannot_confirm_later_audio(session):
    assert session.start()
    session._handle_upstream_message(packet({"result": {}}, last=True))
    assert not session.is_alive() and not session.flush_final()


@pytest.mark.skipif(not FFMPEG, reason="requires FFmpeg")
@pytest.mark.parametrize("fmt, codec", [("webm", "libopus"), ("mp4", "aac"), ("ogg", "libopus"), ("wav", "pcm_s16le")])
def test_one_live_decoder_is_drained_before_last_packet(session, fmt, codec):
    flags = ["-movflags", "frag_keyframe+empty_moov", "-frag_duration", "200000"] if fmt == "mp4" else []
    duration = 2 if fmt == "wav" else 6
    if fmt == "wav":
        # A non-seekable FFmpeg WAV output has invalid 0xffffffff chunk sizes.
        audio = _pcm_to_wav(bytes(48000 * 2 * 2 * duration), sample_rate=48000, channels=2)
    else:
        audio = subprocess.run(
            [FFMPEG, "-v", "error", "-f", "lavfi", "-i", "anoisesrc=c=white:seed=1:r=48000:a=0.01", "-t", str(duration),
             "-c:a", codec, *flags, "-f", fmt, "pipe:1"], stdout=subprocess.PIPE, check=True,
        ).stdout
    session.update_audio_stream_config({"format": ""})
    assert session.start()
    session.submit_chunk(audio[:7])
    decoder = session._decoder
    halfway = len(audio) // 2
    session.submit_chunk(audio[7:halfway])
    assert session._ws.nonfinal_audio.wait(3)
    for offset in range(halfway, len(audio), 751):
        session.submit_chunk(audio[offset:offset + 751])
    assert session.flush_final()
    assert session._decoder is decoder
    assert abs(session.get_last_processed_pcm_ms() - duration * 1000) <= 100
    assert len(session._ws.audio()) // 32 == session.get_last_processed_pcm_ms()
    session.close()
    assert not decoder.reader.is_alive() and not decoder.writer.is_alive()
    assert decoder.proc.poll() == 0


@pytest.mark.skipif(not FFMPEG, reason="requires FFmpeg")
def test_rejects_playlist_instead_of_following_references(session):
    session.update_audio_stream_config({"format": "webm"})
    assert session.start()
    session.submit_chunk(b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile:///missing.wav\n#EXT-X-ENDLIST\n")
    assert not session.flush_final()
    assert not session.is_alive() and not session._ws.audio()


def test_repeated_old_sentence_in_tail_does_not_clear_draft(session):
    assert session.start()
    session.submit_chunk(bytes(6400))
    first = {"text": "前句", "start_time": 0, "end_time": 100, "definite": True}
    pending = {"text": "末句", "start_time": 100, "end_time": 200, "definite": False}
    session._ws.incoming.put(packet({"result": {"utterances": [first, pending]}}))
    session._ws.final = packet({"result": {"utterances": [first]}}, last=True)
    assert session.flush_final()
    assert [row["text"] for row in session._queue.queue if row["type"] == "complete"] == ["前句", "末句"]


def test_aborted_or_empty_session_cannot_report_success(session):
    assert session.start()
    assert not session.flush_final()
    assert not session.is_alive()
    session.close()
    assert not session.flush_final()


def test_bad_pcm_cannot_report_success(session):
    assert session.start()
    session.submit_chunk(bytes(101))
    assert not session.flush_final()
    assert session.pop_last_error() and not session.is_alive()
