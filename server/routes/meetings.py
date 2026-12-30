"""会议相关路由"""
import json
from functools import wraps
from uuid import uuid4
import logging
import os
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote
from werkzeug.utils import secure_filename
from flask import abort, Blueprint, request, jsonify, current_app, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity
from extensions import db
from utils.timezone import now_china
from models.meeting import Meeting
from models.audio_file import AudioFile
from models.focus_segment import FocusSegment
from models.meeting_speaker import MeetingSpeaker
from models.transcript_segment import TranscriptSegment
from models.meeting_keyword import MeetingKeyword
from models.meeting_summary import MeetingSummary
from models.summary_template import SummaryTemplate
from models.channel_config import ChannelConfig
from models.voiceprint_setting import VoiceprintSetting, SpeakerProfile
from models.folio_offline_record import (
    ALLOWED_STATUSES,
    FolioOfflineRecord,
    STATUS_PENDING,
    STATUS_TRANSCRIBED,
)
from services.qa_history import sanitize_qa_history
from services.focus_boundary import update_meeting_transcript_highlights
from services.meeting_finalize import plan_meeting_finalize
from services.recognition import (
    OPEN_STREAM_HANDLERS, audio_lock, file_authorized, meeting_choices, recognition_options, requested_engine,
)
from services.recording_upload import recording_digests, store_recording
from services import volcengine
from services.meeting_recovery import (
    AUDIO_UPLOAD_INCOMPLETE_MESSAGE,
    mark_meeting_audio_incomplete,
    meeting_has_audio_files,
    recover_incomplete_upload_meetings, recover_stale_recordings,
)
from services.mock_ai import build_keywords
from services.model_health import get_model_health
from services.summary_provider import call_grouped_summary
from services.summary_template_renderer import (
    SummaryTemplateRenderError,
    build_grouped_context,
    build_grouped_summary_context,
    build_template_context,
    is_grouped_template,
    render_grouped_template_docx,
    render_summary_template_docx,
    resolve_template_file_path,
)
from services.summary_template_selection import select_export_summary_template
from services.summary_word_storage import (
    SummaryWordStorageError,
    find_latest_summary_word,
    save_summary_word,
)
from services.task_runner import (
    MEETING_IN_PROGRESS_ERROR_CODE,
    CAPTURE_LOCK, recording_conflict, finish_realtime_session, has_active_realtime_session,
    enqueue_offline_processing,
    enqueue_playback_conversion,
    enqueue_realtime_refine,
    enqueue_summary_generation,
    offline_queue_busy,
    realtime_creation_conflict,
    realtime_session_conflict,
    resolve_meeting_audio_path,
)


def _realtime_refine_enabled() -> bool:
    """``REALTIME_REFINE_ENABLED`` 环境变量控制，默认开启。"""
    raw = (os.getenv("REALTIME_REFINE_ENABLED") or "").strip().lower()
    if not raw:
        return True
    return raw not in {"0", "false", "no", "off"}


meetings_bp = Blueprint('meetings', __name__)

ALLOWED_AUDIO_EXT = {'mp3', 'wav', 'mp4', 'm4a', 'aac', 'flac', 'ogg', 'webm'}
COS_REQUIRED_ENV_KEYS = ('COS_BUCKET', 'COS_REGION', 'COS_SECRET_ID', 'COS_SECRET_KEY', 'COS_CDN_BASE_URL')
_logger = logging.getLogger(__name__)


def _parse_upload_audio_filename(filename: str) -> tuple[str, str, str]:
    """Return ``(original_name, stored_name, ext)`` for an uploaded audio file.

    ``secure_filename`` strips non-ASCII characters, so extension must be taken
    from the raw filename. Otherwise ``虚拟商品对接会议.m4a`` becomes ``m4a`` and
    fails format validation.
    """
    original_name = (filename or '').strip()
    if not original_name or '.' not in original_name:
        return original_name, original_name, ''
    base, ext = original_name.rsplit('.', 1)
    ext = ext.lower()
    safe_base = secure_filename(base) or 'audio'
    stored_name = f'{safe_base}.{ext}'
    return original_name, stored_name, ext


def _resolve_upload_filename(file) -> str:
    """Resolve logical filename for multipart uploads.

    WeChat mini-program ``uni.uploadFile`` only sends a temp path (often without
    extension). Clients pass the original name via ``fileName`` form field.

    小程序真机下 ``wx.uploadFile`` 不会对 formData 中的中文做编码，会破坏 multipart
    请求体，因此客户端对 ``fileName`` 做了 ``encodeURIComponent``，这里需 ``unquote``
    还原。``unquote`` 对未编码的纯 ASCII 串是幂等的，PC/H5 端不受影响。
    """
    raw_form_name = (request.form.get('fileName') or request.form.get('originalName') or '').strip()
    form_name = unquote(raw_form_name) if raw_form_name else ''
    multipart_name = (file.filename or '').strip()
    if form_name and '.' in form_name:
        return form_name
    if multipart_name and '.' in multipart_name:
        return multipart_name
    return form_name or multipart_name


try:
    from utils.uploadcos import upload_bytes
except Exception:  # pragma: no cover - 依赖未安装时返回配置错误
    upload_bytes = None


def _normalize_meeting_pk(meeting_id):
    value = str(meeting_id).strip().removeprefix("m_")
    if not value.isdecimal() or len(value) > 18:
        abort(404)
    return int(value)


def _normalize_summary_template_pk(template_id):
    value = str(template_id).strip()
    if value.startswith('st_'):
        value = value[3:]
    return int(value)


def _resolve_user_summary_template(template_id, user_id=None):
    # 模板不区分用户：任意登录用户均可选用同一份共享模板池中的启用模板，
    # 因此解析时仅按模板 ID + 启用状态过滤，不再限定 user_id。
    if not template_id:
        return None
    try:
        pk = _normalize_summary_template_pk(template_id)
    except (TypeError, ValueError):
        return None
    return SummaryTemplate.query.filter_by(id=pk, status='ENABLED').first()


def _default_user_summary_template(user_id=None):
    # 全局默认模板：未显式选择模板时，回退到共享模板池中标记为默认的启用模板。
    return (
        SummaryTemplate.query
        .filter_by(status='ENABLED', is_default=True)
        .order_by(SummaryTemplate.updated_at.desc())
        .first()
    )


def _fallback_word_summary_templates():
    query = SummaryTemplate.query.filter(
        SummaryTemplate.status == 'ENABLED',
        SummaryTemplate.template_file_path.isnot(None),
        SummaryTemplate.template_file_path != '',
    )
    return (
        query
        .order_by(SummaryTemplate.is_default.desc(), SummaryTemplate.updated_at.desc())
        .all()
    )


def _visible_meetings():
    # Preserve the existing local shared workspace, but never share a cloud
    # authorization, its attached audio, or named speaker results across users.
    return Meeting.query.filter(db.or_(
        Meeting.recognition_engine.is_(None),
        Meeting.recognition_engine == "local",
        Meeting.user_id == int(get_jwt_identity()),
    ))


def _query_meeting(meeting_id):
    return _visible_meetings().filter_by(id=_normalize_meeting_pk(meeting_id)).first_or_404()


def _owned_meeting(meeting_id):
    meeting = _query_meeting(meeting_id)
    if meeting.user_id != int(get_jwt_identity()):
        abort(404)
    return meeting


def _check_recording_id(meeting, data=None):
    # Older clients do not have this field. New clients must never target a
    # different capture after SQLite reuses a deleted integer meeting id.
    if data is None:
        data = request.get_json(silent=True)
    if isinstance(data, dict) and 'recordingId' in data and data['recordingId'] != meeting.recording_id:
        response = jsonify(error='录音与会议不符，请保留原录音', code='RECORDING_MISMATCH')
        response.status_code = 409
        abort(response)


def _serialize_audio(fn):
    @wraps(fn)
    def guarded(meeting_id):
        with audio_lock(_normalize_meeting_pk(meeting_id)):
            return fn(meeting_id)
    return guarded


def _check_retry_ready(meeting, kind):
    # A worker commits its final DB state before clearing the queue key.
    # Retrying in that window would set a running state but enqueue nothing.
    if offline_queue_busy(meeting_id=meeting.id, kind=kind):
        response = jsonify(error='上一次任务还在收尾，请稍后重试')
        response.status_code = 409
        abort(response)


def _normalize_transcript_pk(transcript_id):
    value = str(transcript_id).strip()
    if value.startswith('tr_'):
        value = value[3:]
    return int(value)


def _meeting_brief_dict(meeting, *, audio_files=None, speaker_names=None):
    data = meeting.to_dict()
    data['isOwner'] = meeting.user_id == int(get_jwt_identity())
    if audio_files is None:
        audio_files = meeting.audio_files.order_by(AudioFile.created_at.desc()).all()
    data['audioFiles'] = [item.to_dict() for item in audio_files]
    if not data.get('audioDurationSec'):
        total_dur = sum(int(af.duration_sec or 0) for af in audio_files)
        if total_dur > 0:
            data['audioDurationSec'] = total_dur
    if speaker_names is None:
        speaker_rows = (
            meeting.meeting_speakers
            .filter(MeetingSpeaker.merged_into_speaker_id.is_(None))
            .order_by(MeetingSpeaker.id.asc())
            .all()
        )
        if speaker_rows:
            speaker_names = [row.display_name for row in speaker_rows]
        else:
            speakers = (
                db.session.query(TranscriptSegment.speaker)
                .filter(
                    TranscriptSegment.meeting_id == meeting.id,
                    TranscriptSegment.speaker.isnot(None),
                    TranscriptSegment.speaker != '',
                )
                .distinct()
                .all()
            )
            speaker_names = [row[0] for row in speakers]
    data['speakerNames'] = speaker_names
    data['speakerCount'] = len(speaker_names)
    return data


def _meeting_detail_dict(meeting):
    data = _meeting_brief_dict(meeting)
    data['focusSegments'] = [item.to_dict() for item in meeting.focus_segments.order_by(FocusSegment.start_offset_ms.asc()).all()]
    data['transcripts'] = [item.to_dict() for item in meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()]
    data['keywords'] = [item.to_dict() for item in meeting.keywords.order_by(MeetingKeyword.weight.desc()).all()]
    return data


def _meeting_elapsed_ms(meeting) -> int:
    latest_end_ms = (
        db.session.query(TranscriptSegment.end_ms)
        .filter(TranscriptSegment.meeting_id == meeting.id)
        .order_by(TranscriptSegment.end_ms.desc(), TranscriptSegment.id.desc())
        .limit(1)
        .scalar()
    )
    latest_end_ms = int(latest_end_ms or 0)
    if not meeting.started_at:
        return latest_end_ms
    wall_elapsed_ms = max(0, int((now_china() - meeting.started_at).total_seconds() * 1000))
    return max(latest_end_ms, wall_elapsed_ms)


