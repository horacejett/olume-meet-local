"""Offline transcript card post-processing.

FunASR ``sentence_info`` is often an ASR/VAD-oriented unit, not a UI card unit.
This module folds adjacent offline rows into readable cards while preserving
sentence continuity across ASR/VAD boundaries.
"""
from __future__ import annotations

import os
import re
from types import SimpleNamespace
from typing import Any

from services.realtime_commit import can_append_transcript, parse_merge_max_gap_ms


_MERGE_PUNCT_END = frozenset("。！？；，、,.!?;…\"''）】》〉")
_MERGE_PUNCT_START = frozenset("。！？；，、,.!?…（【《「『")
_BOUNDARY_TRIM_PUNCT = "，,。.！!?？；; \t\u3000"
_HARD_TERMINATOR_PUNCT = frozenset("。！？；…!?;")
_CONTINUATION_END_PUNCT = frozenset("，,、：:（([{《「『")
_CONTINUATION_START_PUNCT = frozenset("，,、：:）)]}》」』")
_CONTINUATION_PREFIXES = (
    "的",
    "地",
    "得",
    "了",
    "着",
    "过",
    "和",
    "与",
    "及",
    "以及",
    "并",
    "并且",
    "而且",
    "但是",
    "但",
    "所以",
    "因此",
    "因为",
    "如果",
    "那么",
    "然后",
    "同时",
    "继续",
    "再",
    "也",
    "就",
    "都",
    "还",
    "要",
    "把",
    "被",
    "对",
    "在",
    "从",
    "向",
    "给",
    "为",
    "让",
    "由",
    "到",
    "或",
    "或者",
)
_ASR_WEAK_TERMINATOR_BRIDGES = (
    (("掘进", "绝境", "绝镜"), ("头", "头前", "头面")),
)


# 结尾省略号：中文省略号 …/⋯、连续 2 个以上的半角/全角点。Qwen3-ASR 在 VAD 静音
# 切片处把句子切断后会习惯性补出省略号，落库前统一剥掉，避免卡片末尾出现「……」。
# 只匹配「省略号」，单个句末标点（。！？.）保留不动。
_TRAILING_ELLIPSIS_RE = re.compile(r"(?:…|⋯|\.{2,}|．{2,})+$")


def _strip_trailing_ellipsis(text: str) -> str:
    """剥掉结尾的省略号（…/⋯/连续点），保留单个句末标点。"""
    s = (text or "").rstrip()
    while True:
        new = _TRAILING_ELLIPSIS_RE.sub("", s).rstrip()
        if new == s:
            break
        s = new
    return s


# 卡片结尾不应停在「断句 / 逗号类弱标点」上：省略号、逗号、顿号、冒号、分号等都表示
# 「话还没说完」，作为一张卡片的结尾观感很差。落库前统一剥掉这些结尾弱标点，
# 只保留真正的句末终结符（。！？）或纯文字结尾。
_TRAILING_DANGLING_CHARS = "，,、：:；;…⋯．. \t\u3000\uFF0E"


def _strip_dangling_tail(text: str) -> str:
    """剥掉卡片结尾的省略号与逗号类弱标点，保留句末终结符 。！？。"""
    return (text or "").rstrip(_TRAILING_DANGLING_CHARS)


def _int_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _offline_merge_max_gap_ms() -> int:
    raw = (
        os.getenv("OFFLINE_CARD_MERGE_MAX_GAP_MS")
        or os.getenv("OFFLINE_SPEAKER_MERGE_GAP_MS")
        or os.getenv("REALTIME_MERGE_MAX_GAP_MS")
    )
    return parse_merge_max_gap_ms(raw, default=3000)


def _offline_incomplete_sentence_gap_ms() -> int:
    return _int_env("OFFLINE_INCOMPLETE_SENTENCE_GAP_MS", 8000)


def _offline_hard_gap_ms() -> int:
    return _int_env("OFFLINE_CARD_HARD_GAP_MS", 12000)


def _offline_soft_max_chars() -> int:
    return _int_env("OFFLINE_CARD_SOFT_MAX_CHARS", 200)


def _offline_hard_max_chars() -> int:
    return _int_env("OFFLINE_CARD_HARD_MAX_CHARS", 400)


def _strip_boundary_overlap(prev: str, curr: str, *, min_overlap: int = 3, max_overlap: int = 32) -> str:
    if not prev or not curr:
        return curr
    cap = min(len(curr), max_overlap)
    if cap < min_overlap:
        return curr
    tail_window = prev[-(max_overlap + 8):] if len(prev) > max_overlap + 8 else prev
    for k in range(cap, min_overlap - 1, -1):
        prefix = curr[:k]
        if prefix and prefix in tail_window:
            return curr[k:].lstrip(_BOUNDARY_TRIM_PUNCT)
    return curr


def _join_contents(left: str, right: str) -> str:
    left = (left or "").strip()
    right = (right or "").strip()
    if not left:
        return right
    if not right:
        return left

    # 上一行末尾若是被切断补出的省略号，合并进同一卡片后属于句中悬空省略号，先剥掉，
    # 让下面的 _MERGE_PUNCT_END 判定自然补「，」衔接。
    left = _strip_trailing_ellipsis(left) or left
    right = _strip_boundary_overlap(left, right)
    if not right:
        return left
    if _has_asr_weak_terminator_bridge(left, right):
        left = left.rstrip().rstrip("".join(_HARD_TERMINATOR_PUNCT))
        return f"{left}{right}"
    if left[-1] not in _MERGE_PUNCT_END and right[0] not in _MERGE_PUNCT_START:
        return f"{left}，{right}"
    return f"{left}{right}"


