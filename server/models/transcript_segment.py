"""转录片段模型"""
from extensions import db
from utils.timezone import now_china


class TranscriptSegment(db.Model):
    """会议转录片段"""
    __tablename__ = 'transcript_segments'
    __table_args__ = {'sqlite_autoincrement': True}

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    speaker = db.Column(db.String(64), nullable=True)
    role = db.Column(db.String(64), nullable=True)
    content = db.Column(db.Text, nullable=False)
    timestamp_label = db.Column(db.String(16), nullable=True)
    offset_ms = db.Column(db.Integer, default=0)
    start_ms = db.Column(db.Integer, default=0)
    end_ms = db.Column(db.Integer, default=0)
    speaker_id = db.Column(db.String(64), nullable=True)
    source_chunk_key = db.Column(db.Integer, nullable=True, index=True)
    is_highlight = db.Column(db.Boolean, default=False, nullable=False)
    # 历史字段：曾用于 per-segment Qwen3-ASR 重转幂等标记；新写入不再更新。
    qwen_refined = db.Column(db.Boolean, default=False, nullable=False)
    # 实时卡片来源（历史）：funasr_final 等
    source = db.Column(db.String(32), nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)

    meeting = db.relationship('Meeting', backref=db.backref('transcript_segments', lazy='dynamic', cascade='all, delete-orphan'))

    def to_dict(self):
        return {
            'id': f'tr_{self.id}',
            'meetingId': f'm_{self.meeting_id}',
            'speaker': self.speaker,
            'role': self.role,
            'content': self.content,
            'timestamp': self.timestamp_label,
            'offsetMs': int(self.offset_ms or 0),
            'startMs': int(self.start_ms or 0),
            'endMs': int(self.end_ms or 0),
            'speakerId': self.speaker_id,
            'isHighlight': bool(self.is_highlight),
            'source': self.source,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }
