"""Pure helpers for realtime transcript commit decisions."""
from __future__ import annotations

import os
import re
from typing import Any, Final

# 强终结标点（句号/问号/感叹号/分号/省略号）。逗号不在内 —— 逗号后面通常还会续讲。
# 用于"上一段已成完整句子，下一段开新行"的截断判定，避免单个 transcript 行
# 累积成几百字的长卡片（详见 m_131 实时阶段流式累积复读案例）。
_HARD_TERMINATOR_PUNCT = frozenset("。！？；…!?;")
_CONTINUATION_END_PUNCT = frozenset("，,、：:（([{《「『")
_CONTINUATION_START_PUNCT = frozenset("，,、：:）)]}》」』")
_CONTINUATION_PREFIXES = (
    "的", "地", "得", "了", "着", "过",
    "和", "与", "及", "以及", "并", "并且", "而且",
    "但是", "但", "所以", "因此", "因为", "如果", "那么",
    "然后", "同时", "继续", "再", "也", "就", "都", "还",
    "要", "把", "被", "对", "在", "从", "向", "给", "为",
    "让", "由", "到", "或", "或者",
)
_ASR_WEAK_TERMINATOR_BRIDGES = (
    (("掘进", "绝境", "绝镜"), ("头", "头前", "头面")),
)

# 同一卡片软长度上限：单个 transcript 行字数达到此阈值后强制开新行。200 中文字
# 约相当于一段较完整的发言；超过此值再继续 append 会让前端列表中的卡片过长，
# 也增加被流式 ASR 复读"撑爆"的风险。
_SOFT_MAX_CONTENT_LENGTH = 200

# Qwen3-ASR 在每个流式 ASR 窗口（~6s）的输出几乎都以「。」结尾——这是它训练
# 时学到的"输出一句话要加句号"，并不真的代表说话人停顿。如果对此一刀切地
# 拒绝合并，同一个人连续讲话时每 6s 就被开一张新卡片（m_132 实测：spk_1 单人
# 5 分钟内 60+ 行，平均 10~30 字）。
#
# 因此把"句末标点拒合并"放宽为"软"规则：仅当卡片已经足够长 + 真实停顿足够长
# 时才把句号当真。这两个阈值都可被环境变量覆盖。


# ── 标点归一化 ───────────────────────────────────────────────────────────────
# Qwen3-ASR 重转 / FunASR 标点恢复 / 流式 chunk 拼接三条链路叠加后，偶尔会在
# 卡片开头留下悬空标点（「，没毛病」「。结束会议」）或把标点叠成「，，，」「，。」。
# 这些都不是说话内容，需要在写库前统一清理。括号 / 引号等成对符号不在处理范围内，
# 避免破坏配对。
_NORMALIZE_HARD_TERMINATORS: Final = "。！？；…!?;"
# 参与「连续重复折叠」的标点（含全角 / 半角）。
_NORMALIZE_DEDUP_CHARS: Final = "。．.！!？?；;，,、：:…"
# 卡片开头需要剥掉的悬空标点 / 空白。
_LEADING_DANGLING_PUNCT: Final = "，,、。．.！!？?；;：:…〜~ \t\u3000"

_PUNCT_RUN_RE = re.compile(r"[。．.！!？?；;，,、：:…]{2,}")


def _reduce_punct_run(match: "re.Match[str]") -> str:
    """把一串连续标点折叠成一个：优先保留最后一个强终结标点，否则保留首个。"""
    run = match.group(0)
    for ch in reversed(run):
        if ch in _NORMALIZE_HARD_TERMINATORS:
            return ch
    return run[0]


def normalize_punctuation(text: Any) -> str:
    """清理 ASR / 标点恢复 / Qwen 重转链路留下的标点瑕疵。

    1. 折叠连续重复标点：「，，」→「，」、「，。」/「。，」→「。」、「。。」→「。」；
    2. 去掉卡片开头的悬空标点：「，没毛病」→「没毛病」、「。结束」→「结束」。

    成对符号（括号 / 引号）不参与处理，避免破坏配对。任何输入都安全返回 ``str``。
    """
    s = ("" if text is None else str(text)).strip()
    if not s:
        return ""
    s = _PUNCT_RUN_RE.sub(_reduce_punct_run, s)
    s = s.lstrip(_LEADING_DANGLING_PUNCT)
    return s.strip()


