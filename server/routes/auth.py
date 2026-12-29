"""认证相关路由"""
import secrets
from flask import Blueprint, request, jsonify
from flask_jwt_extended import (
    create_access_token,
    jwt_required,
    get_jwt_identity,
    get_jwt,
)
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db
from models.user import User
from models.token_blocklist import TokenBlocklist
from services.box_sign import VerifyStatus, verify_credential
from utils.timezone import now_china

auth_bp = Blueprint('auth', __name__)

CLIENT_TYPE_MINIAPP = 'MINIAPP'

_MINIAPP_ERROR_STATUS = {
    VerifyStatus.PARAM_MISSING: 400,
    VerifyStatus.BOX_MISMATCH: 401,
    VerifyStatus.SIGN_INVALID: 401,
    VerifyStatus.SIGN_EXPIRED: 401,
}


@auth_bp.route('/register', methods=['POST'])
def register():
    """用户注册"""
    data = request.get_json()
    if not data or not data.get('username') or not data.get('password'):
        return jsonify({'error': '用户名和密码不能为空'}), 400
    
    if User.query.filter_by(username=data['username']).first():
        return jsonify({'error': '用户名已存在'}), 400
    
    if data.get('email') and User.query.filter_by(email=data['email']).first():
        return jsonify({'error': '邮箱已存在'}), 400

    user = User(
        username=data['username'],
        # 兼容部分 Python/OpenSSL 环境不支持 scrypt 的情况
        password_hash=generate_password_hash(data['password'], method='pbkdf2:sha256'),
        email=data.get('email'),
        display_name=data.get('displayName') or data['username'],
        auth_provider='PASSWORD',
        role=data.get('role', 'ADMIN'),
    )
    db.session.add(user)
    db.session.commit()
    
    return jsonify({'message': '注册成功', 'user': user.to_dict()}), 201


@auth_bp.route('/login', methods=['POST'])
def login():
    """用户登录"""
    data = request.get_json()
    if not data or not data.get('username') or not data.get('password'):
        return jsonify({'error': '用户名和密码不能为空'}), 400
    
    user = User.query.filter_by(username=data['username']).first()
    if not user or not check_password_hash(user.password_hash, data['password']):
        return jsonify({'error': '用户名或密码错误'}), 401

    user.last_login_at = now_china()
    db.session.commit()

    return jsonify(_build_login_response(user))


@auth_bp.route('/miniapp-box-login', methods=['POST'])
def miniapp_box_login():
    """微信小程序 + 盒子签名登录。

    前置流程：小程序端已调用第三方授权接口
    (见 docs/WECHAT_BOX_AUTH_API.md) 拿到
    ``{ boxUrl, boxUuid, phone, timestamp, signature }``，
    将 ``boxUrl`` 替换为当前盒子的 BASE_URL 后再调用本接口。
    本接口基于 .env 中配置的 ``BOX_UUID`` 在本地完成验签，
    成功则按手机号查/建用户并签发 JWT。
    """
    data = request.get_json() or {}
    box_uuid = data.get('boxUuid')
    phone = data.get('phone')
    timestamp = data.get('timestamp')
    signature = data.get('signature')

    result = verify_credential(
        box_uuid=box_uuid,
        phone=phone,
        timestamp=timestamp,
        signature=signature,
    )
    if not result.is_valid:
        status_code = _MINIAPP_ERROR_STATUS.get(result.status, 401)
        return jsonify({
            'error': result.message,
            'code': result.status.value,
        }), status_code

    phone_number = str(phone).strip()
    user = _resolve_wechat_user(phone_number=phone_number)
    if user is None:
        return jsonify({
            'error': '当前手机号已绑定其他账号，请先处理账号绑定关系',
            'code': 'PHONE_CONFLICT',
        }), 409

    user.phone_number = phone_number
    user.auth_provider = 'WECHAT_MINIAPP'
    if not user.display_name:
        user.display_name = _display_name_from_phone(phone_number)
    user.last_login_at = now_china()

    db.session.add(user)
    db.session.commit()
    return jsonify(_build_login_response(user, client_type=CLIENT_TYPE_MINIAPP))


@auth_bp.route('/me', methods=['GET'])
@jwt_required()
def get_current_user():
    """获取当前用户信息"""
    user_id = int(get_jwt_identity())
    user = User.query.get(user_id)
    if not user:
        return jsonify({'error': '用户不存在'}), 404
    return jsonify(user.to_dict())


@auth_bp.route('/logout', methods=['POST'])
@jwt_required()
def logout():
    """用户登出（加入黑名单）"""
    jwt_data = get_jwt()
    user_id = int(get_jwt_identity())
    jti = jwt_data.get('jti')
    token_type = jwt_data.get('type', 'access')

    exists = TokenBlocklist.query.filter_by(jti=jti).first()
    if not exists:
        db.session.add(TokenBlocklist(jti=jti, token_type=token_type, user_id=user_id))
        db.session.commit()

    return jsonify({'message': '登出成功'})


def _build_login_response(user, client_type=None):
    additional_claims = {'client_type': client_type} if client_type else None
    access_token = create_access_token(
        identity=str(user.id),
        additional_claims=additional_claims,
    )
    return {
        'access_token': access_token,
        'user': user.to_dict(),
    }


def _resolve_wechat_user(phone_number):
    """按手机号查或创建小程序用户（单一身份源：手机号）。"""
    normalized = (phone_number or '').strip()
    if not normalized:
        return None

    existing = User.query.filter_by(phone_number=normalized).first()
    if existing:
        return existing

    username = _build_wechat_username(normalized)
    return User(
        username=username,
        password_hash=generate_password_hash(secrets.token_urlsafe(32), method='pbkdf2:sha256'),
        display_name=_display_name_from_phone(normalized),
        role='USER',
        auth_provider='WECHAT_MINIAPP',
        status='ACTIVE',
    )


def _build_wechat_username(seed):
    base_seed = ''.join(ch for ch in str(seed or '') if ch.isalnum())[-16:] or secrets.token_hex(4)
    base = ('wx_%s' % base_seed)[:64]
    candidate = base
    suffix = 1
    while User.query.filter_by(username=candidate).first():
        suffix_text = '_%s' % suffix
        candidate = '%s%s' % (base[: max(1, 64 - len(suffix_text))], suffix_text)
        suffix += 1
    return candidate


def _display_name_from_phone(phone_number):
    raw = str(phone_number or '').strip()
    if len(raw) >= 7:
        return '微信用户%s****%s' % (raw[:3], raw[-4:])
    if raw:
        return '微信用户%s' % raw
    return '微信用户'
