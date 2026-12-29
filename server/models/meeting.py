"""会议模型"""
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db
from utils.timezone import now_china


class Meeting(db.Model):
    """会议表"""
    __tablename__ = 'meetings'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    title = db.Column(db.String(256), nullable=False)
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(32), default='CREATED')  # CREATED, UPLOADED, QUEUED, TRANSCRIBING, COMPLETED, PAUSED, FAILED
    source_type = db.Column(db.String(32), default='UPLOAD')  # UPLOAD, REALTIME
    live_source = db.Column(db.String(32), nullable=True)  # webrtc, mic, bridge
    task_type = db.Column(db.String(32), default='REALTIME_SUMMARY')  # REALTIME_SUMMARY, TRANSCRIPT_ONLY, BUSINESS, DIALECT
    audio_file_name = db.Column(db.String(512), nullable=True)
    audio_url = db.Column(db.String(1024), nullable=True)
    audio_duration_sec = db.Column(db.Integer, default=0)
    summary_template_id = db.Column(db.Integer, db.ForeignKey('summary_templates.id'), nullable=True, index=True)
    processing_progress = db.Column(db.Integer, default=0)
    transcript_count = db.Column(db.Integer, default=0)
    focus_segment_count = db.Column(db.Integer, default=0)
    summary_status = db.Column(db.String(16), default='IDLE')  # IDLE, GENERATING, COMPLETED, FAILED
    # 实时会议结束后用离线 pipeline 重新整段修正转录的状态机：
    #   IDLE      默认；尚未触发或不需要 refine
    #   PENDING   已入队，等待 worker 拾起
    #   RUNNING   离线 ASR / diarize 正在跑
    #   COMPLETED 离线结果已经覆盖原实时 transcript
    #   FAILED    离线流程失败，已保留原实时 transcript 作为兜底
    refine_status = db.Column(db.String(16), default='IDLE')
    is_encrypted = db.Column(db.Boolean, default=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=True)
    connection_status = db.Column(db.String(16), default='CONNECTED')  # CONNECTED, INTERRUPTED
    started_at = db.Column(db.DateTime, nullable=True)
    ended_at = db.Column(db.DateTime, nullable=True)
    error_code = db.Column(db.String(64), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    request_id = db.Column(db.String(128), nullable=True)
    created_at = db.Column(db.DateTime, default=now_china)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china)
    summary_template = db.relationship('SummaryTemplate', foreign_keys=[summary_template_id])
    
    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        if not self.password_hash:
            return True
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            'id': f'm_{self.id}',
            'title': self.title,
            'description': self.description,
            'status': self.status,
            'sourceType': self.source_type,
            'liveSource': self.live_source,
            'taskType': self.task_type,
            'audioFileName': self.audio_file_name,
            'audioUrl': self.audio_url,
            'audioDurationSec': self.audio_duration_sec,
            'summaryTemplateId': f'st_{self.summary_template_id}' if self.summary_template_id else None,
            'summaryTemplateName': self.summary_template.name if self.summary_template else None,
            'processingProgress': int(self.processing_progress or 0),
            'transcriptCount': int(self.transcript_count or 0),
            'focusSegmentCount': int(self.focus_segment_count or 0),
            'summaryStatus': self.summary_status,
            'refineStatus': self.refine_status or 'IDLE',
            'isEncrypted': bool(self.is_encrypted),
            'hasPassword': bool(self.password_hash),
            'connectionStatus': self.connection_status,
            'startedAt': self.started_at.isoformat() if self.started_at else None,
            'endedAt': self.ended_at.isoformat() if self.ended_at else None,
            'errorCode': self.error_code,
            'errorMessage': self.error_message,
            'requestId': self.request_id,
            'createdAt': self.created_at.strftime('%Y-%m-%d %H:%M:%S') if self.created_at else None,
            'updatedAt': self.updated_at.strftime('%Y-%m-%d %H:%M:%S') if self.updated_at else None,
        }
