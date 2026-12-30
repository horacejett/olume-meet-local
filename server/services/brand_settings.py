"""Persisted customer branding for headers, page title and logo."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import time

_ALLOWED_EXTS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_MAX_LOGO_BYTES = 2 * 1024 * 1024


def brand_file_path() -> Path:
    override = os.getenv("BRAND_SETTINGS_PATH", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1] / ".run" / "brand_settings.json"


def _logo_dir(upload_root: Path) -> Path:
    return Path(upload_root) / "branding"


def _read_raw(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_raw(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=".brand-", suffix=".tmp", dir=str(path.parent))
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


def _clean_customer_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("客户名称必须为字符串")
    cleaned = value.strip()
    if len(cleaned) > 60 or any(ord(ch) < 32 or ch in "\r\n" for ch in cleaned):
        raise ValueError("客户名称长度需在 60 字以内且不能包含换行")
    return cleaned


def get_brand(upload_root: str | Path) -> dict:
    raw = _read_raw(brand_file_path())
    customer = raw.get("customerName") if isinstance(raw.get("customerName"), str) else ""
    logo_ext = raw.get("logoExt") if isinstance(raw.get("logoExt"), str) else ""
    updated = int(raw.get("logoUpdatedAt") or 0)
    logo_url = ""
    if logo_ext in _ALLOWED_EXTS and (_logo_dir(upload_root) / f"logo{logo_ext}").is_file():
        logo_url = f"/api/system/logo?v={updated}"
    return {
        "customerName": customer,
        "logoUrl": logo_url,
        "displayTitle": f"{customer} · 智能会议助手" if customer else "智能会议助手",
    }


def update_customer_name(value: str, upload_root: str | Path) -> dict:
    cleaned = _clean_customer_name(value)
    path = brand_file_path()
    raw = _read_raw(path)
    raw["customerName"] = cleaned
    _write_raw(path, raw)
    return get_brand(upload_root)


def _validate_logo_bytes(data: bytes, filename: str) -> str:
    if not data:
        raise ValueError("Logo 文件为空")
    if len(data) > _MAX_LOGO_BYTES:
        raise ValueError("Logo 文件大小不能超过 2MB")
    ext = Path(filename or "").suffix.lower()
    if ext not in _ALLOWED_EXTS:
        raise ValueError("Logo 仅支持 PNG、JPG、JPEG 或 WEBP 格式")
    if ext == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("PNG 文件头不正确")
    if ext in (".jpg", ".jpeg") and not data.startswith(b"\xff\xd8\xff"):
        raise ValueError("JPG 文件头不正确")
    if ext == ".webp" and not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValueError("WEBP 文件头不正确")
    return ext


def save_logo(data: bytes, filename: str, upload_root: str | Path) -> dict:
    ext = _validate_logo_bytes(data, filename)
    logo_dir = _logo_dir(upload_root)
    logo_dir.mkdir(parents=True, exist_ok=True)
    target = logo_dir / f"logo{ext}"
    tmp = logo_dir / f".logo-{os.getpid()}.tmp"
    tmp.write_bytes(data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, target)
    for old_ext in _ALLOWED_EXTS:
        if old_ext != ext:
            (logo_dir / f"logo{old_ext}").unlink(missing_ok=True)
    path = brand_file_path()
    raw = _read_raw(path)
    raw["logoExt"] = ext
    raw["logoUpdatedAt"] = int(time.time() * 1000)
    _write_raw(path, raw)
    return get_brand(upload_root)


def logo_file(upload_root: str | Path) -> tuple[Path | None, str]:
    raw = _read_raw(brand_file_path())
    ext = raw.get("logoExt") if isinstance(raw.get("logoExt"), str) else ""
    if ext not in _ALLOWED_EXTS:
        return None, ""
    path = _logo_dir(upload_root) / f"logo{ext}"
    if not path.is_file():
        return None, ""
    return path, _ALLOWED_EXTS[ext]
