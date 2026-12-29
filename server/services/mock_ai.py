"""AI 辅助工具：关键词提取、转录分块与总结合并。生产环境仅使用真实模型，本模块不含 mock 数据生成。"""
from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from services.transcript_chunker import build_transcript_chunks


def _normalize_tokens(text: str) -> list[str]:
    if not text:
        return []
    # Match 2-8 length Chinese words and common alnum terms.
    return re.findall(r"[\u4e00-\u9fff]{2,8}|[A-Za-z][A-Za-z0-9\-\_]{1,20}", text)


def build_keywords(texts: Iterable[str], limit: int = 8) -> list[dict]:
    joined = "\n".join([t for t in texts if t])
    tokens = _normalize_tokens(joined)
    stopwords = {"我们", "今天", "这个", "一个", "需要", "建议", "会议", "进行", "以及", "可以", "已经"}
    counter = Counter(t for t in tokens if t not in stopwords)
    if not counter:
        return []
    top = counter.most_common(limit)
    max_count = max(item[1] for item in top) or 1
    rows = []
    for token, count in top:
        rows.append(
            {
                "keyword": token,
                "weight": round(count / max_count, 3),
                "is_focus": token in {"风险", "进度", "方案", "安全", "交付"},
            }
        )
    return rows


def _row_char_size(row: dict) -> int:
    # speaker/timestamp 也会进入 prompt，给一点冗余预算更稳。
    base = len(str(row.get("content") or ""))
    speaker = len(str(row.get("speaker") or row.get("speaker_id") or ""))
    return base + speaker + 8


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _is_semantic_boundary(prev_row: dict | None, current_row: dict) -> bool:
    if not prev_row:
        return True
    prev_speaker = str(prev_row.get("speaker") or prev_row.get("speaker_id") or "").strip()
    curr_speaker = str(current_row.get("speaker") or current_row.get("speaker_id") or "").strip()
    if prev_speaker and curr_speaker and prev_speaker != curr_speaker:
        return True

    prev_text = str(prev_row.get("content") or "").rstrip()
    if prev_text.endswith(("。", "！", "？", "；", ".", "!", "?", ";")):
        return True

    prev_end = _safe_int(prev_row.get("end_ms") or prev_row.get("offset_ms"))
    curr_start = _safe_int(
        current_row.get("start_ms")
        or current_row.get("offset_ms")
        or current_row.get("startMs")
        or current_row.get("offsetMs")
    )
    if curr_start and prev_end and curr_start - prev_end >= 1500:
        return True
    return False


def _build_overlap_rows(chunk_rows: list[dict], overlap_chars: int) -> list[dict]:
    if overlap_chars <= 0 or len(chunk_rows) <= 1:
        return []
    carry: list[dict] = []
    carry_size = 0
    for row in reversed(chunk_rows):
        row_size = _row_char_size(row)
        if carry and carry_size + row_size > overlap_chars:
            break
        carry.append(row)
        carry_size += row_size
    if not carry:
        # 小块场景至少重叠 1 行，避免跨块上下文断层。
        return [chunk_rows[-1]]
    carry.reverse()
    return carry


def chunk_transcripts(rows: list[dict], max_chunk_chars: int = 1800) -> list[list[dict]]:
    """按语义边界优先分块，并在块间保留轻量 overlap。"""
    chunks = build_transcript_chunks(
        rows,
        target_chars=int(max_chunk_chars * 0.85),
        max_chars=max_chunk_chars,
        overlap_ratio=0.12,
    )
    return [chunk.rows for chunk in chunks]


def merge_chunk_summaries(title: str, chunk_summaries: list[dict]) -> dict:
    if not chunk_summaries:
        return {"topic": title or "会议纪要", "conclusions": [], "decisions": [], "todos": []}

    all_conclusions: list[str] = []
    all_decisions: list[str] = []
    all_todos: list[dict] = []
    for item in chunk_summaries:
        for c in item.get("conclusions", []):
            if c not in all_conclusions:
                all_conclusions.append(c)
        for d in item.get("decisions", []):
            if d not in all_decisions:
                all_decisions.append(d)
        all_todos.extend(item.get("todos", []))

    return {
        "topic": chunk_summaries[0].get("topic") or title or "会议纪要",
        "conclusions": all_conclusions,
        "decisions": all_decisions,
        "todos": all_todos,
    }
