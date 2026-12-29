"""Realtime WebSocket for the local pipeline or an explicitly authorized cloud stream.

The cloud path follows olume-meet@b53e100 routes/realtime_ws.py. It streams
incremental bytes, commits upstream utterances and skips local enrichment.

Architecture (2026-05-13 Phase 1: 流式 ASR 主链路改为 FunASR)
------------
1. Audio chunks arrive from browser every ~2 s (webm/opus 容器或 PCM s16le).
2. All raw bytes are accumulated into a contiguous buffer so that the
   complete audio container remains valid for ffmpeg 解码。
3. 整个会议持有一条到 FunASR streaming 服务的长连接 (`FunASRStreamingSession`):
   • CIF 架构按音频帧计数对齐输出，物理上不会"复读"——根除旧 Qwen3-ASR
     在贪心解码下的 repetition loop 病态。
   • 跨 chunk 通过服务端 cache 维持上下文，主链路只需推送增量 PCM。
4. Every *asr_interval* chunks → ``asr_session.submit_segment``：
   全量 webm → wav → 抽取 [上次截止, 当前末尾) 的 PCM → 上游 stride 切片送入。
   段尾把累积 partial 文本作为 ``complete`` 投递给 token_queue。
5. Every *enrich_interval* chunks → batch post-process:
   • ForcedAligner  → precise word/char timestamps
   • FunASR cam++   → speaker diarization
   Results update existing rows and push ``transcript_update``.
6. Focus segment start/end handled via JSON messages.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, Future, TimeoutError as FuturesTimeoutError
from queue import Queue, Empty
from typing import Any

from flask import request
from flask_jwt_extended import decode_token
from simple_websocket.errors import ConnectionClosed

from extensions import db, sock
from models.meeting import Meeting
from models.meeting_keyword import MeetingKeyword
from models.meeting_speaker import MeetingSpeaker
from models.focus_segment import FocusSegment
from models.transcript_segment import TranscriptSegment
from services import volc_stream, volcengine
from services.recognition import OPEN_STREAM_HANDLERS, audio_lock
from services.focus_boundary import update_meeting_transcript_highlights
from services.forced_aligner import (
    align_segments_timestamps,
    call_forced_aligner,
    split_segment_by_boundaries,
)
from services.mock_ai import build_keywords
from services.realtime_asr import convert_full_and_trim
from services.realtime_asr_funasr import FunASRStreamingSession
from services.task_runner import (
    MEETING_IN_PROGRESS_ERROR_CODE,
    MEETING_IN_PROGRESS_MESSAGE,
    CAPTURE_LOCK,
    finish_realtime_session,
    try_start_realtime_session,
)
from services.realtime_clock import choose_focus_clock_ms, choose_focus_marker_ms, choose_realtime_clock_base_ms
from services.realtime_commit import (
    _int_env,
    can_append_transcript,
    defer_max_retries,
    is_strict_speaker_commit,
    normalize_punctuation,
    parse_merge_max_gap_ms,
    should_fallback_to_default_speaker,
    should_update_canonical,
    strip_asr_weak_terminator,
)
from services.realtime_punc import punctuate_if_needed
from services.realtime_speaker import (
    MIN_SEGMENT_MS_FOR_NEW_SPEAKER,
    _cosine_similarity,
    _embedding_list,
    assign_speaker_to_segment,
    backfill_diarization_segment_embeddings,
    blend_embeddings,
    call_speaker_diarization,
    match_segment_to_canonical,
    speaker_index,
    speaker_label,
)
from services.speaker_profile_match import (
    ProfileState,
    is_default_speaker_name,
    load_profiles_for_user,
    match_embedding as match_profile_embedding,
)
from utils.timezone import now_china

logger = logging.getLogger(__name__)


# ── Helpers ──────────────────────────────────────────────────────────────────


def _normalize_meeting_pk(meeting_id) -> int:
    v = str(meeting_id).strip()
    if v.startswith("m_"):
        v = v[2:]
    return int(v)


def _extract_user_id():
    token = (request.args.get("token") or "").strip()
    if not token:
        return None
    try:
        from models.token_blocklist import TokenBlocklist
        payload = decode_token(token)
        if (payload.get("type") != "access" or not payload.get("jti")
                or TokenBlocklist.query.filter_by(jti=payload["jti"]).first()):
            return None
        return int(payload.get("sub"))
    except Exception:
        return None


def _format_hm(ms: int) -> str:
    s = max(0, int(ms // 1000))
    return f"{(s // 3600) % 24:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


# Punctuation sets for merging adjacent transcript fragments without gluing words.
_MERGE_PUNCT_END = frozenset("。！？；，、,.!?;…""''）】》〉")
_MERGE_PUNCT_START = frozenset("。！？；，、,.!?…（【《「『")
_BOUNDARY_TRIM_PUNCT = "，,。.！!?？；; \t\u3000"


def _strip_boundary_overlap(prev: str, curr: str, *, min_overlap: int = 3, max_overlap: int = 32) -> str:
    """裁掉 ``curr`` 与 ``prev`` 末尾重叠的前缀。

    Qwen3-ASR 在贪心解码下，相邻流式 chunk 经常会"复读"上一段尾巴
    （例如 ``两个人，一个富。`` + ``两个人，一个富，一个贵。`` 的拼接），
    本函数寻找 ``curr`` 中能在 ``prev`` 末尾窗口内匹配到的最长前缀并裁掉，
    避免合并 transcript 时把这种重复堆砌出来。

    - ``min_overlap`` 至少要重叠多少个字符才裁切；过短（1~2 字）容易误伤
      正常的语气词。
    - ``max_overlap`` 控制扫描窗口大小，避免 O(n^2)。
    """
    if not prev or not curr:
        return curr
    cap = min(len(curr), max_overlap)
    if cap < min_overlap:
        return curr
    tail_window = prev[-(max_overlap + 8):] if len(prev) > max_overlap + 8 else prev
    for k in range(cap, min_overlap - 1, -1):
        prefix = curr[:k]
        if prefix and prefix in tail_window:
            return curr[k:].lstrip(_BOUNDARY_TRIM_PUNCT)
    return curr


def _join_merged_segment_contents(segments: list[Any]) -> str:
    """Join segment texts; insert ， when neither side already has boundary punctuation.

    在拼接前先用 :func:`_strip_boundary_overlap` 裁掉与上一段尾巴重复的前缀，
    显著缓解流式 ASR 在 chunk 边界处的重复粘连。
    """
    parts: list[str] = []
    for item in segments:
        if isinstance(item, str):
            parts.append(item.strip())
        elif isinstance(item, dict):
            parts.append(str(item.get("content") or "").strip())
        else:
            parts.append(str(getattr(item, "content", None) or "").strip())
    parts = [p for p in parts if p]
    if not parts:
        return ""
    out = parts[0]
    for raw in parts[1:]:
        t = _strip_boundary_overlap(out, raw)
        if not t:
            continue
        out = strip_asr_weak_terminator(out, t)
        if out and t:
            lc, fc = out[-1], t[0]
            if lc not in _MERGE_PUNCT_END and fc not in _MERGE_PUNCT_START:
                out += "，"
        out += t
    # 拼接缝隙 + 标点恢复叠加可能产生「，，」「，。」等重复标点，统一折叠并去掉悬空前导标点。
    return normalize_punctuation(out)


def _latest_end_ms(meeting_id: int) -> int:
    row = (
        TranscriptSegment.query.filter_by(meeting_id=meeting_id)
        .order_by(TranscriptSegment.end_ms.desc(), TranscriptSegment.id.desc())
        .first()
    )
    return int(row.end_ms or row.offset_ms or 0) if row else 0


def _latest_transcript_row(meeting_id: int) -> TranscriptSegment | None:
    return (
        TranscriptSegment.query.filter_by(meeting_id=meeting_id)
        .order_by(TranscriptSegment.end_ms.desc(), TranscriptSegment.id.desc())
        .first()
    )


def _wall_elapsed_ms(meeting: Meeting) -> int:
    if not meeting.started_at:
        return 0
    return max(0, int((now_china() - meeting.started_at).total_seconds() * 1000))


def _meeting_elapsed_ms(meeting: Meeting) -> int:
    latest = _latest_end_ms(meeting.id)
    wall = _wall_elapsed_ms(meeting)
    return choose_realtime_clock_base_ms(latest, wall)


def _speaker_sort_key(speaker_id: str) -> tuple[int, str]:
    idx = speaker_index(str(speaker_id or ""))
    return (idx if idx is not None else 10**9, str(speaker_id or ""))


def _initial_speaker_registry(meeting_id: int) -> list[MeetingSpeaker]:
    return (
        MeetingSpeaker.query.filter_by(meeting_id=meeting_id)
        .order_by(MeetingSpeaker.id.asc())
        .all()
    )


CAPTURE_IDLE_SECONDS = 45


# ── WebSocket endpoint ───────────────────────────────────────────────────────

def _finish_stream_if_live(meeting_id: int, status: str) -> None:
    # A socket can drain after HTTP already saved audio or switched to recording.
    # A conditional UPDATE cannot overwrite the worker's more recent state.
    Meeting.query.filter(
        Meeting.id == meeting_id, Meeting.status == 'TRANSCRIBING',
        Meeting.ended_at.is_(None), Meeting.recording_digest.is_(None), Meeting.cloud_stream_digest.is_(None),
        Meeting.realtime_transcription.is_not(False),
    ).update({
        Meeting.status: status,
        Meeting.connection_status: "INTERRUPTED" if status in ("INTERRUPTED", "FAILED") else "CONNECTED",
    }, synchronize_session=False)
    db.session.commit()


@sock.route("/ws/meetings/<meeting_id>/realtime")
def ws_meeting_realtime(ws, meeting_id):  # noqa: C901 – inherently complex handler
    # ── Auth ──
    user_id = _extract_user_id()
    if not user_id:
        ws.send(json.dumps({"type": "error", "message": "未授权访问"}))
        return
    try:
        pk = _normalize_meeting_pk(meeting_id)
    except Exception:
        ws.send(json.dumps({"type": "error", "message": "会议ID非法"}))
        return
    # A client cannot bypass the saved mode or reopen a completed recording.
    with audio_lock(pk), CAPTURE_LOCK:
        meeting = Meeting.query.filter_by(id=pk, user_id=user_id).first()
        if not meeting:
            ws.send(json.dumps({"type": "error", "message": "会议不存在"}))
            return
        if "recordingId" in request.args and request.args["recordingId"] != meeting.recording_id:
            ws.send(json.dumps({"type": "error", "code": "RECORDING_MISMATCH",
                                "message": "录音与会议不符，请保留原录音"}))
            return
        if pk in OPEN_STREAM_HANDLERS:
            ws.send(json.dumps({"type": "error", "code": MEETING_IN_PROGRESS_ERROR_CODE,
                                "message": MEETING_IN_PROGRESS_MESSAGE}))
            return
        uses_cloud_asr = meeting.recognition_engine == "volcengine"
        resuming = meeting.status == "PAUSED" and meeting.resume_offset_ms is not None
        if (not meeting.live_transcription or meeting.ended_at or meeting.recording_digest
                or meeting.cloud_stream_digest or (uses_cloud_asr and meeting.status != "CREATED" and not resuming)):
            ws.send(json.dumps({"type": "error", "code": "REALTIME_DISABLED",
                                "message": "本场会议不接受实时转写"}))
            return
        ok, guard = try_start_realtime_session(meeting.id, user_id)
        if not ok:
            ws.send(json.dumps({
                "type": "error",
                "code": guard.get("code") or MEETING_IN_PROGRESS_ERROR_CODE,
                "message": guard.get("message") or MEETING_IN_PROGRESS_MESSAGE,
            }, ensure_ascii=False))
            return
        try:
            meeting.status = "TRANSCRIBING"
            meeting.connection_status = "CONNECTED"
            meeting.started_at = meeting.started_at or now_china()
            db.session.commit()
        except Exception:
            db.session.rollback()
            finish_realtime_session(pk)
            raise
        OPEN_STREAM_HANDLERS.add(pk)

    # Cover setup too. A configuration error or a failed speaker lookup used
    # to escape before the receive loop, permanently occupying the live slot.
    status = "FAILED"
    try:
        status = _run_meeting_stream(ws, meeting, user_id, uses_cloud_asr, resuming)
    except Exception as exc:
        db.session.rollback()
        logger.warning("[ASR] 实时处理异常 meeting=%d (%s)", pk, type(exc).__name__)
        try:
            ws.send(json.dumps({"type": "error", "message": "实时转写中断，请保留录音"}, ensure_ascii=False))
        except Exception:
            pass
    finally:
        with audio_lock(pk), CAPTURE_LOCK:
            try:
                _finish_stream_if_live(pk, status)
            except Exception:
                db.session.rollback()
                logger.warning("会议状态更新失败 meeting_id=%s", pk)
            finally:
                OPEN_STREAM_HANDLERS.discard(pk)
                finish_realtime_session(pk)


def _run_meeting_stream(ws, meeting: Meeting, user_id: int, uses_cloud_asr: bool, resuming: bool) -> str:
    pk = meeting.id
    # ── Config ──
    asr_interval = max(1, _int_env("REALTIME_ASR_INTERVAL_CHUNKS", 2))
    # 触发 ASR 的最小累积音频间隔（墙钟毫秒）。
    #
    # ``asr_interval`` 是"按收到的消息个数"触发，隐含假设每个消息 ≈ 2s 音频
    # （PC 端 MediaRecorder.start(2000) 的模式）。但小程序 Folio BLE 每个消息仅
    # ~11ms，会让 FunASR streaming 每次只拿到 50-200ms 的微片段反复推理 + 频繁
    # flush → 碎片化乱码（与 PC 端质量差异的根因）。
    #
    # 这里追加一道"墙钟最小间隔"门限：无论上游消息多碎，都至少累积约这么久的
    # 音频才喂一次 FunASR，把小程序的微包对齐到 PC 的 ~2s 节奏。end / 断线时的
    # 最终触发用 force 放行，不受此限，确保尾部音频不丢。实时场景下墙钟时间≈音频
    # 时长；submit_segment 内部仍按真实 PCM 增量处理，节流只影响"多久识别一次"，
    # 不会丢音频（all_raw_audio 累积全部字节，每次全量解码抽增量）。
    asr_min_submit_interval_ms = max(0, _int_env("REALTIME_ASR_MIN_SUBMIT_INTERVAL_MS", 1800))
    enrich_interval = max(asr_interval + 1, _int_env("REALTIME_ENRICH_INTERVAL_CHUNKS", 5))
    # Max gap (ms) between prev.end and next.start to merge same-speaker rows.
    # <=0 / 非法值视为配置错误，由 parse_merge_max_gap_ms 退回默认 3000，避免
    # 跨任意长静默把同一发言人粘连到同一张卡片（休会 10 分钟后继续讲也合并）。
    merge_max_gap_ms = parse_merge_max_gap_ms(os.getenv("REALTIME_MERGE_MAX_GAP_MS"), default=3000)
    strict_speaker_commit = is_strict_speaker_commit()
    _legacy_defer_max = max(2, defer_max_retries()) if defer_max_retries() > 0 else 2

    # ── State ──
    chunk_count = 0
    total_audio_bytes = 0
    base_offset_ms = max(_latest_end_ms(meeting.id), int(meeting.resume_offset_ms or 0))
    stream_offset_ms: int = base_offset_ms
    session_ended = False
    upstream_failed = False
    policy_checked_at = time.monotonic()
    audio_stream_config: dict[str, Any] = {
        "format": "",
        "sample_rate": 16000,
        "channels": 1,
        "bits_per_sample": 16,
    }

    cloud_digest = hashlib.sha256() if uses_cloud_asr else None
    cloud_speakers: dict[tuple[str, str | None], MeetingSpeaker] = {}
    all_raw_audio = bytearray()
    asr_processed_ms: int = 0
    # 上次实际提交 submit 的 monotonic 秒，用于"墙钟最小间隔"节流（见 asr_min_submit_interval_ms）。
    asr_last_submit_wall: float = 0.0

    # ASR pipeline (FunASR paraformer-zh-streaming long-lived session).
    # 每个会议持有一条到 FunASR streaming 服务的 WebSocket 长连接，
    # streaming session 内部跨 chunk 维持 cache，主循环按 *asr_interval* 触发
    # ``submit_segment`` 推送增量 PCM。partial / complete 通过 token_queue
    # 沿用与 Qwen 时代一致的协议送回 _drain_asr。
    asr_queue: Queue = Queue()
    asr_session: FunASRStreamingSession | None = None
    asr_submit_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr-submit")
    asr_submit_future: Future | None = None
    asr_last_chunk = 0

    # Enrichment pipeline
    enrich_future: Future | None = None
    pending_enrich: list[dict[str, Any]] = []
    pending_chunk_key = int(db.session.query(db.func.max(TranscriptSegment.source_chunk_key))
                            .filter_by(meeting_id=pk).scalar() or 0) if resuming else 0
    canonical_speaker_registry = _initial_speaker_registry(meeting.id)

    # Voiceprint auto-labeling: 加载全局声纹档案（跨账号共享）；
    # 当会议所属用户的 ``VoiceprintSetting.auto_label_enabled=False`` 时返回空列表。
    # ``profile_assigned_ids`` 用于避免把同一个档案绑定到多个 canonical speaker。
    speaker_profiles: list[ProfileState] = [] if uses_cloud_asr else load_profiles_for_user(meeting.user_id)
    profile_assigned_ids: set[int] = set()
    profile_bound_speaker_ids: dict[int, str] = {}

    # Closed-card batch overwrite pipeline
    optimize_executor = ThreadPoolExecutor(max_workers=1)
    optimize_future: Future | None = None
    optimize_current_job: dict[str, Any] | None = None
    pending_optimize_jobs: list[dict[str, Any]] = []
    optimizing_transcript_ids: set[int] = set()
    optimized_transcript_ids: set[int] = set()

    # Focus
    in_focus = False
    active_focus = (
        meeting.focus_segments.filter(
            FocusSegment.raw_end_offset_ms.is_(None),
            FocusSegment.end_offset_ms.is_(None),
        ).order_by(FocusSegment.id.asc()).first()
    )
    in_focus = active_focus is not None

    # Keywords
    kw_counter = 0

    executor = ThreadPoolExecutor(max_workers=4)
    latest_row = _latest_transcript_row(meeting.id)
    current_open_row_id: int | None = int(latest_row.id) if latest_row else None

    ready_elapsed_ms = base_offset_ms if resuming else int(_meeting_elapsed_ms(meeting))
    session_clock_origin = time.monotonic()

    session_options = dict(
        token_queue=asr_queue, base_offset_ms=base_offset_ms, audio_stream_config=audio_stream_config,
    )
    try:
        if uses_cloud_asr:
            cloud_profiles = volcengine._registered_profiles(user_id)
            asr_session = volc_stream.DoubaoStreamingSession(**session_options, profiles=cloud_profiles)
        else:
            asr_session = FunASRStreamingSession(**session_options)
        started = asr_session.start()
    except Exception:
        db.session.rollback()
        started = False
    if not started:
        logger.warning("[ASR] streaming 连接失败 meeting=%d", pk)
        try:
            ws.send(json.dumps({
                "type": "error",
                "message": "实时 ASR 服务不可用，请稍后再试",
            }, ensure_ascii=False))
        except Exception:
            pass
        executor.shutdown(wait=False, cancel_futures=True)
        asr_submit_executor.shutdown(wait=False, cancel_futures=True)
        optimize_executor.shutdown(wait=False, cancel_futures=True)
        if asr_session is not None:
            asr_session.close()
        return "FAILED"

    # ── Internal helpers (closures over handler state) ───────────────────────

    def _focus_ranges() -> list[tuple[int, int | None]]:
        ranges: list[tuple[int, int | None]] = []
        focus_rows = (
            meeting.focus_segments.order_by(FocusSegment.start_offset_ms.asc(), FocusSegment.id.asc()).all()
        )
        for seg in focus_rows:
            start_ms = seg.effective_start_ms
            end_raw = seg.end_offset_ms if seg.end_offset_ms is not None else seg.raw_end_offset_ms
            ranges.append((start_ms, int(end_raw) if end_raw is not None else None))
        return ranges

    def _focus_boundary_points(start_ms: int, end_ms: int) -> list[int]:
        points: set[int] = set()
        focus_rows = (
            meeting.focus_segments.order_by(FocusSegment.start_offset_ms.asc(), FocusSegment.id.asc()).all()
        )
        for seg in focus_rows:
            marker = seg.effective_start_ms
            if start_ms < marker < end_ms:
                points.add(marker)
            end_raw = seg.end_offset_ms if seg.end_offset_ms is not None else seg.raw_end_offset_ms
            if end_raw is None:
                continue
            end_marker = int(end_raw)
            if start_ms < end_marker < end_ms:
                points.add(end_marker)
        return sorted(points)

    def _update_audio_stream_config(payload: dict[str, Any]):
        fmt = str(payload.get("format") or payload.get("audioFormat") or "").strip().lower()
        if fmt:
            audio_stream_config["format"] = fmt
        for source_key, target_key in (
            ("sampleRate", "sample_rate"),
            ("sample_rate", "sample_rate"),
            ("channels", "channels"),
            ("bitsPerSample", "bits_per_sample"),
            ("bits_per_sample", "bits_per_sample"),
        ):
            value = payload.get(source_key)
            if value in (None, ""):
                continue
            try:
                audio_stream_config[target_key] = int(value)
            except (TypeError, ValueError):
                continue

    def _speaker_boundary_points(start_ms: int, end_ms: int, speakers: list[dict[str, Any]]) -> list[int]:
        points: set[int] = set()
        overlapping = sorted(
            [
                seg for seg in speakers
                if int(seg.get("end_ms") or seg.get("start_ms") or 0) > start_ms
                and int(seg.get("start_ms") or 0) < end_ms
            ],
            key=lambda seg: (
                int(seg.get("start_ms") or 0),
                int(seg.get("end_ms") or seg.get("start_ms") or 0),
            ),
        )
        previous_local_speaker_id: str | None = None
        for seg in overlapping:
            marker = int(seg.get("start_ms") or 0)
            local_speaker_id = str(seg.get("local_speaker_id") or "").strip()
            if (
                previous_local_speaker_id
                and local_speaker_id
                and local_speaker_id != previous_local_speaker_id
                and start_ms < marker < end_ms
            ):
                points.add(marker)
            if local_speaker_id:
                previous_local_speaker_id = local_speaker_id
        return sorted(points)

    def _range_is_highlight(start_ms: int, end_ms: int) -> bool:
        for range_start, range_end in _focus_ranges():
            if range_end is None:
                if end_ms > range_start:
                    return True
            elif end_ms > range_start and start_ms < range_end:
                return True
        return False

    def _has_focus_boundary_between(prev_end_ms: int, next_start_ms: int) -> bool:
        if next_start_ms <= prev_end_ms:
            return False
        return bool(_focus_boundary_points(prev_end_ms, next_start_ms))

    def _load_open_row() -> TranscriptSegment | None:
        nonlocal current_open_row_id
        row = None
        if current_open_row_id is not None:
            row = TranscriptSegment.query.filter_by(meeting_id=meeting.id, id=current_open_row_id).first()
        if row is None:
            row = _latest_transcript_row(meeting.id)
            current_open_row_id = int(row.id) if row else None
        return row

    def _active_canonical_speakers() -> list[MeetingSpeaker]:
        return sorted(
            [row for row in canonical_speaker_registry if not row.merged_into_speaker_id],
            key=lambda row: _speaker_sort_key(row.speaker_id),
        )

    def _canonical_speaker_state(row: MeetingSpeaker) -> dict[str, Any]:
        return {
            "speaker_id": row.speaker_id,
            "speaker": row.display_name,
            "embedding": row.embedding,
            "sample_count": int(row.sample_count or 0),
            "window_count": int(row.window_count or 0),
            "first_seen_ms": int(row.first_seen_ms or 0),
            "last_seen_ms": int(row.last_seen_ms or 0),
            "merged_into_speaker_id": row.merged_into_speaker_id,
            "_row": row,
        }

    def _next_speaker_index() -> int:
        indexes = [speaker_index(row.speaker_id) for row in canonical_speaker_registry]
        valid = [idx for idx in indexes if idx is not None]
        return (max(valid) + 1) if valid else 0

    def _create_canonical_speaker(segment: dict[str, Any]) -> MeetingSpeaker:
        seg_embedding = _embedding_list(segment.get("spk_embedding"))
        idx = _next_speaker_index()
        row = MeetingSpeaker(
            meeting_id=meeting.id,
            speaker_id=f"spk_{idx}",
            display_name=speaker_label(idx),
            sample_count=1,
            window_count=1,
            first_seen_ms=int(segment.get("start_ms") or 0),
            last_seen_ms=int(segment.get("end_ms") or segment.get("start_ms") or 0),
        )
        row.embedding = seg_embedding if seg_embedding else []
        db.session.add(row)
        db.session.flush()
        canonical_speaker_registry.append(row)
        logger.info(
            "[Speaker] created canonical speaker %s=%s (meeting=%d, has_embedding=%s)",
            row.speaker_id, row.display_name, meeting.id, bool(seg_embedding),
        )
        return row

    def _update_canonical_speaker(row: MeetingSpeaker, segment: dict[str, Any]):
        prev_count = int(row.sample_count or 0)
        row.sample_count = prev_count + 1
        row.window_count = int(row.window_count or 0) + 1
        seg_start = int(segment.get("start_ms") or 0)
        seg_end = int(segment.get("end_ms") or seg_start or 0)
        row.first_seen_ms = seg_start if not row.first_seen_ms else min(int(row.first_seen_ms), seg_start)
        row.last_seen_ms = max(int(row.last_seen_ms or 0), seg_end)

        seg_emb = _embedding_list(segment.get("spk_embedding"))
        if seg_emb:
            if row.embedding:
                # EMA 风格平滑：封顶 base_weight，避免会议后期新样本被无限稀释。
                #
                # 旧实现 ``base_weight=prev_count`` 是严格的算术平均：会议跑到 100 个
                # 样本时，新一段 embedding 只有 1% 权重，遇到发言人嗓音随会议推进
                # 漂移（疲劳 / 情绪 / 离麦距离变化）时几乎无法跟踪，结果就是后续
                # cosine 相似度普遍偏低 → 误判为新发言人。
                #
                # 封顶到 ``REALTIME_SPEAKER_EMA_MAX_BASE``（默认 20），等价于
                # EMA alpha ≈ 1/(20+1) ≈ 0.048：既保留早期样本的稳定锚定，
                # 又让最近的样本始终保有可见权重。设为 0 可退回旧的算术平均。
                try:
                    ema_max_base = int(os.getenv("REALTIME_SPEAKER_EMA_MAX_BASE") or "20")
                except (TypeError, ValueError):
                    ema_max_base = 20
                base_weight = max(1, prev_count)
                if ema_max_base > 0:
                    base_weight = min(base_weight, ema_max_base)
                row.embedding = blend_embeddings(
                    row.embedding, seg_emb,
                    base_weight=base_weight,
                    incoming_weight=1,
                )
            else:
                row.embedding = list(seg_emb)

    def _broadcast_transcript_updates(
        rows: list[TranscriptSegment],
        *,
        ws_open: bool = True,
        update_source: str = "metadata",
    ) -> bool:
        for item in rows:
            if not ws_open:
                break
            try:
                ws.send(json.dumps({
                    "type": "transcript_update",
                    "data": item.to_dict(),
                    "updateSource": update_source,
                    "replaceContent": False,
                }, ensure_ascii=False))
            except Exception:
                ws_open = False
        return ws_open

    def _broadcast_speaker_pending(*, ws_open: bool = True) -> bool:
        if not ws_open or not strict_speaker_commit:
            return ws_open
        try:
            ws.send(json.dumps({
                "type": "speaker_pending",
                "pendingCount": len(pending_enrich),
            }, ensure_ascii=False))
        except Exception:
            ws_open = False
        return ws_open

    profile_renamed_speaker_ids: set[str] = set()

    def _try_bind_speaker_profile(row: MeetingSpeaker, embedding: list[float]) -> bool:
        """尝试把 row 绑定到一个尚未占用的声纹档案。

        - 仅在 ``speaker_profiles`` 非空、当前 row 仍为系统占位名（``发言人A/B``）时执行；
          如果用户/系统已经赋予真实姓名（含先前 profile 命中），不再覆盖。
        - 命中后修改 ``display_name``，并把 profile 标记为已占用，防止两个 canonical speaker
          被绑到同一个档案上；同时把被改名的 speaker_id 收集到
          ``profile_renamed_speaker_ids``，由调用方在合适时机统一回填历史 transcript_segments。
        """
        if not speaker_profiles or not embedding:
            return False
        if not is_default_speaker_name(row.display_name):
            return False
        candidates = [p for p in speaker_profiles if p.profile_id not in profile_assigned_ids]
        if not candidates:
            return False
        matched, score = match_profile_embedding(embedding, candidates)
        if matched is None:
            return False
        row.display_name = matched.name
        profile_assigned_ids.add(matched.profile_id)
        profile_bound_speaker_ids[matched.profile_id] = row.speaker_id
        profile_renamed_speaker_ids.add(row.speaker_id)
        logger.info(
            "[Speaker-profile] meeting=%d MATCH-PROFILE %s→%s (profile_id=%d, score=%.3f)",
            meeting.id, row.speaker_id, matched.name, matched.profile_id, score,
        )
        return True

    def _flush_speaker_merges(
        merges: list[tuple[str, str, str]],
        *,
        ws_open: bool,
    ) -> bool:
        """把本批次发生的 canonical speaker 合并同步回填到历史 transcript_segments。

        ``merges`` 元素为 ``(drop_speaker_id, keep_speaker_id, keep_display_name)``。
        - ``speaker_id == drop`` 的历史行 → 改成 keep 的 id + display_name；
        - ``speaker_id == keep`` 但旧名（发言人A 之类）≠ keep 当前 display_name 的行
          → 同步更新 display_name（覆盖 transfer-name 之前已经落库的占位称呼）。
        所有变动通过 ``transcript_update`` 广播给前端，保证刷新后看不到已经被
        合并的过期发言人标签（例如 m_128 中残留的"发言人B"）。
        """
        if not merges:
            return ws_open
        drop_to_keep: dict[str, tuple[str, str]] = {}
        keep_names: dict[str, str] = {}
        for drop_id, keep_id, keep_name in merges:
            if drop_id and keep_id:
                drop_to_keep[drop_id] = (keep_id, keep_name)
                if keep_name:
                    keep_names[keep_id] = keep_name
        affected_ids = set(drop_to_keep.keys()) | set(keep_names.keys())
        if not affected_ids:
            return ws_open

        rows = (
            TranscriptSegment.query
            .filter(
                TranscriptSegment.meeting_id == meeting.id,
                TranscriptSegment.speaker_id.in_(list(affected_ids)),
            )
            .all()
        )
        changed_rows: list[TranscriptSegment] = []
        for row in rows:
            row_speaker_id = str(row.speaker_id or "")
            target_keep_id: str | None = None
            target_name: str | None = None
            if row_speaker_id in drop_to_keep:
                target_keep_id, target_name = drop_to_keep[row_speaker_id]
            elif row_speaker_id in keep_names:
                target_keep_id = row_speaker_id
                target_name = keep_names[row_speaker_id]
            if not target_keep_id:
                continue
            updated = False
            if (row.speaker_id or "") != target_keep_id:
                row.speaker_id = target_keep_id
                updated = True
            if target_name and (row.speaker or "") != target_name:
                row.speaker = target_name
                updated = True
            if updated:
                changed_rows.append(row)
        if changed_rows:
            db.session.commit()
            logger.info(
                "[Speaker-merge] meeting=%d backfilled %d transcript rows for %d merged speakers",
                meeting.id, len(changed_rows), len(drop_to_keep),
            )
            ws_open = _broadcast_transcript_updates(changed_rows, ws_open=ws_open)
        return ws_open

    def _flush_profile_renames(*, ws_open: bool) -> bool:
        """把因 profile 命中而改名的 speaker 的历史 transcript_segments 同步改名并广播。"""
        if not profile_renamed_speaker_ids:
            return ws_open
        renamed_ids = list(profile_renamed_speaker_ids)
        profile_renamed_speaker_ids.clear()

        speaker_id_to_name: dict[str, str] = {}
        for spk in canonical_speaker_registry:
            if spk.speaker_id in renamed_ids:
                speaker_id_to_name[spk.speaker_id] = spk.display_name

        rows = (
            TranscriptSegment.query
            .filter(
                TranscriptSegment.meeting_id == meeting.id,
                TranscriptSegment.speaker_id.in_(renamed_ids),
            )
            .all()
        )
        changed_rows: list[TranscriptSegment] = []
        for row in rows:
            new_name = speaker_id_to_name.get(str(row.speaker_id or ""))
            if new_name and (row.speaker or "") != new_name:
                row.speaker = new_name
                changed_rows.append(row)
        if changed_rows:
            db.session.commit()
            logger.info(
                "[Speaker-profile] meeting=%d backfilled %d transcript rows for %d renamed speakers",
                meeting.id, len(changed_rows), len(renamed_ids),
            )
            ws_open = _broadcast_transcript_updates(changed_rows, ws_open=ws_open)
        return ws_open

    def _resolve_canonical_speakers(
        speaker_segments: list[dict[str, Any]],
        *,
        ws_open: bool = True,
    ) -> tuple[list[dict[str, Any]], bool, dict[str, Any]]:
        """Per-segment embedding matching against the canonical speaker registry.

        Each diarization segment is independently matched by its own
        ``spk_embedding`` — the ``spk`` / ``local_speaker_id`` field from
        FunASR is completely ignored for identity purposes.

        When a match is found the canonical speaker's embedding is blended
        with the incoming segment embedding, keeping the registry accurate
        over time.
        """
        if not speaker_segments:
            return [], ws_open, {"segmentCount": 0}

        _NO_EMB_SINGLE_SPK_GAP_MS = 10_000
        registry_changed = False

        sorted_segs = sorted(
            speaker_segments,
            key=lambda s: (int(s.get("start_ms") or 0), int(s.get("end_ms") or s.get("start_ms") or 0)),
        )

        resolved_segments: list[dict[str, Any]] = []

        for seg in sorted_segs:
            seg_embedding = _embedding_list(seg.get("spk_embedding"))
            seg_start = int(seg.get("start_ms") or 0)
            seg_end = int(seg.get("end_ms") or seg_start)
            seg_duration = max(0, seg_end - seg_start)

            all_states = [_canonical_speaker_state(row) for row in _active_canonical_speakers()]

            matched_state, best_score = match_segment_to_canonical(seg_embedding, all_states)

            if matched_state is None and not seg_embedding and all_states:
                if len(all_states) == 1:
                    nearest = all_states[0]
                    gap = abs(seg_start - int(nearest.get("last_seen_ms") or 0))
                    if gap <= _NO_EMB_SINGLE_SPK_GAP_MS:
                        matched_state = nearest
                        best_score = 0.0

            if matched_state is not None:
                row = matched_state["_row"]
                # 30s 滑窗会让同一段重复进入本函数。仅在 seg_end > row.last_seen_ms
                # 时才执行 EMA 更新，避免旧段被多次叠加抢权重（见 should_update_canonical）。
                if should_update_canonical(row.last_seen_ms, seg_end):
                    _update_canonical_speaker(row, seg)
                    logger.info(
                        "[Speaker-resolve] meeting=%d MATCH seg[%d-%d]→%s (score=%.3f, %d states)",
                        meeting.id, seg_start, seg_end, row.speaker_id, best_score, len(all_states),
                    )
                else:
                    logger.info(
                        "[Speaker-resolve] meeting=%d MATCH-DUP seg[%d-%d]→%s "
                        "(score=%.3f, already seen up to %d, EMA skipped)",
                        meeting.id, seg_start, seg_end, row.speaker_id,
                        best_score, int(row.last_seen_ms or 0),
                    )
            else:
                # 关键阈值（多通道判据）：
                # - DEFAULT_MATCH_THRESHOLD (0.68): 高于此即认为是同一人 → MATCH 分支
                # - _NEW_SPK_SCORE_CEIL (0.45):    低于此嵌入差距明显，长片段直接开新人
                # - 0.45 ≤ best < 0.62 的"灰色区间"：m_128 案例（同一人嗓音漂移）和
                #   m_131 案例（音色相近但确实是两个人）都落在这里，不能用单一阈值
                #   一刀切。改为多通道判据：
                #     a) 单 speaker 场景 + 长段（≥2.5s）+ 分数 < 0.62
                #        → 大概率是真的换人来了（首段之外仅出现一个人较罕见）
                #     b) 多 speaker 场景 + 中长段（≥2s）+ 分数 < 0.62 + 任一：
                #        - 距 best speaker 上次 last_seen ≥ 4s（节奏切换）
                #        - best_score 与第二相近 speaker 差 < 0.05（对所有人都模糊
                #          相像，意味着都不像 → 可能是新音色）
                #     其余短片段 / 微低分仍走 WEAK-MATCH（同一人嗓音漂移），不开新。
                _NEW_SPK_SCORE_CEIL = 0.45
                _NEW_SPK_MIN_DUR_MS = 1200
                _AMBIGUOUS_SCORE_HI = 0.62
                _AMBIGUOUS_MIN_DUR_SINGLE_MS = 2500
                _AMBIGUOUS_MIN_DUR_MULTI_MS = 2000
                _AMBIGUOUS_MIN_GAP_MS = 4000
                _AMBIGUOUS_MARGIN = 0.05
                is_long = seg_duration >= MIN_SEGMENT_MS_FOR_NEW_SPEAKER
                score_clearly_low = bool(seg_embedding) and best_score < _NEW_SPK_SCORE_CEIL

                # second_score 用于"区分度"判据：本段对所有 speaker 都模糊相像
                # → 更可能是一个未注册的新音色。
                second_score = -1.0
                best_speaker_state: dict[str, Any] | None = None
                if seg_embedding and all_states:
                    scored: list[tuple[float, dict[str, Any]]] = []
                    for state in all_states:
                        emb = _embedding_list(state.get("embedding"))
                        if emb:
                            scored.append((_cosine_similarity(emb, seg_embedding), state))
                    scored.sort(key=lambda item: item[0], reverse=True)
                    if scored:
                        best_speaker_state = scored[0][1]
                    if len(scored) >= 2:
                        second_score = scored[1][0]

                # 灰色区间触发"开新发言人"的辅助信号
                ambiguous_new = False
                ambiguous_reason = ""
                if (
                    seg_embedding
                    and all_states
                    and not score_clearly_low
                    and best_score < _AMBIGUOUS_SCORE_HI
                ):
                    if len(all_states) == 1 and seg_duration >= _AMBIGUOUS_MIN_DUR_SINGLE_MS:
                        ambiguous_new = True
                        ambiguous_reason = "single-spk+long+low"
                    elif len(all_states) >= 2 and seg_duration >= _AMBIGUOUS_MIN_DUR_MULTI_MS:
                        gap_ms = (
                            seg_start - int(best_speaker_state.get("last_seen_ms") or 0)
                            if best_speaker_state else 0
                        )
                        margin = best_score - second_score if second_score >= 0 else 1.0
                        if gap_ms >= _AMBIGUOUS_MIN_GAP_MS:
                            ambiguous_new = True
                            ambiguous_reason = f"multi-spk+gap={gap_ms}ms"
                        elif margin < _AMBIGUOUS_MARGIN:
                            ambiguous_new = True
                            ambiguous_reason = f"multi-spk+margin={margin:.3f}"

                if not all_states:
                    row = _create_canonical_speaker(seg)
                    logger.info(
                        "[Speaker-resolve] meeting=%d NEW seg[%d-%d]→%s (first speaker)",
                        meeting.id, seg_start, seg_end, row.speaker_id,
                    )
                elif score_clearly_low and seg_duration >= _NEW_SPK_MIN_DUR_MS:
                    row = _create_canonical_speaker(seg)
                    logger.info(
                        "[Speaker-resolve] meeting=%d NEW-DISTINCT seg[%d-%d]→%s (score=%.3f, dur=%dms)",
                        meeting.id, seg_start, seg_end, row.speaker_id, best_score, seg_duration,
                    )
                elif ambiguous_new:
                    row = _create_canonical_speaker(seg)
                    logger.info(
                        "[Speaker-resolve] meeting=%d NEW-AMBIGUOUS seg[%d-%d]→%s "
                        "(best=%.3f, second=%.3f, dur=%dms, %s)",
                        meeting.id, seg_start, seg_end, row.speaker_id,
                        best_score, second_score, seg_duration, ambiguous_reason,
                    )
                elif is_long and not seg_embedding:
                    # 长片段但拿不到嵌入，无从对比 → 安全起见仍开新发言人
                    row = _create_canonical_speaker(seg)
                    logger.info(
                        "[Speaker-resolve] meeting=%d NEW-NOEMB-LONG seg[%d-%d]→%s (dur=%dms, no embedding)",
                        meeting.id, seg_start, seg_end, row.speaker_id, seg_duration,
                    )
                elif seg_embedding and all_states:
                    row = (best_speaker_state or all_states[0])["_row"]
                    if should_update_canonical(row.last_seen_ms, seg_end):
                        _update_canonical_speaker(row, seg)
                        logger.info(
                            "[Speaker-resolve] meeting=%d WEAK-MATCH seg[%d-%d]→%s "
                            "(best_score=%.3f, second=%.3f, dur=%dms, below threshold)",
                            meeting.id, seg_start, seg_end, row.speaker_id,
                            best_score, second_score, seg_duration,
                        )
                    else:
                        logger.info(
                            "[Speaker-resolve] meeting=%d WEAK-MATCH-DUP seg[%d-%d]→%s "
                            "(already seen up to %d, EMA skipped)",
                            meeting.id, seg_start, seg_end, row.speaker_id,
                            int(row.last_seen_ms or 0),
                        )
                else:
                    nearest = min(
                        all_states,
                        key=lambda s: abs(int(s.get("last_seen_ms") or 0) - seg_start),
                    )
                    row = nearest["_row"]
                    if should_update_canonical(row.last_seen_ms, seg_end):
                        _update_canonical_speaker(row, seg)
                        logger.info(
                            "[Speaker-resolve] meeting=%d SHORT-NOEMB seg[%d-%d]→%s (dur=%dms, no embedding, nearest fallback)",
                            meeting.id, seg_start, seg_end, row.speaker_id, seg_duration,
                        )
                    else:
                        logger.info(
                            "[Speaker-resolve] meeting=%d SHORT-NOEMB-DUP seg[%d-%d]→%s "
                            "(already seen up to %d)",
                            meeting.id, seg_start, seg_end, row.speaker_id,
                            int(row.last_seen_ms or 0),
                        )

            # 在 row 对应的 embedding 经过 _create / _update 重新计算后，
            # 尝试绑定到用户预先注册的声纹档案；命中将把占位名替换为真实姓名。
            row_emb = _embedding_list(row.embedding) if row.embedding else seg_embedding
            _try_bind_speaker_profile(row, row_emb)

            registry_changed = True
            resolved_segments.append({
                **dict(seg),
                "speaker_id": row.speaker_id,
                "speaker": row.display_name,
            })

        # ── Post-resolve: merge canonical speakers with converging embeddings ──
        _MERGE_THRESHOLD = 0.72
        _MERGE_MIN_SAMPLES = 2
        active_rows = _active_canonical_speakers()
        # 收集本批次实际发生的合并：(drop_speaker_id, keep_speaker_id, keep_display_name)
        # 用于后续把已经落库的历史 transcript_segments 同步改成 keep。
        pending_merges: list[tuple[str, str, str]] = []
        for i, sp_a in enumerate(active_rows):
            emb_a = _embedding_list(sp_a.embedding) if sp_a.embedding else []
            if not emb_a or int(sp_a.sample_count or 0) < _MERGE_MIN_SAMPLES:
                continue
            for sp_b in active_rows[i + 1:]:
                if sp_b.merged_into_speaker_id:
                    continue
                emb_b = _embedding_list(sp_b.embedding) if sp_b.embedding else []
                if not emb_b or int(sp_b.sample_count or 0) < _MERGE_MIN_SAMPLES:
                    continue
                sim = _cosine_similarity(emb_a, emb_b)
                if sim >= _MERGE_THRESHOLD:
                    keep, drop = (sp_a, sp_b) if int(sp_a.sample_count or 0) >= int(sp_b.sample_count or 0) else (sp_b, sp_a)
                    # 若 drop 此前已绑定真实姓名（来自 SpeakerProfile 自动标注或人工改名），
                    # 而 keep 仍是占位"发言人A/B"，把姓名/profile 绑定迁移到 keep 上，
                    # 避免合并后真名被丢失。
                    if (
                        not is_default_speaker_name(drop.display_name)
                        and is_default_speaker_name(keep.display_name)
                    ):
                        old_keep_name = keep.display_name
                        keep.display_name = drop.display_name
                        for pid, sid in list(profile_bound_speaker_ids.items()):
                            if sid == drop.speaker_id:
                                profile_bound_speaker_ids[pid] = keep.speaker_id
                        logger.info(
                            "[Speaker-merge] meeting=%d transfer-name %s(%s)→%s",
                            meeting.id, drop.speaker_id, drop.display_name, old_keep_name,
                        )
                    drop.merged_into_speaker_id = keep.speaker_id
                    for rs in resolved_segments:
                        if rs.get("speaker_id") == drop.speaker_id:
                            rs["speaker_id"] = keep.speaker_id
                            rs["speaker"] = keep.display_name
                    pending_merges.append((drop.speaker_id, keep.speaker_id, keep.display_name))
                    logger.info(
                        "[Speaker-merge] meeting=%d merged %s→%s (sim=%.3f, samples=%d+%d)",
                        meeting.id, drop.speaker_id, keep.speaker_id, sim,
                        int(keep.sample_count or 0), int(drop.sample_count or 0),
                    )
                    registry_changed = True

        if registry_changed:
            db.session.commit()

        # 把本批次合并产生的 speaker_id 变化同步到历史转写并广播给前端，
        # 保证前端会议详情里不会再看到已被合并的"发言人B"等过期标签。
        ws_open = _flush_speaker_merges(pending_merges, ws_open=ws_open)

        # 把本批次绑定到声纹档案的改名同步到历史转写并广播给前端。
        ws_open = _flush_profile_renames(ws_open=ws_open)

        return resolved_segments, ws_open, {"segmentCount": len(resolved_segments)}

    def _current_focus_clock_ms() -> int:
        elapsed_since_ready_ms = max(0, int((time.monotonic() - session_clock_origin) * 1000))
        wall_clock_ms = max(0, ready_elapsed_ms + elapsed_since_ready_ms)
        latest_row = _load_open_row()
        latest_end_ms = int(latest_row.end_ms or latest_row.start_ms or 0) if latest_row is not None else _latest_end_ms(meeting.id)
        return choose_focus_clock_ms(wall_clock_ms, stream_offset_ms, latest_end_ms)

    def _resolve_focus_marker(payload: dict[str, Any]) -> int:
        server_marker = _current_focus_clock_ms()
        marker = choose_focus_marker_ms(server_marker, payload.get("clientOffsetMs"))
        if marker != server_marker:
            logger.info(
                "[Focus-clock] using client marker=%d close to server=%d (meeting=%d)",
                marker, server_marker, meeting.id,
            )
        else:
            client_off = payload.get("clientOffsetMs")
            if client_off is not None:
                try:
                    client_marker = int(client_off)
                except (TypeError, ValueError):
                    client_marker = None
                if client_marker is not None and client_marker != server_marker:
                    logger.warning(
                        "[Focus-clock] rejected drifted client marker=%d, fallback server=%d (meeting=%d)",
                        client_marker, server_marker, meeting.id,
                    )
        return marker

    def _schedule_batch_optimize(row: TranscriptSegment | None):
        """已封口 transcript 行的"整段重转 ASR 覆写"调度入口。

        历史背景：旧 Qwen3-ASR 在贪心解码 + 短窗口下经常出现"复读 / 单字循环"
        病态，本路径用整段窗口音频再非流式跑一次 batch ASR 覆盖含复读的 row.content。

        2026-05-13 切到 FunASR paraformer-zh-streaming（CIF 架构）后，物理上不会
        再出现复读，覆写路径不再有价值，整条 ``_trigger_optimize / _drain_optimize``
        被维持为 no-op：本函数直接 return，``pending_optimize_jobs`` 永远为空。
        Phase 2 计划彻底删除这套相关函数与状态变量。
        """
        return

    def _trigger_optimize():
        """整段重转覆写（旧 Qwen3-ASR 复读补丁）已下线，保留为 no-op。

        ``_schedule_batch_optimize`` 直接 return → ``pending_optimize_jobs``
        永远空 → 这里取不到 job。保留函数与外部调用点是为最小化 Phase 1 改动面。
        """
        nonlocal optimize_future, optimize_current_job
        if optimize_future is not None and not optimize_future.done():
            return
        if not pending_optimize_jobs:
            return
        # 防御性兜底：理论上 pending_optimize_jobs 永远空。
        pending_optimize_jobs.clear()

    def _drain_optimize(*, ws_open: bool = True):
        nonlocal optimize_future, optimize_current_job
        if optimize_future is None or not optimize_future.done():
            return
        row_id = int((optimize_current_job or {}).get("transcript_id") or 0)
        try:
            result = optimize_future.result()
            row_id = int(result.get("transcript_id") or row_id or 0)
            text = str(result.get("text") or "").strip()
            if row_id > 0 and text and len(text) >= 2:
                # 与 _commit_segments 同样的守卫：refine 已启动则 stale id UPDATE 会
                # 把整段干净 transcript 覆盖成流式复读文本。
                try:
                    db.session.refresh(meeting)
                except Exception:
                    pass
                refine_state = (getattr(meeting, "refine_status", None) or "").upper()
                if not meeting.live_transcription or meeting.recording_digest or refine_state in ("PENDING", "RUNNING", "COMPLETED"):
                    logger.warning(
                        "[Realtime-guard] meeting=%d refine_status=%s, drop batch-ASR result for id=%d",
                        meeting.id, refine_state, row_id,
                    )
                else:
                    row = TranscriptSegment.query.filter_by(meeting_id=meeting.id, id=row_id).first()
                    if row:
                        # batch ASR 返回的是纯文本，先经 ct-punc 补标点再覆盖，
                        # 否则会把 _commit_segments 阶段已经补过标点的 row.content
                        # 整段覆盖成无标点文本 → 用户感知为「卡片标点先出现再消失」。
                        text = normalize_punctuation(punctuate_if_needed(text))
                        if text and text != str(row.content or "").strip():
                            row.content = text
                            db.session.commit()
                            if ws_open:
                                try:
                                    ws.send(json.dumps({
                                        "type": "transcript_update",
                                        "data": row.to_dict(),
                                        "updateSource": "batch_optimize",
                                        "replaceContent": True,
                                    }, ensure_ascii=False))
                                except Exception:
                                    ws_open = False
        except Exception as exc:
            logger.warning("batch ASR 覆写结果处理异常: %s", exc)
        finally:
            if row_id > 0:
                optimized_transcript_ids.add(row_id)
                optimizing_transcript_ids.discard(row_id)
            optimize_future = None
            optimize_current_job = None
            _trigger_optimize()

    def _force_drain_optimize_until_empty(
        *,
        ws_open: bool,
        total_timeout: float = 120.0,
        per_job_timeout: float = 30.0,
    ) -> bool:
        """阻塞跑完 ``optimize_future`` + ``pending_optimize_jobs``，带强超时兜底。

        旧实现 (``while optimize_future is not None or pending_optimize_jobs``)
        内 ``optimize_future.result(timeout=30)`` 抛 ``TimeoutError`` 时，future
        仍未完成且仍非 ``None`` → ``_drain_optimize`` 因 ``if optimize_future.done()``
        直接返回 → 下一次迭代再次 ``result(timeout=30)`` → 死循环，整个 WebSocket
        ``finally`` 卡住，最坏让会议永远停在 ``TRANSCRIBING``。

        修复策略：
        1. ``total_timeout`` 整体上限，超过即丢弃剩余 jobs；
        2. 单次 future timeout 后 ``cancel()`` + 强制置 ``None`` + ``continue``，
           不再原地重试同一个 job；
        3. 任何异常都被吞掉，cleanup 路径不允许抛出。
        """
        nonlocal optimize_future, optimize_current_job
        deadline = time.monotonic() + total_timeout
        while optimize_future is not None or pending_optimize_jobs:
            if time.monotonic() > deadline:
                logger.warning(
                    "[Cleanup] meeting=%d batch optimize 超过总时限 %.1fs，丢弃剩余 %d jobs",
                    meeting.id, total_timeout, len(pending_optimize_jobs),
                )
                pending_optimize_jobs.clear()
                if optimize_future is not None:
                    try:
                        optimize_future.cancel()
                    except Exception:
                        pass
                    optimize_future = None
                    optimize_current_job = None
                break
            if optimize_future is None:
                _trigger_optimize()
            if optimize_future is None:
                break
            try:
                optimize_future.result(timeout=per_job_timeout)
            except FuturesTimeoutError:
                tid = (optimize_current_job or {}).get("transcript_id")
                logger.warning(
                    "[Cleanup] meeting=%d 单次 batch ASR 超时 %.1fs，强制 cancel 并丢弃 job %s",
                    meeting.id, per_job_timeout, tid,
                )
                try:
                    optimize_future.cancel()
                except Exception:
                    pass
                if isinstance(tid, int) and tid > 0:
                    optimizing_transcript_ids.discard(tid)
                optimize_future = None
                optimize_current_job = None
                continue
            except Exception as exc:
                logger.info("[Cleanup] batch ASR 异常忽略: %s", exc)
            _drain_optimize(ws_open=ws_open)
        return ws_open

    def _publish_keywords(*, ws_open: bool = True):
        rows = (
            TranscriptSegment.query.filter_by(meeting_id=meeting.id)
            .order_by(TranscriptSegment.offset_ms.desc(), TranscriptSegment.id.desc())
            .limit(30).all()
        )
        content_rows = [row.content for row in reversed(rows)]
        meeting.keywords.delete()
        keywords = build_keywords(content_rows, limit=8)
        for kw in keywords:
            db.session.add(
                MeetingKeyword(
                    meeting_id=meeting.id,
                    keyword=kw["keyword"],
                    weight=kw["weight"],
                    is_focus=kw["is_focus"],
                )
            )
        db.session.commit()
        if ws_open:
            try:
                ws.send(json.dumps({"type": "keyword_update", "data": keywords}, ensure_ascii=False))
            except Exception:
                pass

    def _build_committable_segments(
        items: list[dict[str, Any]],
        speakers: list[dict[str, Any]],
        alignment: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], set[int]]:
        if not items:
            return [], set()
        aligned_items = align_segments_timestamps(alignment, items) if alignment else [dict(item) for item in items]
        parts: list[dict[str, Any]] = []
        deferred_chunk_keys: set[int] = set()
        align_cursor = 0
        for idx, item in enumerate(aligned_items):
            chunk = dict(item)
            chunk_key = int(chunk.get("chunk_key") or idx)
            chunk_start = int(chunk.get("start_ms") or 0)
            chunk_end = max(chunk_start, int(chunk.get("end_ms") or chunk_start))
            boundary_points = sorted({
                *_focus_boundary_points(chunk_start, chunk_end),
                *_speaker_boundary_points(chunk_start, chunk_end, speakers),
            })
            split_parts, align_cursor = split_segment_by_boundaries(
                chunk,
                boundary_points,
                alignment=alignment,
                cursor=align_cursor,
            )
            if not alignment:
                align_cursor = 0
            chunk_parts: list[dict[str, Any]] = []
            defer_chunk = False
            for part in split_parts:
                content = str(part.get("content") or "").strip()
                if len(content) < 2:
                    continue
                start_ms = int(part.get("start_ms") or 0)
                end_ms = max(start_ms, int(part.get("end_ms") or start_ms))
                normalized = dict(part)
                normalized["chunk_key"] = chunk_key
                normalized["is_highlight"] = _range_is_highlight(start_ms, end_ms)
                normalized["offset_ms"] = start_ms
                normalized["timestamp_label"] = _format_hm(start_ms)
                normalized["start_ms"] = start_ms
                normalized["end_ms"] = end_ms
                defer_count = int(chunk.get("_defer_count") or 0)
                use_fallback_nearest = (not strict_speaker_commit) and defer_count >= 1
                speaker = assign_speaker_to_segment(
                    start_ms, end_ms, speakers,
                    fallback_nearest=use_fallback_nearest,
                ) if speakers else None
                if speaker is None:
                    defer_chunk = True
                    break
                normalized["speaker"] = speaker["speaker"]
                normalized["speaker_id"] = speaker["speaker_id"]
                chunk_parts.append(normalized)
            if defer_chunk:
                deferred_chunk_keys.add(chunk_key)
                continue
            parts.extend(chunk_parts)
        return parts, deferred_chunk_keys

    def _find_existing_row_for_chunk(piece: dict[str, Any]) -> TranscriptSegment | None:
        """Find an existing DB row for the same chunk_key with similar content.

        Used to prevent duplicate rows when a chunk is re-processed (e.g. deferred
        chunks retried in a later enrichment cycle).  Returns None for split pieces
        whose content diverges from any existing row – those should create new cards.
        """
        chunk_key = int(piece.get("chunk_key") or 0)
        if chunk_key <= 0:
            return None
        content = str(piece.get("content") or "").strip()
        rows = (
            TranscriptSegment.query.filter_by(meeting_id=meeting.id, source_chunk_key=chunk_key)
            .order_by(TranscriptSegment.id.asc())
            .all()
        )
        if not rows:
            return None
        for row in rows:
            if str(row.content or "").strip() == content:
                return row
        for row in rows:
            row_text = str(row.content or "").strip()
            check_len = min(len(row_text), len(content), 20)
            if check_len >= 4 and row_text[:check_len] == content[:check_len]:
                return row
        return None

    def _commit_segments(segments_to_commit: list[dict[str, Any]], *, ws_open: bool = True) -> bool:
        nonlocal current_open_row_id
        # 离线 refine 一旦进入 PENDING/RUNNING/COMPLETED，就意味着上传录音已落库、
        # refine 线程随时会 DELETE 掉所有 transcript_segments 并整段重写。
        # 此时再把"延迟到达的实时 enrich 结果"写库，可能：
        #   1) 若 refine 已 INSERT：UPDATE 命中重用 id 的新行，把整段干净结果覆盖成流式复读（详见 m_131 故障）
        #   2) 若 refine 尚未 INSERT：写入旧行很快又会被 DELETE，纯属浪费且会触发额外广播
        # 因此一律静默丢弃。这里先 refresh 一下 meeting，避免 SQLAlchemy 用 stale 缓存。
        try:
            db.session.refresh(meeting)
        except Exception:
            pass
        refine_state = (getattr(meeting, "refine_status", None) or "").upper()
        if not meeting.live_transcription or meeting.recording_digest or meeting.cloud_stream_digest or refine_state in ("PENDING", "RUNNING", "COMPLETED"):
            if segments_to_commit:
                logger.warning(
                    "[Realtime-guard] meeting=%d refine_status=%s, drop %d in-flight transcript pieces",
                    meeting.id, refine_state, len(segments_to_commit),
                )
            return False
        committed_any = False
        for piece in segments_to_commit:
            content = str(piece.get("content") or "").strip()
            if not content or (not uses_cloud_asr and len(content) < 2):
                continue
            piece_speaker_id = str(piece.get("speaker_id") or "").strip()
            piece_speaker = str(piece.get("speaker") or "").strip()
            if strict_speaker_commit and (
                not piece_speaker_id or not piece_speaker or piece_speaker_id == "pending"
            ):
                continue

            if not uses_cloud_asr and piece_speaker_id and piece_speaker_id != "pending":
                existing_row = _find_existing_row_for_chunk(piece)
                if existing_row is not None:
                    # 复用 existing_row 时，整段会被覆盖；用补标点后的版本写入，
                    # 让会议纪要 / refine 触发条件 / 用户阅读都能受益。
                    content = normalize_punctuation(punctuate_if_needed(content))
                    existing_row.speaker = piece.get("speaker")
                    existing_row.speaker_id = piece_speaker_id
                    existing_row.role = piece.get("role")
                    existing_row.content = content
                    existing_row.timestamp_label = piece.get("timestamp_label") or _format_hm(int(piece.get("start_ms") or 0))
                    existing_row.offset_ms = int(piece.get("offset_ms") or piece.get("start_ms") or 0)
                    existing_row.start_ms = int(piece.get("start_ms") or piece.get("offset_ms") or 0)
                    existing_row.end_ms = max(
                        int(piece.get("start_ms") or piece.get("offset_ms") or 0),
                        int(piece.get("end_ms") or piece.get("start_ms") or piece.get("offset_ms") or 0),
                    )
                    existing_row.is_highlight = bool(piece.get("is_highlight"))
                    existing_row.source_chunk_key = int(piece.get("chunk_key") or 0) or None
                    db.session.commit()
                    latest_row = _latest_transcript_row(meeting.id)
                    current_open_row_id = int((latest_row or existing_row).id)
                    committed_any = True
                    if ws_open:
                        try:
                            ws.send(json.dumps({
                                "type": "transcript_update",
                                "data": existing_row.to_dict(),
                                "updateSource": "funasr_recommit",
                                "replaceContent": True,
                            }, ensure_ascii=False))
                        except Exception:
                            ws_open = False
                    continue

            open_row = None if uses_cloud_asr else _load_open_row()
            if resuming and open_row and int(open_row.start_ms or 0) < base_offset_ms:
                open_row = None  # no overlap removal or rewriting across a recording interruption
            has_boundary_between = False
            if open_row is not None:
                has_boundary_between = _has_focus_boundary_between(
                    int(open_row.end_ms or open_row.start_ms or 0),
                    int(piece.get("start_ms") or 0),
                )

            if not uses_cloud_asr and can_append_transcript(
                open_row,
                piece,
                merge_max_gap_ms=merge_max_gap_ms,
                has_boundary_between=has_boundary_between,
            ):
                assert open_row is not None
                # 拼接前先对新增片段补标点：避免「上一段已有句号 + 新片段缺标点」
                # 拼成「...你好。然后接下来怎样」这类丢失分句的整段。
                content = punctuate_if_needed(content)
                open_row.content = _join_merged_segment_contents([open_row.content, content])
                open_row.speaker = piece.get("speaker") or open_row.speaker
                open_row.speaker_id = piece.get("speaker_id") or open_row.speaker_id
                open_row.is_highlight = bool(piece.get("is_highlight"))
                open_row.end_ms = max(
                    int(open_row.end_ms or open_row.start_ms or 0),
                    int(piece.get("end_ms") or piece.get("start_ms") or 0),
                )
                open_row.offset_ms = int(open_row.start_ms or piece.get("start_ms") or 0)
                open_row.timestamp_label = _format_hm(int(open_row.start_ms or piece.get("start_ms") or 0))
                db.session.commit()
                committed_any = True
                if ws_open:
                    try:
                        ws.send(json.dumps({
                            "type": "transcript_update",
                            "data": open_row.to_dict(),
                            "updateSource": "funasr_append",
                            "replaceContent": True,
                        }, ensure_ascii=False))
                    except Exception:
                        ws_open = False
                continue

            if open_row is not None:
                _schedule_batch_optimize(open_row)
                # 即使决定开新行，也先用 _strip_boundary_overlap 砍掉与上一行尾巴
                # 重复的前缀。这条逻辑过去仅在合并时才跑，导致 Qwen3-ASR 在 ~6s 窗口
                # 边界的"复读"（如「冠益乳、E C，冠益乳、E C这些产品。」→ 下一行
                # 「这些产品，酸奶这些，酸奶这些。」）整段落库，详见 m_132 分析。
                cleaned = _strip_boundary_overlap(
                    str(open_row.content or ""), content,
                    min_overlap=4, max_overlap=24,
                )
                if cleaned and len(cleaned) >= 2:
                    if cleaned != content:
                        logger.info(
                            "[Realtime-dedup] meeting=%d 新行复读前缀已裁剪 %d→%d 字",
                            meeting.id, len(content), len(cleaned),
                        )
                    content = cleaned
                elif not cleaned:
                    # 全部都是与上一行重叠的内容，跳过本片段，避免写入"空噪音"行。
                    logger.info(
                        "[Realtime-dedup] meeting=%d 新行内容完全包含于上一行，跳过 (len=%d)",
                        meeting.id, len(content),
                    )
                    continue

            # 新开一行前补标点：让前端列表的每一条 final_transcript 自带分句，
            # 避免长段无标点导致 can_append_transcript 后续判断失准。
            # 再做一次标点归一化：去掉 Qwen 重转 / 标点恢复在卡片开头留下的悬空标点。
            if not uses_cloud_asr:
                content = normalize_punctuation(punctuate_if_needed(content))

            row = TranscriptSegment(
                source="volcengine_live" if uses_cloud_asr else None,
                meeting_id=meeting.id,
                speaker=piece.get("speaker"),
                speaker_id=piece.get("speaker_id"),
                role=piece.get("role"),
                content=content,
                timestamp_label=piece.get("timestamp_label") or _format_hm(int(piece.get("start_ms") or 0)),
                offset_ms=int(piece.get("offset_ms") or piece.get("start_ms") or 0),
                start_ms=int(piece.get("start_ms") or piece.get("offset_ms") or 0),
                end_ms=max(
                    int(piece.get("start_ms") or piece.get("offset_ms") or 0),
                    int(piece.get("end_ms") or piece.get("start_ms") or piece.get("offset_ms") or 0),
                ),
                source_chunk_key=int(piece.get("chunk_key") or 0) or None,
                is_highlight=bool(piece.get("is_highlight")),
            )
            db.session.add(row)
            meeting.transcript_count = int(meeting.transcript_count or 0) + 1
            db.session.commit()
            current_open_row_id = int(row.id)
            committed_any = True
            if ws_open:
                try:
                    ws.send(json.dumps({
                        "type": "final_transcript",
                        "data": row.to_dict(),
                        "updateSource": "volcengine_final" if uses_cloud_asr else "funasr_final",
                    }, ensure_ascii=False))
                except Exception:
                    ws_open = False

        if committed_any and not uses_cloud_asr:
            _trigger_optimize()
        return committed_any

    def _check_cloud_policy():
        db.session.refresh(meeting)
        if (not meeting.live_transcription or meeting.user_id != user_id or meeting.status != "TRANSCRIBING"
                or meeting.ended_at or meeting.recording_digest or meeting.cloud_stream_digest):
            raise RuntimeError("实时转写已停止")

    def _commit_cloud(item, text, start, end, ws_open):
        nonlocal kw_counter
        # The response can contain a cluster (including zero) or an opaque
        # registered alias. Never render the remote value as a person's name.
        raw = item.get("cloud_speaker")
        remote = str(raw) if raw is not None else ""
        display = None
        with audio_lock(pk):
            _check_cloud_policy()
            for profile_id, (alias, _) in cloud_profiles.items():
                if remote == alias:
                    current = volcengine._registered_profiles(user_id).get(profile_id)
                    if current and current[0] == alias:
                        display = current[1]
                    break
            key = (remote, display)
            speaker = cloud_speakers.get(key)
            if speaker is None:
                speaker = _create_canonical_speaker(item)
                if display:
                    speaker.display_name = display
                cloud_speakers[key] = speaker
            else:
                _update_canonical_speaker(speaker, item)
            parts, _ = split_segment_by_boundaries(
                {"content": text, "start_ms": start, "end_ms": end,
                 "speaker_id": speaker.speaker_id, "speaker": speaker.display_name},
                _focus_boundary_points(start, end), alignment=item.get("alignment"),
            )
            for piece in parts:
                piece["offset_ms"] = piece["start_ms"]
                piece["is_highlight"] = _range_is_highlight(piece["start_ms"], piece["end_ms"])
            if not _commit_segments(parts, ws_open=ws_open):
                raise RuntimeError("实时文字未保存")
            kw_counter += 1
            if kw_counter % 2 == 0:
                _publish_keywords(ws_open=ws_open)

    def _drain_asr(*, ws_open: bool = True) -> bool:
        """Pop items from the ASR streaming queue; return True if a final arrived.

        FunASR streaming session 的接收线程会持续把 partial / complete 写入
        ``asr_queue``；本函数只负责消费 + 广播 partial、把 complete 加入
        ``pending_enrich`` 触发后续 enrich 流水。
        """
        nonlocal pending_chunk_key
        got_final = False
        while True:
            try:
                item = asr_queue.get_nowait()
            except Empty:
                break
            if item["type"] == "partial":
                if ws_open:
                    try:
                        ws.send(json.dumps({
                            "type": "partial_transcript",
                            "text": item["text"],
                            "chunkCount": chunk_count,
                        }, ensure_ascii=False))
                    except Exception:
                        ws_open = False
            elif item["type"] == "complete":
                text = str(item.get("text") or "").strip()
                s_ms = int(item.get("start_ms", 0))
                e_ms = int(item.get("end_ms", s_ms))
                if uses_cloud_asr and text:
                    _commit_cloud(item, text, s_ms, max(e_ms, s_ms), ws_open)
                elif text and len(text) >= 2:
                    pending_chunk_key += 1
                    pending_enrich.append({
                        "chunk_key": pending_chunk_key,
                        "content": text,
                        "start_ms": s_ms,
                        "end_ms": max(e_ms, s_ms),
                    })
                    got_final = True
        if got_final and strict_speaker_commit and ws_open:
            ws_open = _broadcast_speaker_pending(ws_open=ws_open)
        return got_final

    def _ensure_default_speaker() -> MeetingSpeaker:
        """Return the most recent active canonical speaker, creating 发言人A if none exist."""
        active = _active_canonical_speakers()
        if active:
            return active[-1]
        return _create_canonical_speaker({
            "local_speaker_id": "default",
            "start_ms": 0,
            "end_ms": 0,
            "segment_count": 0,
            "embedding": [],
        })

    def _drain_enrich(*, ws_open: bool = True):
        nonlocal enrich_future, kw_counter, canonical_speaker_registry
        if enrich_future is None or not enrich_future.done():
            return
        logger.info("[Enrich-drain] 开始处理 enrich 结果 (meeting=%d)", meeting.id)
        try:
            result = enrich_future.result()
            raw_speakers = result.get("speakers") or []
            alignment = result.get("alignment") or []
            items_snapshot: list[dict[str, Any]] = result.get("items") or []
            speaker_probe = result.get("speakerProbe") or {}

            # ── Resolve speakers ──
            speakers: list[dict[str, Any]] = []
            if raw_speakers:
                logger.info(
                    "[Speaker-probe] meeting=%d segments=%d raw_embedded=%d backfilled=%d missing=%d",
                    meeting.id,
                    int(speaker_probe.get("segmentCount") or len(raw_speakers)),
                    int(speaker_probe.get("rawEmbeddedSegments") or 0),
                    int(speaker_probe.get("backfilledSegments") or 0),
                    int(speaker_probe.get("missingSegments") or 0),
                )
                speakers, ws_open, _ = _resolve_canonical_speakers(raw_speakers, ws_open=ws_open)

            if not speakers:
                # cam++ 失败：严格模式下仅 defer；非严格模式在 defer 超限后走 default 兜底。
                if should_fallback_to_default_speaker(
                    items_snapshot,
                    max_defer_retries=_legacy_defer_max,
                ):
                    default_spk = _ensure_default_speaker()
                    db.session.commit()
                    window_start = min((int(it.get("start_ms") or 0) for it in items_snapshot), default=0)
                    window_end = max((int(it.get("end_ms") or it.get("start_ms") or 0) for it in items_snapshot), default=0)
                    speakers = [{
                        "speaker": default_spk.display_name,
                        "speaker_id": default_spk.speaker_id,
                        "local_speaker_id": default_spk.speaker_id,
                        "start_ms": window_start,
                        "end_ms": max(window_end, window_start + 1),
                    }]
                    logger.warning(
                        "[Enrich-drain] meeting=%d cam++ persistently empty, FALLBACK to %s for %d chunks "
                        "(would be dropped on next defer)",
                        meeting.id, default_spk.speaker_id, len(items_snapshot),
                    )
                else:
                    logger.info(
                        "[Enrich-drain] meeting=%d cam++ returned empty speakers, defer %d chunks "
                        "for next enrich retry (raw_speakers=%d, strict=%s)",
                        meeting.id, len(items_snapshot), len(raw_speakers), strict_speaker_commit,
                    )

            # ── Build and commit ──
            pieces, deferred_chunk_keys = _build_committable_segments(items_snapshot, speakers, alignment)
            logger.info(
                "[Enrich-drain] speakers=%d, pieces=%d, deferred=%d, chunks=%d (meeting=%d)",
                len(speakers), len(pieces), len(deferred_chunk_keys), len(items_snapshot), meeting.id,
            )
            committed_any = _commit_segments(pieces, ws_open=ws_open)
            if committed_any:
                if ws_open:
                    try:
                        ws.send(json.dumps({"type": "partial_transcript", "text": "", "chunkCount": chunk_count}, ensure_ascii=False))
                    except Exception:
                        ws_open = False
                ws_open = _broadcast_speaker_pending(ws_open=ws_open)
                kw_counter += 1
                if kw_counter % 2 == 0:
                    _publish_keywords(ws_open=ws_open)
            elif deferred_chunk_keys and strict_speaker_commit:
                ws_open = _broadcast_speaker_pending(ws_open=ws_open)

            # ── Cleanup pending_enrich ──
            _max_defer_retries = defer_max_retries()
            processed_keys = {int(item.get("chunk_key") or 0) for item in items_snapshot}
            removable_keys = processed_keys - deferred_chunk_keys
            for item in pending_enrich:
                ck = int(item.get("chunk_key") or 0)
                if ck in deferred_chunk_keys:
                    item["_defer_count"] = int(item.get("_defer_count") or 0) + 1
                    if _max_defer_retries > 0 and item["_defer_count"] > _max_defer_retries:
                        removable_keys.add(ck)
                        logger.warning(
                            "[Enrich-drain] giving up chunk %d after %d defer retries (meeting=%d)",
                            ck, item["_defer_count"], meeting.id,
                        )
            pending_enrich[:] = [
                item for item in pending_enrich
                if int(item.get("chunk_key") or 0) not in removable_keys
            ]
            if deferred_chunk_keys:
                logger.info(
                    "[Enrich-drain] deferred %d chunks: %s",
                    len(deferred_chunk_keys), sorted(deferred_chunk_keys),
                )
        except Exception as exc:
            logger.warning("后处理结果异常: %s", exc)
        finally:
            enrich_future = None

    def _trigger_asr(force: bool = False):
        """触发 FunASR streaming session 推送本批次新增音频到上游。

        ``force=True`` 跳过"墙钟最小间隔"节流，用于 end / 断线时的最终触发，
        确保尾部累积音频一定被推送。

        与旧 Qwen 版本的核心差异：streaming session 在整个会议生命周期内长连接，
        每次 _trigger_asr 仅负责把"当前累积 webm 中尚未推送的 PCM 段"投递给
        上游 ``submit_segment``；session 内部基于 cache 持续解码，从根本上避免
        旧实现"全量重转 + 切片"造成的边界复读。

        2026-05-13 Round 1 修复：原来主线程会再调一次 ``convert_full_and_trim``
        只为拿 ``total_ms`` 更新 ``stream_offset_ms`` / ``asr_processed_ms``。
        每 6s 重复跑两遍 ffmpeg 全量解码，30 分钟会议时纯 IO 不可接受。
        现改为 submit 完成回调中从 streaming session 读取已推送 PCM 总毫秒，
        消除一半 ffmpeg 开销。
        """
        nonlocal asr_submit_future, asr_last_chunk, asr_last_submit_wall
        if asr_session is None or not asr_session.is_alive():
            return
        if asr_submit_future is not None and not asr_submit_future.done():
            # 上一次 submit 还在执行（含 flush_ack 等待），跳过本轮避免阻塞主循环
            return
        if not all_raw_audio or len(all_raw_audio) < 200:
            return
        # 墙钟最小间隔节流：把小程序的高频微包累积成 ~2s 再喂 FunASR streaming，
        # 对齐 PC 端节奏。force=True（end / 断线最终触发）必须放行，确保尾部音频不丢。
        if (
            not force
            and asr_min_submit_interval_ms > 0
            and asr_last_submit_wall > 0
            and (time.monotonic() - asr_last_submit_wall) * 1000.0 < asr_min_submit_interval_ms
        ):
            return

        snapshot = bytes(all_raw_audio)
        cfg_snapshot = dict(audio_stream_config)
        logger.info(
            "[ASR-trigger] raw=%d bytes, processed_ms=%d, chunks=%d",
            len(snapshot), asr_processed_ms, chunk_count,
        )

        def _do_submit() -> int:
            try:
                pushed_ms = asr_session.submit_segment(
                    snapshot,
                    audio_format=cfg_snapshot.get("format"),
                    sample_rate=int(cfg_snapshot.get("sample_rate") or 16000),
                    channels=int(cfg_snapshot.get("channels") or 1),
                    bits_per_sample=int(cfg_snapshot.get("bits_per_sample") or 16),
                )
                return pushed_ms or 0
            except Exception as exc:
                logger.warning("[ASR-trigger] submit_segment 异常: %s", exc)
                return 0

        def _on_submit_done(_fut: Future) -> None:
            """submit 完成后从 streaming session 拿 PCM 进度，避免再跑一次 ffmpeg。"""
            nonlocal stream_offset_ms, asr_processed_ms
            try:
                processed = asr_session.get_last_processed_pcm_ms() if asr_session else 0
                if processed > 0:
                    stream_offset_ms = base_offset_ms + processed
                    asr_processed_ms = processed
            except Exception:
                pass

        asr_submit_future = asr_submit_executor.submit(_do_submit)
        asr_submit_future.add_done_callback(_on_submit_done)
        asr_last_chunk = chunk_count
        asr_last_submit_wall = time.monotonic()

    def _trigger_enrich(*, force_full_audio: bool = False):
        nonlocal enrich_future
        if enrich_future is not None and not enrich_future.done():
            return
        if not pending_enrich or not all_raw_audio:
            return

        items_snapshot = [dict(item) for item in pending_enrich]
        earliest = min(int(item.get("start_ms") or 0) for item in items_snapshot)
        latest = max(int(item.get("end_ms") or item.get("start_ms") or 0) for item in items_snapshot)

        if force_full_audio:
            audio_start = base_offset_ms
            audio_end = latest + 2000
            logger.info(
                "[Enrich-window] meeting=%d FINAL-FULL items=%d audio_span=%dms [%d→%d]",
                meeting.id, len(items_snapshot), audio_end - audio_start, audio_start, audio_end,
            )
        else:
            # 最小 enrich 窗口（毫秒）：低于此跨度的批次会向前扩充音频。
            try:
                _ENRICH_MIN_AUDIO_MS = int(os.getenv("REALTIME_ENRICH_MIN_AUDIO_MS") or "30000")
            except (TypeError, ValueError):
                _ENRICH_MIN_AUDIO_MS = 30_000
            if _ENRICH_MIN_AUDIO_MS < 5_000:
                _ENRICH_MIN_AUDIO_MS = 5_000

            items_span_ms = latest - earliest + 2000
            if items_span_ms < _ENRICH_MIN_AUDIO_MS:
                audio_start = max(base_offset_ms, latest + 2000 - _ENRICH_MIN_AUDIO_MS)
            else:
                audio_start = earliest
            audio_end = latest + 2000

            deferred_in_batch = sum(1 for it in items_snapshot if int(it.get("_defer_count") or 0) > 0)
            logger.info(
                "[Enrich-window] meeting=%d items=%d deferred_retries=%d items_span=%dms audio_span=%dms [%d→%d]",
                meeting.id, len(items_snapshot), deferred_in_batch,
                latest - earliest, audio_end - audio_start, audio_start, audio_end,
            )

        local_start = max(0, audio_start - base_offset_ms)
        local_end = max(local_start, audio_end - base_offset_ms)

        diarize_wav, _ = convert_full_and_trim(
            bytes(all_raw_audio),
            trim_start_ms=local_start,
            trim_end_ms=local_end,
            audio_format=audio_stream_config.get("format"),
            sample_rate=int(audio_stream_config.get("sample_rate") or 16000),
            channels=int(audio_stream_config.get("channels") or 1),
            bits_per_sample=int(audio_stream_config.get("bits_per_sample") or 16),
        )
        if not diarize_wav or len(diarize_wav) < 100:
            return

        items_local_start = max(0, earliest - base_offset_ms)
        items_local_end = max(items_local_start, latest - base_offset_ms + 2000)
        align_wav, _ = convert_full_and_trim(
            bytes(all_raw_audio),
            trim_start_ms=items_local_start,
            trim_end_ms=items_local_end,
            audio_format=audio_stream_config.get("format"),
            sample_rate=int(audio_stream_config.get("sample_rate") or 16000),
            channels=int(audio_stream_config.get("channels") or 1),
            bits_per_sample=int(audio_stream_config.get("bits_per_sample") or 16),
        )

        combined = " ".join(str(item.get("content") or "") for item in items_snapshot)
        diarize_base = audio_start
        align_base = earliest

        def _worker():
            speakers: list[dict] = []
            alignment: list[dict] = []
            speaker_probe: dict[str, Any] = {
                "segmentCount": 0,
                "rawEmbeddedSegments": 0,
                "backfilledSegments": 0,
                "missingSegments": 0,
                "errors": [],
            }
            try:
                speakers = call_speaker_diarization(diarize_wav, base_offset_ms=diarize_base)
                speaker_probe["segmentCount"] = len(speakers)
                speaker_probe["rawEmbeddedSegments"] = sum(
                    1 for seg in speakers if seg.get("spk_embedding")
                )
                backfill_result = backfill_diarization_segment_embeddings(
                    diarize_wav, speakers, timeline_base_ms=diarize_base,
                )
                speaker_probe.update(backfill_result)
            except Exception as e:
                logger.warning("cam++ 说话人分离异常: %s", e)
                speaker_probe["errors"] = [str(e)]
            try:
                if align_wav and len(align_wav) >= 100:
                    alignment = call_forced_aligner(align_wav, combined, base_offset_ms=align_base)
            except Exception as e:
                logger.warning("ForcedAligner 对齐异常: %s", e)
            return {
                "speakers": speakers,
                "alignment": alignment,
                "items": items_snapshot,
                "speakerProbe": speaker_probe,
            }

        enrich_future = executor.submit(_worker)

    def _flush_pending_at_session_end(*, ws_open: bool = True, max_rounds: int = 5) -> bool:
        """会议结束时用整段录音做 final diarize，尽量清空 pending_enrich。"""
        nonlocal enrich_future
        rounds = 0
        while pending_enrich and rounds < max_rounds:
            rounds += 1
            if enrich_future is not None and not enrich_future.done():
                try:
                    enrich_future.result(timeout=90)
                except Exception:
                    pass
            if enrich_future is not None and enrich_future.done():
                _drain_enrich(ws_open=ws_open)
                if not pending_enrich:
                    break
            _trigger_enrich(force_full_audio=True)
            if enrich_future is None:
                break
            try:
                enrich_future.result(timeout=90)
            except Exception:
                logger.warning(
                    "[Strict-speaker] meeting=%d final enrich round %d timed out",
                    meeting.id, rounds,
                )
                break
            _drain_enrich(ws_open=ws_open)
        if pending_enrich:
            logger.warning(
                "[Strict-speaker] meeting=%d %d chunks left for refine",
                meeting.id, len(pending_enrich),
            )
            return False
        return True

    def _handle_focus_start(payload):
        nonlocal in_focus, active_focus
        marker = _resolve_focus_marker(payload)
        code = str(payload.get("segmentCode") or f"seg_{meeting.id}_{int(time.time() * 1000)}")
        in_focus = True

        fs = None
        if code:
            fs = meeting.focus_segments.filter_by(segment_code=code).first()
        if fs is None:
            fs = meeting.focus_segments.filter(FocusSegment.raw_end_offset_ms.is_(None), FocusSegment.end_offset_ms.is_(None)).first()
        if fs is None:
            fs = FocusSegment(
                meeting_id=meeting.id, segment_code=code,
                start_offset_ms=marker, end_offset_ms=None,
                raw_start_offset_ms=marker, raw_end_offset_ms=None,
                start_clock_hm=payload.get("startClockHm"),
                boundary_status="raw", created_by=payload.get("createdBy") or "管理员",
            )
            db.session.add(fs)
            meeting.focus_segment_count = int(meeting.focus_segment_count or 0) + 1
        else:
            fs.start_offset_ms = marker
            fs.raw_start_offset_ms = marker
            fs.start_clock_hm = payload.get("startClockHm") or fs.start_clock_hm
            fs.boundary_status = "raw"
        active_focus = fs
        update_meeting_transcript_highlights(meeting.id)
        db.session.commit()
        ws.send(json.dumps({
            "type": "focus_ack", "action": "started",
            "offsetMs": marker, "segmentCode": fs.segment_code,
            "status": "ok", "segment": fs.to_dict(),
        }, ensure_ascii=False))

    def _handle_focus_end(payload):
        nonlocal in_focus, active_focus
        marker = _resolve_focus_marker(payload)
        code = payload.get("segmentCode")
        in_focus = False

        fs = None
        if code:
            fs = meeting.focus_segments.filter_by(segment_code=code).first()
        if fs is None:
            fs = meeting.focus_segments.filter(FocusSegment.raw_end_offset_ms.is_(None), FocusSegment.end_offset_ms.is_(None)).first()
        if fs:
            raw_start = int(fs.raw_start_offset_ms if fs.raw_start_offset_ms is not None else fs.start_offset_ms or 0)
            fs.raw_end_offset_ms = max(marker, raw_start)
            fs.end_offset_ms = fs.raw_end_offset_ms
            fs.end_reason = payload.get("endReason") or fs.end_reason or "manual"
            fs.ended_at = fs.ended_at or now_china()
            fs.boundary_status = "resolved"
            update_meeting_transcript_highlights(meeting.id)
            db.session.commit()
        active_focus = None
        ws.send(json.dumps({
            "type": "focus_ack", "action": "ended",
            "offsetMs": marker,
            "segmentCode": fs.segment_code if fs else (code or ""),
            "status": "ok" if fs else "not_found",
            "endReason": payload.get("endReason") or "manual",
            "segment": fs.to_dict() if fs else None,
        }, ensure_ascii=False))

    # ── Main loop ────────────────────────────────────────────────────────────

    def _check_asr_session_alive() -> bool:
        """检查 ASR session 健康状态；若已死则给前端发 error 并把会议标 FAILED。

        旧实现里 ``_trigger_asr`` 看到 ``not is_alive()`` 会静默 return，
        音频继续累积但永远不再被识别，用户感知是"屏幕一直没字且没错误提示"。
        新增显式感知：
        - 上游推理崩溃（``inference_failed``）→ 客户端拿到 ``code``+``message``
        - 网络层异常 / FunASR 服务挂掉 → 客户端拿到默认 ``asr_dead``
        会议状态被置 FAILED，避免后续 ``finally`` 把会议错误地置为 PAUSED/COMPLETED。
        """
        nonlocal upstream_failed
        if asr_session is None or asr_session.is_alive():
            return True
        err = asr_session.pop_last_error() or {
            "code": "asr_dead",
            "message": "实时 ASR 通道已断开，会议已停止识别",
        }
        try:
            ws.send(json.dumps({
                "type": "error",
                "code": err.get("code") or "asr_dead",
                "message": err.get("message") or "实时 ASR 通道已断开",
            }, ensure_ascii=False))
        except Exception:
            pass
        upstream_failed = True
        return False

    try:
        if uses_cloud_asr:
            _check_cloud_policy()
        # ── Ready ──
        ws.send(json.dumps({
            "type": "ready",
            "meetingId": meeting.to_dict()["id"],
            "status": meeting.status,
            "meetingElapsedMs": ready_elapsed_ms,
            "sessionBaseOffsetMs": int(base_offset_ms),
            "activeFocusSegment": active_focus.to_dict() if active_focus else None,
            "registeredSpeakers": [
                item.to_dict()
                for item in sorted(
                    [row for row in canonical_speaker_registry if not row.merged_into_speaker_id],
                    key=lambda row: _speaker_sort_key(row.speaker_id),
                )
            ],
        }, ensure_ascii=False))

        last_packet_at = time.monotonic()
        while True:
            # Poll both paths. A dead browser can leave a half-open TCP socket
            # without ever sending a close frame. Audio or a ping renews it.
            message = ws.receive(timeout=0.15 if uses_cloud_asr else 1.0)
            now = time.monotonic()
            if message is not None:
                last_packet_at = now
            elif not getattr(ws, "connected", False) or now - last_packet_at >= CAPTURE_IDLE_SECONDS:
                break
            if now - policy_checked_at >= 1:
                policy_checked_at = now
                if uses_cloud_asr:
                    _check_cloud_policy()
                else:
                    db.session.refresh(meeting, attribute_names=["realtime_transcription", "ended_at"])
                    if not meeting.live_transcription or meeting.ended_at:
                        break
            if uses_cloud_asr:
                _drain_asr()
                if not _check_asr_session_alive():
                    break
            if message is None:
                continue

            if isinstance(message, (bytes, bytearray, memoryview)):
                if not isinstance(message, bytes):
                    message = bytes(message)
                if uses_cloud_asr:
                    asr_session.submit_chunk(message)
                    cloud_digest.update(message)
                    stream_offset_ms = base_offset_ms + asr_session.get_last_processed_pcm_ms()
                    chunk_count += 1
                    total_audio_bytes += len(message)
                    continue
                chunk_count += 1
                total_audio_bytes += len(message)
                all_raw_audio.extend(message)

                got_final = _drain_asr()
                _drain_enrich()
                _drain_optimize()

                # ASR 死亡感知：发现 session 异常立刻通知前端 + 标 FAILED + 跳出
                if not _check_asr_session_alive():
                    break

                if chunk_count % asr_interval == 0:
                    _trigger_asr()
                if got_final or (pending_enrich and (enrich_future is None or enrich_future.done())):
                    _trigger_enrich()
                elif chunk_count % enrich_interval == 0:
                    _trigger_enrich()

            else:
                try:
                    payload = json.loads(message)
                except Exception:
                    ws.send(json.dumps({"type": "error", "message": "消息格式错误"}))
                    continue
                ev = payload.get("type")
                if ev == "ping":
                    ws.send(json.dumps({"type": "pong"}))
                elif ev == "audio_config":
                    _update_audio_stream_config(payload)
                    if asr_session is not None:
                        asr_session.update_audio_stream_config(audio_stream_config)
                    ws.send(json.dumps({
                        "type": "audio_config_ack",
                        "format": audio_stream_config.get("format"),
                        "sampleRate": audio_stream_config.get("sample_rate"),
                        "channels": audio_stream_config.get("channels"),
                        "bitsPerSample": audio_stream_config.get("bits_per_sample"),
                    }, ensure_ascii=False))
                elif ev == "start_focus":
                    _handle_focus_start(payload)
                elif ev == "end_focus":
                    _handle_focus_end(payload)
                elif ev == "start":
                    _update_audio_stream_config(payload)
                    if asr_session is not None:
                        asr_session.update_audio_stream_config(audio_stream_config)
                elif ev == "end":
                    if uses_cloud_asr:
                        _check_cloud_policy()
                        confirmed = asr_session.flush_final()
                        _drain_asr()
                        # Record success before the ACK. If the ACK is lost the
                        # later HTTP upload still verifies this exact recording.
                        with audio_lock(pk):
                            _check_cloud_policy()
                            if not (confirmed and total_audio_bytes and kw_counter):
                                raise RuntimeError("未收到完整的火山实时稿")
                            if kw_counter % 2:
                                _publish_keywords()
                            meeting.cloud_stream_digest = cloud_digest.hexdigest()
                            meeting.status = "PAUSED"
                            db.session.commit()
                        session_ended = True
                        ws.send(json.dumps({"type": "session_closed", "audioBytes": total_audio_bytes,
                                            "chunkCount": chunk_count}))
                        break
                    session_ended = True
                    # Final ASR pass：必须覆盖"end 信令到达瞬间还没被推送的累积音频"。
                    # 旧实现 `if done(): _trigger_asr()` 在上一轮还在跑时跳过本次触发，
                    # 然后只 wait 已在跑的那一轮——但那一轮 snapshot 的是触发瞬间的
                    # all_raw_audio，之后又积了 1-6 个 chunk（最后 2-12 秒）的音频
                    # **永远不会被推送**。修复：先 await 已在跑的轮次，再补触发一次
                    # 覆盖最新的 all_raw_audio，再 await。
                    if asr_submit_future is not None and not asr_submit_future.done():
                        try:
                            asr_submit_future.result(timeout=30)
                        except Exception:
                            pass
                    _trigger_asr(force=True)
                    if asr_submit_future is not None:
                        try:
                            asr_submit_future.result(timeout=30)
                        except Exception:
                            pass
                    # 通知上游 end，把 streaming cache 内残余文本输出为最后 complete
                    if asr_session is not None:
                        try:
                            asr_session.flush_final(total_audio_ms_hint=asr_processed_ms)
                        except Exception as exc:
                            logger.info("[ASR] flush_final 异常: %s", exc)
                    _drain_asr()
                    # Final enrichment pass（整段录音 diarize，冲刷 pending）
                    _flush_pending_at_session_end(ws_open=True)
                    _schedule_batch_optimize(_load_open_row())
                    _trigger_optimize()
                    _force_drain_optimize_until_empty(ws_open=True)
                    ws.send(json.dumps({
                        "type": "session_closed",
                        "audioBytes": total_audio_bytes,
                        "chunkCount": chunk_count,
                    }, ensure_ascii=False))
                    break

    except ConnectionClosed:
        logger.info("WebSocket 连接关闭 meeting_id=%s", meeting.id)
    except Exception as exc:
        if not uses_cloud_asr:
            raise
        db.session.rollback()
        logger.warning("[ASR] 火山实时转写中断 meeting=%d (%s)", pk, type(exc).__name__)
        try:
            ws.send(json.dumps({"type": "error", "code": "CLOUD_LIVE_INCOMPLETE",
                                "message": "火山实时稿未完整确认，请继续保存录音"}, ensure_ascii=False))
        except Exception:
            pass
    finally:
        # Do not hold the single capture slot for a minutes-long local
        # inference after a crash. The saved recording will be transcribed
        # in full. A normal end still drains the existing local pipeline.
        if not uses_cloud_asr and session_ended:
            try:
                _drain_asr(ws_open=False)
                _flush_pending_at_session_end(ws_open=False)
                _schedule_batch_optimize(_load_open_row())
                if optimize_future is None:
                    _trigger_optimize()
                # finally 路径用更短的总时限，避免客户端异常断线时一直阻塞；
                # 完不成的 job 会被强制丢弃，会议状态才能正常推进到 PAUSED/COMPLETED。
                _force_drain_optimize_until_empty(ws_open=False, total_timeout=60.0, per_job_timeout=20.0)
            except Exception:
                logger.info("[Cleanup] 最终 drain/overwrite 异常", exc_info=True)
        if asr_session is not None:
            try:
                asr_session.close()
            except Exception:
                pass
        if uses_cloud_asr and not session_ended:
            # Keep already confirmed utterances even if the client disconnected
            # while receive() was blocked. Closing the upstream comes first.
            try:
                _drain_asr(ws_open=False)
            except Exception:
                db.session.rollback()
        executor.shutdown(wait=False, cancel_futures=True)
        asr_submit_executor.shutdown(wait=False, cancel_futures=True)
        optimize_executor.shutdown(wait=False, cancel_futures=True)
    if upstream_failed:
        return "FAILED"
    return "PAUSED" if session_ended else "INTERRUPTED"
