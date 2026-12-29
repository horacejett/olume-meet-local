"""WAV / PCM 音频处理工具函数（实时 / 离线 / 声纹注册共用）。

历史
----
本文件原名仍为 ``realtime_asr.py``，旧版本承载 Qwen3-ASR vLLM 流式 ASR 客户端
（``streaming_asr_worker`` / ``call_batch_asr`` / ``_vllm_*`` / ``_parse_qwen_asr_text``
等）。2026-05-13 实时链路全面切换到 FunASR ``paraformer-zh-streaming`` 后，
所有 Qwen 相关调用代码已下线，仅保留与 ASR 后端无关的 WAV 工具函数：

- :func:`convert_full_and_trim`  完整容器 → WAV + 范围切片
- :func:`wav_duration_ms`        从 WAV header 读取时长
- :func:`slice_wav_by_ms`        WAV 数据区按毫秒切片

文件名保留为 ``realtime_asr.py`` 是为了兼容现有引用：

- ``routes/meetings.py`` 中 ``register_speaker`` 调用 ``convert_full_and_trim`` /
  ``wav_duration_ms`` 做声纹注册音频时长粗校验。
- ``routes/realtime_ws.py`` 实时主链路在 ``_trigger_enrich`` 内仍需把累计 webm
  转 WAV 后切片送 cam++ ``/diarize`` 与 ForcedAligner ``/align``。
- ``services/realtime_asr_funasr.py`` 的 streaming session 内部也复用本文件
  的 ``convert_full_and_trim``。

未来若有更明确的"音频工具"模块，可整体迁移到 ``services/audio_utils.py``，
本文件作为薄壳重新导出即可。
"""
from __future__ import annotations

import logging
import os
import struct
import subprocess
import tempfile

logger = logging.getLogger(__name__)

_SAMPLE_RATE = 16000
_CHANNELS = 1
_BITS = 16
_BYTES_PER_SAMPLE = _BITS // 8 * _CHANNELS


def _normalize_audio_format(audio_format: str | None) -> str:
    value = (audio_format or "").strip().lower()
    if value in {"pcm", "pcm_s16le", "s16le"}:
        return "pcm_s16le"
    return value