def _int_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def parse_merge_max_gap_ms(raw: Any, default: int = 3000) -> int:
    """解析 ``REALTIME_MERGE_MAX_GAP_MS`` 并把异常值兜底成默认值。

    历史实现把 ``<= 0`` 解释为"不限制 gap"（赋值为 ``10**9``），导致同一发言人
    跨任意长静默都会被错误合并到同一张卡片（休会 10 分钟后继续说话也会粘连）。
    这违反"卡片 = 一段连续发言"的用户预期，且配置 0 / 负值大概率是误填——
    这里统一退回 :data:`default`（默认 3000ms）。
    """
    if raw is None:
        return default
    text = str(raw).strip()
    if not text:
        return default
    try:
        value = int(text)
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return value


def is_strict_speaker_commit() -> bool:
    """是否启用「仅 diarize 成功后才落库/上卡片」严格模式。"""
    raw = (os.getenv("REALTIME_STRICT_SPEAKER_COMMIT") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def defer_max_retries() -> int:
    """defer 超限阈值；0 表示无限 defer（严格模式默认）。"""
    return _int_env("REALTIME_DEFER_MAX_RETRIES", 0)


def should_fallback_to_default_speaker(
    items_snapshot: list[dict[str, Any]],
    *,
    max_defer_retries: int = 2,
) -> bool:
    """cam++ 失败时是否应直接走 default speaker 兜底。

    严格模式（``REALTIME_STRICT_SPEAKER_COMMIT=1``）下恒为 ``False``，永不兜底。

    非严格模式：只要 ``items_snapshot`` 里有任意一条已经被 defer 过的
    （``_defer_count >= max_defer_retries - 1``），说明再 defer 一次就要被
    ``_MAX_DEFER_RETRIES`` 丢弃了，必须立刻 fallback 落库保住内容。
    """
    if is_strict_speaker_commit():
        return False
    if not items_snapshot:
        return False
    threshold = max(0, int(max_defer_retries) - 1)
    max_defer = max((int(item.get("_defer_count") or 0) for item in items_snapshot), default=0)
    return max_defer >= threshold


def should_update_canonical(
    last_seen_ms: Any,
    seg_end_ms: Any,
) -> bool:
    """判定当前 segment 是否应当再次更新 canonical speaker embedding。

    ``_trigger_enrich`` 现在采用最低 30s 的滑窗给 cam++ 提供足够样本，这意味着
    同一段历史音频会在多次 enrich 中重复进入 :func:`_resolve_canonical_speakers`：

    旧实现里每次匹配都会做一次 EMA blend，让同一段嗓音被叠加 N 次，反而让 canonical
    embedding 锁死在旧段上、压制真实新样本的影响。

    我们用 ``last_seen_ms`` 作为"已处理边界"做幂等守卫——只有当 ``seg_end_ms``
    严格**晚于** canonical 当前 ``last_seen_ms`` 时才允许更新；否则视为旧段重复
    扫描，跳过 EMA / sample_count 累加。
    """
    try:
        last = int(last_seen_ms or 0)
    except (TypeError, ValueError):
        last = 0
    try:
        end = int(seg_end_ms or 0)
    except (TypeError, ValueError):
        end = 0
    return end > last


def _terminator_split_min_len() -> int:
    """卡片字数低于此值时，即使尾部是句号也允许继续合并。"""
    return max(0, _int_env("REALTIME_TERMINATOR_SPLIT_MIN_LEN", 80))


def _terminator_split_min_gap_ms() -> int:
    """卡片尾部是句号、且距下一段时间间隔小于此值时，仍然合并。"""
    return max(0, _int_env("REALTIME_TERMINATOR_SPLIT_MIN_GAP_MS", 1200))


def _incomplete_sentence_gap_ms() -> int:
    """未完整句允许跨越的软时间窗口。"""
    return max(0, _int_env("REALTIME_INCOMPLETE_SENTENCE_GAP_MS", 8000))


def _hard_gap_ms() -> int:
    """实时卡片合并硬静默上限，超过后即使未完整句也断开。"""
    return max(0, _int_env("REALTIME_CARD_HARD_GAP_MS", 12000))


def _soft_max_content_length() -> int:
    return max(1, _int_env("REALTIME_CARD_SOFT_MAX_CHARS", _SOFT_MAX_CONTENT_LENGTH))


def _hard_max_content_length() -> int:
    return max(_soft_max_content_length(), _int_env("REALTIME_CARD_HARD_MAX_CHARS", 400))


def _content_length(content: Any) -> int:
    text = "" if content is None else str(content)
    return len(text)


def _ends_with_hard_terminator(content: Any) -> bool:
    text = "" if content is None else str(content).rstrip()
    if not text:
        return False
    return text[-1] in _HARD_TERMINATOR_PUNCT


def _ends_like_continuation(content: Any) -> bool:
    text = "" if content is None else str(content).rstrip()
    return bool(text) and text[-1] in _CONTINUATION_END_PUNCT


def _starts_like_continuation(content: Any) -> bool:
    text = "" if content is None else str(content).lstrip()
    if not text:
        return False
    if text[0] in _CONTINUATION_START_PUNCT:
        return True
    return any(text.startswith(prefix) for prefix in _CONTINUATION_PREFIXES)


def has_asr_weak_terminator_bridge(left: Any, right: Any) -> bool:
    left_core = ("" if left is None else str(left)).rstrip().rstrip("".join(_HARD_TERMINATOR_PUNCT))
    right_core = ("" if right is None else str(right)).lstrip()
    if not left_core or not right_core:
        return False
    return any(
        left_core.endswith(left_suffix) and right_core.startswith(right_prefix)
        for left_suffixes, right_prefixes in _ASR_WEAK_TERMINATOR_BRIDGES
        for left_suffix in left_suffixes
        for right_prefix in right_prefixes
    )


def strip_asr_weak_terminator(left: Any, right: Any) -> str:
    text = "" if left is None else str(left)
    if has_asr_weak_terminator_bridge(text, right):
        return text.rstrip().rstrip("".join(_HARD_TERMINATOR_PUNCT))
    return text


def _looks_sentence_incomplete(left: Any, right: Any) -> bool:
    left_text = "" if left is None else str(left).strip()
    right_text = "" if right is None else str(right).strip()
    if not left_text or not right_text:
        return False
    if _ends_like_continuation(left_text):
        return True
    if not _ends_with_hard_terminator(left_text):
        return True
    if has_asr_weak_terminator_bridge(left_text, right_text):
        return True
    return _starts_like_continuation(right_text)


def can_append_transcript(
    base: Any,
    next_piece: dict[str, Any],
    *,
    merge_max_gap_ms: int,
    has_boundary_between: bool,
) -> bool:
    """Return True when the next piece should merge into the current card.

    Merge conditions (ALL must be true):
    1. base exists
    2. same speaker_id (both must be real canonical IDs, never "pending")
    3. same is_highlight flag
    4. no focus boundary between them
    5. time gap ≤ merge_max_gap_ms (default 3 000 ms)，或未完整句命中软时间窗口
    6. base 的 content 还没达到软长度上限；未完整句只受硬长度上限保护
    7. base 的 content 末尾若是强终结标点，**且** 已经积累足够字数 / 真实停顿
       足够长，才视为"一句完整发言已完成"开新行；否则当成 Qwen3-ASR 习惯性
       加句号继续合并（m_132 修复，详见模块顶 docstring）
    """
    if base is None:
        return False
    base_speaker_id = str(getattr(base, "speaker_id", "") or "").strip()
    next_speaker_id = str(next_piece.get("speaker_id") or "").strip()
    if not base_speaker_id or not next_speaker_id:
        return False
    if base_speaker_id != next_speaker_id:
        return False
    if bool(getattr(base, "is_highlight", False)) != bool(next_piece.get("is_highlight")):
        return False
    if has_boundary_between:
        return False
    gap_ms = int(next_piece.get("start_ms") or 0) - int(
        getattr(base, "end_ms", 0) or getattr(base, "start_ms", 0) or 0
    )
    if gap_ms > merge_max_gap_ms:
        if gap_ms > _hard_gap_ms():
            return False
    base_content = getattr(base, "content", None)
    next_content = next_piece.get("content")
    sentence_incomplete = _looks_sentence_incomplete(base_content, next_content)
    base_len = _content_length(base_content)
    joined_len = base_len + _content_length(next_content)
    if joined_len > _hard_max_content_length():
        return False
    if base_len >= _soft_max_content_length() and not sentence_incomplete:
        return False
    if gap_ms > merge_max_gap_ms:
        return sentence_incomplete and gap_ms <= _incomplete_sentence_gap_ms()
    if _ends_with_hard_terminator(base_content):
        terminator_min_len = _terminator_split_min_len()
        terminator_min_gap = _terminator_split_min_gap_ms()
        # 短卡片 + 短停顿 → 视为 Qwen-ASR 习惯性加的句号，继续合并。
        if base_len < terminator_min_len and gap_ms < terminator_min_gap:
            return True
        if sentence_incomplete and gap_ms <= _incomplete_sentence_gap_ms():
            return True
        return False
    return True
