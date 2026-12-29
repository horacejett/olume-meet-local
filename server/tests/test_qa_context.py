"""QA 上下文构建单元测试（chunk / 检索），不加载 transformers 模型。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from model_services.summary_server import (  # noqa: E402
    _answer_global_question_by_chunks,
    _build_qa_context,
    _build_retrieved_chunks_text,
    _split_transcripts_into_chunks,
)
from unittest import mock


class QaChunkTests(unittest.TestCase):
    def test_split_chunks_respects_target_size(self):
        parts = []
        for i in range(40):
            parts.append({
                "content": "这是一句测试内容用于拉长片段。" * 2,
                "speaker": "发言人A",
                "start_ms": i * 5000,
                "end_ms": (i + 1) * 5000,
                "is_highlight": False,
            })
        chunks = _split_transcripts_into_chunks(parts, target_chars=800, max_chars=1200)
        self.assertGreaterEqual(len(chunks), 2)
        for c in chunks:
            self.assertLessEqual(c["char_count"], 1300)

    def test_retrieval_prefers_keyword_hit(self):
        transcripts = []
        for i in range(30):
            transcripts.append({
                "content": f"段落{i}讨论日常进度。" if i != 25 else "段落25提到上线风险和延期担忧。",
                "speaker": "王总" if i >= 20 else "李工",
                "start_ms": i * 60000,
                "end_ms": (i + 1) * 60000,
                "is_highlight": bool(i == 25),
            })
        chunks = _split_transcripts_into_chunks(transcripts, target_chars=400, max_chars=700)
        text, picked = _build_retrieved_chunks_text(
            chunks,
            question="后半段提到的风险是什么？",
            history_keywords=[],
            max_chars=5000,
        )
        self.assertIn("风险", text)
        self.assertGreater(len(picked), 0)

    def test_qa_context_includes_summary_and_history(self):
        transcripts = [
            {"content": "决定下周二上线。", "speaker": "张总", "start_ms": 0, "end_ms": 5000},
            {"content": "接口延迟需要排查。", "speaker": "陈工", "start_ms": 300000, "end_ms": 310000},
        ]
        summary = {
            "topic": "上线评审",
            "conclusions": ["需要压测"],
            "decisions": ["周二上线"],
            "todos": [{"title": "压测", "owner": "陈工", "deadline": "周一"}],
        }
        history = [{"role": "user", "text": "有哪些待办？"}]
        ctx = _build_qa_context(
            transcripts=transcripts,
            summary=summary,
            history=history,
            question="谁负责压测？",
        )
        self.assertIn("上线评审", ctx["summary_text"])
        self.assertIn("用户：", ctx["history_text"])
        self.assertIn("张总", ctx["retrieved_text"] + ctx["recent_text"])

    def test_global_qa_scans_every_chunk(self):
        transcripts = []
        for i in range(12):
            transcripts.append({
                "content": f"普通进度 {i}。" if i != 11 else "最后决定由赵工整理完整待办清单。",
                "speaker": "发言人A",
                "start_ms": i * 60000,
                "end_ms": (i + 1) * 60000,
            })
        chunks = _split_transcripts_into_chunks(transcripts, target_chars=40, max_chars=80)

        def fake_call(prompt, **kwargs):
            if "最终答案" in prompt or "候选答案" in prompt:
                return "赵工整理完整待办清单。"
            if "赵工" in prompt:
                return "赵工整理完整待办清单。"
            return "无相关信息"

        with mock.patch("model_services.summary_server._call_transformers", side_effect=fake_call):
            answer, stats = _answer_global_question_by_chunks(
                chunks=chunks,
                question="请列出所有待办",
                enable_thinking=False,
            )

        self.assertEqual(stats["scanned_count"], len(chunks))
        self.assertIn("赵工", answer)


if __name__ == "__main__":
    unittest.main()
