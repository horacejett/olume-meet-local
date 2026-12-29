"""音频文件模型"""
from extensions import db
from services.meeting_media import signed_meeting_audio
from utils.timezone import now_china


class AudioFile(db.Model):
    """导入/录音文件"""
    __tablename__ = 'audio_files'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    original_name = db.Column(db.String(512), nullable=False)
    stored_name = db.Column(db.String(512), nullable=False)
    file_path = db.Column(db.String(1024), nullable=False)
    mime_type = db.Column(db.String(128), nullable=True)
    size_bytes = db.Column(db.BigInteger, default=0)
    duration_sec = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)

    meeting = db.relationship('Meeting', backref=db.backref('audio_files', lazy='dynamic', cascade='all, delete-orphan'))

    def to_dict(self):
        return {
            'id': f'af_{self.id}',
            'meetingId': f'm_{self.meeting_id}',
            'originalName': self.original_name,
            'storedName': self.stored_name,
            'filePath': signed_meeting_audio(self.file_path, self.meeting_id),
            'mimeType': self.mime_type,
            'sizeBytes': int(self.size_bytes or 0),
            'durationSec': int(self.duration_sec or 0),
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }
