"""用户模型"""
from extensions import db
from utils.timezone import now_china


class User(db.Model):
    """用户表"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    phone_number = db.Column(db.String(32), unique=True, nullable=True, index=True)
    display_name = db.Column(db.String(64), nullable=True)
    role = db.Column(db.String(32), default='ADMIN')
    auth_provider = db.Column(db.String(32), default='PASSWORD')
    wechat_openid = db.Column(db.String(128), unique=True, nullable=True, index=True)
    wechat_unionid = db.Column(db.String(128), unique=True, nullable=True, index=True)
    status = db.Column(db.String(16), default='ACTIVE')
    last_login_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china)
    
    def to_dict(self):
        masked_phone = self.phone_number or None
        if masked_phone and len(masked_phone) >= 7:
            masked_phone = "%s****%s" % (masked_phone[:3], masked_phone[-4:])
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'phoneNumber': self.phone_number,
            'phoneNumberMasked': masked_phone,
            'displayName': self.display_name or self.username,
            'role': self.role,
            'authProvider': self.auth_provider,
            'status': self.status,
            'lastLoginAt': self.last_login_at.isoformat() if self.last_login_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
