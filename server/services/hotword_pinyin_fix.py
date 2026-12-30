"""热词拼音近音对齐纠错：纯规则确定性修字，只改严格同音/近音的非词典词候选。"""
from __future__ import annotations

import os
import re
from typing import Any


_JIEBA_READY = False
_INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h", "j", "q", "x", "r", "z", "c", "s", "y", "w")
_INITIAL_NEAR = {
    frozenset(("z", "zh")),
    frozenset(("c", "ch")),
    frozenset(("s", "sh")),
    frozenset(("n", "l")),
}
_FINAL_NEAR = {
    frozenset(("in", "ing")),
    frozenset(("en", "eng")),
    frozenset(("an", "ang")),
    frozenset(("ian", "iang")),
    frozenset(("uan", "uang")),
}
_PROTECTED_CHARS = frozenset(
    "不没无未非否勿莫多少大小高低增减升降开关上下有"
)
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


def pinyin_fix_enabled() -> bool:
    raw = (os.getenv("ASR_PINYIN_HOTWORD_FIX") or "1").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _min_weight() -> int:
    try:
        return int(os.getenv("ASR_PINYIN_HOTWORD_MIN_WEIGHT") or "70")
    except ValueError:
        return 70


def _split_syllable(syllable: str) -> tuple[str, str]:
    for prefix in ("zh", "ch", "sh"):
        if syllable.startswith(prefix):
            return syllable[:2], syllable[2:]
    if syllable[:1] in _INITIALS:
        return syllable[:1], syllable[1:]
    return "", syllable


def _syllable_level(target_s: str, cand_s: str) -> int:
    if target_s == cand_s:
        return 2
    t_i, t_f = _split_syllable(target_s)
    c_i, c_f = _split_syllable(cand_s)
    i_ok = t_i == c_i or frozenset((t_i, c_i)) in _INITIAL_NEAR
    f_ok = t_f == c_f or frozenset((t_f, c_f)) in _FINAL_NEAR
    return 1 if (i_ok and f_ok and (t_i, t_f) != (c_i, c_f)) else 0


def _char_syllables(text: str) -> list[str]:
    from pypinyin import Style, pinyin

    return [
        item[0]
        for item in pinyin(
            text,
            style=Style.NORMAL,
            heteronym=False,
            errors=lambda chars: list(chars),
        )
    ]


def _ensure_jieba_freq():
    global _JIEBA_READY
    import jieba

    if not _JIEBA_READY:
        jieba.initialize()
        _JIEBA_READY = True
    return jieba.dt.FREQ


def apply_pinyin_hotword_fix(
    text: str,
    *,
    entries: Any = None,
) -> tuple[str, list[tuple[str, str]]]:
    """返回 (修正后文本, [(原词片段, 热词), ...])。不做语义改写，不碰否定/极性字与词典已有词。"""
    raw = str(text or "")
    if not pinyin_fix_enabled() or not raw or not _CJK_CHAR_RE.search(raw):
        return raw, []

    if entries is None:
        from services.asr_hotwords import load_hotword_entries
        entries = load_hotword_entries()
    min_weight = _min_weight()

    targets: dict[str, tuple[list[str], int]] = {}
    for entry in entries or []:
        word = str(getattr(entry, "word", "") or "").strip()
        weight = int(getattr(entry, "weight", 0) or 0)
        if weight < min_weight or len(word) < 2:
            continue
        if not all("\u4e00" <= ch <= "\u9fff" for ch in word):
            continue
        if word not in targets:
            py = _char_syllables(word)
            targets[word] = (py, weight)

    if not targets:
        return raw, []

    text_py = _char_syllables(raw)
    freq_map = _ensure_jieba_freq()
    candidates: list[tuple[int, int, int, int, int, str, str]] = []

    for word, (target_py, weight) in targets.items():
        n = len(word)
        if n > len(raw):
            continue
        for start in range(0, len(raw) - n + 1):
            cand = raw[start:start + n]
            if cand == word:
                continue
            exact = 0
            nonexact = 0
            ok = True
            for pos in range(n):
                lvl = _syllable_level(target_py[pos], text_py[start + pos])
                if lvl == 2:
                    exact += 1
                elif lvl == 1 and n >= 3:
                    nonexact += 1
                else:
                    ok = False
                    break
            if not ok or nonexact > 1:
                continue
            # 候选本身若是词典里的常见词（如“大眼”“测试”），宁可不改也不误伤正常词。
            if freq_map.get(cand, 0) > 0:
                continue
            # 只要字不同，任一端涉及否定或极性字就拒绝替换。
            blocked = False
            for pos in range(n):
                if cand[pos] != word[pos] and (
                    cand[pos] in _PROTECTED_CHARS or word[pos] in _PROTECTED_CHARS
                ):
                    blocked = True
                    break
            if blocked:
                continue
            candidates.append((exact, weight, n, -start, -start + n, cand, word))

    if not candidates:
        return raw, []

    candidates.sort(key=lambda item: (-item[0], -item[1], -item[2], item[3]))
    chosen: list[tuple[int, int, str, str]] = []
    occupied: set[int] = set()
    for _exact, _weight, _n, start_neg, _end_neg, cand, word in candidates:
        start = -start_neg
        end = start + len(word)
        if any(idx in occupied for idx in range(start, end)):
            continue
        for idx in range(start, end):
            occupied.add(idx)
        chosen.append((start, end, cand, word))

    chosen.sort(key=lambda item: item[0])
    out_parts: list[str] = []
    cursor = 0
    fixes: list[tuple[str, str]] = []
    for start, end, cand, word in chosen:
        out_parts.append(raw[cursor:start])
        out_parts.append(word)
        fixes.append((cand, word))
        cursor = end
    out_parts.append(raw[cursor:])
    return "".join(out_parts), fixes


def fix_transcript_rows(rows: list[dict[str, Any]], *, entries: Any = None) -> dict[str, Any]:
    """批量原地修正 rows 的 content/text 字段，异常时安全回退原文。"""
    stat: dict[str, Any] = {"enabled": pinyin_fix_enabled(), "applied": 0, "rowsChanged": 0, "samples": []}
    if not stat["enabled"]:
        return stat
    try:
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            field = "content" if "content" in row else ("text" if "text" in row else None)
            if not field:
                continue
            new_text, fixes = apply_pinyin_hotword_fix(str(row.get(field) or ""), entries=entries)
            if fixes and new_text != row.get(field):
                row[field] = new_text
                stat["applied"] += len(fixes)
                stat["rowsChanged"] += 1
                for pair in fixes:
                    if len(stat["samples"]) < 10 and pair not in stat["samples"]:
                        stat["samples"].append(pair)
    except Exception as exc:
        return {"enabled": stat["enabled"], "applied": 0, "rowsChanged": 0, "samples": [], "error": str(exc)}
    return stat