def _store_local_upload(file_bytes, object_key):
    upload_root = current_app.config.get('UPLOAD_DIR')
    full_path = os.path.join(upload_root, object_key)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, 'wb') as f:
        f.write(file_bytes)
    return f'/uploads/{object_key}'


@meetings_bp.route('', methods=['GET'])
@jwt_required()
def list_meetings():
    """本地共享会议和当前用户授权的火山会议。"""
    try:
        # 无 audio_files 的上传空壳转入错误列表，避免占「处理中」并干扰观感。
        recover_incomplete_upload_meetings()
        recover_stale_recordings()
    except Exception:
        db.session.rollback()
        _logger.warning("回收无音频上传会议失败", exc_info=True)

    keyword = (request.args.get('keyword') or '').strip()
    source_type = (request.args.get('sourceType') or '').strip().upper()
    status = (request.args.get('status') or '').strip().upper()
    date_value = (request.args.get('date') or '').strip()
    page = max(int(request.args.get('page', 1)), 1)
    page_size = min(max(int(request.args.get('pageSize', 12)), 1), 100)

    query = _visible_meetings()
    if keyword:
        query = query.filter(Meeting.title.like(f'%{keyword}%'))
    if source_type:
        query = query.filter(Meeting.source_type == source_type)
    if status:
        status_values = [item.strip().upper() for item in status.split(',') if item.strip()]
        if len(status_values) == 1:
            query = query.filter(Meeting.status == status_values[0])
        elif len(status_values) > 1:
            query = query.filter(Meeting.status.in_(status_values))
    if date_value:
        query = query.filter(db.func.date(Meeting.created_at) == date_value)

    total = query.count()
    rows = query.order_by(Meeting.updated_at.desc()).offset((page - 1) * page_size).limit(page_size).all()

    audio_map: dict[int, list] = {m.id: [] for m in rows}
    spk_rows_map: dict[int, list[str]] = {m.id: [] for m in rows}
    if rows:
        ids = [m.id for m in rows]
        for af in AudioFile.query.filter(AudioFile.meeting_id.in_(ids)).order_by(AudioFile.created_at.desc()).all():
            if af.meeting_id in audio_map:
                audio_map[af.meeting_id].append(af)
        for ms in MeetingSpeaker.query.filter(
            MeetingSpeaker.meeting_id.in_(ids),
            MeetingSpeaker.merged_into_speaker_id.is_(None),
        ).order_by(MeetingSpeaker.id.asc()).all():
            if ms.meeting_id in spk_rows_map:
                spk_rows_map[ms.meeting_id].append(ms.display_name)

    speaker_names_map: dict[int, list[str]] = {}
    missing_spk_ids = []
    for m in rows:
        names = spk_rows_map.get(m.id) or []
        if names:
            speaker_names_map[m.id] = names
        else:
            missing_spk_ids.append(m.id)
            speaker_names_map[m.id] = []
    if missing_spk_ids:
        for mid, spk in (
            db.session.query(TranscriptSegment.meeting_id, TranscriptSegment.speaker)
            .filter(
                TranscriptSegment.meeting_id.in_(missing_spk_ids),
                TranscriptSegment.speaker.isnot(None),
                TranscriptSegment.speaker != '',
            )
            .distinct()
            .all()
        ):
            if spk not in speaker_names_map.get(mid, []):
                speaker_names_map.setdefault(mid, []).append(spk)

    return jsonify({
        'items': [
            _meeting_brief_dict(item, audio_files=audio_map.get(item.id, []), speaker_names=speaker_names_map.get(item.id, []))
            for item in rows
        ],
        'page': page,
        'pageSize': page_size,
        'total': total,
    })


@meetings_bp.route('/recognition-options', methods=['GET'])
@jwt_required()
def get_recognition_options():
    return jsonify(recognition_options())


@meetings_bp.route('/<meeting_id>/start-recording', methods=['POST'])
@jwt_required()
@_serialize_audio
def start_recording(meeting_id):
    """Start without an ASR socket, or continue recording after ASR fails."""
    with CAPTURE_LOCK:
        meeting = _owned_meeting(meeting_id)
        _check_recording_id(meeting)
        if meeting.source_type != 'REALTIME' or meeting.ended_at or meeting.recording_digest or meeting.cloud_stream_digest:
            return jsonify(error='本场会议已结束或不支持现场录音'), 409
        if meeting.status not in ('RECORDING', 'CREATED', 'TRANSCRIBING', 'PAUSED', 'INTERRUPTED', 'FAILED'):
            return jsonify(error='当前会议状态不能开始录音'), 409
        conflict = recording_conflict(meeting.id) or realtime_session_conflict(exclude_meeting_id=meeting.id)
        if conflict:
            return jsonify(error=conflict['message'], **conflict), 409
        meeting.realtime_transcription = False
        meeting.status = 'RECORDING'
        meeting.started_at = meeting.started_at or now_china()
        meeting.recording_heartbeat = now_china()
        meeting.error_code = meeting.error_message = None
        db.session.commit()
        finish_realtime_session(meeting.id)
        return jsonify(meeting=_meeting_brief_dict(meeting))


@meetings_bp.route('/<meeting_id>/recording-heartbeat', methods=['POST'])
@jwt_required()
@_serialize_audio
def recording_heartbeat(meeting_id):
    with CAPTURE_LOCK:
        meeting = _owned_meeting(meeting_id)
        _check_recording_id(meeting)
        if (meeting.status != 'RECORDING' or meeting.ended_at or recording_conflict(meeting.id)
                or realtime_session_conflict(exclude_meeting_id=meeting.id)):
            return jsonify(error='录音会话已失效，请保留本地录音并在结束后上传'), 409
        meeting.recording_heartbeat = now_china()
        db.session.commit()
    return jsonify(ok=True)


@meetings_bp.route('', methods=['POST'])
@jwt_required()
def create_meeting():
    """创建会议"""
    data = request.get_json()
    if not isinstance(data, dict) or not data.get('title'):
        return jsonify({'error': '会议名称不能为空'}), 400
    user_id = int(get_jwt_identity())
    
    source_type = str(data.get('source_type') or data.get('sourceType') or 'UPLOAD').strip().upper()
    try:
        choices = meeting_choices(data, source_type)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if source_type == 'REALTIME':
        conflict = realtime_creation_conflict()
        if conflict:
            return jsonify({
                'error': conflict.get('message') or '当前已有会议进行中，请等待会议结束',
                'code': conflict.get('code') or MEETING_IN_PROGRESS_ERROR_CODE,
                'message': conflict.get('message') or '当前已有会议进行中，请等待会议结束',
            }), 409

    is_encrypted = bool(data.get('isEncrypted', True))
    password = data.get('password')
    raw_template_id = data.get('summary_template_id') or data.get('summaryTemplateId')
    summary_template = _resolve_user_summary_template(raw_template_id, user_id) if raw_template_id else _default_user_summary_template(user_id)
    if raw_template_id and not summary_template:
        return jsonify({'error': '总结模板不存在或已停用'}), 400

    meeting = Meeting(
        **choices,
        recording_id=str(uuid4()) if source_type == 'REALTIME' else None,
        user_id=user_id,
        title=data['title'],
        description=data.get('description') or data.get('note'),
        status='CREATED',
        source_type=source_type,
        live_source=data.get('live_source') or data.get('liveSource'),
        task_type=data.get('task_type') or data.get('taskType') or 'REALTIME_SUMMARY',
        audio_file_name=data.get('audio_file_name') or data.get('audioFileName'),
        audio_url=None if choices['cloud_app_id'] else data.get('audio_url') or data.get('audioUrl'),
        audio_duration_sec=data.get('audio_duration_sec') or data.get('audioDurationSec') or 0,
        summary_template_id=summary_template.id if summary_template else None,
        is_encrypted=is_encrypted,
        request_id=data.get('requestId'),
        started_at=now_china(),
    )
    if is_encrypted and password:
        meeting.set_password(password)

    db.session.add(meeting)
    db.session.commit()
    
    return jsonify(_meeting_brief_dict(meeting)), 201


@meetings_bp.route('/<meeting_id>', methods=['GET'])
@jwt_required()
def get_meeting(meeting_id):
    """获取会议详情"""
    meeting = _query_meeting(meeting_id)
    return jsonify(_meeting_brief_dict(meeting))


@meetings_bp.route('/<meeting_id>/detail', methods=['GET'])
@jwt_required()
def get_meeting_detail(meeting_id):
    """获取会议详情（聚合）"""
    meeting = _query_meeting(meeting_id)
    return jsonify(_meeting_detail_dict(meeting))


