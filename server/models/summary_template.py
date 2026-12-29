"""会议总结模板模型"""
from extensions import db
from utils.timezone import now_china


class SummaryTemplate(db.Model):
    """用户级会议总结模板"""
    __tablename__ = 'summary_templates'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    name = db.Column(db.String(128), nullable=False)
    description = db.Column(db.String(512), nullable=True)
    prompt = db.Column(db.Text, nullable=True)
    template_file_name = db.Column(db.String(512), nullable=True)
    template_file_path = db.Column(db.String(1024), nullable=True)
    status = db.Column(db.String(16), default='ENABLED', nullable=False)
    is_default = db.Column(db.Boolean, default=False, nullable=False)
    placeholder_schema = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=now_china, nullable=False)
    updated_at = db.Column(db.DateTime, default=now_china, onupdate=now_china, nullable=False)

    user = db.relationship('User', backref=db.backref('summary_templates', lazy='dynamic'))

    def to_dict(self):
        return {
            'id': f'st_{self.id}',
            'name': self.name,
            'description': self.description or '',
            'prompt': self.prompt or '',
            'templateFileName': self.template_file_name,
            'templateFilePath': self.template_file_path,
            'status': self.status,
            'enabled': self.status == 'ENABLED',
            'isDefault': bool(self.is_default),
            'placeholderSchema': self.placeholder_schema,
            'createdAt': self.created_at.isoformat() if self.created_at else None,
            'updatedAt': self.updated_at.isoformat() if self.updated_at else None,
        }
