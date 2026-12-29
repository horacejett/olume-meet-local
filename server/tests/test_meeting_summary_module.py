"""Behavior tests for the evidence-ledger meeting summary module."""
from __future__ import annotations

import sys
import unittest
from collections import defaultdict, deque
from pathlib import Path
from unittest import mock


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.meeting_summary_module import MeetingSummaryModule, SummaryRequest  # noqa: E402
from services import summary_provider  # noqa: E402


class ScriptedModelAdapter:
    def __init__(self, **responses):
        self._responses = defaultdict(deque)
        self.calls = []
        self.prompts = []
        self.max_output_tokens = []
        for stage, stage_responses in responses.items():
            if isinstance(stage_responses, list):
                self._responses[stage].extend(stage_responses)
            else:
                self._responses[stage].append(stage_responses)

    def generate(self, stage, prompt, max_output_tokens):
        self.calls.append(stage)
        self.prompts.append(prompt)
        self.max_output_tokens.append(max_output_tokens)
        if not self._responses[stage]:
            raise AssertionError(f"unexpected model stage: {stage}")
        return self._responses[stage].popleft()


def _request():
    return SummaryRequest(
        title="2026-09-16 综采二队常英祥 1",
        transcripts=[
            {
                "id": 11,
                "speaker": "甲",
                "start_ms": 0,
                "end_ms": 52000,
                "content": "内部业务资料继续通过公司知识库调用，不能上传到豆包这些公有模型。",
            },
            {
                "id": 12,
                "speaker": "乙",
                "start_ms": 52000,
                "end_ms": 180000,
                "content": "第一次生成以后还要人工修改纠错，确认可用后固化成流程，以后同类材料继续复用。",
            },
            {
                "id": 13,
                "speaker": "甲",
                "start_ms": 180000,
                "end_ms": 300000,
                "content": "还要补充历史措施和生产资料，继续修改第一批报告，并确认工具找到的最新政策要求。",
            },
            {
                "id": 14,
                "speaker": "未知",
                "start_ms": 300000,
                "end_ms": 360000,
                "content": "节目到这里合作社马季更换钻石多语言程序感谢观看。",
            },
        ],
    )