def _pcm_to_wav(
    audio_bytes: bytes,
    *,
    sample_rate: int = _SAMPLE_RATE,
    channels: int = _CHANNELS,
    bits_per_sample: int = _BITS,
) -> bytes | None:
    """裸 PCM s16le 字节加 44 字节 WAV 头，得到合法 RIFF/WAVE 文件。"""
    if not audio_bytes:
        return None
    bytes_per_sample = max(1, channels) * max(1, bits_per_sample // 8)
    byte_rate = max(1, sample_rate) * bytes_per_sample
    header = bytearray(44)
    header[0:4] = b"RIFF"
    struct.pack_into("<I", header, 4, 36 + len(audio_bytes))
    header[8:12] = b"WAVE"
    header[12:16] = b"fmt "
    struct.pack_into("<I", header, 16, 16)
    struct.pack_into("<H", header, 20, 1)
    struct.pack_into("<H", header, 22, channels)
    struct.pack_into("<I", header, 24, sample_rate)
    struct.pack_into("<I", header, 28, byte_rate)
    struct.pack_into("<H", header, 32, bytes_per_sample)
    struct.pack_into("<H", header, 34, bits_per_sample)
    header[36:40] = b"data"
    struct.pack_into("<I", header, 40, len(audio_bytes))
    return bytes(header) + audio_bytes


def _ensure_wav(
    audio_bytes: bytes,
    *,
    audio_format: str | None = None,
    sample_rate: int = _SAMPLE_RATE,
    channels: int = _CHANNELS,
    bits_per_sample: int = _BITS,
) -> bytes | None:
    """Convert any audio container (WebM/Ogg/MP3) to 16 kHz mono WAV via ffmpeg."""
    if not audio_bytes or len(audio_bytes) < 100:
        pcm_format = _normalize_audio_format(audio_format)
        if pcm_format == "pcm_s16le" and audio_bytes:
            return _pcm_to_wav(
                audio_bytes,
                sample_rate=sample_rate,
                channels=channels,
                bits_per_sample=bits_per_sample,
            )
        return None
    pcm_format = _normalize_audio_format(audio_format)
    if pcm_format == "pcm_s16le":
        return _pcm_to_wav(
            audio_bytes,
            sample_rate=sample_rate,
            channels=channels,
            bits_per_sample=bits_per_sample,
        )
    head = audio_bytes[:12]
    if head.startswith(b"RIFF") and len(audio_bytes) > 44:
        return audio_bytes
    ext = _normalize_audio_format(audio_format) or "webm"
    if ext not in {"webm", "ogg", "mp3", "wav", "m4a", "aac", "flac"}:
        ext = "webm"
    if head.startswith(b"OggS"):
        ext = "ogg"
    elif head[:2] == b"\xff\xfb" or head[:2] == b"\xff\xf3":
        ext = "mp3"
    in_fd, in_path = tempfile.mkstemp(suffix=f".{ext}")
    out_path = in_path.rsplit(".", 1)[0] + ".wav"
    try:
        with os.fdopen(in_fd, "wb") as f:
            f.write(audio_bytes)
        result = subprocess.run(
            ["ffmpeg", "-y", "-i", in_path, "-ar", "16000", "-ac", "1", "-f", "wav", out_path],
            capture_output=True, timeout=30,
        )
        if result.returncode != 0:
            logger.warning(
                "ffmpeg 转换失败 (rc=%d, input=%d bytes .%s): %s",
                result.returncode, len(audio_bytes), ext,
                result.stderr[-500:].decode(errors="replace"),
            )
            return None
        with open(out_path, "rb") as f:
            return f.read()
    except Exception as e:
        logger.warning("wav 转换异常: %s", e)
        return None
    finally:
        for p in (in_path, out_path):
            if os.path.isfile(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass


def _find_wav_data(wav_bytes: bytes) -> tuple[int, int, int]:
    """Locate the 'data' sub-chunk in a WAV file.

    Returns ``(data_offset, data_size, byte_rate)`` where *data_offset*
    is the byte position where PCM samples begin.  Returns ``(0, 0, 0)``
    on any parse failure.
    """
    if not wav_bytes or len(wav_bytes) < 44:
        return 0, 0, 0
    if wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        return 0, 0, 0
    byte_rate = struct.unpack_from("<I", wav_bytes, 28)[0]
    if byte_rate == 0:
        return 0, 0, 0
    pos = 12
    limit = len(wav_bytes) - 8
    while pos < limit:
        chunk_id = wav_bytes[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", wav_bytes, pos + 4)[0]
        if chunk_id == b"data":
            return pos + 8, chunk_size, byte_rate
        pos += 8 + chunk_size
        if chunk_size & 1:
            pos += 1
    return 0, 0, 0


def wav_duration_ms(wav_bytes: bytes) -> int:
    """Read duration in ms from a WAV file by locating the 'data' chunk."""
    _, data_size, byte_rate = _find_wav_data(wav_bytes)
    if byte_rate == 0:
        return 0
    return int(data_size * 1000 / byte_rate)


def _trim_wav(wav_bytes: bytes, start_ms: int, end_ms: int = 0) -> bytes | None:
    """Return a sub-range [start_ms, end_ms) of a WAV as a clean 44-byte-header WAV.

    If *end_ms* <= 0 or >= total duration, trim only from the start.
    """
    if not wav_bytes or len(wav_bytes) < 44 or start_ms < 0:
        return wav_bytes
    data_offset, old_data_size, byte_rate = _find_wav_data(wav_bytes)
    if data_offset == 0 or byte_rate == 0:
        return wav_bytes
    total_ms = int(old_data_size * 1000 / byte_rate)

    start_ms = min(start_ms, total_ms)
    if end_ms <= 0 or end_ms > total_ms:
        end_ms = total_ms
    if start_ms >= end_ms:
        return None

    start_byte = int(start_ms / 1000 * _SAMPLE_RATE) * _BYTES_PER_SAMPLE
    end_byte = int(end_ms / 1000 * _SAMPLE_RATE) * _BYTES_PER_SAMPLE
    new_data = wav_bytes[data_offset + start_byte : data_offset + end_byte]
    if not new_data:
        return None

    new_data_size = len(new_data)
    header = bytearray(36 + 8)
    header[0:4] = b"RIFF"
    struct.pack_into("<I", header, 4, 36 + new_data_size)
    header[8:12] = b"WAVE"
    header[12:16] = b"fmt "
    struct.pack_into("<I", header, 16, 16)
    struct.pack_into("<H", header, 20, 1)
    struct.pack_into("<H", header, 22, _CHANNELS)
    struct.pack_into("<I", header, 24, _SAMPLE_RATE)
    struct.pack_into("<I", header, 28, _SAMPLE_RATE * _BYTES_PER_SAMPLE)
    struct.pack_into("<H", header, 32, _BYTES_PER_SAMPLE)
    struct.pack_into("<H", header, 34, _BITS)
    header[36:40] = b"data"
    struct.pack_into("<I", header, 40, new_data_size)
    return bytes(header) + new_data


def slice_wav_by_ms(wav_bytes: bytes, start_ms: int, end_ms: int = 0) -> bytes | None:
    """Extract `[start_ms, end_ms)` from a WAV; `end_ms` <= 0 means until EOF."""
    return _trim_wav(wav_bytes, start_ms, end_ms)


def convert_full_and_trim(
    full_audio_bytes: bytes,
    trim_start_ms: int = 0,
    trim_end_ms: int = 0,
    *,
    audio_format: str | None = None,
    sample_rate: int = _SAMPLE_RATE,
    channels: int = _CHANNELS,
    bits_per_sample: int = _BITS,
) -> tuple[bytes | None, int]:
    """Convert a complete audio container to WAV; return (trimmed_wav, total_duration_ms).

    *full_audio_bytes* must be a complete container (e.g. a full WebM stream
    from the first EBML header) so that ffmpeg can decode it correctly.
    The returned WAV is trimmed to [trim_start_ms, trim_end_ms).
    If *trim_end_ms* <= 0, trim from start to the end of audio.
    *total_duration_ms* is the duration of the entire (un-trimmed) stream.
    """
    full_wav = _ensure_wav(
        full_audio_bytes,
        audio_format=audio_format,
        sample_rate=sample_rate,
        channels=channels,
        bits_per_sample=bits_per_sample,
    )
    if not full_wav:
        return None, 0
    total_ms = wav_duration_ms(full_wav)
    if trim_start_ms > 0 or (0 < trim_end_ms < total_ms):
        trimmed = _trim_wav(full_wav, trim_start_ms, trim_end_ms)
        return trimmed, total_ms
    return full_wav, total_ms
