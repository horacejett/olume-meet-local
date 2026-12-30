"""多热词表持久化配置：总开关 + 多张热词表独立启停，保存即生效。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import uuid

_LOCK = threading.RLock()
MAX_LISTS = 50
MAX_LIST_NAME_LEN = 50
MAX_CONTENT_CHARS = 50000


def hotword_config_path() -> Path:
    override = os.getenv("HOTWORD_CONFIG_PATH", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1] / ".run" / "hotword_lists.json"


def _default_txt_path() -> Path:
    from services.asr_hotwords import _resolve_hotword_file
    return _resolve_hotword_file()


def _default_list_dict() -> dict:
    txt_path = _default_txt_path()
    try:
        content = txt_path.read_text(encoding="utf-8") if txt_path.exists() else ""
    except OSError:
        content = ""
    return {
        "id": "default",
        "name": "默认热词表",
        "enabled": True,
        "content": content,
    }


def _dedupe_content(content: str) -> str:
    from services.asr_hotwords import _parse_hotword_line

    raw_lines = (content or "").splitlines()
    max_weights: dict[str, int] = {}
    notes: dict[str, str] = {}
    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        parsed = _parse_hotword_line(stripped)
        if not parsed:
            continue
        if parsed.word not in max_weights or parsed.weight > max_weights[parsed.word]:
            max_weights[parsed.word] = parsed.weight
        if "#" in stripped:
            note = stripped.split("#", 1)[1].strip()
            if note and parsed.word not in notes:
                notes[parsed.word] = note
    out: list[str] = []
    emitted: set[str] = set()
    for line in raw_lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            out.append(stripped)
            continue
        parsed = _parse_hotword_line(stripped)
        if not parsed or parsed.word in emitted:
            continue
        emitted.add(parsed.word)
        row = f"{parsed.word} {max_weights[parsed.word]}"
        if notes.get(parsed.word):
            row = f"{row}  # {notes[parsed.word]}"
        out.append(row)
    return "\n".join(out)


def _clean_list_item(raw: object, used_ids: set[str]) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("每张热词表必须是对象")
    raw_id = str(raw.get("id") or "").strip()[:64]
    item_id = raw_id or uuid.uuid4().hex[:12]
    if item_id in used_ids:
        item_id = uuid.uuid4().hex[:12]
    used_ids.add(item_id)
    name = str(raw.get("name") or "").strip()[:MAX_LIST_NAME_LEN] or "未命名热词表"
    enabled = bool(raw.get("enabled", True))
    content = raw.get("content", "")
    if not isinstance(content, str):
        content = str(content or "")
    if len(content) > MAX_CONTENT_CHARS:
        raise ValueError(f"热词表「{name}」内容过长（上限 {MAX_CONTENT_CHARS} 字符）")
    content = _dedupe_content(content)
    return {"id": item_id, "name": name, "enabled": enabled, "content": content}


def get_config() -> dict:
    """返回当前生效配置；从未保存过配置时返回由默认 txt 生成的未落盘视图。"""
    path = hotword_config_path()
    with _LOCK:
        if not path.exists():
            default_list = _default_list_dict()
            return {"enabled": True, "lists": [default_list], "saved": False}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    used_ids: set[str] = set()
    raw_lists = data.get("lists") if isinstance(data.get("lists"), list) else []
    lists = [_clean_list_item(item, used_ids) for item in raw_lists[:MAX_LISTS]]
    return {
        "enabled": bool(data.get("enabled", True)),
        "lists": lists,
        "saved": True,
    }


def save_config(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("请求体必须是 JSON 对象")
    enabled = bool(payload.get("enabled", True))
    raw_lists = payload.get("lists")
    if not isinstance(raw_lists, list):
        raise ValueError("lists 必须是数组")
    if len(raw_lists) > MAX_LISTS:
        raise ValueError(f"热词表数量不能超过 {MAX_LISTS} 张")
    used_ids: set[str] = set()
    lists = [_clean_list_item(item, used_ids) for item in raw_lists]
    data = {"enabled": enabled, "lists": lists}

    path = hotword_config_path()
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_name = tempfile.mkstemp(prefix=".hotword-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, path)
        finally:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return {**data, "saved": True}
