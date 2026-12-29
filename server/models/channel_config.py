"""渠道配置模型"""
from extensions import db
from utils.timezone import now_china


class ChannelConfig(db.Model):
    """外部消息渠道配置（企业微信/钉钉）"""
    __tablename__ = "channel_configs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    channel = db.Column(db.String(32), nullable=False, index=True)  # wechat / dingtalk
    app_key = db.Column(db.String(256), nullable=True)
    app_secret = db.Column(db.String(512), nullable=True)
    enabled = db.Column(db.Boolean, default=False, nullable=False)
    tested_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    user = db.relationship("User", backref=db.backref("channel_configs", lazy="dynamic", cascade="all, delete-orphan"))

    def to_dict(self):
        masked_secret = None
        if self.app_secret:
            tail = self.app_secret[-4:] if len(self.app_secret) >= 4 else self.app_secret
            masked_secret = f"***{tail}"
        return {
            "id": self.id,
            "channel": self.channel,
            "appKey": self.app_key or "",
            "secretMasked": masked_secret or "",
            "enabled": bool(self.enabled),
            "testedAt": self.tested_at.isoformat() if self.tested_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
        }
