"""Automatic offline file segmentation for Volcengine ASR. No network access."""
from contextlib import contextmanager
import copy
import math
from pathlib import Path
import shutil
from types import SimpleNamespace
from uuid import UUID, uuid4, uuid5

from flask import Flask
import pytest

from services import volc_audio, volcengine as volc

TASK = str(uuid4())
OWNER_ALIAS = "vp_" + "a" * 32
NO_SPEECH = "未识别到清晰语音，请先回听录音"


def ok(utterances):
    return {"result": {"utterances": utterances}}, "20000000", ""


@pytest.fixture
def env(monkeypatch, tmp_path):
    app = Flask(__name__)
    uploads = tmp_path / "uploads"
    app.config.update(SECRET_KEY="x" * 32, UPLOAD_DIR=str(uploads))
    for name, value in {
        "VOLC_ASR_ENABLED": "1", "VOLC_APP_ID": "test-app", "VOLC_VOICE_API_KEY": "test-key",
        "VOLC_AUDIO_DELIVERY": "relay", "MEETING_RELAY_BASE_URL": "https://relay.example",
        "MEETING_RELAY_DIR": str(tmp_path / "asr-relay"),
        "MEETING_FILE_ASR_TIMEOUT": "60", "VOLC_ASR_HOTWORDS_ENABLED": "0",
        "VOLC_FILE_CHUNK_DURATION_SEC": "1800",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(volc, "_registered_profiles", lambda _: {})

    source = uploads / "meetings" / "123" / "recording.wav"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"test-source")

    env = SimpleNamespace(
        source=str(source), duration=120.0, unknown_total=1800.0,
        measured_segments=None, results={}, results_by_duration={},
        submit_codes={}, submitted={}, calls=[], url_events=[], active_urls=0,
        max_active_urls=0, split_dirs=[], url_to_path={}, url_counter=0,
        query_hook=None, submit_hook=None,
    )

    seg_durations = {}

    def probe(path):
        if Path(path) == Path(env.source):
            return env.duration
        return seg_durations.get(Path(path))

    def split_segments(src, seconds, directory):
        env.split_dirs.append(Path(directory))
        total = probe(src) or env.unknown_total
        count = max(1, math.ceil(total / seconds))
        durations = []
        for i in range(count):
            if src == Path(env.source) and env.measured_segments is not None and i < len(env.measured_segments):
                durations.append(env.measured_segments[i])
            else:
                durations.append(min(float(seconds), max(0.01, total - i * seconds)))
        pieces, offset_ms = [], 0
        for i, dur in enumerate(durations):
            seg = Path(directory) / f"segment-{i:04d}.wav"
            seg.write_bytes(f"segment-{i}".encode())
            seg_durations[seg] = dur
            pieces.append((seg, dur, offset_ms))
            offset_ms += int(round(dur * 1000))
        env.pieces = pieces
        return pieces

    @contextmanager
    def fake_private_url(path, ttl, **kwargs):
        env.url_counter += 1
        url = f"https://relay.example/__meeting_asr/audio/fake{env.url_counter}.mp3"
        env.url_to_path[url] = Path(path)
        env.url_events.append(("enter", str(path)))
        env.active_urls += 1
        env.max_active_urls = max(env.max_active_urls, env.active_urls)
        try:
            yield url
        finally:
            env.active_urls -= 1
            env.url_events.append(("exit", str(path)))

    def fake_json(url, *, payload, headers=None, timeout=30):
        headers = dict(headers or {})
        kind = url.rsplit("/", 1)[1]
        rid = headers.get("X-Api-Request-Id")
        env.calls.append((kind, headers, payload))
        if kind == "submit":
            env.submitted[rid] = env.submitted.get(rid, 0) + 1
            if env.submit_hook is not None:
                custom = env.submit_hook(rid, url, payload, headers)
                if custom is not None:
                    return custom
            if rid in env.submit_codes:
                code = env.submit_codes[rid]
                return {}, code, ""
            return {}, "20000000", ""
        if env.query_hook is not None:
            custom = env.query_hook(rid, env.submitted.get(rid, 0), headers)
            if custom is not None:
                return custom
        if rid not in env.submitted:
            return {}, "45000001", "task not found"
        return env.results.get(rid, ok([
            {"text": "默认", "start_time": 0, "end_time": 50, "speaker_id": 0},
        ]))

    monkeypatch.setattr(volc, "_probe_duration", probe)
    monkeypatch.setattr(volc, "_split_segments", split_segments)
    monkeypatch.setattr(volc, "private_audio_url", fake_private_url)
    monkeypatch.setattr(volc, "json_request", fake_json)
    monkeypatch.setattr(volc.time, "sleep", lambda _: None)
    with app.app_context():
        yield env


