"""Regression tests for shared summary-template selection."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

try:
    from services.summary_template_selection import (
        resolve_enabled_summary_template,
        select_export_summary_template,
    )
except ModuleNotFoundError:
    resolve_enabled_summary_template = None
    select_export_summary_template = None


def _template(*, template_id=7, owner_id=None, status="ENABLED", file_path="/uploads/template.docx"):
    return SimpleNamespace(
        id=template_id,
        user_id=owner_id,
        status=status,
        template_file_path=file_path,
    )


class SummaryTemplateSelectionTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(
            resolve_enabled_summary_template,
            "shared summary-template resolver is not implemented",
        )
        self.assertIsNotNone(
            select_export_summary_template,
            "export summary-template resolver is not implemented",
        )

    def test_summary_generation_accepts_template_owned_by_another_user(self):
        template = _template(owner_id=99)
        meeting = SimpleNamespace(user_id=281, summary_template=template)

        self.assertIs(resolve_enabled_summary_template(meeting.summary_template), template)

    def test_export_recovers_template_from_summary_record(self):
        template = _template(owner_id=99)
        meeting = SimpleNamespace(summary_template=None)
        summary = SimpleNamespace(summary_template=template)

        self.assertIs(select_export_summary_template(meeting, summary, None), template)

    def test_export_uses_word_fallback_for_cleared_historical_binding(self):
        fallback = _template(owner_id=None)
        meeting = SimpleNamespace(summary_template=None)
        summary = SimpleNamespace(summary_template=None)

        self.assertIs(select_export_summary_template(meeting, summary, fallback), fallback)

    def test_export_uses_first_ordered_fallback_when_multiple_templates_exist(self):
        preferred = _template(template_id=9)
        older = _template(template_id=3)
        meeting = SimpleNamespace(summary_template=None)
        summary = SimpleNamespace(summary_template=None)

        self.assertIs(
            select_export_summary_template(meeting, summary, [preferred, older]),
            preferred,
        )

    def test_export_rejects_disabled_or_fileless_templates(self):
        meeting = SimpleNamespace(summary_template=_template(status="DISABLED"))
        summary = SimpleNamespace(summary_template=_template(file_path=""))

        self.assertIsNone(select_export_summary_template(meeting, summary, None))

    def test_task_runner_uses_shared_template_resolver(self):
        source = (SERVER_ROOT / "services" / "task_runner.py").read_text(encoding="utf-8")
        start = source.index("meeting.summary_status = \"GENERATING\"")
        end = source.index("summary_template_meta =", start)
        block = source[start:end]

        self.assertIn("resolve_enabled_summary_template(meeting.summary_template)", block)
        self.assertNotIn("user_id=meeting.user_id", block)


if __name__ == "__main__":
    unittest.main()
