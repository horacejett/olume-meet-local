"""Persistent transcript chunks for long-meeting summary and QA coverage."""
from extensions import db
from utils.timezone import now_china


class MeetingTextChunk(db.Model):
    """Stable chunk manifest derived from transcript_segments."""
    __tablename__ = 'meeting_text_chunks'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    chunk_index = db.Column(db.Integer, nullable=False)
    start_ms = db.Column(db.Integer, default=0)
    end_ms = db.Column(db.Integer, default=0)
    segment_start_id = db.Column(db.Integer, nullable=True)
    segment_end_id = db.Column(db.Integer, nullable=True)
    char_count = db.Column(db.Integer, default=0)
    content_hash = db.Column(db.String(64), nullable=False)
    text = db.Column(db.Text, nullable=False)
    summary_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('meeting_id', 'chunk_index', name='uq_meeting_text_chunk_index'),
    )

    meeting = db.relationship(
        'Meeting',
        backref=db.backref('text_chunks', lazy='dynamic', cascade='all, delete-orphan'),
    )

