import json
from urllib import error
import io

import pytest

from services import summary_provider


class _Resp:
    def __init__(self, data):
        self._b = json.dumps(data).encode()
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return self._b


def test_no_valid_evidence_has_readable_chinese_message(monkeypatch):
    monkeypatch.setenv("SUMMARY_HTTP_ENDPOINT", "http://127.0.0.1:8001/summary")
    err = error.HTTPError("http://127.0.0.1:8001/summary", 422, "Unprocessable Entity", {}, io.BytesIO(json.dumps({
        "all": {"topic": "会议", "conclusions": [], "decisions": [], "todos": []},
        "quality": {"status": "review_required", "issues": ["no_valid_evidence"]},
    }).encode()))
    monkeypatch.setattr(summary_provider.request, "urlopen", lambda *a, **kw: (_ for _ in ()).throw(err))
    with pytest.raises(RuntimeError) as info:
        summary_provider.HttpSummaryProvider().summarize("t", [{"content": "(空)"}], [], [])
    msg = str(info.value)
    assert "逐字稿中没有可归纳的有效发言内容" in msg and "no_valid_evidence" in msg


def test_empty_final_summary_reason(monkeypatch):
    monkeypatch.setenv("SUMMARY_HTTP_ENDPOINT", "http://127.0.0.1:8001/summary")
    monkeypatch.setattr(summary_provider.request, "urlopen", lambda *a, **kw: _Resp({"all": {}, "quality": {"issues": ["empty_final_summary"]}}))
    with pytest.raises(RuntimeError) as info:
        summary_provider.HttpSummaryProvider().summarize("t", [], [], [])
    assert "模型未生成有效的纪要结论或事项" in str(info.value)