def run(env, resume=False, request_id=TASK):
    return volc.transcribe(env.source, user_id=1, request_id=request_id, resume=resume)


def chunk_rid(index):
    return str(uuid5(UUID(TASK), f"chunk:{index}"))


def submits(env):
    return [(h["X-Api-Request-Id"], body) for kind, h, body in env.calls if kind == "submit"]


def queries(env):
    return [h["X-Api-Request-Id"] for kind, h, _ in env.calls if kind == "query"]


def test_short_audio_keeps_single_request_and_resume_first(env):
    env.duration = 1200.0
    utterances = [
        {"text": "开始", "begin_time": 0, "end_time": 100, "speaker_id": 0},
        {"text": "收到", "start_time": 200, "end_time": 300, "speaker_id": 1},
    ]
    env.results[TASK] = ok(utterances)
    output = run(env)
    assert output == {"rows": volc.asr_rows(utterances, {}), "provider": "volcengine"}
    assert [kind for kind, _, _ in env.calls] == ["submit", "query"]
    assert all(h["X-Api-Request-Id"] == TASK for _, h, _ in env.calls)
    assert all(h["X-Api-Resource-Id"] == "volc.seedasr.auc" for _, h, _ in env.calls)
    assert len(env.url_events) == 2 and env.url_events[0] == ("enter", env.source)

    # resume=True queries the base request ID first and never stages on hit.
    env.calls.clear()
    env.url_events.clear()
    before = output["rows"]
    resumed = run(env, resume=True)
    assert resumed["rows"] == before
    assert queries(env) == [TASK] and not submits(env) and not env.url_events


def test_long_audio_splits_uuid5_and_sequential_staging(env):
    env.duration = 4000.0
    env.measured_segments = [1800.25, 1799.5, 400.0]
    for i, text in enumerate(("一", "二", "三")):
        rid = chunk_rid(i)
        env.results[rid] = ok([
            {"text": text, "start_time": 0, "end_time": 100, "speaker_id": 0},
            {"text": text + "尾", "start_time": 50, "end_time": 120, "speaker_id": 1},
        ])
    output = run(env)
    assert [s[0] for s in submits(env)] == [chunk_rid(0), chunk_rid(1), chunk_rid(2)]
    assert len({s[0] for s in submits(env)}) == 3
    # Query-first for every chunk before submitting it.
    per_kind = [kind for kind, _, _ in env.calls]
    assert per_kind == ["query", "submit", "query"] * 3
    offsets = [0, 1800250, 3599750]
    starts = sorted(
        [offsets[i] for i in range(3)] + [offsets[i] + 50 for i in range(3)]
    )
    assert [row["start_ms"] for row in output["rows"]] == starts
    assert output["rows"][0]["start_ms"] == output["rows"][0]["offset_ms"] == 0
    assert output["rows"][0]["end_ms"] == 100
    # Sequential: one staged URL at a time, each context closed before next opens.
    assert env.max_active_urls == 1
    assert [e[0] for e in env.url_events] == ["enter", "exit"] * 3
    # Segment temp directories removed after run.
    assert all(not d.exists() for d in env.split_dirs)


def test_measured_offsets_with_begin_time_and_unsorted_input(env):
    env.duration = 3601.0
    env.measured_segments = [1800.123, 1000.456, 800.5]
    env.results[chunk_rid(0)] = ok([
        {"text": "后", "start_time": 500, "end_time": 600},
        {"text": "先", "start_time": 0, "end_time": 100},
    ])
    env.results[chunk_rid(1)] = ok([
        {"text": "二段", "begin_time": 10, "end_time": 110},
    ])
    env.results[chunk_rid(2)] = ok([
        {"text": "三段", "start_time": 0, "end_time": 40},
    ])
    rows = run(env)["rows"]
    assert [r["content"] for r in rows] == ["先", "后", "二段", "三段"]
    assert rows[0]["start_ms"] == 0 and rows[0]["end_ms"] == 100
    assert rows[2]["start_ms"] == 1800123 + 10
    assert rows[3]["start_ms"] == 2800579  # 1800123 + 1000456


def test_anonymous_speakers_namespaced_registered_alias_merges(env, monkeypatch):
    profiles = {"cloud-speak-1": (OWNER_ALIAS, "李四")}
    monkeypatch.setattr(volc, "_registered_profiles", lambda _: profiles)
    env.duration = 3700.0
    raw0 = [
        {"text": "c0a", "start_time": 0, "end_time": 50, "speaker_id": 0},
        {"text": "c0b", "start_time": 60, "end_time": 80, "additions": {"speaker": 0}},
        {"text": "known0", "start_time": 90, "end_time": 120, "additions": {"speaker": OWNER_ALIAS}},
        {"text": "knownById", "start_time": 130, "end_time": 150, "speaker_id": "cloud-speak-1"},
    ]
    raw1 = [
        {"text": "c1a", "start_time": 0, "end_time": 50, "additions": {"speaker": "0"}},
        {"text": "c1other", "start_time": 60, "end_time": 80, "speaker_id": 1},
        {"text": "known1", "start_time": 90, "end_time": 120, "speaker_id": OWNER_ALIAS},
        {"text": "knownById1", "start_time": 130, "end_time": 150, "speaker_id": "cloud-speak-1"},
    ]
    snapshot = copy.deepcopy(raw0 + raw1)
    env.results[chunk_rid(0)] = ok(raw0)
    env.results[chunk_rid(1)] = ok(raw1)
    rows = run(env)["rows"]
    assert raw0 + raw1 == snapshot  # caller payloads never mutated
    by_text = {row["content"]: row for row in rows}
    assert by_text["c0a"]["speaker_id"] == by_text["c0b"]["speaker_id"]
    assert by_text["c0a"]["speaker"] == by_text["c0b"]["speaker"]
    assert by_text["c1a"]["speaker_id"] != by_text["c0a"]["speaker_id"]
    assert by_text["c1a"]["speaker"] != by_text["c0a"]["speaker"]
    assert by_text["c1other"]["speaker"] not in {by_text["c1a"]["speaker"], by_text["c0a"]["speaker"]}
    known_rows = [by_text[k] for k in ("known0", "known1")]
    assert {row["speaker"] for row in known_rows} == {"李四"}
    assert len({row["speaker_id"] for row in known_rows}) == 1
    assert by_text["knownById"]["speaker_id"] == by_text["knownById1"]["speaker_id"]
    assert by_text["knownById"]["speaker"] == by_text["knownById1"]["speaker"]


def test_resume_all_completed_submits_nothing(env):
    env.duration = 3700.0
    first = run(env)
    assert len(submits(env)) == 3
    env.calls.clear()
    env.url_events.clear()
    resumed = run(env, resume=True)
    assert resumed["rows"] == first["rows"]
    assert not submits(env) and not env.url_events
    assert queries(env) == [chunk_rid(0), chunk_rid(1), chunk_rid(2)]


