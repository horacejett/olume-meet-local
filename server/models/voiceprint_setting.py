"""声纹设置与说话人档案模型"""
import json
from extensions import db
from utils.timezone import now_china


class VoiceprintSetting(db.Model):
    """用户级声纹功能开关与统计"""
    __tablename__ = "voiceprint_settings"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, unique=True, index=True)
    auto_label_enabled = db.Column(db.Boolean, default=True, nullable=False)
    sync_labels_enabled = db.Column(db.Boolean, default=True, nullable=False)
    sample_count = db.Column(db.Integer, default=0, nullable=False)
    last_sample_at = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    user = db.relationship("User", backref=db.backref("voiceprint_setting", uselist=False, cascade="all, delete-orphan"))

    def to_dict(self):
        return {
            "autoLabelEnabled": bool(self.auto_label_enabled),
            "syncLabelsEnabled": bool(self.sync_labels_enabled),
            "sampleCount": int(self.sample_count or 0),
            "lastSampleAt": self.last_sample_at.isoformat() if self.last_sample_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
        }


class SpeakerProfile(db.Model):
    """已注册的说话人声纹档案，embedding 由 cam++ 提取后 JSON 序列化存储"""
    __tablename__ = "speaker_profiles"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    name = db.Column(db.String(128), nullable=False)
    cloud_app_id = db.Column(db.String(128), nullable=True)
    cloud_speak_id = db.Column(db.String(128), nullable=True)
    cloud_alias = db.Column(db.String(64), nullable=True)
    embedding_json = db.Column(db.Text, nullable=True)
    sample_audio_path = db.Column(db.String(512), nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    user = db.relationship("User", backref=db.backref("speaker_profiles", lazy="dynamic", cascade="all, delete-orphan"))

    @property
    def embedding(self) -> list[float]:
        if not self.embedding_json:
            return []
        try:
            return json.loads(self.embedding_json)
        except Exception:
            return []

    @embedding.setter
    def embedding(self, value: list[float]):
        self.embedding_json = json.dumps(value) if value else None

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "hasEmbedding": bool(self.embedding_json or self.cloud_speak_id),
            "recognitionEngine": "volcengine" if self.cloud_speak_id else "local",
            "createdAt": self.created_at.isoformat() if self.created_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
        }
