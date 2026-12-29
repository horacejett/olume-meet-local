"""Word meeting summary template renderer."""
from __future__ import annotations

import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape
from xml.sax.saxutils import unescape as xml_unescape

from models.meeting import Meeting
from models.meeting_summary import MeetingSummary
from models.summary_template import SummaryTemplate
from models.transcript_segment import TranscriptSegment

PLACEHOLDER_KEYS = (
    "模板名称",
    "模板描述",
    "模板提示词",
    "会议主题",
    "会议日期",
    "地点",
    "参会人",
    "会议内容",
    "核心结论",
    "关键决策",
    "待办事项",
    "完整转录",
)

PLACEHOLDER_DESCRIPTIONS = {
    "模板名称": "当前总结模板名称",
    "模板描述": "当前总结模板说明",
    "模板提示词": "当前总结模板提示词",
    "会议主题": "会议总结主题",
    "会议日期": "会议开始、结束或创建日期",
    "地点": "会议地点，未配置时默认为线上会议",
    "参会人": "转录中识别到的发言人列表",
    "会议内容": "由主题、结论、决策、待办组合出的结构化纪要正文",
    "核心结论": "会议总结中的核心结论列表",
    "关键决策": "会议总结中的关键决策列表",
    "待办事项": "会议总结中的待办事项列表",
    "完整转录": "会议完整转录文本",
}


class SummaryTemplateRenderError(RuntimeError):
    """Raised when template rendering fails."""


def supported_placeholder_options() -> list[dict[str, str]]:
    return [
        {
            "key": key,
            "placeholder": "{" + key + "}",
            "description": PLACEHOLDER_DESCRIPTIONS.get(key, ""),
        }
        for key in PLACEHOLDER_KEYS
    ]


def _placeholder_option(key: str) -> dict[str, str]:
    return {
        "key": key,
        "placeholder": "{" + key + "}",
        "description": PLACEHOLDER_DESCRIPTIONS.get(key, "文档中识别到的自定义占位符"),
    }


def resolve_template_file_path(upload_root: str, template: SummaryTemplate) -> str:
    file_path = (template.template_file_path or "").strip()
    if not file_path.startswith("/uploads/"):
        raise SummaryTemplateRenderError("模板文件不存在")
    full_path = os.path.join(upload_root, file_path[len("/uploads/") :].lstrip("/"))
    if not os.path.isfile(full_path):
        raise SummaryTemplateRenderError("模板文件不存在")
    if not full_path.lower().endswith(".docx"):
        raise SummaryTemplateRenderError("当前仅支持 docx 模板")
    return full_path


def _loads_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _format_lines(items: list[Any]) -> str:
    lines = []
    for idx, item in enumerate(items, start=1):
        text = str(item or "").strip()
        if text:
            lines.append(f"{idx}. {text}")
    return "\n".join(lines)


def _format_todos(items: list[Any]) -> str:
    lines = []
    for idx, item in enumerate(items, start=1):
        if isinstance(item, dict):
            parts = [str(item.get("title") or "").strip()]
            owner = str(item.get("owner") or "").strip()
            deadline = str(item.get("deadline") or "").strip()
            if owner:
                parts.append(f"负责人：{owner}")
            if deadline:
                parts.append(f"截止时间：{deadline}")
            text = "，".join(part for part in parts if part)
        else:
            text = str(item or "").strip()
        if text:
            lines.append(f"{idx}. {text}")
    return "\n".join(lines)


def _format_transcripts(rows: list[TranscriptSegment]) -> str:
    lines = []
    for item in rows:
        speaker = (item.speaker or "发言人").strip()
        content = (item.content or "").strip()
        if content:
            lines.append(f"{speaker}：{content}")
    return "\n".join(lines)


def _extract_speakers(rows: list[TranscriptSegment]) -> str:
    speakers: list[str] = []
    for item in rows:
        speaker = (item.speaker or "").strip()
        if speaker and speaker not in speakers:
            speakers.append(speaker)
    return "、".join(speakers) if speakers else "（自动识别）"