def test_partial_resume_queries_done_chunk_and_submits_missing_only(env, monkeypatch):
    env.duration = 3700.0
    c0, c1, c2 = chunk_rid(0), chunk_rid(1), chunk_rid(2)
    for index, rid in enumerate((c0, c1, c2)):
        env.results[rid] = ok([
            {"text": f"seg{index}", "start_time": 0, "end_time": 50},
        ])
    state = {c0: 1}  # chunk 0 already completed on Volc from an earlier crashed run.
    submitted_order = []

    def fake_json(url, *, payload, headers=None, timeout=30):
        kind = url.rsplit("/", 1)[1]
        rid = headers["X-Api-Request-Id"]
        env.calls.append((kind, dict(headers), payload))
        if kind == "submit":
            if rid == c1 and state.get(rid, 0) == 0 and len(submitted_order) == 0:
                submitted_order.append(rid)
                return {}, "55000031", "busy"  # rejected before task creation
            state[rid] = state.get(rid, 0) + 1
            submitted_order.append(rid)
            return {}, "20000000", ""
        if rid not in state:
            return {}, "45000001", "task not found"
        return env.results[rid]

    monkeypatch.setattr(volc, "json_request", fake_json)
    with pytest.raises(volc.VolcError):
        run(env, resume=True)
    assert submitted_order == [c1] and state.get(c0) == 1

    env.calls.clear()
    env.url_events.clear()
    rows = run(env, resume=True)["rows"]
    assert len(rows) == 3 and {r["content"] for r in rows} == {"seg0", "seg1", "seg2"}
    # Across both runs c0 was never re-submitted; second run submitted only c1, c2.
    assert submitted_order == [c1, c1, c2]
    assert [s[0] for s in submits(env)] == [c1, c2]
    assert all(not e[1].endswith("segment-0000.wav") for e in env.url_events)


def test_reactive_45000132_on_short_or_unprobed_audio_splits(env):
    # Case A: duration below threshold, Volc still rejects with 45000132.
    env.duration = 1200.0
    limit_hits = {"n": 0}

    def submit_hook(rid, url, payload, headers):
        if rid == TASK:
            limit_hits["n"] += 1
            return {}, "45000132", "size limit exceeded"
        return None

    env.submit_hook = submit_hook
    rows = run(env)["rows"]
    assert limit_hits["n"] == 1
    assert [s[0] for s in submits(env)] == [TASK, chunk_rid(0), chunk_rid(1)]
    assert [r["start_ms"] for r in rows] == [0, 600000]

    # Case B: ffprobe fails (duration None), falls back to single then splits on 45000132.
    env.duration = None
    env.unknown_total = 1800.0
    env.results.clear()
    env.submit_codes[TASK] = "45000132"
    rows2 = run(env, request_id=str(uuid4()))
    assert len(submits(env)) > 3
    assert len(rows2) >= 1


def test_recursive_45000132_splits_further_and_stops_at_bounds(env, monkeypatch):
    # Long audio: pieces larger than 700s keep getting 45000132 and must split down.
    env.duration = 4000.0
    limit_seconds = 700.0

    # Keep per-piece durations recorded by path across nested splits.
    piece_durs = {}
    orig_split = volc._split_segments
    def recording_split(src, seconds, directory):
        pieces = orig_split(src, seconds, directory)
        for p, d, _ in pieces:
            piece_durs[p] = d
        return pieces

    monkeypatch.setattr(volc, "_split_segments", recording_split)
    def duration_submit_hook(rid, url, payload, headers):
        dur = piece_durs[env.url_to_path[payload["audio"]["url"]]]
        return ({}, "45000132", "size limit") if dur > limit_seconds else None

    env.submit_hook = duration_submit_hook
    rows = run(env)
    assert rows  # succeeded by splitting into <=700s leaves
    keys_used = []
    for s_rid, _ in submits(env):
        for i in range(3):
            if s_rid == chunk_rid(i):
                keys_used.append(i)
    assert 0 in keys_used and 1 in keys_used and 2 in keys_used

    # Persistent 45000132 everywhere must terminate without infinite loop.
    env.submitted.clear()
    env.submit_hook = lambda rid, url, payload, headers: ({}, "45000132", "size limit")
    env.calls.clear()
    with pytest.raises(volc.VolcError) as err:
        run(env)
    assert getattr(err.value, "code", None) == "45000132"
    assert len(submits(env)) < 100

    # A <=60s recording returning 45000132 is never split below minimum.
    env.duration = 40.0
    env.calls.clear()
    with pytest.raises(volc.VolcError):
        run(env)
    assert len(submits(env)) == 1 and submits(env)[0][0] == TASK


