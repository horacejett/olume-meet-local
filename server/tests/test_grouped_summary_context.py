"""Tests for rendering grouped Word templates from editable summaries."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET
import zipfile


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.summary_template_renderer import (  # noqa: E402
    _is_dispatch_template,
    _postprocess_rendered_docx,
    build_grouped_summary_context,
)


WORD_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = {"w": WORD_NS}


def _table_xml(widths: list[int]) -> str:
    cells = "".join(
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr><w:p/></w:tc>'
        for width in widths
    )
    columns = "".join(f'<w:gridCol w:w="{width}"/>' for width in widths)
    return (
        '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>'
        f'<w:tblGrid>{columns}</w:tblGrid><w:tr>{cells}</w:tr></w:tbl>'
    )


def _docx_with_tables() -> BytesIO:
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{WORD_NS}"><w:body>'
        f'{_table_xml([2351, 2351, 2351, 2351])}'
        f'{_table_xml([1417, 7483])}'
        '<w:p><w:r><w:t>调度指挥中心2026年7月16日</w:t></w:r></w:p>'
        '<w:sectPr/></w:body></w:document>'
    ).encode()
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
    output.seek(0)
    return output


class GroupedSummaryContextTests(unittest.TestCase):
    def test_uses_saved_summary_instead_of_regenerating_from_transcript(self):
        meeting = SimpleNamespace(
            title="179 会议",
            started_at=None,
            ended_at=None,
            created_at=datetime(2026, 7, 16),
        )
        summary = SimpleNamespace(
            topic="海关核验接口对接",
            conclusions='["微信支付会自动推送支付单"]',
            decisions='["先完成 179 接口对接"]',
            todos='[{"title":"联调接口","owner":"己","deadline":"7月20日"}]',
        )

        context = build_grouped_summary_context(meeting, summary, [], None)

        self.assertEqual(context["会议主题"], "海关核验接口对接")
        self.assertEqual([section["department"] for section in context["sections"]], ["核心结论", "关键决策"])
        self.assertEqual(context["sections"][0]["points"], ["微信支付会自动推送支付单"])
        self.assertEqual(context["arrangements"][0]["items_text"], "联调接口（截止：7月20日）")

    def test_normalizes_all_template_table_widths_and_removes_generic_footer(self):
        output = _postprocess_rendered_docx(
            _docx_with_tables(),
            normalize_table_widths=True,
            remove_dispatch_footer=True,
        )
        with zipfile.ZipFile(output) as archive:
            root = ET.fromstring(archive.read("word/document.xml"))

        tables = root.findall(".//w:tbl", NS)
        widths = [
            int(table.find("./w:tblPr/w:tblW", NS).get(f"{{{WORD_NS}}}w"))
            for table in tables
        ]
        self.assertEqual(widths, [9404, 9404])
        self.assertNotIn("调度指挥中心", "".join(root.itertext()))

    def test_only_dispatch_meeting_templates_keep_dispatch_footer(self):
        self.assertTrue(_is_dispatch_template(SimpleNamespace(name="煤矿调度会议纪要")))
        self.assertFalse(_is_dispatch_template(SimpleNamespace(name="标准会议纪要")))


if __name__ == "__main__":
    unittest.main()
