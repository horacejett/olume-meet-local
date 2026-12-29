"""SpeakerProfile 1:N 匹配辅助模块.

供 realtime_ws / offline_asr 复用：
- ``load_profiles_for_user(user_id)``  加载全局声纹档案（跨账号共享）；仅当
  ``user_id`` 对应用户的 ``VoiceprintSetting.auto_label_enabled`` 为 False 时返回空
- ``match_embedding(emb, profiles)``    1:N 余弦匹配
- ``is_default_speaker_name(name)``     判断是否仍为系统占位名（避免覆盖人工命名）
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from services.realtime_speaker import _cosine_similarity, _embedding_list

logger = logging.getLogger(__name__)


# 阈值与 ``MeetingSpeaker`` 内的 0.45 / 0.68 拉开间距，要求高于会内合并阈值，
# 因为 SpeakerProfile 是跨会议的"权威身份"，不容易误判。
DEFAULT_PROFILE_MATCH_THRESHOLD = float(os.getenv("SPEAKER_PROFILE_MATCH_THRESHOLD", "0.55"))


# 系统占位发言人名：
# - 历史格式 ``发言人A/B`` （以及裸 ``发言人``）；
# - 当前格式：天干 ``甲乙丙丁戊己庚辛壬癸``（超过 10 人时形如 ``甲2``）。
# 命中预录声纹后会被替换为真实姓名，因此这些占位名都视为"可被真名覆盖"。
_DEFAULT_NAME_RE = re.compile(r"^(?:发言人\s*[A-Za-z甲乙丙丁戊己庚辛壬癸]?|[甲乙丙丁戊己庚辛壬癸]\d*)$")


def is_default_speaker_name(name: str | None) -> bool:
    """判断是否仍为系统占位发言人名（``发言人A/B`` 或天干 ``甲乙丙丁…``）。"""
    if not name:
        return True
    text = str(name).strip()
    if not text:
        return True
    return bool(_DEFAULT_NAME_RE.match(text))


@dataclass
class ProfileState:
    """轻量化的声纹档案状态（不持有 ORM 对象，便于跨线程使用）."""

    profile_id: int
    name: str
    embedding: list[float]


def load_profiles_for_user(
    user_id: int | None,
    *,
    require_auto_label: bool = True,
) -> list[ProfileState]:
    """加载全局声纹档案列表（不区分注册账号）。

    - ``require_auto_label=True``：当 ``user_id`` 对应用户的
      ``VoiceprintSetting.auto_label_enabled`` 为 False 时返回空列表，表示该用户
      的会议不做自动标注；档案池本身仍跨账号共享。
    - 没有 embedding 的档案会被跳过。
    """
    if not user_id:
        return []

    # 延迟导入，避免在脚本/服务启动早期触发 SQLAlchemy 上下文问题。
    from models.voiceprint_setting import SpeakerProfile, VoiceprintSetting

    if require_auto_label:
        setting = VoiceprintSetting.query.filter_by(user_id=int(user_id)).first()
        if setting is not None and not bool(setting.auto_label_enabled):
            return []

    rows = SpeakerProfile.query.filter(SpeakerProfile.cloud_speak_id.is_(None)).order_by(SpeakerProfile.id.asc()).all()
    states: list[ProfileState] = []
    for row in rows:
        emb = _embedding_list(row.embedding)
        if not emb:
            continue
        states.append(
            ProfileState(
                profile_id=int(row.id),
                name=str(row.name or "").strip(),
                embedding=emb,
            )
        )
    return states


def match_embedding(
    embedding: list[float] | Any,
    profiles: list[ProfileState],
    *,
    threshold: float = DEFAULT_PROFILE_MATCH_THRESHOLD,
) -> tuple[ProfileState | None, float]:
    """1:N 余弦匹配。无 embedding / 无候选 / 低于阈值时返回 ``(None, best_score)``。"""
    emb = _embedding_list(embedding)
    if not emb or not profiles:
        return None, -1.0

    best_state: ProfileState | None = None
    best_score = -1.0
    for profile in profiles:
        if not profile.embedding:
            continue
        score = _cosine_similarity(profile.embedding, emb)
        if score > best_score:
            best_score = score
            best_state = profile

    if best_state is not None and best_score >= threshold:
        return best_state, best_score
    return None, best_score


def _read_audio_bytes(audio_source: str | None) -> tuple[bytes | None, str]:
    """读取本地音频文件为字节。返回 (raw_bytes, format_ext)。"""
    if not audio_source or not os.path.isfile(audio_source):
        return None, ""
    try:
        with open(audio_source, "rb") as f:
            raw = f.read()
    except OSError:
        return None, ""
    ext = os.path.splitext(audio_source)[1].lstrip(".").lower()
    return raw, ext


def apply_speaker_profiles_to_offline_rows(
    rows: list[dict[str, Any]],
    *,
    user_id: int,
    audio_source: str | None = None,
) -> dict[str, Any]:
    """对离线 ASR 标准化后的 rows 做 SpeakerProfile 1:N 匹配并就地改名。

    - 按 ``speaker_id`` 分组，每组优先使用 row 自带 ``spk_embedding``；
      若都没有，则用 ffmpeg 把 ``audio_source`` 切出该组最长片段送
      ``extract_speaker_embedding`` 兜底（仅当 audio_source 是本地文件时）。
    - 命中后把同组所有 row 的 ``speaker`` 字段统一替换为 ``profile.name``。
    - 一个档案最多被绑定到一个 ``speaker_id``，避免人名重复。

    返回 ``{"matched": int, "groups": int, "errors": [...]}`` 用于日志/诊断。
    """
    diagnostics: dict[str, Any] = {"matched": 0, "groups": 0, "errors": []}
    if not rows or not user_id:
        return diagnostics

    profiles = load_profiles_for_user(user_id)
    if not profiles:
        return diagnostics

    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        speaker_id = str(row.get("speaker_id") or "").strip()
        if not speaker_id:
            continue
        groups.setdefault(speaker_id, []).append(row)
    diagnostics["groups"] = len(groups)
    if not groups:
        return diagnostics

    audio_raw, audio_ext = _read_audio_bytes(audio_source)
    full_wav: bytes | None = None
    used_profile_ids: set[int] = set()

    def _group_embedding(group_rows: list[dict[str, Any]]) -> list[float]:
        """优先使用 row 自带 embedding；否则用最长片段切片提取一次。"""
        for row in group_rows:
            emb = _embedding_list(row.get("spk_embedding"))
            if emb:
                return emb
        nonlocal full_wav
        if not audio_raw:
            return []
        try:
            from services.realtime_asr import (
                convert_full_and_trim,
                slice_wav_by_ms,
                wav_duration_ms,
            )
            from services.realtime_speaker import (
                SpeakerEmbeddingError,
                extract_speaker_embedding,
            )
        except Exception as exc:  # pragma: no cover
            diagnostics["errors"].append(f"import_error: {exc}")
            return []

        if full_wav is None:
            try:
                full_wav, _ = convert_full_and_trim(
                    audio_raw,
                    audio_format=audio_ext or None,
                )
            except Exception as exc:
                diagnostics["errors"].append(f"convert_failed: {exc}")
                full_wav = b""
        if not full_wav:
            return []

        total_ms = wav_duration_ms(full_wav)
        if total_ms <= 0:
            return []

        # 选最长 row（>= 1s 优先），用于 embedding 提取。
        longest = max(
            group_rows,
            key=lambda r: int(r.get("end_ms") or 0) - int(r.get("start_ms") or 0),
        )
        rel_s = max(0, min(int(longest.get("start_ms") or 0), total_ms))
        rel_e = max(rel_s, min(int(longest.get("end_ms") or 0), total_ms))
        if rel_e - rel_s < 800:
            return []

        chunk = slice_wav_by_ms(full_wav, rel_s, rel_e)
        if not chunk or len(chunk) < 100:
            return []
        try:
            return extract_speaker_embedding(chunk)
        except SpeakerEmbeddingError as exc:
            diagnostics["errors"].append(f"embedding_failed: {exc}")
            return []
        except Exception as exc:
            diagnostics["errors"].append(f"embedding_error: {exc}")
            return []

    for speaker_id, group_rows in groups.items():
        emb = _group_embedding(group_rows)
        if not emb:
            continue
        candidates = [p for p in profiles if p.profile_id not in used_profile_ids]
        if not candidates:
            break
        matched, score = match_embedding(emb, candidates)
        if matched is None:
            logger.info(
                "[Offline-profile] user=%s speaker_id=%s NO-MATCH best_score=%.3f",
                user_id, speaker_id, score,
            )
            continue
        used_profile_ids.add(matched.profile_id)
        for row in group_rows:
            row["speaker"] = matched.name
        diagnostics["matched"] += 1
        logger.info(
            "[Offline-profile] user=%s speaker_id=%s MATCH→%s (profile_id=%d, score=%.3f, rows=%d)",
            user_id, speaker_id, matched.name, matched.profile_id, score, len(group_rows),
        )

    return diagnostics
