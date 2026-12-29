"""盒子签名校验服务。

面向小程序端的"第三方授权 + 盒子本地验签"方案。
签名算法（与 docs/WECHAT_BOX_AUTH_API.md 保持一致）：
    message   = f"{timestamp}{phone}{secret}"
    signature = HMAC_SHA256(message, key=secret) 输出 hex

按照业务约定，当前盒子将 `.env` 中配置的 ``BOX_UUID`` 同时作为：
    1. 自身身份标识：校验小程序请求里的 ``boxUuid`` 是否命中本盒子；
    2. HMAC 签名密钥：既参与 message 拼接，也作为 HMAC 的 key。

该模块仅负责"无状态的规则校验"，不直接访问数据库，保持纯函数 + 值对象风格，
便于未来密钥替换、算法替换与单元测试。
"""

from __future__ import annotations

import hmac
import logging
import os
import time
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from typing import Final, Optional


LOGGER = logging.getLogger(__name__)

_DEFAULT_EXPIRES_SEC: Final[int] = 6 * 60 * 60  # 6 小时
_DEFAULT_ALLOW_SKEW_SEC: Final[int] = 60  # 允许 60s 时钟漂移


class VerifyStatus(Enum):
    """校验结果状态。使用枚举替代多层 if-else 分支。"""

    VALID = "VALID"
    PARAM_MISSING = "PARAM_MISSING"
    BOX_MISMATCH = "BOX_MISMATCH"
    SIGN_INVALID = "SIGN_INVALID"
    SIGN_EXPIRED = "SIGN_EXPIRED"


@dataclass(frozen=True)
class VerifyResult:
    """校验结果值对象。"""

    status: VerifyStatus
    message: str

    @property
    def is_valid(self) -> bool:
        return self.status is VerifyStatus.VALID


def resolve_configured_box_uuid() -> str:
    """读取盒子在 ``.env`` 中配置的 ``BOX_UUID``。"""
    return (os.environ.get("BOX_UUID") or "").strip()


def resolve_sign_expires_sec() -> int:
    """读取签名有效期（秒），默认 6 小时。"""
    raw = (os.environ.get("MINIAPP_SIGN_EXPIRES_SEC") or "").strip()
    if not raw:
        return _DEFAULT_EXPIRES_SEC
    try:
        value = int(raw)
    except ValueError:
        LOGGER.warning("MINIAPP_SIGN_EXPIRES_SEC=%r 不是合法整数，使用默认 %s 秒", raw, _DEFAULT_EXPIRES_SEC)
        return _DEFAULT_EXPIRES_SEC
    return value if value > 0 else _DEFAULT_EXPIRES_SEC


def resolve_sign_allow_skew_sec() -> int:
    """读取允许的时钟漂移（秒），默认 60 秒。"""
    raw = (os.environ.get("MINIAPP_SIGN_ALLOW_SKEW_SEC") or "").strip()
    if not raw:
        return _DEFAULT_ALLOW_SKEW_SEC
    try:
        value = int(raw)
    except ValueError:
        LOGGER.warning("MINIAPP_SIGN_ALLOW_SKEW_SEC=%r 不是合法整数，使用默认 %s 秒", raw, _DEFAULT_ALLOW_SKEW_SEC)
        return _DEFAULT_ALLOW_SKEW_SEC
    return value if value >= 0 else _DEFAULT_ALLOW_SKEW_SEC


def generate_signature(timestamp: int, phone: str, secret: str) -> str:
    """按约定算法生成 HMAC-SHA256 签名（hex 输出）。"""
    message = f"{timestamp}{phone}{secret}".encode("utf-8")
    key = secret.encode("utf-8")
    return hmac.new(key, message, sha256).hexdigest()


def verify_credential(
    box_uuid: str,
    phone: str,
    timestamp: object,
    signature: str,
    *,
    now: Optional[float] = None,
) -> VerifyResult:
    """校验小程序传来的盒子登录凭证。

    参数：
        box_uuid:  小程序传来的盒子 ID
        phone:     解密后的手机号
        timestamp: 秒级 Unix 时间戳（允许字符串/数值）
        signature: 第三方返回的签名
        now:       当前时间（秒级，测试注入用，默认 ``time.time()``）

    返回：
        统一的 :class:`VerifyResult`，调用方按 status 分支处理即可。
    """
    normalized_box_uuid = (box_uuid or "").strip()
    normalized_phone = (phone or "").strip()
    normalized_signature = (signature or "").strip()
    ts_seconds = _coerce_timestamp(timestamp)

    if not normalized_box_uuid or not normalized_phone or not normalized_signature or ts_seconds is None:
        return VerifyResult(VerifyStatus.PARAM_MISSING, "参数不完整")

    configured_box_uuid = resolve_configured_box_uuid()
    if not configured_box_uuid:
        LOGGER.error("盒子 BOX_UUID 未配置，拒绝小程序登录")
        return VerifyResult(VerifyStatus.BOX_MISMATCH, "盒子尚未配置 BOX_UUID")
    if not hmac.compare_digest(normalized_box_uuid, configured_box_uuid):
        return VerifyResult(VerifyStatus.BOX_MISMATCH, "盒子标识不匹配，请确认是否访问了正确的盒子")

    expected_signature = generate_signature(ts_seconds, normalized_phone, configured_box_uuid)
    if not hmac.compare_digest(normalized_signature.lower(), expected_signature.lower()):
        return VerifyResult(VerifyStatus.SIGN_INVALID, "签名无效，请重新登录")

    current = float(now) if now is not None else time.time()
    expires_sec = resolve_sign_expires_sec()
    skew_sec = resolve_sign_allow_skew_sec()

    if ts_seconds - current > skew_sec:
        return VerifyResult(VerifyStatus.SIGN_INVALID, "签名时间戳异常，请重新登录")
    if current - ts_seconds > expires_sec:
        return VerifyResult(VerifyStatus.SIGN_EXPIRED, "签名已过期，请重新授权登录")

    return VerifyResult(VerifyStatus.VALID, "ok")


def _coerce_timestamp(timestamp: object) -> Optional[int]:
    """兼容字符串/整数/浮点时间戳，统一归一为秒级整数。"""
    if timestamp is None:
        return None
    try:
        value = int(str(timestamp).strip())
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None
