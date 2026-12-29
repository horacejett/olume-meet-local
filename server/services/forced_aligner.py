"""Forced alignment via Qwen3-ForcedAligner-0.6B.

Provides precise character / word-level timestamps by aligning
a reference transcription against the source audio.

If FORCED_ALIGNER_ENDPOINT is not configured the functions return
empty results gracefully — the system falls back to chunk-position
timestamps.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import subprocess
import tempfile
from typing import Any

logger = logging.getLogger(__name__)

try:
    import urllib3
    _http_pool = urllib3.PoolManager(num_pools=2, maxsize=4, retries=False)
except ImportError:
    _http_pool = None


def _ensure_wav(audio_bytes: bytes) -> bytes | None:
    if not audio_bytes or len(audio_bytes) < 100:
        return None
    head = audio_bytes[:12]
    if head.startswith(b"RIFF") and len(audio_bytes) > 44:
        return audio_bytes
    ext = "webm"
    if head.startswith(b"OggS"):
        ext = "ogg"
    in_fd, in_path = tempfile.mkstemp(suffix=f".{ext}")
    out_path = in_path.rsplit(".", 1)[0] + ".wav"
    try:
        with os.fdopen(in_fd, "wb") as f:
            f.write(audio_bytes)
        subprocess.run(
            ["ffmpeg", "-y", "-i", in_path, "-ar", "16000", "-ac", "1", "-f", "wav", out_path],
            capture_output=True, timeout=15, check=True,
        )
        with open(out_path, "rb") as f:
            return f.read()
    except Exception:
        return None
    finally:
        for p in (in_path, out_path):
            if os.path.isfile(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass


def _post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    body = json.dumps(payload).encode()
    if _http_pool:
        resp = _http_pool.request(
            "POST", url, body=body,
            headers={"Content-Type": "application/json"},
            timeout=float(timeout),
        )
        return json.loads(resp.data.decode()) if resp.data else {}
    from urllib import request as _req
    req = _req.Request(url=url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with _req.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if raw else {}


def _aligner_endpoint() -> str:
    return (os.getenv("FORCED_ALIGNER_ENDPOINT") or "").strip()


def _compact_text_with_index(text: str) -> tuple[str, list[int]]:
    compact_chars: list[str] = []
    raw_indices: list[int] = []
    for idx, ch in enumerate(str(text or "")):
        if ch.isspace():
            continue
        compact_chars.append(ch)
        raw_indices.append(idx)
    return "".join(compact_chars), raw_indices


def _locate_alignment_span(
    alignment: list[dict[str, Any]],
    aligned_chars: str,
    content: str,
    cursor: int = 0,
) -> tuple[int, int, int] | None:
    compact, _ = _compact_text_with_index(content)
    if not alignment or not compact:
        return None

    search_from = max(0, cursor - 10)
    pos = aligned_chars.find(compact, search_from)
    if pos < 0 and search_from != 0:
        pos = aligned_chars.find(compact)
    if pos < 0:
        return None

    end = min(pos + len(compact), len(alignment))
    if end <= pos:
        return None
    return pos, end, end


def _raw_cut_from_compact_index(raw_text: str, raw_index_map: list[int], compact_index: int) -> int:
    if compact_index <= 0:
        return 0
    if compact_index >= len(raw_index_map):
        return len(raw_text)
    return raw_index_map[compact_index]


def _pick_split_index(
    aligned_slice: list[dict[str, Any]],
    boundary_ms: int,
    *,
    min_idx: int,
    max_idx: int,
) -> int:
    if not aligned_slice:
        return min_idx
    min_idx = max(1, min_idx)
    max_idx = min(len(aligned_slice) - 1, max_idx)
    if min_idx > max_idx:
        return min_idx

    best_idx = min_idx
    best_score: int | None = None
    for idx in range(min_idx, max_idx + 1):
        left = aligned_slice[idx - 1]
        right = aligned_slice[idx]
        left_end = int(left.get("end_ms") or left.get("start_ms") or boundary_ms)
        right_start = int(right.get("start_ms") or right.get("end_ms") or boundary_ms)
        pivot_ms = (left_end + right_start) // 2 if right_start >= left_end else left_end
        score = abs(pivot_ms - boundary_ms)
        if best_score is None or score < best_score:
            best_idx = idx
            best_score = score
        if left_end <= boundary_ms <= right_start:
            best_idx = idx
            break
    return best_idx


def _build_split_parts(
    segment: dict[str, Any],
    compact_text: str,
    raw_index_map: list[int],
    compact_cuts: list[int],
    time_spans: list[tuple[int, int]],
) -> list[dict[str, Any]]:
    raw_text = str(segment.get("content") or "")
    compact_bounds = [0, *compact_cuts, len(compact_text)]
    parts: list[dict[str, Any]] = []
    for idx in range(len(compact_bounds) - 1):
        compact_start = compact_bounds[idx]
        compact_end = compact_bounds[idx + 1]
        raw_start = _raw_cut_from_compact_index(raw_text, raw_index_map, compact_start)
        raw_end = _raw_cut_from_compact_index(raw_text, raw_index_map, compact_end)
        text = raw_text[raw_start:raw_end].strip()
        if not text:
            continue
        start_ms, end_ms = time_spans[idx]
        part = dict(segment)
        part["content"] = text
        part["start_ms"] = int(start_ms)
        part["end_ms"] = max(int(start_ms), int(end_ms))
        parts.append(part)
    return parts or [dict(segment)]


def _split_segment_by_ratio(
    segment: dict[str, Any],
    split_points_ms: list[int],
) -> list[dict[str, Any]]:
    raw_text = str(segment.get("content") or "")
    compact_text, raw_index_map = _compact_text_with_index(raw_text)
    start_ms = int(segment.get("start_ms") or 0)
    end_ms = max(start_ms, int(segment.get("end_ms") or start_ms))
    valid_points = sorted({int(point) for point in split_points_ms if start_ms < int(point) < end_ms})
    if not valid_points or len(compact_text) < 2:
        return [dict(segment)]

    total_ms = max(1, end_ms - start_ms)
    compact_cuts: list[int] = []
    previous = 0
    for idx, point in enumerate(valid_points):
        remaining = len(valid_points) - idx
        estimate = int(round(((point - start_ms) / total_ms) * len(compact_text)))
        min_idx = previous + 1
        max_idx = len(compact_text) - remaining
        cut = max(min_idx, min(estimate, max_idx))
        compact_cuts.append(cut)
        previous = cut

    time_bounds = [start_ms, *valid_points, end_ms]
    time_spans = [(time_bounds[idx], time_bounds[idx + 1]) for idx in range(len(time_bounds) - 1)]
    return _build_split_parts(segment, compact_text, raw_index_map, compact_cuts, time_spans)


def call_forced_aligner(
    audio_bytes: bytes,
    text: str,
    base_offset_ms: int = 0,
) -> list[dict[str, Any]]:
    """Call Qwen3-ForcedAligner-0.6B for character-level alignment.

    Returns ``[{"char": "X", "start_ms": int, "end_ms": int}, ...]``
    or ``[]`` when the aligner is unavailable / fails.
    """
    endpoint = _aligner_endpoint()
    if not endpoint:
        return []

    wav_bytes = _ensure_wav(audio_bytes)
    if not wav_bytes or not text.strip():
        return []

    audio_b64 = base64.b64encode(wav_bytes).decode()
    payload = {
        "audio_base64": audio_b64,
        "text": text.strip(),
        "language": "zh",
    }

    try:
        data = _post_json(endpoint, payload, timeout=30)
        raw_items = (
            data.get("alignment")
            or data.get("words")
            or data.get("characters")
            or data.get("timestamps")
            or []
        )
        result: list[dict[str, Any]] = []
        for item in raw_items:
            char = str(item.get("char") or item.get("word") or item.get("text") or "")
            start = float(item.get("start") or item.get("start_time") or 0)
            end = float(item.get("end") or item.get("end_time") or start)
            result.append({
                "char": char,
                "start_ms": base_offset_ms + int(start * 1000),
                "end_ms": base_offset_ms + int(end * 1000),
            })
        return result
    except Exception as e:
        logger.warning("强制对齐调用失败: %s", e)
        return []


def align_segments_timestamps(
    alignment: list[dict[str, Any]],
    segments: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Map character-level alignment onto higher-level text segments.

    *alignment*: ``[{"char", "start_ms", "end_ms"}, ...]``
    *segments*:  ``[{"content", "start_ms", "end_ms"}, ...]``

    Returns a copy of *segments* with ``start_ms`` / ``end_ms`` refined.
    """
    if not alignment or not segments:
        return segments

    aligned_chars = "".join(str(a.get("char") or "") for a in alignment)
    result: list[dict[str, Any]] = []
    cursor = 0

    for seg in segments:
        compact, _ = _compact_text_with_index(str(seg.get("content") or ""))
        if not compact:
            result.append(dict(seg))
            continue

        located = _locate_alignment_span(alignment, aligned_chars, str(seg.get("content") or ""), cursor)
        if located is not None:
            pos, end, cursor = located
            start_ms = alignment[pos]["start_ms"]
            end_idx = max(pos, end - 1)
            end_ms = alignment[end_idx]["end_ms"]
        else:
            safe_idx = min(cursor, len(alignment) - 1)
            start_ms = alignment[safe_idx]["start_ms"] if alignment else int(seg.get("start_ms") or 0)
            end_idx = min(cursor + len(compact) - 1, len(alignment) - 1)
            end_ms = alignment[end_idx]["end_ms"] if alignment else int(seg.get("end_ms") or start_ms)
            cursor = end_idx + 1

        updated = dict(seg)
        updated["start_ms"] = start_ms
        updated["end_ms"] = max(start_ms, end_ms)
        result.append(updated)

    return result


def split_segment_by_boundaries(
    segment: dict[str, Any],
    split_points_ms: list[int],
    *,
    alignment: list[dict[str, Any]] | None = None,
    cursor: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    """Split one segment on boundary timestamps, preferring char-level alignment.

    Returns ``(parts, next_cursor)`` where *parts* preserves the original content
    order and *next_cursor* can be fed to the next call for efficient alignment
    scanning on combined text.
    """
    start_ms = int(segment.get("start_ms") or 0)
    end_ms = max(start_ms, int(segment.get("end_ms") or start_ms))
    valid_points = sorted({int(point) for point in split_points_ms if start_ms < int(point) < end_ms})
    if not valid_points:
        return [dict(segment)], cursor

    raw_text = str(segment.get("content") or "")
    compact_text, raw_index_map = _compact_text_with_index(raw_text)
    if len(compact_text) < 2:
        return [dict(segment)], cursor

    if not alignment:
        return _split_segment_by_ratio(segment, valid_points), cursor

    aligned_chars = "".join(str(item.get("char") or "") for item in alignment)
    located = _locate_alignment_span(alignment, aligned_chars, raw_text, cursor)
    if located is None:
        return _split_segment_by_ratio(segment, valid_points), cursor

    pos, end, next_cursor = located
    aligned_slice = alignment[pos:end]
    if len(aligned_slice) != len(compact_text):
        return _split_segment_by_ratio(segment, valid_points), next_cursor

    compact_cuts: list[int] = []
    previous = 0
    for idx, point in enumerate(valid_points):
        remaining = len(valid_points) - idx
        cut = _pick_split_index(
            aligned_slice,
            point,
            min_idx=previous + 1,
            max_idx=len(compact_text) - remaining,
        )
        compact_cuts.append(cut)
        previous = cut

    compact_bounds = [0, *compact_cuts, len(compact_text)]
    time_spans = [
        (
            int(aligned_slice[compact_bounds[idx]].get("start_ms") or start_ms),
            int(aligned_slice[compact_bounds[idx + 1] - 1].get("end_ms") or end_ms),
        )
        for idx in range(len(compact_bounds) - 1)
    ]
    return _build_split_parts(segment, compact_text, raw_index_map, compact_cuts, time_spans), next_cursor
