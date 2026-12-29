"""Transcript chunking utilities shared by summary and QA flows."""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class TranscriptChunk:
    index: int
    rows: list[dict]
    start_ms: int
    end_ms: int
    segment_start_id: int | None
    segment_end_id: int | None
    char_count: int
    content_hash: str
    overlap_prefix_count: int = 0

    def to_manifest(self) -> dict:
        return {
            "chunk_index": self.index,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "segment_start_id": self.segment_start_id,
            "segment_end_id": self.segment_end_id,
            "char_count": self.char_count,
            "content_hash": self.content_hash,
            "overlap_prefix_count": self.overlap_prefix_count,
            "row_count": len(self.rows),
        }


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _row_segment_id(row: dict) -> int | None:
    for key in ("id", "segment_id", "segmentId"):
        raw = row.get(key)
        if raw is None:
            continue
        if isinstance(raw, str) and raw.startswith("tr_"):
            raw = raw[3:]
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


def _row_start_ms(row: dict) -> int:
    return _safe_int(row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or row.get("offsetMs"))


def _row_end_ms(row: dict) -> int:
    start_ms = _row_start_ms(row)
    return _safe_int(row.get("end_ms") or row.get("endMs") or start_ms)


def row_text(row: dict) -> str:
    content = str(row.get("content") or row.get("text") or "").strip()
    speaker = str(row.get("speaker") or row.get("speaker_id") or "").strip()
    if speaker:
        return f"{speaker}: {content}"
    return content


def row_char_size(row: dict) -> int:
    return len(row_text(row)) + 1


def _is_semantic_boundary(prev_row: dict | None, current_row: dict) -> bool:
    if not prev_row:
        return True
    prev_speaker = str(prev_row.get("speaker") or prev_row.get("speaker_id") or "").strip()
    curr_speaker = str(current_row.get("speaker") or current_row.get("speaker_id") or "").strip()
    if prev_speaker and curr_speaker and prev_speaker != curr_speaker:
        return True

    prev_text = str(prev_row.get("content") or prev_row.get("text") or "").rstrip()
    if prev_text.endswith(("。", "！", "？", "；", ".", "!", "?", ";")):
        return True

    prev_end = _row_end_ms(prev_row)
    curr_start = _row_start_ms(current_row)
    return bool(curr_start and prev_end and curr_start - prev_end >= 1500)


def _build_overlap_rows(chunk_rows: list[dict], overlap_chars: int) -> list[dict]:
    if overlap_chars <= 0 or len(chunk_rows) <= 1:
        return []
    carry: list[dict] = []
    carry_size = 0
    for row in reversed(chunk_rows):
        row_size = row_char_size(row)
        if carry and carry_size + row_size > overlap_chars:
            break
        carry.append(row)
        carry_size += row_size
    if not carry:
        return [chunk_rows[-1]]
    carry.reverse()
    return carry


def _chunk_hash(rows: Iterable[dict]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        segment_id = _row_segment_id(row)
        digest.update(str(segment_id or "").encode("utf-8"))
        digest.update(b"\0")
        digest.update(row_text(row).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(_row_start_ms(row)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(_row_end_ms(row)).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _make_chunk(index: int, rows: list[dict], overlap_prefix_count: int = 0) -> TranscriptChunk:
    non_overlap_rows = rows[overlap_prefix_count:] or rows
    segment_ids = [_row_segment_id(row) for row in non_overlap_rows]
    segment_ids = [item for item in segment_ids if item is not None]
    start_ms_values = [_row_start_ms(row) for row in non_overlap_rows]
    end_ms_values = [_row_end_ms(row) for row in non_overlap_rows]
    return TranscriptChunk(
        index=index,
        rows=list(rows),
        start_ms=min(start_ms_values) if start_ms_values else 0,
        end_ms=max(end_ms_values) if end_ms_values else 0,
        segment_start_id=min(segment_ids) if segment_ids else None,
        segment_end_id=max(segment_ids) if segment_ids else None,
        char_count=sum(row_char_size(row) for row in rows),
        content_hash=_chunk_hash(rows),
        overlap_prefix_count=overlap_prefix_count,
    )


def build_transcript_chunks(
    rows: list[dict],
    *,
    target_chars: int | None = None,
    max_chars: int | None = None,
    overlap_ratio: float | None = None,
) -> list[TranscriptChunk]:
    """Build stable transcript chunks with semantic boundaries and light overlap."""
    clean_rows = [row for row in rows if str(row.get("content") or row.get("text") or "").strip()]
    if not clean_rows:
        return []

    raw_target = int(target_chars or os.getenv("SUMMARY_CHUNK_TARGET_CHARS") or "4000")
    target_floor = 100 if target_chars is not None else 800
    target = max(target_floor, raw_target)
    raw_max = int(max_chars or os.getenv("SUMMARY_CHUNK_MAX_CHARS") or "6000")
    hard_max = max(target + 50, raw_max)
    ratio = overlap_ratio
    if ratio is None:
        ratio = float(os.getenv("SUMMARY_CHUNK_OVERLAP_RATIO") or "0.12")
    overlap_chars = max(0, int(target * max(0.0, min(0.3, ratio))))

    chunks: list[TranscriptChunk] = []
    cursor: list[dict] = []
    current_size = 0
    overlap_prefix_count = 0
    prev_row: dict | None = None

    def _flush() -> None:
        nonlocal cursor, current_size, overlap_prefix_count
        if not cursor:
            return
        chunks.append(_make_chunk(len(chunks), cursor, overlap_prefix_count=overlap_prefix_count))
        overlap_rows = _build_overlap_rows(cursor, overlap_chars)
        cursor = list(overlap_rows)
        overlap_prefix_count = len(cursor)
        current_size = sum(row_char_size(item) for item in cursor)

    for row in clean_rows:
        row_size = row_char_size(row)
        reached_target = cursor and current_size >= target
        overflow = cursor and current_size + row_size > hard_max
        if overflow or (reached_target and _is_semantic_boundary(prev_row, row)):
            _flush()
        cursor.append(row)
        current_size += row_size
        prev_row = row

    if cursor:
        chunks.append(_make_chunk(len(chunks), cursor, overlap_prefix_count=overlap_prefix_count))
    return chunks


def validate_chunk_coverage(rows: list[dict], chunks: list[TranscriptChunk]) -> dict:
    """Return coverage stats and raise if any source segment is not covered."""
    source_ids = [
        _row_segment_id(row)
        for row in rows
        if str(row.get("content") or row.get("text") or "").strip() and _row_segment_id(row) is not None
    ]
    if not source_ids:
        return {"source_segment_count": 0, "covered_segment_count": 0, "missing_segment_ids": []}

    covered: set[int] = set()
    for chunk in chunks:
        for row in chunk.rows[chunk.overlap_prefix_count:]:
            segment_id = _row_segment_id(row)
            if segment_id is not None:
                covered.add(segment_id)

    missing = [segment_id for segment_id in source_ids if segment_id not in covered]
    if missing:
        raise ValueError(f"转录分块覆盖不完整，缺失片段: {missing[:10]}")
    return {
        "source_segment_count": len(source_ids),
        "covered_segment_count": len(covered),
        "missing_segment_ids": [],
    }

