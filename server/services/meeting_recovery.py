"""会议任务回收：空上传壳、卡住任务等。"""
from __future__ import annotations

import logging
import os
from datetime import timedelta

from extensions import db
from models.audio_file import AudioFile
from models.meeting import Meeting
from utils.timezone import now_china

AUDIO_UPLOAD_INCOMPLETE_CODE = "AUDIO_UPLOAD_INCOMPLETE"
AUDIO_UPLOAD_INCOMPLETE_MESSAGE = "音频未完整上传"
QUEUE_ORPHANED_CODE = "MEETING_QUEUE_ORPHANED"
QUEUE_ORPHANED_MESSAGE = (
    "处理队列已中断（服务重启、上游超时或 ASR 不可用），会议已进入异常状态。"
    "请在详情页重试。如录音尚未上传，请在原设备补传。"
)

_logger = logging.getLogger(__name__)


def _incomplete_upload_grace_sec() -> float:
    try:
        return float(os.getenv("INCOMPLETE_UPLOAD_GRACE_SEC") or "120")
    except (TypeError, ValueError):
        return 120.0


def meeting_has_audio_files(meeting: Meeting) -> bool:
    return (
        db.session.query(AudioFile.id)
        .filter_by(meeting_id=meeting.id)
        .first()
        is not None
    )


def mark_meeting_audio_incomplete(meeting: Meeting) -> bool:
    """将缺少 audio_files 的上传会议标为 FAILED。返回是否发生变更。"""
    if (meeting.source_type or "").upper() != "UPLOAD":
        return False
    if meeting.status == "FAILED" and meeting.error_code == AUDIO_UPLOAD_INCOMPLETE_CODE:
        return False
    if meeting_has_audio_files(meeting):
        return False
    meeting.status = "FAILED"
    meeting.error_code = AUDIO_UPLOAD_INCOMPLETE_CODE
    meeting.error_message = AUDIO_UPLOAD_INCOMPLETE_MESSAGE
    meeting.processing_progress = 0
    return True


def recover_incomplete_upload_meetings(*, grace_sec: float | None = None) -> int:
    """回收「上传会议已创建但无 audio_files」的空壳，避免长期显示处理中。

    仅处理 UPLOAD 来源；实时会议录音在结束后才落库，不能按此规则回收。
    使用短暂宽限期，避免导入流程 create→upload 竞态被误杀。
    """
    window = _incomplete_upload_grace_sec() if grace_sec is None else max(0.0, float(grace_sec))
    cutoff = now_china() - timedelta(seconds=window)
    candidates = (
        Meeting.query
        .filter(Meeting.source_type == "UPLOAD")
        .filter(Meeting.status.in_(("CREATED", "UPLOADED", "QUEUED", "PROCESSING")))
        .filter(Meeting.updated_at < cutoff)
        .all()
    )
    marked = 0
    for meeting in candidates:
        if mark_meeting_audio_incomplete(meeting):
            marked += 1
    if marked:
        db.session.commit()
        _logger.info("已将 %d 条无音频上传会议标记为 FAILED（%s）", marked, AUDIO_UPLOAD_INCOMPLETE_MESSAGE)
    return marked


RECORDING_TTL_SEC = 180


def recover_stale_recordings() -> int:
    """Disconnected captures can still be uploaded. Do not fabricate a transcript."""
    cutoff = now_china() - timedelta(seconds=RECORDING_TTL_SEC)
    stale_filter = (
        db.select(db.func.count())
        .select_from(Meeting)
        .where(
            Meeting.source_type == "REALTIME", Meeting.status == "RECORDING",
            Meeting.ended_at.is_(None), Meeting.recording_digest.is_(None),
            db.or_(Meeting.recording_heartbeat.is_(None), Meeting.recording_heartbeat < cutoff),
        )
    )
    if int(db.session.execute(stale_filter).scalar() or 0) == 0:
        return 0
    count = Meeting.query.filter(
        Meeting.source_type == "REALTIME", Meeting.status == "RECORDING",
        Meeting.ended_at.is_(None), Meeting.recording_digest.is_(None),
        db.or_(Meeting.recording_heartbeat.is_(None), Meeting.recording_heartbeat < cutoff),
    ).update({
        Meeting.status: "PAUSED", Meeting.error_code: AUDIO_UPLOAD_INCOMPLETE_CODE,
        Meeting.error_message: "录音连接已中断，请在原设备恢复或补传录音",
    }, synchronize_session="fetch")
    if count:
        db.session.commit()
    else:
        db.session.rollback()
    return count


def recover_orphaned_inflight_meetings() -> int:
    """把重启后遗留的排队/转写中会议打成失败，避免继续占用调度槽位。

    内存队列无法跨进程恢复。这些记录若保持 QUEUED/TRANSCRIBING，会挡住新建会议，
    用户也无法从列表里当异常任务删除或重试。
    """
    rows = (
        Meeting.query
        .filter(db.or_(
            Meeting.status.in_(("QUEUED", "PROCESSING", "TRANSCRIBING")),
            Meeting.refine_status.in_(("PENDING", "RUNNING")),
            Meeting.summary_status == "GENERATING",
        ))
        .all()
    )
    marked = 0
    for meeting in rows:
        # A browser session lost on restart has no server-side job to retry.
        # Keep the same meeting accessible to its original local backup.
        if (meeting.source_type == "REALTIME" and meeting.status == "TRANSCRIBING"
                and not meeting.ended_at and not meeting.recording_digest and not meeting_has_audio_files(meeting)):
            meeting.status = "INTERRUPTED"
            meeting.connection_status = "INTERRUPTED"
            meeting.error_code = AUDIO_UPLOAD_INCOMPLETE_CODE
            meeting.error_message = "会议连接已中断，请在原浏览器或设备继续录音或补传"
            marked += 1
            continue
        if meeting.status in ("QUEUED", "PROCESSING", "TRANSCRIBING"):
            meeting.status = "FAILED"
            meeting.processing_progress = 0
        if meeting.status == "COMPLETED" and meeting.summary_status == "GENERATING":
            meeting.error_code = "SUMMARY_STALE"
            meeting.error_message = "纪要生成中断，逐字稿已保留，请重新生成纪要。"
        else:
            meeting.error_code = QUEUE_ORPHANED_CODE
            meeting.error_message = QUEUE_ORPHANED_MESSAGE
        if (meeting.summary_status or "").upper() == "GENERATING":
            meeting.summary_status = "FAILED"
        if (meeting.refine_status or "").upper() in {"PENDING", "RUNNING"}:
            meeting.refine_status = "FAILED"
        marked += 1
    if marked:
        db.session.commit()
        _logger.info("已回收 %d 条失去连接的会议或任务，解除对新建会议的阻塞", marked)
    return marked
