"""Unit tests for filesystem-only summary Word storage."""
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from services.summary_word_storage import (
    find_latest_summary_word,
    save_summary_word,
)


class SummaryWordStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.upload_root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_and_find_latest_by_timestamp(self):
        meeting_id = 42
        first = save_summary_word(self.upload_root, meeting_id, "all", "测试会议", b"first-docx")
        second = save_summary_word(self.upload_root, meeting_id, "all", "测试会议", b"second-docx")

        latest = find_latest_summary_word(self.upload_root, meeting_id, "all")
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.path.name, second.filename)
        self.assertNotEqual(latest.path, first.path)
        self.assertTrue(latest.path.is_file())
        self.assertEqual(latest.path.read_bytes(), b"second-docx")

    def test_modes_are_isolated(self):
        save_summary_word(self.upload_root, 7, "all", "会议A", b"all-docx")
        save_summary_word(self.upload_root, 7, "focus", "会议A", b"focus-docx")

        all_latest = find_latest_summary_word(self.upload_root, 7, "all")
        focus_latest = find_latest_summary_word(self.upload_root, 7, "focus")
        self.assertIsNotNone(all_latest)
        self.assertIsNotNone(focus_latest)
        assert all_latest is not None and focus_latest is not None
        self.assertEqual(all_latest.path.read_bytes(), b"all-docx")
        self.assertEqual(focus_latest.path.read_bytes(), b"focus-docx")

    def test_find_latest_returns_none_when_missing(self):
        self.assertIsNone(find_latest_summary_word(self.upload_root, 999, "all"))


if __name__ == "__main__":
    unittest.main()
