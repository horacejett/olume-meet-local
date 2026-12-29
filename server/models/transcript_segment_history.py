"""离线 refine 启动前的实时 transcript 快照。

提供"实时 → refine 后"对照、问题复盘、必要时回滚的兜底数据源。
设计原则：
- 不做强外键级联删除，会议被删时配套清理；
- 内容用 JSON 整段保存，未来 transcript_segments 字段变更也不会破坏历史快照；
- 同一场会议允许多次快照（每次 refine 都打一份），按 ``created_at`` 排序即可。
"""
from extensions import db
from utils.timezone import now_china


class TranscriptSegmentHistory(db.Model):
    """实时转录片段在 refine 覆盖前的整段快照（含 transcript_count 等元数据）。"""

    __tablename__ = 'transcript_segments_history'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    meeting_id = db.Column(db.Integer, db.ForeignKey('meetings.id'), nullable=False, index=True)
    # 触发快照的来源：'pre_refine' | 'manual' 等，方便未来扩展。
    snapshot_reason = db.Column(db.String(32), nullable=False, default='pre_refine')
    row_count = db.Column(db.Integer, default=0, nullable=False)
    # JSON 数组字符串；元素结构与 TranscriptSegment.to_dict 大体一致，
    # 但保留所有原始字段（speaker/speaker_id/start_ms/end_ms/source_chunk_key 等）。
    payload_json = db.Column(db.Text, nullable=False)
    # 当前会议状态摘要，便于查问题：refine_status / source_type / audio_duration_sec 等。
    meta_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)

    meeting = db.relationship(
        'Meeting',
        backref=db.backref('transcript_history_snapshots', lazy='dynamic', cascade='all, delete-orphan'),
    )

    def to_dict(self):
        return {
            'id': self.id,
            'meetingId': f'm_{self.meeting_id}',
            'snapshotReason': self.snapshot_reason,
            'rowCount': int(self.row_count or 0),
            'payloadJson': self.payload_json,
            'metaJson': self.meta_json,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
        }