def extract_docx_text_lines(full_path: str, max_chars: int | None = None) -> list[str]:
    namespace = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
    lines: list[str] = []
    total = 0
    with zipfile.ZipFile(full_path, "r") as docx:
        xml_bytes = docx.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    for paragraph in root.findall(".//w:p", namespace):
        texts: list[str] = []
        for node in paragraph.iter():
            if node.tag == f"{{{namespace['w']}}}t" and node.text:
                texts.append(node.text)
            elif node.tag == f"{{{namespace['w']}}}tab":
                texts.append("\t")
        line = "".join(texts).strip()
        if not line:
            continue
        if max_chars is not None and total + len(line) > max_chars:
            remaining = max(0, max_chars - total)
            if remaining > 0:
                lines.append(line[:remaining])
            break
        lines.append(line)
        total += len(line)
    return lines


def extract_docx_preview_text(full_path: str, max_chars: int | None = 6000) -> str:
    content = "\n".join(extract_docx_text_lines(full_path, max_chars=max_chars)).strip()
    if max_chars is not None and len(content) >= max_chars:
        return content + "\n..."
    return content


def _normalize_mapping(item: dict[str, Any]) -> dict[str, Any] | None:
    key = str(item.get("key") or "").strip().strip("{}")
    source_text = str(item.get("sourceText") or item.get("source_text") or item.get("rawText") or "").strip()
    if not key or not source_text:
        return None
    placeholder = str(item.get("placeholder") or f"{{{key}}}").strip()
    if not placeholder.startswith("{"):
        placeholder = "{" + placeholder.strip("{}") + "}"
    try:
        confidence = float(item.get("confidence") or 0)
    except (TypeError, ValueError):
        confidence = 0
    return {
        "key": key,
        "placeholder": placeholder,
        "sourceText": source_text,
        "confidence": max(0, min(1, confidence)),
        "enabled": bool(item.get("enabled", True)),
        "reason": str(item.get("reason") or item.get("description") or "").strip(),
        "supported": True,
    }


def normalize_placeholder_schema(
    mappings: list[dict[str, Any]] | None,
    warnings: list[str] | None = None,
    provider: str = "rules",
) -> dict[str, Any]:
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in mappings or []:
        mapping = _normalize_mapping(item)
        if not mapping:
            continue
        ident = (mapping["key"], mapping["sourceText"])
        if ident in seen:
            continue
        seen.add(ident)
        normalized.append(mapping)
    placeholder_options = supported_placeholder_options()
    known_options = {item["key"] for item in placeholder_options}
    for item in normalized:
        key = item["key"]
        if key not in known_options:
            placeholder_options.append(_placeholder_option(key))
            known_options.add(key)

    return {
        "version": 1,
        "provider": provider,
        "placeholders": placeholder_options,
        "mappings": normalized,
        "warnings": [str(item) for item in (warnings or []) if str(item).strip()],
        "updatedAt": datetime.now().isoformat(),
    }


def rule_based_template_mappings(template_text: str) -> list[dict[str, Any]]:
    mappings: list[dict[str, Any]] = []
    text = template_text or ""
    for match in re.finditer(r"(?<!\{)\{([^{}\s][^{}]{0,60}?)\}(?!\})", text):
        key = match.group(1).strip()
        token = "{" + key + "}"
        mappings.append({
            "key": key,
            "placeholder": token,
            "sourceText": token,
            "confidence": 1,
            "enabled": False,
            "reason": "模板中已存在该占位符" if key in PLACEHOLDER_KEYS else "文档中已存在自定义占位符",
        })

    label_to_key = [
        ("主题", "会议主题"),
        ("会议主题", "会议主题"),
        ("时间", "会议日期"),
        ("日期", "会议日期"),
        ("地点", "地点"),
        ("参会人员", "参会人"),
        ("参会人", "参会人"),
        ("参会部门", "参会人"),
        ("会议内容", "会议内容"),
        ("内容", "会议内容"),
        ("核心结论", "核心结论"),
        ("关键决策", "关键决策"),
        ("待办事项", "待办事项"),
    ]
    labels = [label for label, _ in label_to_key] + ["地点", "记录人"]
    label_pattern = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))

    for label, key in label_to_key:
        pattern = rf"{re.escape(label)}[：:\s]+(.+?)(?=(?:{label_pattern})[：:\s]+|$)"
        for match in re.finditer(pattern, text, flags=re.S):
            value = match.group(1).strip()
            if value and value != "{" + key + "}":
                mappings.append({
                    "key": key,
                    "placeholder": "{" + key + "}",
                    "sourceText": value,
                    "confidence": 0.72,
                    "enabled": True,
                    "reason": f"根据“{label}”标签规则识别",
                })

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for label, key in label_to_key:
            match = re.match(rf"^{re.escape(label)}[：:\s]+(.+)$", line)
            if match:
                value = match.group(1).strip()
                if value and value != "{" + key + "}":
                    mappings.append({
                        "key": key,
                        "placeholder": "{" + key + "}",
                        "sourceText": value,
                        "confidence": 0.72,
                        "enabled": True,
                        "reason": f"根据“{label}”标签规则识别",
                    })
                break
    return normalize_placeholder_schema(mappings, provider="rules")["mappings"]


