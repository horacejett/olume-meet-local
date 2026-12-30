"""Summary provider registry and adapter."""
from __future__ import annotations

import json
import logging
import os
import re
from abc import ABC, abstractmethod
from typing import Any
from urllib import error, request

from services.transcript_chunker import build_transcript_chunks

logger = logging.getLogger(__name__)


def _post_json(url: str, payload: dict[str, Any], timeout: int = 90, retries: int = 2) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(1 + retries):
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
        except error.HTTPError as e:
            detail = str(e)
            err_obj: dict[str, Any] | None = None
            try:
                body_raw = e.read().decode("utf-8", errors="replace")
                if body_raw.strip().startswith("{"):
                    err_obj = json.loads(body_raw)
                    detail = str(err_obj.get("error") or detail)
            except Exception:
                err_obj = None
            # 总结服务在质量门禁场景会以 422 返回完整 all/quality；有内容时交给上层软处理。
            if e.code == 422 and isinstance(err_obj, dict) and (
                isinstance(err_obj.get("all"), dict) or isinstance(err_obj.get("summary"), dict)
            ):
                logger.warning("总结服务返回 422，但响应含总结内容，继续解析: %s", detail)
                return err_obj
            logger.warning("总结服务 HTTP 错误 %s: %s", e.code, detail)
            raise RuntimeError(detail) from e
        except (TimeoutError, OSError) as e:
            last_err = e
            if attempt < retries:
                wait = 5 * (attempt + 1)
                logger.warning(
                    "总结服务超时 (attempt %d/%d), %ds 后重试: %s",
                    attempt + 1, 1 + retries, wait, e,
                )
                import time
                time.sleep(wait)
            else:
                logger.error("总结服务超时，已耗尽重试次数: %s", e)
    raise last_err or TimeoutError("总结服务超时")