def _ends_with_hard_terminator(text: str) -> bool:
    text = (text or "").rstrip()
    return bool(text) and text[-1] in _HARD_TERMINATOR_PUNCT


def _ends_like_continuation(text: str) -> bool:
    text = (text or "").rstrip()
    return bool(text) and text[-1] in _CONTINUATION_END_PUNCT


def _starts_like_continuation(text: str) -> bool:
    text = (text or "").lstrip()
    if not text:
        return False
    if text[0] in _CONTINUATION_START_PUNCT:
        return True
    return any(text.startswith(prefix) for prefix in _CONTINUATION_PREFIXES)


def _has_asr_weak_terminator_bridge(left: str, right: str) -> bool:
    left_core = (left or "").rstrip().rstrip("".join(_HARD_TERMINATOR_PUNCT))
    right_core = (right or "").lstrip()
    if not left_core or not right_core:
        return False
    return any(
        left_core.endswith(left_suffix) and right_core.startswith(right_prefix)
        for left_suffixes, right_prefixes in _ASR_WEAK_TERMINATOR_BRIDGES
        for left_suffix in left_suffixes
        for right_prefix in right_prefixes
    )


def _looks_sentence_incomplete(left: str, right: str) -> bool:
    left = (left or "").strip()
    right = (right or "").strip()
    if not left or not right:
        return False
    if _ends_like_continuation(left):
        return True
    if not _ends_with_hard_terminator(left):
        return True
    if _has_asr_weak_terminator_bridge(left, right):
        return True
    return _starts_like_continuation(right)


def _row_start(row: dict[str, Any]) -> int:
    return int(row.get("start_ms") or row.get("offset_ms") or 0)


def _row_end(row: dict[str, Any]) -> int:
    start = _row_start(row)
    return max(start, int(row.get("end_ms") or start))


def _can_append_offline_row(
    current: dict[str, Any],
    row: dict[str, Any],
    *,
    merge_max_gap_ms: int,
) -> bool:
    current_speaker_id = str(current.get("speaker_id") or "").strip()
    next_speaker_id = str(row.get("speaker_id") or "").strip()
    if not current_speaker_id or current_speaker_id != next_speaker_id:
        return False

    current_end_ms = _row_end(current)
    row_start_ms = _row_start(row)
    gap_ms = row_start_ms - current_end_ms
    if gap_ms > _offline_hard_gap_ms():
        return False

    current_content = str(current.get("content") or "").strip()
    row_content = str(row.get("content") or "").strip()
    joined_len = len(current_content) + len(row_content)
    if joined_len > _offline_hard_max_chars():
        return False
    sentence_incomplete = _looks_sentence_incomplete(current_content, row_content)
    if len(current_content) >= _offline_soft_max_chars() and not sentence_incomplete:
        return False

    base = SimpleNamespace(
        speaker_id=current_speaker_id,
        is_highlight=False,
        content=current_content,
        start_ms=int(current.get("start_ms") or current.get("offset_ms") or 0),
        end_ms=current_end_ms,
    )
    next_piece = {
        "speaker_id": next_speaker_id,
        "is_highlight": False,
        "start_ms": row_start_ms,
    }
    if can_append_transcript(
        base,
        next_piece,
        merge_max_gap_ms=merge_max_gap_ms,
        has_boundary_between=False,
    ):
        return True

    if not sentence_incomplete:
        return False
    if gap_ms > _offline_incomplete_sentence_gap_ms():
        return False

    # Soft max only prefers a new card after a complete sentence; it must not
    # split an unfinished sentence in the middle.
    return True


def merge_offline_transcript_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge raw offline ASR rows into UI transcript cards.

    Realtime merge rules are still the baseline, but offline ASR may cut one
    sentence across VAD chunks. When the current card looks unfinished, a
    longer soft gap is allowed before falling back to hard safety limits.
    """
    if not rows:
        return []

    merge_max_gap_ms = _offline_merge_max_gap_ms()
    ordered = sorted((dict(row) for row in rows), key=lambda row: (_row_start(row), _row_end(row)))
    merged: list[dict[str, Any]] = []

    for row in ordered:
        content = str(row.get("content") or "").strip()
        if not content:
            continue
        row["content"] = content
        row["start_ms"] = _row_start(row)
        row["offset_ms"] = int(row.get("offset_ms") or row["start_ms"])
        row["end_ms"] = _row_end(row)
        row["is_highlight"] = False

        if not merged:
            merged.append(row)
            continue

        current = merged[-1]
        if _can_append_offline_row(current, row, merge_max_gap_ms=merge_max_gap_ms):
            current["content"] = _join_contents(str(current.get("content") or ""), content)
            current["end_ms"] = max(int(current.get("end_ms") or 0), int(row.get("end_ms") or 0))
            current["offset_ms"] = int(current.get("start_ms") or current.get("offset_ms") or 0)
            continue

        merged.append(row)

    # 兜底：剥掉每张卡片结尾的省略号 / 逗号类弱标点，使卡片不停在「断句」上
    # （合并判定已在原始文本上完成，这里只清洗最终展示文本）。
    for card in merged:
        cleaned = _strip_dangling_tail(str(card.get("content") or ""))
        if cleaned:
            card["content"] = cleaned

    return merged
