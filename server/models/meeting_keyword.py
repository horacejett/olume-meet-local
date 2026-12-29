"""会议关键词模型"""
from extensions import db
from utils.timezone import now_china


class MeetingKeyword(db.Model):
    """会议关键词"""
    __tablename__ = 'meeting_keywords'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    keyword = db.Column(db.String(128), nullable=False, index=True)
    weight = db.Column(db.Float, default=0)
    is_focus = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)

    meeting = db.relationship('Meeting', backref=db.backref('keywords', lazy='dynamic', cascade='all, delete-orphan'))

    def to_dict(self):
        return {
            'id': f'kw_{self.id}',
            'meetingId': f'm_{self.meeting_id}',
            'keyword': self.keyword,
            'weight': float(self.weight or 0),
            'isFocus': bool(self.is_focus),
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }
