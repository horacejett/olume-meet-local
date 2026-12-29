"""Synthetic MediaRecorder fixtures, adapted from test_volc_stream.py."""
from array import array
import os
from pathlib import Path
import shutil
import subprocess
from unittest.mock import Mock

import pytest

from services import recording_join as join

FFMPEG = shutil.which("ffmpeg")
requires_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="requires FFmpeg")


def _clip(path: Path, kind: str, frequency: int, *, seconds=1) -> Path:
    fmt = "mp4" if kind == "fragmented" else kind
    options = []
    if kind == "webm":
        # Unknown length and no index, like a MediaRecorder stream.
        options = ["-live", "1", "-cluster_time_limit", "200"]
    elif kind == "fragmented":
        options = ["-movflags", "frag_keyframe+empty_moov", "-frag_duration", "200000"]
    elif kind == "ogg":
        options = ["-page_duration", "200000"]
    subprocess.run(
        [FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi",
         "-i", f"sine=frequency={frequency}:sample_rate=44100", "-t", str(seconds),
         "-metadata", "title=secret-source-metadata", "-ac", "2" if fmt == "mp4" else "1",
         "-c:a", "aac" if fmt == "mp4" else "libopus", *options, "-f", fmt, str(path)],
        check=True, timeout=8,
    )
    return path


def _samples(path: Path):
    result = subprocess.run(
        [FFMPEG, "-nostdin", "-v", "quiet", "-fflags", "+discardcorrupt", "-i", str(path),
         "-map", "0:a:0", "-ac", "1", "-ar", "48000", "-f", "s16le", "pipe:1"],
        stdout=subprocess.PIPE, check=True, timeout=8,
    )
    return array("h", result.stdout)


def _tone(samples, offset):
    window = samples[offset + 12000:offset + 36000]
    return 2 * sum(left <= 0 < right for left, right in zip(window, window[1:]))


@requires_ffmpeg
def test_mixed_formats_preserve_order_audio_and_duration(tmp_path):
    parts = [
        _clip(tmp_path / "0000.webm", "webm", 400),
        _clip(tmp_path / "0001.ogg", "ogg", 800),
        _clip(tmp_path / "0002.mp4", "mp4", 1200),
    ]
    target = tmp_path / "joined.webm"
    original = [path.read_bytes() for path in parts]
    expected = [_samples(path) for path in parts]
    ms = join.join_recording_parts(parts, target)
    data = target.read_bytes()
    assert data.startswith(b"\x1aE\xdf\xa3") and b"OpusHead" in data
    assert b"secret-source-metadata" not in data
    joined = _samples(target)
    assert len(joined) == sum(map(len, expected))
    assert ms == round(len(joined) / 48)
    offset = 0
    for i, segment in enumerate(expected, 1):
        assert _tone(joined, offset) == pytest.approx(i * 400, abs=4)
        offset += len(segment)
    assert [path.read_bytes() for path in parts] == original


@requires_ffmpeg
@pytest.mark.parametrize("kind", ["webm", "ogg", "fragmented"])
def test_unfinished_tail_keeps_every_decodable_sample(tmp_path, kind):
    # The server chooses local temporary names. Detect the actual container.
    first = _clip(tmp_path / "0000.webm", kind, 440, seconds=3)
    first.write_bytes(first.read_bytes()[:int(first.stat().st_size * .75)])
    second = _clip(tmp_path / "0001.webm", "webm", 880)
    prior = _samples(first)
    assert 48000 < len(prior) < 3 * 48000
    target = tmp_path / "joined.webm"
    ms = join.join_recording_parts([first, second], target)
    result = _samples(target)
    assert len(result) == len(prior) + len(_samples(second))
    assert ms == round(len(result) / 48)
    assert _tone(result, 0) == pytest.approx(440, abs=4)
    assert _tone(result, len(prior)) == pytest.approx(880, abs=4)


