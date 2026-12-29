"""Join independent browser MediaRecorder streams after capture resumes.

Adapt services.volc_audio._convert and services.task_runner._finalize_audio_for_playback
(also in horacejett/olume-meet@b53e100). A byte concatenation or a single
FFmpeg demuxer can silently stop at the end of the first recording.
"""
from __future__ import annotations

from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time

_MAX_PARTS = 32
_MAX_UPLOAD = 200 * 1024 * 1024
_TIMEOUT = 600
_PCM_RATE = 48000
_BYTES_PER_SECOND = _PCM_RATE * 2  # signed 16-bit mono
_MAX_PCM = 12 * 3600 * _BYTES_PER_SECOND
_FFMPEG = ["ffmpeg", "-nostdin", "-v", "quiet", "-nostats", "-max_alloc", "16777216"]
_PCM = ["-ac", "1", "-ar", str(_PCM_RATE), "-f", "s16le"]


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise ValueError("合并录音超时，请保留各段录音后重试")
    return left


def _inspect(parts: list[Path], target: Path) -> list[tuple[Path, str]]:
    if not 1 <= len(parts) <= _MAX_PARTS:
        raise ValueError("合并录音需要 1 至 32 个片段")
    if target.suffix.lower() != ".webm" or target.is_symlink():
        raise ValueError("录音输出路径无效")
    folder = target.parent.resolve(strict=True)
    sources = []
    size = 0
    seen = set()
    for index, part in enumerate(parts, 1):
        if part.parent.resolve(strict=True) != folder or part.is_symlink():
            raise ValueError("录音片段路径无效")
        path = folder / part.name
        if not path.is_file():
            raise ValueError(f"第 {index} 段录音文件不存在")
        info = path.lstat()
        identity = (info.st_dev, info.st_ino)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or identity in seen or (target.exists() and target.samefile(path))):
            raise ValueError("录音片段路径无效或重复")
        seen.add(identity)
        size += info.st_size
        if size > _MAX_UPLOAD:
            raise ValueError("录音片段合计不能超过 200 MiB")
        with path.open("rb") as src:
            header = src.read(12)
        # A later Ogg page also starts with OggS. Require beginning-of-stream.
        if header.startswith(b"\x1a\x45\xdf\xa3"):
            fmt = "matroska"
        elif header.startswith(b"OggS\x00") and len(header) >= 6 and header[5] & 2:
            fmt = "ogg"
        elif header[4:8] == b"ftyp":
            fmt = "mov"
        else:
            raise ValueError(f"第 {index} 段录音为空、缺少文件头或格式不支持")
        sources.append((path, fmt))
    return sources


def _decode(path: Path, fmt: str, output, remaining_bytes: int, deadline: float) -> int:
    # Require an explicit demuxer. MOV needs a seekable file for a trailing moov
    # box, and must never follow external track references or absolute paths.
    options = ["-enable_drefs", "0", "-use_absolute_path", "0"] if fmt == "mov" else []
    # Reset timestamps from the number of decoded samples. A broken timestamp
    # after a browser crash must not insert hours of silence or truncate audio.
    result = subprocess.run(
        [*_FFMPEG, "-progress", "pipe:2", "-protocol_whitelist", "file",
         "-format_whitelist", fmt, "-f", fmt, *options, "-fflags", "+genpts+discardcorrupt",
         "-i", str(path), "-map", "0:a:0", "-vn", "-af", "asetpts=N/SR/TB",
         "-t", str(remaining_bytes // _BYTES_PER_SECOND + 1), *_PCM, "pipe:1"],
        stdout=output, stderr=subprocess.PIPE, timeout=_remaining(deadline),
    )
    # A crash can leave an unfinished WebM cluster or MP4 fragment. Accept its
    # complete decoded frames, but never let a zero-output segment disappear.
    sizes = re.findall(rb"^total_size=(\d+)\s*$", result.stderr, flags=re.M)
    if result.returncode or not sizes or b"progress=end" not in result.stderr:
        return 0
    return int(sizes[-1])


def join_recording_parts(parts: list[Path], target: Path) -> int:
    """Atomically publish one WebM and return decoded duration in milliseconds.

    The caller stages the ordered parts and target in one private directory.
    PCM goes straight from one decoder at a time into a shared Opus encoder.
    """
    deadline = time.monotonic() + _TIMEOUT
    try:
        sources = _inspect(parts, target)
        with tempfile.TemporaryDirectory(dir=target.parent, prefix=".join-") as work:
            staged = Path(work).resolve() / "audio.webm"
            total = 0
            with subprocess.Popen(
                [*_FFMPEG, "-protocol_whitelist", "pipe", *_PCM, "-i", "pipe:0",
                 "-map", "0:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
                 "-c:a", "libopus", "-b:a", "64k", "-f", "webm", str(staged)],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ) as encoder:
                try:
                    for index, (path, fmt) in enumerate(sources, 1):
                        count = _decode(path, fmt, encoder.stdin, _MAX_PCM - total, deadline)
                        if not count or count % 2:
                            raise ValueError(f"第 {index} 段录音无法解码，请检查片段和 FFmpeg")
                        total += count
                        if total > _MAX_PCM:
                            raise ValueError("合并后的录音不能超过 12 小时")
                    encoder.stdin.close()
                    if encoder.wait(timeout=_remaining(deadline)) or not staged.stat().st_size:
                        raise ValueError("录音合并失败，请检查 FFmpeg 的 libopus 编码支持")
                finally:
                    if encoder.poll() is None:
                        encoder.kill()
            staged.replace(target)
        return max(1, round(total * 1000 / _BYTES_PER_SECOND))
    except subprocess.TimeoutExpired:
        raise ValueError("合并录音超时，请保留各段录音后重试") from None
    except (OSError, subprocess.SubprocessError, RuntimeError):
        raise ValueError("无法合并录音，请检查录音文件、磁盘空间及 FFmpeg") from None
