"""Shared summary-template selection rules."""
from __future__ import annotations


def resolve_enabled_summary_template(template):
    """Return an enabled template without applying per-user ownership rules."""
    if template and str(getattr(template, "status", "") or "").upper() == "ENABLED":
        return template
    return None


def select_export_summary_template(meeting, summary=None, fallback=None):
    """Select the first enabled Word template available for an export."""
    fallback_candidates = fallback if isinstance(fallback, (list, tuple)) else (fallback,)
    candidates = (
        getattr(meeting, "summary_template", None),
        getattr(summary, "summary_template", None) if summary else None,
        *fallback_candidates,
    )
    for candidate in candidates:
        template = resolve_enabled_summary_template(candidate)
        if template and str(getattr(template, "template_file_path", "") or "").strip():
            return template
    return None
