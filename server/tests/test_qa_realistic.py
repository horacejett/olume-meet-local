"""QA 行为级单测：贴近真实会议体量与追问话术，不加载 transformers。"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from model_services.summary_server import (  # noqa: E402
    _build_qa_context,
    _build_retrieved_chunks_text,
    _split_transcripts_into_chunks,
)
from services.qa_history import sanitize_qa_history  # noqa: E402
from tests.fixtures.qa_realistic_meeting import (  # noqa: E402
    build_realistic_meeting_transcripts,
    realistic_summary_payload,
)


class QaRealisticMeetingTests(unittest.TestCase):
    """使用较长口语转录，断言「结尾共识」「追问第二条待办」等能否进入检索上下文。"""

    def test_end_of_meeting_buffer_decision_in_context(self):
        transcripts = build_realistic_meeting_transcripts()
        summary = realistic_summary_payload()
        ctx = _build_qa_context(
            transcripts=transcripts,
            summary=summary,
            history=[],
            question="会议最后关于进度缓冲和里程碑调整，最终达成了什么一致意见？",
        )
        merged = ctx["retrieved_text"] + "\n" + ctx["recent_text"]
        self.assertTrue(
            "两周缓冲" in merged or "顺延" in merged or "下月五号" in merged,
            f"期望检索到收尾共识片段，实际 retrieved+recent 摘要过长或未命中：{merged[:800]}…",
        )

    def test_follow_up_second_todo_uses_dialog_history(self):
        transcripts = build_realistic_meeting_transcripts()
        summary = realistic_summary_payload()
        history = [
            {"role": "user", "text": "刚才几条待办分别是谁负责？"},
            {
                "role": "assistant",
                "text": (
                    "纪要里三条：1）接口文档小刘周五前；"
                    "2）全链路压测赵测试下周一晚前出结论；"
                    "3）复盘纪要梁经理周三中午前。"
                ),
            },
        ]
        ctx = _build_qa_context(
            transcripts=transcripts,
            summary=summary,
            history=history,
            question="第二个待办具体要做到什么交付物？截止时间还记得吗？",
        )
        merged = ctx["retrieved_text"] + "\n" + ctx["recent_text"]
        self.assertIn("用户：", ctx["history_text"])
        self.assertTrue(
            "压测" in merged or "赵测试" in merged,
            f"追问第二条应关联压测/赵测试片段：{merged[:900]}…",
        )

    def test_many_chunks_split_stable_count(self):
        transcripts = build_realistic_meeting_transcripts()
        # 缩小块上限以模拟「长会」切块密度（fixture 总字数有限，靠小块增加块数）
        chunks = _split_transcripts_into_chunks(transcripts, target_chars=300, max_chars=480)
        self.assertGreaterEqual(len(chunks), 4)
        text, _ = _build_retrieved_chunks_text(
            chunks,
            question="网关超时重试为什么要先收口？",
            history_keywords=["网关"],
            max_chars=8000,
        )
        self.assertIn("网关", text)


class SanitizeQaHistoryTests(unittest.TestCase):
    def test_keeps_roles_and_truncates(self):
        raw = [
            {"role": "user", "text": "你好"},
            {"role": "system", "text": "应被丢弃"},
            {"role": "assistant", "text": "收到"},
        ]
        out = sanitize_qa_history(raw)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["role"], "user")

    @mock.patch.dict(os.environ, {"QA_HISTORY_PER_MSG_CHARS_API": "10", "QA_HISTORY_MAX_MESSAGES_API": "2"})
    def test_env_limits_messages_and_length(self):
        long_text = "abcdefghijklmnopqrstuvwxyz"
        raw = [
            {"role": "user", "text": long_text},
            {"role": "assistant", "text": "ok"},
            {"role": "user", "text": "drop"},
            {"role": "assistant", "text": "tail"},
        ]
        out = sanitize_qa_history(raw)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["role"], "user")
        self.assertEqual(out[0]["text"], "drop")
        self.assertEqual(out[1]["role"], "assistant")
        self.assertEqual(out[1]["text"], "tail")

        raw2 = [{"role": "user", "text": long_text}, {"role": "assistant", "text": "ok"}]
        out2 = sanitize_qa_history(raw2)
        self.assertTrue(out2[0]["text"].endswith("…"))
        self.assertLessEqual(len(out2[0]["text"]), 11)


if __name__ == "__main__":
    unittest.main()