def rewrite_docx_with_placeholders(source_path: str, target_path: str, mappings: list[dict[str, Any]]) -> int:
    replacements: list[tuple[str, str]] = []
    for item in mappings or []:
        mapping = _normalize_mapping(item)
        if not mapping or not mapping.get("enabled"):
            continue
        source_text = mapping["sourceText"]
        placeholder = mapping["placeholder"]
        if source_text == placeholder:
            continue
        replacements.append((source_text, placeholder))

    text_node_pattern = re.compile(r"(<w:t\b[^>]*>)(.*?)(</w:t>)", re.S)
    run_pattern = re.compile(r"<w:r\b[\s\S]*?</w:r>")
    paragraph_pattern = re.compile(r"<w:p\b[\s\S]*?</w:p>")

    def paragraph_text(paragraph_xml: str) -> str:
        return "".join(xml_unescape(match.group(2)) for match in text_node_pattern.finditer(paragraph_xml))

    def replace_text_nodes(paragraph_xml: str, next_text: str) -> str:
        """Replace paragraph visible text while preserving the first run style.

        策略：
        - 仅保留段落中包含首个 <w:t> 的那个 <w:r>（保留其 <w:rPr> 样式），并把全部可见文本合并到它的首个 <w:t> 节点；
        - 删除该段落中其它所有 <w:r>（包括它们的空 <w:t>/<w:br>/<w:tab> 等），避免遗留多个空文本节点扰乱
          ProseMirror NodeView 重建（会触发 matchesNode 报错）；
        - 当 next_text 为空时同样保留首个 run 的样式，但首个 <w:t> 写为空文本（带 xml:space="preserve"）。
        """
        first_text = text_node_pattern.search(paragraph_xml)
        if not first_text:
            return paragraph_xml
        first_run = None
        for run in run_pattern.finditer(paragraph_xml):
            if run.start() <= first_text.start() and first_text.end() <= run.end():
                first_run = run
                break
        escaped = xml_escape(next_text)
        if first_run:
            run_xml = first_run.group(0)
            next_run = text_node_pattern.sub(
                lambda match: f'<w:t xml:space="preserve">{escaped}</w:t>',
                run_xml,
                count=1,
            )
            head = paragraph_xml[:first_run.start()]
            tail = paragraph_xml[first_run.end():]
            head_stripped = run_pattern.sub("", head)
            tail_stripped = run_pattern.sub("", tail)
            return head_stripped + next_run + tail_stripped
        next_xml = (
            paragraph_xml[:first_text.start()]
            + f'<w:t xml:space="preserve">{escaped}</w:t>'
            + paragraph_xml[first_text.end():]
        )
        before = next_xml[:first_text.start()]
        replaced_len = len(f'<w:t xml:space="preserve">{escaped}</w:t>')
        middle = next_xml[first_text.start():first_text.start() + replaced_len]
        rest = next_xml[first_text.start() + replaced_len:]
        return before + middle + text_node_pattern.sub(lambda match: f"{match.group(1)}{match.group(3)}", rest)

    def replace_paragraph_text(xml_bytes: bytes) -> tuple[bytes, int]:
        xml = xml_bytes.decode("utf-8")
        matches = list(paragraph_pattern.finditer(xml))
        if not matches:
            return xml_bytes, 0

        paragraphs = [
            {
                "start": match.start(),
                "end": match.end(),
                "xml": match.group(0),
                "text": paragraph_text(match.group(0)),
            }
            for match in matches
        ]
        replacements_by_index: dict[int, str] = {}
        count = 0

        for source_text, placeholder in replacements:
            parts = [part.strip() for part in source_text.splitlines() if part.strip()]
            if len(parts) <= 1:
                continue
            for idx, paragraph in enumerate(paragraphs):
                if parts[0] not in paragraph["text"]:
                    continue
                matched = True
                for offset, part in enumerate(parts[1:], start=1):
                    if idx + offset >= len(paragraphs) or part not in paragraphs[idx + offset]["text"]:
                        matched = False
                        break
                if not matched:
                    continue
                replacements_by_index[idx] = paragraph["text"].replace(parts[0], placeholder)
                for offset in range(1, len(parts)):
                    replacements_by_index[idx + offset] = ""
                count += 1
                break

        for idx, paragraph in enumerate(paragraphs):
            next_text = replacements_by_index.get(idx, paragraph["text"])
            for source_text, placeholder in replacements:
                if source_text and source_text in next_text:
                    next_text = next_text.replace(source_text, placeholder)
            if next_text == paragraph["text"] and idx not in replacements_by_index:
                continue
            replacements_by_index[idx] = next_text
            count += 1

        if not replacements_by_index:
            return xml_bytes, 0

        chunks: list[str] = []
        cursor = 0
        for idx, paragraph in enumerate(paragraphs):
            chunks.append(xml[cursor:paragraph["start"]])
            next_xml = paragraph["xml"]
            if idx in replacements_by_index:
                next_xml = replace_text_nodes(next_xml, replacements_by_index[idx])
            chunks.append(next_xml)
            cursor = paragraph["end"]
        chunks.append(xml[cursor:])
        return "".join(chunks).encode("utf-8"), count

    replaced = 0
    with zipfile.ZipFile(source_path, "r") as src, zipfile.ZipFile(target_path, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "word/document.xml":
                data, paragraph_replaced = replace_paragraph_text(data)
                replaced += paragraph_replaced
            elif item.filename.startswith("word/") and item.filename.endswith(".xml"):
                text = data.decode("utf-8")
                for source_text, placeholder in replacements:
                    old = xml_escape(source_text)
                    new = xml_escape(placeholder)
                    count = text.count(old)
                    if count:
                        text = text.replace(old, new)
                        replaced += count
                data = text.encode("utf-8")
            dst.writestr(item, data)
    return replaced

def build_template_context(
    meeting: Meeting,
    summary: MeetingSummary,
    transcripts: list[TranscriptSegment],
    template: SummaryTemplate | None = None,
) -> dict[str, Any]:
    conclusions = _loads_list(summary.conclusions)
    decisions = _loads_list(summary.decisions)
    todos = _loads_list(summary.todos)
    meeting_content = "\n\n".join(
        part for part in [
            f"会议主题：{summary.topic or meeting.title or ''}",
            f"核心结论：\n{_format_lines(conclusions)}" if conclusions else "",
            f"关键决策：\n{_format_lines(decisions)}" if decisions else "",
            f"待办事项：\n{_format_todos(todos)}" if todos else "",
        ] if part
    )
    meeting_date = meeting.ended_at or meeting.started_at or meeting.created_at
    context = {
        "模板名称": template.name if template else "",
        "模板描述": template.description or "" if template else "",
        "模板提示词": template.prompt or "" if template else "",
        "会议主题": summary.topic or meeting.title or "",
        "会议日期": meeting_date.strftime("%Y年%m月%d日") if meeting_date else "",
        "地点": "线上会议",
        "参会人": _extract_speakers(transcripts),
        "会议内容": meeting_content,
        "核心结论": _format_lines(conclusions),
        "关键决策": _format_lines(decisions),
        "待办事项": _format_todos(todos),
        "完整转录": _format_transcripts(transcripts),
    }
    if template and template.placeholder_schema:
        try:
            schema = json.loads(template.placeholder_schema)
        except Exception:
            schema = {}
        for item in schema.get("placeholders") or []:
            if isinstance(item, dict):
                key = str(item.get("key") or "").strip()
                if key and key not in context:
                    context[key] = "{" + key + "}"
    return context


def _xml_escape_template_braces(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        return "{{ " + key + " }}"

    return re.sub(r"(?<!\{)\{([^{}]+)\}(?!\})", replace, text)


def _prepare_docx_template(source_path: str) -> str:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".docx")
    tmp.close()
    with zipfile.ZipFile(source_path, "r") as src, zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("word/") and item.filename.endswith(".xml"):
                data = _xml_escape_template_braces(data.decode("utf-8")).encode("utf-8")
            dst.writestr(item, data)
    return tmp.name


_WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _word_tag(name: str) -> str:
    return f"{{{_WORD_NS}}}{name}"


def _ensure_child(parent: ET.Element, name: str) -> ET.Element:
    child = parent.find(_word_tag(name))
    if child is None:
        child = ET.SubElement(parent, _word_tag(name))
    return child


def _set_dxa_width(element: ET.Element, width: int) -> None:
    element.set(_word_tag("w"), str(width))
    element.set(_word_tag("type"), "dxa")


def _is_dispatch_template(template: SummaryTemplate | None) -> bool:
    if template is None:
        return False
    return "调度会议" in str(template.name or "")


def _normalize_table_widths(root: ET.Element) -> None:
    tables = root.findall(f".//{_word_tag('tbl')}")
    grid_widths: list[tuple[ET.Element, list[int]]] = []
    for table in tables:
        grid = table.find(_word_tag("tblGrid"))
        if grid is None:
            continue
        widths = [
            int(column.get(_word_tag("w"), "0"))
            for column in grid.findall(_word_tag("gridCol"))
        ]
        if widths and sum(widths) > 0:
            grid_widths.append((table, widths))

    if not grid_widths:
        return

    target_width = max(sum(widths) for _, widths in grid_widths)
    for table, widths in grid_widths:
        total_width = sum(widths)
        scaled_widths = [max(1, round(width * target_width / total_width)) for width in widths]
        scaled_widths[-1] += target_width - sum(scaled_widths)

        table_props = _ensure_child(table, "tblPr")
        _set_dxa_width(_ensure_child(table_props, "tblW"), target_width)

        grid = table.find(_word_tag("tblGrid"))
        for column, width in zip(grid.findall(_word_tag("gridCol")), scaled_widths):
            column.set(_word_tag("w"), str(width))

        for row in table.findall(_word_tag("tr")):
            column_index = 0
            for cell in row.findall(_word_tag("tc")):
                cell_props = _ensure_child(cell, "tcPr")
                grid_span = cell_props.find(_word_tag("gridSpan"))
                span = int(grid_span.get(_word_tag("val"), "1")) if grid_span is not None else 1
                cell_width = sum(scaled_widths[column_index : column_index + span])
                _set_dxa_width(_ensure_child(cell_props, "tcW"), cell_width)
                column_index += span


def _remove_dispatch_footer(root: ET.Element) -> None:
    body = root.find(_word_tag("body"))
    if body is None:
        return
    children = list(body)
    last_table_index = max((index for index, child in enumerate(children) if child.tag == _word_tag("tbl")), default=-1)
    for child in children[last_table_index + 1 :]:
        if child.tag == _word_tag("p") and "调度指挥中心" in "".join(child.itertext()):
            body.remove(child)


def _postprocess_rendered_docx(
    output: BytesIO,
    *,
    normalize_table_widths: bool,
    remove_dispatch_footer: bool,
) -> BytesIO:
    source = BytesIO(output.getvalue())
    result = BytesIO()
    with zipfile.ZipFile(source, "r") as src, zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "word/document.xml":
                root = ET.fromstring(data)
                if normalize_table_widths:
                    _normalize_table_widths(root)
                if remove_dispatch_footer:
                    _remove_dispatch_footer(root)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            dst.writestr(item, data)
    result.seek(0)
    return result


def render_summary_template_docx(
    template_path: str,
    context: dict[str, Any],
    template: SummaryTemplate | None = None,
) -> BytesIO:
    try:
        from docxtpl import DocxTemplate
    except Exception as exc:  # pragma: no cover
        raise SummaryTemplateRenderError("缺少 docxtpl 依赖，请先安装后端依赖") from exc

    prepared_path = _prepare_docx_template(template_path)
    try:
        doc = DocxTemplate(prepared_path)
        doc.render(context)
        output = BytesIO()
        doc.save(output)
        output.seek(0)
        return _postprocess_rendered_docx(
            output,
            normalize_table_widths=True,
            remove_dispatch_footer=not _is_dispatch_template(template),
        )
    except Exception as exc:
        raise SummaryTemplateRenderError(f"模板渲染失败：{exc}") from exc
    finally:
        Path(prepared_path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# 分组纪要（按部门/发言人分组）模板：文本特征检测 + 循环上下文 + 原生渲染
# ---------------------------------------------------------------------------

# 分组模板在 docx 中会出现的循环标记特征（重建后的原生 docxtpl 语法）。
_GROUPED_MARKERS = ("for s in sections", "for a in arrangements", "参会人说话内容总结", "所在部门")

_CHINESE_DIGITS = "一二三四五六七八九"


def _chinese_ordinal(number: int) -> str:
    """1->一, 10->十, 11->十一, 21->二十一 ...（会议分块数量场景足够用）。"""
    if number <= 0:
        return str(number)
    if number < 10:
        return _CHINESE_DIGITS[number - 1]
    if number == 10:
        return "十"
    tens, ones = divmod(number, 10)
    prefix = ("" if tens == 1 else _CHINESE_DIGITS[tens - 1]) + "十"
    return prefix + (_CHINESE_DIGITS[ones - 1] if ones else "")


def is_grouped_template(template_path: str) -> bool:
    """文本特征检测：模板 docx 是否为“按部门/发言人分组”模板。"""
    try:
        with zipfile.ZipFile(template_path, "r") as docx:
            names = [n for n in docx.namelist() if n.startswith("word/") and n.endswith(".xml")]
            for name in names:
                text = docx.read(name).decode("utf-8", errors="ignore")
                if any(marker in text for marker in _GROUPED_MARKERS):
                    return True
    except Exception:
        return False
    return False


def _format_arrangement_items(items: list[Any]) -> str:
    cleaned = [str(item or "").strip() for item in items or []]
    cleaned = [item for item in cleaned if item]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    return " ".join(f"{idx}.{item}" for idx, item in enumerate(cleaned, start=1))


def build_grouped_context(
    meeting: Meeting,
    grouped: dict[str, Any],
    transcripts: list[TranscriptSegment],
    template: SummaryTemplate | None = None,
) -> dict[str, Any]:
    grouped = grouped if isinstance(grouped, dict) else {}
    meeting_date = meeting.ended_at or meeting.started_at or meeting.created_at

    raw_sections = grouped.get("sections") or []
    sections: list[dict[str, Any]] = []
    dept_labels: list[str] = []
    for idx, sec in enumerate(raw_sections, start=1):
        if not isinstance(sec, dict):
            continue
        department = str(sec.get("department") or "").strip()
        speaker = str(sec.get("speaker") or "").strip()
        points = [str(p or "").strip() for p in (sec.get("points") or []) if str(p or "").strip()]
        sections.append({
            "ordinal": _chinese_ordinal(idx),
            "department": department,
            "speaker": speaker,
            "points": points,
        })
        label = department or speaker
        if label and label not in dept_labels:
            dept_labels.append(label)

    arrangements: list[dict[str, Any]] = []
    for arr in grouped.get("arrangements") or []:
        if not isinstance(arr, dict):
            continue
        speaker = str(arr.get("speaker") or "").strip()
        department = str(arr.get("department") or "").strip()
        items = arr.get("items") or []
        arrangements.append({
            "speaker": speaker,
            "department": department,
            "items_text": _format_arrangement_items(items),
        })

    participants = str(grouped.get("participants") or "").strip() or _extract_speakers(transcripts)
    meeting_topic = str(grouped.get("topic") or "").strip() or (meeting.title or "会议纪要")
    meeting_content = ("、".join(dept_labels) + "工作安排") if dept_labels else meeting_topic

    return {
        "会议主题": meeting_topic,
        "会议日期": meeting_date.strftime("%Y年%m月%d日") if meeting_date else "",
        "会议记录": str(grouped.get("recorder") or "").strip(),
        "参会人": participants,
        "会议内容": meeting_content,
        "sections": sections,
        "arrangements": arrangements,
        "arrangements_ordinal": _chinese_ordinal(len(sections) + 1),
        "模板名称": template.name if template else "",
    }


def build_grouped_summary_context(
    meeting: Meeting,
    summary: MeetingSummary,
    transcripts: list[TranscriptSegment],
    template: SummaryTemplate | None = None,
) -> dict[str, Any]:
    """Render a grouped template from the editable structured summary.

    Grouped templates normally derive their sections from a fresh model pass over
    the transcript. For an explicitly regenerated export, that would discard the
    edits a user has just saved to the meeting summary.
    """
    conclusions = _loads_list(summary.conclusions)
    decisions = _loads_list(summary.decisions)
    todos = _loads_list(summary.todos)
    meeting_date = meeting.ended_at or meeting.started_at or meeting.created_at

    sections: list[dict[str, Any]] = []
    for title, points in (("核心结论", conclusions), ("关键决策", decisions)):
        if not points:
            continue
        sections.append({
            "ordinal": _chinese_ordinal(len(sections) + 1),
            "department": title,
            "speaker": "",
            "points": points,
        })

    if not sections and summary.topic:
        sections.append({
            "ordinal": _chinese_ordinal(1),
            "department": "会议主题",
            "speaker": "",
            "points": [summary.topic],
        })

    arrangements: list[dict[str, Any]] = []
    for todo in todos:
        if not isinstance(todo, dict):
            continue
        title = str(todo.get("title") or "").strip()
        if not title:
            continue
        deadline = str(todo.get("deadline") or "").strip()
        deadline_suffix = f"（截止：{deadline}）" if deadline else ""
        arrangements.append({
            "speaker": str(todo.get("owner") or "待指定").strip() or "待指定",
            "department": "待办事项",
            "items_text": f"{title}{deadline_suffix}",
        })

    meeting_topic = summary.topic or meeting.title or "会议纪要"
    return {
        "会议主题": meeting_topic,
        "会议日期": meeting_date.strftime("%Y年%m月%d日") if meeting_date else "",
        "会议记录": "",
        "参会人": _extract_speakers(transcripts),
        "会议内容": "核心结论、关键决策与待办事项",
        "sections": sections,
        "arrangements": arrangements,
        "arrangements_ordinal": _chinese_ordinal(len(sections) + 1),
        "模板名称": template.name if template else "",
    }


def render_grouped_template_docx(
    template_path: str,
    context: dict[str, Any],
    template: SummaryTemplate | None = None,
) -> BytesIO:
    """渲染分组模板：模板本身已是原生 docxtpl 语法（{{ }} / {% %}），不做花括号转义。"""
    try:
        from docxtpl import DocxTemplate
    except Exception as exc:  # pragma: no cover
        raise SummaryTemplateRenderError("缺少 docxtpl 依赖，请先安装后端依赖") from exc

    try:
        doc = DocxTemplate(template_path)
        doc.render(context)
        output = BytesIO()
        doc.save(output)
        output.seek(0)
        return _postprocess_rendered_docx(
            output,
            normalize_table_widths=True,
            remove_dispatch_footer=not _is_dispatch_template(template),
        )
    except Exception as exc:
        raise SummaryTemplateRenderError(f"分组模板渲染失败：{exc}") from exc
