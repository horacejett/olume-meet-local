"""Background task runner for offline ASR and summary processing."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from datetime import timedelta
from uuid import uuid4
from pathlib import Path

from flask import current_app

from extensions import db
from utils.timezone import now_china
from models.audio_file import AudioFile
from models.focus_segment import FocusSegment
from models.meeting import Meeting
from models.meeting_keyword import MeetingKeyword
from models.meeting_speaker import MeetingSpeaker
from models.meeting_summary import MeetingSummary
from models.summary_template import SummaryTemplate
from models.transcript_segment import TranscriptSegment
from services.focus_boundary import (
    build_focus_transcript_rows,
    resolve_pending_focus_segments,
    update_meeting_transcript_highlights,
)
from services.asr_correct import correct_transcript_rows
from services.mock_ai import (
    build_keywords,
)
from services.model_controller import _ensure_summary
from services.meeting_recovery import RECORDING_TTL_SEC
from services.meeting_chunks import replace_meeting_text_chunks
from services.offline_asr import call_offline_asr
from services.offline_cards import merge_offline_transcript_rows
from services.summary_provider import build_fallback_focus_summary, call_summary_provider
from services.summary_template_selection import resolve_enabled_summary_template
from services.transcript_chunker import build_transcript_chunks

_LOCKS: dict[int, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()
MEETING_IN_PROGRESS_ERROR_CODE = "MEETING_IN_PROGRESS"
MEETING_IN_PROGRESS_MESSAGE = "当前已有会议进行中，请等待会议结束"

# Shared with the short recording-start transaction. Recording alone does not
# reserve the ASR slot or delay queued offline work.
_SCHEDULER_CONDITION = threading.Condition()
CAPTURE_LOCK = threading.RLock()
_ACTIVE_REALTIME_MEETING_ID: int | None = None
_OFFLINE_QUEUE: list[tuple[str, object, int]] = []
_OFFLINE_QUEUE_KEYS: set[tuple[str, int]] = set()
_ACTIVE_OFFLINE_TASK: tuple[str, int] | None = None
_OFFLINE_WORKER_STARTED = False


def _meeting_lock(meeting_id: int) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _LOCKS.get(meeting_id)
        if lock is None:
            lock = threading.Lock()
            _LOCKS[meeting_id] = lock
        return lock


def _active_realtime_window_sec() -> float:
    try:
        return float(os.getenv("REALTIME_ACTIVE_STREAMING_WINDOW_SEC") or "3600")
    except (TypeError, ValueError):
        return 3600.0


def _offline_wait_realtime_idle_sec() -> float:
    try:
        return float(os.getenv("OFFLINE_WAIT_REALTIME_IDLE_SEC") or "15")
    except (TypeError, ValueError):
        return 15.0


def _classify_process_error(exc: BaseException, default: str = "PROCESS_FAILED") -> str:
    text = str(exc).lower()
    if "503" in text or "不可用" in text:
        return "ASR_UNAVAILABLE"
    if "timed out" in text or "timeout" in text:
        return "PROCESS_TIMEOUT"
    return default


def _release_stale_realtime_slot() -> None:
    """Drop the in-memory realtime slot if the meeting is no longer actually live."""
    # The socket reserves its slot just before committing TRANSCRIBING.
    # If it is opening or closing, defer the check to the next scheduler tick.
    # Never wait on CAPTURE_LOCK here: callers may already hold a DB write lock.
    if not CAPTURE_LOCK.acquire(blocking=False):
        return
    try:
        with _SCHEDULER_CONDITION:
            active_id = _ACTIVE_REALTIME_MEETING_ID
        if active_id is None:
            return
        meeting = db.session.get(Meeting, active_id, populate_existing=True)
        if meeting is None:
            return
        if (meeting.ended_at is None and str(meeting.status or "").upper() == "TRANSCRIBING"
                and str(meeting.source_type or "").upper() == "REALTIME"):
            return
        finish_realtime_session(active_id)
        logging.getLogger(__name__).warning(
            "[scheduler] 释放过期实时槽位 meeting=%s status=%s，避免继续阻塞队列",
            active_id, meeting.status,
        )
    finally:
        CAPTURE_LOCK.release()


def _has_active_realtime_in_db(*, exclude_meeting_id: int | None = None) -> bool:
    """Use DB state as a second guard in case a previous process owns a realtime session."""
    active_started_after = now_china() - timedelta(seconds=_active_realtime_window_sec())
    query = (
        Meeting.query
        .filter(Meeting.status == "TRANSCRIBING", Meeting.ended_at.is_(None))
        .filter(Meeting.source_type == "REALTIME")
        .filter(Meeting.started_at >= active_started_after)
    )
    if exclude_meeting_id is not None:
        query = query.filter(Meeting.id != int(exclude_meeting_id))
    return query.first() is not None


def realtime_session_conflict(*, exclude_meeting_id: int | None = None) -> dict | None:
    """Return conflict payload if any realtime meeting currently owns the ASR slot."""
    _release_stale_realtime_slot()
    with _SCHEDULER_CONDITION:
        if _ACTIVE_REALTIME_MEETING_ID is not None:
            if exclude_meeting_id is None or _ACTIVE_REALTIME_MEETING_ID != int(exclude_meeting_id):
                return {
                    "code": MEETING_IN_PROGRESS_ERROR_CODE,
                    "message": MEETING_IN_PROGRESS_MESSAGE,
                    "activeMeetingId": f"m_{_ACTIVE_REALTIME_MEETING_ID}",
                }
    if _has_active_realtime_in_db(exclude_meeting_id=exclude_meeting_id):
        return {
            "code": MEETING_IN_PROGRESS_ERROR_CODE,
            "message": MEETING_IN_PROGRESS_MESSAGE,
        }
    return None


def recording_conflict(exclude_meeting_id: int | None = None) -> dict | None:
    query = Meeting.query.filter(
        Meeting.source_type == "REALTIME", Meeting.status == "RECORDING",
        Meeting.ended_at.is_(None),
        Meeting.recording_heartbeat >= now_china() - timedelta(seconds=RECORDING_TTL_SEC),
    )
    if exclude_meeting_id is not None:
        query = query.filter(Meeting.id != exclude_meeting_id)
    if query.first():
        return {"code": MEETING_IN_PROGRESS_ERROR_CODE, "message": MEETING_IN_PROGRESS_MESSAGE}
    return None


def realtime_creation_conflict() -> dict | None:
    return recording_conflict() or realtime_session_conflict()


def try_start_realtime_session(meeting_id: int, user_id: int | None = None) -> tuple[bool, dict]:
    """Acquire the single realtime slot.

    The in-memory guard handles normal single-process operation. The DB check
    catches already-running realtime meetings after code reloads or worker restarts.
    Stale slots (meeting already QUEUED/COMPLETED/FAILED) are released first.
    """
    global _ACTIVE_REALTIME_MEETING_ID
    if conflict := recording_conflict(meeting_id):
        return False, conflict
    del user_id  # reserved for future per-user policy; current requirement is global.
    _release_stale_realtime_slot()
    with _SCHEDULER_CONDITION:
        if _ACTIVE_REALTIME_MEETING_ID is not None:
            return False, {
                "code": MEETING_IN_PROGRESS_ERROR_CODE,
                "message": MEETING_IN_PROGRESS_MESSAGE,
                "activeMeetingId": f"m_{_ACTIVE_REALTIME_MEETING_ID}",
            }
        if _has_active_realtime_in_db(exclude_meeting_id=meeting_id):
            return False, {
                "code": MEETING_IN_PROGRESS_ERROR_CODE,
                "message": MEETING_IN_PROGRESS_MESSAGE,
            }
        _ACTIVE_REALTIME_MEETING_ID = int(meeting_id)
        _SCHEDULER_CONDITION.notify_all()
        return True, {"code": "OK", "message": "实时会议已开始"}


def finish_realtime_session(meeting_id: int) -> None:
    """Release the realtime slot and wake queued offline tasks."""
    with _SCHEDULER_CONDITION:
        global _ACTIVE_REALTIME_MEETING_ID
        if _ACTIVE_REALTIME_MEETING_ID == int(meeting_id):
            _ACTIVE_REALTIME_MEETING_ID = None
        _SCHEDULER_CONDITION.notify_all()


def has_active_realtime_session() -> bool:
    with _SCHEDULER_CONDITION:
        return _ACTIVE_REALTIME_MEETING_ID is not None


def offline_queue_busy(*, meeting_id: int | None = None, kind: str | None = None) -> bool:
    """Check active and waiting jobs before a meeting is deleted or retried."""
    with _SCHEDULER_CONDITION:
        if meeting_id is None and kind is None:
            return _ACTIVE_OFFLINE_TASK is not None or bool(_OFFLINE_QUEUE)

        def matches(key):
            return ((meeting_id is None or key[1] == meeting_id)
                    and (kind is None or key[0] == kind))

        return ((_ACTIVE_OFFLINE_TASK is not None and matches(_ACTIVE_OFFLINE_TASK))
                or any(matches(key) for key in _OFFLINE_QUEUE_KEYS))


def _wait_until_realtime_idle(app, *, meeting_id: int, status_field: str = "status") -> None:
    """Wait briefly for a live realtime session, then continue anyway.

    Never wait forever: a stale in-memory slot or upstream 503/timeout must not
    pin the serial queue. After the deadline the task proceeds (and will fail
    into an exception meeting if ASR is still unavailable).
    """
    del status_field
    log = logging.getLogger(__name__)
    deadline = time.monotonic() + _offline_wait_realtime_idle_sec()
    while True:
        with app.app_context():
            _release_stale_realtime_slot()
            active_in_db = _has_active_realtime_in_db(exclude_meeting_id=meeting_id)
        with _SCHEDULER_CONDITION:
            active_in_memory = _ACTIVE_REALTIME_MEETING_ID is not None
        if not active_in_memory and not active_in_db:
            return
        if time.monotonic() >= deadline:
            log.warning(
                "[scheduler] meeting=%s 等待实时会议空闲超时，继续处理以免阻塞队列",
                meeting_id,
            )
            with app.app_context():
                _release_stale_realtime_slot()
            return
        with _SCHEDULER_CONDITION:
            _SCHEDULER_CONDITION.wait(timeout=1.0)


def _start_offline_worker_locked() -> None:
    global _OFFLINE_WORKER_STARTED
    if _OFFLINE_WORKER_STARTED:
        return
    _OFFLINE_WORKER_STARTED = True
    worker = threading.Thread(target=_offline_worker_loop, name="offline-queue-worker", daemon=True)
    worker.start()


def _enqueue_serial_task(kind: str, app, meeting_id: int) -> bool:
    key = (kind, int(meeting_id))
    with _SCHEDULER_CONDITION:
        _start_offline_worker_locked()
        if key in _OFFLINE_QUEUE_KEYS or key == _ACTIVE_OFFLINE_TASK:
            return False
        _OFFLINE_QUEUE.append((kind, app, int(meeting_id)))
        _OFFLINE_QUEUE_KEYS.add(key)
        _SCHEDULER_CONDITION.notify_all()
        return True


def _fail_serial_task(app, kind: str, meeting_id: int, exc: BaseException) -> None:
    if kind == "playback":
        # The worker has already logged this. The saved source and transcript
        # remain usable, and a conversion failure is never grounds to repeat ASR.
        return
    with app.app_context():
        meeting = db.session.get(Meeting, meeting_id)
        if not meeting:
            return
        message = str(exc)
        if kind == "refine":
            meeting.refine_status = "FAILED"
            meeting.error_code = _classify_process_error(exc, "REFINE_FAILED")
            meeting.error_message = message
        elif kind == "summary":
            meeting.summary_status = "FAILED"
            meeting.error_code = _classify_process_error(exc, "SUMMARY_FAILED")
            meeting.error_message = message
        else:
            meeting.status = "FAILED"
            meeting.error_code = _classify_process_error(exc)
            meeting.error_message = message
            meeting.processing_progress = 0
        db.session.commit()


def _offline_worker_loop() -> None:
    global _ACTIVE_OFFLINE_TASK
    log = logging.getLogger(__name__)
    while True:
        with _SCHEDULER_CONDITION:
            while not _OFFLINE_QUEUE:
                _SCHEDULER_CONDITION.wait()
            kind, app, meeting_id = _OFFLINE_QUEUE.pop(0)
            _OFFLINE_QUEUE_KEYS.discard((kind, meeting_id))
            _ACTIVE_OFFLINE_TASK = (kind, meeting_id)
        try:
            _wait_until_realtime_idle(
                app,
                meeting_id=meeting_id,
                status_field="refine_status" if kind == "refine" else "status",
            )
            if kind == "offline":
                _run_offline_processing(app, meeting_id)
            elif kind == "refine":
                _run_realtime_refine(app, meeting_id)
            elif kind == "summary":
                _run_summary_generation(app, meeting_id)
            elif kind == "playback":
                _prepare_saved_playback(app, meeting_id)
            else:
                log.warning("[scheduler] unknown offline task kind=%s meeting=%s", kind, meeting_id)
        except Exception as exc:
            log.exception("[scheduler] offline task failed kind=%s meeting=%s", kind, meeting_id)
            try:
                _fail_serial_task(app, kind, meeting_id, exc)
            except Exception:
                log.exception("[scheduler] 标记失败状态时出错 meeting=%s", meeting_id)
        finally:
            with _SCHEDULER_CONDITION:
                if _ACTIVE_OFFLINE_TASK == (kind, meeting_id):
                    _ACTIVE_OFFLINE_TASK = None
                _SCHEDULER_CONDITION.notify_all()


def _realtime_refine_use_qwen() -> bool:
    """``REALTIME_REFINE_USE_QWEN`` 默认 False：实时会议 refine 不使用 Qwen3-ASR 重写，
    以避免长片段上的语言模型幻听（详见 m_136 根因分析）。

    与 ``OFFLINE_ASR_USE_QWEN`` 独立：后者控制用户主动上传的离线会议是否走 Qwen 混合；
    本开关只作用于实时会议落幕后的整段 refine。
    """
    raw = (os.getenv("REALTIME_REFINE_USE_QWEN") or "").strip().lower()
    if not raw:
        return False
    return raw in {"1", "true", "yes", "on"}


def _is_folio_meeting(meeting: Meeting) -> bool:
    """Folio 设备离线上传：文件名含 folio，或存在 folio_offline_records 映射。"""
    name = f"{meeting.audio_file_name or ''} {meeting.audio_url or ''}".lower()
    if "folio" in name:
        return True
    try:
        from models.folio_offline_record import FolioOfflineRecord

        return (
            FolioOfflineRecord.query
            .filter(FolioOfflineRecord.meeting_id == meeting.id)
            .first()
            is not None
        )
    except Exception:
        return False


def _offline_prefer_qwen(meeting: Meeting) -> bool:
    """离线上传是否走 Qwen 混合。

    Folio 设备底噪高，Qwen 易语义续写（m_316）；默认 ``OFFLINE_FOLIO_USE_QWEN=0``，
    与 realtime refine 对齐。非 Folio 上传仍尊重 ``OFFLINE_ASR_USE_QWEN``（默认开）。
    """
    if _is_folio_meeting(meeting):
        raw = (os.getenv("OFFLINE_FOLIO_USE_QWEN") or "").strip().lower()
        if not raw:
            return False
        return raw in {"1", "true", "yes", "on"}
    from services.runtime_settings import effective_offline_use_qwen
    return effective_offline_use_qwen()


def _wait_for_idle_streaming(app, meeting_id: int, *, max_wait_sec: float, poll_interval: float = 2.0) -> bool:
    """等待全局**没有其他实时会议**处于 ``TRANSCRIBING`` 状态再返回。

    Motivation
    ----------
    funasr_server 是单进程同步推理（流式 ASR + 离线 paraformer-large + cam++ +
    ct-punc 全在一张 GPU 上串行），m_145 实战中 refine 启动同一秒钟前后又开了新
    实时会议，4 个 ``/asr/offline``（每个 ~10s）和新会议的 streaming ``flush``
    抢 GPU，导致 flush_ack 被排队 > 30s，新会议被判 FAILED。

    refine 自己一般可以等待几十秒不影响用户感知（用户已经看到了实时稿），
    所以这里让 refine **主动让路**：只要发现有另外的 ``TRANSCRIBING`` 实时会议，
    就轮询等到 idle 或超时为止。超时后正常推进 refine，避免用户连续录制导致
    refine 永远不能启动。
    """
    if max_wait_sec <= 0:
        return True
    deadline = time.monotonic() + max_wait_sec
    log = logging.getLogger(__name__)
    waited = False
    # 时间窗口防御：只把"近 1 小时内开始"的会议视为活跃，避免老 ws session 异常断开
    # 后留下 status=TRANSCRIBING 的僵尸会议（实证 m_3/m_7/m_31/m_59 是 3-4 月份的老
    # row，让 m_149 的 refine 等满 30s 才推进）。窗口可通过环境变量调整。
    try:
        active_window_sec = float(os.getenv("REALTIME_ACTIVE_STREAMING_WINDOW_SEC") or "3600")
    except (TypeError, ValueError):
        active_window_sec = 3600.0
    while True:
        with app.app_context():
            active_started_after = now_china() - timedelta(seconds=active_window_sec)
            active = (
                Meeting.query
                .filter(Meeting.status == "TRANSCRIBING", Meeting.ended_at.is_(None))
                .filter(Meeting.source_type == "REALTIME")
                .filter(Meeting.id != meeting_id)
                .filter(Meeting.started_at >= active_started_after)
                .count()
            )
        if active == 0:
            if waited:
                log.info("[refine] meeting=%s 等到全局 streaming 空闲，开始整段修正", meeting_id)
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            log.warning(
                "[refine] meeting=%s 等待全局 streaming 空闲超时 (max_wait=%.1fs)，"
                "仍有 %d 个 TRANSCRIBING 会议，强制推进 refine",
                meeting_id, max_wait_sec, active,
            )
            return False
        waited = True
        log.info(
            "[refine] meeting=%s 检测到 %d 个活跃 streaming 会议，等待 %.1fs 让 GPU 让路",
            meeting_id, active, min(poll_interval, remaining),
        )
        time.sleep(min(poll_interval, remaining))


def enqueue_offline_processing(app, meeting_id: int) -> None:
    queued = _enqueue_serial_task("offline", app, meeting_id)
    if queued:
        logging.getLogger(__name__).info("[scheduler] meeting=%s 已加入离线处理队列", meeting_id)


def enqueue_summary_generation(app, meeting_id: int) -> None:
    queued = _enqueue_serial_task("summary", app, meeting_id)
    if queued:
        logging.getLogger(__name__).info("[scheduler] meeting=%s 已加入总结队列", meeting_id)


def enqueue_realtime_refine(app, meeting_id: int) -> None:
    """实时会议结束后，把整段录音用离线 pipeline 重跑一次以修正转录。

    与 :func:`enqueue_offline_processing` 不同：
    - 失败不会清空已有 transcript_segments，保留实时版本作为兜底；
    - 成功后 transcript / 发言人 / focus 高亮 / 关键词 / 总结 都按离线结果重建；
    - 通过 ``meeting.refine_status`` 暴露状态，前端据此显示进度。
    """
    queued = _enqueue_serial_task("refine", app, meeting_id)
    if queued:
        logging.getLogger(__name__).info("[scheduler] meeting=%s 已加入实时 refine 队列", meeting_id)


def _resolve_audio_source(meeting: Meeting) -> str | None:
    """
    Resolve local audio path first; otherwise return original URL/path.
    Local uploads in current project are stored under /uploads/...

    实时会议早期版本可能只存了 ``audio_file_name`` 而 ``audio_url`` 为空，
    这里再补一个兜底：扫 ``uploads/meetings/<id>/realtime/`` 目录找匹配文件。
    """
    root = Path(current_app.config["UPLOAD_DIR"]).resolve()
    source = (meeting.audio_url or "").strip()
    if source:
        if source.startswith("/uploads/"):
            local_path = (root / source.removeprefix("/uploads/")).resolve()
            if not local_path.is_relative_to(root / "meetings" / str(meeting.id)) and local_path.is_relative_to(root / "meetings"):
                return None
            if local_path.is_relative_to(root) and local_path.is_file():
                return str(local_path)
            return None
        return source

    # Only legacy meetings lacked a URL. SQLite may reuse the integer id
    # of a deleted meeting whose recording directory is still on disk.
    if meeting.recording_id or meeting.recording_digest or meeting.cloud_app_id:
        return None
    file_name = (meeting.audio_file_name or "").strip()
    if not file_name:
        return None
    realtime_dir = root / "meetings" / str(meeting.id) / "realtime"
    if not os.path.isdir(realtime_dir):
        return None
    # 优先选 mp3（已转码、播放兼容性好），否则任何匹配后缀的录音
    candidates = []
    for entry in os.listdir(realtime_dir):
        full = os.path.join(realtime_dir, entry)
        if not os.path.isfile(full):
            continue
        if file_name and entry.endswith(file_name):
            candidates.append((0, full))
            continue
        ext = os.path.splitext(entry)[1].lower()
        if ext in {".mp3", ".wav", ".webm", ".ogg", ".m4a"}:
            score = {".mp3": 1, ".wav": 2, ".webm": 3, ".ogg": 4, ".m4a": 5}.get(ext, 9)
            candidates.append((score, full))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def resolve_meeting_audio_path(meeting: Meeting) -> str | None:
    """Absolute path to meeting audio if stored as a local file, else None."""
    path = _resolve_audio_source(meeting)
    if path and os.path.isfile(path):
        return path
    return None


def _probe_audio_duration_sec(path: str) -> int:
    """用 ffprobe 读取音频时长（秒）；失败返回 0。"""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=60,
        )
        return int(round(float((out.stdout or "").strip() or 0)))
    except Exception:
        return 0


def _finalize_audio_for_playback(meeting: Meeting) -> None:
    """离线处理收尾：把非 mp3 录音转成 mp3 并回填时长。

    放在后台 pipeline 末尾执行，**不影响上传接口响应**。裸 AAC(ADTS) 没有时长头、
    且小程序 InnerAudioContext 对部分容器（aac/m4a 等）播放不稳定，统一转 mp3 后
    既能在 WeChat/浏览器通用播放，又能拿到正确时长。仅处理本地存储文件（非 COS）。
    """
    logger = logging.getLogger(__name__)
    abs_path = resolve_meeting_audio_path(meeting)
    if not abs_path:
        return
    base_dir = current_app.config["UPLOAD_DIR"]
    target_abs = abs_path
    ext = os.path.splitext(abs_path)[1].lower().lstrip(".")
    if ext != "mp3":
        mp3_abs = os.path.splitext(abs_path)[0] + ".mp3"
        try:
            res = subprocess.run(
                ["ffmpeg", "-y", "-fflags", "+genpts", "-i", abs_path,
                 "-vn", "-ar", "44100", "-ac", "1", "-b:a", "128k",
                 "-af", "aresample=async=1", mp3_abs],
                capture_output=True, timeout=600,
            )
            if res.returncode == 0 and os.path.isfile(mp3_abs):
                target_abs = mp3_abs
                new_url = "/uploads/" + os.path.relpath(mp3_abs, base_dir).replace(os.sep, "/")
                meeting.audio_url = new_url
                af = meeting.audio_files.order_by(AudioFile.created_at.desc()).first()
                if af:
                    af.file_path = new_url
                    af.mime_type = "audio/mpeg"
                    af.stored_name = os.path.splitext(af.stored_name or "")[0] + ".mp3"
                    try:
                        af.size_bytes = os.path.getsize(mp3_abs)
                    except OSError:
                        pass
            else:
                logger.warning(
                    "[finalize-audio] ffmpeg 转 mp3 失败 meeting=%s rc=%s",
                    meeting.id, getattr(res, "returncode", "?"),
                )
        except FileNotFoundError:
            logger.info("[finalize-audio] 未安装 ffmpeg，跳过转码 meeting=%s", meeting.id)
        except Exception as exc:
            logger.warning("[finalize-audio] 转码异常 meeting=%s: %s", meeting.id, exc)

    dur = _probe_audio_duration_sec(target_abs)
    if dur > 0:
        meeting.audio_duration_sec = dur
        af = meeting.audio_files.order_by(AudioFile.created_at.desc()).first()
        if af and not (af.duration_sec or 0):
            af.duration_sec = dur


def enqueue_playback_conversion(app, meeting_id: int) -> None:
    _enqueue_serial_task("playback", app, meeting_id)


def _prepare_saved_playback(app, meeting_id: int) -> None:
    """Live transcripts can skip offline ASR, but AAC/WebM still needs portable playback."""
    try:
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if meeting and meeting.recording_digest:
                _finalize_audio_for_playback(meeting)
                db.session.commit()
    except Exception:
        logging.getLogger(__name__).warning("录音转码失败，保留原始录音 meeting=%s", meeting_id, exc_info=True)


def _snapshot_transcript_segments(meeting: Meeting, *, reason: str) -> int:
    """Keep original timestamps and speaker metadata in the replacement transaction."""
    from models.transcript_segment_history import TranscriptSegmentHistory

    try:
        with db.session.begin_nested():
            rows = meeting.transcript_segments.order_by(TranscriptSegment.start_ms, TranscriptSegment.id).all()
            payload = [
                {col.name: getattr(row, col.name) for col in TranscriptSegment.__table__.columns}
                for row in rows
            ]
            db.session.add(TranscriptSegmentHistory(
                meeting_id=meeting.id, snapshot_reason=reason, row_count=len(rows),
                payload_json=json.dumps(payload, default=str, ensure_ascii=False),
                meta_json=json.dumps({
                    "source_type": meeting.source_type, "audio_duration_sec": meeting.audio_duration_sec,
                    "transcript_count_before": meeting.transcript_count, "refine_status": meeting.refine_status,
                }),
            ))
        return len(rows)
    except Exception:
        logging.getLogger(__name__).exception("保存原始转写快照失败 meeting=%s", meeting.id)
        return 0


def _replace_previous_transcripts(meeting: Meeting) -> None:
    if meeting.transcript_segments.first() is not None:
        if not _snapshot_transcript_segments(meeting, reason="pre_refine"):
            raise RuntimeError("无法备份原逐字稿，已取消替换")
        meeting.transcript_segments.delete()
    MeetingSpeaker.query.filter_by(meeting_id=meeting.id).delete()


def _transcribe(meeting: Meeting, *, prefer_qwen: bool) -> dict:
    if meeting.recognition_engine != "volcengine":
        return call_offline_asr(
            meeting.title or "会议纪要", _resolve_audio_source(meeting),
            user_id=meeting.user_id, prefer_qwen=prefer_qwen,
        )

    from services import volcengine
    from services.recognition import authorized_audio

    source = authorized_audio(meeting)
    resume = bool(meeting.cloud_request_id)
    if not resume:
        # Commit before the network call. Even if we lose the submit response
        # or the process exits, retry will first look up this exact task.
        meeting.cloud_request_id = str(uuid4())
        db.session.commit()
    try:
        return volcengine.transcribe(
            source, user_id=meeting.user_id, request_id=meeting.cloud_request_id, resume=resume,
        )
    except volcengine.VolcError as exc:
        if not exc.retryable:
            meeting.cloud_request_id = None
            db.session.commit()
        raise


def _run_offline_processing(app, meeting_id: int) -> None:
    lock = _meeting_lock(meeting_id)
    if not lock.acquire(blocking=False):
        return
    try:
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if not meeting:
                return

            meeting.status = "TRANSCRIBING"
            meeting.processing_progress = 5
            meeting.error_code = None
            meeting.error_message = None
            db.session.commit()

            prefer_qwen = (_realtime_refine_use_qwen() if meeting.live_transcription
                           else _offline_prefer_qwen(meeting))
            asr_result = _transcribe(meeting, prefer_qwen=prefer_qwen)
            transcript_rows = merge_offline_transcript_rows(asr_result["rows"])
            if not transcript_rows:
                raise RuntimeError("没有可用的转写片段，已保留原录音和已有逐字稿")

            # ── Qwen3.5-4B 中文 ASR 文本纠错 ──
            # 写库前对 FunASR 输出做逐条修字（同音字、字串错配、标点/断句）。
            # 与 _run_realtime_refine 完全对称：由 REALTIME_REFINE_TEXT_CORRECT
            # 控制（默认开启）；上游失败 / 超时 / 单条触发守卫都回退原文，
            # 绝不阻塞离线处理主链路，也绝不改动发言人与时间戳。
            try:
                from services.hotword_pinyin_fix import fix_transcript_rows
                py_fix = fix_transcript_rows(transcript_rows)
                if py_fix.get("applied"):
                    logging.getLogger(__name__).info(
                        "[offline] meeting=%s 拼音热词规则修正 %d 处 (rows=%d): %s",
                        meeting_id, py_fix["applied"], py_fix["rowsChanged"], py_fix.get("samples"),
                    )
            except Exception as py_exc:
                logging.getLogger(__name__).warning("[offline] meeting=%s 拼音热词规则修正跳过: %s", meeting_id, py_exc)

            try:
                rows_for_correct = [r for r in transcript_rows if not r.get("qwen_asr_applied")]
                if rows_for_correct:
                    correct_stat = correct_transcript_rows(
                        rows_for_correct,
                        topic=meeting.title or "会议纪要",
                    )
                else:
                    correct_stat = {"enabled": False, "total": 0, "accepted": 0, "rejected": 0, "skipped": 0, "reason": "qwen_asr_applied"}
                logging.getLogger(__name__).info(
                    "[offline] meeting=%s 文本纠错完成 enabled=%s total=%d accepted=%d rejected=%d skipped=%d reason=%s",
                    meeting_id,
                    correct_stat.get("enabled"),
                    correct_stat.get("total"),
                    correct_stat.get("accepted"),
                    correct_stat.get("rejected"),
                    correct_stat.get("skipped"),
                    correct_stat.get("reason"),
                )
            except Exception as correct_exc:  # 双层兜底：内部已 catch，仍防御
                logging.getLogger(__name__).warning(
                    "[offline] meeting=%s 文本纠错异常，回退原文: %s", meeting_id, correct_exc)

            _replace_previous_transcripts(meeting)
            for row in transcript_rows:
                db.session.add(
                    TranscriptSegment(
                        meeting_id=meeting.id,
                        speaker=row["speaker"],
                        speaker_id=row["speaker_id"],
                        role=row["role"],
                        content=row["content"],
                        timestamp_label=row["timestamp"],
                        offset_ms=row["offset_ms"],
                        start_ms=row["start_ms"],
                        end_ms=row["end_ms"],
                        is_highlight=False,
                        qwen_refined=bool(row.get("qwen_asr_applied")),
                    )
                )
            db.session.flush()
            update_meeting_transcript_highlights(meeting.id)

            keywords = build_keywords((item["content"] for item in transcript_rows))
            meeting.keywords.delete()
            for kw in keywords:
                db.session.add(
                    MeetingKeyword(
                        meeting_id=meeting.id,
                        keyword=kw["keyword"],
                        weight=kw["weight"],
                        is_focus=kw["is_focus"],
                    )
                )

            meeting.transcript_count = len(transcript_rows)
            meeting.processing_progress = 90
            meeting.error_code = None
            meeting.error_message = None
            db.session.commit()

            # 收尾：转 mp3（小程序/浏览器通用播放）+ 回填音频时长。失败不阻断完成。
            try:
                _finalize_audio_for_playback(meeting)
            except Exception as exc:  # pragma: no cover
                logging.getLogger(__name__).warning(
                    "[finalize-audio] meeting=%s 收尾失败: %s", meeting_id, exc)

            time.sleep(0.1)
            meeting.status = "COMPLETED"
            meeting.processing_progress = 100
            summarize = (meeting.task_type or "").upper() != "TRANSCRIPT_ONLY"
            meeting.summary_status = "GENERATING" if summarize else "IDLE"
            db.session.commit()

        if summarize:
            enqueue_summary_generation(app, meeting_id)
    except Exception as exc:  # pragma: no cover
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if meeting:
                meeting.status = "FAILED"
                meeting.error_code = _classify_process_error(exc)
                meeting.error_message = str(exc)
                db.session.commit()
    finally:
        lock.release()


def _run_realtime_refine(app, meeting_id: int) -> None:
    """实时会议落幕后，用离线 pipeline 整段重跑，覆盖原 transcript / 发言人。

    设计上的几个关键约束（与 :func:`_run_offline_processing` 区别）：
    - 不修改 ``meeting.status`` —— 实时已经是 ``COMPLETED``，refine 期间也保持。
      用 ``meeting.refine_status`` 单独表示进度，前端据此提示"正在用离线引擎修正"。
    - **失败时不删旧 transcript**：先拿到离线结果再做事务覆盖，任何异常都让用户继续看到
      实时转录的兜底版本。
    - 重跑会清空 ``meeting_speakers`` 索引——离线 diarize 的发言人 id 命名空间和
      实时不一样，必须重建，否则前端会显示一些已经不存在的占位发言人。
    - ``focus_segments`` 完整保留，最后通过 :func:`update_meeting_transcript_highlights`
      重新把 ``is_highlight`` 算到新 transcript 行上。
    - 完成后再触发一次 summary 生成（覆盖原来的纪要）。
    """
    log = logging.getLogger(__name__)
    lock = _meeting_lock(meeting_id)
    if not lock.acquire(blocking=False):
        log.info("[refine] meeting=%s 锁占用中，跳过本次入队", meeting_id)
        return
    try:
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if not meeting:
                return

            # 只处理实时会议；导入会议本身就是离线 pipeline，无需 refine。
            if str(meeting.source_type or "").upper() != "REALTIME":
                log.info("[refine] meeting=%s 非实时会议，忽略", meeting_id)
                return

            audio_source = _resolve_audio_source(meeting)
            if not audio_source:
                meeting.refine_status = "FAILED"
                meeting.error_code = "REFINE_NO_AUDIO"
                meeting.error_message = "找不到实时会议录音文件，无法进行离线修正"
                db.session.commit()
                log.warning("[refine] meeting=%s 无录音文件，refine_status=FAILED", meeting_id)
                return

            meeting.refine_status = "RUNNING"
            # 清掉之前一次 refine 失败的错误信息（如果有）
            if meeting.error_code in ("REFINE_FAILED", "REFINE_NO_AUDIO"):
                meeting.error_code = None
                meeting.error_message = None
            db.session.commit()

            log.info("[refine] meeting=%s 启动离线整段修正，audio=%s", meeting_id, audio_source)

        # ── 给实时 WS in-flight 任务一个读到 refine_status=RUNNING 的窗口 ──
        # 实时 WS 的 enrich-drain / batch-optimize 都跑在 ThreadPoolExecutor 里，
        # 提交 transcript_segments 的 UPDATE 是异步排队的。即使我们在 `_commit_segments`
        # 里做了 `db.session.refresh(meeting)` 守卫，仍可能有任务正卡在 ASR / aligner
        # 上未读到 refine_status，等返回时已经准备 commit。短暂 sleep 给它们一个
        # 自我退出的机会。完整证据见 m_131 的故障：refine INSERT 后 1.9s 内被
        # WS 端 stale `current_open_row_id` 的 UPDATE 覆盖。
        # 注意 sleep 必须在 app_context 之外（之前 with 块已结束），避免长时间占用 session。
        try:
            drain_wait = float(os.getenv("REALTIME_REFINE_DRAIN_WAIT_SEC") or "3")
        except (TypeError, ValueError):
            drain_wait = 3.0
        if drain_wait > 0:
            log.info("[refine] meeting=%s 等待实时 WS in-flight 任务排空 ~%.1fs", meeting_id, drain_wait)
            time.sleep(drain_wait)

        # ── 让 refine 等到 funasr_server 上没有其他 streaming 会议在跑 ──
        # 避免和新会议的 flush 推理抢 GPU；超时会强制推进，确保 refine 不会
        # 在用户连续录制时永远 starve。
        try:
            idle_wait = float(os.getenv("REALTIME_REFINE_WAIT_IDLE_SEC") or "30")
        except (TypeError, ValueError):
            idle_wait = 30.0
        _wait_for_idle_streaming(app, meeting_id, max_wait_sec=idle_wait)

        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if not meeting:
                return
            if (meeting.refine_status or "").upper() != "RUNNING":
                # 防御：状态被人改回去了就不再继续。
                log.warning("[refine] meeting=%s refine_status=%s, 取消", meeting_id, meeting.refine_status)
                return

            # ── 跑离线 ASR（先拿结果再覆盖，避免丢用户数据） ──
            # 显式 prefer_qwen 让"实时会议 refine"与"用户主动上传离线会议"在 Qwen 混合
            # 开关上彻底独立：实时 refine 默认走 FunASR-only，避免长片段语言模型幻听；
            # 离线上传保留 OFFLINE_ASR_USE_QWEN 行为（在服务端按环境变量决定）。
            asr_result = _transcribe(meeting, prefer_qwen=_realtime_refine_use_qwen())
            transcript_rows = asr_result.get("rows") or []
            if not transcript_rows:
                raise RuntimeError("离线 ASR 返回空 transcript")

            # ── Qwen3.5-4B 中文 ASR 文本纠错 ──
            # 在写库之前对 FunASR 输出做逐条修字（同音字、字串错配等）。
            # 由 REALTIME_REFINE_TEXT_CORRECT 控制（默认开启）；上游失败 / 超时 /
            # 单条触发幻听守卫都会回退原文，绝不阻塞 refine 流程本身。
            try:
                from services.hotword_pinyin_fix import fix_transcript_rows
                py_fix = fix_transcript_rows(transcript_rows)
                if py_fix.get("applied"):
                    log.info(
                        "[refine] meeting=%s 拼音热词规则修正 %d 处 (rows=%d): %s",
                        meeting_id, py_fix["applied"], py_fix["rowsChanged"], py_fix.get("samples"),
                    )
            except Exception as py_exc:
                log.warning("[refine] meeting=%s 拼音热词规则修正跳过: %s", meeting_id, py_exc)

            try:
                rows_for_correct = [r for r in transcript_rows if not r.get("qwen_asr_applied")]
                if rows_for_correct:
                    correct_stat = correct_transcript_rows(
                        rows_for_correct,
                        topic=meeting.title or "会议纪要",
                    )
                else:
                    correct_stat = {"enabled": False, "total": 0, "accepted": 0, "rejected": 0, "skipped": 0, "reason": "qwen_asr_applied"}
                log.info(
                    "[refine] meeting=%s 文本纠错完成 enabled=%s total=%d accepted=%d rejected=%d skipped=%d reason=%s",
                    meeting_id,
                    correct_stat.get("enabled"),
                    correct_stat.get("total"),
                    correct_stat.get("accepted"),
                    correct_stat.get("rejected"),
                    correct_stat.get("skipped"),
                    correct_stat.get("reason"),
                )
            except Exception as correct_exc:  # 双层兜底：内部已经 catch，但仍然防御
                log.warning("[refine] meeting=%s 文本纠错异常，回退原文: %s", meeting_id, correct_exc)

            # ── 事务覆盖：删旧 transcript / meeting_speakers，插新 ──
            # transcript_segments 与 meeting_speakers 都按 meeting_id 隔离，
            # 删的范围明确，没有跨会议风险。
            _replace_previous_transcripts(meeting)

            for row in transcript_rows:
                db.session.add(
                    TranscriptSegment(
                        meeting_id=meeting.id,
                        speaker=row["speaker"],
                        speaker_id=row["speaker_id"],
                        role=row.get("role") or "",
                        content=row["content"],
                        timestamp_label=row["timestamp"],
                        offset_ms=row["offset_ms"],
                        start_ms=row["start_ms"],
                        end_ms=row["end_ms"],
                        is_highlight=False,
                        qwen_refined=bool(row.get("qwen_asr_applied")),
                    )
                )
            db.session.flush()
            update_meeting_transcript_highlights(meeting.id)

            # ── 关键词 ──
            keywords = build_keywords((item["content"] for item in transcript_rows))
            meeting.keywords.delete()
            for kw in keywords:
                db.session.add(
                    MeetingKeyword(
                        meeting_id=meeting.id,
                        keyword=kw["keyword"],
                        weight=kw["weight"],
                        is_focus=kw["is_focus"],
                    )
                )

            meeting.transcript_count = len(transcript_rows)
            meeting.status = "COMPLETED"
            meeting.processing_progress = 100
            meeting.refine_status = "COMPLETED"
            summarize = (meeting.task_type or "").upper() != "TRANSCRIPT_ONLY"
            if summarize:
                meeting.summary_status = "GENERATING"
            meeting.error_code = None
            meeting.error_message = None
            db.session.commit()

            log.info(
                "[refine] meeting=%s 修正完成，transcript=%d, keywords=%d",
                meeting_id, len(transcript_rows), len(keywords),
            )

        # ── 入队重新生成总结（用新的 transcript） ──
        # summary 失败不影响 refine 自身的成功状态。
        if summarize:
            enqueue_summary_generation(app, meeting_id)
    except Exception as exc:
        import traceback
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if meeting:
                meeting.refine_status = "FAILED"
                meeting.error_code = _classify_process_error(exc, "REFINE_FAILED")
                meeting.error_message = str(exc)
                db.session.commit()
        logging.getLogger(__name__).warning(
            "[refine] meeting=%s 失败，已保留实时转录: %s\n%s",
            meeting_id, exc, traceback.format_exc(),
        )
    finally:
        lock.release()


def _summary_template_payload(template: SummaryTemplate | None) -> dict | None:
    if not template:
        return None
    return {
        "id": f"st_{template.id}",
        "name": template.name,
        "prompt": template.prompt or "",
        "templateFileName": template.template_file_name,
    }


def _upsert_summary_row(
    meeting_id: int,
    mode: str,
    payload: dict,
    metadata: dict | None = None,
    summary_template_id: int | None = None,
) -> None:
    row = MeetingSummary.query.filter_by(meeting_id=meeting_id, mode=mode).first()
    if not row:
        row = MeetingSummary(meeting_id=meeting_id, mode=mode)
        db.session.add(row)

    row.summary_template_id = summary_template_id
    row.topic = payload.get("topic") or ""
    row.conclusions = json.dumps(payload.get("conclusions") or [], ensure_ascii=False)
    row.decisions = json.dumps(payload.get("decisions") or [], ensure_ascii=False)
    row.todos = json.dumps(payload.get("todos") or [], ensure_ascii=False)
    if metadata is not None and hasattr(row, "metadata_json"):
        row.metadata_json = json.dumps(metadata, ensure_ascii=False)


def _run_summary_generation(app, meeting_id: int, _retry: int = 0) -> None:
    MAX_RETRIES = 1
    # 锁等待超时：思考模式下单次总结可能 60-300s（详见 summary_server.py 的
    # SUMMARY_THINKING_MAX_NEW_TOKENS=8192）。这里给 300s 以上的等待空间，
    # 让"离线 ASR 自动总结 → refine 完成又触发总结"这种短时间内的双触发可以排队。
    # 通过 SUMMARY_LOCK_TIMEOUT_SEC 调整；非思考模式可降回 30 节省失败兜底时间。
    try:
        lock_timeout_sec = float(os.getenv("SUMMARY_LOCK_TIMEOUT_SEC") or "300")
    except (TypeError, ValueError):
        lock_timeout_sec = 300.0
    lock = _meeting_lock(meeting_id)
    if not lock.acquire(timeout=lock_timeout_sec):
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if meeting:
                meeting.summary_status = "FAILED"
                meeting.error_code = "SUMMARY_LOCK_TIMEOUT"
                meeting.error_message = (
                    f"总结任务锁等待超时（{int(lock_timeout_sec)}s），"
                    "可能上一次总结仍在生成（思考模式较慢），请稍后再试"
                )
                db.session.commit()
        return
    lock_held = True
    try:
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if not meeting:
                return

            meeting.summary_status = "GENERATING"
            db.session.commit()
            summary_template = resolve_enabled_summary_template(meeting.summary_template)
            if meeting.summary_template_id and not summary_template:
                meeting.summary_template_id = None
                db.session.commit()
            summary_template_meta = _summary_template_payload(summary_template)

            transcript_rows = [
                {
                    "content": item.content,
                    "id": item.id,
                    "speaker": item.speaker,
                    "speaker_id": item.speaker_id,
                    "offset_ms": item.offset_ms,
                    "start_ms": item.start_ms,
                    "end_ms": item.end_ms,
                }
                for item in meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()
            ]

            if not transcript_rows:
                meeting.summary_status = "FAILED"
                meeting.error_code = "NO_TRANSCRIPT"
                meeting.error_message = "尚无可供总结的逐字稿，请先转写录音"
                db.session.commit()
                return

            # 确保总结模型可用（summary_server + transformers）
            ensure_result = _ensure_summary()
            if ensure_result.get("status") not in ("ok", "already_running"):
                meeting.summary_status = "FAILED"
                meeting.error_code = "SUMMARY_MODEL_UNAVAILABLE"
                meeting.error_message = ensure_result.get("error", "总结模型启动失败")
                db.session.commit()
                return

            resolve_pending_focus_segments(meeting)

            focus_rows = [
                {
                    "start_offset_ms": item.start_offset_ms,
                    "end_offset_ms": item.end_offset_ms,
                    "raw_start_offset_ms": item.raw_start_offset_ms,
                    "raw_end_offset_ms": item.raw_end_offset_ms,
                    "boundary_status": item.boundary_status,
                    "boundary_source": item.boundary_source,
                }
                for item in meeting.focus_segments.order_by(FocusSegment.start_offset_ms.asc()).all()
                if item.end_offset_ms is not None
            ]
            focus_transcript_rows = build_focus_transcript_rows(transcript_rows, focus_rows)
            summary_result = call_summary_provider(
                meeting.title or "会议纪要",
                transcript_rows,
                focus_rows,
                focus_transcript_rows,
                summary_template=summary_template_meta,
            )
            all_summary = summary_result["all"]
            metadata = summary_result.get("metadata") or {}
            if summary_template_meta:
                metadata["summary_template"] = summary_template_meta
            _upsert_summary_row(
                meeting.id,
                "all",
                all_summary,
                metadata=metadata,
                summary_template_id=summary_template.id if summary_template else None,
            )
            try:
                target_chars = int(os.getenv("SUMMARY_CHUNK_TARGET_CHARS") or os.getenv("SUMMARY_HTTP_CHUNK_CHARS") or 4000)
                max_chars = int(os.getenv("SUMMARY_CHUNK_MAX_CHARS") or max(target_chars + 200, 6000))
                chunks = build_transcript_chunks(transcript_rows, target_chars=target_chars, max_chars=max_chars)
                replace_meeting_text_chunks(
                    db,
                    meeting.id,
                    chunks,
                    summaries=metadata.get("chunk_summaries") if isinstance(metadata, dict) else None,
                )
            except Exception:
                logging.getLogger(__name__).warning(
                    "持久化会议分块 manifest 失败 meeting_id=%s", meeting.id, exc_info=True,
                )

            focus_summary = summary_result.get("focus")
            if focus_summary:
                _upsert_summary_row(
                    meeting.id,
                    "focus",
                    focus_summary,
                    summary_template_id=summary_template.id if summary_template else None,
                )
            else:
                _upsert_summary_row(
                    meeting.id,
                    "focus",
                    build_fallback_focus_summary(all_summary),
                    summary_template_id=summary_template.id if summary_template else None,
                )

            # If title is default/empty, let summary topic overwrite it.
            if not meeting.title or meeting.title.startswith("导入会议"):
                meeting.title = all_summary["topic"] or meeting.title

            meeting.summary_status = "COMPLETED"
            meeting.error_code = None
            meeting.error_message = None
            db.session.commit()
    except Exception as exc:  # pragma: no cover
        import traceback
        log = logging.getLogger(__name__)
        log.warning(
            "总结生成失败 meeting_id=%s (attempt %d/%d): %s\n%s",
            meeting_id, _retry + 1, MAX_RETRIES + 1, exc, traceback.format_exc(),
        )
        if _retry < MAX_RETRIES and (
            "timed out" in str(exc).lower()
            or "cuda out of memory" in str(exc).lower()
            or "out of memory" in str(exc).lower()
        ):
            # External ASR stays available across summary retries.
            log.info("总结失败可重试，%ds 后自动重试 meeting_id=%s", 5, meeting_id)
            lock.release()
            lock_held = False
            time.sleep(5)
            _run_summary_generation(app, meeting_id, _retry=_retry + 1)
            return
        with app.app_context():
            meeting = db.session.get(Meeting, meeting_id)
            if meeting:
                meeting.summary_status = "FAILED"
                meeting.error_code = _classify_process_error(exc, "SUMMARY_FAILED")
                meeting.error_message = str(exc)
                db.session.commit()
    finally:
        if lock_held:
            lock.release()
