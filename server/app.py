"""Flask 应用入口"""
import logging
import os
import sys
from flask import Flask, abort, jsonify, request, send_from_directory
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from sqlalchemy import inspect, text
from config import config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    stream=sys.stderr,
)
logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


def create_app(config_name=None):
    """应用工厂"""
    app = Flask(__name__)
    
    if config_name is None:
        config_name = os.getenv('FLASK_ENV') or 'production'
    app.config.from_object(config[config_name])
    
    # CORS: 允许本地前端（localhost/127.0.0.1）访问
    default_origins = [
        'http://localhost:5173',
        'http://127.0.0.1:5173',
    ]
    extra_origins = [
        item.strip() for item in os.environ.get('CORS_ORIGINS', '').split(',') if item.strip()
    ]
    CORS(
        app,
        resources={
            r'/api/*': {'origins': default_origins + extra_origins},
            r'/uploads/*': {'origins': default_origins + extra_origins},
        },
        supports_credentials=True,
    )
    
    # JWT
    jwt = JWTManager(app)
    
    # 注册扩展
    from extensions import db, sock
    db.init_app(app)
    import routes.realtime_ws  # noqa: F401  register before binding the reusable socket blueprint
    sock.init_app(app)
    
    # 上传目录
    os.makedirs(app.config['UPLOAD_DIR'], exist_ok=True)

    # JWT 黑名单校验
    from models.token_blocklist import TokenBlocklist

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(_jwt_header, jwt_payload):
        jti = jwt_payload.get('jti')
        if not jti:
            return True
        token = TokenBlocklist.query.filter_by(jti=jti).first()
        return token is not None
    # 配置 JWT 错误处理器
    @jwt.expired_token_loader
    def expired_token_callback(jwt_header, jwt_payload):
        return jsonify({
            'success': False,
            'message': 'Token 已过期'
        }), 401
    
    @jwt.invalid_token_loader
    def invalid_token_callback(error):
        return jsonify({
            'success': False,
            'message': f'Token 无效: {str(error)}'
        }), 401
    
    @jwt.unauthorized_loader
    def missing_token_callback(error):
        return jsonify({
            'success': False,
            'message': '缺少认证 Token'
        }), 401
    
    # 健康检查端点（用于监控和负载均衡器）
    @app.route('/api/health', methods=['GET'])
    def health_check():
        try:
            # SQLAlchemy 2.x 需使用 text()
            db.session.execute(text('SELECT 1'))
            db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
            return jsonify({
                'status': 'healthy',
                'database': 'connected',
                'database_engine': 'sqlite' if db_uri.startswith('sqlite') else 'unknown',
            }), 200
        except Exception as e:
            db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
            return jsonify({
                'status': 'unhealthy',
                'database': 'disconnected',
                'database_uri': db_uri,
                'database_engine': 'sqlite' if db_uri.startswith('sqlite') else 'unknown',
                'error': str(e)
            }), 503
    @app.route('/uploads/<path:filename>')
    def serve_upload(filename):
        from services.meeting_media import valid_playback_token

        # Signed path is bound to one meeting and filename, even for byte-range playback.
        normalized = os.path.normpath(filename).casefold()
        if normalized.startswith("voiceprints/"):
            # Enrollment samples are server-side inputs, never public assets.
            abort(404)
        if normalized.startswith("meetings/"):
            if not valid_playback_token(filename, request.args.get("play", "")):
                abort(404)
            response = send_from_directory(app.config["UPLOAD_DIR"], filename)
            response.headers["Cache-Control"] = "private, no-store"
            return response
        return send_from_directory(app.config['UPLOAD_DIR'], filename)

    from services import volcengine
    volcengine.register_routes(app)

    # 注册蓝图
    from routes.auth import auth_bp
    from routes.meetings import meetings_bp
    from routes.models import models_bp
    from routes.summary_templates import summary_templates_bp
    from routes.system_settings import system_bp
    from routes.brand import brand_bp
    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(meetings_bp, url_prefix='/api/meetings')
    app.register_blueprint(models_bp, url_prefix='/api/models')
    app.register_blueprint(summary_templates_bp, url_prefix='/api/summary-templates')
    app.register_blueprint(system_bp, url_prefix='/api/system')
    app.register_blueprint(brand_bp, url_prefix='/api/system')
    
    # 创建表（需先导入模型以注册到 SQLAlchemy）
    with app.app_context():
        from models import (  # noqa: F401,E501
            User,
            Meeting,
            MeetingSpeaker,
            AudioFile,
            FocusSegment,
            TranscriptSegment,
            TranscriptSegmentHistory,
            MeetingKeyword,
            MeetingSummary,
            SummaryTemplate,
            MeetingTextChunk,
            TokenBlocklist,
            ChannelConfig,
            VoiceprintSetting,
            FolioOfflineRecord,
        )
        db.create_all()
        _ensure_legacy_columns(db)
        _ensure_folio_offline_record_identity(db)
        from services.summary_template_presets import ensure_preset_summary_templates
        ensure_preset_summary_templates(db)
        _archive_ended_realtime_paused_meetings(db)
        _recover_stale_meeting_jobs(db)
    
    return app