@meetings_bp.route('/<meeting_id>', methods=['PUT'])
@jwt_required()
def update_meeting(meeting_id):
    """更新会议"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json()
    
    if not data:
        return jsonify({'error': '请求体不能为空'}), 400

    immutable = {'recognitionEngine', 'realtimeTranscription', 'cloudConsent',
                 'cloudRealtimeConsent', 'cloudFileFallback', 'cloudStreamDigest',
                 'recordingId', 'resumeOffsetMs', 'cloudStreamFinalized'}
    if meeting.recording_id or meeting.recording_digest or (meeting.cloud_app_id and meeting_has_audio_files(meeting)):
        immutable.update({'status', 'endedAt', 'errorCode', 'error_code', 'errorMessage', 'error_message'})
    if meeting.recording_id or meeting.cloud_app_id or meeting.recording_digest:
        immutable.update({'sourceType', 'source_type', 'audioUrl', 'audio_url', 'audioFileName', 'audio_file_name'})
    if immutable.intersection(data):
        return jsonify(error='会议的识别模式和已保存的录音不能直接修改'), 400
    if data.get('title') is not None:
        meeting.title = data['title']
    if 'description' in data:
        meeting.description = data['description']
    if 'note' in data:
        meeting.description = data['note']
    if 'status' in data and data['status']:
        meeting.status = data['status']
    if 'source_type' in data or 'sourceType' in data:
        meeting.source_type = (data.get('source_type') or data.get('sourceType') or meeting.source_type).upper()
    if 'live_source' in data:
        meeting.live_source = data['live_source']
    if 'liveSource' in data:
        meeting.live_source = data['liveSource']
    if 'task_type' in data:
        meeting.task_type = data['task_type']
    if 'taskType' in data:
        meeting.task_type = data['taskType']
    if 'audio_file_name' in data:
        meeting.audio_file_name = data['audio_file_name']
    if 'audioFileName' in data:
        meeting.audio_file_name = data['audioFileName']
    if 'audio_url' in data:
        meeting.audio_url = data['audio_url']
    if 'audioUrl' in data:
        meeting.audio_url = data['audioUrl']
    if 'audio_duration_sec' in data:
        meeting.audio_duration_sec = data['audio_duration_sec']
    if 'audioDurationSec' in data:
        meeting.audio_duration_sec = data['audioDurationSec']
    if 'connectionStatus' in data:
        meeting.connection_status = data['connectionStatus']
    if 'endedAt' in data and data['endedAt']:
        meeting.ended_at = now_china()
    if 'error_code' in data or 'errorCode' in data:
        meeting.error_code = data.get('error_code') or data.get('errorCode')
    if 'error_message' in data or 'errorMessage' in data:
        meeting.error_message = data.get('error_message') or data.get('errorMessage')
    
    db.session.commit()
    return jsonify(_meeting_brief_dict(meeting))


@meetings_bp.route('/<meeting_id>/verify-password', methods=['POST'])
@jwt_required()
def verify_meeting_password(meeting_id):
    """验证加密会议的访问密码"""
    meeting = _query_meeting(meeting_id)

    if not meeting.is_encrypted or not meeting.password_hash:
        return jsonify({'ok': True, 'message': '该会议无需密码'})

    data = request.get_json() or {}
    password = (data.get('password') or '').strip()
    if not password:
        return jsonify({'ok': False, 'message': '请输入密码'}), 400

    if meeting.check_password(password):
        return jsonify({'ok': True, 'message': '密码正确'})
    return jsonify({'ok': False, 'message': '密码错误，请重试'}), 403


@meetings_bp.route('/<meeting_id>', methods=['DELETE'])
@jwt_required()
@_serialize_audio
def delete_meeting(meeting_id):
    """删除会议"""
    recover_stale_recordings()
    meeting = _query_meeting(meeting_id)
    if meeting.user_id is not None and meeting.user_id != int(get_jwt_identity()):
        abort(404)
    if (meeting.source_type == 'REALTIME' and not meeting.ended_at and not meeting.recording_digest
            and meeting.status in ('RECORDING', 'TRANSCRIBING')):
        return jsonify(error='本场会议仍在录音，请先保存录音'), 409
    pk = meeting.id
    # The FIFO addresses work by integer key. Deleting it during a job can
    # redirect the result to a new meeting when SQLite recycles that key.
    if pk in OPEN_STREAM_HANDLERS or offline_queue_busy(meeting_id=pk):
        return jsonify(error='本场会议仍在处理，请完成后再删除'), 409
    FolioOfflineRecord.query.filter_by(meeting_id=pk).update({
        FolioOfflineRecord.meeting_id: None, FolioOfflineRecord.status: STATUS_PENDING,
        FolioOfflineRecord.synced_at: None, FolioOfflineRecord.error_message: None,
    }, synchronize_session='fetch')
    db.session.delete(meeting)
    db.session.commit()
    finish_realtime_session(pk)
    return jsonify({'message': '删除成功'}), 200


@meetings_bp.route('/<meeting_id>/upload-audio', methods=['POST'])
@jwt_required()
@_serialize_audio
def upload_audio(meeting_id):
    """导入音频文件"""
    meeting = _owned_meeting(meeting_id)
    if meeting.source_type != 'UPLOAD' or meeting.status in ('TRANSCRIBING', 'QUEUED'):
        return jsonify(error='当前会议不能替换音频'), 409
    if meeting.cloud_app_id and meeting_has_audio_files(meeting):
        return jsonify(error='更换火山转写音频请新建会议并重新授权'), 409

    if 'file' not in request.files:
        return jsonify({'error': '缺少 file 字段'}), 400
    file = request.files['file']
    upload_filename = _resolve_upload_filename(file)
    if not upload_filename:
        return jsonify({'error': '文件名不能为空'}), 400

    original_name, safe_name, ext = _parse_upload_audio_filename(upload_filename)
    if ext not in ALLOWED_AUDIO_EXT:
        return jsonify({'error': '不支持的文件格式'}), 400

    try:
        duration = max(0, int(request.form.get('durationSec') or 0))
    except ValueError:
        return jsonify(error='录音时长格式错误'), 400
    file_bytes = file.read()
    if not file_bytes:
        return jsonify({'error': '上传文件不能为空'}), 400

    stored_name = f'{meeting.id}_{uuid4().hex}_{safe_name}'
    size_bytes = len(file_bytes)

    object_key = f'meetings/{meeting.id}/{stored_name}'
    target_path = None
    can_use_cos = (not meeting.cloud_app_id and upload_bytes is not None
                   and all(os.getenv(key) for key in COS_REQUIRED_ENV_KEYS))
    if can_use_cos:
        try:
            target_path = upload_bytes(file_bytes, object_key)
        except Exception:
            target_path = None
    if not target_path:
        target_path = _store_local_upload(file_bytes, object_key)

    audio = AudioFile(
        meeting_id=meeting.id,
        original_name=original_name,
        stored_name=stored_name,
        file_path=target_path,
        mime_type=file.mimetype,
        size_bytes=size_bytes,
        duration_sec=duration,
    )
    db.session.add(audio)

    meeting.audio_file_name = original_name
    meeting.audio_url = target_path
    meeting.audio_duration_sec = audio.duration_sec
    meeting.status = 'UPLOADED'

    db.session.commit()
    return jsonify({
        'message': '上传成功',
        'meeting': _meeting_brief_dict(meeting),
        'audioFile': audio.to_dict(),
    }), 201


def _schedule_saved_audio(meeting, *, retry=False, live_audio_matched=False):
    """Own the transition to post-processing exactly once per saved recording."""
    realtime = meeting.source_type == 'REALTIME'
    transcript_only = (meeting.task_type or '').upper() == 'TRANSCRIPT_ONLY'
    has_text = meeting.transcript_segments.first() is not None
    # An initial transcript is mandatory even when optional re-refinement is off.
    # The last WebSocket batch may still be pending when the upload arrives.
    # A partial draft cannot serve as the final transcript, even in transcript-only mode.
    unfinished_live = realtime and meeting.status in ('TRANSCRIBING', 'INTERRUPTED', 'FAILED')
    need_asr = (retry or unfinished_live or not meeting.live_transcription or not has_text
                or (_realtime_refine_enabled() and not transcript_only))
    if realtime and meeting.resume_offset_ms is not None:
        # Before a crash the last live utterance may have been only a draft.
        need_asr = True
    if meeting.cloud_realtime_consent:
        # A verified stream already supplied the final transcript. Local refine
        # preferences must never silently submit that audio a second time.
        need_asr = not (live_audio_matched and has_text)
        if need_asr and not file_authorized(meeting):
            meeting.ended_at = meeting.ended_at or now_china()
            meeting.recording_heartbeat = None
            meeting.status = 'FAILED'
            meeting.summary_status = 'IDLE'
            meeting.processing_progress = 0
            meeting.error_code = 'CLOUD_LIVE_INCOMPLETE'
            meeting.error_message = '火山实时稿未完整确认，已保留录音和已有文字。本场未启用整场补转。'
            db.session.commit()
            enqueue_playback_conversion(current_app._get_current_object(), meeting.id)
            return False, False, False
    plan = plan_meeting_finalize(
        meeting.source_type, True, retry_realtime_transcription=need_asr,
        transcript_only=transcript_only,
    )
    queued = plan.run_offline_processing and bool(
        realtime_session_conflict(exclude_meeting_id=meeting.id) or offline_queue_busy()
    )
    meeting.status = 'QUEUED' if queued else plan.status
    meeting.processing_progress = plan.processing_progress
    meeting.summary_status = plan.summary_status
    meeting.error_code = meeting.error_message = None
    meeting.started_at = meeting.started_at or now_china()
    if realtime:
        meeting.ended_at = meeting.ended_at or now_china()
        meeting.recording_heartbeat = None
    db.session.commit()
    if plan.run_offline_processing:
        enqueue_offline_processing(current_app._get_current_object(), meeting.id)
    else:
        enqueue_playback_conversion(current_app._get_current_object(), meeting.id)
        if plan.summary_status == 'GENERATING':
            enqueue_summary_generation(current_app._get_current_object(), meeting.id)
    return queued, plan.run_offline_processing, plan.summary_status == 'GENERATING'


@meetings_bp.route('/<meeting_id>/upload-realtime-audio', methods=['POST'])
@jwt_required()
@_serialize_audio
def upload_realtime_audio(meeting_id):
    """Persist audio first. Retries after a lost response must not enqueue again."""
    meeting = _owned_meeting(meeting_id)
    if meeting.source_type != 'REALTIME':
        return jsonify(error='仅实时会议支持此上传方式'), 400
    _check_recording_id(meeting, request.form)
    files = request.files.getlist('file')
    if not files:
        return jsonify(error='缺少录音文件'), 400
    if len(files) > 32:
        return jsonify(error='单场最多合并 32 段录音，请下载并保留每段录音'), 400
    multi = len(files) > 1
    names = [_parse_upload_audio_filename(f.filename if multi else _resolve_upload_filename(f)) for f in files]
    extensions = [item[2] for item in names]
    if any(ext not in ALLOWED_AUDIO_EXT for ext in extensions):
        return jsonify(error='不支持的文件格式'), 400
    original_name, safe_name, ext = names[0]
    mime_type = files[0].mimetype
    if multi:
        original_name = safe_name = f'meeting_{meeting.id}.webm'
        mime_type = 'audio/webm'
    try:
        duration = max(0, int(request.form.get('durationSec') or 0))
    except ValueError:
        return jsonify(error='录音时长格式错误'), 400

    try:
        digest, pcm_digest = recording_digests(files, folio_wav=bool(meeting.cloud_stream_digest and ext == 'wav'))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    if meeting.recording_digest:
        if meeting.recording_digest != digest:
            return jsonify(error='已保存另一份录音，请另存当前文件以免覆盖'), 409
        audio = meeting.audio_files.order_by(AudioFile.id.desc()).first()
        return jsonify(message='录音已保存', meeting=_meeting_brief_dict(meeting),
                       audioFile=audio.to_dict() if audio else None,
                       queued=meeting.status == 'QUEUED', duplicate=True), 200

    stored_name = f'realtime_{meeting.id}_{uuid4().hex}_{safe_name}'
    object_key = f'meetings/{meeting.id}/realtime/{stored_name}'
    root = current_app.config['UPLOAD_DIR']
    try:
        size, duration_ms = store_recording(files, extensions, Path(root) / object_key)
        if duration_ms is not None:
            duration = max(1, round(duration_ms / 1000))
    except ValueError as exc:
        return jsonify(error=str(exc)), 422
    except OSError:
        return jsonify(error='录音写入失败，请检查可用空间后重试'), 507

    audio = AudioFile(
        meeting_id=meeting.id, original_name=original_name, stored_name=stored_name,
        file_path='/uploads/' + object_key, mime_type=mime_type,
        size_bytes=size, duration_sec=duration,
    )
    db.session.add(audio)
    meeting.audio_file_name = original_name
    meeting.audio_url = audio.file_path
    meeting.audio_duration_sec = duration
    meeting.recording_digest = digest
    if multi and meeting.resume_offset_ms is None:
        # Even if a caller only saved the recovered parts, the last stream
        # cannot attest to previous MediaRecorder sessions.
        meeting.resume_offset_ms = 0
    # Normal offline jobs already convert after ASR. Avoid a long blocking
    # transcode here, especially on slow hardware and long meetings.
    _close_open_focus(meeting)
    matched = (not multi and meeting.resume_offset_ms is None and bool(meeting.cloud_stream_digest)
               and meeting.cloud_stream_digest in (digest, pcm_digest))
    queued, offline, summary = _schedule_saved_audio(meeting, live_audio_matched=matched)
    return jsonify(message='实时录音上传成功', meeting=_meeting_brief_dict(meeting),
                   audioFile=audio.to_dict(), queued=queued,
                   offlineTriggered=offline, summaryEnqueued=summary), 201


@meetings_bp.route('/<meeting_id>/audio-files', methods=['GET'])
@jwt_required()
def list_audio_files(meeting_id):
    """获取会议音频列表"""
    meeting = _query_meeting(meeting_id)
    rows = meeting.audio_files.order_by(AudioFile.created_at.desc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/start-processing', methods=['POST'])
@jwt_required()
@_serialize_audio
def start_processing(meeting_id):
    """开始解析"""
    meeting = _query_meeting(meeting_id)
    if (meeting.source_type or '').upper() == 'UPLOAD' and not meeting_has_audio_files(meeting):
        if mark_meeting_audio_incomplete(meeting):
            db.session.commit()
        return jsonify({
            'error': AUDIO_UPLOAD_INCOMPLETE_MESSAGE,
            'code': 'AUDIO_UPLOAD_INCOMPLETE',
            'meeting': _meeting_brief_dict(meeting),
        }), 400
    if not meeting.audio_file_name and meeting.source_type == 'UPLOAD':
        return jsonify({'error': '请先上传音频文件'}), 400
    if (meeting.status in ('TRANSCRIBING', 'QUEUED', 'RECORDING')
            or meeting.summary_status == 'GENERATING'
            or meeting.refine_status in ('PENDING', 'RUNNING')):
        return jsonify(message='解析任务已在进行中', meeting=_meeting_brief_dict(meeting),
                       queued=meeting.status == 'QUEUED')
    if not meeting_has_audio_files(meeting):
        return jsonify(error='请先保存本场录音'), 400
    if meeting.status == 'COMPLETED':
        # Summary-only failures must never resubmit a paid ASR job.
        if meeting.summary_status == 'FAILED' and meeting.transcript_segments.first():
            _check_retry_ready(meeting, 'summary')
            meeting.summary_status = 'GENERATING'
            meeting.error_code = meeting.error_message = None
            db.session.commit()
            enqueue_summary_generation(current_app._get_current_object(), meeting.id)
            return jsonify(message='正在重新生成纪要', meeting=_meeting_brief_dict(meeting), queued=False)
        return jsonify(message='会议已处理', meeting=_meeting_brief_dict(meeting), queued=False)
    if not file_authorized(meeting):
        return jsonify(error='本场未授权整场补转，录音已保留', code='CLOUD_LIVE_INCOMPLETE'), 409
    _check_retry_ready(meeting, 'offline')
    queued_for_resource, _, _ = _schedule_saved_audio(meeting, retry=True)
    return jsonify({
        'message': '已加入队列，等待前序会议结束后自动处理' if queued_for_resource else '已开始解析',
        'queued': queued_for_resource,
        'meeting': _meeting_brief_dict(meeting),
    })


@meetings_bp.route('/<meeting_id>/connection-status', methods=['GET'])
@jwt_required()
def get_connection_status(meeting_id):
    """获取会议连接状态"""
    meeting = _query_meeting(meeting_id)
    return jsonify({
        'meetingId': meeting.to_dict()['id'],
        'connectionStatus': meeting.connection_status,
        'status': meeting.status,
    })


@meetings_bp.route('/<meeting_id>/processing-status', methods=['GET'])
@jwt_required()
def get_processing_status(meeting_id):
    """获取解析/总结状态"""
    meeting = _query_meeting(meeting_id)
    return jsonify({
        'meetingId': meeting.to_dict()['id'],
        'status': meeting.status,
        'processingProgress': int(meeting.processing_progress or 0),
        'summaryStatus': meeting.summary_status or 'IDLE',
        'refineStatus': meeting.refine_status or 'IDLE',
        'errorCode': meeting.error_code,
        'errorMessage': meeting.error_message,
    })


@meetings_bp.route('/<meeting_id>/resume', methods=['POST'])
@jwt_required()
@_serialize_audio
def resume_meeting(meeting_id):
    """Resume the owner's capture, never a saved recording or an offline job.

    Extends olume-meet@b53e100 /resume. Only a real socket may claim the
    realtime slot. An interrupted request cannot leave a phantom ASR job.
    """
    payload = request.get_json(silent=True)
    if payload is None:
        payload = {}
    elapsed = payload.get('elapsedMs', 0) if isinstance(payload, dict) else None
    if type(elapsed) is not int or not 0 <= elapsed <= 12 * 3600 * 1000:
        return jsonify(error='请检查已恢复的录音时长'), 400
    with CAPTURE_LOCK:
        meeting = _owned_meeting(meeting_id)
        _check_recording_id(meeting, payload)
        if (meeting.source_type != 'REALTIME' or meeting.ended_at or meeting.recording_digest
                or meeting.cloud_stream_digest or meeting_has_audio_files(meeting)
                or meeting.status not in ('CREATED', 'INTERRUPTED', 'PAUSED', 'FAILED', 'TRANSCRIBING', 'RECORDING')):
            return jsonify(error='本场会议不能续录，请保存已有录音或查看会议详情'), 409
        conflict = recording_conflict(meeting.id) or realtime_session_conflict(exclude_meeting_id=meeting.id)
        if conflict:
            return jsonify(error=conflict['message'], **conflict), 409
        if (meeting.id in OPEN_STREAM_HANDLERS or has_active_realtime_session()
                or (not elapsed and meeting.status == 'RECORDING' and recording_conflict())):
            return jsonify(error='原录音连接仍在使用，请回到原页面或稍后重试', code='CAPTURE_ACTIVE'), 409

        # Exclude the wall time spent outside the browser. Never let resumed
        # timestamps jump behind the last committed utterance.
        latest = db.session.query(db.func.max(TranscriptSegment.end_ms)).filter_by(meeting_id=meeting.id).scalar()
        offset = max(elapsed, int(latest or 0), int(meeting.resume_offset_ms or 0))
        _close_open_focus(meeting, offset_ms=offset)
        meeting.resume_offset_ms = offset
        meeting.connection_status = 'CONNECTED'
        meeting.error_code = meeting.error_message = None
        if meeting.live_transcription:
            meeting.status = 'PAUSED'
            meeting.recording_heartbeat = None
        else:
            meeting.status = 'RECORDING'
            meeting.realtime_transcription = False
            meeting.recording_heartbeat = now_china()
        db.session.commit()
        return jsonify(message='会议已恢复', meeting=_meeting_brief_dict(meeting))


def _close_open_focus(meeting, *, offset_ms=None):
    active_focus = meeting.focus_segments.filter(FocusSegment.end_offset_ms.is_(None)).first()
    if active_focus:
        elapsed_ms = (int(meeting.audio_duration_sec or 0) * 1000 or _meeting_elapsed_ms(meeting)
                      if offset_ms is None else offset_ms)
        raw_start_ms = int(active_focus.raw_start_offset_ms if active_focus.raw_start_offset_ms is not None else active_focus.start_offset_ms or 0)
        active_focus.raw_end_offset_ms = max(elapsed_ms, raw_start_ms)
        active_focus.end_offset_ms = active_focus.raw_end_offset_ms
        active_focus.end_reason = active_focus.end_reason or ('interrupted' if offset_ms is not None else 'meetingEnded')
        active_focus.boundary_status = 'pending_full_audio'
        active_focus.ended_at = active_focus.ended_at or now_china()
        update_meeting_transcript_highlights(meeting.id)



@meetings_bp.route('/<meeting_id>/end', methods=['POST'])
@jwt_required()
@_serialize_audio
def end_meeting(meeting_id):
    meeting = _owned_meeting(meeting_id)
    _check_recording_id(meeting)
    if meeting.source_type == 'REALTIME':
        # The upload endpoint owns state and enqueue. Late /end and WS cleanup
        # must not mask an ASR error or launch a summary before the transcript.
        if not meeting.recording_digest and not meeting_has_audio_files(meeting):
            meeting.status = 'PAUSED'
            meeting.recording_heartbeat = None
            meeting.error_code = 'AUDIO_UPLOAD_INCOMPLETE'
            meeting.error_message = '录音尚未保存，请补传录音后再结束'
            db.session.commit()
            return jsonify(error=meeting.error_message, code=meeting.error_code,
                           meeting=_meeting_brief_dict(meeting)), 409
        _close_open_focus(meeting)
        meeting.ended_at = meeting.ended_at or now_china()
        db.session.commit()
    elif meeting.status == 'UPLOADED' and meeting_has_audio_files(meeting):
        meeting.ended_at = now_china()
        _schedule_saved_audio(meeting)
    elif not meeting_has_audio_files(meeting):
        return jsonify(error='请先上传录音'), 400
    return jsonify(message='会议已结束', queued=meeting.status == 'QUEUED',
                   meeting=_meeting_brief_dict(meeting))


@meetings_bp.route('/<meeting_id>/generate-summary', methods=['POST'])
@jwt_required()
@_serialize_audio
def generate_summary(meeting_id):
    """手动触发总结生成"""
    user_id = int(get_jwt_identity())
    meeting = _query_meeting(meeting_id)
    if (meeting.status in ('QUEUED', 'TRANSCRIBING', 'RECORDING') or
            meeting.refine_status in ('PENDING', 'RUNNING') or not meeting.transcript_segments.first()):
        return jsonify(error='请等待转写完成后再生成纪要'), 409
    if meeting.summary_status == 'GENERATING':
        return jsonify(message='纪要正在生成', meeting=_meeting_brief_dict(meeting))
    _check_retry_ready(meeting, 'summary')
    data = request.get_json(silent=True) or {}
    raw_template_id = data.get('summary_template_id') or data.get('summaryTemplateId')
    if raw_template_id:
        summary_template = _resolve_user_summary_template(raw_template_id, user_id)
        if not summary_template:
            return jsonify({'error': '总结模板不存在或已停用'}), 400
        meeting.summary_template_id = summary_template.id
    meeting.summary_status = 'GENERATING'
    db.session.commit()
    enqueue_summary_generation(current_app._get_current_object(), meeting.id)
    return jsonify({'message': '已触发总结生成', 'meeting': _meeting_brief_dict(meeting)})


@meetings_bp.route('/<meeting_id>/refine', methods=['POST'])
@jwt_required()
@_serialize_audio
def refine_realtime_meeting(meeting_id):
    """手动触发"实时会议离线整段修正"。

    用途：当上传音频后的自动 refine 失败、或用户更换了声纹库希望重新匹配时，
    可以从前端再次触发本接口。会议必须是 REALTIME 来源，并且已存在录音文件。
    """
    meeting = _query_meeting(meeting_id)

    if str(meeting.source_type or '').upper() != 'REALTIME':
        return jsonify({'error': '仅实时会议支持离线修正'}), 400

    if (meeting.status in ('QUEUED', 'TRANSCRIBING', 'RECORDING') or meeting.summary_status == 'GENERATING'
            or (meeting.refine_status or 'IDLE') in ('PENDING', 'RUNNING')):
        return jsonify({
            'error': '已有正在进行的修正任务',
            'refineStatus': meeting.refine_status,
        }), 409

    if not file_authorized(meeting):
        if meeting.status == 'COMPLETED':
            return jsonify(error='本场已完成转写，实时会议的补转授权不含再次转写'), 409
        return jsonify(error='本场未授权整场补转，录音已保留', code='CLOUD_LIVE_INCOMPLETE'), 409
    _check_retry_ready(meeting, 'refine')
    if meeting.recording_id and not meeting_has_audio_files(meeting):
        return jsonify({'error': '会议尚未上传录音，无法修正'}), 400
    audio_path = resolve_meeting_audio_path(meeting)
    if not audio_path and not (meeting.audio_url or meeting.audio_file_name):
        return jsonify({'error': '会议尚未上传录音，无法修正'}), 400

    if meeting.recognition_engine == 'volcengine' and meeting.status == 'COMPLETED' and meeting.refine_status != 'FAILED':
        meeting.cloud_request_id = None  # explicit new recognition, not a transport retry
    meeting.refine_status = 'PENDING'
    meeting.error_code = None
    meeting.error_message = None
    db.session.commit()

    enqueue_realtime_refine(current_app._get_current_object(), meeting.id)
    return jsonify({
        'message': '已触发实时会议离线修正',
        'meeting': _meeting_brief_dict(meeting),
    })

def _load_meeting_summary_payload(meeting) -> dict:
    """读取该会议的『all』总结并转换成 QA 需要的字段。"""
    row = meeting.summaries.filter_by(mode='all').first()
    if not row:
        return {}
    try:
        conclusions = json.loads(row.conclusions) if row.conclusions else []
    except Exception:
        conclusions = []
    try:
        decisions = json.loads(row.decisions) if row.decisions else []
    except Exception:
        decisions = []
    try:
        todos = json.loads(row.todos) if row.todos else []
    except Exception:
        todos = []
    try:
        metadata = json.loads(row.metadata_json) if getattr(row, 'metadata_json', None) else {}
    except Exception:
        metadata = {}
    return {
        'topic': row.topic or '',
        'conclusions': conclusions,
        'decisions': decisions,
        'todos': todos,
        'metadata': metadata,
    }


@meetings_bp.route('/<meeting_id>/qa', methods=['POST'])
@jwt_required()
def meeting_qa(meeting_id):
    """会议问答：根据转录内容用 AI 回答用户问题。

    Payload
    -------
    ``{"question": "...", "history": [{"role": "user", "text": "..."}]}``

    ``history`` 为可选；后端会做白名单清洗、限制条数与字符数后透传给
    summary_server，让模型理解“他/那个/第二个”这类追问指代。
    """
    meeting = _query_meeting(meeting_id)
    data = request.get_json() or {}
    question = (data.get('question') or '').strip()
    if not question:
        return jsonify({'error': 'question 不能为空'}), 400

    history = sanitize_qa_history(data.get('history'))

    rows = meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()
    transcripts = [
        {
            'content': r.content,
            'speaker': r.speaker or '',
            'speaker_id': r.speaker_id or '',
            'start_ms': int(r.start_ms or r.offset_ms or 0),
            'end_ms': int(r.end_ms or r.offset_ms or 0),
            'is_highlight': bool(r.is_highlight),
        }
        for r in rows
    ]

    summary_payload = _load_meeting_summary_payload(meeting)

    summary_endpoint = (os.getenv('SUMMARY_HTTP_ENDPOINT') or 'http://127.0.0.1:8001/summary').strip()
    qa_url = summary_endpoint.rsplit('/', 1)[0] + '/qa'

    import urllib.request
    import urllib.error
    payload = json.dumps({
        'question': question,
        'history': history,
        'summary': summary_payload,
        'transcripts': transcripts,
    }).encode('utf-8')
    req = urllib.request.Request(qa_url, data=payload, headers={'Content-Type': 'application/json'}, method='POST')
    timeout_sec = int(os.getenv('SUMMARY_HTTP_TIMEOUT_SEC') or '600')
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            result = json.loads(resp.read().decode('utf-8'))
        return jsonify({
            'answer': result.get('answer', ''),
            'provider': result.get('provider', 'unknown'),
            'stats': result.get('stats') or {},
        })
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', errors='replace') if e.fp else str(e)
        return jsonify({'error': f'AI 服务错误: {detail[:200]}'}), 503
    except Exception as e:
        return jsonify({'error': f'请求 AI 服务失败: {str(e)[:200]}'}), 503


@meetings_bp.route('/<meeting_id>/transcripts', methods=['GET'])
@jwt_required()
def list_transcripts(meeting_id):
    """获取转录列表"""
    meeting = _query_meeting(meeting_id)
    rows = meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc(), TranscriptSegment.id.asc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/transcripts', methods=['POST'])
@jwt_required()
def add_transcript(meeting_id):
    """新增转录片段"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json()
    if not data or not data.get('content'):
        return jsonify({'error': 'content 不能为空'}), 400

    item = TranscriptSegment(
        meeting_id=meeting.id,
        speaker=data.get('speaker'),
        speaker_id=data.get('speakerId'),
        role=data.get('role'),
        content=data['content'],
        timestamp_label=data.get('timestamp'),
        offset_ms=int(data.get('offsetMs') or 0),
        start_ms=int(data.get('startMs') or data.get('offsetMs') or 0),
        end_ms=int(data.get('endMs') or (int(data.get('startMs') or data.get('offsetMs') or 0) + 5000)),
        is_highlight=bool(data.get('isHighlight', False)),
    )
    db.session.add(item)
    meeting.transcript_count = (meeting.transcript_count or 0) + 1
    if meeting.status in ('CREATED', 'UPLOADED'):
        meeting.status = 'TRANSCRIBING'

    # Refresh lightweight keyword snapshot for realtime page.
    rows = meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()
    content_list = [seg.content for seg in rows[-30:]] + [item.content]
    meeting.keywords.delete()
    for kw in build_keywords(content_list, limit=8):
        db.session.add(
            MeetingKeyword(
                meeting_id=meeting.id,
                keyword=kw['keyword'],
                weight=kw['weight'],
                is_focus=kw['is_focus'],
            )
        )
    db.session.commit()
    return jsonify(item.to_dict()), 201


