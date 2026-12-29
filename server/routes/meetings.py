"""会议相关路由"""
import json
import logging
import os
import subprocess
import time
from io import BytesIO
from urllib.parse import unquote
from werkzeug.utils import secure_filename
from flask import Blueprint, request, jsonify, current_app, send_file
from flask_jwt_extended import jwt_required, get_jwt_identity
from extensions import db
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
from services.meeting_recovery import (
    AUDIO_UPLOAD_INCOMPLETE_MESSAGE,
    mark_meeting_audio_incomplete,
    meeting_has_audio_files,
    recover_incomplete_upload_meetings,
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
    enqueue_offline_processing,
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
from utils.timezone import now_china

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


def _convert_to_mp3(src_path: str, upload_dir: str) -> tuple[str, int] | None:
    """Convert audio file to MP3 via ffmpeg. Returns (new_relative_url, size_bytes) or None."""
    mp3_path = os.path.splitext(src_path)[0] + '.mp3'
    full_src = os.path.join(upload_dir, src_path.lstrip('/').removeprefix('uploads/'))
    full_dst = os.path.join(upload_dir, mp3_path.lstrip('/').removeprefix('uploads/'))
    if not os.path.isfile(full_src):
        # src_path may already be an absolute-like key under upload_dir
        full_src = os.path.join(upload_dir, src_path)
        full_dst = os.path.join(upload_dir, os.path.splitext(src_path)[0] + '.mp3')
        mp3_path = '/uploads/' + os.path.splitext(src_path)[0] + '.mp3'
    try:
        result = subprocess.run(
            ['ffmpeg', '-y', '-fflags', '+genpts',
             '-i', full_src, '-vn', '-ar', '44100', '-ac', '1',
             '-b:a', '128k', '-af', 'aresample=async=1',
             full_dst],
            capture_output=True, timeout=120,
        )
        if result.returncode != 0:
            _logger.warning("ffmpeg conversion failed: %s", result.stderr[:500])
            return None
        size = os.path.getsize(full_dst)
        # Derive the URL path
        rel = os.path.relpath(full_dst, upload_dir)
        return f'/uploads/{rel}', size
    except FileNotFoundError:
        _logger.info("ffmpeg not installed, skipping conversion")
        return None
    except Exception as exc:
        _logger.warning("ffmpeg conversion error: %s", exc)
        return None

try:
    from utils.uploadcos import upload_bytes
except Exception:  # pragma: no cover - 依赖未安装时返回配置错误
    upload_bytes = None


def _normalize_meeting_pk(meeting_id):
    value = str(meeting_id).strip()
    if value.startswith('m_'):
        value = value[2:]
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


def _query_meeting(meeting_id):
    pk = _normalize_meeting_pk(meeting_id)
    return Meeting.query.filter_by(id=pk).first_or_404()


def _normalize_transcript_pk(transcript_id):
    value = str(transcript_id).strip()
    if value.startswith('tr_'):
        value = value[3:]
    return int(value)


def _meeting_brief_dict(meeting):
    data = meeting.to_dict()
    audio_files = meeting.audio_files.order_by(AudioFile.created_at.desc()).all()
    data['audioFiles'] = [item.to_dict() for item in audio_files]
    if not data.get('audioDurationSec'):
        total_dur = sum(int(af.duration_sec or 0) for af in audio_files)
        if total_dur > 0:
            data['audioDurationSec'] = total_dur
    speaker_rows = (
        meeting.meeting_speakers
        .filter(MeetingSpeaker.merged_into_speaker_id.is_(None))
        .order_by(MeetingSpeaker.id.asc())
        .all()
    )
    if speaker_rows:
        data['speakerNames'] = [row.display_name for row in speaker_rows]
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
        data['speakerNames'] = [row[0] for row in speakers]
    data['speakerCount'] = len(data['speakerNames'])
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
    """获取会议列表（所有登录用户可见全部会议）"""
    try:
        # 无 audio_files 的上传空壳转入错误列表，避免占「处理中」并干扰观感。
        recover_incomplete_upload_meetings()
    except Exception:
        db.session.rollback()
        _logger.warning("回收无音频上传会议失败", exc_info=True)

    keyword = (request.args.get('keyword') or '').strip()
    source_type = (request.args.get('sourceType') or '').strip().upper()
    status = (request.args.get('status') or '').strip().upper()
    date_value = (request.args.get('date') or '').strip()
    page = max(int(request.args.get('page', 1)), 1)
    page_size = min(max(int(request.args.get('pageSize', 12)), 1), 100)

    query = Meeting.query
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

    return jsonify({
        'items': [_meeting_brief_dict(item) for item in rows],
        'page': page,
        'pageSize': page_size,
        'total': total,
    })


@meetings_bp.route('', methods=['POST'])
@jwt_required()
def create_meeting():
    """创建会议"""
    data = request.get_json()
    if not data or not data.get('title'):
        return jsonify({'error': '会议名称不能为空'}), 400
    user_id = int(get_jwt_identity())
    
    source_type = (data.get('source_type') or data.get('sourceType') or 'UPLOAD').upper()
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
        user_id=user_id,
        title=data['title'],
        description=data.get('description') or data.get('note'),
        status=data.get('status', 'CREATED'),
        source_type=source_type,
        live_source=data.get('live_source') or data.get('liveSource'),
        task_type=data.get('task_type') or data.get('taskType') or 'REALTIME_SUMMARY',
        audio_file_name=data.get('audio_file_name') or data.get('audioFileName'),
        audio_url=data.get('audio_url') or data.get('audioUrl'),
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
def delete_meeting(meeting_id):
    """删除会议"""
    meeting = _query_meeting(meeting_id)
    db.session.delete(meeting)
    db.session.commit()
    return jsonify({'message': '删除成功'}), 200


@meetings_bp.route('/<meeting_id>/upload-audio', methods=['POST'])
@jwt_required()
def upload_audio(meeting_id):
    """导入音频文件"""
    meeting = _query_meeting(meeting_id)

    if 'file' not in request.files:
        return jsonify({'error': '缺少 file 字段'}), 400
    file = request.files['file']
    upload_filename = _resolve_upload_filename(file)
    if not upload_filename:
        return jsonify({'error': '文件名不能为空'}), 400

    original_name, safe_name, ext = _parse_upload_audio_filename(upload_filename)
    if ext not in ALLOWED_AUDIO_EXT:
        return jsonify({'error': '不支持的文件格式'}), 400

    file_bytes = file.read()
    if not file_bytes:
        return jsonify({'error': '上传文件不能为空'}), 400

    ts = int(time.time() * 1000)
    stored_name = f'{meeting.id}_{ts}_{safe_name}'
    size_bytes = len(file_bytes)

    object_key = f'meetings/{meeting.id}/{stored_name}'
    target_path = None
    can_use_cos = upload_bytes is not None and all(os.getenv(key) for key in COS_REQUIRED_ENV_KEYS)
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
        duration_sec=int(request.form.get('durationSec') or 0),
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


@meetings_bp.route('/<meeting_id>/upload-realtime-audio', methods=['POST'])
@jwt_required()
def upload_realtime_audio(meeting_id):
    """上传实时会议录音文件"""
    meeting = _query_meeting(meeting_id)

    if 'file' not in request.files:
        return jsonify({'error': '缺少 file 字段'}), 400
    file = request.files['file']
    upload_filename = _resolve_upload_filename(file)
    if not upload_filename:
        return jsonify({'error': '文件名不能为空'}), 400

    original_name, safe_name, ext = _parse_upload_audio_filename(upload_filename)
    if ext not in ALLOWED_AUDIO_EXT:
        return jsonify({'error': '不支持的文件格式'}), 400

    file_bytes = file.read()
    if not file_bytes:
        return jsonify({'error': '上传文件不能为空'}), 400

    ts = int(time.time() * 1000)
    stored_name = f'realtime_{meeting.id}_{ts}_{safe_name}'
    size_bytes = len(file_bytes)

    object_key = f'meetings/{meeting.id}/realtime/{stored_name}'
    target_path = None
    can_use_cos = upload_bytes is not None and all(os.getenv(key) for key in COS_REQUIRED_ENV_KEYS)
    if can_use_cos:
        try:
            target_path = upload_bytes(file_bytes, object_key)
        except Exception:
            target_path = None
    if not target_path:
        target_path = _store_local_upload(file_bytes, object_key)

    # 检查是否已有实时录音文件，如果有则更新，否则创建新的
    existing_audio = AudioFile.query.filter(
        AudioFile.meeting_id == meeting.id,
        AudioFile.original_name.like('realtime_%'),
    ).first()

    if existing_audio:
        # 更新现有文件
        existing_audio.original_name = original_name
        existing_audio.stored_name = stored_name
        existing_audio.file_path = target_path
        existing_audio.mime_type = file.mimetype
        existing_audio.size_bytes = size_bytes
        existing_audio.duration_sec = int(request.form.get('durationSec') or 0)
        audio = existing_audio
    else:
        # 创建新文件
        audio = AudioFile(
            meeting_id=meeting.id,
            original_name=original_name,
            stored_name=stored_name,
            file_path=target_path,
            mime_type=file.mimetype,
            size_bytes=size_bytes,
            duration_sec=int(request.form.get('durationSec') or 0),
        )
        db.session.add(audio)

    # 更新会议信息
    meeting.audio_file_name = original_name
    meeting.audio_url = target_path
    meeting.audio_duration_sec = audio.duration_sec
    meeting.status = 'COMPLETED'

    # Convert WebM/OGG to MP3 for universal browser playback & proper duration
    if ext in ('webm', 'ogg') and not can_use_cos:
        upload_dir = current_app.config.get('UPLOAD_DIR')
        converted = _convert_to_mp3(object_key, upload_dir)
        if converted:
            mp3_url, mp3_size = converted
            meeting.audio_url = mp3_url
            audio.file_path = mp3_url
            audio.mime_type = 'audio/mpeg'
            audio.size_bytes = mp3_size
            audio.stored_name = os.path.splitext(audio.stored_name)[0] + '.mp3'

    # 2026-06-01：实时阶段改为纯 FunASR streaming（不再 per-segment Qwen 重转），
    # 会议结束上传整段录音后，直接复用离线会议管线 _run_offline_processing
    # （prefer_qwen 由 _offline_prefer_qwen 决定：Folio 默认关 Qwen，见 m_316）对全文重跑一遍，覆盖实时稿 / 发言人 /
    # 关键词，并在管线末尾重生成 summary。失败时保留实时稿（管线先取结果再 DELETE）。
    offline_triggered = False
    transcript_only = (meeting.task_type or '').upper() == 'TRANSCRIPT_ONLY'
    queued_for_resource = False
    if _realtime_refine_enabled() and not transcript_only:
        queued_for_resource = realtime_session_conflict(exclude_meeting_id=meeting.id) or offline_queue_busy()
        meeting.status = 'QUEUED' if queued_for_resource else 'TRANSCRIBING'
        meeting.processing_progress = 0 if queued_for_resource else 5
        meeting.error_code = None
        meeting.error_message = None
        offline_triggered = True

    db.session.commit()

    summary_enqueued = False
    if offline_triggered:
        enqueue_offline_processing(current_app._get_current_object(), meeting.id)
    elif not transcript_only:
        # 离线管线关闭时由本端点直接触发 summary（ws cleanup 末尾也会兜底 enqueue，
        # summary 任务自身有 _meeting_lock 防重）。
        enqueue_summary_generation(current_app._get_current_object(), meeting.id)
        summary_enqueued = True

    return jsonify({
        'message': '实时录音上传成功',
        'meeting': _meeting_brief_dict(meeting),
        'audioFile': audio.to_dict(),
        'offlineTriggered': offline_triggered,
        'queued': queued_for_resource,
        'summaryEnqueued': summary_enqueued,
    }), 201


@meetings_bp.route('/<meeting_id>/audio-files', methods=['GET'])
@jwt_required()
def list_audio_files(meeting_id):
    """获取会议音频列表"""
    meeting = _query_meeting(meeting_id)
    rows = meeting.audio_files.order_by(AudioFile.created_at.desc()).all()
    return jsonify([item.to_dict() for item in rows])


@meetings_bp.route('/<meeting_id>/start-processing', methods=['POST'])
@jwt_required()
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
    if meeting.status == 'TRANSCRIBING':
        return jsonify({'message': '解析任务已在进行中', 'meeting': _meeting_brief_dict(meeting)})
    plan = plan_meeting_finalize(meeting.source_type, bool(resolve_meeting_audio_path(meeting)))
    queued_for_resource = bool(plan.run_offline_processing and (realtime_session_conflict() or offline_queue_busy()))
    meeting.status = 'QUEUED' if queued_for_resource else plan.status
    meeting.processing_progress = plan.processing_progress
    meeting.summary_status = plan.summary_status
    meeting.error_code = None
    meeting.error_message = None
    meeting.started_at = meeting.started_at or now_china()
    db.session.commit()
    if plan.run_offline_processing:
        enqueue_offline_processing(current_app._get_current_object(), meeting.id)
    else:
        enqueue_summary_generation(current_app._get_current_object(), meeting.id)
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
def resume_meeting(meeting_id):
    """恢复会议"""
    meeting = _query_meeting(meeting_id)
    meeting.connection_status = 'CONNECTED'
    if meeting.status in ('INTERRUPTED', 'FAILED'):
        meeting.status = 'TRANSCRIBING'
    db.session.commit()
    return jsonify({'message': '会议已恢复', 'meeting': _meeting_brief_dict(meeting)})


@meetings_bp.route('/<meeting_id>/end', methods=['POST'])
@jwt_required()
def end_meeting(meeting_id):
    """结束会议"""
    meeting = _query_meeting(meeting_id)
    active_focus = meeting.focus_segments.filter(FocusSegment.end_offset_ms.is_(None)).first()
    if active_focus:
        elapsed_ms = _meeting_elapsed_ms(meeting)
        raw_start_ms = int(active_focus.raw_start_offset_ms if active_focus.raw_start_offset_ms is not None else active_focus.start_offset_ms or 0)
        active_focus.raw_end_offset_ms = max(elapsed_ms, raw_start_ms)
        active_focus.end_offset_ms = active_focus.raw_end_offset_ms
        active_focus.end_reason = active_focus.end_reason or 'meetingEnded'
        active_focus.boundary_status = 'pending_full_audio'
        active_focus.ended_at = active_focus.ended_at or now_china()
        update_meeting_transcript_highlights(meeting.id)

    meeting.ended_at = now_china()
    local_audio = resolve_meeting_audio_path(meeting)
    plan = plan_meeting_finalize(meeting.source_type, bool(local_audio))
    queued_for_resource = bool(plan.run_offline_processing and (realtime_session_conflict(exclude_meeting_id=meeting.id) or offline_queue_busy()))
    meeting.status = 'QUEUED' if queued_for_resource else plan.status
    meeting.processing_progress = plan.processing_progress
    meeting.summary_status = plan.summary_status
    meeting.error_code = None
    meeting.error_message = None
    db.session.commit()
    app_obj = current_app._get_current_object()
    if plan.run_offline_processing:
        enqueue_offline_processing(app_obj, meeting.id)
    else:
        enqueue_summary_generation(app_obj, meeting.id)
    return jsonify({
        'message': '会议已结束，已加入队列等待前序会议结束后自动处理' if queued_for_resource else '会议已结束',
        'queued': queued_for_resource,
        'meeting': _meeting_brief_dict(meeting),
    })


@meetings_bp.route('/<meeting_id>/generate-summary', methods=['POST'])
@jwt_required()
def generate_summary(meeting_id):
    """手动触发总结生成"""
    user_id = int(get_jwt_identity())
    meeting = _query_meeting(meeting_id)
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
def refine_realtime_meeting(meeting_id):
    """手动触发"实时会议离线整段修正"。

    用途：当上传音频后的自动 refine 失败、或用户更换了声纹库希望重新匹配时，
    可以从前端再次触发本接口。会议必须是 REALTIME 来源，并且已存在录音文件。
    """
    meeting = _query_meeting(meeting_id)

    if str(meeting.source_type or '').upper() != 'REALTIME':
        return jsonify({'error': '仅实时会议支持离线修正'}), 400

    if (meeting.refine_status or 'IDLE') in ('PENDING', 'RUNNING'):
        return jsonify({
            'error': '已有正在进行的修正任务',
            'refineStatus': meeting.refine_status,
        }), 409

    audio_path = resolve_meeting_audio_path(meeting)
    if not audio_path and not (meeting.audio_url or meeting.audio_file_name):
        return jsonify({'error': '会议尚未上传录音，无法修正'}), 400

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
    return jsonify(get_model_health())


@meetings_bp.route('/voiceprint/settings', methods=['GET'])
@jwt_required()
def get_voiceprint_settings():
    """获取声纹设置"""
    user_id = int(get_jwt_identity())
    row = VoiceprintSetting.query.filter_by(user_id=user_id).first()
    if not row:
        row = VoiceprintSetting(user_id=user_id, auto_label_enabled=True, sync_labels_enabled=True, sample_count=2)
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

    duplicate = SpeakerProfile.query.filter_by(user_id=user_id, name=name).first()
    if duplicate is not None:
        return jsonify({'error': f'声纹「{name}」已存在，请改名或先删除旧档案'}), 422

    try:
        audio_bytes = base64.b64decode(audio_b64)
    except Exception:
        return jsonify({'error': '音频 base64 解码失败'}), 400
    if len(audio_bytes) < _VOICEPRINT_MIN_AUDIO_BYTES:
        return jsonify({'error': '音频样本过小，请录制至少 3 秒清晰语音'}), 422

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
                ext = audio_format or 'wav'
                object_key = f'voiceprints/{user_id}/{profile.id}.{ext}'
                full_path = os.path.join(upload_root, object_key)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, 'wb') as f:
                    f.write(audio_bytes)
                profile.sample_audio_path = f'/uploads/{object_key}'
        except Exception as exc:
            _logger.warning('register_speaker 样本落盘失败: %s', exc)

    settings = VoiceprintSetting.query.filter_by(user_id=user_id).first()
    if settings:
        settings.sample_count = (settings.sample_count or 0) + 1
        settings.last_sample_at = now_china()

    db.session.commit()
    return jsonify(profile.to_dict()), 201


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
        meeting_pk = _normalize_meeting_pk(meeting_id)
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

    record = FolioOfflineRecord.query.filter_by(
        user_id=user_id,
        device_id=device_id,
        folio_file_name=file_name,
        file_size=file_size,
        file_index=file_index,
    ).first()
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