def _extract_json_text(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def _normalize_summary(payload: dict[str, Any], fallback_topic: str) -> dict[str, Any]:
    topic = str(payload.get("topic") or fallback_topic or "会议纪要")
    conclusions = payload.get("conclusions") or []
    decisions = payload.get("decisions") or []
    todos = payload.get("todos") or []
    if not isinstance(conclusions, list):
        conclusions = [str(conclusions)]
    if not isinstance(decisions, list):
        decisions = [str(decisions)]
    if not isinstance(todos, list):
        todos = []
    normalized_todos = []
    for item in todos:
        if isinstance(item, dict):
            normalized_todos.append(
                {
                    "title": str(item.get("title") or "").strip(),
                    "owner": str(item.get("owner") or "").strip(),
                    "deadline": str(item.get("deadline") or "").strip(),
                }
            )
        else:
            normalized_todos.append({"title": str(item).strip(), "owner": "", "deadline": ""})
    normalized_todos = [t for t in normalized_todos if t.get("title")]
    return {
        "topic": topic,
        "conclusions": [str(x).strip() for x in conclusions if str(x).strip()],
        "decisions": [str(x).strip() for x in decisions if str(x).strip()],
        "todos": normalized_todos,
    }


def _summary_has_content(summary: dict[str, Any] | None) -> bool:
    if not isinstance(summary, dict):
        return False
    if any(str(item).strip() for item in (summary.get("conclusions") or [])):
        return True
    if any(str(item).strip() for item in (summary.get("decisions") or [])):
        return True
    for item in summary.get("todos") or []:
        if isinstance(item, dict) and str(item.get("title") or "").strip():
            return True
        if not isinstance(item, dict) and str(item).strip():
            return True
    return False


def _merge_text_items(primary: list[str], required: list[str]) -> list[str]:
    merged: list[str] = []
    for item in list(primary) + list(required):
        text = str(item or "").strip()
        if text and text not in merged:
            merged.append(text)
    return merged


def build_fallback_focus_summary(all_summary: dict[str, Any]) -> dict[str, Any]:
    """Build focus summary fallback without mixing conclusion and decision fields."""
    if not isinstance(all_summary, dict):
        all_summary = {}
    return {
        "topic": str(all_summary.get("topic") or ""),
        "conclusions": (all_summary.get("conclusions") or [])[:2],
        "decisions": (all_summary.get("decisions") or [])[:2],
        "todos": (all_summary.get("todos") or [])[:3],
    }


class SummaryProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def summarize(
        self,
        title: str,
        transcript_rows: list[dict],
        focus_rows: list[dict],
        focus_transcript_rows: list[dict] | None = None,
        summary_template: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError


class HttpSummaryProvider(SummaryProvider):
    @property
    def name(self) -> str:
        return "http"

    def summarize(
        self,
        title: str,
        transcript_rows: list[dict],
        focus_rows: list[dict],
        focus_transcript_rows: list[dict] | None = None,
        summary_template: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        endpoint = (os.getenv("SUMMARY_HTTP_ENDPOINT") or "http://127.0.0.1:8001/summary").strip()
        timeout_sec = int(os.getenv("SUMMARY_HTTP_TIMEOUT_SEC") or "600")
        payload = {
            "title": title,
            "transcripts": transcript_rows,
            "focusSegments": focus_rows,
            "focusTranscripts": focus_transcript_rows or [],
        }
        if summary_template:
            payload["summaryTemplate"] = summary_template
        data = _post_json(endpoint, payload, timeout=timeout_sec)
        upstream_provider = str(data.get("provider") or self.name).strip().lower()
        if upstream_provider in {"mock", "mock_fallback"}:
            raise ValueError("总结模型上游返回了Mock数据，必须使用真实大模型")

        quality = data.get("quality") if isinstance(data.get("quality"), dict) else {}
        all_part = data.get("all") or data.get("summary") or {}
        if not all_part and "choices" in data:
            content = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            all_part = _extract_json_text(content) or {}
        all_summary = _normalize_summary(all_part if isinstance(all_part, dict) else {}, title)
        if not _summary_has_content(all_summary):
            quality_issues = quality.get("issues") if isinstance(quality.get("issues"), list) else []
            detail = ", ".join(str(item) for item in quality_issues) or "empty_final_summary"
            explanations = {
                "no_valid_evidence": "逐字稿中没有可归纳的有效发言内容（录音可能为静音、噪声或无清晰人声）",
                "empty_final_summary": "模型未生成有效的纪要结论或事项",
            }
            friendly = "；".join(explanations.get(str(item), str(item)) for item in quality_issues) if quality_issues else explanations["empty_final_summary"]
            raise RuntimeError(f"会议总结需要人工核查：{friendly}（{detail}）")
        if quality.get("status") and quality.get("status") != "passed":
            logger.warning(
                "总结质量门禁为 %s，issues=%s；因已有可用内容仍继续保存",
                quality.get("status"),
                quality.get("issues"),
            )

        focus_part = data.get("focus")
        focus_summary = _normalize_summary(focus_part, title) if isinstance(focus_part, dict) else None
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        metadata = dict(metadata)
        metadata["quality"] = quality
        return {"all": all_summary, "focus": focus_summary, "metadata": metadata}


_PROVIDER_REGISTRY: dict[str, type[SummaryProvider]] = {
    "http": HttpSummaryProvider,
}


def register_summary_provider(name: str, provider_cls: type[SummaryProvider]) -> None:
    _PROVIDER_REGISTRY[name.strip().lower()] = provider_cls


def create_summary_provider() -> SummaryProvider:
    provider_name = (os.getenv("SUMMARY_PROVIDER") or "http").strip().lower()
    provider_cls = _PROVIDER_REGISTRY.get(provider_name)
    if not provider_cls:
        raise ValueError(f"不支持的总结Provider: {provider_name}，请使用 http 并确保服务可用")
    return provider_cls()


def call_summary_provider(
    title: str,
    transcript_rows: list[dict],
    focus_rows: list[dict],
    focus_transcript_rows: list[dict] | None = None,
    summary_template: dict[str, Any] | None = None,
) -> dict[str, Any]:
    provider = create_summary_provider()
    result = provider.summarize(title, transcript_rows, focus_rows, focus_transcript_rows, summary_template)
    all_summary = result.get("all")
    if not isinstance(all_summary, dict) or not all_summary:
        raise RuntimeError("总结模型返回空结果，请检查服务状态")
    return {
        "provider": provider.name,
        "all": _normalize_summary(all_summary, title),
        "focus": _normalize_summary(result["focus"], title) if isinstance(result.get("focus"), dict) else None,
        "metadata": result.get("metadata") if isinstance(result.get("metadata"), dict) else {},
    }


# ---------------------------------------------------------------------------
# 分组纪要（按部门/发言人分组）：单次优先，超上下文时 map-reduce 归并
# ---------------------------------------------------------------------------


def _grouped_endpoint() -> str:
    """由 SUMMARY_HTTP_ENDPOINT 推导 /summary_grouped 端点。"""
    endpoint = (os.getenv("SUMMARY_GROUPED_ENDPOINT") or "").strip()
    if endpoint:
        return endpoint
    base = (os.getenv("SUMMARY_HTTP_ENDPOINT") or "http://127.0.0.1:8001/summary").strip()
    if base.endswith("/summary"):
        return base[: -len("/summary")] + "/summary_grouped"
    return base.rstrip("/") + "/summary_grouped"


def _transcript_rows_char_count(rows: list[dict]) -> int:
    total = 0
    for row in rows:
        if isinstance(row, dict):
            total += len(str(row.get("content") or row.get("text") or ""))
        else:
            total += len(str(row))
    return total


def _normalize_grouped(payload: dict[str, Any] | None, title: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        payload = {}

    def _clean(items: Any) -> list[str]:
        out: list[str] = []
        for item in items or []:
            text = str(item or "").strip()
            if text:
                out.append(text)
        return out

    sections: list[dict[str, Any]] = []
    for sec in payload.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        department = str(sec.get("department") or "").strip()
        speaker = str(sec.get("speaker") or "").strip()
        points = _clean(sec.get("points") or sec.get("items"))
        if not (department or speaker or points):
            continue
        sections.append({"department": department, "speaker": speaker, "points": points})

    arrangements: list[dict[str, Any]] = []
    for arr in payload.get("arrangements") or []:
        if not isinstance(arr, dict):
            continue
        speaker = str(arr.get("speaker") or "").strip()
        department = str(arr.get("department") or "").strip()
        items = _clean(arr.get("items") or arr.get("points"))
        if not (speaker or items):
            continue
        arrangements.append({"speaker": speaker, "department": department, "items": items})

    return {
        "topic": str(payload.get("topic") or title or "会议纪要").strip(),
        "participants": str(payload.get("participants") or "").strip(),
        "recorder": str(payload.get("recorder") or "").strip(),
        "sections": sections,
        "arrangements": arrangements,
    }


def _merge_participants(existing: list[str], raw: str) -> list[str]:
    for part in re.split(r"[、,，;；\s]+", raw or ""):
        name = part.strip()
        if name and name not in existing:
            existing.append(name)
    return existing


def _merge_grouped_results(results: list[dict[str, Any]], title: str) -> dict[str, Any]:
    """按发言人为 key 归并各分块的分组结果，不丢内容。"""
    topic = ""
    recorder = ""
    participants: list[str] = []
    section_order: list[str] = []
    section_map: dict[str, dict[str, Any]] = {}
    arr_order: list[str] = []
    arr_map: dict[str, dict[str, Any]] = {}

    for res in results:
        if not isinstance(res, dict):
            continue
        if not topic and res.get("topic"):
            topic = str(res["topic"]).strip()
        if not recorder and res.get("recorder"):
            recorder = str(res["recorder"]).strip()
        _merge_participants(participants, str(res.get("participants") or ""))

        for sec in res.get("sections") or []:
            speaker = str(sec.get("speaker") or "").strip()
            department = str(sec.get("department") or "").strip()
            key = speaker or department
            if not key:
                continue
            if key not in section_map:
                section_map[key] = {"department": department, "speaker": speaker, "points": []}
                section_order.append(key)
            entry = section_map[key]
            if not entry["department"] and department:
                entry["department"] = department
            entry["points"] = _merge_text_items(entry["points"], sec.get("points") or [])

        for arr in res.get("arrangements") or []:
            speaker = str(arr.get("speaker") or "").strip()
            department = str(arr.get("department") or "").strip()
            key = speaker or department
            if not key:
                continue
            if key not in arr_map:
                arr_map[key] = {"speaker": speaker, "department": department, "items": []}
                arr_order.append(key)
            entry = arr_map[key]
            if not entry["department"] and department:
                entry["department"] = department
            entry["items"] = _merge_text_items(entry["items"], arr.get("items") or [])

    return {
        "topic": topic or title,
        "participants": "、".join(participants),
        "recorder": recorder,
        "sections": [section_map[k] for k in section_order],
        "arrangements": [arr_map[k] for k in arr_order],
    }


def call_grouped_summary(
    title: str,
    transcript_rows: list[dict],
    summary_template: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """生成按部门/发言人分组的结构化纪要。

    - 转录字符数未超上限时单次调用（分组质量最好）；
    - 超限时切块逐块抽取（map），再按发言人 key 规则归并（reduce），不截断、不丢内容。
    """
    endpoint = _grouped_endpoint()
    timeout_sec = int(os.getenv("SUMMARY_HTTP_TIMEOUT_SEC") or "600")
    max_chars = int(os.getenv("SUMMARY_GROUPED_MAX_CHARS") or "24000")

    if _transcript_rows_char_count(transcript_rows) <= max_chars:
        payload: dict[str, Any] = {"title": title, "transcripts": transcript_rows}
        if summary_template:
            payload["summaryTemplate"] = summary_template
        data = _post_json(endpoint, payload, timeout=timeout_sec)
        grouped = data.get("grouped") if isinstance(data.get("grouped"), dict) else {}
        return _normalize_grouped(grouped, title)

    target_chars = int(os.getenv("SUMMARY_CHUNK_TARGET_CHARS") or os.getenv("SUMMARY_HTTP_CHUNK_CHARS") or 4000)
    chunk_max = int(os.getenv("SUMMARY_CHUNK_MAX_CHARS") or max(target_chars + 200, 6000))
    chunks = build_transcript_chunks(transcript_rows, target_chars=target_chars, max_chars=chunk_max)
    logger.info("分组纪要转录超上限（>%d 字），切分为 %d 块做 map-reduce 归并", max_chars, len(chunks))

    results: list[dict[str, Any]] = []
    for chunk in chunks:
        payload = {"title": title, "transcripts": chunk.rows, "isChunk": True}
        if summary_template:
            payload["summaryTemplate"] = summary_template
        data = _post_json(endpoint, payload, timeout=timeout_sec)
        grouped = data.get("grouped") if isinstance(data.get("grouped"), dict) else {}
        results.append(_normalize_grouped(grouped, title))

    return _merge_grouped_results(results, title)