@meetings_bp.route('/<meeting_id>/transcripts/<transcript_id>', methods=['PATCH'])
@jwt_required()
def update_transcript(meeting_id, transcript_id):
    """更新转录片段（支持发言人编辑）"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json() or {}

    try:
        pk = _normalize_transcript_pk(transcript_id)
    except Exception:
        return jsonify({'error': 'transcript_id 非法'}), 400

    row = meeting.transcript_segments.filter_by(id=pk).first()
    if not row:
        return jsonify({'error': '转录片段不存在'}), 404

    if 'speaker' in data:
        row.speaker = data.get('speaker')
    if 'speakerId' in data:
        row.speaker_id = data.get('speakerId')
    if 'role' in data:
        row.role = data.get('role')
    if 'timestamp' in data:
        row.timestamp_label = data.get('timestamp')
    if 'content' in data and str(data.get('content') or '').strip():
        row.content = str(data.get('content')).strip()
    if 'startMs' in data:
        row.start_ms = int(data.get('startMs') or 0)
    if 'endMs' in data:
        row.end_ms = int(data.get('endMs') or 0)
    if 'offsetMs' in data:
        row.offset_ms = int(data.get('offsetMs') or 0)
    if 'isHighlight' in data:
        row.is_highlight = bool(data.get('isHighlight'))

    if row.end_ms and row.start_ms and row.end_ms < row.start_ms:
        row.end_ms = row.start_ms
    if row.start_ms is not None and row.offset_ms is not None:
        row.offset_ms = row.start_ms

    rows = meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()
    content_list = [seg.content for seg in rows[-30:]]
    meeting.keywords.delete()
    for kw in build_keywords(content_list, limit=8):
        db.session.add(
            MeetingKeyword(
                meeting_id=meeting.id,
                keyword=kw['keyword'],
                weight=kw['weight'],
                is_focus=kw['is_focus'],
            )
        )

    db.session.commit()
    return jsonify(row.to_dict())


@meetings_bp.route('/<meeting_id>/focus-segments', methods=['GET'])
@jwt_required()
def list_focus_segments(meeting_id):
    """获取重点段列表"""
    meeting = _query_meeting(meeting_id)
    rows = meeting.focus_segments.order_by(FocusSegment.start_offset_ms.asc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/focus-segments', methods=['POST'])
@jwt_required()
def create_focus_segment(meeting_id):
    """创建重点段"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体不能为空'}), 400

    active = meeting.focus_segments.filter(FocusSegment.end_offset_ms.is_(None)).first()
    if active:
        return jsonify({'error': '已有进行中的重点段'}), 409

    segment_code = data.get('segmentId') or f'seg_{meeting.id}_{int(time.time() * 1000)}'
    start_offset_ms = int(data.get('startOffsetMs') or 0)
    row = FocusSegment(
        meeting_id=meeting.id,
        segment_code=segment_code,
        start_offset_ms=start_offset_ms,
        end_offset_ms=None,
        raw_start_offset_ms=start_offset_ms,
        raw_end_offset_ms=None,
        start_clock_hm=data.get('startClockHm'),
        boundary_status='raw',
        created_by=data.get('createdBy') or '管理员',
    )
    db.session.add(row)
    meeting.focus_segment_count = (meeting.focus_segment_count or 0) + 1
    db.session.commit()
    return jsonify(row.to_dict()), 201


