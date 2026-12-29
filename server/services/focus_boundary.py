"""Focus segment boundary reconciliation and highlight utilities."""
from __future__ import annotations

import logging
import os
import subprocess
import tempfile
from typing import Any

from flask import current_app

from extensions import db
from models.focus_segment import FocusSegment
from models.transcript_segment import TranscriptSegment
from services.offline_asr import call_offline_asr

logger = logging.getLogger(__name__)


def _start_before_ms() -> int:
    return max(1000, int(os.getenv("FOCUS_BOUNDARY_START_BEFORE_MS") or 6000))


def _start_after_ms() -> int:
    return max(1000, int(os.getenv("FOCUS_BOUNDARY_START_AFTER_MS") or 4000))


def _end_before_ms() -> int:
    return max(1000, int(os.getenv("FOCUS_BOUNDARY_END_BEFORE_MS") or 4000))


def _end_after_ms() -> int:
    return max(1000, int(os.getenv("FOCUS_BOUNDARY_END_AFTER_MS") or 6000))


def _focus_raw_start(seg: FocusSegment) -> int:
    return int(seg.raw_start_offset_ms if seg.raw_start_offset_ms is not None else seg.start_offset_ms or 0)


def _focus_raw_end(seg: FocusSegment) -> int | None:
    if seg.raw_end_offset_ms is not None:
        return int(seg.raw_end_offset_ms)
    if seg.end_offset_ms is not None:
        return int(seg.end_offset_ms)
    return None


def _resolve_audio_source(meeting) -> str | None:
    source = (meeting.audio_url or "").strip()
    if not source:
        return None
    if source.startswith("/uploads/"):
        upload_root = current_app.config.get("UPLOAD_DIR") or ""
        rel = source[len("/uploads/") :].lstrip("/")
        local_path = os.path.join(upload_root, rel)
        if os.path.exists(local_path):
            return local_path
    if os.path.exists(source):
        return source
    return source


def _extract_audio_window(input_path: str, start_ms: int, end_ms: int, suffix: str = ".wav") -> str | None:
    if end_ms <= start_ms:
        return None
    fd, output_path = tempfile.mkstemp(prefix="focus-boundary-", suffix=suffix)
    os.close(fd)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(0, start_ms) / 1000:.3f}",
            "-to",
            f"{max(0, end_ms) / 1000:.3f}",
            "-i",
            input_path,
            "-ar",
            "16000",
            "-ac",
            "1",
            output_path,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=120)
        if result.returncode != 0:
            logger.warning("focus boundary ffmpeg slice failed: %s", result.stderr.decode(errors="replace")[:500])
            os.remove(output_path)
            return None
        return output_path
    except FileNotFoundError:
        logger.warning("ffmpeg not installed; falling back to whole-audio ASR for focus boundary")
        try:
            os.remove(output_path)
        except OSError:
            pass
        return None
    except Exception as exc:
        logger.warning("focus boundary ffmpeg error: %s", exc)
        try:
            os.remove(output_path)
        except OSError:
            pass
        return None


def _transcribe_audio_rows(meeting_title: str, audio_path: str, base_offset_ms: int = 0) -> list[dict[str, Any]]:
    # 焦点段边界对齐只关心 VAD/时间戳，不应触发 Qwen3-ASR 重写：
    # 1) 短窗口（几秒~十几秒）上 Qwen 容易出现语言模型幻听；
    # 2) 这里返回的文本主要用来挑边界，文本本身后续会被 transcript_segments 覆盖；
    # 3) 与实时会议 refine 保持一致行为，避免开关之间互相打架。
    result = call_offline_asr(meeting_title or "会议纪要", audio_path, prefer_qwen=False)
    rows = result.get("rows") or []
    normalized: list[dict[str, Any]] = []
    for row in rows:
        start_ms = int(row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or 0) + base_offset_ms
        end_ms = int(row.get("end_ms") or row.get("endMs") or start_ms) + base_offset_ms
        normalized.append({
            "content": str(row.get("content") or row.get("text") or "").strip(),
            "speaker": row.get("speaker"),
            "speaker_id": row.get("speaker_id") or row.get("speakerId"),
            "start_ms": start_ms,
            "end_ms": max(start_ms, end_ms),
        })
    return [row for row in normalized if row["content"]]


def _resolve_bounds_from_rows(
    rows: list[dict[str, Any]],
    raw_start_ms: int,
    raw_end_ms: int,
    previous_raw_end_ms: int | None = None,
    next_raw_start_ms: int | None = None,
) -> tuple[int, int]:
    ordered = sorted(
        [
            {
                "start_ms": int(item.get("start_ms") or item.get("startMs") or item.get("offset_ms") or 0),
                "end_ms": max(
                    int(item.get("start_ms") or item.get("startMs") or item.get("offset_ms") or 0),
                    int(item.get("end_ms") or item.get("endMs") or item.get("start_ms") or item.get("offset_ms") or 0),
                ),
                "content": str(item.get("content") or item.get("text") or "").strip(),
            }
            for item in rows
            if str(item.get("content") or item.get("text") or "").strip()
        ],
        key=lambda item: (item["start_ms"], item["end_ms"]),
    )
    effective_start = int(raw_start_ms)
    effective_end = max(effective_start, int(raw_end_ms))
    for row in ordered:
        if row["end_ms"] >= raw_start_ms:
            effective_start = row["start_ms"]
            break
    for row in reversed(ordered):
        if row["start_ms"] <= raw_end_ms:
            effective_end = row["end_ms"]
            break
    effective_start = max(0, effective_start)
    effective_end = max(effective_start, effective_end)
    if previous_raw_end_ms is not None:
        effective_start = max(effective_start, int(previous_raw_end_ms))
        effective_end = max(effective_start, effective_end)
    if next_raw_start_ms is not None:
        effective_end = min(effective_end, int(next_raw_start_ms))
        effective_start = min(effective_start, effective_end)
    return effective_start, effective_end


def _slice_rows(rows: list[dict[str, Any]], start_ms: int, end_ms: int) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if int(row.get("end_ms") or row.get("endMs") or row.get("start_ms") or 0) > start_ms
        and int(row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or 0) < end_ms
    ]


