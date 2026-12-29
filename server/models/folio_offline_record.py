"""Folio 离线录音同步记录模型

用于在服务端持久化 Folio 设备本地录音文件与会议的映射关系。
每个记录的语义：某用户在某台 Folio 设备上看到的某个文件，
是否已经同步过转录、对应哪次会议。

设备时间未同步时，多段录音可能共用同一个短文件名（如 202609），
因此唯一键包含 file_size 与 file_index，避免一张失败卡片污染全部同名录音。
"""
from extensions import db
from utils.timezone import now_china


# 状态枚举（保持为字符串常量，便于 SQLite 存储与跨端序列化）
STATUS_PENDING = 'PENDING'
STATUS_SYNCING = 'SYNCING'
STATUS_TRANSCRIBED = 'TRANSCRIBED'
STATUS_FAILED = 'FAILED'

ALLOWED_STATUSES = (STATUS_PENDING, STATUS_SYNCING, STATUS_TRANSCRIBED, STATUS_FAILED)


class FolioOfflineRecord(db.Model):
    """Folio 离线文件同步记录"""
    __tablename__ = 'folio_offline_records'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    device_id = db.Column(db.String(128), nullable=False, index=True)
    folio_file_name = db.Column(db.String(256), nullable=False)
    file_size = db.Column(db.BigInteger, default=0)
    file_index = db.Column(db.Integer, default=0, nullable=False)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=True, index=True)
    status = db.Column(db.String(16), default=STATUS_PENDING, nullable=False)
    error_message = db.Column(db.Text, nullable=True)
    synced_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    meeting = db.relationship('Meeting', foreign_keys=[meeting_id])

    __table_args__ = (
        db.UniqueConstraint(
            'user_id',
            'device_id',
            'folio_file_name',
            'file_size',
            'file_index',
            name='uq_folio_offline_record_identity_v2',
        ),
    )

    def to_dict(self):
        # Existing installations can have orphaned links from deleted meetings.
        linked = self.meeting if self.meeting and self.meeting.user_id == self.user_id else None
        return {
            'id': f'fr_{self.id}',
            'deviceId': self.device_id,
            'fileName': self.folio_file_name,
            'fileSize': int(self.file_size or 0),
            'fileIndex': int(self.file_index or 0),
            'meetingId': f'm_{linked.id}' if linked else None,
            'meetingTitle': linked.title if linked else None,
            'status': self.status,
            'errorMessage': self.error_message,
            'syncedAt': self.synced_at.isoformat() if self.synced_at else None,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
            'updatedAt': self.updated_at.isoformat() if self.updated_at else None,
        }
