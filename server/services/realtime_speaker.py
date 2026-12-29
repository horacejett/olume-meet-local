"""Realtime speaker diarization helpers."""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
from typing import Any

logger = logging.getLogger(__name__)

try:
    import urllib3

    _http_pool = urllib3.PoolManager(num_pools=2, maxsize=4, retries=False)
except ImportError:
    _http_pool = None


DEFAULT_MATCH_THRESHOLD = float(os.getenv("SPEAKER_MATCH_THRESHOLD", "0.68"))
DEFAULT_TURN_PADDING_MS = 250
DEFAULT_ASSIGN_AMBIGUITY_GAP_MS = 80
MIN_SEGMENT_MS_FOR_NEW_SPEAKER = 1500


class SpeakerEmbeddingError(RuntimeError):
    """Raised when speaker embedding extraction fails or returns no usable vector."""


def _post_json(url: str, payload: dict[str, Any], timeout: int = 25) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    if _http_pool is not None:
        resp = _http_pool.request(
            "POST",
            url,
            body=body,
            headers={"Content-Type": "application/json"},
            timeout=float(timeout),
        )
        raw = resp.data.decode("utf-8")
        return json.loads(raw) if raw else {}
    from urllib import request as _urllib_request

    req = _urllib_request.Request(url=url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    with _urllib_request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


# 未命中预录声纹时的占位发言人名：天干（甲乙丙丁戊己庚辛壬癸）。
# 仅当声纹未命中时使用；命中的发言人会被替换为真实姓名。
HEAVENLY_STEMS = "甲乙丙丁戊己庚辛壬癸"


def speaker_label(index: int) -> str:
    """按序号返回占位发言人名：甲、乙、丙…；超过 10 人时循环并加序号保证唯一。"""
    i = max(0, int(index))
    stem = HEAVENLY_STEMS[i % len(HEAVENLY_STEMS)]
    cycle = i // len(HEAVENLY_STEMS)
    return f"{stem}{cycle + 1}" if cycle else stem


def speaker_index(speaker_id: str) -> int | None:
    matched = re.search(r"(\d+)$", str(speaker_id or ""))
    if not matched:
        return None
    try:
        return int(matched.group(1))
    except (TypeError, ValueError):
        return None


def _embedding_list(value: Any) -> list[float]:
    if value is None:
        return []
    raw = value.tolist() if hasattr(value, "tolist") else value
    if not isinstance(raw, (list, tuple)):
        return []
    # FunASR cam++ may return 2D arrays like [[0.1, 0.2, ...]]; flatten to 1D.
    if raw and isinstance(raw[0], (list, tuple)):
        raw = raw[0]
    cleaned: list[float] = []
    for item in raw:
        try:
            cleaned.append(float(item))
        except (TypeError, ValueError):
            return []
    return cleaned if cleaned else []


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return -1.0
    left_norm = math.sqrt(sum(v * v for v in left))
    right_norm = math.sqrt(sum(v * v for v in right))
    if left_norm <= 0 or right_norm <= 0:
        return -1.0
    dot = sum(a * b for a, b in zip(left, right))
    return dot / (left_norm * right_norm)


def blend_embeddings(
    base: list[float],
    incoming: list[float],
    *,
    base_weight: int,
    incoming_weight: int,
) -> list[float]:
    if not base:
        return list(incoming)
    if not incoming or len(base) != len(incoming):
        return list(base)
    total_weight = max(1, int(base_weight)) + max(1, int(incoming_weight))
    return [
        ((base[idx] * max(1, int(base_weight))) + (incoming[idx] * max(1, int(incoming_weight)))) / total_weight
        for idx in range(len(base))
    ]


def _normalize_segments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        start_ms = int(row.get("start_ms") or row.get("startMs") or row.get("start") or 0)
        end_ms = int(row.get("end_ms") or row.get("endMs") or row.get("end") or (start_ms + 3000))
        if end_ms < start_ms:
            end_ms = start_ms

        local_speaker_id = str(row.get("speaker_id") or row.get("speakerId") or "")
        if not local_speaker_id:
            spk_val = row.get("spk")
            if spk_val is not None:
                local_speaker_id = f"spk_{int(spk_val)}"
            else:
                local_speaker_id = f"spk_local_{idx}"

        speaker = str(row.get("speaker") or "")
        if not speaker:
            order = speaker_index(local_speaker_id)
            speaker = speaker_label(order if order is not None else idx)

        seg: dict[str, Any] = {
            "start_ms": start_ms,
            "end_ms": end_ms,
            "local_speaker_id": local_speaker_id,
            "speaker_id": local_speaker_id,
            "speaker": speaker,
        }
        emb = _embedding_list(row.get("spk_embedding"))
        if emb:
            seg["spk_embedding"] = emb
        result.append(seg)
    return result


def backfill_diarization_segment_embeddings(
    window_wav: bytes,
    segments: list[dict[str, Any]],
    *,
    timeline_base_ms: int,
    min_slice_ms: int = 500,
) -> dict[str, Any]:
    """Per-segment embedding backfill for segments still lacking embeddings.

    After the ``/diarize`` endpoint now extracts per-segment embeddings and
    runs AHC clustering, most segments will already have embeddings.  This
    function serves as a safety net for segments that failed extraction
    (e.g. too short, transient errors).
    """
    diagnostics: dict[str, Any] = {
        "segmentCount": len(segments or []),
        "rawEmbeddedSegments": 0,
        "backfilledSegments": 0,
        "missingSegments": 0,
        "errors": [],
    }
    if not window_wav or not segments:
        return diagnostics
    from services.realtime_asr import slice_wav_by_ms, wav_duration_ms  # noqa: PLC0415

    total_ms = wav_duration_ms(window_wav)
    if total_ms <= 0:
        diagnostics["missingSegments"] = len(segments)
        diagnostics["errors"].append("window_wav has no measurable duration")
        return diagnostics

    for seg in segments:
        if _embedding_list(seg.get("spk_embedding")):
            diagnostics["rawEmbeddedSegments"] = int(diagnostics["rawEmbeddedSegments"]) + 1
            continue

        start_ms = int(seg.get("start_ms") or 0)
        end_ms = int(seg.get("end_ms") or start_ms)
        if (end_ms - start_ms) < min_slice_ms:
            continue

        rel_s = max(0, min(start_ms - timeline_base_ms, total_ms))
        rel_e = max(rel_s, min(end_ms - timeline_base_ms, total_ms))
        if rel_e <= rel_s:
            continue

        chunk = slice_wav_by_ms(window_wav, rel_s, rel_e)
        if not chunk or len(chunk) < 100:
            continue

        try:
            emb = extract_speaker_embedding(chunk)
        except SpeakerEmbeddingError as exc:
            diagnostics["errors"].append(
                f"embedding backfill failed [{start_ms}-{end_ms}]: {exc}"
            )
            continue
        if emb:
            seg["spk_embedding"] = emb
            diagnostics["backfilledSegments"] = int(diagnostics["backfilledSegments"]) + 1

    diagnostics["missingSegments"] = sum(
        1 for seg in segments if not _embedding_list(seg.get("spk_embedding"))
    )
    return diagnostics


def _concat_wav_chunks(chunks: list[bytes]) -> bytes:
    """Concatenate multiple PCM WAV byte buffers (same format) into one."""
    if not chunks:
        return b""
    if len(chunks) == 1:
        return chunks[0]
    import struct
    first = chunks[0]
    if len(first) < 44 or first[:4] != b"RIFF":
        return first
    header = bytearray(first[:44])
    data_parts = [c[44:] for c in chunks]
    total_data = sum(len(d) for d in data_parts)
    struct.pack_into("<I", header, 4, 36 + total_data)
    struct.pack_into("<I", header, 40, total_data)
    return bytes(header) + b"".join(data_parts)


def call_speaker_diarization(
    audio_bytes: bytes,
    base_offset_ms: int = 0,
    timeout: int = 25,
    window_duration_ms: int | None = None,
) -> list[dict[str, Any]]:
    """Call FunASR + ERes2NetV2 for speaker diarization with retry on failure."""
    endpoint = (os.getenv("REALTIME_DIARIZATION_ENDPOINT") or "http://127.0.0.1:10095/diarize").strip()
    if window_duration_ms is None:
        sample_rate = 16000
        bytes_per_sample = 2
        window_duration_ms = max(2000, len(audio_bytes) * 1000 // (sample_rate * bytes_per_sample))
    payload: dict[str, Any] = {
        "audio_base64": base64.b64encode(audio_bytes).decode("utf-8"),
        "sample_rate": 16000,
        "language": "zh",
        "window_duration_ms": window_duration_ms,
    }

    last_err: Exception | None = None
    for attempt in range(2):
        try:
            data = _post_json(endpoint, payload, timeout=timeout)
            if data.get("error"):
                logger.warning(
                    "[diarize] attempt %d/2 returned error: %s", attempt + 1, data["error"],
                )
                last_err = RuntimeError(str(data["error"]))
                if attempt == 0:
                    continue
                return []
            rows = data.get("segments") or data.get("data") or data.get("results") or []
            if not isinstance(rows, list):
                return []
            segments = _normalize_segments(rows)
            for seg in segments:
                seg["start_ms"] += base_offset_ms
                seg["end_ms"] += base_offset_ms
            return segments
        except Exception as exc:
            last_err = exc
            logger.warning("[diarize] attempt %d/2 failed: %s", attempt + 1, exc)
            if attempt == 0:
                continue

    logger.warning("说话人分离失败 (2 attempts): %s", last_err)
    return []


def match_segment_to_canonical(
    segment_embedding: list[float],
    registry: list[dict[str, Any]],
    *,
    threshold: float = DEFAULT_MATCH_THRESHOLD,
) -> tuple[dict[str, Any] | None, float]:
    """Match a single diarization segment's embedding against the canonical speaker registry.

    Returns (best_matching_state, score).  (None, -1.0) when no match.
    """
    if not segment_embedding:
        return None, -1.0

    best_state: dict[str, Any] | None = None
    best_score = -1.0
    for state in registry:
        if state.get("merged_into_speaker_id"):
            continue
        state_emb = _embedding_list(state.get("embedding"))
        if not state_emb:
            continue
        score = _cosine_similarity(state_emb, segment_embedding)
        if score > best_score:
            best_score = score
            best_state = state

    if best_state is not None and best_score >= threshold:
        return best_state, best_score
    return None, best_score


def assign_speaker_to_segment(
    start_ms: int,
    end_ms: int,
    speaker_segments: list[dict[str, Any]],
    *,
    padding_ms: int = DEFAULT_TURN_PADDING_MS,
    ambiguity_gap_ms: int = DEFAULT_ASSIGN_AMBIGUITY_GAP_MS,
    fallback_nearest: bool = False,
) -> dict[str, str] | None:
    overlaps: list[tuple[int, dict[str, Any]]] = []
    for seg in speaker_segments:
        seg_start = max(0, int(seg.get("start_ms") or 0) - padding_ms)
        seg_end = int(seg.get("end_ms") or seg.get("start_ms") or 0) + padding_ms
        overlap_start = max(int(start_ms), seg_start)
        overlap_end = min(int(end_ms), seg_end)
        overlap = max(0, overlap_end - overlap_start)
        if overlap > 0:
            overlaps.append((overlap, seg))

    if overlaps:
        overlaps.sort(key=lambda item: item[0], reverse=True)
        best_overlap, best_seg = overlaps[0]
        if len(overlaps) > 1:
            second_overlap, second_seg = overlaps[1]
            best_id = str(best_seg.get("speaker_id") or best_seg.get("local_speaker_id") or "")
            second_id = str(second_seg.get("speaker_id") or second_seg.get("local_speaker_id") or "")
            if best_id != second_id and abs(best_overlap - second_overlap) <= ambiguity_gap_ms:
                if not fallback_nearest:
                    return None
        speaker_id = str(best_seg.get("speaker_id") or "").strip()
        speaker = str(best_seg.get("speaker") or "").strip()
        if speaker_id and speaker:
            return {"speaker_id": speaker_id, "speaker": speaker}

    if not fallback_nearest or not speaker_segments:
        return None

    mid = (start_ms + end_ms) // 2
    nearest = min(
        speaker_segments,
        key=lambda seg: min(
            abs(mid - int(seg.get("start_ms") or 0)),
            abs(mid - int(seg.get("end_ms") or seg.get("start_ms") or 0)),
        ),
    )
    speaker_id = str(nearest.get("speaker_id") or "").strip()
    speaker = str(nearest.get("speaker") or "").strip()
    if not speaker_id or not speaker:
        return None
    return {"speaker_id": speaker_id, "speaker": speaker}


def extract_speaker_embedding(audio_bytes: bytes, timeout: int = 25) -> list[float]:
    """Extract a speaker embedding via ERes2NetV2 (served by funasr_server)."""
    endpoint_base = (os.getenv("REALTIME_DIARIZATION_ENDPOINT") or "http://127.0.0.1:10095/diarize").strip()
    endpoint = endpoint_base.rsplit("/", 1)[0] + "/speaker/embedding"
    payload = {"audio_base64": base64.b64encode(audio_bytes).decode("utf-8")}
    try:
        data = _post_json(endpoint, payload, timeout=timeout)
    except Exception as exc:
        raise SpeakerEmbeddingError(str(exc)) from exc

    if not isinstance(data, dict):
        raise SpeakerEmbeddingError("speaker embedding endpoint returned invalid payload")
    if data.get("error"):
        raise SpeakerEmbeddingError(str(data.get("error")))
    embedding = _embedding_list(data.get("embedding"))
    if not embedding:
        raise SpeakerEmbeddingError("speaker embedding endpoint returned empty embedding")
    return embedding
