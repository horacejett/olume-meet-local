"""会议总结模型"""
from extensions import db
from utils.timezone import now_china


class MeetingSummary(db.Model):
    """会议总结（全程/重点）"""
    __tablename__ = 'meeting_summaries'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    summary_template_id = db.Column(db.Integer, db.ForeignKey('summary_templates.id'), nullable=True, index=True)
    mode = db.Column(db.String(16), nullable=False, default='all')  # all, focus
    topic = db.Column(db.String(512), nullable=True)
    conclusions = db.Column(db.Text, nullable=True)  # JSON 字符串
    decisions = db.Column(db.Text, nullable=True)    # JSON 字符串
    todos = db.Column(db.Text, nullable=True)        # JSON 字符串
    metadata_json = db.Column(db.Text, nullable=True)  # chunk coverage / reduce metadata
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    meeting = db.relationship('Meeting', backref=db.backref('summaries', lazy='dynamic', cascade='all, delete-orphan'))
    summary_template = db.relationship('SummaryTemplate', foreign_keys=[summary_template_id])

    def to_dict(self):
        return {
            'id': f'sm_{self.id}',
            'meetingId': f'm_{self.meeting_id}',
            'summaryTemplateId': f'st_{self.summary_template_id}' if self.summary_template_id else None,
            'mode': self.mode,
            'topic': self.topic,
            'conclusions': self.conclusions,
            'decisions': self.decisions,
            'todos': self.todos,
            'metadata': self.metadata_json,
            'updatedAt': self.updated_at.isoformat() if self.updated_at else None,
        }