def resolve_focus_segment_from_audio_path(
    *,
    meeting_title: str,
    audio_path: str,
    raw_start_ms: int,
    raw_end_ms: int,
    previous_raw_end_ms: int | None,
    next_raw_start_ms: int | None,
    boundary_source: str,
    base_offset_ms: int = 0,
    fallback_rows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    boundary_rows: list[dict[str, Any]] = []
    whole_audio_rows: list[dict[str, Any]] | None = None
    local_start = max(0, int(raw_start_ms) - int(base_offset_ms))
    local_end = max(local_start, int(raw_end_ms) - int(base_offset_ms))
    start_window = (max(0, local_start - _start_before_ms()), local_start + _start_after_ms())
    end_window = (max(0, local_end - _end_before_ms()), local_end + _end_after_ms())
    temp_paths: list[str] = []
    try:
        for window_start, window_end in (start_window, end_window):
            slice_path = _extract_audio_window(audio_path, window_start, window_end)
            if slice_path:
                temp_paths.append(slice_path)
                boundary_rows.extend(
                    _transcribe_audio_rows(meeting_title, slice_path, base_offset_ms + window_start),
                )
        if not boundary_rows:
            whole_audio_rows = _transcribe_audio_rows(meeting_title, audio_path, base_offset_ms)
            boundary_rows = _slice_rows(
                whole_audio_rows,
                max(0, raw_start_ms - _start_before_ms()),
                raw_end_ms + _end_after_ms(),
            )
    finally:
        for path in temp_paths:
            try:
                os.remove(path)
            except OSError:
                pass

    if not boundary_rows and fallback_rows:
        boundary_rows = _slice_rows(
            fallback_rows,
            max(0, raw_start_ms - _start_before_ms()),
            raw_end_ms + _end_after_ms(),
        )

    if not boundary_rows:
        return {
            "start_ms": int(raw_start_ms),
            "end_ms": max(int(raw_start_ms), int(raw_end_ms)),
            "boundary_status": "failed",
            "boundary_source": boundary_source,
        }

    start_ms, end_ms = _resolve_bounds_from_rows(
        boundary_rows,
        int(raw_start_ms),
        int(raw_end_ms),
        previous_raw_end_ms=previous_raw_end_ms,
        next_raw_start_ms=next_raw_start_ms,
    )
    return {
        "start_ms": start_ms,
        "end_ms": end_ms,
        "boundary_status": "resolved",
        "boundary_source": boundary_source,
    }


def update_meeting_transcript_highlights(meeting_id: int) -> None:
    segments = (
        FocusSegment.query.filter_by(meeting_id=meeting_id)
        .order_by(FocusSegment.start_offset_ms.asc(), FocusSegment.id.asc())
        .all()
    )
    ranges: list[tuple[int, int | None]] = []
    for seg in segments:
        start_ms = seg.effective_start_ms
        end_ms = seg.end_offset_ms if seg.end_offset_ms is not None else seg.raw_end_offset_ms
        ranges.append((start_ms, int(end_ms) if end_ms is not None else None))

    rows = (
        TranscriptSegment.query.filter_by(meeting_id=meeting_id)
        .order_by(TranscriptSegment.offset_ms.asc(), TranscriptSegment.id.asc())
        .all()
    )
    for row in rows:
        start_ms = int(row.start_ms or row.offset_ms or 0)
        end_ms = max(start_ms, int(row.end_ms or row.start_ms or row.offset_ms or 0))
        is_highlight = False
        for range_start, range_end in ranges:
            if range_end is None:
                if end_ms > range_start:
                    is_highlight = True
                    break
            elif end_ms > range_start and start_ms < range_end:
                is_highlight = True
                break
        row.is_highlight = is_highlight


def build_focus_transcript_rows(
    transcript_rows: list[dict[str, Any]],
    focus_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    ranges = []
    for item in focus_rows:
        start_ms = int(item.get("start_offset_ms") or item.get("startOffsetMs") or 0)
        end_ms = item.get("end_offset_ms")
        if end_ms is None:
            end_ms = item.get("endOffsetMs")
        if end_ms is None:
            continue
        ranges.append((start_ms, int(end_ms)))
    if not ranges:
        return []

    selected = []
    for row in transcript_rows:
        start_ms = int(row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or 0)
        end_ms = max(
            start_ms,
            int(row.get("end_ms") or row.get("endMs") or row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or 0),
        )
        if any(end_ms > range_start and start_ms < range_end for range_start, range_end in ranges):
            selected.append(row)
    return selected


def resolve_pending_focus_segments(meeting) -> None:
    transcript_rows = [
        {
            "content": item.content,
            "speaker": item.speaker,
            "speaker_id": item.speaker_id,
            "offset_ms": item.offset_ms,
            "start_ms": item.start_ms,
            "end_ms": item.end_ms,
        }
        for item in meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc(), TranscriptSegment.id.asc()).all()
    ]
    focus_segments = meeting.focus_segments.order_by(
        FocusSegment.raw_start_offset_ms.asc(),
        FocusSegment.start_offset_ms.asc(),
        FocusSegment.id.asc(),
    ).all()
    if not focus_segments:
        return

    # Cloud utterances already have timestamps. Calling the local audio
    # reconciler here would boot FunASR even on a cloud-only installation.
    cloud = meeting.recognition_engine == "volcengine"
    audio_source = None if cloud else _resolve_audio_source(meeting)
    for idx, seg in enumerate(focus_segments):
        raw_end_ms = _focus_raw_end(seg)
        if raw_end_ms is None:
            continue
        status = (seg.boundary_status or "").strip().lower()
        if status not in {"processing", "pending_full_audio", "failed", "raw"} and seg.end_offset_ms is not None:
            continue

        prev_raw_end_ms = _focus_raw_end(focus_segments[idx - 1]) if idx > 0 else None
        next_raw_start_ms = _focus_raw_start(focus_segments[idx + 1]) if idx + 1 < len(focus_segments) else None

        resolved = None
        if audio_source:
            try:
                resolved = resolve_focus_segment_from_audio_path(
                    meeting_title=meeting.title or "会议纪要",
                    audio_path=audio_source,
                    raw_start_ms=_focus_raw_start(seg),
                    raw_end_ms=raw_end_ms,
                    previous_raw_end_ms=prev_raw_end_ms,
                    next_raw_start_ms=next_raw_start_ms,
                    boundary_source="uploaded_audio",
                    base_offset_ms=0,
                    fallback_rows=transcript_rows,
                )
            except Exception as exc:
                logger.warning("uploaded-audio focus boundary reconciliation failed meeting=%s segment=%s: %s", meeting.id, seg.segment_code, exc)

        if resolved is None:
            # A cloud utterance can already be split exactly at the marker.
            # Exclude adjacent speech and preserve a marker in a silent gap.
            rows = _slice_rows(transcript_rows, _focus_raw_start(seg), raw_end_ms) if cloud else transcript_rows
            start_ms, end_ms = _resolve_bounds_from_rows(
                rows,
                _focus_raw_start(seg),
                raw_end_ms,
                previous_raw_end_ms=prev_raw_end_ms,
                next_raw_start_ms=next_raw_start_ms,
            )
            resolved = {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "boundary_status": "resolved" if transcript_rows else "failed",
                "boundary_source": "uploaded_audio",
            }

        seg.start_offset_ms = int(resolved["start_ms"])
        seg.end_offset_ms = int(resolved["end_ms"])
        seg.boundary_status = str(resolved.get("boundary_status") or "resolved")
        seg.boundary_source = str(resolved.get("boundary_source") or "uploaded_audio")

    update_meeting_transcript_highlights(meeting.id)
    db.session.commit()
