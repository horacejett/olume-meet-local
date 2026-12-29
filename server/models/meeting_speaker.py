"""会议内 canonical 发言人模型"""
from __future__ import annotations

import json

from sqlalchemy import UniqueConstraint

from extensions import db
from utils.timezone import now_china


class MeetingSpeaker(db.Model):
    """单场会议内的 canonical speaker 注册表。"""

    __tablename__ = "meeting_speakers"
    __table_args__ = (
        UniqueConstraint("meeting_id", "speaker_id", name="uq_meeting_speakers_meeting_speaker"),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey("meetings.id"), nullable=False, index=True)
    speaker_id = db.Column(db.String(64), nullable=False)
    display_name = db.Column(db.String(64), nullable=False)
    embedding_json = db.Column(db.Text, nullable=True)
    sample_count = db.Column(db.Integer, default=0, nullable=False)
    window_count = db.Column(db.Integer, default=0, nullable=False)
    first_seen_ms = db.Column(db.Integer, default=0, nullable=False)
    last_seen_ms = db.Column(db.Integer, default=0, nullable=False)
    merged_into_speaker_id = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    meeting = db.relationship(
        "Meeting",
        backref=db.backref("meeting_speakers", lazy="dynamic", cascade="all, delete-orphan"),
    )

    @property
    def embedding(self) -> list[float]:
        if not self.embedding_json:
            return []
        try:
            raw = json.loads(self.embedding_json)
        except Exception:
            return []
        if not isinstance(raw, list):
            return []
        try:
            return [float(item) for item in raw]
        except (TypeError, ValueError):
            return []

    @embedding.setter
    def embedding(self, value: list[float]):
        self.embedding_json = json.dumps(value) if value else None

    def to_dict(self) -> dict:
        return {
            "speakerId": self.speaker_id,
            "speaker": self.display_name,
            "sampleCount": int(self.sample_count or 0),
            "windowCount": int(self.window_count or 0),
            "firstSeenMs": int(self.first_seen_ms or 0),
            "lastSeenMs": int(self.last_seen_ms or 0),
            "mergedIntoSpeakerId": self.merged_into_speaker_id,
        }
