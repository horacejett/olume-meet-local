"""Shared ASR hotword file parser.

Hotword file format:
    打眼 90
    放炮=95
    掘进头,100

Weights are clamped to 0-100. Higher weights are emitted earlier for engines
that only support a plain hotword string.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SERVER_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HOTWORD_FILE = SERVER_DIR / "config" / "asr_hotwords.txt"
DEFAULT_HOTWORDS: tuple[tuple[str, int], ...] = (
    ("打眼", 90),
    ("放炮", 90),
    ("掘进头", 100),
)


@dataclass(frozen=True)
class HotwordEntry:
    word: str
    weight: int


def _clamp_weight(value: Any, default: int = 100) -> int:
    try:
        weight = int(round(float(value)))
    except (TypeError, ValueError):
        weight = default
    return max(0, min(100, weight))


def _strip_comment(line: str) -> str:
    return (line.split("#", 1)[0] or "").strip()


def _parse_hotword_line(line: str, *, default_weight: int = 100) -> HotwordEntry | None:
    """Parse one file line: word weight / word=weight / word,weight."""
    text = _strip_comment(line)
    if not text:
        return None

    match = re.match(r"^(.+?)[\s=,，]+(-?\d+(?:\.\d+)?)$", text)
    if match:
        word = match.group(1).strip()
        weight = _clamp_weight(match.group(2), default=default_weight)
    else:
        word = text.strip()
        weight = _clamp_weight(default_weight)
    if not word:
        return None
    return HotwordEntry(word=word, weight=weight)


def _parse_hotword_payload(value: Any, *, default_weight: int = 100) -> list[HotwordEntry]:
    """Parse request-side hotwords. Strings without numeric weights are split."""
    if value is None:
        return []
    if isinstance(value, dict):
        entries: list[HotwordEntry] = []
        for word, weight in value.items():
            word_text = str(word or "").strip()
            if word_text:
                entries.append(HotwordEntry(word_text, _clamp_weight(weight, default=default_weight)))
        return entries
    if isinstance(value, (list, tuple, set)):
        entries = []
        for item in value:
            if isinstance(item, dict):
                word = str(item.get("word") or item.get("keyword") or item.get("text") or "").strip()
                if word:
                    entries.append(HotwordEntry(word, _clamp_weight(item.get("weight"), default=default_weight)))
            else:
                parsed = _parse_hotword_line(str(item), default_weight=default_weight)
                if parsed:
                    entries.append(parsed)
        return entries
    text = str(value or "").strip()
    if not text:
        return []
    parsed_line = _parse_hotword_line(text, default_weight=default_weight)
    if parsed_line and parsed_line.word != text:
        return [parsed_line]
    return [
        HotwordEntry(word.strip(), _clamp_weight(default_weight))
        for word in re.split(r"[\s,，;；、]+", text)
        if word.strip()
    ]


def _resolve_hotword_file(path: str | None = None) -> Path:
    raw = (path or os.getenv("ASR_HOTWORDS_FILE") or "").strip()
    if not raw:
        return DEFAULT_HOTWORD_FILE
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = SERVER_DIR / p
    return p


def load_hotword_entries(*, extra: Any = None, path: str | None = None) -> list[HotwordEntry]:
    """Load hotwords from configured lists (or txt file) and merge request-side extras."""
    file_path = _resolve_hotword_file(path)
    entries: list[HotwordEntry] = []
    use_lists = path is None and file_path.resolve() == DEFAULT_HOTWORD_FILE.resolve()
    if use_lists:
        from services.hotword_config import get_config
        cfg = get_config()
        if cfg.get("enabled", True):
            for item in cfg.get("lists") or []:
                if not item.get("enabled", True):
                    continue
                for line in str(item.get("content") or "").splitlines():
                    parsed = _parse_hotword_line(line)
                    if parsed:
                        entries.append(parsed)
    elif file_path.exists():
        for line in file_path.read_text(encoding="utf-8").splitlines():
            parsed = _parse_hotword_line(line)
            if parsed:
                entries.append(parsed)
    else:
        entries.extend(HotwordEntry(word, weight) for word, weight in DEFAULT_HOTWORDS)
    entries.extend(_parse_hotword_payload(extra))

    by_word: dict[str, tuple[int, int]] = {}
    for idx, entry in enumerate(entries):
        if not entry.word:
            continue
        current = by_word.get(entry.word)
        if current is None or entry.weight > current[0]:
            by_word[entry.word] = (entry.weight, idx)
    return [
        HotwordEntry(word, weight)
        for word, (weight, _idx) in sorted(by_word.items(), key=lambda item: (-item[1][0], item[1][1]))
        if weight > 0
    ]


def hotword_words(entries: list[HotwordEntry]) -> list[str]:
    return [entry.word for entry in entries]


def hotword_payload(entries: list[HotwordEntry]) -> list[dict[str, int | str]]:
    return [{"word": entry.word, "weight": entry.weight} for entry in entries]


def funasr_hotword_text(entries: list[HotwordEntry]) -> str:
    # FunASR hotword resources use "word weight" rows; keep one row per hotword.
    return "\n".join(f"{entry.word} {entry.weight}" for entry in entries)


def qwen_hotword_options(entries: list[HotwordEntry]) -> dict[str, Any]:
    if not entries:
        return {}
    return {
        "hotwords": hotword_payload(entries),
        "hotword": " ".join(hotword_words(entries)),
        "hotword_weights": {entry.word: entry.weight for entry in entries},
    }


def _top_hotword_words(entries: list[HotwordEntry], max_terms: int, max_chars: int) -> list[str]:
    ordered = sorted(entries, key=lambda e: getattr(e, "weight", 0) or 0, reverse=True)
    words: list[str] = []
    total = 0
    for entry in ordered:
        word = str(entry.word or "").strip()
        if not word or word in words:
            continue
        add = len(word) + (1 if words else 0)
        if words and total + add > max_chars:
            break
        words.append(word)
        total += add
        if len(words) >= max_terms:
            break
    return words


def qwen_hotword_prompt(entries: list[HotwordEntry], *, mode: str | None = None) -> str:
    """Qwen/Whisper prompt 是上下文续写而非指令：默认一句自然场景句（少词无权重），可切词表或关闭。"""
    resolved_mode = (mode or os.getenv("QWEN_HOTWORD_PROMPT_MODE", "scene")).strip().lower()
    if resolved_mode in ("off", "none", "0", "false") or not entries:
        return ""
    if resolved_mode != "terms":
        custom = (os.getenv("QWEN_HOTWORD_SCENE_TEXT") or "").strip()
        if custom:
            return custom[:240]
        try:
            scene_max_terms = max(1, int(os.getenv("QWEN_HOTWORD_SCENE_MAX_TERMS", "8") or 8))
        except ValueError:
            scene_max_terms = 8
        try:
            scene_max_chars = max(20, int(os.getenv("QWEN_HOTWORD_SCENE_MAX_CHARS", "120") or 120))
        except ValueError:
            scene_max_chars = 120
        words = _top_hotword_words(entries, scene_max_terms, scene_max_chars)
        if not words:
            return ""
        return f"以下是一段中文会议录音，讨论内容与{'、'.join(words)}等行业话题相关。"

    try:
        max_terms = max(1, int(os.getenv("QWEN_HOTWORD_PROMPT_MAX_TERMS", "30") or 30))
    except ValueError:
        max_terms = 30
    try:
        max_chars = max(20, int(os.getenv("QWEN_HOTWORD_PROMPT_MAX_CHARS", "160") or 160))
    except ValueError:
        max_chars = 160
    words = _top_hotword_words(entries, max_terms, max_chars)
    if not words:
        return ""
    return "会议领域术语：" + "、".join(words)