def _archive_ended_realtime_paused_meetings(db):
    """历史实时会议若已有结束时间，就不应继续阻止新实时会议创建。"""
    try:
        from datetime import timedelta
        from models.meeting import Meeting
        from utils.timezone import now_china

        try:
            active_window_sec = float(os.getenv("REALTIME_ACTIVE_STREAMING_WINDOW_SEC") or "3600")
        except (TypeError, ValueError):
            active_window_sec = 3600.0
        stale_before = now_china() - timedelta(seconds=active_window_sec)

        candidates = (
            Meeting.query
            .filter(Meeting.source_type == 'REALTIME')
            .filter(Meeting.status == 'PAUSED')
            .filter(Meeting.cloud_stream_digest.is_(None), Meeting.resume_offset_ms.is_(None))
            .filter(db.or_(Meeting.recording_id.is_(None), Meeting.recording_digest.isnot(None)))
            .filter(db.or_(Meeting.error_code.is_(None), Meeting.error_code != 'AUDIO_UPLOAD_INCOMPLETE'))
            .filter(
                (Meeting.ended_at.isnot(None)) |
                ((Meeting.ended_at.is_(None)) & (Meeting.updated_at < stale_before))
            )
            .all()
        )

        completed = 0
        failed = 0
        for meeting in candidates:
            if _meeting_has_artifacts(db, meeting):
                meeting.status = 'COMPLETED'
                completed += 1
            else:
                meeting.status = 'FAILED'
                meeting.error_code = 'REALTIME_STALE_EMPTY'
                meeting.error_message = '实时会议连接已过期，未收到音频、转录或总结内容。'
                failed += 1

        if completed or failed:
            db.session.commit()
            logging.getLogger(__name__).info(
                "归档 %d 条已结束但仍为 PAUSED 的实时会议为 COMPLETED，%d 条空会议标记为 FAILED",
                completed,
                failed,
            )
        else:
            db.session.rollback()
    except Exception:
        db.session.rollback()
        logging.getLogger(__name__).warning("归档历史 PAUSED 实时会议失败", exc_info=True)


def _meeting_has_artifacts(db, meeting) -> bool:
    from models.audio_file import AudioFile
    from models.meeting_summary import MeetingSummary
    from models.transcript_segment import TranscriptSegment

    return any((
        int(meeting.transcript_count or 0) > 0,
        bool(meeting.audio_url),
        int(meeting.audio_duration_sec or 0) > 0,
        db.session.query(TranscriptSegment.id).filter_by(meeting_id=meeting.id).first() is not None,
        db.session.query(AudioFile.id).filter_by(meeting_id=meeting.id).first() is not None,
        db.session.query(MeetingSummary.id).filter_by(meeting_id=meeting.id).first() is not None,
    ))


