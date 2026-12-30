"""Tests for preset summary template seeding."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from flask import Flask


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from extensions import db  # noqa: E402
from models.summary_template import SummaryTemplate  # noqa: E402
from services.summary_template_presets import (  # noqa: E402
    PRESET_SUMMARY_TEMPLATES,
    ensure_preset_summary_templates,
)


class SummaryTemplatePresetTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(self.app)
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.ctx.pop()

    def test_seed_creates_global_presets_once(self):
        created = ensure_preset_summary_templates(db)
        self.assertEqual(created, len(PRESET_SUMMARY_TEMPLATES))

        rows = SummaryTemplate.query.order_by(SummaryTemplate.name.asc()).all()
        self.assertEqual(len(rows), len(PRESET_SUMMARY_TEMPLATES))
        self.assertTrue(all(row.user_id is None for row in rows))
        self.assertEqual(sum(1 for row in rows if row.is_default), 1)
        preset_names = {item["name"] for item in PRESET_SUMMARY_TEMPLATES}
        for expected in ("煤矿安全生产例会（安全办公会）", "煤矿生产调度会（生产平衡会）", "煤矿班前会（六必讲安全教育）"):
            self.assertIn(expected, preset_names)
            row = next(r for r in rows if r.name == expected)
            self.assertFalse(row.is_default)

        created_again = ensure_preset_summary_templates(db)
        self.assertEqual(created_again, 0)
        self.assertEqual(SummaryTemplate.query.count(), len(PRESET_SUMMARY_TEMPLATES))

    def test_seed_does_not_override_existing_default(self):
        existing = SummaryTemplate(
            name="用户默认模板",
            description="已有默认",
            prompt="保持现有默认",
            status="ENABLED",
            is_default=True,
        )
        db.session.add(existing)
        db.session.commit()

        ensure_preset_summary_templates(db)

        preset_defaults = SummaryTemplate.query.filter(
            SummaryTemplate.name.in_([item["name"] for item in PRESET_SUMMARY_TEMPLATES]),
            SummaryTemplate.is_default.is_(True),
        ).count()
        self.assertEqual(preset_defaults, 0)
        self.assertTrue(SummaryTemplate.query.filter_by(name="用户默认模板").first().is_default)


if __name__ == "__main__":
    unittest.main()