def test_silent_chunks_skipped_but_all_silent_raises(env):
    env.duration = 3700.0
    env.submit_codes[chunk_rid(1)] = "20000003"  # silent segment code from Volc
    for i in (0, 2):
        env.results[chunk_rid(i)] = ok([
            {"text": f"speech{i}", "start_time": 10, "end_time": 100},
        ])
    rows = run(env)["rows"]
    assert sorted(r["content"] for r in rows) == ["speech0", "speech2"]

    # All chunks silent (via code and via empty utterances list) still raises.
    # Clear completed task cache so fresh submissions are actually made.
    env.submitted.clear()
    env.submit_codes[chunk_rid(0)] = "20000003"
    env.submit_codes[chunk_rid(2)] = "20000003"
    with pytest.raises(volc.VolcError, match=NO_SPEECH) as err:
        run(env)
    assert not err.value.retryable

    env.submit_codes.clear()
    for i in range(3):
        env.results[chunk_rid(i)] = ok([])
    with pytest.raises(volc.VolcError, match=NO_SPEECH):
        run(env)


def test_temp_dirs_and_staged_urls_cleaned_on_error(env):
    env.duration = 3700.0
    env.submit_codes[chunk_rid(1)] = "45000151"  # non-size-limit fatal error
    with pytest.raises(volc.VolcError):
        run(env)
    assert [s[0] for s in submits(env)] == [chunk_rid(0), chunk_rid(1)]
    assert all(not d.exists() for d in env.split_dirs)
    assert env.active_urls == 0
    assert env.max_active_urls == 1
    # 45000151 must NOT trigger reactive splitting.
    assert chunk_rid(2) not in [s[0] for s in submits(env)]


@pytest.mark.parametrize("value", ["0", "59", "7201", "abc", "-10"])
def test_invalid_chunk_duration_env_rejected(env, monkeypatch, value):
    monkeypatch.setenv("VOLC_FILE_CHUNK_DURATION_SEC", value)
    with pytest.raises(volc.VolcError, match="VOLC_FILE_CHUNK_DURATION_SEC"):
        run(env)
    assert not env.calls
    monkeypatch.setattr(volc_audio.shutil, "which", lambda _: "ffmpeg")
    assert not volc.is_ready()


def test_probe_failure_falls_back_to_unchanged_single_flow(env):
    env.duration = None
    env.results[TASK] = ok([{"text": "正常", "start_time": 0, "end_time": 50}])
    out = run(env, resume=True)
    assert out["rows"][0]["content"] == "正常"
    assert [kind for kind, _, _ in env.calls] == ["query", "submit", "query"]
    assert all(h["X-Api-Request-Id"] == TASK for _, h, _ in env.calls)


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
    reason="ffmpeg/ffprobe not installed",
)
def test_real_ffmpeg_segmentation_and_probe(tmp_path):
    import subprocess
    source = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=3.2", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", str(source)],
        check=True, stdin=subprocess.DEVNULL,
    )
    assert abs(volc._probe_duration(source) - 3.2) < 0.05
    assert volc._probe_duration(tmp_path / "missing.wav") is None
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    pieces = volc._split_segments(source, 1.3, out_dir)
    assert len(pieces) == 3
    offsets = [offset for _, _, offset in pieces]
    assert offsets[0] == 0
    assert offsets[1] == int(round(pieces[0][1] * 1000))
    assert offsets[2] == int(round((pieces[0][1] + pieces[1][1]) * 1000))
    assert abs(sum(p[1] for p in pieces) - 3.2) < 0.1
