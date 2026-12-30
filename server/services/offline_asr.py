"""Offline ASR provider registry and adapter."""
from __future__ import annotations

import base64
import json
import os
from abc import ABC, abstractmethod
from typing import Any
from urllib import request
from urllib.parse import urlsplit
from urllib.error import HTTPError

from services.asr_hotwords import hotword_payload, load_hotword_entries
from services.realtime_speaker import speaker_label


def _post_json(url: str, payload: dict[str, Any], timeout: int = 30) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    req = request.Request(
        url=url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            if not raw:
                return {}
            return json.loads(raw)
    except HTTPError as e:
        detail = str(e)
        try:
            raw = e.read().decode("utf-8")
            data = json.loads(raw) if raw else {}
            upstream_err = data.get("error") or data.get("message")
            if upstream_err:
                detail = f"离线ASR服务返回 {e.code}: {upstream_err}"
        except Exception:
            pass
        raise RuntimeError(detail) from e


def _format_timestamp(ms: int) -> str:
    total_sec = max(0, ms) // 1000
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    seconds = total_sec % 60
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def _normalize_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for idx, row in enumerate(rows):
        content = str(row.get("content") or row.get("text") or "").strip()
        if not content:
            continue
        start_ms = int(row.get("start_ms") or row.get("startMs") or row.get("offset_ms") or idx * 5000)
        end_ms = int(row.get("end_ms") or row.get("endMs") or (start_ms + 5000))
        spk = row.get("spk")
        if spk is not None:
            spk_int = int(spk)
            speaker_id = f"spk_{spk_int}"
            speaker = speaker_label(spk_int)
        else:
            speaker_id = str(row.get("speaker_id") or row.get("speakerId") or f"spk_local_{idx}")
            speaker = str(row.get("speaker") or speaker_label(idx))
        role = str(row.get("role") or "")
        timestamp = str(row.get("timestamp") or row.get("timestamp_label") or "").strip()
        if not timestamp or timestamp == "00:00":
            timestamp = _format_timestamp(start_ms)
        item = {
            "speaker": speaker,
            "speaker_id": speaker_id,
            "role": role,
            "content": content,
            "timestamp": timestamp,
            "offset_ms": start_ms,
            "start_ms": start_ms,
            "end_ms": max(start_ms, end_ms),
            "qwen_asr_applied": bool(row.get("qwen_asr_applied")),
        }
        # 保留上游可能返回的说话人嵌入向量，用于离线 SpeakerProfile 匹配。
        # 该字段是内部字段，写库时由 task_runner 自行决定是否消费/丢弃。
        spk_emb = row.get("spk_embedding") or row.get("speaker_embedding")
        if spk_emb is not None:
            item["spk_embedding"] = spk_emb
        normalized.append(item)
    return normalized


class OfflineAsrProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def transcribe(
        self,
        meeting_title: str,
        audio_source: str | None,
        *,
        prefer_qwen: bool | None = None,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError


class HttpOfflineAsrProvider(OfflineAsrProvider):
    @property
    def name(self) -> str:
        return "http"

    def transcribe(
        self,
        meeting_title: str,
        audio_source: str | None,
        *,
        prefer_qwen: bool | None = None,
    ) -> list[dict[str, Any]]:
        endpoint = (os.getenv("OFFLINE_ASR_ENDPOINT") or "http://127.0.0.1:10095/asr").strip()
        # Recording-only meetings never call the client-side model warmup.
        # Warm up only a configured local FunASR, after the audio is safe.
        service = urlsplit(os.getenv("LOCAL_OFFLINE_ASR_ENDPOINT") or endpoint)
        if (service.hostname in ("127.0.0.1", "localhost") and
                service.port == int(os.getenv("FUNASR_PORT") or "10095")):
            from services.model_controller import _ensure_offline
            if (warmup := _ensure_offline()).get("status") == "error":
                raise RuntimeError(warmup["error"])
        payload: dict[str, Any] = {"language": "zh", "meeting_title": meeting_title}
        hotwords = hotword_payload(load_hotword_entries())
        if hotwords:
            payload["hotwords"] = hotwords
        # ``prefer_qwen`` 用来给"实时会议 refine"等内部调用方显式关闭 Qwen3-ASR 混合转写，
        # 不污染用户主动上传离线会议的全局开关 ``OFFLINE_ASR_USE_QWEN``。
        # 服务端如果识别此字段，优先级高于环境变量；未识别则回退环境变量行为。
        if prefer_qwen is not None:
            payload["use_qwen"] = bool(prefer_qwen)
        if audio_source and os.path.exists(audio_source):
            file_size = os.path.getsize(audio_source)
            max_inline_mb = int(os.getenv("OFFLINE_ASR_MAX_INLINE_MB") or 20)
            force_base64 = (os.getenv("OFFLINE_ASR_FORCE_BASE64") or "").strip().lower() in {"1", "true", "yes"}
            if force_base64 or file_size <= max_inline_mb * 1024 * 1024:
                with open(audio_source, "rb") as f:
                    payload["audio_base64"] = base64.b64encode(f.read()).decode("utf-8")
                    payload["format"] = os.path.splitext(audio_source)[1].lstrip(".").lower() or "wav"
            else:
                # Large file: avoid huge base64 payload and let ASR service read file path/URL.
                payload["audio_url"] = audio_source
        elif audio_source:
            payload["audio_url"] = audio_source
        timeout = int(os.getenv("OFFLINE_ASR_TIMEOUT_SEC") or "600")
        data = _post_json(endpoint, payload, timeout=timeout)
        upstream_provider = str(data.get("provider") or self.name).strip().lower()
        if upstream_provider in {"mock", "mock_fallback"}:
            raise ValueError("离线ASR上游返回了Mock数据，必须使用真实模型")
        rows = data.get("segments") or data.get("data") or data.get("results") or []
        if not isinstance(rows, list):
            return []
        return _normalize_rows(rows)


_PROVIDER_REGISTRY: dict[str, type[OfflineAsrProvider]] = {
    "http": HttpOfflineAsrProvider,
}


def register_offline_asr_provider(name: str, provider_cls: type[OfflineAsrProvider]) -> None:
    _PROVIDER_REGISTRY[name.strip().lower()] = provider_cls


def create_offline_asr_provider() -> OfflineAsrProvider:
    provider_name = (os.getenv("OFFLINE_ASR_PROVIDER") or "http").strip().lower()
    provider_cls = _PROVIDER_REGISTRY.get(provider_name)
    if not provider_cls:
        raise ValueError(f"不支持的离线ASR Provider: {provider_name}，请使用 http 并确保服务可用")
    return provider_cls()


def call_offline_asr(
    meeting_title: str,
    audio_source: str | None,
    *,
    user_id: int | None = None,
    prefer_qwen: bool | None = None,
) -> dict[str, Any]:
    """调离线 ASR。``prefer_qwen`` 显式覆盖服务端 ``OFFLINE_ASR_USE_QWEN``：

    - ``None``（默认）：服务端按自身环境变量决定是否启用 Qwen3-ASR 混合转写。
    - ``True``：强制使用 Qwen3-ASR 重写（要求服务端已加载 Qwen3-ASR vLLM）。
    - ``False``：强制只用 FunASR paraformer-zh，跳过 Qwen 重写。

    用于把"实时会议 refine"等内部链路与用户主动上传的离线会议彻底解耦——前者通常希望
    用 FunASR 直接出文本，避免 Qwen 在长片段上的语言模型幻听（参见 m_136 的根因分析）。
    """
    provider = create_offline_asr_provider()
    rows = provider.transcribe(meeting_title, audio_source, prefer_qwen=prefer_qwen)
    if not rows:
        raise RuntimeError("离线ASR服务返回空结果，请检查音频文件及ASR服务状态")

    # 当传入 user_id 时，按全局 SpeakerProfile 做 1:N 匹配并把命中的人名回写。
    # user_id 仅用于检查该用户是否启用了 auto_label；档案池跨账号共享。
    # 失败/无档案/关闭开关时静默退化为原始的"发言人A/B"。
    if user_id:
        try:
            from services.speaker_profile_match import (
                apply_speaker_profiles_to_offline_rows,
            )
            apply_speaker_profiles_to_offline_rows(
                rows,
                user_id=int(user_id),
                audio_source=audio_source,
            )
        except Exception as exc:  # pragma: no cover - best-effort
            import logging
            logging.getLogger(__name__).warning(
                "离线声纹档案匹配失败，已退化为默认发言人命名: %s", exc,
            )

    return {"rows": rows, "provider": provider.name}
