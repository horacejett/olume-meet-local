"""会议 QA：前端对话历史的清洗与长度限制（便于单测、避免路由文件过重）。"""
from __future__ import annotations

import os


def sanitize_qa_history(raw_history) -> list[dict]:
    """对前端传入的对话历史做白名单清洗。

    - 只保留 ``role in {user, assistant}``；
    - 单条文本最多 ``QA_HISTORY_PER_MSG_CHARS_API`` 字符（默认 600）；
    - 总条数最多 ``QA_HISTORY_MAX_MESSAGES_API`` 条（默认 12），超出取最近的。
    """
    if not isinstance(raw_history, list):
        return []
    per_msg_max = max(1, int(os.getenv('QA_HISTORY_PER_MSG_CHARS_API', '600')))
    max_messages = max(1, int(os.getenv('QA_HISTORY_MAX_MESSAGES_API', '12')))
    cleaned: list[dict] = []
    for item in raw_history:
        if not isinstance(item, dict):
            continue
        role = str(item.get('role') or '').strip().lower()
        if role not in ('user', 'assistant'):
            continue
        text = str(item.get('text') or item.get('content') or '').strip()
        if not text:
            continue
        if len(text) > per_msg_max:
            text = text[:per_msg_max].rstrip() + '…'
        cleaned.append({'role': role, 'text': text})
    return cleaned[-max_messages:]
