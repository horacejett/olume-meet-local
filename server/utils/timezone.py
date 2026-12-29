"""统一时区工具 —— 所有业务时间戳使用 Asia/Shanghai (UTC+8)"""
from datetime import datetime, timezone, timedelta

_CHINA_TZ = timezone(timedelta(hours=8))


def now_china() -> datetime:
    """返回当前中国标准时间（无时区信息的 naive datetime，与数据库列兼容）"""
    return datetime.now(_CHINA_TZ).replace(tzinfo=None)
