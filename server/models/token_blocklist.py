"""JWT 黑名单模型"""
from extensions import db
from utils.timezone import now_china


class TokenBlocklist(db.Model):
    """已失效 Token（用于登出）"""
    __tablename__ = 'token_blocklist'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    jti = db.Column(db.String(128), unique=True, nullable=False, index=True)
    token_type = db.Column(db.String(16), nullable=False, default='access')
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
