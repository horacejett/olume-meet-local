"""Summary gateway compatibility tests."""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock
from urllib import error


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from gateway import app as gateway_app  # noqa: E402


class SummaryGatewayTests(unittest.TestCase):
    def test_summary_uses_summary_specific_timeout(self):
        upstream = {
            "all": {"topic": "项目会", "conclusions": [], "decisions": [], "todos": []},
            "quality": {"status": "passed", "issues": []},
        }
        with mock.patch.dict(
            os.environ,
            {
                "LOCAL_SUMMARY_ENDPOINT": "http://127.0.0.1:8001/summary",
                "LOCAL_SUMMARY_TIMEOUT_SEC": "",
                "LOCAL_MODEL_TIMEOUT_SEC": "30",
                "SUMMARY_HTTP_TIMEOUT_SEC": "600",
            },
            clear=False,
        ):
            with mock.patch.object(
                gateway_app,
                "_local_call",
                return_value=upstream,
            ) as local_call:
                response = gateway_app.app.test_client().post(
                    "/summary",
                    json={"title": "项目会", "transcripts": []},
                )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(local_call.call_args.kwargs["timeout"], 600)

    def test_summary_preserves_upstream_quality_gate_status(self):
        payload = {
            "all": {"topic": "项目会", "conclusions": [], "decisions": [], "todos": []},
            "quality": {"status": "review_required", "issues": ["verification_incomplete"]},
        }
        upstream_error = error.HTTPError(
            url="http://127.0.0.1:8001/summary",
            code=422,
            msg="Unprocessable Entity",
            hdrs=None,
            fp=io.BytesIO(json.dumps(payload).encode("utf-8")),
        )
        with mock.patch.dict(
            os.environ,
            {"LOCAL_SUMMARY_ENDPOINT": "http://127.0.0.1:8001/summary"},
            clear=False,
        ):
            with mock.patch.object(
                gateway_app.request,
                "urlopen",
                side_effect=upstream_error,
            ):
                response = gateway_app.app.test_client().post(
                    "/summary",
                    json={"title": "项目会", "transcripts": []},
                )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.get_json()["quality"]["issues"], ["verification_incomplete"])

    def test_summary_returns_usable_content_even_when_quality_requires_review(self):
        payload = {
            "all": {
                "topic": "项目会",
                "conclusions": ["仍有可用结论"],
                "decisions": [],
                "todos": [],
            },
            "quality": {"status": "review_required", "issues": ["fact_strength_upgrade"]},
            "metadata": {"pipeline": "evidence_ledger_six_call_v1"},
        }
        with mock.patch.dict(
            os.environ,
            {"LOCAL_SUMMARY_ENDPOINT": "http://127.0.0.1:8001/summary"},
            clear=False,
        ):
            with mock.patch.object(
                gateway_app,
                "_local_call",
                return_value=payload,
            ):
                response = gateway_app.app.test_client().post(
                    "/summary",
                    json={"title": "项目会", "transcripts": [{"content": "测试"}]},
                )

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["all"]["conclusions"], ["仍有可用结论"])
        self.assertEqual(body["quality"]["status"], "review_required")


if __name__ == "__main__":
    unittest.main()
