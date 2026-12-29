"""Filesystem-only persistence for edited meeting summary Word documents.

No database reads or writes — latest version is resolved by scanning the
upload directory for timestamped .docx files.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from werkzeug.utils import secure_filename

from utils.timezone import now_china

_VALID_MODES = frozenset({"all", "focus"})
_TIMESTAMP_RE = re.compile(r"_(\d{8}_\d{6}_\d+)\.docx$", re.IGNORECASE)
_MAX_FILE_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class SavedWordInfo:
    path: Path
    filename: str
    saved_at: datetime


class SummaryWordStorageError(ValueError):
    pass


def _normalize_mode(mode: str | None) -> str:
    value = (mode or "all").strip().lower()
    if value not in _VALID_MODES:
        raise SummaryWordStorageError("mode 仅支持 all/focus")
    return value


def summary_word_dir(upload_root: str, meeting_id: int, mode: str) -> Path:
    return Path(upload_root) / "meetings" / str(meeting_id) / "summary_word" / _normalize_mode(mode)


def _safe_title_base(title: str | None, meeting_id: int) -> str:
    base = secure_filename((title or "").strip()) or f"meeting_{meeting_id}"
    return base[:80] or f"meeting_{meeting_id}"


def _parse_timestamp_from_name(filename: str) -> datetime | None:
    match = _TIMESTAMP_RE.search(filename)
    if not match:
        return None
    raw = match.group(1)
    date_part = raw.rsplit("_", 1)[0]
    try:
        return datetime.strptime(date_part, "%Y%m%d_%H%M%S")
    except ValueError:
        return None


def find_latest_summary_word(upload_root: str, meeting_id: int, mode: str) -> SavedWordInfo | None:
    """Return the newest saved docx for a meeting/mode, or None if the directory is empty."""
    directory = summary_word_dir(upload_root, meeting_id, mode)
    if not directory.is_dir():
        return None

    candidates: list[tuple[float, SavedWordInfo]] = []
    for path in directory.glob("*.docx"):
        if not path.is_file():
            continue
        stat = path.stat()
        saved_at = _parse_timestamp_from_name(path.name) or datetime.fromtimestamp(stat.st_mtime)
        candidates.append((stat.st_mtime, SavedWordInfo(path=path, filename=path.name, saved_at=saved_at)))

    if not candidates:
        return None

    return max(candidates, key=lambda item: item[0])[1]


def save_summary_word(
    upload_root: str,
    meeting_id: int,
    mode: str,
    title: str | None,
    file_bytes: bytes,
) -> SavedWordInfo:
    if not file_bytes:
        raise SummaryWordStorageError("Word 文件为空")
    if len(file_bytes) > _MAX_FILE_BYTES:
        raise SummaryWordStorageError("Word 文件超过 50MB 上限")

    directory = summary_word_dir(upload_root, meeting_id, mode)
    directory.mkdir(parents=True, exist_ok=True)

    saved_at = now_china()
    stamp = f"{saved_at.strftime('%Y%m%d_%H%M%S')}_{time.time_ns()}"
    filename = f"{_safe_title_base(title, meeting_id)}_会议纪要_{stamp}.docx"
    target = directory / filename
    target.write_bytes(file_bytes)

    return SavedWordInfo(path=target, filename=filename, saved_at=saved_at)