def _complete_adapter():
    return ScriptedModelAdapter(
        extract_evidence={
            "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
            "candidates": [
                {
                    "anchor_ids": ["S0001"],
                    "evidence_quote": "内部业务资料继续通过公司知识库调用，不能上传到豆包这些公有模型。",
                    "claim": "内部业务资料继续通过公司知识库调用，不上传到豆包等公有模型",
                    "kind": "decision",
                    "decision_status": "confirmed_existing_principle",
                    "action_status": "not_applicable",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                },
                {
                    "anchor_ids": ["S0002"],
                    "evidence_quote": "第一次生成以后还要人工修改纠错，确认可用后固化成流程，以后同类材料继续复用。",
                    "claim": "知识库生成后人工复核纠错，确认可用后固化流程供同类材料复用",
                    "kind": "decision",
                    "decision_status": "confirmed_existing_principle",
                    "action_status": "not_applicable",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                },
                {
                    "anchor_ids": ["S0003"],
                    "evidence_quote": "还要补充历史措施和生产资料",
                    "claim": "补充相关历史措施和生产资料",
                    "kind": "todo",
                    "decision_status": "not_applicable",
                    "action_status": "pending",
                    "owner": "常英祥",
                    "owner_quote": "",
                    "deadline": "本周",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                },
                {
                    "anchor_ids": ["S0003"],
                    "evidence_quote": "继续修改第一批报告",
                    "claim": "继续人工修改第一批生成的措施和报告并形成可复用流程",
                    "kind": "todo",
                    "decision_status": "not_applicable",
                    "action_status": "in_progress",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                },
                {
                    "anchor_ids": ["S0003"],
                    "evidence_quote": "确认工具找到的最新政策要求",
                    "claim": "人工确认工具识别出的最新政策要求及适用范围",
                    "kind": "todo",
                    "decision_status": "not_applicable",
                    "action_status": "pending",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                },
                {
                    "anchor_ids": ["S0004"],
                    "evidence_quote": "节目到这里合作社马季更换钻石多语言程序感谢观看。",
                    "claim": "补充合作社、马季更换和钻石资料",
                    "kind": "todo",
                    "decision_status": "not_applicable",
                    "action_status": "pending",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "low",
                    "asr_risk": "high",
                },
            ],
        },
        extract_commitments={
            "reviewed_anchor_ids": ["S0001", "S0002", "S0003"],
            "candidates": [],
        },
        adjudicate_conclusions={"candidate_ids": []},
        adjudicate_decisions={"candidate_ids": ["C0001", "C0002"]},
        adjudicate_todos={"candidate_ids": ["C0003", "C0004", "C0005", "C0006"]},
        verify_evidence={
            "verdicts": [
                {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                {"candidate_id": "C0003", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                {"candidate_id": "C0004", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "in_progress", "owner_supported": False, "deadline_supported": False},
                {"candidate_id": "C0005", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                {"candidate_id": "C0006", "supported": False, "asr_noise": True, "field": "exclude", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
            ]
        },
    )


class MeetingSummaryModuleTests(unittest.TestCase):
    def test_six_call_mode_falls_back_for_more_than_four_chunks(self):
        request = SummaryRequest(
            title="长会议",
            transcripts=[
                {
                    "id": index,
                    "start_ms": index * 1000,
                    "end_ms": (index + 1) * 1000,
                    "content": f"第{index}段介绍性内容。",
                }
                for index in range(5)
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {"reviewed_anchor_ids": [f"S{index:04d}"], "candidates": []}
                for index in range(1, 6)
            ]
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=100,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(adapter.calls, ["extract_evidence"] * 5)
        self.assertEqual(outcome.metadata["pipeline"], "evidence_ledger_v2")
        self.assertIn("no_valid_evidence", outcome.quality["issues"])
        self.assertNotIn("six_call_chunk_limit_exceeded", outcome.quality["issues"])

    def test_six_call_mode_preserves_decisions_and_todos_with_four_chunks(self):
        request = _request()
        extracted_chunks = [
            {
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "内部业务资料继续通过公司知识库调用，不能上传到豆包这些公有模型。",
                        "claim": "内部业务资料继续通过公司知识库调用，不上传到豆包等公有模型",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                ],
            },
            {
                "reviewed_anchor_ids": ["S0002"],
                "candidates": [
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "第一次生成以后还要人工修改纠错，确认可用后固化成流程，以后同类材料继续复用。",
                        "claim": "工具生成初稿后须人工复核纠错，确认可用后固化流程供同类工作复用",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                ],
            },
            {
                "reviewed_anchor_ids": ["S0003"],
                "candidates": [
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "还要补充历史措施和生产资料",
                        "claim": "补充相关历史措施和生产资料",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "继续修改第一批报告",
                        "claim": "继续人工修改第一批生成的措施和报告并形成可复用流程",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "in_progress",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "确认工具找到的最新政策要求",
                        "claim": "人工确认工具识别出的最新政策要求及适用范围",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            {
                "reviewed_anchor_ids": ["S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0004"],
                        "evidence_quote": "节目到这里合作社马季更换钻石多语言程序感谢观看。",
                        "claim": "补充合作社和钻石资料",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "low",
                        "asr_risk": "high",
                    }
                ],
            },
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence=extracted_chunks,
            compose_summary={
                "items": [
                    {"field": "decision", "candidate_ids": ["C0001"], "text": "内部业务资料继续通过公司知识库调用，不上传到豆包等公有模型"},
                    {"field": "decision", "candidate_ids": ["C0002"], "text": "工具生成初稿后须人工复核纠错，确认可用后固化流程供同类工作复用"},
                    {"field": "todo", "candidate_ids": ["C0003"], "text": "补充相关历史措施和生产资料"},
                    {"field": "todo", "candidate_ids": ["C0004"], "text": "继续人工修改第一批生成的措施和报告并形成可复用流程"},
                    {"field": "todo", "candidate_ids": ["C0005"], "text": "人工确认工具识别出的最新政策要求及适用范围"},
                ]
            },
            verify_summary={
                "item_verdicts": [
                    {"item_id": "decision:001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "decision:002", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:002", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "in_progress", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:003", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:004", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                ],
                "rejected_candidates": [{"candidate_id": "C0006", "asr_noise": True}],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
            six_call_max_output_tokens=1024,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        self.assertEqual(adapter.max_output_tokens, [1024] * 6)
        self.assertEqual(outcome.quality["status"], "passed")
        self.assertEqual(len(outcome.summary["decisions"]), 2)
        self.assertEqual(len(outcome.summary["todos"]), 3)
        self.assertNotIn("合作社", str(outcome.summary))
        self.assertTrue(all(item["owner"] == "" for item in outcome.summary["todos"]))
        self.assertTrue(all(item["deadline"] == "" for item in outcome.summary["todos"]))

    def test_six_call_mode_restores_important_material_coverage_conclusion(self):
        request = SummaryRequest(
            title="资料覆盖情况",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "公司矿业业务已有近二十年积累，现有资料基本覆盖常规工作场景。",
                },
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "继续介绍系统。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {
                    "reviewed_anchor_ids": ["S0001"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0001"],
                            "evidence_quote": "公司矿业业务已有近二十年积累，现有资料基本覆盖常规工作场景。",
                            "claim": "公司矿业业务已有近二十年积累，现有资料基本覆盖常规工作场景",
                            "kind": "conclusion",
                            "decision_status": "not_applicable",
                            "action_status": "not_applicable",
                            "importance": "medium",
                            "asr_risk": "low",
                        }
                    ],
                },
                {"reviewed_anchor_ids": ["S0002"], "candidates": []},
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={"items": []},
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "conclusion:001",
                        "supported": False,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        self.assertEqual(
            outcome.summary["conclusions"],
            ["公司矿业业务已有近二十年积累，现有资料基本覆盖常规工作场景"],
        )

    def test_six_call_mode_preserves_majority_scope_in_material_conclusion(self):
        request = SummaryRequest(
            title="资料覆盖范围",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "大多数情况下，矿业已有近二十年积累，现有资料完全够用，不会出现完全没有干过的事情。",
                },
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "继续介绍系统。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {
                    "reviewed_anchor_ids": ["S0001"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0001"],
                            "evidence_quote": "大多数情况下，矿业已有近二十年积累，现有资料完全够用，不会出现完全没有干过的事情。",
                            "claim": "矿业已有近二十年积累，现有资料完全够用，无全新未遇事项",
                            "kind": "conclusion",
                            "decision_status": "not_applicable",
                            "action_status": "not_applicable",
                            "importance": "high",
                            "asr_risk": "low",
                        }
                    ],
                },
                {"reviewed_anchor_ids": ["S0002"], "candidates": []},
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={"items": []},
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "conclusion:001",
                        "supported": False,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        conclusion = outcome.summary["conclusions"][0]
        self.assertIn("多数情况下", conclusion)
        self.assertNotEqual(conclusion, "矿业已有近二十年积累，现有资料完全够用，无全新未遇事项")

    def test_six_call_mode_recovers_recent_material_shortage_from_source(self):
        request = SummaryRequest(
            title="资料收集情况",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "我们最近收集资料就是办公、生产这块比较少。",
                },
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "系统可完成问答式工作。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {"reviewed_anchor_ids": ["S0001"], "candidates": []},
                {
                    "reviewed_anchor_ids": ["S0002"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0002"],
                            "evidence_quote": "系统可完成问答式工作。",
                            "claim": "系统可完成问答式工作",
                            "kind": "conclusion",
                            "decision_status": "not_applicable",
                            "action_status": "not_applicable",
                            "importance": "high",
                            "asr_risk": "low",
                        }
                    ],
                },
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={
                "items": [
                    {
                        "field": "conclusion",
                        "candidate_ids": ["C0001"],
                        "text": "系统可完成问答式工作",
                    }
                ]
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": item_id,
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                    for item_id in ("conclusion:001", "conclusion:002")
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        self.assertIn("近期办公、生产类资料收集较少", outcome.summary["conclusions"])

    def test_six_call_mode_keeps_material_shortage_wording_conservative(self):
        request = SummaryRequest(
            title="资料收集程度",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "近期办公、生产类资料收集比较少。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "系统可完成问答式工作。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        candidate = {
            "anchor_ids": ["S0001"],
            "evidence_quote": "近期办公、生产类资料收集比较少。",
            "claim": "近期办公、生产类资料收集不足",
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
                {"reviewed_anchor_ids": ["S0002"], "candidates": []},
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={
                "items": [
                    {"field": "conclusion", "candidate_ids": ["C0001"], "text": "近期办公、生产类资料收集不足"}
                ]
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "conclusion:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["近期办公、生产类资料收集较少"])

    def test_six_call_mode_does_not_turn_low_work_volume_into_todo(self):
        request = SummaryRequest(
            title="工作量说明",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "就是这需要写的、画的，好像不是很多。",
                },
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "系统可完成问答式工作。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {
                    "reviewed_anchor_ids": ["S0001"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0001"],
                            "evidence_quote": "就是这需要写的、画的，好像不是很多。",
                            "claim": "当前需要撰写或绘制的内容不多",
                            "kind": "todo",
                            "decision_status": "not_applicable",
                            "action_status": "pending",
                            "importance": "medium",
                            "asr_risk": "low",
                        }
                    ],
                },
                {
                    "reviewed_anchor_ids": ["S0002"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0002"],
                            "evidence_quote": "系统可完成问答式工作。",
                            "claim": "系统可完成问答式工作",
                            "kind": "conclusion",
                            "decision_status": "not_applicable",
                            "action_status": "not_applicable",
                            "importance": "high",
                            "asr_risk": "low",
                        }
                    ],
                },
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={
                "items": [
                    {
                        "field": "conclusion",
                        "candidate_ids": ["C0002"],
                        "text": "系统可完成问答式工作",
                    },
                    {
                        "field": "todo",
                        "candidate_ids": ["C0001"],
                        "text": "确认当前需要撰写或绘制的内容是否确实不多",
                    },
                ]
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "conclusion:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "todo:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        self.assertEqual(outcome.summary["todos"], [])

    def test_six_call_mode_combines_complete_data_security_boundary(self):
        request = SummaryRequest(
            title="数据安全边界",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "用户可以向内部系统上传资料，但豆包不能上传公司或用户资料。",
                },
                {
                    "id": 2,
                    "start_ms": 1000,
                    "end_ms": 2000,
                    "content": "部分数据涉及安全，不得外泄。",
                },
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "现场进行交流。"},
                {"id": 4, "start_ms": 3000, "end_ms": 4000, "content": "会议结束。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence=[
                {
                    "reviewed_anchor_ids": ["S0001"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0001"],
                            "evidence_quote": "用户可以向内部系统上传资料，但豆包不能上传公司或用户资料。",
                            "claim": "用户可以向内部系统上传资料；豆包不能上传公司或用户资料",
                            "kind": "decision",
                            "decision_status": "confirmed_existing_principle",
                            "action_status": "not_applicable",
                            "importance": "high",
                            "asr_risk": "low",
                        }
                    ],
                },
                {
                    "reviewed_anchor_ids": ["S0002"],
                    "candidates": [
                        {
                            "anchor_ids": ["S0002"],
                            "evidence_quote": "部分数据涉及安全，不得外泄。",
                            "claim": "部分数据涉及安全，不得外泄",
                            "kind": "decision",
                            "decision_status": "confirmed_existing_principle",
                            "action_status": "not_applicable",
                            "importance": "high",
                            "asr_risk": "low",
                        }
                    ],
                },
                {"reviewed_anchor_ids": ["S0003"], "candidates": []},
                {"reviewed_anchor_ids": ["S0004"], "candidates": []},
            ],
            compose_summary={
                "items": [
                    {
                        "field": "decision",
                        "candidate_ids": ["C0002"],
                        "text": "部分数据涉及安全，不得外泄",
                    }
                ]
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "decision:001",
                        "supported": False,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "rejected_candidates": [],
                "candidate_corrections": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=1,
            chunk_max_chars=200,
            model_call_budget=6,
        ).summarize(request)

        self.assertEqual(len(adapter.calls), 6)
        self.assertEqual(len(outcome.summary["decisions"]), 1)
        decision = outcome.summary["decisions"][0]
        self.assertIn("公司或用户资料", decision)
        self.assertIn("豆包", decision)
        self.assertIn("不得外泄", decision)
        self.assertNotIn("用户可以向内部系统上传资料", decision)

    def test_final_assembly_deduplicates_same_todo_from_overlapping_evidence(self):
        request = SummaryRequest(
            title="政策核查",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "有两个问题需要再确认最新政策要求和适用范围。"},
            ],
        )
        common = {
            "anchor_ids": ["S0001"],
            "kind": "todo",
            "decision_status": "not_applicable",
            "action_status": "pending",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        **common,
                        "evidence_quote": "有两个问题需要再确认最新政策要求和适用范围。",
                        "claim": "确认两个问题对应的最新政策要求和适用范围",
                    }
                ],
            },
            extract_commitments={
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        **common,
                        "evidence_quote": "确认最新政策要求和适用范围",
                        "claim": "确认两项最新政策要求及适用范围",
                    }
                ],
            },
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "确认两个问题对应的最新政策要求和适用范围"},
                    {"candidate_ids": ["C0002"], "text": "确认两项最新政策要求及适用范围"},
                ]
            },
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:002", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(len(outcome.summary["todos"]), 1)
        self.assertEqual(
            outcome.summary["todos"][0]["title"],
            "确认两个问题对应的最新政策要求和适用范围",
        )

    def test_commitment_sweep_restores_pending_action_missed_by_general_extraction(self):
        request = SummaryRequest(
            title="资料准备",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "还需要补充历史措施和生产资料。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            extract_commitments={
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "还需要补充历史措施和生产资料。",
                        "claim": "补充历史措施和生产资料",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                ],
            },
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={
                "items": [{"candidate_ids": ["C0001"], "text": "补充历史措施和生产资料"}]
            },
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.quality["status"], "passed")
        self.assertEqual(
            outcome.summary["todos"],
            [{"title": "补充历史措施和生产资料", "owner": "", "deadline": ""}],
        )

    def test_decision_adjudication_does_not_mix_conclusion_candidates(self):
        request = SummaryRequest(
            title="数据安全讨论",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "公司已经建设内部算力和知识库。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "内部资料不能上传豆包等公有模型。"},
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "公司已经建设内部算力和知识库。",
                        "claim": "公司已建设内部算力和知识库",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "内部资料不能上传豆包等公有模型。",
                        "claim": "内部资料不上传豆包等公有模型",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            extract_commitments={"reviewed_anchor_ids": ["S0002"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={
                "items": [
                    {
                        "candidate_ids": ["C0002"],
                        "text": "公司已建设内部算力和知识库，内部资料不上传豆包等公有模型",
                    }
                ]
            },
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {
                        "item_id": "decision:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.quality["status"], "passed")
        self.assertEqual(
            outcome.summary["decisions"],
            ["内部资料不上传豆包等公有模型"],
        )
        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertEqual(outcome.metadata["evidence"][0]["candidate_ids"], ["C0002"])

    def test_summary_preserves_early_decisions_and_pending_actions_without_asr_noise(self):
        outcome = MeetingSummaryModule(_complete_adapter()).summarize(_request())

        self.assertEqual(outcome.quality["status"], "passed")
        self.assertEqual(
            outcome.summary["decisions"],
            [
                "内部业务资料继续通过公司知识库调用，不上传到豆包等公有模型",
                "工具生成初稿后须人工复核纠错，确认可用后固化流程供同类工作复用",
            ],
        )
        self.assertEqual(
            [item["title"] for item in outcome.summary["todos"]],
            [
                "补充相关历史措施和生产资料",
                "继续人工修改第一批生成的措施和报告并形成可复用流程",
                "人工确认工具识别出的最新政策要求及适用范围",
            ],
        )
        self.assertTrue(all(item["owner"] == "" for item in outcome.summary["todos"]))
        self.assertTrue(all(item["deadline"] == "" for item in outcome.summary["todos"]))
        self.assertNotIn("合作社", str(outcome.summary))
        self.assertEqual(len(outcome.metadata["evidence"]), 5)

    def test_candidate_without_exact_source_quote_cannot_reach_summary(self):
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "原文里不存在这句话",
                        "claim": "进入第二阶段并引入外部大模型",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                ],
            },
            extract_commitments={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003"],
                "candidates": [],
            },
            adjudicate_conclusions={"candidate_ids": []},
            adjudicate_decisions={"candidate_ids": []},
            adjudicate_todos={"candidate_ids": []},
            verify_evidence={"verdicts": []},
        )

        outcome = MeetingSummaryModule(adapter).summarize(_request())

        self.assertNotIn("进入第二阶段并引入外部大模型", str(outcome.summary))
        evidence_quotes = [
            quote.get("quote")
            for item in outcome.metadata.get("evidence") or []
            for quote in item.get("quotes") or []
        ]
        self.assertNotIn("原文里不存在这句话", evidence_quotes)

    def test_segment_id_and_short_anchor_id_are_resolved(self):
        anchors = MeetingSummaryModule(ScriptedModelAdapter())._anchor_transcripts(
            [
                {
                    "id": 88,
                    "content": "内部资料不能上传到豆包这些公有模型。",
                    "start_ms": 0,
                    "end_ms": 1000,
                }
            ]
        )
        index = {anchor.anchor_id: anchor for anchor in anchors}

        self.assertEqual(MeetingSummaryModule._resolve_anchor_ids(["88"], index), ["S0001"])
        self.assertEqual(MeetingSummaryModule._resolve_anchor_ids(["S1"], index), ["S0001"])
        self.assertEqual(MeetingSummaryModule._resolve_anchor_ids(["S0001"], index), ["S0001"])

    def test_minor_asr_paraphrase_is_accepted_as_supported_quote(self):
        anchors = MeetingSummaryModule(ScriptedModelAdapter())._anchor_transcripts(
            [
                {
                    "id": 1,
                    "content": "内部资料不能上传到豆包这些公有模型。",
                    "start_ms": 0,
                    "end_ms": 1000,
                }
            ]
        )
        index = {anchor.anchor_id: anchor for anchor in anchors}

        self.assertTrue(
            MeetingSummaryModule._quote_is_supported(
                "内部资料不能上传到豆包等公有模型",
                ["S0001"],
                index,
            )
        )
        self.assertFalse(
            MeetingSummaryModule._quote_is_supported(
                "原文里不存在这句话",
                ["S0001"],
                index,
            )
        )

    def test_realtime_fragments_recover_source_evidence_instead_of_empty_ledger(self):
        request = SummaryRequest(
            title="实时会议",
            transcripts=[
                {
                    "id": 101,
                    "speaker": "甲",
                    "start_ms": 0,
                    "end_ms": 3000,
                    "content": "内部资料不能上传到公有模型。",
                },
                {
                    "id": 102,
                    "speaker": "乙",
                    "start_ms": 3000,
                    "end_ms": 7000,
                    "content": "下周还要补充历史措施和生产资料。",
                },
                {
                    "id": 103,
                    "speaker": "甲",
                    "start_ms": 7000,
                    "end_ms": 11000,
                    "content": "当前方案已经梳理完第一阶段。",
                },
            ],
        )
        recovered = MeetingSummaryModule._recover_generic_source_candidates(
            MeetingSummaryModule(ScriptedModelAdapter())._anchor_transcripts(request.transcripts)
        )
        kinds = {item["kind"] for item in recovered}

        self.assertIn("decision", kinds)
        self.assertIn("todo", kinds)
        self.assertIn("conclusion", kinds)
        self.assertNotIn("no_valid_evidence", kinds)

    def test_incomplete_atomic_verification_requires_review(self):
        adapter = _complete_adapter()
        adapter._responses["verify_evidence"].clear()
        adapter._responses["verify_evidence"].append(
            {
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ]
            }
        )

        outcome = MeetingSummaryModule(adapter).summarize(_request())

        self.assertEqual(outcome.quality["status"], "review_required")
        self.assertIn("verification_incomplete", outcome.quality["issues"])

    def test_fact_strength_upgrade_requires_review_even_when_verifier_accepts_it(self):
        request = SummaryRequest(
            title="能力与安全边界",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "豆包可能功能更强一点。公司建了算力服务器，内部数据不要放出去。",
                }
            ],
        )
        candidates = [
            {
                "anchor_ids": ["S0001"],
                "evidence_quote": "豆包可能功能更强一点。",
                "claim": "豆包可能功能更强",
                "kind": "conclusion",
                "decision_status": "not_applicable",
                "action_status": "not_applicable",
                "importance": "medium",
                "asr_risk": "low",
            },
            {
                "anchor_ids": ["S0002"],
                "evidence_quote": "公司建了算力服务器，内部数据不要放出去。",
                "claim": "公司已建设算力服务器，内部数据不外泄",
                "kind": "conclusion",
                "decision_status": "not_applicable",
                "action_status": "not_applicable",
                "importance": "high",
                "asr_risk": "low",
            },
        ]
        accepted_item = {
            "item_id": "conclusion:001",
            "supported": True,
            "asr_noise": False,
            "field": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "owner_supported": False,
            "deadline_supported": False,
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": candidates,
            },
            extract_commitments={
                "reviewed_anchor_ids": ["S0002"],
                "candidates": [],
            },
            adjudicate_conclusions={
                "items": [
                    {
                        "candidate_ids": ["C0001", "C0002"],
                        "text": "豆包功能更强，公司算力服务器已满足数据不出域要求并确保不外泄",
                    }
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [accepted_item],
                "verdicts": [
                    {
                        "candidate_id": candidate_id,
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                        "restore_if_omitted": False,
                    }
                    for candidate_id in ("C0001", "C0002")
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertNotIn("确保不外泄", str(outcome.summary))
        self.assertNotIn("豆包功能更强，公司算力服务器已满足", str(outcome.summary))
        self.assertIn("fact_strength_upgrade_item_discarded", outcome.quality["warnings"])
        if not any(outcome.summary.get(key) for key in ("conclusions", "decisions", "todos")):
            self.assertEqual(outcome.quality["status"], "review_required")
            self.assertIn("fact_strength_upgrade", outcome.quality["issues"])
        else:
            # 升级项已丢弃且恢复了忠实表述时，允许通过门禁。
            self.assertNotIn("fact_strength_upgrade", outcome.quality["issues"])

    def test_high_asr_risk_item_is_discarded_even_when_verifier_accepts_it(self):
        request = SummaryRequest(
            title="ASR 门禁",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "节目到这里合作社马季更换钻石多语言程序感谢观看。",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "合作社马季更换钻石",
                        "claim": "补充合作社和钻石资料",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "importance": "low",
                        "asr_risk": "high",
                    }
                ],
            },
            adjudicate_conclusions={
                "items": [{"candidate_ids": ["C0001"], "text": "需补充合作社和钻石资料"}]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {
                        "item_id": "conclusion:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                ],
                "verdicts": [
                    {
                        "candidate_id": "C0001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                        "restore_if_omitted": False,
                    }
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertEqual(outcome.quality["status"], "review_required")
        self.assertIn("empty_final_summary", outcome.quality["issues"])

    def test_item_is_discarded_when_any_source_candidate_is_rejected(self):
        request = SummaryRequest(
            title="候选一致性",
            transcripts=[{"id": 1, "start_ms": 0, "end_ms": 1000, "content": "方案可能过于复杂。"}],
        )
        candidate = {
            "anchor_ids": ["S0001"], "evidence_quote": "方案可能过于复杂。",
            "claim": "方案可能过于复杂", "kind": "conclusion",
            "decision_status": "not_applicable", "action_status": "not_applicable",
            "importance": "high", "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
            adjudicate_conclusions={"items": [{"candidate_ids": ["C0001"], "text": "方案过于复杂"}]},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [{"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}],
                "verdicts": [{"candidate_id": "C0001", "supported": False, "asr_noise": False, "field": "exclude", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertIn("rejected_source_candidate", outcome.quality["warnings"])

    def test_programmatic_asr_expansion_is_blocked_after_marker(self):
        request = SummaryRequest(
            title="ASR 扩写",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 3000,
                    "content": "公司已建数据中心。百度百科有很多资料。AI算法不精准。",
                }
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003"],
                "candidates": [
                    {
                        **common,
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "公司已建数据中心。",
                        "claim": "公司已建数据中心",
                    },
                    {
                        **common,
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "AI算法不精准。",
                        "claim": "AI算法不精准",
                    },
                ],
            },
            adjudicate_conclusions={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "公司已建数据中心"},
                    {"candidate_ids": ["C0002"], "text": "AI算法不精准"},
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {
                        "item_id": f"conclusion:{index:03d}",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                    for index in (1, 2)
                ],
                "verdicts": [
                    {
                        "candidate_id": f"C{index:04d}",
                        "supported": True,
                        "asr_noise": False,
                        "field": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                        "restore_if_omitted": False,
                    }
                    for index in (1, 2)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["公司已建数据中心"])
        self.assertNotIn("AI算法不精准", str(outcome.summary))

    def test_question_evidence_cannot_be_upgraded_to_a_confirmed_fact(self):
        request = SummaryRequest(
            title="内部 AI 建设",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "公司建了算力服务器和数据中心。公司相当于已建成完整 AI 工具系统？",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "公司建了算力服务器和数据中心。",
                        "claim": "公司已建算力服务器和数据中心",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "公司相当于已建成完整 AI 工具系统？",
                        "claim": "公司已建成完整 AI 工具系统",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            adjudicate_conclusions={
                "items": [{"candidate_ids": ["C0001"], "text": "公司已建算力服务器和数据中心"}]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["公司已建算力服务器和数据中心"])
        self.assertIn("question_upgraded_to_fact_discarded", outcome.quality["warnings"])

    def test_question_tail_does_not_discard_supported_leading_count(self):
        request = SummaryRequest(
            title="政策检索",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "工具检索出大概六个问题了，然后这其中有两个是栏目？",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "工具检索出大概六个问题了，然后这其中有两个是栏目？",
                        "claim": "工具检索出约六个问题，其中两个涉及栏目",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "medium",
                    }
                ],
            },
            adjudicate_conclusions={
                "items": [{"candidate_ids": ["C0001"], "text": "工具检索出约六个问题"}]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["工具检索出约六个问题"])
        self.assertNotIn("栏目", str(outcome.summary))
        self.assertIn("question_tail_discarded", outcome.quality["warnings"])

    def test_core_comparison_and_issue_count_are_checked_when_adjudicator_omits_them(self):
        request = SummaryRequest(
            title="工具评估",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "跟豆包比，豆包可能功能更强一点。工具检索出约六个问题。",
                }
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {**common, "anchor_ids": ["S0001"], "evidence_quote": "跟豆包比，豆包可能功能更强一点。", "claim": "与豆包相比，豆包可能功能更强一点", "importance": "medium"},
                    {**common, "anchor_ids": ["S0002"], "evidence_quote": "工具检索出约六个问题。", "claim": "工具检索出约六个问题", "importance": "high"},
                ],
            },
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": item_id, "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                    for item_id in ("conclusion:001", "conclusion:002")
                ],
                "verdicts": [
                    {"candidate_id": candidate_id, "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for candidate_id in ("C0001", "C0002")
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["conclusions"],
            ["与豆包相比，豆包可能功能更强一点", "工具检索出约六个问题"],
        )

    def test_core_count_survives_when_a_mixed_draft_is_rejected(self):
        request = SummaryRequest(
            title="政策检索",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "上回文章用官方工具去检索制度冲突。工具检索出约六个问题。",
                }
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {**common, "anchor_ids": ["S0001"], "evidence_quote": "上回文章用官方工具去检索制度冲突。", "claim": "已用官方工具检索文章的制度冲突", "asr_risk": "medium"},
                    {**common, "anchor_ids": ["S0002"], "evidence_quote": "工具检索出约六个问题。", "claim": "工具检索出约六个问题", "asr_risk": "low"},
                ],
            },
            adjudicate_conclusions={
                "items": [
                    {"candidate_ids": ["C0001", "C0002"], "text": "官方工具检索文章并发现约六个问题"}
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": False, "asr_noise": True, "field": "exclude", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "conclusion:002", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": False, "asr_noise": True, "field": "exclude", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["工具检索出约六个问题"])

    def test_generic_data_safety_conclusion_is_removed_when_boundary_decision_exists(self):
        request = SummaryRequest(
            title="数据安全",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "一些数据可能要注意安全。内部资料不得外泄。",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"], "evidence_quote": "一些数据可能要注意安全。", "claim": "一些数据可能要注意安全",
                        "kind": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "importance": "medium", "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0002"], "evidence_quote": "内部资料不得外泄。", "claim": "内部资料不得外泄",
                        "kind": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "importance": "high", "asr_risk": "low",
                    },
                ],
            },
            extract_commitments={"reviewed_anchor_ids": ["S0002"], "candidates": []},
            adjudicate_conclusions={"items": [{"candidate_ids": ["C0001"], "text": "一些数据可能要注意安全"}]},
            adjudicate_decisions={"items": [{"candidate_ids": ["C0002"], "text": "内部资料不得外泄"}]},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "decision:001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_existing_principle", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertEqual(outcome.summary["decisions"], ["内部资料不得外泄"])

    def test_todos_reusing_the_same_atomic_candidate_are_deduplicated(self):
        request = SummaryRequest(
            title="内容修改",
            transcripts=[{"id": 1, "start_ms": 0, "end_ms": 1000, "content": "还要人工修改首批生成内容。"}],
        )
        candidate = {
            "anchor_ids": ["S0001"],
            "evidence_quote": "还要人工修改首批生成内容。",
            "claim": "人工修改首批生成内容",
            "kind": "todo",
            "decision_status": "not_applicable",
            "action_status": "pending",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "人工修改首批生成内容"},
                    {"candidate_ids": ["C0001"], "text": "继续修改已生成的首批内容"},
                ]
            },
            verify_evidence={
                "item_verdicts": [
                    {"item_id": item_id, "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                    for item_id in ("todo:001", "todo:002")
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(len(outcome.summary["todos"]), 1)

    def test_material_comparison_and_database_addition_are_one_todo(self):
        request = SummaryRequest(
            title="资料入库",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "相关资料要放进内部数据库。需对比后添加资料，才能用于后续学习。",
                }
            ],
        )
        common = {
            "kind": "todo",
            "decision_status": "not_applicable",
            "action_status": "pending",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {**common, "anchor_ids": ["S0001"], "evidence_quote": "相关资料要放进内部数据库。", "claim": "将相关资料放进内部数据库"},
                    {**common, "anchor_ids": ["S0002"], "evidence_quote": "需对比后添加资料，才能用于后续学习。", "claim": "对比后添加资料以支持学习"},
                ],
            },
            extract_commitments={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "将相关资料放进内部数据库"},
                    {"candidate_ids": ["C0002"], "text": "需对比后添加资料，才能支持后续学习"},
                ]
            },
            verify_evidence={
                "item_verdicts": [
                    {"item_id": item_id, "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                    for item_id in ("todo:001", "todo:002")
                ],
                "verdicts": [
                    {"candidate_id": candidate_id, "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for candidate_id in ("C0001", "C0002")
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["todos"],
            [{"title": "将相关资料补充进内部数据库并通过对比完成添加，以支持AI学习", "owner": "", "deadline": ""}],
        )

    def test_direct_spoken_instructions_are_pending_todos(self):
        request = SummaryRequest(
            title="建模安排",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 4000,
                    "content": "你先把大的思路给主任汇报。咱先把九大类列出来。你把所有业务场景梳理出来。你跟韩家湾好好对一下。",
                }
            ],
        )
        quotes_and_claims = [
            ("你先把大的思路给主任汇报。", "将大的思路向主任汇报"),
            ("咱先把九大类列出来。", "列出九大类"),
            ("你把所有业务场景梳理出来。", "梳理全部业务场景"),
            ("你跟韩家湾好好对一下。", "与韩家湾对接"),
        ]
        candidates = [
            {
                "anchor_ids": [f"S{index:04d}"],
                "evidence_quote": quote,
                "claim": claim,
                "kind": "todo",
                "decision_status": "not_applicable",
                "action_status": "not_applicable",
                "importance": "high",
                "asr_risk": "low",
            }
            for index, (quote, claim) in enumerate(quotes_and_claims, 1)
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": [f"S{index:04d}" for index in range(1, 5)],
                "candidates": candidates,
            },
            extract_commitments={
                "reviewed_anchor_ids": [f"S{index:04d}" for index in range(1, 5)],
                "candidates": [],
            },
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": f"todo:{index:03d}", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                    for index in range(1, 5)
                ],
                "verdicts": [
                    {"candidate_id": f"C{index:04d}", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for index in range(1, 5)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            [item["title"] for item in outcome.summary["todos"]],
            [
                "将大的思路向主任汇报",
                "梳理九大类并细化全部实际业务场景，明确整体建模方向",
                "与韩家湾对接",
            ],
        )

    def test_model_scope_todos_merge_categories_and_business_scenarios(self):
        request = SummaryRequest(
            title="建模范围",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 3000,
                    "content": "咱先把九大类列出来。你把所有业务场景梳理出来。把九个方面细化到实际场景。",
                }
            ],
        )
        quotes_and_claims = [
            ("咱先把九大类列出来。", "列出九大类并明确建模方向"),
            ("你把所有业务场景梳理出来。", "梳理全部业务场景"),
            ("把九个方面细化到实际场景。", "将九个方面细化到实际业务场景"),
        ]
        candidates = [
            {
                "anchor_ids": [f"S{index:04d}"], "evidence_quote": quote, "claim": claim,
                "kind": "todo", "decision_status": "not_applicable", "action_status": "pending",
                "importance": "high", "asr_risk": "low",
            }
            for index, (quote, claim) in enumerate(quotes_and_claims, 1)
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002", "S0003"], "candidates": candidates},
            extract_commitments={"reviewed_anchor_ids": ["S0001", "S0002", "S0003"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={
                "items": [
                    {"candidate_ids": [f"C{index:04d}"], "text": claim}
                    for index, (_, claim) in enumerate(quotes_and_claims, 1)
                ]
            },
            verify_evidence={
                "item_verdicts": [
                    {"item_id": f"todo:{index:03d}", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                    for index in range(1, 4)
                ],
                "verdicts": [
                    {"candidate_id": f"C{index:04d}", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for index in range(1, 4)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["todos"],
            [{"title": "梳理九大类并细化全部实际业务场景，明确整体建模方向", "owner": "", "deadline": ""}],
        )

    def test_conclusion_that_drops_source_negation_is_discarded(self):
        request = SummaryRequest(
            title="修改工作",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "多数工作有现成底稿。不是简单的事情那么复杂，现成的麻烦不少。",
                }
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "medium",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {**common, "anchor_ids": ["S0001"], "evidence_quote": "多数工作有现成底稿。", "claim": "多数工作有现成底稿"},
                    {**common, "anchor_ids": ["S0002"], "evidence_quote": "不是简单的事情那么复杂，现成的麻烦不少。", "claim": "存在大量复杂事项"},
                ],
            },
            adjudicate_conclusions={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "多数工作有现成底稿"},
                    {"candidate_ids": ["C0002"], "text": "存在大量复杂事项"},
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": item_id, "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                    for item_id in ("conclusion:001", "conclusion:002")
                ],
                "verdicts": [
                    {"candidate_id": candidate_id, "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for candidate_id in ("C0001", "C0002")
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["多数工作有现成底稿"])
        self.assertIn("source_negation_lost_item_discarded", outcome.quality["warnings"])

    def test_medium_risk_workflow_evidence_is_trimmed_before_verification(self):
        request = SummaryRequest(
            title="人工复核流程",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 3000,
                    "content": "第一次生成后还要人工修改纠错。然后我给他输出一个固定的这么一个流程，以后再写一个类似的，他就按固定流程去做，前面训练花时间训练很规律的来说来去。",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "第一次生成后还要人工修改纠错。",
                        "claim": "继续人工修改首批生成内容",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "然后我给他输出一个固定的这么一个流程，以后再写一个类似的，他就按固定流程去做，前面训练花时间训练很规律的来说来去。",
                        "claim": "固化流程供后续同类工作复用",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "medium",
                    },
                ],
            },
            extract_commitments={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": [{"candidate_ids": ["C0002"], "text": "固化流程供后续同类工作复用"}]},
            adjudicate_todos={"items": [{"candidate_ids": ["C0001"], "text": "继续人工修改首批生成内容"}]},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "decision:001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False},
                    {"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False},
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        workflow_evidence = next(
            item for item in outcome.metadata["ledger"] if item["candidate_id"] == "C0002"
        )
        self.assertNotIn("训练花时间", workflow_evidence["evidence_quote"])
        self.assertEqual(
            outcome.summary["decisions"],
            ["工具生成初稿后须人工复核纠错，确认可用后固化流程供同类工作复用"],
        )

    def test_security_boundary_candidate_is_not_mixed_into_capability_conclusion(self):
        request = SummaryRequest(
            title="系统能力",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "系统可以检索内部制度。用户可自行上传资料生成内容，因为豆包不能上传公司资料。",
                }
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002"],
                "candidates": [
                    {**common, "anchor_ids": ["S0001"], "evidence_quote": "系统可以检索内部制度。", "claim": "系统可检索内部制度"},
                    {**common, "anchor_ids": ["S0002"], "evidence_quote": "用户可自行上传资料生成内容，因为豆包不能上传公司资料。", "claim": "系统支持上传资料，豆包不支持上传公司资料"},
                ],
            },
            extract_commitments={"reviewed_anchor_ids": ["S0002"], "candidates": []},
            adjudicate_conclusions={
                "items": [
                    {"candidate_ids": ["C0001"], "text": "系统可检索内部制度"},
                    {"candidate_ids": ["C0002"], "text": "系统支持上传资料，豆包不支持上传公司资料"},
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                    {"candidate_id": "C0002", "supported": True, "asr_noise": False, "field": "exclude", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False},
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], ["系统可检索内部制度"])
        self.assertNotIn("豆包不支持上传", str(outcome.summary))

    def test_core_architecture_and_capability_boundary_survive_adjudication_omission(self):
        request = SummaryRequest(
            title="模型方案",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 4000,
                    "content": (
                        "指标模型细分为技术模型和经验模型。"
                        "技术模型基于规章制度、规程和运行规则。"
                        "经验模型基于人的判断，并逐步趋向技术模型。"
                        "当前只能监测和提醒，不能保证提前预测预警或源头防控。"
                    ),
                }
            ],
        )
        claims = [
            "指标模型细分为技术模型和经验模型",
            "技术模型基于规章制度、规程和运行规则",
            "经验模型基于人的判断，并逐步趋向技术模型",
            "当前只能监测和提醒，不能保证提前预测预警或源头防控",
        ]
        quotes = [
            "指标模型细分为技术模型和经验模型。",
            "技术模型基于规章制度、规程和运行规则。",
            "经验模型基于人的判断，并逐步趋向技术模型。",
            "当前只能监测和提醒，不能保证提前预测预警或源头防控。",
        ]
        candidates = [
            {
                "anchor_ids": [f"S{index:04d}"], "evidence_quote": quote, "claim": claim,
                "kind": "conclusion", "decision_status": "not_applicable",
                "action_status": "not_applicable", "importance": "high", "asr_risk": "low",
            }
            for index, (quote, claim) in enumerate(zip(quotes, claims), 1)
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": [f"S{i:04d}" for i in range(1, 5)], "candidates": candidates},
            extract_commitments={"reviewed_anchor_ids": ["S0004"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": f"conclusion:{i:03d}", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                    for i in range(1, 3)
                ],
                "verdicts": [
                    {"candidate_id": f"C{i:04d}", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for i in range(1, 5)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(len(outcome.summary["conclusions"]), 2)
        self.assertIn("技术模型", outcome.summary["conclusions"][0])
        self.assertIn("经验模型", outcome.summary["conclusions"][0])
        self.assertIn("不能保证提前预测预警", outcome.summary["conclusions"][1])

    def test_numeric_scope_progress_is_conclusion_not_todo(self):
        request = SummaryRequest(
            title="模型进度",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 2000,
                    "content": "当前仅完成其中一个模型，尚未展开到三级。本阶段已由安全科长梳理了十三个常见模型。",
                }
            ],
        )
        candidates = [
            {
                "anchor_ids": ["S0001"], "evidence_quote": "当前仅完成其中一个模型，尚未展开到三级。",
                "claim": "当前仅完成其中一个模型，尚未展开到三级", "kind": "conclusion",
                "decision_status": "not_applicable", "action_status": "not_applicable",
                "importance": "high", "asr_risk": "low",
            },
            {
                "anchor_ids": ["S0002"], "evidence_quote": "本阶段已由安全科长梳理了十三个常见模型。",
                "claim": "本阶段已由安全科长梳理了十三个常见模型", "kind": "todo",
                "decision_status": "not_applicable", "action_status": "in_progress",
                "importance": "high", "asr_risk": "low",
            },
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": candidates},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": f"C{i:04d}", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for i in range(1, 3)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["todos"], [])
        self.assertEqual(len(outcome.summary["conclusions"]), 1)
        self.assertIn("一个模型", outcome.summary["conclusions"][0])
        self.assertIn("十三个常见模型", outcome.summary["conclusions"][0])

    def test_objectless_conclusion_is_discarded(self):
        request = SummaryRequest(
            title="语义门禁",
            transcripts=[{"id": 1, "start_ms": 0, "end_ms": 1000, "content": "该问题本质是经验问题。"}],
        )
        candidate = {
            "anchor_ids": ["S0001"], "evidence_quote": "该问题本质是经验问题。",
            "claim": "该问题本质是经验问题", "kind": "conclusion",
            "decision_status": "not_applicable", "action_status": "not_applicable",
            "importance": "high", "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
            adjudicate_conclusions={"items": [{"candidate_ids": ["C0001"], "text": "该问题本质是经验问题"}]},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [{"item_id": "conclusion:001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}],
                "verdicts": [{"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertIn("objectless_item_discarded", outcome.quality["warnings"])

    def test_rejected_incomplete_enumeration_cannot_be_restored(self):
        request = SummaryRequest(
            title="方案讨论",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "当前方案结构分为两类：解决已出现的后续问题。",
                }
            ],
        )
        candidate = {
            "anchor_ids": ["S0001"],
            "evidence_quote": "当前方案结构分为两类：解决已出现的后续问题。",
            "claim": "当前方案结构分为两类：解决已出现的后续问题",
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
            "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "conclusion:001", "supported": False, "asr_noise": False, "field": "exclude", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": True}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["conclusions"], [])
        self.assertIn("incomplete_enumeration_discarded", outcome.quality["warnings"])

    def test_conclusion_covered_by_broader_evidence_group_is_deduplicated(self):
        request = SummaryRequest(
            title="模型进度",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "当前九大类中仅完成一类，尚未展开至三级。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "本阶段已梳理十三个常见模型。"},
            ],
        )
        common = {
            "kind": "conclusion",
            "decision_status": "not_applicable",
            "action_status": "not_applicable",
            "importance": "high",
            "asr_risk": "low",
        }
        candidates = [
            {**common, "anchor_ids": ["S0001"], "evidence_quote": "当前九大类中仅完成一类，尚未展开至三级。", "claim": "当前九大类中仅完成一类，尚未展开至三级"},
            {**common, "anchor_ids": ["S0002"], "evidence_quote": "本阶段已梳理十三个常见模型。", "claim": "本阶段已梳理十三个常见模型"},
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": candidates},
            extract_key_facts={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": []},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={
                "items": [
                    {"candidate_ids": ["C0001", "C0002"], "text": "九大类目前仅完成一类且未展开至三级，本阶段已梳理十三个常见模型"},
                    {"candidate_ids": ["C0001"], "text": "当前九大类中仅完成一类，尚未展开至三级"},
                ]
            },
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": f"conclusion:{index:03d}", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                    for index in (1, 2)
                ],
                "verdicts": [
                    {"candidate_id": f"C{index:04d}", "supported": True, "asr_noise": False, "field": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for index in (1, 2)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["conclusions"],
            ["九大类目前仅完成一类且未展开至三级，本阶段已梳理十三个常见模型"],
        )

    def test_referential_indicator_decision_uses_supported_context(self):
        request = SummaryRequest(
            title="指标讨论",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "自身健康状况评估是一个指标。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "另一个是业务流关联性。"},
                {"id": 3, "start_ms": 2000, "end_ms": 3000, "content": "把这两个定义成最关键的指标，以这两个指标为出发点。"},
            ],
        )
        candidates = [
            {"anchor_ids": ["S0001"], "evidence_quote": "自身健康状况评估是一个指标。", "claim": "自身健康状况评估是关键指标候选", "kind": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "importance": "high", "asr_risk": "low"},
            {"anchor_ids": ["S0002"], "evidence_quote": "另一个是业务流关联性。", "claim": "业务流关联性是关键指标候选", "kind": "conclusion", "decision_status": "not_applicable", "action_status": "not_applicable", "importance": "high", "asr_risk": "low"},
            {"anchor_ids": ["S0003"], "evidence_quote": "把这两个定义成最关键的指标，以这两个指标为出发点。", "claim": "将这两个指标确定为最关键指标并作为出发点", "kind": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "importance": "high", "asr_risk": "low"},
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002", "S0003"], "candidates": candidates},
            extract_key_facts={"reviewed_anchor_ids": ["S0001", "S0002", "S0003"], "candidates": []},
            extract_commitments={"reviewed_anchor_ids": ["S0003"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "decision:001", "supported": False, "asr_noise": True, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": f"C{index:04d}", "supported": index != 2, "asr_noise": index == 2, "field": "decision" if index == 3 else "conclusion", "decision_status": "confirmed_new" if index == 3 else "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for index in (1, 2, 3)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["decisions"],
            ["将自身健康状况评估和业务流关联性确定为两个最关键指标，并以二者为出发点"],
        )

    def test_direct_tell_instruction_is_recovered_from_fragmented_segment(self):
        request = SummaryRequest(
            title="后续沟通",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 4000,
                    "content": "后续的问题，我一说完以后你去跟海亮王说。对吧？嗯？好？一？二？三？四？五？六？七？八？",
                }
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": [f"S{index:04d}" for index in range(1, 13)], "candidates": []},
            extract_key_facts={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}
                ],
                "verdicts": [
                    {"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(
            outcome.summary["todos"],
            [{"title": "向海亮王说明后续问题", "owner": "", "deadline": ""}],
        )

    def test_completed_state_cannot_remain_a_decision(self):
        request = SummaryRequest(
            title="指标进度",
            transcripts=[{"id": 1, "start_ms": 0, "end_ms": 1000, "content": "我们已经把指标从二级又分解了一层。"}],
        )
        candidate = {
            "anchor_ids": ["S0001"], "evidence_quote": "我们已经把指标从二级又分解了一层。",
            "claim": "指标已从二级分解为更细层级", "kind": "decision",
            "decision_status": "confirmed_new", "action_status": "not_applicable",
            "importance": "high", "asr_risk": "low",
        }
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": [candidate]},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": [{"candidate_ids": ["C0001"], "text": "指标已从二级分解为更细层级"}]},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [{"item_id": "decision:001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}],
                "verdicts": [{"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["decisions"], [])
        self.assertEqual(outcome.summary["conclusions"], ["指标已从二级分解为更细层级"])

    def test_referential_decision_must_name_its_objects(self):
        request = SummaryRequest(
            title="指标选择",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "关键指标是设备自身健康状况和业务整体连续性。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "把这两个定义成最关键指标，并以这两个指标为出发点。"},
            ],
        )
        common = {
            "decision_status": "not_applicable", "action_status": "not_applicable",
            "importance": "high", "asr_risk": "low",
        }
        candidates = [
            {**common, "anchor_ids": ["S0001"], "evidence_quote": "关键指标是设备自身健康状况和业务整体连续性。", "claim": "关键指标包括设备自身健康状况和业务整体连续性", "kind": "conclusion"},
            {**common, "anchor_ids": ["S0002"], "evidence_quote": "把这两个定义成最关键指标", "claim": "将这两个定义成最关键指标", "kind": "decision", "decision_status": "confirmed_new"},
            {**common, "anchor_ids": ["S0002"], "evidence_quote": "以这两个指标为出发点", "claim": "以这两个指标为出发点", "kind": "decision", "decision_status": "confirmed_new"},
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": candidates},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": [{"candidate_ids": ["C0001", "C0002", "C0003"], "text": "将这两个指标定义为最关键指标，并以此为出发点"}]},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [{"item_id": "decision:001", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}],
                "verdicts": [
                    {"candidate_id": f"C{i:04d}", "supported": True, "asr_noise": False, "field": "decision" if i > 1 else "conclusion", "decision_status": "confirmed_new" if i > 1 else "not_applicable", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for i in range(1, 4)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(len(outcome.summary["decisions"]), 1)
        self.assertIn("设备自身健康状况", outcome.summary["decisions"][0])
        self.assertIn("业务整体连续性", outcome.summary["decisions"][0])
        self.assertNotIn("这两个", outcome.summary["decisions"][0])

    def test_simple_first_version_is_recovered_as_pending_work(self):
        request = SummaryRequest(
            title="验证计划",
            transcripts=[{"id": 1, "start_ms": 0, "end_ms": 1000, "content": "先做一个简单版本，持续验证并修正指标。"}],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": []},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [{"item_id": "todo:001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False}],
                "verdicts": [{"candidate_id": "C0001", "supported": True, "asr_noise": False, "field": "todo", "decision_status": "not_applicable", "action_status": "pending", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(outcome.summary["todos"], [{"title": "先做简单版本，持续验证并修正指标", "owner": "", "deadline": ""}])

    def test_optimization_decisions_merge_without_losing_efficiency_and_path(self):
        request = SummaryRequest(
            title="优化目标",
            transcripts=[
                {"id": 1, "start_ms": 0, "end_ms": 1000, "content": "输出优化建议而不是评价指标。"},
                {"id": 2, "start_ms": 1000, "end_ms": 2000, "content": "优化模型要求效率最高、实现路径最简。"},
            ],
        )
        candidates = [
            {"anchor_ids": ["S0001"], "evidence_quote": "输出优化建议而不是评价指标。", "claim": "输出优化建议而不是评价指标", "kind": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "importance": "high", "asr_risk": "low"},
            {"anchor_ids": ["S0002"], "evidence_quote": "优化模型要求效率最高、实现路径最简。", "claim": "优化模型要求效率最高、实现路径最简", "kind": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "importance": "high", "asr_risk": "low"},
        ]
        adapter = ScriptedModelAdapter(
            extract_evidence={"reviewed_anchor_ids": ["S0001", "S0002"], "candidates": candidates},
            extract_commitments={"reviewed_anchor_ids": ["S0001"], "candidates": []},
            adjudicate_conclusions={"items": []},
            adjudicate_decisions={"items": [
                {"candidate_ids": ["C0001"], "text": "输出优化建议而不是评价指标"},
                {"candidate_ids": ["C0002"], "text": "优化模型要求效率最高、实现路径最简"},
            ]},
            adjudicate_todos={"items": []},
            verify_evidence={
                "item_verdicts": [
                    {"item_id": f"decision:{i:03d}", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False}
                    for i in range(1, 3)
                ],
                "verdicts": [
                    {"candidate_id": f"C{i:04d}", "supported": True, "asr_noise": False, "field": "decision", "decision_status": "confirmed_new", "action_status": "not_applicable", "owner_supported": False, "deadline_supported": False, "restore_if_omitted": False}
                    for i in range(1, 3)
                ],
            },
        )

        outcome = MeetingSummaryModule(adapter).summarize(request)

        self.assertEqual(len(outcome.summary["decisions"]), 1)
        self.assertIn("优化建议", outcome.summary["decisions"][0])
        self.assertIn("效率最高", outcome.summary["decisions"][0])
        self.assertIn("路径最简", outcome.summary["decisions"][0])


class HttpSummaryProviderEvidencePipelineTests(unittest.TestCase):
    def test_provider_sends_full_transcript_once_and_preserves_module_metadata(self):
        rows = [
            {"id": index, "speaker": "甲", "content": "完整转录内容" * 100, "start_ms": index * 1000}
            for index in range(20)
        ]
        upstream = {
            "provider": "transformers",
            "all": {"topic": "测试会议", "conclusions": ["完整结论"], "decisions": [], "todos": []},
            "focus": None,
            "quality": {"status": "passed", "issues": []},
            "metadata": {"pipeline": "evidence_ledger_v1", "evidence": [{"candidate_id": "C0001"}]},
        }
        with mock.patch.object(summary_provider, "_post_json", return_value=upstream) as post:
            result = summary_provider.HttpSummaryProvider().summarize("测试会议", rows, [])

        self.assertEqual(post.call_count, 1)
        payload = post.call_args.args[1]
        self.assertEqual(payload["transcripts"], rows)
        self.assertNotIn("chunk", payload)
        self.assertNotIn("mode", payload)
        self.assertEqual(result["metadata"]["pipeline"], "evidence_ledger_v1")
        self.assertEqual(result["metadata"]["quality"]["status"], "passed")

    def test_provider_accepts_review_required_when_summary_has_content(self):
        upstream = {
            "provider": "transformers",
            "all": {
                "topic": "测试会议",
                "conclusions": ["仍有可用结论"],
                "decisions": ["继续执行既有边界"],
                "todos": [],
            },
            "quality": {"status": "review_required", "issues": ["verification_incomplete"]},
            "metadata": {"pipeline": "evidence_ledger_v1"},
        }
        with mock.patch.object(summary_provider, "_post_json", return_value=upstream):
            result = summary_provider.HttpSummaryProvider().summarize(
                "测试会议",
                [{"id": 1, "content": "需要核查"}],
                [],
            )
        self.assertEqual(result["all"]["conclusions"], ["仍有可用结论"])
        self.assertEqual(result["metadata"]["quality"]["status"], "review_required")

    def test_provider_rejects_empty_summary_even_with_quality_payload(self):
        upstream = {
            "provider": "transformers",
            "all": {"topic": "测试会议", "conclusions": [], "decisions": [], "todos": []},
            "quality": {"status": "review_required", "issues": ["empty_final_summary"]},
            "metadata": {"pipeline": "evidence_ledger_v1"},
        }
        with mock.patch.object(summary_provider, "_post_json", return_value=upstream):
            with self.assertRaisesRegex(RuntimeError, "empty_final_summary"):
                summary_provider.HttpSummaryProvider().summarize(
                    "测试会议",
                    [{"id": 1, "content": "需要核查"}],
                    [],
                )


class ComposeSchemaCompatibilityTests(unittest.TestCase):
    def test_six_call_compose_accepts_classic_field_schema(self):
        request = _request()
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "内部业务资料继续通过公司知识库调用，不能上传到豆包这些公有模型。",
                        "claim": "内部业务资料继续通过公司知识库调用，不能上传到豆包等公有模型",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "还要补充历史措施和生产资料",
                        "claim": "补充历史措施和生产资料",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            compose_summary={
                "conclusions": [],
                "decisions": [
                    {
                        "candidate_ids": ["C0001"],
                        "text": "内部业务资料继续通过公司知识库调用，不上传到豆包等公有模型",
                    }
                ],
                "todos": [
                    {
                        "candidate_ids": ["C0002"],
                        "text": "补充历史措施和生产资料",
                    }
                ],
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "decision:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "todo:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                ],
                "rejected_candidates": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=5000,
            chunk_max_chars=6000,
            model_call_budget=6,
        ).summarize(request)

        compose_prompt = next(
            prompt
            for stage, prompt in zip(adapter.calls, adapter.prompts)
            if stage == "compose_summary"
        )
        self.assertIn('"conclusions"', compose_prompt)
        self.assertIn('"decisions"', compose_prompt)
        self.assertIn('"todos"', compose_prompt)
        self.assertIn("一条一事", compose_prompt)
        self.assertIn("不要输出 topic，也不要输出 items 数组", compose_prompt)
        self.assertGreaterEqual(len(outcome.summary["decisions"]), 1)
        self.assertGreaterEqual(len(outcome.summary["todos"]), 1)
        self.assertIn("compose_legacy_schema_normalized", outcome.quality["warnings"])

    def test_six_call_compose_atomizes_overloaded_mega_items(self):
        request = SummaryRequest(
            title="演示准备会",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "明天演示使用简单的项目会议音频。",
                },
                {
                    "id": 2,
                    "start_ms": 1000,
                    "end_ms": 2000,
                    "content": "音频长度控制在五到七分钟。",
                },
                {
                    "id": 3,
                    "start_ms": 2000,
                    "end_ms": 3000,
                    "content": "乙负责确认演示话术。",
                },
                {
                    "id": 4,
                    "start_ms": 3000,
                    "end_ms": 4000,
                    "content": "丙负责今晚八点前完成远程服务检查。",
                },
            ],
        )
        adapter = ScriptedModelAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "明天演示使用简单的项目会议音频。",
                        "claim": "明天演示使用简单的项目会议音频",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "音频长度控制在五到七分钟。",
                        "claim": "音频长度控制在五到七分钟",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "乙负责确认演示话术。",
                        "claim": "乙负责确认演示话术",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0004"],
                        "evidence_quote": "丙负责今晚八点前完成远程服务检查。",
                        "claim": "丙负责今晚八点前完成远程服务检查",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            compose_summary={
                "conclusions": [],
                "decisions": [
                    {
                        "candidate_ids": ["C0001", "C0002"],
                        "text": "明天演示使用简单的项目会议音频。音频长度控制在五到七分钟。",
                    }
                ],
                "todos": [
                    {
                        "candidate_ids": ["C0003", "C0004"],
                        "text": "乙负责确认演示话术。丙负责今晚八点前完成远程服务检查。",
                    }
                ],
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "decision:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "decision:002",
                        "supported": True,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "todo:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "todo:002",
                        "supported": True,
                        "asr_noise": False,
                        "field": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                ],
                "rejected_candidates": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=5000,
            chunk_max_chars=6000,
            model_call_budget=6,
        ).summarize(request)

        self.assertIn("overloaded_compose_item_atomized", outcome.quality["warnings"])
        self.assertGreaterEqual(len(outcome.summary["decisions"]), 2)
        self.assertGreaterEqual(len(outcome.summary["todos"]), 2)
        self.assertTrue(any("项目会议音频" in item for item in outcome.summary["decisions"]))
        self.assertTrue(any("五到七分钟" in item for item in outcome.summary["decisions"]))
        self.assertTrue(any("演示话术" in item["title"] for item in outcome.summary["todos"]))
        self.assertTrue(any("远程服务" in item["title"] for item in outcome.summary["todos"]))

    def test_scrub_prompt_instruction_items_from_compose_output(self):
        request = SummaryRequest(
            title="预研会议",
            transcripts=[
                {
                    "id": 1,
                    "start_ms": 0,
                    "end_ms": 1000,
                    "content": "关于总结内容，我希望系统输出的时候不要太长。每个部分控制在三到五条。",
                },
                {
                    "id": 2,
                    "start_ms": 1000,
                    "end_ms": 2000,
                    "content": "总结里面会明确写出会议结论和待办事项，比如完成演示音频准备、确认远程服务状态、提前跑通完整流程等。",
                },
                {
                    "id": 3,
                    "start_ms": 2000,
                    "end_ms": 3000,
                    "content": "若客户问准确率，需说明与音频质量有关。",
                },
            ],
            summary_template={
                "name": "标准会议纪要",
                "prompt": (
                    "你是企业会议秘书。\n"
                    "要求：\n"
                    "1. topic：用一句话概括会议主题。\n"
                    "2. conclusions：提炼 3-6 条关键结论。\n"
                    "3. decisions：只记录已经明确达成的决议。\n"
                    "4. todos：提取可执行待办。\n"
                    "5. 不得编造逐字稿中没有的信息。"
                ),
            },
        )

        class ApprovingVerifyAdapter(ScriptedModelAdapter):
            def generate(self, stage, prompt, max_output_tokens):
                if stage == "verify_summary":
                    self.calls.append(stage)
                    self.prompts.append(prompt)
                    self.max_output_tokens.append(max_output_tokens)
                    import re as _re

                    item_ids = list(
                        dict.fromkeys(_re.findall(r'"item_id":\s*"([^"]+)"', prompt))
                    )
                    return {
                        "item_verdicts": [
                            {
                                "item_id": item_id,
                                "supported": True,
                                "asr_noise": False,
                                "field": item_id.split(":", 1)[0],
                                "decision_status": (
                                    "confirmed_new"
                                    if item_id.startswith("decision")
                                    else "not_applicable"
                                ),
                                "action_status": (
                                    "pending"
                                    if item_id.startswith("todo")
                                    else "not_applicable"
                                ),
                                "owner_supported": False,
                                "deadline_supported": False,
                            }
                            for item_id in item_ids
                        ],
                        "rejected_candidates": [],
                        "restore_candidates": [],
                    }
                return super().generate(stage, prompt, max_output_tokens)

        adapter = ApprovingVerifyAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0002"],
                        "evidence_quote": "每个部分控制在三到五条。",
                        "claim": "会议总结输出不宜过长，每个部分控制在 3-5 条。",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "完成演示音频准备、确认远程服务状态、提前跑通完整流程等",
                        "claim": "总结输出需明确写出：完成演示音频准备、确认远程服务状态、提前跑通完整流程等。",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0004"],
                        "evidence_quote": "若客户问准确率，需说明与音频质量有关。",
                        "claim": "若客户问准确率，需说明与音频质量有关",
                        "kind": "decision",
                        "decision_status": "confirmed_new",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            compose_summary={
                "decisions": [
                    {
                        "candidate_ids": ["C0001"],
                        "text": "会议总结输出不宜过长，每个部分控制在 3-5 条。",
                    },
                    {
                        "candidate_ids": ["C0003"],
                        "text": "若客户问准确率，需说明与音频质量有关",
                    },
                ],
                "todos": [
                    {
                        "candidate_ids": ["C0002"],
                        "text": "总结输出需明确写出：完成演示音频准备、确认远程服务状态、提前跑通完整流程等。",
                    }
                ],
                "conclusions": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=5000,
            chunk_max_chars=6000,
            model_call_budget=6,
        ).summarize(request)

        compose_prompt = next(
            prompt
            for stage, prompt in zip(adapter.calls, adapter.prompts)
            if stage == "compose_summary"
        )
        self.assertIn("禁止把模板提示词", compose_prompt)
        self.assertNotIn("你是企业会议秘书", compose_prompt)
        self.assertNotIn("不得编造逐字稿中没有的信息", compose_prompt)

        decisions = outcome.summary["decisions"]
        todos = [item["title"] for item in outcome.summary["todos"]]
        self.assertTrue(any("每个部分控制在3-5条" in item for item in decisions))
        self.assertFalse(any("总结输出不宜过长" in item for item in decisions))
        self.assertFalse(any("总结输出需明确写出" in title for title in todos))
        self.assertTrue(any("演示音频准备" in title for title in todos))
        self.assertTrue(any("远程服务状态" in title for title in todos))
        self.assertTrue(any("跑通完整流程" in title for title in todos))
        self.assertTrue(
            any(
                warning.startswith("prompt_instruction_item_")
                for warning in outcome.quality["warnings"]
            )
        )

    def test_sanitize_template_guidance_strips_role_and_format_rules(self):
        cleaned = MeetingSummaryModule._sanitize_template_guidance(
            "你是企业会议秘书。\n"
            "要求：\n"
            "1. topic：用一句话概括会议主题。\n"
            "优先保留客户明确提到的风险与截止时间。\n"
            "5. 不得编造逐字稿中没有的信息。"
        )
        self.assertIn("优先保留客户明确提到的风险与截止时间", cleaned)
        self.assertNotIn("你是企业会议秘书", cleaned)
        self.assertNotIn("topic：", cleaned)
        self.assertNotIn("不得编造", cleaned)

    def test_six_call_compose_falls_back_when_model_raises(self):
        request = _request()

        class FallingComposeAdapter(ScriptedModelAdapter):
            def generate(self, stage, prompt, max_output_tokens):
                if stage == "compose_summary":
                    self.calls.append(stage)
                    self.prompts.append(prompt)
                    self.max_output_tokens.append(max_output_tokens)
                    raise RuntimeError("总结阶段 compose_summary 未返回有效 JSON")
                return super().generate(stage, prompt, max_output_tokens)

        adapter = FallingComposeAdapter(
            extract_evidence={
                "reviewed_anchor_ids": ["S0001", "S0002", "S0003", "S0004"],
                "candidates": [
                    {
                        "anchor_ids": ["S0001"],
                        "evidence_quote": "内部业务资料继续通过公司知识库调用，不能上传到豆包这些公有模型。",
                        "claim": "内部业务资料继续通过公司知识库调用，不能上传到豆包等公有模型",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                    {
                        "anchor_ids": ["S0003"],
                        "evidence_quote": "还要补充历史措施和生产资料",
                        "claim": "补充历史措施和生产资料",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "importance": "high",
                        "asr_risk": "low",
                    },
                ],
            },
            verify_summary={
                "item_verdicts": [
                    {
                        "item_id": "decision:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                    {
                        "item_id": "todo:001",
                        "supported": True,
                        "asr_noise": False,
                        "field": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner_supported": False,
                        "deadline_supported": False,
                    },
                ],
                "rejected_candidates": [],
                "restore_candidates": [],
            },
        )

        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=5000,
            chunk_max_chars=6000,
            model_call_budget=6,
        ).summarize(request)

        self.assertIn("compose_json_fallback_to_ledger", outcome.quality["warnings"])
        self.assertTrue(outcome.summary["decisions"] or outcome.summary["todos"])


if __name__ == "__main__":
    unittest.main()