def _recover_stale_meeting_jobs(db):
    """启动时回收长时间卡住的会议任务，避免列表长期显示处理中/AI 生成中。"""
    try:
        from datetime import timedelta
        from models.meeting import Meeting
        from services.meeting_recovery import (
            mark_meeting_audio_incomplete,
            recover_incomplete_upload_meetings,
            recover_orphaned_inflight_meetings, recover_stale_recordings,
        )
        from utils.timezone import now_china

        # 上传会议无 audio_files：尽快转入错误列表，不占用「处理中」。
        recover_incomplete_upload_meetings(grace_sec=0)
        # 排队/转写中任务在重启后内存队列已丢失，立即进异常态，绝不继续阻塞新建。
        recover_orphaned_inflight_meetings()
        recover_stale_recordings()

        try:
            stale_window_sec = float(os.getenv("STALE_MEETING_JOB_WINDOW_SEC") or "3600")
        except (TypeError, ValueError):
            stale_window_sec = 3600.0
        stale_before = now_china() - timedelta(seconds=stale_window_sec)

        failed_meetings = 0
        failed_summaries = 0
        stale_jobs = (
            Meeting.query
            .filter(Meeting.updated_at < stale_before)
            .filter(Meeting.status.in_(('CREATED', 'QUEUED', 'TRANSCRIBING', 'PROCESSING')))
            .all()
        )
        for meeting in stale_jobs:
            if meeting.status == 'CREATED' and not _meeting_has_artifacts(db, meeting):
                if (meeting.source_type or '').upper() == 'UPLOAD' and mark_meeting_audio_incomplete(meeting):
                    failed_meetings += 1
                    continue
                meeting.status = 'FAILED'
                meeting.error_code = 'MEETING_STALE_EMPTY'
                meeting.error_message = '会议任务长时间未收到音频、转录或总结内容。'
                failed_meetings += 1
            elif meeting.status != 'CREATED':
                meeting.status = 'FAILED'
                meeting.error_code = 'MEETING_STALE_PROCESSING'
                meeting.error_message = '会议处理任务长时间未完成，已在服务启动时标记为失败。'
                failed_meetings += 1

        stale_summaries = (
            Meeting.query
            .filter(Meeting.updated_at < stale_before)
            .filter(Meeting.summary_status == 'GENERATING')
            .all()
        )
        for meeting in stale_summaries:
            meeting.summary_status = 'FAILED'
            meeting.error_code = meeting.error_code or 'SUMMARY_STALE'
            meeting.error_message = meeting.error_message or 'AI 总结生成长时间未完成，已在服务启动时标记为失败。'
            failed_summaries += 1

        if failed_meetings or failed_summaries:
            db.session.commit()
            logging.getLogger(__name__).info(
                "启动恢复标记 %d 条卡住会议为 FAILED，%d 条卡住总结为 FAILED",
                failed_meetings,
                failed_summaries,
            )
        else:
            db.session.rollback()
    except Exception:
        db.session.rollback()
        logging.getLogger(__name__).warning("启动恢复卡住会议任务失败", exc_info=True)


