"""中文 ASR 文本纠错客户端：调用 Qwen3.5-4B summary_server 的 ``/asr_correct`` 端点。

设计目标
--------
在实时会议 refine 拿到 FunASR 离线 transcript 之后、写库之前，对每条文本逐条做
"同音字 / 字串错配"修正，让会议口语稿尽量接近真实内容（详见 m_137 根因分析）。

关键原则
--------
- **绝不阻塞主链路**：整体超时、单条失败、上游不可用都静默回退原文；
- **不创作**：Qwen 输出只允许在原文基础上做小幅修字，长度变化 / 黑名单 / 相似度
  守卫由服务端 ``/asr_correct`` 把关；客户端只负责调度和入参整形；
- **可关停**：``REALTIME_REFINE_TEXT_CORRECT=0`` 时直接返回原文，零开销。

接口
----
:func:`correct_transcript_rows` 接受一个 transcript 行列表（任何含 ``content`` 或
``text`` 字段的 dict），就地把可接受的纠错写回 ``row["content"]``，并补充
``row["asr_correct_applied"]`` 标记。
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any
from urllib import request as urlrequest
from urllib.parse import urlsplit
from urllib.error import URLError, HTTPError

logger = logging.getLogger(__name__)


def _enabled() -> bool:
    raw = (os.getenv("REALTIME_REFINE_TEXT_CORRECT") or "1").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _endpoint() -> str:
    return (
        os.getenv("ASR_CORRECT_ENDPOINT")
        or "http://127.0.0.1:8001/asr_correct"
    ).strip()


def _timeout_sec() -> int:
    try:
        return max(5, int(os.getenv("ASR_CORRECT_TIMEOUT_SEC") or "120"))
    except (TypeError, ValueError):
        return 120


def _post_json(url: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urlrequest.Request(
        url=url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlrequest.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def correct_transcript_rows(
    rows: list[dict[str, Any]],
    *,
    topic: str | None = None,
) -> dict[str, Any]:
    """对 transcript 行原地纠错；返回纠错统计（含 accepted/rejected/skipped/total）。

    Parameters
    ----------
    rows
        每个元素至少含 ``content`` 或 ``text`` 字段，``speaker`` 可选。
    topic
        会议主题/标题，用作纠错时给模型的"上下文"。

    Returns
    -------
    dict
        ``{"enabled": bool, "accepted": int, "rejected": int, "skipped": int, "total": int, "reason": str | None}``
        ``enabled=False`` 表示开关关闭或调用未发生（如 rows 为空）。
    """
    base_stat = {"enabled": False, "accepted": 0, "rejected": 0, "skipped": 0, "total": 0, "reason": None}

    if not _enabled():
        base_stat["reason"] = "disabled"
        return base_stat
    if not rows:
        base_stat["reason"] = "no_rows"
        return base_stat

    segments_payload = []
    for row in rows:
        text = str(row.get("content") or row.get("text") or "").strip()
        speaker = str(row.get("speaker") or row.get("speaker_id") or "").strip()
        segments_payload.append({"text": text, "speaker": speaker})

    payload = {"topic": topic or "", "segments": segments_payload}

    try:
        # Summary is no longer preloaded alongside FunASR. A remote correction
        # endpoint must never cause a local model to start.
        endpoint = urlsplit(_endpoint())
        if (endpoint.hostname in ("127.0.0.1", "localhost") and
                endpoint.port == int(os.getenv("SUMMARY_SERVER_PORT") or "8001")):
            from services.model_controller import _ensure_summary
            if (warmup := _ensure_summary()).get("status") == "error":
                base_stat["reason"] = warmup["error"]
                return base_stat
        data = _post_json(_endpoint(), payload, timeout=_timeout_sec())
    except (HTTPError, URLError) as exc:
        logger.warning("[asr_correct-client] 调用失败，跳过纠错: %s", exc)
        base_stat["reason"] = f"network:{exc}"
        return base_stat
    except Exception as exc:  # pragma: no cover - 兜底，绝不阻塞
        logger.warning("[asr_correct-client] 未知错误，跳过纠错: %s", exc)
        base_stat["reason"] = f"unknown:{exc}"
        return base_stat

    segs = data.get("segments") if isinstance(data, dict) else None
    if not isinstance(segs, list) or len(segs) != len(rows):
        logger.warning(
            "[asr_correct-client] 上游 segments 数量异常 expected=%d got=%s, 跳过纠错",
            len(rows), len(segs) if isinstance(segs, list) else type(segs).__name__,
        )
        base_stat["reason"] = "bad_response"
        return base_stat

    stats = data.get("stats") or {}
    accepted = int(stats.get("accepted") or 0)
    rejected = int(stats.get("rejected") or 0)
    skipped = int(stats.get("skipped") or 0)

    for idx, row in enumerate(rows):
        seg = segs[idx]
        if not isinstance(seg, dict):
            continue
        new_text = str(seg.get("text") or "").strip()
        applied = bool(seg.get("applied"))
        original = str(row.get("content") or row.get("text") or "").strip()
        if applied and new_text and new_text != original:
            row["content"] = new_text
        row["asr_correct_applied"] = applied
        row["asr_correct_reason"] = seg.get("reason") or ""

    base_stat.update({
        "enabled": True,
        "accepted": accepted,
        "rejected": rejected,
        "skipped": skipped,
        "total": len(rows),
    })
    return base_stat
