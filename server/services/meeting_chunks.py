"""Persistence helpers for meeting transcript chunk manifests."""
from __future__ import annotations

import json

from models.meeting_text_chunk import MeetingTextChunk
from services.transcript_chunker import TranscriptChunk, row_text


def replace_meeting_text_chunks(db, meeting_id: int, chunks: list[TranscriptChunk], summaries: list[dict] | None = None) -> None:
    """Replace persisted chunk manifest for a meeting.

    Summary generation is the authoritative rebuild point, so replacing rows keeps
    stale chunk ranges from earlier transcript edits out of QA diagnostics.
    """
    MeetingTextChunk.query.filter_by(meeting_id=meeting_id).delete()
    summaries_by_index = {}
    for summary in summaries or []:
        source = summary.get("_source") if isinstance(summary, dict) else {}
        idx = source.get("chunk_index") if isinstance(source, dict) else None
        if idx is not None:
            summaries_by_index[int(idx)] = summary

    for chunk in chunks:
        db.session.add(
            MeetingTextChunk(
                meeting_id=meeting_id,
                chunk_index=chunk.index,
                start_ms=chunk.start_ms,
                end_ms=chunk.end_ms,
                segment_start_id=chunk.segment_start_id,
                segment_end_id=chunk.segment_end_id,
                char_count=chunk.char_count,
                content_hash=chunk.content_hash,
                text="\n".join(row_text(row) for row in chunk.rows).strip(),
                summary_json=json.dumps(summaries_by_index.get(chunk.index) or {}, ensure_ascii=False),
            )
        )

