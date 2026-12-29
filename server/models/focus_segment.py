"""重点段模型"""
from extensions import db
from utils.timezone import now_china


class FocusSegment(db.Model):
    """会议重点段"""
    __tablename__ = 'focus_segments'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    segment_code = db.Column(db.String(64), unique=True, nullable=False, index=True)
    start_offset_ms = db.Column(db.Integer, nullable=False, default=0)
    end_offset_ms = db.Column(db.Integer, nullable=True)
    raw_start_offset_ms = db.Column(db.Integer, nullable=True)
    raw_end_offset_ms = db.Column(db.Integer, nullable=True)
    start_clock_hm = db.Column(db.String(8), nullable=True)
    end_reason = db.Column(db.String(32), nullable=True)
    boundary_status = db.Column(db.String(32), nullable=False, default='raw')
    boundary_source = db.Column(db.String(32), nullable=True)
    created_by = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    ended_at = db.Column(db.DateTime, nullable=True)

    meeting = db.relationship('Meeting', backref=db.backref('focus_segments', lazy='dynamic', cascade='all, delete-orphan'))

    @property
    def effective_start_ms(self):
        # A segment starting at the very first sample has a valid zero offset.
        return int(self.start_offset_ms if self.start_offset_ms is not None else (self.raw_start_offset_ms or 0))

    def to_dict(self):
        effective_start_ms = self.effective_start_ms
        effective_end_ms = (
            int(self.end_offset_ms)
            if self.end_offset_ms is not None
            else (int(self.raw_end_offset_ms) if self.raw_end_offset_ms is not None else None)
        )
        return {
            'segmentId': self.segment_code,
            'meetingId': f'm_{self.meeting_id}',
            'startOffsetMs': effective_start_ms,
            'endOffsetMs': effective_end_ms,
            'rawStartOffsetMs': int(self.raw_start_offset_ms if self.raw_start_offset_ms is not None else effective_start_ms),
            'rawEndOffsetMs': int(self.raw_end_offset_ms) if self.raw_end_offset_ms is not None else effective_end_ms,
            'startClockHm': self.start_clock_hm,
            'endReason': self.end_reason,
            'boundaryStatus': self.boundary_status or 'raw',
            'boundarySource': self.boundary_source,
            'createdBy': self.created_by,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
            'endedAt': self.ended_at.isoformat() if self.ended_at else None,
        }