def _ensure_legacy_columns(db):
    """
    轻量级迁移：仅处理历史 SQLite 旧表缺列场景。
    注意：生产建议使用 Alembic 做正式迁移。
    """
    engine = db.engine
    inspector = inspect(engine)

    def _has_col(table_name, col):
        cols = [item['name'] for item in inspector.get_columns(table_name)]
        return col in cols

    alter_sqls = []
    for table, columns in {
        "meetings": {
            "recognition_engine": "VARCHAR(16) DEFAULT 'local'",
            "realtime_transcription": "BOOLEAN",
            "recording_heartbeat": "DATETIME",
            "recording_id": "VARCHAR(36)",
            "resume_offset_ms": "INTEGER",
            "recording_digest": "VARCHAR(64)",
            "cloud_app_id": "VARCHAR(128)",
            "cloud_request_id": "VARCHAR(64)",
            "cloud_realtime_consent": "BOOLEAN DEFAULT 0",
            "cloud_file_fallback": "BOOLEAN DEFAULT 0",
            "cloud_stream_digest": "VARCHAR(64)",
        },
        "speaker_profiles": {
            "cloud_speak_id": "VARCHAR(128)",
            "cloud_app_id": "VARCHAR(128)",
            "cloud_alias": "VARCHAR(64)",
        },
    }.items():
        if inspector.has_table(table):
            for column, sql_type in columns.items():
                if not _has_col(table, column):
                    alter_sqls.append(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")

    if inspector.has_table('users'):
        if not _has_col('users', 'display_name'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN display_name VARCHAR(64)")
        if not _has_col('users', 'role'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN role VARCHAR(32) DEFAULT 'ADMIN'")
        if not _has_col('users', 'phone_number'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN phone_number VARCHAR(32)")
        if not _has_col('users', 'auth_provider'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN auth_provider VARCHAR(32) DEFAULT 'PASSWORD'")
        if not _has_col('users', 'wechat_openid'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN wechat_openid VARCHAR(128)")
        if not _has_col('users', 'wechat_unionid'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN wechat_unionid VARCHAR(128)")
        if not _has_col('users', 'status'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN status VARCHAR(16) DEFAULT 'ACTIVE'")
        if not _has_col('users', 'last_login_at'):
            alter_sqls.append("ALTER TABLE users ADD COLUMN last_login_at DATETIME")

    if inspector.has_table('meetings'):
        if not _has_col('meetings', 'description'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN description TEXT")
        if not _has_col('meetings', 'task_type'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN task_type VARCHAR(32) DEFAULT 'REALTIME_SUMMARY'")
        if not _has_col('meetings', 'transcript_count'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN transcript_count INTEGER DEFAULT 0")
        if not _has_col('meetings', 'focus_segment_count'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN focus_segment_count INTEGER DEFAULT 0")
        if not _has_col('meetings', 'is_encrypted'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN is_encrypted BOOLEAN DEFAULT 1")
        if not _has_col('meetings', 'connection_status'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN connection_status VARCHAR(16) DEFAULT 'CONNECTED'")
        if not _has_col('meetings', 'started_at'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN started_at DATETIME")
        if not _has_col('meetings', 'ended_at'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN ended_at DATETIME")
        if not _has_col('meetings', 'summary_template_id'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN summary_template_id INTEGER")
        if not _has_col('meetings', 'processing_progress'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN processing_progress INTEGER DEFAULT 0")
        if not _has_col('meetings', 'summary_status'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN summary_status VARCHAR(16) DEFAULT 'IDLE'")
        if not _has_col('meetings', 'refine_status'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN refine_status VARCHAR(16) DEFAULT 'IDLE'")
        if not _has_col('meetings', 'password_hash'):
            alter_sqls.append("ALTER TABLE meetings ADD COLUMN password_hash VARCHAR(256)")

    if inspector.has_table('transcript_segments'):
        if not _has_col('transcript_segments', 'start_ms'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN start_ms INTEGER DEFAULT 0")
        if not _has_col('transcript_segments', 'end_ms'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN end_ms INTEGER DEFAULT 0")
        if not _has_col('transcript_segments', 'speaker_id'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN speaker_id VARCHAR(64)")
        if not _has_col('transcript_segments', 'source_chunk_key'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN source_chunk_key INTEGER")
        if not _has_col('transcript_segments', 'qwen_refined'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN qwen_refined BOOLEAN DEFAULT 0 NOT NULL")
        if not _has_col('transcript_segments', 'source'):
            alter_sqls.append("ALTER TABLE transcript_segments ADD COLUMN source VARCHAR(32)")

    if inspector.has_table('focus_segments'):
        if not _has_col('focus_segments', 'raw_start_offset_ms'):
            alter_sqls.append("ALTER TABLE focus_segments ADD COLUMN raw_start_offset_ms INTEGER")
        if not _has_col('focus_segments', 'raw_end_offset_ms'):
            alter_sqls.append("ALTER TABLE focus_segments ADD COLUMN raw_end_offset_ms INTEGER")
        if not _has_col('focus_segments', 'boundary_status'):
            alter_sqls.append("ALTER TABLE focus_segments ADD COLUMN boundary_status VARCHAR(32) DEFAULT 'raw'")
        if not _has_col('focus_segments', 'boundary_source'):
            alter_sqls.append("ALTER TABLE focus_segments ADD COLUMN boundary_source VARCHAR(32)")

    if inspector.has_table('meeting_summaries'):
        if not _has_col('meeting_summaries', 'summary_template_id'):
            alter_sqls.append("ALTER TABLE meeting_summaries ADD COLUMN summary_template_id INTEGER")
        if not _has_col('meeting_summaries', 'metadata_json'):
            alter_sqls.append("ALTER TABLE meeting_summaries ADD COLUMN metadata_json TEXT")

    # transcript_segments 表的主键如果没有 AUTOINCREMENT 关键字，SQLite 会重用
    # 已删除行的 id（rowid 复用）。这会造成"实时 WS commit 后 refine DELETE+INSERT 重用同一 id，
    # WS 异步任务再 UPDATE-by-id 时把 refine 干净结果覆盖回流式复读文本"的竞态（详见 m_131）。
    # 这里检测并做一次性表重建迁移，确保 id 单调不可重用。
    needs_rebuild_transcript = (
        inspector.has_table('transcript_segments')
        and engine.url.get_backend_name() == 'sqlite'
        and not _sqlite_has_autoincrement(engine, 'transcript_segments')
    )

    if not alter_sqls and not needs_rebuild_transcript:
        return

    with engine.begin() as conn:
        for sql in alter_sqls:
            conn.execute(text(sql))
        if inspector.has_table('users'):
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_phone_number_unique ON users (phone_number)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_wechat_openid_unique ON users (wechat_openid)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_wechat_unionid_unique ON users (wechat_unionid)"))
        if inspector.has_table('meeting_text_chunks'):
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_meeting_text_chunk_index ON meeting_text_chunks (meeting_id, chunk_index)"))

    if needs_rebuild_transcript:
        _sqlite_rebuild_transcript_segments_with_autoincrement(engine)


def _sqlite_has_autoincrement(engine, table_name: str) -> bool:
    """SQLite-only：判断表的 INTEGER PRIMARY KEY 是否带 AUTOINCREMENT。"""
    with engine.connect() as conn:
        sql_row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:n"),
            {"n": table_name},
        ).fetchone()
    if not sql_row or not sql_row[0]:
        return False
    return "AUTOINCREMENT" in sql_row[0].upper()


def _sqlite_rebuild_transcript_segments_with_autoincrement(engine) -> None:
    """SQLite 不支持 ALTER 加 AUTOINCREMENT，只能重建表后迁数据。

    步骤：rename 旧表 → 创建带 AUTOINCREMENT 的新表 → INSERT 拷贝数据 →
    drop 旧表 → 触发一次 INSERT 让 sqlite_sequence 跳到 max(id)+1。
    """
    import logging
    log = logging.getLogger(__name__)
    log.warning("[migration] transcript_segments: 重建表以启用 AUTOINCREMENT，避免 id 复用竞态")
    with engine.begin() as conn:
        max_id_row = conn.execute(text("SELECT COALESCE(MAX(id), 0) FROM transcript_segments")).fetchone()
        max_id = int(max_id_row[0]) if max_id_row else 0

        conn.execute(text("ALTER TABLE transcript_segments RENAME TO transcript_segments_legacy"))
        conn.execute(text(
            """
            CREATE TABLE transcript_segments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                meeting_id INTEGER NOT NULL,
                speaker VARCHAR(64),
                role VARCHAR(64),
                content TEXT NOT NULL,
                timestamp_label VARCHAR(16),
                offset_ms INTEGER DEFAULT 0,
                start_ms INTEGER DEFAULT 0,
                end_ms INTEGER DEFAULT 0,
                speaker_id VARCHAR(64),
                source_chunk_key INTEGER,
                is_highlight BOOLEAN NOT NULL DEFAULT 0,
                qwen_refined BOOLEAN NOT NULL DEFAULT 0,
                source VARCHAR(32),
                created_at DATETIME NOT NULL,
                FOREIGN KEY (meeting_id) REFERENCES meetings(id)
            )
            """
        ))
        # ALTER 阶段先于 rebuild 执行，故 legacy 表必含 qwen_refined 列；直接拷贝即可。
        legacy_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(transcript_segments_legacy)")).fetchall()
        ]
        qwen_select = "qwen_refined" if "qwen_refined" in legacy_cols else "0 AS qwen_refined"
        conn.execute(text(
            f"""
            INSERT INTO transcript_segments
                (id, meeting_id, speaker, role, content, timestamp_label,
                 offset_ms, start_ms, end_ms, speaker_id, source_chunk_key,
                 is_highlight, qwen_refined, source, created_at)
            SELECT id, meeting_id, speaker, role, content, timestamp_label,
                   offset_ms, start_ms, end_ms, speaker_id, source_chunk_key,
                   is_highlight, {qwen_select}, source, created_at
            FROM transcript_segments_legacy
            """
        ))
        conn.execute(text("DROP TABLE transcript_segments_legacy"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_transcript_segments_meeting_id ON transcript_segments(meeting_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_transcript_segments_source_chunk_key ON transcript_segments(source_chunk_key)"))
        # 让下一次 INSERT 从 max(id)+1 开始（AUTOINCREMENT 后 sqlite_sequence 控制）。
        conn.execute(text("INSERT OR IGNORE INTO sqlite_sequence(name, seq) VALUES ('transcript_segments', :v)"), {"v": max_id})
        conn.execute(text("UPDATE sqlite_sequence SET seq=:v WHERE name='transcript_segments'"), {"v": max_id})
    log.warning("[migration] transcript_segments: 重建完成，max_id=%d", max_id)


def _ensure_folio_offline_record_identity(db):
    """把 Folio 同步记录唯一键从 fileName 扩成 fileName+fileSize+fileIndex。

    设备时间未同步时会出现多段录音同名（如 202609），旧唯一键会让它们共享一条
    SYNCING/FAILED 记录。SQLite 无法直接改表级 UNIQUE，需要按需重建。
    """
    engine = db.engine
    inspector = inspect(engine)
    if not inspector.has_table('folio_offline_records'):
        return

    columns = {item['name'] for item in inspector.get_columns('folio_offline_records')}
    unique_names = {item.get('name') for item in inspector.get_unique_constraints('folio_offline_records')}
    index_names = {item.get('name') for item in inspector.get_indexes('folio_offline_records')}
    has_file_index = 'file_index' in columns
    has_v2 = 'uq_folio_offline_record_identity_v2' in unique_names or 'uq_folio_offline_record_identity_v2' in index_names
    has_v1 = 'uq_folio_offline_record_identity' in unique_names or 'uq_folio_offline_record_identity' in index_names

    # 新表（create_all 已按 v2 建好）或已经迁完：不要重建。
    if has_file_index and not has_v1:
        if not has_v2:
            with engine.begin() as conn:
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_folio_offline_record_identity_v2 "
                    "ON folio_offline_records (user_id, device_id, folio_file_name, file_size, file_index)"
                ))
        return

    if engine.url.get_backend_name() != 'sqlite':
        with engine.begin() as conn:
            if not has_file_index:
                conn.execute(text("ALTER TABLE folio_offline_records ADD COLUMN file_index INTEGER DEFAULT 0"))
            conn.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_folio_offline_record_identity_v2 "
                "ON folio_offline_records (user_id, device_id, folio_file_name, file_size, file_index)"
            ))
        return

    _sqlite_rebuild_folio_offline_records(engine)


def _sqlite_rebuild_folio_offline_records(engine):
    import logging
    log = logging.getLogger(__name__)
    log.warning("[migration] folio_offline_records: 重建表以支持同名录音独立同步记录")
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE folio_offline_records RENAME TO folio_offline_records_legacy"))
        conn.execute(text(
            """
            CREATE TABLE folio_offline_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                device_id VARCHAR(128) NOT NULL,
                folio_file_name VARCHAR(256) NOT NULL,
                file_size BIGINT DEFAULT 0,
                file_index INTEGER NOT NULL DEFAULT 0,
                meeting_id INTEGER,
                status VARCHAR(16) NOT NULL DEFAULT 'PENDING',
                error_message TEXT,
                synced_at DATETIME,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id),
                FOREIGN KEY (meeting_id) REFERENCES meetings(id),
                CONSTRAINT uq_folio_offline_record_identity_v2
                    UNIQUE (user_id, device_id, folio_file_name, file_size, file_index)
            )
            """
        ))
        legacy_cols = [
            row[1] for row in conn.execute(text("PRAGMA table_info(folio_offline_records_legacy)")).fetchall()
        ]
        file_index_select = "file_index" if "file_index" in legacy_cols else "0 AS file_index"
        conn.execute(text(
            f"""
            INSERT INTO folio_offline_records
                (id, user_id, device_id, folio_file_name, file_size, file_index,
                 meeting_id, status, error_message, synced_at, created_at, updated_at)
            SELECT id, user_id, device_id, folio_file_name, file_size, {file_index_select},
                   meeting_id, status, error_message, synced_at, created_at, updated_at
            FROM folio_offline_records_legacy
            """
        ))
        conn.execute(text("DROP TABLE folio_offline_records_legacy"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_folio_offline_records_user_id ON folio_offline_records(user_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_folio_offline_records_device_id ON folio_offline_records(device_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_folio_offline_records_meeting_id ON folio_offline_records(meeting_id)"))
        max_id_row = conn.execute(text("SELECT COALESCE(MAX(id), 0) FROM folio_offline_records")).fetchone()
        max_id = int(max_id_row[0]) if max_id_row else 0
        conn.execute(text("INSERT OR IGNORE INTO sqlite_sequence(name, seq) VALUES ('folio_offline_records', :v)"), {"v": max_id})
        conn.execute(text("UPDATE sqlite_sequence SET seq=:v WHERE name='folio_offline_records'"), {"v": max_id})
    log.warning("[migration] folio_offline_records: 重建完成")


app = create_app()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
