"""Policies for preserving realtime transcripts during meeting finalization."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MeetingFinalizePlan:
    run_offline_processing: bool
    status: str
    processing_progress: int
    summary_status: str


def plan_meeting_finalize(
    source_type: str | None, has_local_audio: bool, *,
    retry_realtime_transcription: bool = False, transcript_only: bool = False,
) -> MeetingFinalizePlan:
    normalized = (source_type or "").strip().upper()
    if has_local_audio and (normalized != "REALTIME" or retry_realtime_transcription):
        return MeetingFinalizePlan(
            run_offline_processing=True,
            status="TRANSCRIBING",
            processing_progress=0,
            summary_status="IDLE",
        )
    return MeetingFinalizePlan(
        run_offline_processing=False,
        status="COMPLETED",
        processing_progress=100,
        summary_status="IDLE" if transcript_only else "GENERATING",
    )