@meetings_bp.route('/<meeting_id>/focus-segments/<segment_id>', methods=['PATCH'])
@jwt_required()
def end_focus_segment(meeting_id, segment_id):
    """结束重点段"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json() or {}

    row = meeting.focus_segments.filter_by(segment_code=segment_id).first()
    if not row:
        return jsonify({'error': '重点段不存在'}), 404
    if row.raw_end_offset_ms is not None:
        return jsonify(row.to_dict())

    raw_start_ms = int(row.raw_start_offset_ms if row.raw_start_offset_ms is not None else row.start_offset_ms or 0)
    end_offset_ms = int(data.get('endOffsetMs') or raw_start_ms)
    row.raw_end_offset_ms = max(end_offset_ms, raw_start_ms)
    row.end_offset_ms = row.raw_end_offset_ms
    row.end_reason = data.get('endReason') or 'manual'
    row.boundary_status = 'pending_full_audio'
    row.ended_at = now_china()
    update_meeting_transcript_highlights(meeting.id)
    db.session.commit()
    return jsonify(row.to_dict())


@meetings_bp.route('/<meeting_id>/keywords', methods=['GET'])
@jwt_required()
def list_keywords(meeting_id):
    """关键词列表"""
    meeting = _query_meeting(meeting_id)
    rows = meeting.keywords.order_by(MeetingKeyword.weight.desc(), MeetingKeyword.id.desc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/keywords', methods=['POST'])
@jwt_required()
def upsert_keywords(meeting_id):
    """批量写入关键词"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json()
    if not data or not isinstance(data.get('keywords'), list):
        return jsonify({'error': 'keywords 必须是数组'}), 400

    meeting.keywords.delete()
    for item in data['keywords']:
        kw = (item.get('keyword') or '').strip()
        if not kw:
            continue
        row = MeetingKeyword(
            meeting_id=meeting.id,
            keyword=kw,
            weight=float(item.get('weight') or 0),
            is_focus=bool(item.get('isFocus', False)),
        )
        db.session.add(row)
    db.session.commit()
    rows = meeting.keywords.order_by(MeetingKeyword.weight.desc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/summary', methods=['GET'])
@jwt_required()
def get_summary(meeting_id):
    """获取会议总结"""
    meeting = _query_meeting(meeting_id)
    mode = (request.args.get('mode') or 'all').strip().lower()
    if mode not in ('all', 'focus'):
        return jsonify({'error': 'mode 仅支持 all/focus'}), 400

    row = meeting.summaries.filter_by(mode=mode).first()
    if not row:
        return jsonify({
            'meetingId': meeting.to_dict()['id'],
            'summaryTemplateId': f'st_{meeting.summary_template_id}' if meeting.summary_template_id else None,
            'mode': mode,
            'topic': '',
            'conclusions': [],
            'decisions': [],
            'todos': [],
            'summaryStatus': meeting.summary_status or 'IDLE',
        })

    return jsonify({
        'meetingId': meeting.to_dict()['id'],
        'summaryTemplateId': f'st_{row.summary_template_id}' if row.summary_template_id else (f'st_{meeting.summary_template_id}' if meeting.summary_template_id else None),
        'mode': row.mode,
        'topic': row.topic or '',
        'conclusions': json.loads(row.conclusions) if row.conclusions else [],
        'decisions': json.loads(row.decisions) if row.decisions else [],
        'todos': json.loads(row.todos) if row.todos else [],
        'metadata': json.loads(row.metadata_json) if getattr(row, 'metadata_json', None) else {},
        'summaryStatus': meeting.summary_status or 'IDLE',
        'updatedAt': row.updated_at.isoformat() if row.updated_at else None,
    })


@meetings_bp.route('/<meeting_id>/summary', methods=['PUT'])
@jwt_required()
def upsert_summary(meeting_id):
    """更新会议总结"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json() or {}

    mode = (data.get('mode') or 'all').strip().lower()
    if mode not in ('all', 'focus'):
        return jsonify({'error': 'mode 仅支持 all/focus'}), 400

    row = meeting.summaries.filter_by(mode=mode).first()
    if not row:
        row = MeetingSummary(meeting_id=meeting.id, mode=mode)
        db.session.add(row)

    if 'topic' in data:
        row.topic = data.get('topic') or ''
    row.summary_template_id = meeting.summary_template_id
    row.conclusions = json.dumps(data.get('conclusions') or [], ensure_ascii=False)
    row.decisions = json.dumps(data.get('decisions') or [], ensure_ascii=False)
    row.todos = json.dumps(data.get('todos') or [], ensure_ascii=False)
    if hasattr(row, 'metadata_json'):
        row.metadata_json = json.dumps(data.get('metadata') or {}, ensure_ascii=False)
    meeting.summary_status = 'COMPLETED'

    db.session.commit()
    return jsonify({
        'meetingId': meeting.to_dict()['id'],
        'summaryTemplateId': f'st_{row.summary_template_id}' if row.summary_template_id else None,
        'mode': row.mode,
        'topic': row.topic or '',
        'conclusions': json.loads(row.conclusions) if row.conclusions else [],
        'decisions': json.loads(row.decisions) if row.decisions else [],
        'todos': json.loads(row.todos) if row.todos else [],
        'summaryStatus': meeting.summary_status or 'COMPLETED',
        'updatedAt': row.updated_at.isoformat() if row.updated_at else None,
    })


def _summary_word_mode_from_request() -> str:
    data = request.get_json(silent=True) or {}
    mode = (data.get('mode') or request.args.get('mode') or request.form.get('mode') or 'all').strip().lower()
    if mode not in ('all', 'focus'):
        raise SummaryWordStorageError('mode 仅支持 all/focus')
    return mode


def _send_saved_summary_word(meeting, mode: str, *, as_attachment: bool):
    upload_root = current_app.config.get('UPLOAD_DIR')
    latest = find_latest_summary_word(upload_root, meeting.id, mode)
    if not latest:
        return None
    response = send_file(
        latest.path,
        as_attachment=as_attachment,
        download_name=latest.filename,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )
    response.headers['X-Saved-At'] = latest.saved_at.isoformat()
    return response


@meetings_bp.route('/<meeting_id>/summary/saved-word', methods=['GET'])
@jwt_required()
def get_saved_summary_word(meeting_id):
    """返回会议已保存的最新 Word 纪要（纯文件系统，不写数据库）。"""
    meeting = _query_meeting(meeting_id)
    try:
        mode = _summary_word_mode_from_request()
    except SummaryWordStorageError as exc:
        return jsonify({'error': str(exc)}), 400

    response = _send_saved_summary_word(meeting, mode, as_attachment=False)
    if response is None:
        return jsonify({'error': '尚未保存 Word 纪要'}), 404
    return response


@meetings_bp.route('/<meeting_id>/summary/saved-word', methods=['POST'])
@jwt_required()
def save_saved_summary_word(meeting_id):
    """保存编辑后的 Word 纪要到 uploads 目录（带时间戳文件名，不写数据库）。"""
    meeting = _query_meeting(meeting_id)
    try:
        mode = _summary_word_mode_from_request()
    except SummaryWordStorageError as exc:
        return jsonify({'error': str(exc)}), 400

    upload = request.files.get('file')
    if not upload or not upload.filename:
        return jsonify({'error': '请上传 Word 文件'}), 400
    if not upload.filename.lower().endswith('.docx'):
        return jsonify({'error': '当前仅支持 .docx 文件'}), 400

    try:
        saved = save_summary_word(
            current_app.config.get('UPLOAD_DIR'),
            meeting.id,
            mode,
            meeting.title,
            upload.read(),
        )
    except SummaryWordStorageError as exc:
        return jsonify({'error': str(exc)}), 400

    return jsonify({
        'ok': True,
        'filename': saved.filename,
        'savedAt': saved.saved_at.isoformat(),
        'mode': mode,
    })


@meetings_bp.route('/<meeting_id>/summary/export-template-word', methods=['POST'])
@jwt_required()
def export_template_word(meeting_id):
    """按会议绑定的 Word 模板导出会议纪要"""
    meeting = _query_meeting(meeting_id)
    try:
        mode = _summary_word_mode_from_request()
    except SummaryWordStorageError as exc:
        return jsonify({'error': str(exc)}), 400

    force_generate = (request.args.get('force_generate') or '').strip().lower() in {'1', 'true', 'yes', 'on'}
    if not force_generate:
        saved_response = _send_saved_summary_word(meeting, mode, as_attachment=True)
        if saved_response is not None:
            return saved_response

    summary = meeting.summaries.filter_by(mode=mode).first()
    template = select_export_summary_template(
        meeting,
        summary,
        _fallback_word_summary_templates(),
    )
    if not template:
        return jsonify({'error': '会议未绑定可用的总结模板'}), 404
    if meeting.summary_template_id != template.id:
        meeting.summary_template_id = template.id
        if summary is not None:
            summary.summary_template_id = template.id
        db.session.commit()

    transcripts = meeting.transcript_segments.order_by(TranscriptSegment.offset_ms.asc()).all()
    try:
        template_path = resolve_template_file_path(current_app.config.get('UPLOAD_DIR'), template)
        if is_grouped_template(template_path):
            if force_generate and summary:
                context = build_grouped_summary_context(meeting, summary, transcripts, template)
            else:
                transcript_rows = [
                    {
                        'content': item.content,
                        'id': item.id,
                        'speaker': item.speaker,
                        'speaker_id': item.speaker_id,
                        'offset_ms': item.offset_ms,
                        'start_ms': item.start_ms,
                        'end_ms': item.end_ms,
                    }
                    for item in transcripts
                ]
                if not any(str(row.get('content') or '').strip() for row in transcript_rows):
                    return jsonify({'error': '会议暂无转录内容，无法生成分组纪要'}), 400
                template_meta = {'name': template.name, 'prompt': template.prompt or ''}
                grouped = call_grouped_summary(meeting.title or '会议纪要', transcript_rows, template_meta)
                context = build_grouped_context(meeting, grouped, transcripts, template)
            output = render_grouped_template_docx(template_path, context, template)
            # 分组纪要生成成本高（每次都要调模型，转录长还会 map-reduce 多次调用），
            # 生成成功后落盘缓存，下次打开 getSavedWord 直接命中，避免重复生成。
            try:
                generated_bytes = output.getvalue()
                save_summary_word(
                    current_app.config.get('UPLOAD_DIR'),
                    meeting.id,
                    mode,
                    meeting.title,
                    generated_bytes,
                )
                output = BytesIO(generated_bytes)
                output.seek(0)
            except Exception as cache_exc:  # 缓存失败不影响本次导出
                current_app.logger.warning('分组纪要缓存失败（不影响导出）: %s', cache_exc)
                output.seek(0)
        else:
            if not summary:
                return jsonify({'error': '会议总结尚未生成'}), 400
            context = build_template_context(meeting, summary, transcripts, template)
            output = render_summary_template_docx(template_path, context, template)
    except SummaryTemplateRenderError as exc:
        return jsonify({'error': str(exc)}), 400
    except Exception as exc:
        current_app.logger.exception('会议纪要模板导出失败: %s', exc)
        return jsonify({'error': f'会议纪要导出失败：{exc}'}), 502

    filename = f"{secure_filename(meeting.title or '会议纪要')}_会议纪要.docx"
    return send_file(
        output,
        as_attachment=True,
        download_name=filename,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    )


@meetings_bp.route('/model-health', methods=['GET'])
@jwt_required()
def model_health():
    """模型健康检查"""
    return jsonify(get_model_health(engine=request.args.get("recognitionEngine", "local")))


@meetings_bp.route('/voiceprint/settings', methods=['GET'])
@jwt_required()
def get_voiceprint_settings():
    """获取声纹设置"""
    user_id = int(get_jwt_identity())
    row = VoiceprintSetting.query.filter_by(user_id=user_id).first()
    if not row:
        row = VoiceprintSetting(user_id=user_id, auto_label_enabled=True, sync_labels_enabled=True, sample_count=SpeakerProfile.query.filter_by(user_id=user_id).count())
        db.session.add(row)
        db.session.commit()
    return jsonify(row.to_dict())


@meetings_bp.route('/voiceprint/settings', methods=['PUT'])
@jwt_required()
def update_voiceprint_settings():
    """更新声纹设置"""
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    row = VoiceprintSetting.query.filter_by(user_id=user_id).first()
    if not row:
        row = VoiceprintSetting(user_id=user_id)
        db.session.add(row)

    if 'autoLabelEnabled' in data:
        row.auto_label_enabled = bool(data.get('autoLabelEnabled'))
    if 'syncLabelsEnabled' in data:
        row.sync_labels_enabled = bool(data.get('syncLabelsEnabled'))
    if 'sampleCount' in data:
        row.sample_count = max(0, int(data.get('sampleCount') or 0))
    if data.get('refreshSampleAt'):
        row.last_sample_at = now_china()

    db.session.commit()
    return jsonify(row.to_dict())


@meetings_bp.route('/speakers', methods=['GET'])
@jwt_required()
def list_speakers():
    """获取当前用户已注册的说话人列表"""
    user_id = int(get_jwt_identity())
    profiles = SpeakerProfile.query.filter_by(user_id=user_id).order_by(SpeakerProfile.created_at.desc()).all()
    return jsonify([p.to_dict() for p in profiles])


_VOICEPRINT_MIN_AUDIO_BYTES = 4096
_VOICEPRINT_MIN_DURATION_MS = 3000
_VOICEPRINT_MAX_NAME_LEN = 64


@meetings_bp.route('/speakers/register', methods=['POST'])
@jwt_required()
def register_speaker():
    """注册说话人：上传音频样本，提取 embedding 存入 SpeakerProfile"""
    import base64
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    name = (data.get('name') or '').strip()
    audio_b64 = data.get('audio_base64') or ''
    audio_format = (data.get('format') or '').strip().lower()

    if not name:
        return jsonify({'error': '请提供说话人名称'}), 400
    if len(name) > _VOICEPRINT_MAX_NAME_LEN:
        return jsonify({'error': f'说话人名称过长（最多 {_VOICEPRINT_MAX_NAME_LEN} 个字符）'}), 400
    if not audio_b64:
        return jsonify({'error': '请提供音频样本 (audio_base64)'}), 400

    try:
        engine = requested_engine(data)
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    scope = (SpeakerProfile.cloud_speak_id.is_not(None) if engine == 'volcengine'
             else SpeakerProfile.cloud_speak_id.is_(None))
    duplicate = SpeakerProfile.query.filter_by(user_id=user_id, name=name).filter(scope).first()
    if duplicate is not None:
        return jsonify({'error': f'声纹「{name}」已存在，请改名或先删除旧档案'}), 422

    try:
        audio_bytes = base64.b64decode(audio_b64)
    except Exception:
        return jsonify({'error': '音频 base64 解码失败'}), 400
    if len(audio_bytes) < _VOICEPRINT_MIN_AUDIO_BYTES:
        return jsonify({'error': '音频样本过小，请录制至少 3 秒清晰语音'}), 422

    if engine == 'volcengine':
        # Only the alias leaves this server. Never reuse a local embedding,
        # upload the local display name or implicitly export a past sample.
        alias = 'vp_' + uuid4().hex
        if len(audio_bytes) > 10 * 1024 * 1024:
            return jsonify(error='声纹样本过大，请录制 5 至 30 秒清晰语音'), 422
        try:
            speak_id = volcengine.register_sample(audio_bytes, alias)
        except volcengine.VolcError as exc:
            return jsonify(error=str(exc)), 502 if exc.retryable else 422
        profile = SpeakerProfile(user_id=user_id, name=name, cloud_speak_id=speak_id,
                                 cloud_app_id=volcengine.app_id(), cloud_alias=alias)
        db.session.add(profile)
        try:
            _update_sample_stats(user_id)
            db.session.commit()
        except Exception:
            db.session.rollback()
            try:
                volcengine.remove_sample(speak_id)
            except volcengine.VolcError:
                _logger.error("声纹本地保存失败，需在火山控制台清理未关联样本 %s", alias)
            raise
        return jsonify(profile.to_dict()), 201

    # 时长粗校验：尽量提前给用户更明确的反馈；失败时静默退回 embedding 提取兜底。
    try:
        from services.realtime_asr import convert_full_and_trim, wav_duration_ms
        wav_bytes, _ = convert_full_and_trim(audio_bytes, audio_format=audio_format or None)
        if wav_bytes:
            duration_ms = wav_duration_ms(wav_bytes)
            if 0 < duration_ms < _VOICEPRINT_MIN_DURATION_MS:
                return jsonify({
                    'error': f'音频时长 {duration_ms / 1000:.1f}s 过短，建议至少 {_VOICEPRINT_MIN_DURATION_MS // 1000} 秒',
                }), 422
    except Exception as exc:
        _logger.warning('register_speaker 音频时长检测失败: %s', exc)

    from services.realtime_speaker import extract_speaker_embedding
    try:
        embedding = extract_speaker_embedding(audio_bytes)
    except Exception as e:
        _logger.warning("声纹提取失败: %s", e)
        return jsonify({'error': f'声纹提取失败: {e}'}), 500

    if not embedding:
        return jsonify({'error': '未能从音频中提取声纹，请确保音频包含清晰语音'}), 422

    profile = SpeakerProfile(user_id=user_id, name=name)
    profile.embedding = embedding
    db.session.add(profile)
    db.session.flush()

    # 样本文件落盘：默认开启，可通过 VOICEPRINT_SAMPLES_PERSIST=0 关闭。
    persist_samples = (os.getenv('VOICEPRINT_SAMPLES_PERSIST', '1') or '1').strip().lower() not in {'0', 'false', 'no'}
    if persist_samples:
        try:
            upload_root = current_app.config.get('UPLOAD_DIR')
            if upload_root:
                ext = audio_format if audio_format in ALLOWED_AUDIO_EXT else 'wav'
                object_key = f'voiceprints/{user_id}/{profile.id}.{ext}'
                full_path = os.path.join(upload_root, object_key)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, 'wb') as f:
                    f.write(audio_bytes)
                profile.sample_audio_path = f'/uploads/{object_key}'
        except Exception as exc:
            _logger.warning('register_speaker 样本落盘失败: %s', exc)

    _update_sample_stats(user_id)
    db.session.commit()
    return jsonify(profile.to_dict()), 201


def _update_sample_stats(user_id):
    db.session.flush()
    settings = VoiceprintSetting.query.filter_by(user_id=user_id).first()
    if settings:
        settings.sample_count = SpeakerProfile.query.filter_by(user_id=user_id).count()
        settings.last_sample_at = now_china()


@meetings_bp.route('/speakers/<int:speaker_id>', methods=['PATCH'])
@jwt_required()
def update_speaker(speaker_id):
    """更新说话人档案（目前仅支持改名）"""
    user_id = int(get_jwt_identity())
    profile = SpeakerProfile.query.filter_by(id=speaker_id, user_id=user_id).first()
    if not profile:
        return jsonify({'error': '说话人不存在'}), 404

    data = request.get_json() or {}
    name = (data.get('name') or '').strip()
    if not name:
        return jsonify({'error': '请提供说话人名称'}), 400
    if len(name) > _VOICEPRINT_MAX_NAME_LEN:
        return jsonify({'error': f'说话人名称过长（最多 {_VOICEPRINT_MAX_NAME_LEN} 个字符）'}), 400

    if name != profile.name:
        duplicate = SpeakerProfile.query.filter(
            SpeakerProfile.user_id == user_id,
            SpeakerProfile.name == name,
            SpeakerProfile.id != profile.id,
            (SpeakerProfile.cloud_speak_id.is_not(None) if profile.cloud_speak_id
             else SpeakerProfile.cloud_speak_id.is_(None)),
        ).first()
        if duplicate is not None:
            return jsonify({'error': f'声纹「{name}」已存在'}), 422
        profile.name = name
        db.session.commit()

    return jsonify(profile.to_dict())


@meetings_bp.route('/speakers/<int:speaker_id>', methods=['DELETE'])
@jwt_required()
def delete_speaker(speaker_id):
    """删除已注册的说话人"""
    user_id = int(get_jwt_identity())
    profile = SpeakerProfile.query.filter_by(id=speaker_id, user_id=user_id).first()
    if not profile:
        return jsonify({'error': '说话人不存在'}), 404

    if profile.cloud_speak_id:
        if not profile.cloud_app_id or profile.cloud_app_id != volcengine.app_id():
            return jsonify(error='请切回登记此声纹时使用的火山应用'), 409
        try:
            volcengine.remove_sample(profile.cloud_speak_id)
        except volcengine.VolcError as exc:
            return jsonify(error=str(exc)), 502

    # 顺手清理样本文件，避免留下孤儿文件。
    sample_path = (profile.sample_audio_path or '').strip()
    if sample_path.startswith('/uploads/'):
        try:
            upload_root = current_app.config.get('UPLOAD_DIR')
            if upload_root:
                full_path = os.path.join(upload_root, sample_path[len('/uploads/'):])
                if os.path.isfile(full_path):
                    os.remove(full_path)
        except Exception as exc:
            _logger.warning('delete_speaker 样本清理失败: %s', exc)

    db.session.delete(profile)
    _update_sample_stats(user_id)
    db.session.commit()
    return jsonify({'ok': True})


def _normalize_channel_name(value):
    name = (value or '').strip().lower()
    if name in ('wecom', 'wechat', 'wxwork'):
        return 'wechat'
    if name in ('dingtalk', 'dingtalk', 'dd'):
        return 'dingtalk'
    return name


@meetings_bp.route('/channel-config/<channel>', methods=['GET'])
@jwt_required()
def get_channel_config(channel):
    """获取渠道配置"""
    user_id = int(get_jwt_identity())
    channel_name = _normalize_channel_name(channel)
    if channel_name not in ('wechat', 'dingtalk'):
        return jsonify({'error': '仅支持 wechat/dingtalk'}), 400

    row = ChannelConfig.query.filter_by(user_id=user_id, channel=channel_name).first()
    if not row:
        return jsonify({
            'channel': channel_name,
            'appKey': '',
            'secretMasked': '',
            'enabled': False,
            'testedAt': None,
            'updatedAt': None,
        })
    return jsonify(row.to_dict())


@meetings_bp.route('/channel-config/<channel>', methods=['PUT'])
@jwt_required()
def save_channel_config(channel):
    """保存渠道配置"""
    user_id = int(get_jwt_identity())
    channel_name = _normalize_channel_name(channel)
    if channel_name not in ('wechat', 'dingtalk'):
        return jsonify({'error': '仅支持 wechat/dingtalk'}), 400

    data = request.get_json() or {}
    app_key = (data.get('appKey') or '').strip()
    app_secret = (data.get('appSecret') or '').strip()
    enabled = bool(data.get('enabled', True))
    if not app_key or not app_secret:
        return jsonify({'error': 'appKey/appSecret 不能为空'}), 400

    row = ChannelConfig.query.filter_by(user_id=user_id, channel=channel_name).first()
    if not row:
        row = ChannelConfig(user_id=user_id, channel=channel_name)
        db.session.add(row)

    row.app_key = app_key
    row.app_secret = app_secret
    row.enabled = enabled
    db.session.commit()
    return jsonify(row.to_dict())


@meetings_bp.route('/channel-config/<channel>/test', methods=['POST'])
@jwt_required()
def test_channel_config(channel):
    """测试渠道配置"""
    user_id = int(get_jwt_identity())
    channel_name = _normalize_channel_name(channel)
    if channel_name not in ('wechat', 'dingtalk'):
        return jsonify({'error': '仅支持 wechat/dingtalk'}), 400

    row = ChannelConfig.query.filter_by(user_id=user_id, channel=channel_name).first()
    if not row or not row.app_key or not row.app_secret:
        return jsonify({'ok': False, 'message': '请先保存 AppKey 与 Secret'}), 400

    row.tested_at = now_china()
    db.session.commit()
    return jsonify({
        'ok': True,
        'channel': channel_name,
        'message': f'{ "企业微信" if channel_name == "wechat" else "钉钉" }连接测试通过',
        'testedAt': row.tested_at.isoformat() if row.tested_at else None,
    })


@meetings_bp.route('/<meeting_id>/todos/push', methods=['POST'])
@jwt_required()
def push_todos(meeting_id):
    """推送会议待办到渠道（模拟实现）"""
    meeting = _query_meeting(meeting_id)
    data = request.get_json() or {}
    todos = data.get('todos') if isinstance(data.get('todos'), list) else []
    channel = _normalize_channel_name(data.get('channel') or 'wechat')
    if channel not in ('wechat', 'dingtalk'):
        return jsonify({'error': '仅支持 wechat/dingtalk'}), 400
    if not todos:
        return jsonify({'error': 'todos 不能为空'}), 400

    valid_todos = []
    for item in todos:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title') or '').strip()
        if not title:
            continue
        valid_todos.append({
            'title': title,
            'owner': str(item.get('owner') or '').strip(),
            'deadline': str(item.get('deadline') or '').strip(),
            'description': str(item.get('description') or '').strip(),
        })
    if not valid_todos:
        return jsonify({'error': 'todos 中没有有效标题'}), 400

    return jsonify({
        'ok': True,
        'meetingId': meeting.to_dict()['id'],
        'channel': channel,
        'pushedCount': len(valid_todos),
        'message': f'已推送 {len(valid_todos)} 条待办到{"企业微信" if channel == "wechat" else "钉钉"}',
    })


# ────────────────────────────────────────────────────────────
# Folio 离线录音同步记录
# ────────────────────────────────────────────────────────────

def _normalize_folio_record_pk(record_id):
    value = str(record_id or '').strip()
    if value.startswith('fr_'):
        value = value[3:]
    return int(value)


def _resolve_user_meeting_pk(meeting_id, user_id):
    """将外部传入的 meetingId 解析为当前用户的 meetings.id（校验归属），失败返回 None。"""
    if meeting_id in (None, '', 0, '0'):
        return None
    try:
        meeting_pk = int(str(meeting_id).strip().removeprefix("m_"))
    except (TypeError, ValueError):
        return None
    meeting = Meeting.query.filter_by(id=meeting_pk, user_id=user_id).first()
    return meeting.id if meeting else None


def _folio_record_status(data, default=STATUS_PENDING):
    status = str(data.get('status') or default).strip().upper()
    if status not in ALLOWED_STATUSES:
        return None
    return status


def _folio_record_file_size(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _folio_record_file_index(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


@meetings_bp.route('/folio/records', methods=['GET'])
@jwt_required()
def list_folio_records():
    """获取当前用户在指定 Folio 设备上的同步记录列表"""
    user_id = int(get_jwt_identity())
    device_id = (request.args.get('deviceId') or '').strip()
    query = FolioOfflineRecord.query.filter_by(user_id=user_id)
    if device_id:
        query = query.filter_by(device_id=device_id)
    rows = query.order_by(FolioOfflineRecord.updated_at.desc()).all()
    return jsonify([row.to_dict() for row in rows])


@meetings_bp.route('/folio/records', methods=['POST'])
@jwt_required()
def upsert_folio_record():
    """新增或更新一条 Folio 离线文件同步记录

    唯一键: (user_id, device_id, fileName, fileSize, fileIndex)
    字段: deviceId, fileName, fileSize?, fileIndex?, meetingId?, status?, errorMessage?
    """
    user_id = int(get_jwt_identity())
    data = request.get_json() or {}
    device_id = str(data.get('deviceId') or '').strip()
    file_name = str(data.get('fileName') or '').strip()
    if not device_id or not file_name:
        return jsonify({'error': 'deviceId 与 fileName 不能为空'}), 400

    status = _folio_record_status(data)
    if not status:
        return jsonify({'error': f'status 仅支持 {",".join(ALLOWED_STATUSES)}'}), 400

    file_size = _folio_record_file_size(data.get('fileSize'))
    file_index = _folio_record_file_index(data.get('fileIndex'))

    identity = FolioOfflineRecord.query.filter_by(
        user_id=user_id, device_id=device_id, folio_file_name=file_name, file_index=file_index,
    )
    if data.get('fileSize') is not None:
        identity = identity.filter_by(file_size=file_size)
    candidates = identity.limit(2).all()
    if len(candidates) > 1:
        return jsonify(error='存在同名不同大小的录音，请提供 fileSize'), 409
    record = candidates[0] if candidates else None
    if not record:
        record = FolioOfflineRecord(
            user_id=user_id,
            device_id=device_id,
            folio_file_name=file_name,
            file_size=file_size,
            file_index=file_index,
        )
        db.session.add(record)

    if data.get('fileSize') is not None:
        record.file_size = _folio_record_file_size(data.get('fileSize'))
    if 'meetingId' in data:
        record.meeting_id = _resolve_user_meeting_pk(data.get('meetingId'), user_id)
    record.status = status
    if 'errorMessage' in data:
        record.error_message = data.get('errorMessage') or None
    if status == STATUS_TRANSCRIBED:
        record.synced_at = now_china()

    db.session.commit()
    return jsonify(record.to_dict()), 201


@meetings_bp.route('/folio/records/<record_id>', methods=['PATCH'])
@jwt_required()
def update_folio_record(record_id):
    """更新 Folio 同步记录的状态/会议绑定"""
    user_id = int(get_jwt_identity())
    try:
        record_pk = _normalize_folio_record_pk(record_id)
    except (TypeError, ValueError):
        return jsonify({'error': 'recordId 非法'}), 400

    record = FolioOfflineRecord.query.filter_by(id=record_pk, user_id=user_id).first()
    if not record:
        return jsonify({'error': '记录不存在'}), 404

    data = request.get_json() or {}
    if 'status' in data:
        status = _folio_record_status(data, default='')
        if not status:
            return jsonify({'error': f'status 仅支持 {",".join(ALLOWED_STATUSES)}'}), 400
        record.status = status
        if status == STATUS_TRANSCRIBED:
            record.synced_at = now_china()
    if 'meetingId' in data:
        record.meeting_id = _resolve_user_meeting_pk(data.get('meetingId'), user_id)
    if data.get('fileSize') is not None:
        record.file_size = _folio_record_file_size(data.get('fileSize'))
    if data.get('fileIndex') is not None:
        record.file_index = _folio_record_file_index(data.get('fileIndex'))
    if 'errorMessage' in data:
        record.error_message = data.get('errorMessage') or None

    db.session.commit()
    return jsonify(record.to_dict())


@meetings_bp.route('/folio/records/<record_id>', methods=['DELETE'])
@jwt_required()
def delete_folio_record(record_id):
    """删除一条 Folio 同步记录（仅删除映射，不影响会议）"""
    user_id = int(get_jwt_identity())
    try:
        record_pk = _normalize_folio_record_pk(record_id)
    except (TypeError, ValueError):
        return jsonify({'error': 'recordId 非法'}), 400

    record = FolioOfflineRecord.query.filter_by(id=record_pk, user_id=user_id).first()
    if not record:
        return jsonify({'error': '记录不存在'}), 404
    db.session.delete(record)
    db.session.commit()
    return jsonify({'ok': True})