@pytest.mark.parametrize("damaged", [
    b"", b"missing-header", b"\x1fC\xb6u" + bytes(256),  # WebM cluster
    b"OggS\x00\x00" + bytes(256), b"\x00\x00\x01\x00moof" + bytes(256),
    b"ffconcat version 1.0\nfile 'file:///missing'\n",
    b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nhttps://invalid.example/\n",
])
def test_reject_empty_missing_headers_and_playlists(tmp_path, damaged, monkeypatch):
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected decoder"))
    part = tmp_path / "0000.webm"
    part.write_bytes(damaged)
    with pytest.raises(ValueError, match="第 1 段"):
        join.join_recording_parts([part], tmp_path / "out.webm")


@requires_ffmpeg
@pytest.mark.parametrize("header", [b"\x1aE\xdf\xa3", b"OggS\x00\x02", b"\x00\x00\x00\x10ftyp"])
def test_corrupt_middle_segment_never_publishes_partial_recording(tmp_path, header):
    parts = [_clip(tmp_path / "0000.webm", "webm", 440), tmp_path / "secret-0001.webm",
             _clip(tmp_path / "0002.webm", "ogg", 880)]
    parts[1].write_bytes(header + bytes(1024))
    target = tmp_path / "joined.webm"
    target.write_bytes(b"old")
    with pytest.raises(ValueError, match="第 2 段") as exc:
        join.join_recording_parts(parts, target)
    assert "secret-" not in str(exc.value)
    assert target.read_bytes() == b"old"
    assert not list(tmp_path.glob(".join-*"))


@pytest.mark.parametrize("case", ["foreign", "symlink", "hardlink", "target_link", "same", "duplicate", "oversize"])
def test_only_distinct_local_sources_allowed(tmp_path, case, monkeypatch):
    foreign = tmp_path / "original.webm"
    foreign.write_bytes(b"\x1aE\xdf\xa3")
    folder = tmp_path / "stage"
    folder.mkdir()
    target = folder / "out.webm"
    part = folder / "0000.webm"
    if case == "foreign":
        part = foreign
    elif case == "symlink":
        part.symlink_to(foreign)
    elif case == "hardlink":
        os.link(foreign, part)
    else:
        part.write_bytes(foreign.read_bytes())
    if case == "target_link":
        target.symlink_to(foreign)
    if case == "same":
        target = part
    if case == "oversize":
        monkeypatch.setattr(join, "_MAX_UPLOAD", 3)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected decoder"))
    with pytest.raises(ValueError):
        join.join_recording_parts([part, part] if case == "duplicate" else [part], target)
    assert foreign.read_bytes() == b"\x1aE\xdf\xa3"


@pytest.mark.parametrize("count", [0, 33])
def test_count_bounds(tmp_path, count):
    with pytest.raises(ValueError, match="32"):
        join.join_recording_parts([tmp_path / "0000.webm"] * count, tmp_path / "out.webm")


@requires_ffmpeg
def test_over_duration_is_rejected_instead_of_truncated(tmp_path, monkeypatch):
    part = _clip(tmp_path / "0000.webm", "webm", 440, seconds=2)
    monkeypatch.setattr(join, "_MAX_PCM", join._BYTES_PER_SECOND)
    target = tmp_path / "out.webm"
    with pytest.raises(ValueError, match="12 小时"):
        join.join_recording_parts([part], target)
    assert not target.exists()


@requires_ffmpeg
@pytest.mark.parametrize("failure", ["timeout", "empty_output", "missing_encoder"])
def test_safe_errors_and_cleanup(tmp_path, monkeypatch, failure):
    part = _clip(tmp_path / "0000.webm", "webm", 440)
    target = tmp_path / "out.webm"
    if failure == "timeout":
        monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("secret-path", 5)))
    elif failure == "empty_output":
        monkeypatch.setattr(subprocess, "run", Mock(return_value=subprocess.CompletedProcess(
            "secret-path", 0, stderr=b"total_size=0\nprogress=end\n",
        )))
    else:
        monkeypatch.setattr(subprocess, "Popen", Mock(side_effect=FileNotFoundError("secret-path")))
    with pytest.raises(ValueError) as exc:
        join.join_recording_parts([part], target)
    assert "secret-path" not in str(exc.value)
    assert not target.exists() and list(tmp_path.iterdir()) == [part]
