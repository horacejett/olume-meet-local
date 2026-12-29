"""Realtime punctuation client.

封装对 FunASR ``/punctuate`` 路由的调用，让实时 ASR 链路在写库前补一次
中文句末标点。设计原则：

* **可关闭**：``REALTIME_PUNC_ENABLED=0`` 时整体跳过，相当于禁用本能力。
* **短超时**：默认 5 秒，避免 punc 服务异常时拖慢 ``_commit_segments``。
* **失败回退**：任何异常 / 非 2xx / 上游返回 ``applied=false`` 时返回原文，
  绝不让标点恢复阻断主流程。
* **轻量启发式**：调用前先 ``_should_call_punc`` 做长度与已有标点检查，
  避免把已经带标点 / 太短的文本发上游浪费。

调用方应当只调 :func:`punctuate_if_needed`，它做了所有兜底。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Final
from urllib import error, request

logger = logging.getLogger(__name__)

_DEFAULT_ENDPOINT: Final = "http://127.0.0.1:10095/punctuate"
# 短超时：punc 服务异常时绝不应该拖慢 _commit_segments。
# 3s 在 ct-punc 正常推理（~200ms）下完全够用，又能在服务挂掉时快速回退。
_DEFAULT_TIMEOUT_SEC: Final = 3
_DEFAULT_MIN_CHARS: Final = 8
# 单次调用耗时超过此阈值就打 INFO，便于在生产观察 punc 慢调用。
_SLOW_CALL_WARN_MS: Final = 1000

_PUNC_SENTENCE_END = re.compile(r"[。！？]")


def _env_flag(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def is_enabled() -> bool:
    """``REALTIME_PUNC_ENABLED`` 控制，默认开启。"""
    return _env_flag("REALTIME_PUNC_ENABLED", True)


def _endpoint() -> str:
    return (os.getenv("REALTIME_PUNC_ENDPOINT") or _DEFAULT_ENDPOINT).strip() or _DEFAULT_ENDPOINT


def _timeout_sec() -> int:
    raw = (os.getenv("REALTIME_PUNC_TIMEOUT_SEC") or "").strip()
    if not raw:
        return _DEFAULT_TIMEOUT_SEC
    try:
        value = int(raw)
        return value if value > 0 else _DEFAULT_TIMEOUT_SEC
    except (TypeError, ValueError):
        return _DEFAULT_TIMEOUT_SEC


def _min_chars() -> int:
    raw = (os.getenv("REALTIME_PUNC_MIN_CHARS") or "").strip()
    if not raw:
        return _DEFAULT_MIN_CHARS
    try:
        value = int(raw)
        return value if value > 0 else _DEFAULT_MIN_CHARS
    except (TypeError, ValueError):
        return _DEFAULT_MIN_CHARS


def _should_call_punc(text: str) -> bool:
    if not text:
        return False
    if _PUNC_SENTENCE_END.search(text):
        return False
    if len(text) < _min_chars():
        return False
    return True


def punctuate_if_needed(text: str) -> str:
    """同步调用 FunASR 标点恢复，失败 / 不适用时原样返回 ``text``。

    - 调用前先用 :func:`_should_call_punc` 过滤，避免把已带标点 / 太短的文本送上游。
    - 任何异常都 catch 并 log，**绝不抛出**。
    - 返回值始终是 ``str``，即使是空字符串。
    """
    text = (text or "").strip()
    if not text:
        return ""
    if not is_enabled():
        return text
    if not _should_call_punc(text):
        return text

    endpoint = _endpoint()
    body = json.dumps({"text": text}).encode("utf-8")
    req = request.Request(
        url=endpoint,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    start = time.monotonic()
    try:
        with request.urlopen(req, timeout=_timeout_sec()) as resp:
            raw = resp.read().decode("utf-8", errors="replace") if resp else ""
            if not raw:
                return text
            data = json.loads(raw)
    except error.HTTPError as e:
        logger.info("[realtime-punc] HTTP %s, 回退原文 (len=%d)", getattr(e, "code", "?"), len(text))
        return text
    except (TimeoutError, OSError, json.JSONDecodeError) as e:
        logger.info("[realtime-punc] 调用失败 %s: %s, 回退原文 (len=%d)", type(e).__name__, e, len(text))
        return text
    finally:
        elapsed_ms = int((time.monotonic() - start) * 1000)
        if elapsed_ms >= _SLOW_CALL_WARN_MS:
            logger.info("[realtime-punc] 慢调用 %dms (len=%d)", elapsed_ms, len(text))

    if not isinstance(data, dict):
        return text
    out = str(data.get("text") or "").strip()
    if not out:
        return text
    # ``applied=false`` 时上游已直接回写 text=原文，等价于"无改动"，照常返回即可。
    return out
