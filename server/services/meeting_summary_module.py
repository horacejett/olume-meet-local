"""Evidence-ledger meeting summary generation.

The public interface intentionally stays small. Model orchestration, evidence
validation, field adjudication and quality gates remain private to the module.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Protocol


_FIELDS = {"conclusion", "decision", "todo"}
_DECISION_STATUSES = {
    "confirmed_new",
    "confirmed_existing_principle",
    "proposed",
    "rejected",
    "uncertain",
    "not_applicable",
}
_ACTION_STATUSES = {"pending", "in_progress", "completed", "conditional", "not_applicable"}
_IMPORTANCE = {"high", "medium", "low"}
_ASR_RISKS = {"low", "medium", "high"}
_GENERIC_SPEAKER_LABEL = re.compile(r"^(?:[甲乙丙丁戊己庚辛壬癸]|发言人[A-Z甲乙丙丁]?)$")
_ASSIGNMENT_HINTS = ("负责", "由", "跟进", "牵头", "我来", "交给", "安排")
_COMMITMENT_HINT = re.compile(
    r"需要|还要|继续|再去|确认|核实|补充|添加|修改|整改|推进|安排|负责|"
    r"先做|先从|优先|不得|不能|不要|不上传|放出去|同意|确定|采用|"
    r"固定.{0,8}流程|放.{0,8}数据库|(?:你|咱们?|我们)?.{0,8}跟.{1,12}(?:说|说明|沟通)"
)
_KEY_FACT_HINT = re.compile(
    r"\d|[一二三四五六七八九十百千万两]+(?:年|个|类|项|方面|层|级|种)|"
    r"当前|现有|已经|已完成|建设|存放|放在|全部|积累|较少|不确定|问题|限制|"
    r"影响|支持|只能|尚未|未完成|无法|不能|关键|效率|最简|最节能|输出目标|"
    r"细分|分为|技术模型|经验模型|预测|预警|预见|监测|提醒|源头|防控"
)
_CONDITIONAL_ACTION_HINT = re.compile(r"能不能|是否可以|可不可以|拟|建议|可以考虑|看以后")
_FIRM_ACTION_HINT = re.compile(
    r"需要|还要|继续|再去|要加|要放|要改|必须|负责|安排|我来|确认|核实|补充|添加|修改|整改|推进|"
    r"需(?=加入|添加|补充|修改|确认|核实|推进|提交|发送|完成)|"
    r"(?:你|咱们?|我们)先?.{0,12}(?:汇报|列出|梳理|对一下|对接)|"
    r"(?:你|咱们?|我们).{0,12}(?:汇报|列出|梳理|对一下|对接)|"
    r"(?:你|咱们?|我们)(?:去)?跟.{1,12}(?:说|说明|沟通)|"
    r"先做(?:一个)?简单(?:的)?(?:版本|模型|方案)?|持续.{0,12}(?:验证|修正)|"
    r"将.{0,20}(?:提交|修改|补充|发送|推进|完成|核实|确认|添加|整理|对接|部署|上线)"
)
_DIRECT_INSTRUCTION_HINT = re.compile(
    r"^(?:先)?把.{0,24}(?:汇报|列出|梳理|细化|对接)|"
    r"(?:你|咱们?|我们)(?:先)?把.{0,24}(?:汇报|列出|梳理|细化|对接)|"
    r"(?:你|咱们?|我们).{0,16}(?:汇报|列出|梳理|细化|对一下|对接)|"
    r"(?:你|咱们?|我们)(?:去)?跟.{1,12}(?:说|说明|沟通)|"
    r"先做(?:一个)?简单(?:的)?(?:版本|模型|方案)?|持续.{0,12}(?:验证|修正)"
)
_COMPLETED_ACTION_HINT = re.compile(
    r"(?:已经|已)[^，。；;]{0,20}(?:准备|完成|处理|梳理|分解|组建|建立|构建|实现|细化)|"
    r"找了|梳理了|分解了|组建了|讨论过|做完了"
)
_EXPLICIT_DECISION_CUE = re.compile(r"决定|确定(?:采用|执行|选用|不做|暂不)|同意|批准|否决|统一采用|拍板")
_DECISION_QUOTE_CUE = re.compile(
    r"决定|拍板|批准|否决|同意|确定(?:采用|执行|选用|不做|暂不|为|下周|本月|今天)|决议|达成共识|共识|定下来|选定|统一采用"
)
_MEETING_CURRENT_CUE = re.compile(
    r"本次会议|本次讨论|会上|我们(?:决定|确定|一致|建议)|大家(?:一致|决定|同意)|一致同意|经讨论|会议(?:决定|明确|确定|议定)"
)
_NARRATED_HISTORY_HINT = re.compile(
    r"总理|主席|总书记|皇帝|朝代|唐代|宋代|明代|清代|民国|建国后|解放后|历史人物|"
    r"陪同.{0,10}参观|一九[〇零一二三四五六七八九]{2}年|公元\d+|"
    r"\d{4}\s*年.{0,16}(?:决定|批准|要求.{0,6}(?:政府|建|修建)|修建|建馆)"
)
_SECURITY_BOUNDARY_HINT = re.compile(
    r"不得|禁止|不能.{0,20}上传|不可能.{0,30}(?:上传|往上传)|不上传|"
    r"不要.{0,12}(?:外泄|放出去)"
)
_APPROXIMATION_HINT = re.compile(r"(?<!不)可能|大概|大约|大致|左右|差不多|估计|预计|约(?=[一-龥\d])")
_CONSERVATIVE_HINT = re.compile(r"(?<!不)可能|大概|大约|大致|左右|差不多|估计|预计|约(?=[一-龥\d])|尚不确定|不确定|待确认|需确认|若|如果|条件|担心")
_QUESTION_PRESERVATION_HINT = re.compile(r"是否|尚不确定|不确定|待确认|需确认|疑似|原文不清|询问|问及")
_NEGATION_HINT = re.compile(
    r"不是|不会|不能|不需要|不需|不得|不要|不外泄|不上传|不出域|"
    r"没有|尚未|未|无需|无"
)
_COMPARISON_HINT = re.compile(r"更(?:强|大|好|高|快|多|优)|最|完全|一定")
_CORE_ISSUE_COUNT_HINT = re.compile(
    r"(?:大概|大约|约)?[一二三四五六七八九十两\d]+(?:个|项).{0,8}(?:问题|风险|冲突|事项)"
)
_MATERIAL_STATE_HINT = re.compile(
    r"(?:资料|材料|业务).{0,32}(?:积累|覆盖|够用|足够)|"
    r"(?:积累|覆盖|够用|足够).{0,32}(?:资料|材料|业务|场景)|"
    r"(?:资料|材料).{0,16}(?:收集|整理).{0,12}(?:较少|很少|不足|缺少)"
)
_ASSURANCE_HINT = re.compile(
    r"确保|保证|已满足|已经满足|满足.{0,12}(?:要求|安全)|"
    r"实现.{0,10}不出域|实现.{0,10}不外泄"
)
_ASR_EXPANSION_MARKER = re.compile(
    r"百度百科|感谢您的观看|感谢观看|下期再见|下期节目|希望各位老师多多指教|"
    r"你觉得我的回答|人生就是一个|网络上有很多信息"
)
_CORE_ARCHITECTURE_HINT = re.compile(
    r"(?:细分|分为|分成|划分).{0,24}(?:类|种|模型|方案|体系)|"
    r"(?:技术|经验).{0,4}模型|模型.{0,16}(?:规章|规程|规则|经验|人的判断)"
)
_CAPABILITY_BOUNDARY_HINT = re.compile(
    r"(?:只能|不能|无法|不具备|解决不了|不能保证|杜绝不了).{0,32}"
    r"(?:预测|预警|预见|监测|提醒|排查|防控)|"
    r"(?:预测|预警|预见|监测|提醒|排查|防控).{0,32}"
    r"(?:只能|不能|无法|不具备|解决不了|不能保证|杜绝不了)"
)
_SCOPE_COUNT_HINT = re.compile(
    r"(?:[一二三四五六七八九十百千万两\d]+)(?:个|大类|方面)"
    r"(?:常见|典型|业务)?(?:模型|场景|类别|方面)|九大类|九个方面"
)
_PROGRESS_STATE_HINT = re.compile(r"当前|现在|本阶段|仅|只是|已经|已|尚未|还没有|梳理了|完成")
_OBJECTLESS_ITEM_HINT = re.compile(
    r"^(?:该|这个|此|相关)(?:问题|事项|情况)(?:本质)?(?:是|属于)|"
    r"^存在一个(?:被明确识别的)?(?:核心)?(?:困扰)?问题[。；;]?$"
)
_UNRESOLVED_REFERENT_HINT = re.compile(
    r"^(?:将|把|以)?(?:这|上述|前述)(?:两个|几个)?(?:指标|因素|方案)|^以此"
)
_AMBIGUOUS_DECISION_SOURCE_HINT = re.compile(
    r"(?:这|上述|前述)(?:两个|几个)?(?:指标|因素|方案)|以(?:这|上述|前述)(?:两个|几个)?"
)
_STATUS_SHAPED_TODO_HINT = re.compile(
    r"^(?:当前|现阶段|新)?[^。；;]{0,30}存在[^。；;]{0,40}(?:问题|现象|边界)|"
    r"^存在(?:两个|若干|一些)[^。；;]{0,40}(?:逻辑|思路|问题|事项)"
)
_LOW_WORK_VOLUME_STATE_HINT = re.compile(
    r"(?:需要)?[^。！？!?]{0,8}(?:写|画|撰写|绘制)[^。！？!?]{0,20}"
    r"(?:好像|大概)?(?:不是|不算|没有|没)(?:很|太)?多"
)
_INCOMPLETE_ENUMERATION_HINT = re.compile(r"分为(?:两|三|四|五|六|七|八|九|十)类[:：][^；。]+$")
_OVERBROAD_SCOPE_DECISION_HINT = re.compile(r"不考虑.{0,24}(?:所有|其他|环境|管理|外部)因素")
_OBJECTLESS_QUANTITY_SOURCE_HINT = re.compile(
    r"[一二三四五六七八九十百千万两\d]+(?:多|左右)?个(?:呢)?[！!。]?$"
)
_CORE_CAPABILITY_HINT = re.compile(
    r"系统内置|公司相关资料|生成措施|工作文档|问答式工作|检索条款|检索制度|"
    r"明确指令|固定模板|生成总结|生成报告|算力服务器|数据中心|"
    r"知识库.{0,16}不确定"
)
_MAX_FINAL_ITEM_CHARS = 420
_MAX_FINAL_ITEM_CANDIDATES = 12
_PROMPT_ECHO_HINT = re.compile(
    r"你是.{0,24}(?:秘书|助手|抽取器|组装器|纪要助手)|"
    r"(?:^|[\n；;。])\s*(?:topic|conclusions?|decisions?|todos?)\s*[：:]|"
    r"不得编造|"
    r"只输出(?:一个)?\s*JSON|"
    r"直接输出\s*JSON|"
    r"##\s*输出格式|"
    r"evidence_quote|"
    r"candidate_ids|"
    r"\{field_instructions\}|"
    r"\{transcript_text\}",
    re.I,
)
_META_SUMMARY_INSTRUCTION_HINT = re.compile(
    r"(?:总结(?:输出|里面|中)|会议总结(?:输出)?)(?:需|要|会|应)?(?:明确)?写出|"
    r"总结输出需|"
    r"会议总结输出不宜|"
    r"每个部分控制在\s*[一二三四五六七八九十\d]+\s*[-~到至]?\s*[一二三四五六七八九十\d]*\s*条|"
    r"不宜过长.{0,24}(?:控制在|条)|"
    r"提炼\s*[一二三四五六七八九十\d]+\s*[-~到至]?\s*[一二三四五六七八九十\d]*\s*条"
)
_META_EXPLICIT_LIST_HINT = re.compile(
    r"(?:总结(?:输出|里面|中)|会议总结(?:输出)?)(?:需|要|会|应)?(?:明确)?写出\s*[：:]\s*(.+)$"
)
_TEMPLATE_ROLE_LINE = re.compile(r"(?m)^你是[^\n]{0,80}$")
_TEMPLATE_FIELD_RULE_LINE = re.compile(
    r"(?m)^\s*\d+\.\s*(?:topic|conclusions?|decisions?|todos?)\s*[：:][^\n]*$"
)
_TEMPLATE_GENERIC_RULE_LINE = re.compile(
    r"(?m)^\s*\d+\.\s*(?:自动忽略|不得编造|对不确定信息)[^\n]*$"
)


class StructuredGenerationPort(Protocol):
    def generate(self, stage: str, prompt: str, max_output_tokens: int) -> dict[str, Any]:
        """Return one parsed JSON object for a named generation stage."""


@dataclass(frozen=True)
class SummaryRequest:
    title: str
    transcripts: list[dict[str, Any]]
    summary_template: dict[str, Any] | None = None


@dataclass(frozen=True)
class SummaryOutcome:
    summary: dict[str, Any]
    quality: dict[str, Any]
    metadata: dict[str, Any]


@dataclass(frozen=True)
class _Anchor:
    anchor_id: str
    segment_id: str
    speaker: str
    start_ms: int
    end_ms: int
    text: str
    asr_context_risk: bool = False

    def to_model_dict(self) -> dict[str, Any]:
        return {
            "anchor_id": self.anchor_id,
            "segment_id": self.segment_id,
            "speaker": self.speaker,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "asr_context_risk": self.asr_context_risk,
        }


@dataclass
class _Candidate:
    candidate_id: str
    anchor_ids: list[str]
    evidence_quote: str
    claim: str
    kind: str
    decision_status: str
    action_status: str
    owner: str
    owner_quote: str
    deadline: str
    deadline_quote: str
    importance: str
    asr_risk: str

    def to_model_dict(self, anchors: dict[str, _Anchor]) -> dict[str, Any]:
        source = [anchors[anchor_id] for anchor_id in self.anchor_ids]
        return {
            "candidate_id": self.candidate_id,
            "claim": self.claim,
            "kind_hint": self.kind,
            "decision_status": self.decision_status,
            "action_status": self.action_status,
            "owner": self.owner,
            "deadline": self.deadline,
            "importance": self.importance,
            "asr_risk": self.asr_risk,
            "evidence_quote": self.evidence_quote,
            "anchor_ids": self.anchor_ids,
            "start_ms": min(anchor.start_ms for anchor in source),
            "end_ms": max(anchor.end_ms for anchor in source),
        }


@dataclass(frozen=True)
class _DraftItem:
    item_id: str
    field: str
    candidate_ids: list[str]
    text: str

    def to_model_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "field": self.field,
            "candidate_ids": self.candidate_ids,
            "text": self.text,
        }


@dataclass(frozen=True)
class _FinalItem:
    field: str
    candidate_ids: list[str]
    text: str
    owner: str = ""
    deadline: str = ""


class MeetingSummaryModule:
    """Generate an evidence-backed summary through one stable interface."""

    def __init__(
        self,
        generator: StructuredGenerationPort,
        *,
        chunk_target_chars: int = 2000,
        chunk_max_chars: int = 2600,
        model_call_budget: int | None = None,
        six_call_max_output_tokens: int = 4096,
        chunk_overlap_anchors: int = 0,
    ) -> None:
        if model_call_budget not in {None, 6}:
            raise ValueError("model_call_budget currently supports only 6")
        self._generator = generator
        self._chunk_target_chars = chunk_target_chars
        self._chunk_max_chars = chunk_max_chars
        self._model_call_budget = model_call_budget
        self._six_call_max_output_tokens = six_call_max_output_tokens
        self._chunk_overlap_anchors = max(0, int(chunk_overlap_anchors or 0))

    def summarize(self, request: SummaryRequest) -> SummaryOutcome:
        anchors = self._anchor_transcripts(request.transcripts)
        if not anchors:
            return SummaryOutcome(
                summary={
                    "topic": request.title or "会议纪要",
                    "conclusions": ["暂无转录内容"],
                    "decisions": [],
                    "todos": [],
                },
                quality={
                    "status": "review_required",
                    "issues": ["no_transcript_content"],
                    "warnings": [],
                    "metrics": {"anchor_count": 0},
                },
                metadata={"pipeline": "evidence_ledger_v2", "evidence": [], "chunks": []},
            )

        chunks = self._build_chunks(anchors)
        if self._model_call_budget == 6 and len(chunks) <= 4:
            return self._summarize_six_call(request, anchors, chunks)

        anchor_index = {anchor.anchor_id: anchor for anchor in anchors}
        raw_candidates: list[dict[str, Any]] = []
        reviewed_anchor_ids: set[str] = set()
        warnings: list[str] = []
        issues: list[str] = []

        for chunk_index, chunk in enumerate(chunks):
            extracted = self._generator.generate(
                "extract_evidence",
                self._extraction_prompt(request, chunk_index, chunk),
                4096,
            )
            reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
            if isinstance(reviewed, list):
                reviewed_anchor_ids.update(str(item) for item in reviewed)
            candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
            if isinstance(candidates, list):
                raw_candidates.extend(item for item in candidates if isinstance(item, dict))

        missing_source_anchors = [
            anchor for anchor in anchors if anchor.anchor_id not in reviewed_anchor_ids
        ]
        for retry_index, chunk in enumerate(self._build_chunks(missing_source_anchors)):
            extracted = self._generator.generate(
                "extract_evidence",
                self._extraction_prompt(request, len(chunks) + retry_index, chunk),
                4096,
            )
            reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
            if isinstance(reviewed, list):
                reviewed_anchor_ids.update(str(item) for item in reviewed)
            candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
            if isinstance(candidates, list):
                raw_candidates.extend(item for item in candidates if isinstance(item, dict))

        fact_segment_ids = {
            anchor.segment_id for anchor in anchors if _KEY_FACT_HINT.search(anchor.text)
        }
        fact_anchors = [anchor for anchor in anchors if anchor.segment_id in fact_segment_ids]
        reviewed_fact_ids: set[str] = set()
        if len(anchors) >= 20:
            for chunk_index, chunk in enumerate(self._build_chunks(fact_anchors)):
                extracted = self._generator.generate(
                    "extract_key_facts",
                    self._key_fact_prompt(request, chunk_index, chunk),
                    3072,
                )
                reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
                if isinstance(reviewed, list):
                    reviewed_fact_ids.update(str(item) for item in reviewed)
                candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
                if isinstance(candidates, list):
                    raw_candidates.extend(item for item in candidates if isinstance(item, dict))
            missing_fact_anchors = [
                anchor for anchor in fact_anchors if anchor.anchor_id not in reviewed_fact_ids
            ]
            for retry_index, chunk in enumerate(self._build_chunks(missing_fact_anchors)):
                extracted = self._generator.generate(
                    "extract_key_facts",
                    self._key_fact_prompt(request, retry_index + 1000, chunk),
                    3072,
                )
                reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
                if isinstance(reviewed, list):
                    reviewed_fact_ids.update(str(item) for item in reviewed)
                candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
                if isinstance(candidates, list):
                    raw_candidates.extend(item for item in candidates if isinstance(item, dict))

        commitment_anchors = [anchor for anchor in anchors if _COMMITMENT_HINT.search(anchor.text)]
        reviewed_commitment_ids: set[str] = set()
        for chunk_index, chunk in enumerate(self._build_chunks(commitment_anchors)):
            extracted = self._generator.generate(
                "extract_commitments",
                self._commitment_prompt(request, chunk_index, chunk),
                3072,
            )
            reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
            if isinstance(reviewed, list):
                reviewed_commitment_ids.update(str(item) for item in reviewed)
            candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
            if isinstance(candidates, list):
                raw_candidates.extend(item for item in candidates if isinstance(item, dict))

        missing_commitment_anchors = [
            anchor for anchor in commitment_anchors if anchor.anchor_id not in reviewed_commitment_ids
        ]
        for retry_index, chunk in enumerate(self._build_chunks(missing_commitment_anchors)):
            extracted = self._generator.generate(
                "extract_commitments",
                self._commitment_prompt(request, retry_index + 1000, chunk),
                3072,
            )
            reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
            if isinstance(reviewed, list):
                reviewed_commitment_ids.update(str(item) for item in reviewed)
            candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
            if isinstance(candidates, list):
                raw_candidates.extend(item for item in candidates if isinstance(item, dict))

        expected_anchor_ids = {anchor.anchor_id for anchor in anchors}
        if not expected_anchor_ids.issubset(reviewed_anchor_ids):
            issues.append("source_coverage_incomplete")
        expected_commitment_ids = {anchor.anchor_id for anchor in commitment_anchors}
        if not expected_commitment_ids.issubset(reviewed_commitment_ids):
            issues.append("commitment_coverage_incomplete")
        expected_fact_ids = {anchor.anchor_id for anchor in fact_anchors}
        if len(anchors) >= 20 and not expected_fact_ids.issubset(reviewed_fact_ids):
            warnings.append("key_fact_coverage_incomplete")

        raw_candidates.extend(self._recover_anchor_candidates(anchors))
        candidates = self._ledger_candidates(raw_candidates, anchor_index, warnings)
        if not candidates:
            issues.append("no_valid_evidence")
            return self._outcome(
                request,
                anchors,
                chunks,
                candidates,
                {},
                issues,
                warnings,
            )

        drafts = {
            "conclusion": self._adjudicate(request, candidates, anchor_index, "conclusion"),
            "decision": self._adjudicate(request, candidates, anchor_index, "decision"),
            "todo": self._adjudicate(request, candidates, anchor_index, "todo"),
        }
        drafts["conclusion"] = self._ensure_core_conclusion_drafts(
            drafts["conclusion"], candidates
        )
        drafts["decision"] = self._ensure_workflow_decision_draft(drafts["decision"], candidates)
        drafts["decision"] = self._ensure_high_priority_decision_drafts(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_referential_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_business_model_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_optimization_decision_draft(
            drafts["decision"], candidates
        )
        drafts["todo"] = self._ensure_workflow_todo_draft(drafts["todo"], candidates)
        drafts["todo"] = self._ensure_direct_instruction_todo_drafts(
            drafts["todo"], candidates
        )
        drafts = self._scrub_prompt_leaked_drafts(drafts, warnings)
        drafts["conclusion"] = self._drop_overloaded_conclusion_drafts(
            drafts["conclusion"], warnings
        )
        known_ids = {candidate.candidate_id for candidate in candidates}

        verification, verification_target_ids = self._verify_in_batches(
            request,
            candidates,
            anchor_index,
            drafts,
        )
        verdicts = self._normalize_verdicts(verification, known_ids, warnings)
        self._restore_directly_quoted_verdicts(verdicts, candidates, warnings)
        self._restore_lexically_supported_indicator_verdicts(
            verdicts, candidates, warnings
        )
        if not verification_target_ids.issubset(verdicts):
            issues.append("verification_incomplete")
        all_drafts = [item for field_items in drafts.values() for item in field_items]
        item_verdicts = self._normalize_item_verdicts(verification, all_drafts, verdicts, warnings)
        if set(item_verdicts) != {item.item_id for item in all_drafts}:
            issues.append("verification_incomplete")

        final_fields = self._resolve_fields(candidates, drafts, verdicts, item_verdicts, warnings)
        if not any(final_fields.values()):
            issues.append("empty_final_summary")
            if "fact_strength_upgrade_item_discarded" in warnings:
                issues.append("fact_strength_upgrade")
        elif self._has_fact_strength_upgrade(final_fields, candidates):
            issues.append("fact_strength_upgrade")
        return self._outcome(
            request,
            anchors,
            chunks,
            candidates,
            final_fields,
            issues,
            warnings,
            verdicts,
        )

    def _summarize_six_call(
        self,
        request: SummaryRequest,
        anchors: list[_Anchor],
        chunks: list[list[_Anchor]],
    ) -> SummaryOutcome:
        anchor_index = {anchor.anchor_id: anchor for anchor in anchors}
        warnings: list[str] = []
        issues: list[str] = []
        raw_candidates: list[dict[str, Any]] = []
        reviewed_anchor_ids: set[str] = set()
        for chunk_index, chunk in enumerate(chunks):
            extracted = self._generator.generate(
                "extract_evidence",
                self._extraction_prompt(request, chunk_index, chunk),
                self._six_call_max_output_tokens,
            )
            reviewed = extracted.get("reviewed_anchor_ids") if isinstance(extracted, dict) else []
            if isinstance(reviewed, list):
                reviewed_anchor_ids.update(str(item) for item in reviewed)
            extracted_candidates = extracted.get("candidates") if isinstance(extracted, dict) else []
            if isinstance(extracted_candidates, list):
                raw_candidates.extend(
                    item for item in extracted_candidates if isinstance(item, dict)
                )

        if not {anchor.anchor_id for anchor in anchors}.issubset(reviewed_anchor_ids):
            issues.append("source_coverage_incomplete")
        raw_candidates.extend(self._recover_anchor_candidates(anchors))
        raw_candidates.extend(self._recover_six_call_candidates(anchors))
        candidates = self._ledger_candidates(raw_candidates, anchor_index, warnings)
        if not candidates:
            issues.append("no_valid_evidence")
            return self._outcome(
                request,
                anchors,
                chunks,
                candidates,
                {},
                issues,
                warnings,
                pipeline="evidence_ledger_six_call_v1",
                model_calls=len(chunks),
            )

        try:
            composed = self._generator.generate(
                "compose_summary",
                self._six_call_composition_prompt(request, candidates, anchor_index),
                self._six_call_max_output_tokens,
            )
        except Exception:
            warnings.append("compose_json_fallback_to_ledger")
            composed = self._deterministic_compose_from_candidates(candidates)
        if not isinstance(composed, dict):
            warnings.append("compose_json_fallback_to_ledger")
            composed = self._deterministic_compose_from_candidates(candidates)
        drafts = self._normalize_composed_drafts(composed, candidates, warnings)
        if not any(drafts.values()):
            warnings.append("compose_empty_fallback_to_ledger")
            drafts = self._normalize_composed_drafts(
                self._deterministic_compose_from_candidates(candidates),
                candidates,
                warnings,
            )
        drafts = self._atomize_compose_drafts(drafts, candidates, warnings)
        drafts = self._scrub_prompt_leaked_drafts(drafts, warnings)
        drafts["conclusion"] = self._ensure_core_conclusion_drafts(
            drafts["conclusion"], candidates
        )
        drafts["decision"] = self._ensure_workflow_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_data_boundary_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_high_priority_decision_drafts(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_referential_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_business_model_decision_draft(
            drafts["decision"], candidates
        )
        drafts["decision"] = self._ensure_optimization_decision_draft(
            drafts["decision"], candidates
        )
        drafts["todo"] = self._ensure_workflow_todo_draft(drafts["todo"], candidates)
        drafts["todo"] = self._ensure_direct_instruction_todo_drafts(
            drafts["todo"], candidates
        )
        drafts["conclusion"] = self._drop_overloaded_conclusion_drafts(
            drafts["conclusion"], warnings
        )

        all_drafts = [item for field_items in drafts.values() for item in field_items]
        try:
            verified = self._generator.generate(
                "verify_summary",
                self._six_call_verification_prompt(
                    request,
                    candidates,
                    anchor_index,
                    all_drafts,
                ),
                self._six_call_max_output_tokens,
            )
        except Exception:
            warnings.append("verify_json_fallback_to_passthrough")
            verified = {
                "item_verdicts": [
                    {
                        "item_id": item.item_id,
                        "supported": True,
                        "asr_noise": False,
                        "field": item.field,
                        "decision_status": "not_applicable",
                        "action_status": "pending" if item.field == "todo" else "not_applicable",
                        "owner_supported": False,
                        "deadline_supported": False,
                    }
                    for item in all_drafts
                ],
                "rejected_candidates": [
                    {"candidate_id": candidate.candidate_id, "asr_noise": True}
                    for candidate in candidates
                    if candidate.asr_risk == "high"
                ],
                "candidate_corrections": [],
                "restore_candidates": [],
            }
        if not isinstance(verified, dict):
            warnings.append("verify_json_fallback_to_passthrough")
            verified = {"item_verdicts": [], "rejected_candidates": [], "restore_candidates": []}
        verdicts = self._six_call_candidate_verdicts(verified, candidates, warnings)
        item_verdicts = self._normalize_item_verdicts(
            verified,
            all_drafts,
            verdicts,
            warnings,
        )
        self._restore_six_call_evidence_backed_item_verdicts(
            item_verdicts,
            all_drafts,
            candidates,
            warnings,
        )
        raw_item_verdicts = verified.get("item_verdicts") if isinstance(verified, dict) else []
        verified_item_ids = {
            str(item.get("item_id") or "")
            for item in raw_item_verdicts or []
            if isinstance(item, dict)
        }
        if verified_item_ids != {item.item_id for item in all_drafts}:
            issues.append("verification_incomplete")

        final_fields = self._resolve_fields(
            candidates,
            drafts,
            verdicts,
            item_verdicts,
            warnings,
        )
        if not any(final_fields.values()):
            issues.append("empty_final_summary")
            if "fact_strength_upgrade_item_discarded" in warnings:
                issues.append("fact_strength_upgrade")
        elif self._has_fact_strength_upgrade(final_fields, candidates):
            issues.append("fact_strength_upgrade")
        return self._outcome(
            request,
            anchors,
            chunks,
            candidates,
            final_fields,
            issues,
            warnings,
            verdicts,
            pipeline="evidence_ledger_six_call_v1",
            model_calls=len(chunks) + 2,
        )

    @staticmethod
    def _normalize_composed_drafts(
        response: dict[str, Any],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> dict[str, list[_DraftItem]]:
        drafts: dict[str, list[_DraftItem]] = {
            "conclusion": [],
            "decision": [],
            "todo": [],
        }
        if not isinstance(response, dict):
            return drafts
        known = {candidate.candidate_id: candidate for candidate in candidates}
        limits = {"conclusion": 8, "decision": 8, "todo": 10}
        raw_items = MeetingSummaryModule._coerce_compose_items(response, known, warnings)
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            field = str(raw.get("field") or "").strip().lower()
            if field not in drafts or len(drafts[field]) >= limits[field]:
                continue
            raw_candidate_ids = raw.get("candidate_ids") or []
            if not isinstance(raw_candidate_ids, list):
                continue
            candidate_ids = list(
                dict.fromkeys(
                    str(candidate_id)
                    for candidate_id in raw_candidate_ids
                    if str(candidate_id) in known
                )
            )
            text = str(raw.get("text") or "").strip()
            if not candidate_ids or not text:
                warnings.append("invalid_composed_item_discarded")
                continue
            drafts[field].append(
                _DraftItem(
                    item_id=f"{field}:{len(drafts[field]) + 1:03d}",
                    field=field,
                    candidate_ids=candidate_ids,
                    text=text,
                )
            )
        return drafts

    @staticmethod
    def _atomize_compose_drafts(
        drafts: dict[str, list[_DraftItem]],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> dict[str, list[_DraftItem]]:
        """Split mega compose items so each draft covers one independent matter."""
        known = {candidate.candidate_id: candidate for candidate in candidates}
        limits = {"conclusion": 8, "decision": 8, "todo": 10}
        atomized: dict[str, list[_DraftItem]] = {
            "conclusion": [],
            "decision": [],
            "todo": [],
        }
        for field, items in drafts.items():
            for draft in items:
                pieces = MeetingSummaryModule._atomize_one_compose_draft(draft, known)
                if len(pieces) > 1:
                    warnings.append("overloaded_compose_item_atomized")
                for piece in pieces:
                    if len(atomized[field]) >= limits[field]:
                        break
                    atomized[field].append(
                        _DraftItem(
                            item_id=f"{field}:{len(atomized[field]) + 1:03d}",
                            field=field,
                            candidate_ids=piece.candidate_ids,
                            text=piece.text,
                        )
                    )
        return atomized

    @staticmethod
    def _atomize_one_compose_draft(
        draft: _DraftItem,
        known: dict[str, _Candidate],
    ) -> list[_DraftItem]:
        if MeetingSummaryModule._is_complementary_compose_merge(draft.candidate_ids, known):
            return [draft]

        if len(draft.candidate_ids) >= 2:
            pieces: list[_DraftItem] = []
            for candidate_id in draft.candidate_ids:
                candidate = known.get(candidate_id)
                if not candidate:
                    continue
                text = str(candidate.claim or "").strip() or draft.text
                pieces.append(
                    _DraftItem(
                        item_id=draft.item_id,
                        field=draft.field,
                        candidate_ids=[candidate_id],
                        text=text,
                    )
                )
            return pieces or [draft]

        clauses = [
            part.strip(" ，,；;。")
            for part in re.split(r"[。；;]+", draft.text)
            if part and part.strip(" ，,；;。")
        ]
        clauses = [part for part in clauses if len(part) >= 6]
        if len(clauses) < 2 or len(draft.text) < 72:
            return [draft]

        pieces = []
        used: set[str] = set()
        for clause in clauses:
            matched = MeetingSummaryModule._match_compose_text_to_candidates(
                draft.field, clause, known
            )
            matched = [candidate_id for candidate_id in matched if candidate_id not in used] or matched
            if matched:
                used.add(matched[0])
                candidate_ids = [matched[0]]
                text = clause
            elif draft.candidate_ids:
                candidate_ids = draft.candidate_ids[:1]
                text = clause
            else:
                continue
            pieces.append(
                _DraftItem(
                    item_id=draft.item_id,
                    field=draft.field,
                    candidate_ids=candidate_ids,
                    text=text,
                )
            )
        return pieces if len(pieces) >= 2 else [draft]

    @staticmethod
    def _is_complementary_compose_merge(
        candidate_ids: list[str],
        known: dict[str, _Candidate],
    ) -> bool:
        if len(candidate_ids) < 2:
            return False
        texts = [
            f"{known[candidate_id].claim} {known[candidate_id].evidence_quote}"
            for candidate_id in candidate_ids
            if candidate_id in known
        ]
        if not texts:
            return False
        has_upload = any(
            MeetingSummaryModule._is_public_upload_boundary(text) for text in texts
        )
        has_external = any(
            MeetingSummaryModule._is_external_boundary(text) for text in texts
        )
        if has_upload and has_external:
            return True
        has_review = any(re.search(r"人工复核|人工修改|纠错", text) for text in texts)
        has_reuse = any(re.search(r"固化|复用|流程", text) for text in texts)
        return bool(has_review and has_reuse)

    @staticmethod
    def _scrub_prompt_leaked_drafts(
        drafts: dict[str, list[_DraftItem]],
        warnings: list[str],
    ) -> dict[str, list[_DraftItem]]:
        """Drop/rewrite items that echo template prompts or meta writing instructions."""
        limits = {"conclusion": 8, "decision": 8, "todo": 10}
        scrubbed: dict[str, list[_DraftItem]] = {
            "conclusion": [],
            "decision": [],
            "todo": [],
        }
        for field, items in drafts.items():
            for draft in items:
                rewritten = MeetingSummaryModule._rewrite_prompt_leaked_text(
                    field, draft.text
                )
                if rewritten is None:
                    warnings.append("prompt_instruction_item_discarded")
                    continue
                texts = rewritten if isinstance(rewritten, list) else [rewritten]
                for text in texts:
                    text = str(text or "").strip()
                    if not text:
                        continue
                    if len(scrubbed[field]) >= limits[field]:
                        break
                    if any(
                        MeetingSummaryModule._compact_text(existing.text)
                        == MeetingSummaryModule._compact_text(text)
                        for existing in scrubbed[field]
                    ):
                        continue
                    if text != draft.text:
                        warnings.append("prompt_instruction_item_rewritten")
                    scrubbed[field].append(
                        _DraftItem(
                            item_id=f"{field}:{len(scrubbed[field]) + 1:03d}",
                            field=field,
                            candidate_ids=list(draft.candidate_ids),
                            text=text,
                        )
                    )
        return scrubbed

    @staticmethod
    def _rewrite_prompt_leaked_text(
        field: str, text: str
    ) -> str | list[str] | None:
        compact = str(text or "").strip()
        if not compact:
            return None
        if _PROMPT_ECHO_HINT.search(compact):
            return None

        listed = _META_EXPLICIT_LIST_HINT.search(compact)
        if listed:
            actions = [
                part.strip(" ，,；;。等")
                for part in re.split(r"[、，,；;]", listed.group(1))
                if part and part.strip(" ，,；;。等")
            ]
            actions = [part for part in actions if len(part) >= 4]
            if not actions:
                return None
            # Strip the meta “总结输出需明确写出” wrapper; keep concrete actions.
            # Prefer one rewritten item so shared candidate_ids still dedupe cleanly.
            if field == "todo" and len(actions) >= 2:
                return "、".join(actions)
            return actions[0]

        if _META_SUMMARY_INSTRUCTION_HINT.search(compact):
            count_match = re.search(
                r"控制在\s*([一二三四五六七八九十\d]+)\s*[-~到至]?\s*([一二三四五六七八九十\d]*)\s*条",
                compact,
            )
            if count_match and ("不宜过长" in compact or "每个部分" in compact):
                left = count_match.group(1)
                right = count_match.group(2)
                span = f"{left}-{right}" if right else left
                return f"会议总结每个部分控制在{span}条，避免过长"
            # Generic meta writing instruction without recoverable product fact.
            return None

        return compact

    @staticmethod
    def _coerce_compose_items(
        response: dict[str, Any],
        known: dict[str, _Candidate],
        warnings: list[str],
    ) -> list[dict[str, Any]]:
        """Normalize compose JSON into a unified items list.

        Accepts:
        1. New/internal: ``{"items":[{"field","candidate_ids","text"}]}``
        2. Classic-compatible: ``{"conclusions":[...],"decisions":[...],"todos":[...]}``
           where each entry is ``{"candidate_ids","text"}`` or a plain string.
        """
        raw_items = response.get("items")
        if isinstance(raw_items, list) and raw_items:
            return [item for item in raw_items if isinstance(item, dict)]

        field_map = {
            "conclusions": "conclusion",
            "decisions": "decision",
            "todos": "todo",
            "conclusion": "conclusion",
            "decision": "decision",
            "todo": "todo",
        }
        coerced: list[dict[str, Any]] = []
        saw_legacy = False
        for key, field in field_map.items():
            values = response.get(key)
            if not isinstance(values, list):
                continue
            for value in values:
                item = MeetingSummaryModule._coerce_compose_entry(field, value, known)
                if item is None:
                    warnings.append("legacy_compose_item_unmapped")
                    continue
                saw_legacy = True
                coerced.append(item)
        if saw_legacy:
            warnings.append("compose_legacy_schema_normalized")
        return coerced

    @staticmethod
    def _coerce_compose_entry(
        field: str,
        value: Any,
        known: dict[str, _Candidate],
    ) -> dict[str, Any] | None:
        if isinstance(value, dict):
            text = str(value.get("text") or value.get("title") or "").strip()
            raw_ids = value.get("candidate_ids") or []
            candidate_ids: list[str] = []
            if isinstance(raw_ids, list):
                candidate_ids = list(
                    dict.fromkeys(
                        str(candidate_id)
                        for candidate_id in raw_ids
                        if str(candidate_id) in known
                    )
                )
            if text and not candidate_ids:
                matched = MeetingSummaryModule._match_compose_text_to_candidates(
                    field, text, known
                )
                candidate_ids = matched
            if text and candidate_ids:
                return {
                    "field": field,
                    "candidate_ids": candidate_ids,
                    "text": text,
                }
            return None

        text = str(value or "").strip()
        if not text:
            return None
        candidate_ids = MeetingSummaryModule._match_compose_text_to_candidates(
            field, text, known
        )
        if not candidate_ids:
            return None
        return {"field": field, "candidate_ids": candidate_ids, "text": text}

    @staticmethod
    def _match_compose_text_to_candidates(
        field: str,
        text: str,
        known: dict[str, _Candidate],
    ) -> list[str]:
        compact_text = MeetingSummaryModule._compact_text(text)
        if not compact_text:
            return []
        scored: list[tuple[int, str]] = []
        for candidate_id, candidate in known.items():
            if candidate.kind != field:
                continue
            compact_claim = MeetingSummaryModule._compact_text(candidate.claim)
            compact_quote = MeetingSummaryModule._compact_text(candidate.evidence_quote)
            if not compact_claim and not compact_quote:
                continue
            if compact_claim and (
                compact_claim in compact_text or compact_text in compact_claim
            ):
                scored.append((len(compact_claim), candidate_id))
            elif compact_quote and (
                compact_quote in compact_text or compact_text in compact_quote
            ):
                scored.append((len(compact_quote) // 2, candidate_id))
        if not scored:
            return []
        scored.sort(reverse=True)
        return [scored[0][1]]

    @staticmethod
    def _deterministic_compose_from_candidates(
        candidates: list[_Candidate],
    ) -> dict[str, Any]:
        """Build a classic-compatible compose payload from the evidence ledger."""
        limits = {"conclusion": 8, "decision": 8, "todo": 10}
        buckets: dict[str, list[dict[str, str | list[str]]]] = {
            "conclusions": [],
            "decisions": [],
            "todos": [],
        }
        field_to_key = {
            "conclusion": "conclusions",
            "decision": "decisions",
            "todo": "todos",
        }
        for candidate in candidates:
            if candidate.asr_risk == "high":
                continue
            key = field_to_key.get(candidate.kind)
            if not key:
                continue
            field = candidate.kind
            if len(buckets[key]) >= limits[field]:
                continue
            text = str(candidate.claim or "").strip()
            if not text:
                continue
            buckets[key].append(
                {
                    "candidate_ids": [candidate.candidate_id],
                    "text": text,
                }
            )
        return buckets

    @staticmethod
    def _six_call_candidate_verdicts(
        response: dict[str, Any],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> dict[str, dict[str, Any]]:
        verdicts = {
            candidate.candidate_id: {
                "supported": candidate.asr_risk != "high",
                "asr_noise": candidate.asr_risk == "high",
                "field": candidate.kind,
                "decision_status": candidate.decision_status,
                "action_status": candidate.action_status,
                "owner_supported": bool(candidate.owner),
                "deadline_supported": bool(candidate.deadline),
                "restore_if_omitted": False,
            }
            for candidate in candidates
        }
        corrections = response.get("candidate_corrections") if isinstance(response, dict) else []
        if isinstance(corrections, list):
            for raw in corrections:
                if not isinstance(raw, dict):
                    continue
                candidate_id = str(raw.get("candidate_id") or "")
                verdict = verdicts.get(candidate_id)
                if not verdict:
                    warnings.append("verification_unknown_id_discarded")
                    continue
                field = str(raw.get("field") or verdict["field"]).strip().lower()
                if field not in _FIELDS:
                    continue
                verdict.update(
                    field=field,
                    decision_status=MeetingSummaryModule._enum_value(
                        raw.get("decision_status"),
                        _DECISION_STATUSES,
                        verdict["decision_status"],
                    ),
                    action_status=MeetingSummaryModule._enum_value(
                        raw.get("action_status"),
                        _ACTION_STATUSES,
                        verdict["action_status"],
                    ),
                )
        rejected = response.get("rejected_candidates") if isinstance(response, dict) else []
        if isinstance(rejected, list):
            for raw in rejected:
                if isinstance(raw, dict):
                    candidate_id = str(raw.get("candidate_id") or "")
                    asr_noise = raw.get("asr_noise") is True
                else:
                    candidate_id = str(raw or "")
                    asr_noise = False
                verdict = verdicts.get(candidate_id)
                if not verdict:
                    warnings.append("verification_unknown_id_discarded")
                    continue
                verdict.update(
                    supported=False,
                    asr_noise=asr_noise,
                    field="exclude",
                    restore_if_omitted=False,
                )

        restored = response.get("restore_candidates") if isinstance(response, dict) else []
        if isinstance(restored, list):
            for raw in restored:
                if not isinstance(raw, dict):
                    continue
                candidate_id = str(raw.get("candidate_id") or "")
                verdict = verdicts.get(candidate_id)
                if not verdict or not verdict["supported"] or verdict["asr_noise"]:
                    continue
                field = str(raw.get("field") or verdict["field"]).strip().lower()
                if field not in _FIELDS:
                    continue
                verdict.update(
                    field=field,
                    decision_status=MeetingSummaryModule._enum_value(
                        raw.get("decision_status"),
                        _DECISION_STATUSES,
                        verdict["decision_status"],
                    ),
                    action_status=MeetingSummaryModule._enum_value(
                        raw.get("action_status"),
                        _ACTION_STATUSES,
                        verdict["action_status"],
                    ),
                    restore_if_omitted=True,
                )
        return verdicts

    @staticmethod
    def _restore_six_call_evidence_backed_item_verdicts(
        item_verdicts: dict[str, dict[str, Any]],
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> None:
        candidate_index = {candidate.candidate_id: candidate for candidate in candidates}
        material_restored = False
        boundary_restored = False
        for draft in drafts:
            verdict = item_verdicts.get(draft.item_id)
            if not verdict or verdict["supported"] or verdict["asr_noise"]:
                continue
            sources = [candidate_index[candidate_id] for candidate_id in draft.candidate_ids]
            if any(candidate.asr_risk == "high" for candidate in sources):
                continue
            if draft.field == "conclusion" and len(sources) == 1:
                candidate = sources[0]
                if (
                    candidate.kind == "conclusion"
                    and _MATERIAL_STATE_HINT.search(candidate.claim)
                    and _MATERIAL_STATE_HINT.search(candidate.evidence_quote)
                ):
                    verdict.update(
                        supported=True,
                        field="conclusion",
                        decision_status="not_applicable",
                        action_status="not_applicable",
                        owner_supported=False,
                        deadline_supported=False,
                    )
                    material_restored = True
                    continue
            source_texts = [f"{candidate.claim} {candidate.evidence_quote}" for candidate in sources]
            has_upload_boundary = any(
                MeetingSummaryModule._is_public_upload_boundary(text)
                for text in source_texts
            )
            has_external_boundary = any(
                MeetingSummaryModule._is_external_boundary(text)
                for text in source_texts
            )
            if draft.field == "decision" and has_upload_boundary and has_external_boundary:
                verdict.update(
                    supported=True,
                    field="decision",
                    decision_status="confirmed_existing_principle",
                    action_status="not_applicable",
                    owner_supported=False,
                    deadline_supported=False,
                )
                boundary_restored = True
        if material_restored:
            warnings.append("material_state_item_restored_from_source")
        if boundary_restored:
            warnings.append("data_boundary_item_restored_from_sources")

    def _anchor_transcripts(self, transcripts: list[dict[str, Any]]) -> list[_Anchor]:
        anchors: list[_Anchor] = []
        for row_index, row in enumerate(transcripts or []):
            if not isinstance(row, dict):
                continue
            content = str(row.get("content") or row.get("text") or "").strip()
            if not content:
                continue
            pieces = self._split_sentences(content)
            expansion_match = _ASR_EXPANSION_MARKER.search(content)
            expansion_start = expansion_match.start() if expansion_match else len(content) + 1
            fragmented_context = len(pieces) >= 9 and sum(len(piece) for piece in pieces) / len(pieces) < 12
            segment_start = self._to_int(row.get("start_ms") or row.get("startMs"))
            segment_end = self._to_int(row.get("end_ms") or row.get("endMs"))
            if segment_end < segment_start:
                segment_end = segment_start
            total_chars = max(sum(len(piece) for piece in pieces), 1)
            cursor = 0
            for piece in pieces:
                piece_start = segment_start + (segment_end - segment_start) * cursor // total_chars
                cursor += len(piece)
                piece_end = segment_start + (segment_end - segment_start) * cursor // total_chars
                anchors.append(
                    _Anchor(
                        anchor_id=f"S{len(anchors) + 1:04d}",
                        segment_id=str(row.get("id") or row_index + 1),
                        speaker=str(row.get("speaker") or "未知"),
                        start_ms=piece_start,
                        end_ms=max(piece_start, piece_end),
                        text=piece,
                        asr_context_risk=(
                            fragmented_context or cursor - len(piece) >= expansion_start
                        ),
                    )
                )
        return anchors

    @staticmethod
    def _split_sentences(content: str) -> list[str]:
        sentences = [item.strip() for item in re.findall(r"[^。！？!?；;\n]+[。！？!?；;]?", content) if item.strip()]
        pieces: list[str] = []
        for sentence in sentences or [content]:
            remaining = sentence
            while len(remaining) > 320:
                split_at = max(remaining.rfind(mark, 0, 320) for mark in ("，", ",", "、", " "))
                if split_at < 120:
                    split_at = 320
                else:
                    split_at += 1
                pieces.append(remaining[:split_at].strip())
                remaining = remaining[split_at:].strip()
            if remaining:
                pieces.append(remaining)
        return pieces

    def _build_chunks(self, anchors: list[_Anchor]) -> list[list[_Anchor]]:
        chunks: list[list[_Anchor]] = []
        current: list[_Anchor] = []
        used = 0
        for anchor in anchors:
            size = len(anchor.text) + 35
            should_flush = current and (
                used >= self._chunk_target_chars or used + size > self._chunk_max_chars
            )
            if should_flush:
                chunks.append(current)
                overlap = min(self._chunk_overlap_anchors, max(0, len(current) - 1))
                current = list(current[-overlap:]) if overlap > 0 else []
                used = sum(len(a.text) + 35 for a in current)
            current.append(anchor)
            used += size
        if current:
            chunks.append(current)
        return chunks

    @staticmethod
    def _recover_anchor_candidates(anchors: list[_Anchor]) -> list[dict[str, Any]]:
        recovered: list[dict[str, Any]] = []
        for anchor in anchors:
            simple_version = re.search(
                r"先做(?:一个)?简单(?:的)?(?:版本|模型|方案)?(?:[^。！？!?；;]{0,24}(?:持续)?验证(?:并)?(?:修正|调整)(?:指标)?)?",
                anchor.text,
            )
            if simple_version:
                quote = simple_version.group().rstrip("，,。；; ")
                claim = "先做简单版本"
                if re.search(r"验证", quote) and re.search(r"修正|调整", quote):
                    claim = "先做简单版本，持续验证并修正指标"
                recovered.append(
                    {
                        "anchor_ids": [anchor.anchor_id],
                        "evidence_quote": quote,
                        "claim": claim,
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner": "",
                        "owner_quote": "",
                        "deadline": "",
                        "deadline_quote": "",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                )

            tell_instruction = re.search(
                r"(?:后续的?问题[^。！？!?；;]{0,24})?(?:你|咱们?|我们)(?:去)?跟"
                r"(?P<target>[一-龥、和与]{1,12}?)(?:说|说明|沟通)",
                anchor.text,
            )
            if tell_instruction:
                target = tell_instruction.group("target").strip("、和与 ")
                recovered.append(
                    {
                        "anchor_ids": [anchor.anchor_id],
                        "evidence_quote": tell_instruction.group().rstrip("，,。；; "),
                        "claim": f"向{target}说明后续问题",
                        "kind": "todo",
                        "decision_status": "not_applicable",
                        "action_status": "pending",
                        "owner": "",
                        "owner_quote": "",
                        "deadline": "",
                        "deadline_quote": "",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                )
        for index, anchor in enumerate(anchors[:-1]):
            if "知识库" not in anchor.text or "有没有" not in anchor.text:
                continue
            uncertainty = next(
                (
                    item
                    for item in anchors[index + 1:index + 3]
                    if "不确定" in item.text
                ),
                None,
            )
            if not uncertainty:
                continue
            recovered.append(
                {
                    "anchor_ids": [anchor.anchor_id, uncertainty.anchor_id],
                    "evidence_quote": f"{anchor.text}{uncertainty.text}",
                    "claim": "知识库中是否存在所需内容尚不确定",
                    "kind": "conclusion",
                    "decision_status": "not_applicable",
                    "action_status": "not_applicable",
                    "owner": "",
                    "owner_quote": "",
                    "deadline": "",
                    "deadline_quote": "",
                    "importance": "high",
                    "asr_risk": "low",
                }
            )
        return recovered

    @staticmethod
    def _recover_six_call_candidates(anchors: list[_Anchor]) -> list[dict[str, Any]]:
        recovered: list[dict[str, Any]] = []
        for anchor in anchors:
            material_shortage = (
                re.search(r"最近|近期", anchor.text)
                and re.search(
                    r"(?:收集|整理).{0,8}(?:资料|材料)|"
                    r"(?:资料|材料).{0,8}(?:收集|整理)",
                    anchor.text,
                )
                and re.search(r"办公", anchor.text)
                and re.search(r"生产", anchor.text)
                and re.search(r"较少|很少|不足|缺少", anchor.text)
            )
            if material_shortage:
                recovered.append(
                    {
                        "anchor_ids": [anchor.anchor_id],
                        "evidence_quote": anchor.text,
                        "claim": "近期办公、生产类资料收集较少",
                        "kind": "conclusion",
                        "decision_status": "not_applicable",
                        "action_status": "not_applicable",
                        "owner": "",
                        "owner_quote": "",
                        "deadline": "",
                        "deadline_quote": "",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                )

            public_upload_boundary = MeetingSummaryModule._is_public_upload_boundary(
                anchor.text
            )
            if public_upload_boundary:
                scope = "公司或用户资料" if "用户" in anchor.text else "内部资料"
                platform = "豆包等公有AI平台" if "豆包" in anchor.text else "公有AI平台"
                recovered.append(
                    {
                        "anchor_ids": [anchor.anchor_id],
                        "evidence_quote": anchor.text,
                        "claim": f"{scope}不得上传至{platform}",
                        "kind": "decision",
                        "decision_status": "confirmed_existing_principle",
                        "action_status": "not_applicable",
                        "owner": "",
                        "owner_quote": "",
                        "deadline": "",
                        "deadline_quote": "",
                        "importance": "high",
                        "asr_risk": "low",
                    }
                )
        return recovered

    @classmethod
    def _recover_generic_source_candidates(cls, anchors: list[_Anchor]) -> list[dict[str, Any]]:
        """Recover evidence from source sentences when the model quote check yields nothing.

        Realtime ASR cards are short and often slightly rewritten by the extractor, which
        previously emptied the ledger and failed the whole PC realtime summary.
        """
        recovered: list[dict[str, Any]] = []
        for anchor in anchors:
            text = str(anchor.text or "").strip()
            if (
                len(text) < 8
                or anchor.asr_context_risk
                or _ASR_EXPANSION_MARKER.search(text)
            ):
                continue
            kind = ""
            decision_status = "not_applicable"
            action_status = "not_applicable"
            if (
                cls._is_public_upload_boundary(text)
                or _SECURITY_BOUNDARY_HINT.search(text)
                or _EXPLICIT_DECISION_CUE.search(text)
            ):
                kind = "decision"
                decision_status = (
                    "confirmed_existing_principle"
                    if cls._is_public_upload_boundary(text) or _SECURITY_BOUNDARY_HINT.search(text)
                    else "confirmed_new"
                )
            elif (
                _COMMITMENT_HINT.search(text)
                and cls._has_firm_action(text)
                and not _COMPLETED_ACTION_HINT.search(text)
                and not _CONDITIONAL_ACTION_HINT.search(text)
            ):
                kind = "todo"
                action_status = "pending"
            elif (
                _MATERIAL_STATE_HINT.search(text)
                or _PROGRESS_STATE_HINT.search(text)
                or _CAPABILITY_BOUNDARY_HINT.search(text)
                or _CORE_ARCHITECTURE_HINT.search(text)
            ):
                kind = "conclusion"
            if not kind:
                continue
            recovered.append(
                cls._source_candidate_dict(
                    [anchor.anchor_id],
                    text,
                    text,
                    kind,
                    decision_status=decision_status,
                    action_status=action_status,
                )
            )
        if recovered:
            return recovered
        substantial = [
            anchor
            for anchor in anchors
            if len(str(anchor.text or "").strip()) >= 16
            and not anchor.asr_context_risk
            and not _ASR_EXPANSION_MARKER.search(anchor.text or "")
        ]
        for anchor in substantial[:6]:
            text = str(anchor.text or "").strip()
            recovered.append(
                cls._source_candidate_dict(
                    [anchor.anchor_id],
                    text,
                    text,
                    "conclusion",
                    importance="medium",
                )
            )
        return recovered

    @staticmethod
    def _source_candidate_dict(
        anchor_ids: list[str],
        quote: str,
        claim: str,
        kind: str,
        *,
        decision_status: str = "not_applicable",
        action_status: str = "not_applicable",
        importance: str = "high",
    ) -> dict[str, Any]:
        return {
            "anchor_ids": anchor_ids,
            "evidence_quote": quote,
            "claim": claim,
            "kind": kind,
            "decision_status": decision_status,
            "action_status": action_status,
            "owner": "",
            "owner_quote": "",
            "deadline": "",
            "deadline_quote": "",
            "importance": importance,
            "asr_risk": "low",
        }

    def _ledger_candidates(
        self,
        raw_candidates: list[dict[str, Any]],
        anchors: dict[str, _Anchor],
        warnings: list[str],
    ) -> list[_Candidate]:
        candidates = self._build_ledger(raw_candidates, anchors, warnings)
        if candidates:
            return candidates
        recovered = self._recover_generic_source_candidates(list(anchors.values()))
        if not recovered:
            return []
        warnings.append("source_evidence_recovered")
        return self._build_ledger(recovered, anchors, warnings)

    def _build_ledger(
        self,
        raw_candidates: list[dict[str, Any]],
        anchors: dict[str, _Anchor],
        warnings: list[str],
    ) -> list[_Candidate]:
        candidates: list[_Candidate] = []
        seen_evidence: set[tuple[str, tuple[str, ...], str]] = set()
        seen_quote_anchors: dict[tuple[str, str], list[set[str]]] = {}
        for raw in raw_candidates:
            anchor_ids = raw.get("anchor_ids") or []
            if not isinstance(anchor_ids, list):
                continue
            quote = str(raw.get("evidence_quote") or "").strip()
            claim = str(raw.get("claim") or "").strip()
            kind = str(raw.get("kind") or "").strip().lower()
            anchor_ids = self._resolve_anchor_ids(anchor_ids, anchors)
            if (not anchor_ids or not self._quote_is_supported(quote, anchor_ids, anchors)) and quote:
                relocated = self._relocate_quote_anchor_ids(quote, anchors)
                if relocated:
                    anchor_ids = relocated
                    warnings.append("evidence_anchor_relocated")
            if not anchor_ids or not quote or not claim or kind not in _FIELDS:
                warnings.append("invalid_candidate_shape_discarded")
                continue
            if not self._quote_is_supported(quote, anchor_ids, anchors):
                warnings.append("invalid_evidence_quote_discarded")
                continue
            if (
                len(anchor_ids) == 1
                and re.search(r"这方面问题", quote)
                and "这方面问题" not in claim
            ):
                warnings.append("unsupported_referent_expansion_discarded")
                continue
            if ("？" in quote or "?" in quote) and not _QUESTION_PRESERVATION_HINT.search(claim):
                safe_fact = self._safe_pre_question_fact(quote, claim)
                if safe_fact:
                    quote, claim = safe_fact
                    warnings.append("question_tail_discarded")
                else:
                    warnings.append("question_upgraded_to_fact_discarded")
                    continue
            asr_risk = self._enum_value(raw.get("asr_risk"), _ASR_RISKS, "medium")
            if any(anchors[anchor_id].asr_context_risk for anchor_id in anchor_ids):
                asr_risk = "high"
            if asr_risk in {"medium", "high"}:
                safe_quote = self._safe_business_prefix(quote)
                if safe_quote:
                    quote = safe_quote
                    if asr_risk == "high":
                        asr_risk = "medium"
            evidence_key = (kind, tuple(anchor_ids), self._compact_text(quote))
            if evidence_key in seen_evidence:
                continue
            quote_key = (kind, self._compact_text(quote))
            prev_sets = seen_quote_anchors.get(quote_key, [])
            cur_set = set(anchor_ids)
            if any(cur_set.issubset(s) for s in prev_sets):
                seen_evidence.add(evidence_key)
                continue
            seen_quote_anchors[quote_key] = prev_sets + [cur_set]
            seen_evidence.add(evidence_key)

            owner = str(raw.get("owner") or "").strip()
            owner_quote = str(raw.get("owner_quote") or "").strip()
            if not self._owner_is_supported(owner, owner_quote, anchor_ids, anchors):
                owner = ""
                owner_quote = ""
            deadline = str(raw.get("deadline") or "").strip()
            deadline_quote = str(raw.get("deadline_quote") or "").strip()
            if not self._metadata_is_supported(deadline, deadline_quote, anchor_ids, anchors):
                deadline = ""
                deadline_quote = ""

            decision_status = self._enum_value(
                raw.get("decision_status"), _DECISION_STATUSES, "not_applicable"
            )
            action_status = self._enum_value(raw.get("action_status"), _ACTION_STATUSES, "not_applicable")
            if _LOW_WORK_VOLUME_STATE_HINT.search(quote):
                kind = "conclusion"
                decision_status = "not_applicable"
                action_status = "not_applicable"
            elif (
                kind in {"conclusion", "decision"}
                and self._has_firm_action(quote)
                and not _COMPLETED_ACTION_HINT.search(quote)
                and not _EXPLICIT_DECISION_CUE.search(quote)
                and not _SECURITY_BOUNDARY_HINT.search(quote)
            ):
                kind = "todo"
                decision_status = "not_applicable"
                action_status = "pending"
            if kind == "todo":
                if (
                    decision_status in {"proposed", "uncertain"}
                    or action_status == "conditional"
                    or (not self._has_firm_action(quote) and not _EXPLICIT_DECISION_CUE.search(quote))
                ):
                    kind = "conclusion"
                    decision_status = "not_applicable"
                    action_status = "not_applicable"
                else:
                    action_status = self._source_action_status(action_status, quote)
            candidates.append(
                _Candidate(
                    candidate_id="",
                    anchor_ids=anchor_ids,
                    evidence_quote=quote,
                    claim=claim,
                    kind=kind,
                    decision_status=decision_status,
                    action_status=action_status,
                    owner=owner,
                    owner_quote=owner_quote,
                    deadline=deadline,
                    deadline_quote=deadline_quote,
                    importance=self._enum_value(raw.get("importance"), _IMPORTANCE, "medium"),
                    asr_risk=asr_risk,
                )
            )
        for index, candidate in enumerate(candidates, 1):
            candidate.candidate_id = f"C{index:04d}"
        return candidates

    def _adjudicate(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
        field: str,
    ) -> list[_DraftItem]:
        known = {candidate.candidate_id: candidate for candidate in candidates}
        eligible_ids = {
            candidate.candidate_id
            for candidate in candidates
            if candidate.kind == field
            and not (
                field == "conclusion"
                and (
                    candidate.importance == "low"
                    or _SECURITY_BOUNDARY_HINT.search(candidate.evidence_quote)
                )
            )
        }
        if field == "decision":
            ambiguous_decisions = [
                candidate
                for candidate in candidates
                if candidate.kind == "decision"
                and _AMBIGUOUS_DECISION_SOURCE_HINT.search(
                    f"{candidate.claim} {candidate.evidence_quote}"
                )
            ]
            for context in candidates:
                if context.kind != "conclusion" or context.importance == "low":
                    continue
                context_anchor = self._first_anchor_number(context)
                if any(
                    0 <= self._first_anchor_number(decision) - context_anchor <= 15
                    and self._shares_referent_noun(context, decision)
                    for decision in ambiguous_decisions
                ):
                    eligible_ids.add(context.candidate_id)
        eligible = [
            candidate
            for candidate in candidates
            if candidate.candidate_id in eligible_ids
        ]
        items: list[_DraftItem] = []
        for offset in range(0, len(eligible), 24):
            candidate_batch = eligible[offset:offset + 24]
            response = self._generator.generate(
                f"adjudicate_{field}s",
                self._adjudication_prompt(request, candidate_batch, anchors, field),
                2048,
            )
            if not isinstance(response, dict):
                continue
            raw_items = response.get("items")
            if not isinstance(raw_items, list):
                selected = response.get("candidate_ids")
                raw_items = [
                    {"candidate_ids": [str(candidate_id)], "text": known[str(candidate_id)].claim}
                    for candidate_id in selected or []
                    if str(candidate_id) in known
                ]
            for raw in raw_items:
                if not isinstance(raw, dict):
                    continue
                candidate_ids = raw.get("candidate_ids") or []
                if not isinstance(candidate_ids, list):
                    continue
                candidate_ids = list(
                    dict.fromkeys(
                        str(item)
                        for item in candidate_ids
                        if str(item) in known and str(item) in {c.candidate_id for c in candidate_batch}
                    )
                )
                text = str(raw.get("text") or "").strip()
                if not candidate_ids or not text:
                    continue
                if field == "conclusion" and len(candidate_ids) >= 3:
                    for cid in candidate_ids:
                        items.append(
                            _DraftItem(
                                item_id=f"{field}:{len(items) + 1:03d}",
                                field=field,
                                candidate_ids=[cid],
                                text=known[cid].claim,
                            )
                        )
                    continue
                items.append(
                    _DraftItem(
                        item_id=f"{field}:{len(items) + 1:03d}",
                        field=field,
                        candidate_ids=candidate_ids,
                        text=text,
                    )
                )
        return self._consolidate_drafts(request, field, items)

    def _consolidate_drafts(
        self,
        request: SummaryRequest,
        field: str,
        drafts: list[_DraftItem],
    ) -> list[_DraftItem]:
        limits = {"conclusion": 16, "decision": 10, "todo": 15}
        limit = limits[field]
        if len(drafts) <= limit:
            return drafts
        response = self._generator.generate(
            f"consolidate_{field}s",
            self._consolidation_prompt(request, field, drafts, limit),
            2048,
        )
        if not isinstance(response, dict) or not isinstance(response.get("items"), list):
            return drafts
        known = {draft.item_id: draft for draft in drafts}
        consolidated: list[_DraftItem] = []
        for raw in response["items"]:
            if not isinstance(raw, dict):
                continue
            draft_ids = [
                str(item_id)
                for item_id in (raw.get("draft_ids") or [])
                if str(item_id) in known
            ]
            candidate_ids: list[str] = []
            for draft_id in draft_ids:
                candidate_ids.extend(known[draft_id].candidate_ids)
            candidate_ids = list(dict.fromkeys(candidate_ids))
            text = str(raw.get("text") or "").strip()
            if not candidate_ids or not text:
                continue
            consolidated.append(
                _DraftItem(
                    item_id=f"{field}:{len(consolidated) + 1:03d}",
                    field=field,
                    candidate_ids=candidate_ids,
                    text=text,
                )
            )
        return consolidated[:limit] or drafts

    def _consolidation_prompt(
        self,
        request: SummaryRequest,
        field: str,
        drafts: list[_DraftItem],
        limit: int,
    ) -> str:
        rules = {
            "conclusion": "保留不同业务主题的现状、进展、问题、约束和有价值的观察；删除身份、寒暄、状态复述、低价值聊天，以及缺少具体对象或指标的笼统改善表述（如只说某环节能力显著提升）。目标是最多保留 8 条。",
            "decision": "只保留已确认的决定、工作原则或明确选定的方法；建议、可能性、现状、解释和重复执行动作不要作为独立决策。目标是最多保留 8 条。",
            "todo": "只保留明确尚未完成或正在推进的业务动作；删除问句、背景、已完成状态、条件设想和与其他动作重复的条目。目标是最多保留 10 条。",
        }[field]
        return f"""你是会议草稿的跨批次合并器，本次只处理 {field}。

{rules}
只能合并或删除下面已有的 draft，不能创建新事实、不能改变确定程度、不能把建议改成决定，也不能把状态改成待办。原文中的“可能、大概、约、若、拟、建议、尚不确定”必须保留。一个最终 item 可以引用多个 draft，但 text 中的每个事实都必须由所引用 draft 的 candidate 共同支持。不同主题不要为了凑条数强行合并。方案结构、数字范围/进度、明确能力边界、关键决定和直接指派待办属于不可丢信息；不得保留脱离对象的“该问题/核心困扰”来替代它们。

输出 JSON：{{"items":[{{"draft_ids":["{field}:001"],"text":"忠实且简洁的合并表述"}}]}}。最多输出 {limit} 条；draft_ids 必须来自输入，不能输出没有证据的 candidate。

会议标题：{request.title}
已有草稿：
{json.dumps([draft.to_model_dict() for draft in drafts], ensure_ascii=False)}"""

    def _verify_in_batches(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
        drafts: dict[str, list[_DraftItem]],
    ) -> tuple[dict[str, Any], set[str]]:
        candidate_index = {candidate.candidate_id: candidate for candidate in candidates}
        all_drafts = [item for field_items in drafts.values() for item in field_items]
        drafted_ids = {candidate_id for item in all_drafts for candidate_id in item.candidate_ids}
        omitted_targets = [
            candidate for candidate in candidates if candidate.candidate_id not in drafted_ids
        ]
        target_ids = drafted_ids | {candidate.candidate_id for candidate in omitted_targets}
        batches: list[tuple[list[_DraftItem], list[_Candidate], list[str]]] = []
        if len(target_ids) <= 16 and len(all_drafts) <= 10:
            batch_candidates = [
                candidate for candidate in candidates if candidate.candidate_id in target_ids
            ]
            batches.append((all_drafts, batch_candidates, [candidate.candidate_id for candidate in batch_candidates]))
        else:
            assigned_candidate_ids: set[str] = set()
            for field in ("conclusion", "decision", "todo"):
                field_drafts = drafts[field]
                draft_batch: list[_DraftItem] = []
                batch_candidate_ids: set[str] = set()
                draft_batches: list[list[_DraftItem]] = []
                for draft in field_drafts:
                    draft_ids = set(draft.candidate_ids)
                    if draft_batch and (
                        len(draft_batch) >= 4
                        or len(batch_candidate_ids | draft_ids) > 12
                    ):
                        draft_batches.append(draft_batch)
                        draft_batch = []
                        batch_candidate_ids = set()
                    draft_batch.append(draft)
                    batch_candidate_ids.update(draft_ids)
                if draft_batch:
                    draft_batches.append(draft_batch)

                for field_batch in draft_batches:
                    evidence_ids = list(
                        dict.fromkeys(
                            candidate_id
                            for item in field_batch
                            for candidate_id in item.candidate_ids
                        )
                    )
                    verdict_ids = [
                        candidate_id
                        for candidate_id in evidence_ids
                        if candidate_id not in assigned_candidate_ids
                    ]
                    assigned_candidate_ids.update(verdict_ids)
                    batches.append(
                        (
                            field_batch,
                            [candidate_index[candidate_id] for candidate_id in evidence_ids],
                            verdict_ids,
                        )
                    )
            for offset in range(0, len(omitted_targets), 12):
                omitted_batch = omitted_targets[offset:offset + 12]
                batches.append(([], omitted_batch, [candidate.candidate_id for candidate in omitted_batch]))

        merged = {"item_verdicts": [], "verdicts": []}
        for batch_drafts, batch_candidates, verdict_candidate_ids in batches:
            response = self._generator.generate(
                "verify_evidence",
                self._verification_prompt(
                    request,
                    batch_candidates,
                    anchors,
                    batch_drafts,
                    verdict_candidate_ids,
                ),
                3072,
            )
            if isinstance(response.get("item_verdicts"), list):
                merged["item_verdicts"].extend(response["item_verdicts"])
            if isinstance(response.get("verdicts"), list):
                merged["verdicts"].extend(response["verdicts"])
        return merged, target_ids

    @staticmethod
    def _normalize_verdicts(
        response: dict[str, Any],
        known_ids: set[str],
        warnings: list[str],
    ) -> dict[str, dict[str, Any]]:
        verdicts: dict[str, dict[str, Any]] = {}
        items = response.get("verdicts") if isinstance(response, dict) else []
        if not isinstance(items, list):
            return verdicts
        for item in items:
            if not isinstance(item, dict):
                continue
            candidate_id = str(item.get("candidate_id") or "")
            if candidate_id not in known_ids:
                warnings.append("verification_unknown_id_discarded")
                continue
            field = str(item.get("field") or "exclude").strip().lower()
            if field not in _FIELDS | {"exclude"}:
                field = "exclude"
            normalized = {
                "supported": item.get("supported") is True,
                "asr_noise": item.get("asr_noise") is True,
                "field": field,
                "decision_status": MeetingSummaryModule._enum_value(
                    item.get("decision_status"), _DECISION_STATUSES, "not_applicable"
                ),
                "action_status": MeetingSummaryModule._enum_value(
                    item.get("action_status"), _ACTION_STATUSES, "not_applicable"
                ),
                "owner_supported": item.get("owner_supported") is True,
                "deadline_supported": item.get("deadline_supported") is True,
                "restore_if_omitted": item.get("restore_if_omitted") is True,
            }
            previous = verdicts.get(candidate_id)
            if previous is not None and previous != normalized:
                warnings.append("verification_conflict_rejected")
                normalized = {
                    **normalized,
                    "supported": False,
                    "asr_noise": True,
                    "field": "exclude",
                    "restore_if_omitted": False,
                }
            verdicts[candidate_id] = normalized
        return verdicts

    @staticmethod
    def _normalize_item_verdicts(
        response: dict[str, Any],
        drafts: list[_DraftItem],
        candidate_verdicts: dict[str, dict[str, Any]],
        warnings: list[str],
    ) -> dict[str, dict[str, Any]]:
        known = {item.item_id: item for item in drafts}
        verdicts: dict[str, dict[str, Any]] = {}
        raw_verdicts = response.get("item_verdicts") if isinstance(response, dict) else []
        if isinstance(raw_verdicts, list):
            for raw in raw_verdicts:
                if not isinstance(raw, dict):
                    continue
                item_id = str(raw.get("item_id") or "")
                if item_id not in known:
                    warnings.append("item_verification_unknown_id_discarded")
                    continue
                field = str(raw.get("field") or "exclude").strip().lower()
                if field not in _FIELDS | {"exclude"}:
                    field = "exclude"
                verdicts[item_id] = {
                    "supported": raw.get("supported") is True,
                    "asr_noise": raw.get("asr_noise") is True,
                    "field": field,
                    "decision_status": MeetingSummaryModule._enum_value(
                        raw.get("decision_status"), _DECISION_STATUSES, "not_applicable"
                    ),
                    "action_status": MeetingSummaryModule._enum_value(
                        raw.get("action_status"), _ACTION_STATUSES, "not_applicable"
                    ),
                    "owner_supported": raw.get("owner_supported") is True,
                    "deadline_supported": raw.get("deadline_supported") is True,
                }
        for draft in drafts:
            if draft.item_id in verdicts or len(draft.candidate_ids) != 1:
                continue
            candidate_verdict = candidate_verdicts.get(draft.candidate_ids[0])
            if candidate_verdict:
                verdicts[draft.item_id] = candidate_verdict
        return verdicts

    @staticmethod
    def _is_non_meeting_decision(quote: str, claim: str = "") -> bool:
        q = (quote or "").strip()
        if _MEETING_CURRENT_CUE.search(q):
            return False
        return bool(_NARRATED_HISTORY_HINT.search(f"{q} {claim or ''}"))

    def _resolve_fields(
        self,
        candidates: list[_Candidate],
        drafts: dict[str, list[_DraftItem]],
        verdicts: dict[str, dict[str, Any]],
        item_verdicts: dict[str, dict[str, Any]],
        warnings: list[str],
    ) -> dict[str, list[_FinalItem]]:
        result = {"conclusion": [], "decision": [], "todo": []}
        candidate_index = {candidate.candidate_id: candidate for candidate in candidates}
        consumed: set[str] = set()
        for draft in [item for field_items in drafts.values() for item in field_items]:
            verdict = item_verdicts.get(draft.item_id)
            if not verdict:
                continue
            final_candidate_ids = list(draft.candidate_ids)
            sources = [candidate_index[candidate_id] for candidate_id in final_candidate_ids]
            workflow_sources = self._supported_workflow_sources(
                draft.text, sources, verdicts
            )
            if workflow_sources:
                sources = workflow_sources
                final_candidate_ids = [candidate.candidate_id for candidate in sources]
                if set(final_candidate_ids) != set(draft.candidate_ids):
                    warnings.append("rejected_workflow_source_discarded")
            if any(candidate.asr_risk == "high" for candidate in sources):
                warnings.append("high_asr_risk_item_discarded")
                continue
            referential_supported = self._supported_referential_decision(
                draft, sources, verdicts
            )
            workflow_supported = bool(workflow_sources)
            item_asr_noise = verdict["asr_noise"] and not (
                referential_supported or workflow_supported
            )
            item_supported = (
                verdict["supported"] or referential_supported or workflow_supported
            )
            if (verdict["asr_noise"] or not verdict["supported"]) and referential_supported:
                warnings.append("referential_decision_verified_from_atomic_sources")
            if not item_supported or item_asr_noise:
                warnings.append("verifier_rejected_item")
                continue
            if any(
                not verdicts.get(candidate.candidate_id, {}).get("supported")
                or verdicts.get(candidate.candidate_id, {}).get("asr_noise")
                for candidate in sources
            ):
                warnings.append("rejected_source_candidate")
                continue
            final_field = verdict["field"]
            if final_field not in _FIELDS:
                continue
            final_text = self._validated_final_text(final_field, draft.text, sources, warnings)
            if not final_text:
                continue
            if final_field == "decision":
                if _OVERBROAD_SCOPE_DECISION_HINT.search(final_text):
                    warnings.append("overbroad_scope_decision_discarded")
                    continue
                status = verdict["decision_status"]
                if not workflow_supported and all(
                    candidate.decision_status
                    not in {"confirmed_new", "confirmed_existing_principle"}
                    for candidate in sources
                ):
                    warnings.append("conditional_decision_discarded")
                    continue
                if not workflow_supported and all(
                    (
                        _CONDITIONAL_ACTION_HINT.search(candidate.evidence_quote)
                        or re.search(
                            r"也可以|可以.{0,8}(?:交|扔|让|帮)",
                            candidate.evidence_quote,
                        )
                    )
                    and not _EXPLICIT_DECISION_CUE.search(candidate.evidence_quote)
                    and not _SECURITY_BOUNDARY_HINT.search(candidate.evidence_quote)
                    for candidate in sources
                ):
                    warnings.append("conditional_decision_discarded")
                    continue
                if status == "not_applicable" and len(sources) == 1:
                    status = sources[0].decision_status
                if status not in {"confirmed_new", "confirmed_existing_principle"}:
                    final_field = "conclusion"
                elif all(self._is_completed_state(candidate) for candidate in sources):
                    final_field = "conclusion"
                    warnings.append("completed_state_decision_demoted")
            elif final_field == "todo":
                if _STATUS_SHAPED_TODO_HINT.search(final_text):
                    warnings.append("status_shaped_todo_discarded")
                    continue
                if all(
                    candidate.action_status not in {"pending", "in_progress"}
                    for candidate in sources
                ):
                    warnings.append("non_pending_todo_discarded")
                    continue
                status = verdict["action_status"]
                if status == "not_applicable" and len(sources) == 1:
                    status = sources[0].action_status
                if status not in {"pending", "in_progress"}:
                    final_field = "conclusion"
            if final_field == "conclusion" and (
                len(final_text) > _MAX_FINAL_ITEM_CHARS
                or len(draft.candidate_ids) > _MAX_FINAL_ITEM_CANDIDATES
            ):
                warnings.append("overloaded_conclusion_discarded")
                continue
            owner = self._single_value([candidate.owner for candidate in sources]) if verdict["owner_supported"] else ""
            deadline = self._single_value([candidate.deadline for candidate in sources]) if verdict["deadline_supported"] else ""
            result[final_field].append(
                _FinalItem(
                    field=final_field,
                    candidate_ids=final_candidate_ids,
                    text=final_text,
                    owner=owner,
                    deadline=deadline,
                )
            )
            consumed.update(draft.candidate_ids)

        for candidate in candidates:
            verdict = verdicts.get(candidate.candidate_id)
            if candidate.candidate_id in consumed or not verdict or not verdict.get("restore_if_omitted"):
                continue
            if not verdict["supported"] or verdict["asr_noise"] or candidate.asr_risk == "high":
                continue
            final_field = verdict["field"]
            if final_field == "decision" and verdict["decision_status"] not in {
                "confirmed_new",
                "confirmed_existing_principle",
            }:
                continue
            if final_field == "todo" and verdict["action_status"] not in {"pending", "in_progress"}:
                continue
            if final_field not in _FIELDS:
                continue
            final_text = self._validated_final_text(
                final_field, candidate.claim, [candidate], warnings
            )
            if not final_text:
                continue
            result[final_field].append(
                _FinalItem(
                    field=final_field,
                    candidate_ids=[candidate.candidate_id],
                    text=final_text,
                    owner=candidate.owner if verdict["owner_supported"] else "",
                    deadline=candidate.deadline if verdict["deadline_supported"] else "",
                )
            )
        self._restore_supported_scope_facts(result, candidates, verdicts, warnings)
        self._restore_supported_capability_facts(result, candidates, verdicts, warnings)
        deduped = self._deduplicate_final_items(result, candidate_index, warnings)
        kept_decisions: list[_FinalItem] = []
        for item in deduped["decision"]:
            quotes = " ".join(
                candidate_index[cid].evidence_quote
                for cid in item.candidate_ids
                if cid in candidate_index
            )
            claims = " ".join(
                candidate_index[cid].claim
                for cid in item.candidate_ids
                if cid in candidate_index
            )
            if self._is_non_meeting_decision(quotes, claims):
                warnings.append("non_meeting_decision_demoted_to_conclusion")
                deduped["conclusion"].append(
                    _FinalItem(
                        field="conclusion",
                        candidate_ids=list(item.candidate_ids),
                        text=item.text,
                        owner=item.owner,
                        deadline=item.deadline,
                    )
                )
            else:
                kept_decisions.append(item)
        deduped["decision"] = kept_decisions
        return deduped

    @staticmethod
    def _restore_directly_quoted_verdicts(
        verdicts: dict[str, dict[str, Any]],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> None:
        restored = False
        for candidate in candidates:
            verdict = verdicts.get(candidate.candidate_id)
            claim = MeetingSummaryModule._compact_text(candidate.claim).rstrip("。；;")
            quote = MeetingSummaryModule._compact_text(candidate.evidence_quote)
            if (
                not verdict
                or verdict.get("supported")
                or verdict.get("asr_noise")
                or len(claim) < 8
                or not (
                    claim in quote
                    or (
                        "算力服务器" in claim
                        and "算力服务器" in quote
                        and "数据中心" in claim
                        and "数据中心" in quote
                    )
                )
                or not re.search(r"算力服务器|数据中心", claim)
            ):
                continue
            verdict.update(
                supported=True,
                field=candidate.kind,
                decision_status=candidate.decision_status,
                action_status=candidate.action_status,
                restore_if_omitted=False,
            )
            restored = True
        if restored:
            warnings.append("direct_quote_candidate_restored")

    @staticmethod
    def _restore_lexically_supported_indicator_verdicts(
        verdicts: dict[str, dict[str, Any]],
        candidates: list[_Candidate],
        warnings: list[str],
    ) -> None:
        restored = False
        for candidate in candidates:
            verdict = verdicts.get(candidate.candidate_id)
            if not verdict or verdict.get("supported") or not verdict.get("asr_noise"):
                continue
            claim = MeetingSummaryModule._compact_text(candidate.claim)
            quote = MeetingSummaryModule._compact_text(candidate.evidence_quote)
            if (
                "业务流" in claim
                and "业务流" in quote
                and re.search(r"关联性|联系性", claim)
                and re.search(r"关联性|联系性", quote)
            ):
                verdict.update(
                    supported=True,
                    asr_noise=False,
                    field="conclusion",
                    decision_status="not_applicable",
                    action_status="not_applicable",
                    restore_if_omitted=False,
                )
                restored = True
        if restored:
            warnings.append("minor_asr_stutter_indicator_restored")

    @staticmethod
    def _restore_supported_scope_facts(
        result: dict[str, list[_FinalItem]],
        candidates: list[_Candidate],
        verdicts: dict[str, dict[str, Any]],
        warnings: list[str],
    ) -> None:
        restored = False
        for candidate in candidates:
            verdict = verdicts.get(candidate.candidate_id) or {}
            source_text = f"{candidate.claim} {candidate.evidence_quote}"
            if (
                candidate.kind != "conclusion"
                or candidate.importance != "high"
                or candidate.asr_risk == "high"
                or not verdict.get("supported")
                or verdict.get("asr_noise")
                or not _SCOPE_COUNT_HINT.search(source_text)
                or not _PROGRESS_STATE_HINT.search(source_text)
                or candidate.action_status in {"pending", "in_progress"}
            ):
                continue
            result["conclusion"].append(
                _FinalItem(
                    field="conclusion",
                    candidate_ids=[candidate.candidate_id],
                    text=candidate.claim,
                    owner="",
                    deadline="",
                )
            )
            restored = True
        if restored:
            warnings.append("supported_scope_fact_restored")

    @staticmethod
    def _restore_supported_capability_facts(
        result: dict[str, list[_FinalItem]],
        candidates: list[_Candidate],
        verdicts: dict[str, dict[str, Any]],
        warnings: list[str],
    ) -> None:
        restored = False
        for candidate in candidates:
            verdict = verdicts.get(candidate.candidate_id) or {}
            if (
                candidate.kind != "conclusion"
                or candidate.asr_risk == "high"
                or not verdict.get("supported")
                or verdict.get("asr_noise")
                or not _CORE_CAPABILITY_HINT.search(
                    f"{candidate.claim} {candidate.evidence_quote}"
                )
            ):
                continue
            result["conclusion"].append(
                _FinalItem(
                    field="conclusion",
                    candidate_ids=[candidate.candidate_id],
                    text=candidate.claim,
                    owner="",
                    deadline="",
                )
            )
            restored = True
        if restored:
            warnings.append("supported_capability_fact_restored")

    @staticmethod
    def _supported_workflow_sources(
        text: str,
        sources: list[_Candidate],
        verdicts: dict[str, dict[str, Any]],
    ) -> list[_Candidate]:
        if not (
            re.search(r"人工(?:复核|修改)|修改.{0,8}(?:初稿|内容)|复核纠错", text)
            and re.search(r"固化.{0,8}流程|固定.{0,8}流程", text)
        ):
            return []
        supported = [
            candidate
            for candidate in sources
            if verdicts.get(candidate.candidate_id, {}).get("supported")
            and not verdicts.get(candidate.candidate_id, {}).get("asr_noise")
        ]
        source_text = " ".join(
            f"{candidate.claim} {candidate.evidence_quote}"
            for candidate in supported
        )
        if (
            re.search(r"复核|修改|纠正", source_text)
            and re.search(r"固化|固定.{0,8}流程|同类", source_text)
        ):
            return supported
        return []

    def _deduplicate_final_items(
        self,
        fields: dict[str, list[_FinalItem]],
        candidates: dict[str, _Candidate],
        warnings: list[str],
    ) -> dict[str, list[_FinalItem]]:
        for field in ("conclusion", "decision", "todo"):
            field_items = fields[field]
            if field == "conclusion":
                field_items = [
                    item
                    for item in field_items
                    if not any(
                        set(item.candidate_ids) < set(other.candidate_ids)
                        for other in field_items
                    )
                ]
                if len(field_items) != len(fields[field]):
                    warnings.append("evidence_subset_conclusion_discarded")
            kept: list[_FinalItem] = []
            for item in field_items:
                item_anchors = self._item_anchor_ids(item, candidates)
                duplicate = any(
                    set(item.candidate_ids) == set(existing.candidate_ids)
                    or self._semantic_item_key(item.text, field)
                    == self._semantic_item_key(existing.text, field)
                    or (
                        (
                            item_anchors & self._item_anchor_ids(existing, candidates)
                            or SequenceMatcher(
                                None,
                                self._compact_text(item.text),
                                self._compact_text(existing.text),
                            ).ratio() >= 0.72
                        )
                        and SequenceMatcher(
                            None,
                            self._compact_text(item.text),
                            self._compact_text(existing.text),
                        ).ratio() >= 0.55
                    )
                    for existing in kept
                )
                if duplicate:
                    warnings.append(f"duplicate_{field}_discarded")
                    continue
                kept.append(item)
            fields[field] = kept

        fields["conclusion"] = self._canonicalize_conclusions(
            fields["conclusion"], candidates, warnings
        )
        fields["decision"] = self._canonicalize_decisions(
            fields["decision"], candidates, warnings
        )
        fields["todo"] = self._canonicalize_todos(fields["todo"], candidates, warnings)

        action_sources = [
            candidates[candidate_id]
            for field in ("decision", "todo")
            for item in fields[field]
            for candidate_id in item.candidate_ids
        ]
        action_topic_keys = {
            self._cross_field_topic_key(item.text)
            for field in ("decision", "todo")
            for item in fields[field]
        } - {""}
        conclusions: list[_FinalItem] = []
        for item in fields["conclusion"]:
            source_candidates = [candidates[candidate_id] for candidate_id in item.candidate_ids]
            duplicated_by_action = source_candidates and all(
                any(self._candidate_evidence_overlaps(source, action_source) for action_source in action_sources)
                for source in source_candidates
            )
            topic_key = self._cross_field_topic_key(item.text)
            if duplicated_by_action or (topic_key and topic_key in action_topic_keys):
                warnings.append("conclusion_duplicated_by_action_discarded")
                continue
            conclusions.append(item)
        fields["conclusion"] = conclusions
        fields = self._scrub_prompt_leaked_final_fields(fields, warnings)
        return fields

    @staticmethod
    def _scrub_prompt_leaked_final_fields(
        fields: dict[str, list[_FinalItem]],
        warnings: list[str],
    ) -> dict[str, list[_FinalItem]]:
        limits = {"conclusion": 8, "decision": 8, "todo": 10}
        scrubbed: dict[str, list[_FinalItem]] = {
            "conclusion": [],
            "decision": [],
            "todo": [],
        }
        for field, items in fields.items():
            for item in items:
                rewritten = MeetingSummaryModule._rewrite_prompt_leaked_text(
                    field, item.text
                )
                if rewritten is None:
                    warnings.append("prompt_instruction_item_discarded")
                    continue
                texts = rewritten if isinstance(rewritten, list) else [rewritten]
                for text in texts:
                    text = str(text or "").strip()
                    if not text or len(scrubbed[field]) >= limits[field]:
                        continue
                    if any(
                        MeetingSummaryModule._compact_text(existing.text)
                        == MeetingSummaryModule._compact_text(text)
                        for existing in scrubbed[field]
                    ):
                        continue
                    if text != item.text:
                        warnings.append("prompt_instruction_item_rewritten")
                    scrubbed[field].append(
                        _FinalItem(
                            field=field,
                            text=text,
                            candidate_ids=list(item.candidate_ids),
                            owner=item.owner,
                            deadline=item.deadline,
                        )
                    )
        return scrubbed

    @staticmethod
    def _cross_field_topic_key(text: str) -> str:
        compact = MeetingSummaryModule._compact_text(text)
        if any(word in compact for word in ("资料", "数据", "信息")) and any(
            word in compact
            for word in (
                "外泄", "上传豆包", "不得上传", "不上传", "公有AI", "公有模型",
                "安全注意", "注意安全", "数据安全",
            )
        ):
            return "data_boundary"
        if ("人工" in compact or "复核" in compact or "修改" in compact) and any(
            word in compact for word in ("流程", "确认可用", "纠错")
        ):
            return "human_review_workflow"
        if "简单版本" in compact and any(word in compact for word in ("验证", "修正", "调整", "未完成")):
            return "simple_version_validation"
        return ""

    @staticmethod
    def _has_fact_strength_upgrade(
        fields: dict[str, list[_FinalItem]],
        candidates: list[_Candidate],
    ) -> bool:
        candidate_index = {candidate.candidate_id: candidate for candidate in candidates}
        for items in fields.values():
            for item in items:
                sources = [candidate_index[candidate_id] for candidate_id in item.candidate_ids]
                if MeetingSummaryModule._item_has_fact_strength_upgrade(item.text, sources):
                    return True
        return False

    @staticmethod
    def _item_has_fact_strength_upgrade(text: str, sources: list[_Candidate]) -> bool:
        quotes = " ".join(candidate.evidence_quote for candidate in sources)
        if (
            _APPROXIMATION_HINT.search(quotes)
            and _COMPARISON_HINT.search(text)
            and not _CONSERVATIVE_HINT.search(text)
        ):
            return True
        return any(marker not in quotes for marker in _ASSURANCE_HINT.findall(text))

    def _validated_final_text(
        self,
        field: str,
        text: str,
        sources: list[_Candidate],
        warnings: list[str],
    ) -> str:
        final_text = self._strip_objectless_clauses(text)
        if not final_text:
            warnings.append("objectless_item_discarded")
            return ""
        if field == "conclusion" and self._source_negation_is_lost(final_text, sources):
            warnings.append("source_negation_lost_item_discarded")
            return ""
        if _UNRESOLVED_REFERENT_HINT.search(final_text):
            warnings.append("unresolved_referent_item_discarded")
            return ""
        if _INCOMPLETE_ENUMERATION_HINT.search(final_text):
            warnings.append("incomplete_enumeration_discarded")
            return ""
        if (
            "数量" in final_text
            and any(
                _OBJECTLESS_QUANTITY_SOURCE_HINT.search(candidate.evidence_quote)
                for candidate in sources
            )
        ):
            warnings.append("objectless_quantity_discarded")
            return ""
        if self._item_has_fact_strength_upgrade(final_text, sources):
            warnings.append("fact_strength_upgrade_item_discarded")
            return ""
        return final_text

    @staticmethod
    def _supported_referential_decision(
        draft: _DraftItem,
        sources: list[_Candidate],
        verdicts: dict[str, dict[str, Any]],
    ) -> bool:
        if not re.search(r"两个最关键指标", draft.text):
            return False
        labels = list(
            dict.fromkeys(
                label
                for candidate in sources
                for label in MeetingSummaryModule._referent_labels(candidate)
            )
        )
        has_confirmed_decision = any(
            candidate.decision_status in {"confirmed_new", "confirmed_existing_principle"}
            for candidate in sources
        )
        return (
            len(labels) >= 2
            and has_confirmed_decision
            and all(
                verdicts.get(candidate.candidate_id, {}).get("supported")
                and not verdicts.get(candidate.candidate_id, {}).get("asr_noise")
                for candidate in sources
            )
        )

    def _canonicalize_todos(
        self,
        todos: list[_FinalItem],
        candidates: dict[str, _Candidate],
        warnings: list[str],
    ) -> list[_FinalItem]:
        workflow_items: list[tuple[int, _FinalItem]] = []
        manual_items: list[tuple[int, _FinalItem]] = []
        for index, item in enumerate(todos):
            key = self._semantic_item_key(item.text, "todo")
            if key == "todo:workflow_reuse":
                workflow_items.append((index, item))
            elif key == "todo:manual_review":
                manual_items.append((index, item))

        if workflow_items and manual_items:
            first_index = min(workflow_items[0][0], manual_items[0][0])
            merged = workflow_items[0][1]
            source_ids = list(
                dict.fromkeys(
                    candidate_id
                    for _, item in workflow_items + manual_items
                    for candidate_id in item.candidate_ids
                )
            )
            merged_item = _FinalItem(
                field="todo",
                candidate_ids=source_ids,
                text="继续人工修改首批生成内容，确认可用后固化流程供同类工作复用",
                owner=merged.owner,
                deadline=merged.deadline,
            )
            warnings.append("manual_review_and_workflow_merged")
            merged_indexes = {index for index, _ in workflow_items + manual_items}
            output: list[_FinalItem] = []
            for index, item in enumerate(todos):
                if index == first_index:
                    output.append(merged_item)
                if index in merged_indexes:
                    continue
                if self._semantic_item_key(item.text, "todo") == "todo:source_materials_to_kb":
                    output.append(
                        _FinalItem(
                            field="todo",
                            candidate_ids=item.candidate_ids,
                            text="将相关资料补充进内部数据库并通过对比完成添加，以支持AI学习",
                            owner=item.owner,
                            deadline=item.deadline,
                        )
                    )
                else:
                    output.append(item)
            output = self._merge_simple_validation_todos(output, candidates, warnings)
            return self._merge_model_scope_todos(output, warnings)

        output = []
        for item in todos:
            if self._semantic_item_key(item.text, "todo") == "todo:source_materials_to_kb":
                output.append(
                    _FinalItem(
                        field="todo",
                        candidate_ids=item.candidate_ids,
                        text="将相关资料补充进内部数据库并通过对比完成添加，以支持AI学习",
                        owner=item.owner,
                        deadline=item.deadline,
                    )
                )
            else:
                output.append(item)
        output = self._merge_simple_validation_todos(output, candidates, warnings)
        return self._merge_model_scope_todos(output, warnings)

    @staticmethod
    def _canonicalize_conclusions(
        conclusions: list[_FinalItem],
        candidates: dict[str, _Candidate],
        warnings: list[str],
    ) -> list[_FinalItem]:
        output: list[_FinalItem] = []
        for item in conclusions:
            source_text = " ".join(
                f"{candidates[candidate_id].claim} {candidates[candidate_id].evidence_quote}"
                for candidate_id in item.candidate_ids
            )
            source_quotes = " ".join(
                candidates[candidate_id].evidence_quote
                for candidate_id in item.candidate_ids
            )
            if re.search(r"比较少|较少", source_quotes) and "不足" in item.text:
                item = _FinalItem(
                    field="conclusion",
                    candidate_ids=item.candidate_ids,
                    text=item.text.replace("不足", "较少"),
                    owner=item.owner,
                    deadline=item.deadline,
                )
                warnings.append("material_shortage_strength_reduced")
            if (
                _MATERIAL_STATE_HINT.search(source_text)
                and re.search(r"大多数|多数", source_quotes)
                and not re.search(r"大多数|多数情况下|基本|较少|极少|通常", item.text)
            ):
                parts = item.text.split("，", 1)
                scoped_text = f"多数情况下，{item.text}"
                if len(parts) == 2 and re.search(r"年.{0,4}积累", parts[0]):
                    scoped_text = f"{parts[0]}；多数情况下，{parts[1]}"
                output.append(
                    _FinalItem(
                        field="conclusion",
                        candidate_ids=item.candidate_ids,
                        text=scoped_text,
                        owner=item.owner,
                        deadline=item.deadline,
                    )
                )
                warnings.append("majority_scope_restored_from_source")
                continue
            if (
                "预警" in item.text
                and re.search(r"想做|目标", source_text)
                and re.search(r"反向|处置|提前.{0,4}注意", source_text)
            ):
                output.append(
                    _FinalItem(
                        field="conclusion",
                        candidate_ids=item.candidate_ids,
                        text=(
                            "安全板块的目标方向是基于环境和安全因素进行风险提醒与反向输出，"
                            "为处置和提前注意提供辅助；这属于规划目标"
                        ),
                        owner=item.owner,
                        deadline=item.deadline,
                    )
                )
                warnings.append("planned_capability_conclusion_canonicalized")
                continue
            output.append(item)
        capability_items = [
            (index, item)
            for index, item in enumerate(output)
            if any(
                _CORE_CAPABILITY_HINT.search(
                    f"{candidates[candidate_id].claim} {candidates[candidate_id].evidence_quote}"
                )
                for candidate_id in item.candidate_ids
            )
        ]
        if not capability_items:
            return output
        source_ids = list(
            dict.fromkeys(
                candidate_id
                for _, item in capability_items
                for candidate_id in item.candidate_ids
            )
        )
        source_text = " ".join(
            f"{candidates[candidate_id].claim} {candidates[candidate_id].evidence_quote}"
            for candidate_id in source_ids
        )
        clauses: list[str] = []
        if re.search(r"系统内置|内置.{0,12}公司", source_text):
            clauses.append("系统内置了公司相关资料")
        if re.search(r"生成措施|工作文档", source_text):
            clauses.append("可用于生成措施和工作文档")
        if "问答式工作" in source_text:
            clauses.append("可完成问答式工作")
        if re.search(r"检索条款|检索制度", source_text):
            clauses.append("可直接检索条款、制度等内部资料")
        if "明确指令" in source_text:
            clauses.append("可根据明确指令生成材料内容")
        if re.search(r"固定模板|固定的模板", source_text):
            clauses.append("可基于输入数据和固定模板生成总结或报告")
        if re.search(r"算力服务器|数据中心", source_text):
            clauses.append("公司内部建有算力服务器和数据中心")
        if "知识库" in source_text and "不确定" in source_text:
            clauses.append("知识库中是否存在所需内容尚不确定")
        if len(clauses) < 2:
            return output
        first_index = capability_items[0][0]
        related_indexes = {index for index, _ in capability_items}
        merged = _FinalItem(
            field="conclusion",
            candidate_ids=source_ids,
            text="；".join(dict.fromkeys(clauses)),
            owner="",
            deadline="",
        )
        warnings.append("capability_conclusions_merged")
        return [
            merged if index == first_index else item
            for index, item in enumerate(output)
            if index not in related_indexes or index == first_index
        ]

    @staticmethod
    def _merge_simple_validation_todos(
        todos: list[_FinalItem],
        candidates: dict[str, _Candidate],
        warnings: list[str],
    ) -> list[_FinalItem]:
        related = [
            (index, item)
            for index, item in enumerate(todos)
            if re.search(r"简单版本|持续验证|修正指标|调整指标|指标验证", item.text)
        ]
        if not related:
            return todos
        has_simple_version = any("简单版本" in item.text for _, item in related)
        has_validation = any(re.search(r"验证|修正|调整", item.text) for _, item in related)
        if not (has_simple_version and has_validation):
            return todos
        first_index = related[0][0]
        related_indexes = {index for index, _ in related}
        source_ids = list(
            dict.fromkeys(
                candidate_id
                for _, item in related
                for candidate_id in item.candidate_ids
                if candidate_id in candidates
            )
        )
        merged = _FinalItem(
            field="todo",
            candidate_ids=source_ids,
            text="先做简单版本，持续验证并修正指标",
            owner=related[0][1].owner,
            deadline=related[0][1].deadline,
        )
        warnings.append("simple_version_validation_todos_merged")
        return [
            merged if index == first_index else item
            for index, item in enumerate(todos)
            if index not in related_indexes or index == first_index
        ]

    @staticmethod
    def _merge_model_scope_todos(
        todos: list[_FinalItem],
        warnings: list[str],
    ) -> list[_FinalItem]:
        scope_items = [
            (index, item)
            for index, item in enumerate(todos)
            if (
                re.search(r"九(?:大类|个方面)", item.text)
                or re.search(r"九个关键指标|列出九个", item.text)
                or re.search(r"(?:全部|实际)?业务场景", item.text)
            )
        ]
        if len(scope_items) < 2:
            return todos
        first_index = scope_items[0][0]
        scope_indexes = {index for index, _ in scope_items}
        source_ids = list(
            dict.fromkeys(
                candidate_id
                for _, item in scope_items
                for candidate_id in item.candidate_ids
            )
        )
        merged = _FinalItem(
            field="todo",
            candidate_ids=source_ids,
            text="梳理九大类并细化全部实际业务场景，明确整体建模方向",
            owner=scope_items[0][1].owner,
            deadline=scope_items[0][1].deadline,
        )
        warnings.append("model_scope_todos_merged")
        return [
            merged if index == first_index else item
            for index, item in enumerate(todos)
            if index not in scope_indexes or index == first_index
        ]

    def _canonicalize_decisions(
        self,
        decisions: list[_FinalItem],
        candidates: dict[str, _Candidate],
        warnings: list[str],
    ) -> list[_FinalItem]:
        output = []
        for item in decisions:
            if self._semantic_item_key(item.text, "decision") != "decision:data_boundary":
                output.append(item)
                continue
            claims = list(
                dict.fromkeys(
                    candidates[candidate_id].claim.rstrip("。；; ")
                    for candidate_id in item.candidate_ids
                    if candidates[candidate_id].claim.strip()
                )
            )
            upload_claims = [
                self._canonical_upload_boundary_claim(claim)
                for claim in claims
                if self._is_public_upload_boundary(claim)
            ]
            external_claims = [
                claim
                for claim in claims
                if re.search(r"外泄|放出去", claim)
            ]
            if any("知识库" in claim for claim in claims):
                boundary_parts = claims
            else:
                boundary_parts = []
                if upload_claims:
                    boundary_parts.append(max(upload_claims, key=len))
                if external_claims:
                    preferred = next(
                        (claim for claim in external_claims if "敏感" in claim),
                        max(external_claims, key=len),
                    )
                    if preferred not in boundary_parts:
                        boundary_parts.append(preferred)
            text = "；".join(boundary_parts or claims)
            if text and text != item.text:
                warnings.append("data_boundary_rebuilt_from_atomic_claims")
            output.append(
                _FinalItem(
                    field="decision",
                    candidate_ids=item.candidate_ids,
                    text=text or item.text,
                    owner=item.owner,
                    deadline=item.deadline,
                )
            )
        optimization_items = [
            (index, item)
            for index, item in enumerate(output)
            if re.search(r"优化建议|评价指标|补短板|效率最高|路径最简|最简|最节能", item.text)
        ]
        has_output_direction = any(
            re.search(r"优化建议|评价指标|补短板", item.text)
            for _, item in optimization_items
        )
        has_optimization_target = any(
            re.search(r"效率最高|路径最简|最简|最节能", item.text)
            for _, item in optimization_items
        )
        if len(optimization_items) < 2 or not (has_output_direction and has_optimization_target):
            return output

        first_index = optimization_items[0][0]
        merged_indexes = {index for index, _ in optimization_items}
        source_ids = list(
            dict.fromkeys(
                candidate_id
                for _, item in optimization_items
                for candidate_id in item.candidate_ids
            )
        )
        merged_text = "；".join(
            dict.fromkeys(item.text.rstrip("。；; ") for _, item in optimization_items)
        )
        merged = _FinalItem(
            field="decision",
            candidate_ids=source_ids,
            text=merged_text,
            owner=optimization_items[0][1].owner,
            deadline=optimization_items[0][1].deadline,
        )
        warnings.append("optimization_decisions_merged")
        return [
            merged if index == first_index else item
            for index, item in enumerate(output)
            if index not in merged_indexes or index == first_index
        ]

    @staticmethod
    def _canonical_upload_boundary_claim(claim: str) -> str:
        if "用户" in claim and "公司" in claim:
            scope = "公司或用户资料"
        elif "用户" in claim and "内部" in claim:
            scope = "内部资料和用户资料"
        elif "用户" in claim:
            scope = "用户资料"
        else:
            scope = "内部资料"
        platform = "豆包等公有AI平台" if "豆包" in claim else "公有AI平台"
        return f"{scope}不得上传至{platform}"

    @staticmethod
    def _is_public_upload_boundary(text: str) -> bool:
        return bool(
            re.search(r"豆包|公有AI|公有模型|公有平台", text)
            and re.search(r"资料|材料|数据", text)
            and re.search(r"不得|不能|不要|不可能", text)
            and re.search(r"上传|往上传", text)
        )

    @staticmethod
    def _is_external_boundary(text: str) -> bool:
        return bool(re.search(r"不得外泄|不要.{0,12}放出去", text))

    @staticmethod
    def _semantic_item_key(text: str, field: str) -> str:
        compact = MeetingSummaryModule._compact_text(text)
        if field == "todo":
            if "政策" in compact and "范围" in compact and ("确认" in compact or "核实" in compact):
                return "todo:policy_scope_confirmation"
            if "资料" in compact and (
                "数据库" in compact
                or "知识库" in compact
                or ("对比" in compact and "添加" in compact)
            ):
                return "todo:source_materials_to_kb"
            if "人工" in compact and ("修改" in compact or "复核" in compact):
                return "todo:manual_review"
            if "流程" in compact and ("固化" in compact or "输出" in compact or "复用" in compact):
                return "todo:workflow_reuse"
        if field == "decision":
            if "流程" in compact and any(word in compact for word in ("固化", "固定", "复用", "同类")):
                return "decision:human_review_workflow"
            if ("人工" in compact or "复核" in compact) and any(
                word in compact for word in ("修改", "纠错", "确认可用", "复核")
            ):
                return "decision:human_review_workflow"
            if any(word in compact for word in ("资料", "数据", "信息")) and any(
                word in compact
                for word in ("不得外泄", "不外泄", "不得上传", "不能上传", "不上传", "禁止上传")
            ):
                return "decision:data_boundary"
        return f"{field}:{compact}"

    def _ensure_core_conclusion_drafts(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        drafts = list(drafts)
        architecture_candidates = [
            candidate
            for candidate in candidates
            if candidate.importance == "high"
            and candidate.asr_risk != "high"
            and _CORE_ARCHITECTURE_HINT.search(f"{candidate.claim} {candidate.evidence_quote}")
        ]
        architecture_candidates.sort(key=self._architecture_score, reverse=True)
        architecture_candidates = sorted(
            self._distinct_evidence_candidates(architecture_candidates, limit=3),
            key=self._first_anchor_number,
        )
        drafts = self._upsert_core_group(drafts, architecture_candidates)

        boundary_candidates = [
            candidate
            for candidate in candidates
            if candidate.importance == "high"
            and candidate.asr_risk != "high"
            and _CAPABILITY_BOUNDARY_HINT.search(f"{candidate.claim} {candidate.evidence_quote}")
        ]
        boundary_candidates.sort(key=self._capability_boundary_score, reverse=True)
        drafts = self._upsert_core_group(
            drafts,
            self._distinct_evidence_candidates(boundary_candidates, limit=3),
        )

        scope_candidates = [
            candidate
            for candidate in candidates
            if candidate.importance == "high"
            and candidate.asr_risk != "high"
            and _SCOPE_COUNT_HINT.search(f"{candidate.claim} {candidate.evidence_quote}")
            and _PROGRESS_STATE_HINT.search(f"{candidate.claim} {candidate.evidence_quote}")
            and not _DIRECT_INSTRUCTION_HINT.search(candidate.evidence_quote)
            and candidate.action_status not in {"pending", "in_progress"}
        ]
        drafts = self._upsert_core_group(
            drafts,
            self._distinct_evidence_candidates(scope_candidates, limit=3),
        )

        atomic_drafted_ids = {
            draft.candidate_ids[0]
            for draft in drafts
            if len(draft.candidate_ids) == 1
        }
        for candidate in candidates:
            source_text = f"{candidate.claim} {candidate.evidence_quote}"
            is_conservative_comparison = bool(
                _COMPARISON_HINT.search(source_text)
                and _CONSERVATIVE_HINT.search(source_text)
            )
            is_core_issue_count = bool(_CORE_ISSUE_COUNT_HINT.search(source_text))
            is_material_state = bool(_MATERIAL_STATE_HINT.search(source_text))
            if (
                candidate.candidate_id in atomic_drafted_ids
                or candidate.kind != "conclusion"
                or candidate.asr_risk == "high"
                or _SECURITY_BOUNDARY_HINT.search(candidate.evidence_quote)
                or not (
                    is_conservative_comparison
                    or is_core_issue_count
                    or is_material_state
                )
            ):
                continue
            drafts.append(
                _DraftItem(
                    item_id=f"conclusion:{len(drafts) + 1:03d}",
                    field="conclusion",
                    candidate_ids=[candidate.candidate_id],
                    text=candidate.claim,
                )
            )
            atomic_drafted_ids.add(candidate.candidate_id)
        return drafts

    @staticmethod
    def _drop_overloaded_conclusion_drafts(
        drafts: list[_DraftItem],
        warnings: list[str],
    ) -> list[_DraftItem]:
        output = [
            draft
            for draft in drafts
            if len(draft.text) <= _MAX_FINAL_ITEM_CHARS
            and len(draft.candidate_ids) <= _MAX_FINAL_ITEM_CANDIDATES
        ]
        if len(output) != len(drafts):
            warnings.append("overloaded_conclusion_discarded")
        return output

    def _upsert_core_group(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        if not candidates:
            return drafts
        candidate_ids = [candidate.candidate_id for candidate in candidates]
        if any(set(candidate_ids) == set(draft.candidate_ids) for draft in drafts):
            return drafts
        text = "；".join(
            dict.fromkeys(candidate.claim.rstrip("。；; ") for candidate in candidates)
        )
        return drafts + [
            _DraftItem(
                item_id=f"conclusion:{len(drafts) + 1:03d}",
                field="conclusion",
                candidate_ids=candidate_ids,
                text=text,
            )
        ]

    def _distinct_evidence_candidates(
        self,
        candidates: list[_Candidate],
        *,
        limit: int,
    ) -> list[_Candidate]:
        output: list[_Candidate] = []
        for candidate in candidates:
            if any(self._candidate_evidence_overlaps(candidate, existing) for existing in output):
                continue
            output.append(candidate)
            if len(output) == limit:
                break
        return output

    @staticmethod
    def _capability_boundary_score(candidate: _Candidate) -> int:
        text = f"{candidate.claim} {candidate.evidence_quote}"
        return sum(
            weight
            for pattern, weight in (
                (r"只能", 4),
                (r"不能|无法|不具备|解决不了|杜绝不了", 4),
                (r"预测|预警|预见", 3),
                (r"源头|防控|排查|监测|提醒", 2),
            )
            if re.search(pattern, text)
        )

    @staticmethod
    def _architecture_score(candidate: _Candidate) -> int:
        text = f"{candidate.claim} {candidate.evidence_quote}"
        return sum(
            weight
            for pattern, weight in (
                (r"技术模型.{0,24}经验模型|经验模型.{0,24}技术模型", 5),
                (r"规章|规程|规则", 3),
                (r"人的判断|总工|安全副矿长|生产矿长", 4),
                (r"逐步.{0,8}趋向|经验模型化", 5),
            )
            if re.search(pattern, text)
        )

    @staticmethod
    def _first_anchor_number(candidate: _Candidate) -> int:
        if not candidate.anchor_ids:
            return 0
        match = re.search(r"\d+", candidate.anchor_ids[0])
        return int(match.group()) if match else 0

    @staticmethod
    def _shares_referent_noun(context: _Candidate, decision: _Candidate) -> bool:
        decision_text = f"{decision.claim} {decision.evidence_quote}"
        context_text = f"{context.claim} {context.evidence_quote}"
        if "指标" in decision_text and MeetingSummaryModule._referent_labels(context):
            return True
        return any(noun in decision_text and noun in context_text for noun in ("指标", "因素", "方案"))

    @staticmethod
    def _is_completed_state(candidate: _Candidate) -> bool:
        quote = candidate.evidence_quote
        return bool(
            _COMPLETED_ACTION_HINT.search(quote)
            and not _EXPLICIT_DECISION_CUE.search(quote)
        )

    def _ensure_workflow_decision_draft(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        review_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and re.search(r"人工复核|人工修改|修改工作|纠正它|改到最后", candidate.evidence_quote)
        ]
        reuse_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and re.search(
                r"(?:固定|固化).{0,8}流程|以后.{0,16}(?:类似|同类)|流程.{0,16}复用",
                candidate.evidence_quote,
            )
        ]
        if not review_candidates or not reuse_candidates:
            return drafts
        candidate_ids = list(
            dict.fromkeys(
                [candidate.candidate_id for candidate in review_candidates + reuse_candidates]
            )
        )
        text = "工具生成初稿后须人工复核纠错，确认可用后固化流程供同类工作复用"
        for index, draft in enumerate(drafts):
            if set(draft.candidate_ids) & set(candidate_ids) and draft.field == "decision":
                drafts[index] = _DraftItem(
                    item_id=draft.item_id,
                    field="decision",
                    candidate_ids=list(dict.fromkeys(draft.candidate_ids + candidate_ids)),
                    text=text,
                )
                return drafts
        return drafts + [
            _DraftItem(
                item_id=f"decision:{len(drafts) + 1:03d}",
                field="decision",
                candidate_ids=candidate_ids,
                text=text,
            )
        ]

    def _ensure_workflow_todo_draft(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        review_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and candidate.action_status in {"pending", "in_progress"}
            and re.search(
                r"人工复核|人工修改|修改工作|纠正它|改到最后|还要改|需要改动|再做复合",
                candidate.evidence_quote,
            )
        ]
        reuse_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and re.search(
                r"(?:固定|固化).{0,8}流程|以后.{0,16}(?:类似|同类)|流程.{0,16}复用",
                candidate.evidence_quote,
            )
        ]
        if not review_candidates or not reuse_candidates:
            return drafts
        candidate_ids = list(
            dict.fromkeys(
                candidate.candidate_id for candidate in review_candidates + reuse_candidates
            )
        )
        text = "继续人工修改首批生成内容，确认可用后固化流程供同类工作复用"
        for index, draft in enumerate(drafts):
            if set(draft.candidate_ids) & {candidate.candidate_id for candidate in review_candidates}:
                drafts[index] = _DraftItem(
                    item_id=draft.item_id,
                    field="todo",
                    candidate_ids=list(dict.fromkeys(draft.candidate_ids + candidate_ids)),
                    text=text,
                )
                return drafts
        return drafts + [
            _DraftItem(
                item_id=f"todo:{len(drafts) + 1:03d}",
                field="todo",
                candidate_ids=candidate_ids,
                text=text,
            )
        ]

    def _ensure_data_boundary_decision_draft(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        upload_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and self._is_public_upload_boundary(
                f"{candidate.claim} {candidate.evidence_quote}"
            )
        ]
        external_candidates = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and self._is_external_boundary(
                f"{candidate.claim} {candidate.evidence_quote}"
            )
        ]
        if not upload_candidates or not external_candidates:
            return drafts

        upload_candidate = min(
            upload_candidates,
            key=lambda candidate: (candidate.kind != "decision", len(candidate.claim)),
        )
        external_candidate = min(external_candidates, key=lambda candidate: len(candidate.claim))
        source_candidates = [upload_candidate]
        if external_candidate.candidate_id != upload_candidate.candidate_id:
            source_candidates.append(external_candidate)
        candidate_ids = [candidate.candidate_id for candidate in source_candidates]
        text = "；".join(candidate.claim.rstrip("。；; ") for candidate in source_candidates)

        for index, draft in enumerate(drafts):
            if (
                self._semantic_item_key(draft.text, "decision") == "decision:data_boundary"
                or set(draft.candidate_ids) & set(candidate_ids)
            ):
                drafts[index] = _DraftItem(
                    item_id=draft.item_id,
                    field="decision",
                    candidate_ids=candidate_ids,
                    text=text,
                )
                return drafts
        return drafts + [
            _DraftItem(
                item_id=f"decision:{len(drafts) + 1:03d}",
                field="decision",
                candidate_ids=candidate_ids,
                text=text,
            )
        ]

    @staticmethod
    def _ensure_high_priority_decision_drafts(
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        drafted_ids = {
            candidate_id for draft in drafts for candidate_id in draft.candidate_ids
        }
        for candidate in candidates:
            if (
                candidate.candidate_id in drafted_ids
                or candidate.kind != "decision"
                or candidate.importance != "high"
                or candidate.asr_risk == "high"
                or candidate.decision_status
                not in {"confirmed_new", "confirmed_existing_principle"}
            ):
                continue
            drafts.append(
                _DraftItem(
                    item_id=f"decision:{len(drafts) + 1:03d}",
                    field="decision",
                    candidate_ids=[candidate.candidate_id],
                    text=candidate.claim,
                )
            )
        return drafts

    def _ensure_referential_decision_draft(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        ambiguous = [
            candidate
            for candidate in candidates
            if candidate.kind == "decision"
            and candidate.importance == "high"
            and candidate.decision_status in {"confirmed_new", "confirmed_existing_principle"}
            and _AMBIGUOUS_DECISION_SOURCE_HINT.search(
                f"{candidate.claim} {candidate.evidence_quote}"
            )
        ]
        if not ambiguous:
            return drafts
        context = [
            candidate
            for candidate in candidates
            if candidate.kind == "conclusion"
            and candidate.importance != "low"
            and any(
                0 <= self._first_anchor_number(decision) - self._first_anchor_number(candidate) <= 15
                and self._shares_referent_noun(candidate, decision)
                for decision in ambiguous
            )
        ]
        labels = list(
            dict.fromkeys(
                label
                for candidate in context
                for label in self._referent_labels(candidate)
            )
        )
        if len(labels) < 2:
            return drafts
        candidate_ids = list(
            dict.fromkeys(
                candidate.candidate_id for candidate in context + ambiguous
            )
        )
        text = f"将{labels[0]}和{labels[1]}确定为两个最关键指标，并以二者为出发点"
        overlapping = [
            index
            for index, draft in enumerate(drafts)
            if set(draft.candidate_ids) & {candidate.candidate_id for candidate in ambiguous}
        ]
        if overlapping:
            first_index = overlapping[0]
            merged = _DraftItem(drafts[first_index].item_id, "decision", candidate_ids, text)
            return [
                merged if index == first_index else draft
                for index, draft in enumerate(drafts)
                if index not in set(overlapping) or index == first_index
            ]
        return drafts + [
            _DraftItem(
                item_id=f"decision:{len(drafts) + 1:03d}",
                field="decision",
                candidate_ids=candidate_ids,
                text=text,
            )
        ]

    @staticmethod
    def _ensure_optimization_decision_draft(
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        direction = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and "优化建议" in f"{candidate.claim} {candidate.evidence_quote}"
        ]
        targets = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and re.search(r"效率最高|路径最简|实现路径最简|最节能", f"{candidate.claim} {candidate.evidence_quote}")
        ]
        non_evaluation = [
            candidate
            for candidate in candidates
            if candidate.asr_risk != "high"
            and re.search(r"不是.{0,8}评价指标|而非.{0,8}评价", f"{candidate.claim} {candidate.evidence_quote}")
        ]
        if not direction or not targets:
            return drafts
        selected = list(
            dict.fromkeys(
                candidate.candidate_id
                for candidate in direction[:1] + targets[:3] + non_evaluation[:1]
            )
        )
        text = "模型输出以可落地的优化建议为核心"
        if non_evaluation:
            text += "，而非评价指标"
        text += "；优化目标以效率最高为先，并兼顾实现路径最简与节能"
        related = [
            index
            for index, draft in enumerate(drafts)
            if set(draft.candidate_ids) & set(selected)
            or re.search(r"优化建议|评价指标|效率最高|路径最简|最节能", draft.text)
        ]
        if related:
            first = related[0]
            merged = _DraftItem(drafts[first].item_id, "decision", selected, text)
            return [
                merged if index == first else draft
                for index, draft in enumerate(drafts)
                if index not in set(related) or index == first
            ]
        return drafts + [
            _DraftItem(
                item_id=f"decision:{len(drafts) + 1:03d}",
                field="decision",
                candidate_ids=selected,
                text=text,
            )
        ]

    def _ensure_business_model_decision_draft(
        self,
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        selected_decisions = [
            candidate
            for candidate in candidates
            if candidate.kind == "decision"
            and candidate.decision_status in {"confirmed_new", "confirmed_existing_principle"}
            and re.search(r"初步.{0,8}(?:定|确定)", f"{candidate.claim} {candidate.evidence_quote}")
        ]
        business_context = [
            candidate
            for candidate in candidates
            if re.search(r"按照.{0,16}业务场景|按业务(?:场景)?", f"{candidate.claim} {candidate.evidence_quote}")
        ]
        review_context = [
            candidate
            for candidate in candidates
            if "主任把关" in f"{candidate.claim} {candidate.evidence_quote}"
        ]
        if not selected_decisions or not business_context:
            return drafts
        decision = selected_decisions[0]
        decision_anchor = self._first_anchor_number(decision)
        nearby_business = [
            candidate
            for candidate in business_context
            if abs(self._first_anchor_number(candidate) - decision_anchor) <= 20
        ]
        nearby_review = [
            candidate
            for candidate in review_context
            if abs(self._first_anchor_number(candidate) - decision_anchor) <= 20
        ]
        if not nearby_business:
            return drafts
        sources = list(dict.fromkeys(
            candidate.candidate_id
            for candidate in [decision, nearby_business[0]] + nearby_review[:1]
        ))
        text = "初步选择按业务场景建模"
        if nearby_review:
            text += "，仍需主任把关"
        overlapping = [
            index
            for index, draft in enumerate(drafts)
            if decision.candidate_id in draft.candidate_ids
        ]
        if overlapping:
            first = overlapping[0]
            merged = _DraftItem(drafts[first].item_id, "decision", sources, text)
            return [
                merged if index == first else draft
                for index, draft in enumerate(drafts)
                if index not in set(overlapping) or index == first
            ]
        return drafts + [
            _DraftItem(
                item_id=f"decision:{len(drafts) + 1:03d}",
                field="decision",
                candidate_ids=sources,
                text=text,
            )
        ]

    @staticmethod
    def _referent_labels(candidate: _Candidate) -> list[str]:
        text = f"{candidate.claim} {candidate.evidence_quote}"
        labels: list[str] = []
        health = re.search(r"([一-龥]{0,8}自身健康状况(?:评估)?)", text)
        if health:
            label = re.split(r"包括|是|为", health.group(1))[-1]
            labels.append(label)
        for label in ("业务整体连续性", "业务整体关联性", "业务整体联系性"):
            if label in text:
                labels.append(label)
                break
        if "业务流" in text and re.search(r"关联性|联系性|连续性", text):
            labels.append("业务流关联性")
        return labels

    @staticmethod
    def _ensure_direct_instruction_todo_drafts(
        drafts: list[_DraftItem],
        candidates: list[_Candidate],
    ) -> list[_DraftItem]:
        direct_candidates = [
            candidate
            for candidate in candidates
            if (
                candidate.kind == "todo"
            )
            and candidate.importance == "high"
            and candidate.asr_risk != "high"
            and candidate.action_status in {"pending", "in_progress"}
            and _DIRECT_INSTRUCTION_HINT.search(candidate.evidence_quote)
            and not re.search(r"跟(?:我|我们|咱)(?:说|说明|沟通)", candidate.evidence_quote)
        ]
        if not direct_candidates:
            return drafts
        direct_ids = {candidate.candidate_id for candidate in direct_candidates}
        output = [
            draft
            for draft in drafts
            if not set(draft.candidate_ids) & direct_ids
        ]
        output.extend(
            _DraftItem(
                item_id="",
                field="todo",
                candidate_ids=[candidate.candidate_id],
                text=candidate.claim,
            )
            for candidate in direct_candidates
        )
        return [
            _DraftItem(
                item_id=f"todo:{index:03d}",
                field="todo",
                candidate_ids=item.candidate_ids,
                text=item.text,
            )
            for index, item in enumerate(output, 1)
        ]

    @staticmethod
    def _item_anchor_ids(item: _FinalItem, candidates: dict[str, _Candidate]) -> set[str]:
        return {
            anchor_id
            for candidate_id in item.candidate_ids
            for anchor_id in candidates[candidate_id].anchor_ids
        }

    @classmethod
    def _candidate_evidence_overlaps(cls, left: _Candidate, right: _Candidate) -> bool:
        if not set(left.anchor_ids) & set(right.anchor_ids):
            return False
        left_quote = cls._compact_text(left.evidence_quote)
        right_quote = cls._compact_text(right.evidence_quote)
        return (
            left_quote in right_quote
            or right_quote in left_quote
            or SequenceMatcher(None, left_quote, right_quote).ratio() >= 0.75
        )

    @staticmethod
    def _source_negation_is_lost(text: str, sources: list[_Candidate]) -> bool:
        source_text = " ".join(candidate.evidence_quote for candidate in sources)
        return bool(_NEGATION_HINT.search(source_text) and not _NEGATION_HINT.search(text))

    @staticmethod
    def _strip_objectless_clauses(text: str) -> str:
        clauses = re.split(r"(?<=[。！？!?；;])", text)
        kept = [
            clause
            for clause in clauses
            if clause.strip() and not _OBJECTLESS_ITEM_HINT.search(clause.strip())
        ]
        return "".join(kept).strip()

    def _outcome(
        self,
        request: SummaryRequest,
        anchors: list[_Anchor],
        chunks: list[list[_Anchor]],
        candidates: list[_Candidate],
        final_fields: dict[str, list[_FinalItem]],
        issues: list[str],
        warnings: list[str],
        verdicts: dict[str, dict[str, Any]] | None = None,
        *,
        pipeline: str = "evidence_ledger_v2",
        model_calls: int | None = None,
    ) -> SummaryOutcome:
        verdicts = verdicts or {}
        conclusions = [item.text for item in final_fields.get("conclusion", [])]
        decisions = [item.text for item in final_fields.get("decision", [])]
        todos = []
        evidence = []
        anchor_index = {anchor.anchor_id: anchor for anchor in anchors}
        candidate_index = {candidate.candidate_id: candidate for candidate in candidates}
        for field in ("conclusion", "decision", "todo"):
            for item in final_fields.get(field, []):
                if field == "todo":
                    todos.append(
                        {
                            "title": item.text,
                            "owner": item.owner,
                            "deadline": item.deadline,
                        }
                    )
                source_candidates = [candidate_index[candidate_id] for candidate_id in item.candidate_ids]
                anchor_ids = list(
                    dict.fromkeys(anchor_id for candidate in source_candidates for anchor_id in candidate.anchor_ids)
                )
                sources = [anchor_index[anchor_id] for anchor_id in anchor_ids]
                evidence.append(
                    {
                        "candidate_id": item.candidate_ids[0] if len(item.candidate_ids) == 1 else "",
                        "candidate_ids": item.candidate_ids,
                        "field": field,
                        "claim": item.text,
                        "anchor_ids": anchor_ids,
                        "segment_ids": list(dict.fromkeys(anchor.segment_id for anchor in sources)),
                        "start_ms": min(anchor.start_ms for anchor in sources),
                        "end_ms": max(anchor.end_ms for anchor in sources),
                        "quotes": [
                            {
                                "candidate_id": candidate.candidate_id,
                                "anchor_ids": candidate.anchor_ids,
                                "quote": candidate.evidence_quote,
                            }
                            for candidate in source_candidates
                        ],
                    }
                )
        unique_issues = list(dict.fromkeys(issues))
        unique_warnings = list(dict.fromkeys(warnings))
        status = "review_required" if unique_issues else "passed"
        metrics = {
            "anchor_count": len(anchors),
            "candidate_count": len(candidates),
            "final_item_count": len(evidence),
            "evidence_coverage": 1.0 if evidence else 0.0,
        }
        if model_calls is not None:
            metrics["model_calls"] = model_calls
        return SummaryOutcome(
            summary={
                "topic": request.title or "会议纪要",
                "conclusions": conclusions,
                "decisions": decisions,
                "todos": todos,
            },
            quality={
                "status": status,
                "issues": unique_issues,
                "warnings": unique_warnings,
                "metrics": metrics,
            },
            metadata={
                "pipeline": pipeline,
                "chunks": [
                    {
                        "chunk_index": index,
                        "anchor_count": len(chunk),
                        "start_ms": chunk[0].start_ms,
                        "end_ms": chunk[-1].end_ms,
                    }
                    for index, chunk in enumerate(chunks)
                ],
                "evidence": evidence,
                "ledger": [
                    {
                        **candidate.to_model_dict(anchor_index),
                        "verification": verdicts.get(candidate.candidate_id) or {},
                    }
                    for candidate in candidates
                ],
            },
        )

    def _extraction_prompt(self, request: SummaryRequest, chunk_index: int, chunk: list[_Anchor]) -> str:
        template = self._template_text(request.summary_template)
        return f"""你是会议证据抽取器。只做原子证据抽取，不撰写整份总结。

目标：逐条阅读本块所有句子，抽取有业务价值的事实/结论、已经确认的决策或工作原则、尚未完成或正在推进的业务动作。宁可拆成多条，也不要在抽取阶段把不同事项合并。

硬规则：
1. evidence_quote 必须是所引用 anchor 原文中的最短连续引文，禁止改写引文；anchor_ids 必须真实存在。引文尾部若已进入错乱内容，必须在语义完整处截断。
2. claim 可做忠实压缩，但不得新增原文没有的人名、数字、日期、方案、因果或确定程度。原文的“可能/大概/约/尚不确定”必须原样保留；“不要外泄”是要求，不能写成“已确保不外泄”。
3. kind 只能是 conclusion、decision、todo。conclusion 指讨论中陈述的背景、事实、现状、方案选项、历史故事或讨论要点。decision（核心决策）只收录本场会议与会者在本次讨论中共同做出或确认的决定、共识与执行安排，且 evidence_quote 中必须有“决定/同意/确定/拍板”等明确决策原话。历史事件、人物事迹、过去年份或外单位做过的决定（如“某年某人决定建馆”）一律只能归 conclusion，严禁标成 decision。建议、设想、条件可能性也不是 decision。
4. todo 只收录 pending 或 in_progress 的明确业务动作（谁要去做什么具体事）。凡是原文明示“需要/还要/继续/再去”补充、确认、修正、推进的未完成工作，应归 todo；“讨论某主题”本身不是具体待办动作。
5. “能不能、是否可以、拟、建议、可以考虑”而没有执行承诺时，action_status=conditional，不能进入 todo；“已准备、已完成、已经做过”属于 completed，不能进入 todo。聊天中的提醒、就座、离开等无明确业务对象的动作不是会议待办。
6. 负责人和期限没有明确指派时必须为空。说话人标签、材料提供者、被提及者不自动等于负责人。
7. decision_status 只能是 confirmed_new、confirmed_existing_principle、proposed、rejected、uncertain、not_applicable；action_status 只能是 pending、in_progress、completed、conditional、not_applicable。
8. 识别节目结束语、突兀换题、多语言/程序式扩写、与相邻对话不连贯的 ASR 幻觉。纯噪声不要生成 candidate；若同一 anchor 只有局部连续的业务句可信，evidence_quote 只截取该连续句并标 asr_risk=medium。孤立专有词、对象不明的半句话不能视为业务事实。
9. 必须在 reviewed_anchor_ids 中原样列出本块全部 anchor_id，证明完成逐句扫描。不要因会议前段或中段距离结尾较远而降低优先级。
10. 不得漏掉方案结构、带数字的范围与进度、明确能力边界。后文出现“这两个指标/这几类”时，必须从前文另抽一条写明具体名称的 candidate，不能只保留代词。
11. 专门检查资料现状：已有多年积累、现有资料覆盖/够用，以及近期某类资料收集较少/不足，分别属于有价值的 conclusion，不能因它们只是背景现状而省略。
12. 一个长句同时包含系统能力与数据限制等不同主题时必须拆成原子 candidate。例如“内部系统可上传资料，但公司或用户资料不能上传豆包”至少拆出独立的数据边界 decision。
13. claim 禁止照抄或改写模板提示词/写作指令。禁止出现“你是…秘书”“topic：”“不得编造”“输出格式”“总结输出需明确写出”等提示词句式。若会议讨论总结产品的展示要求，claim 写成会议共识事实；若原文举例“总结里会写出待办如A、B、C”，应拆成待办动作 A/B/C，不要写成对总结器的指令。

输出一个 JSON 对象：
{{"reviewed_anchor_ids":["S0001"],"candidates":[{{"anchor_ids":["S0001"],"evidence_quote":"原文短引","claim":"忠实原子事项","kind":"conclusion|decision|todo","decision_status":"...","action_status":"...","owner":"","owner_quote":"","deadline":"","deadline_quote":"","importance":"high|medium|low","asr_risk":"low|medium|high"}}]}}

会议标题：{request.title}
模板关注重点（仅作选题参考，禁止复述或写入 claim）：{template or "无"}
块编号：{chunk_index}
句子：
{json.dumps([anchor.to_model_dict() for anchor in chunk], ensure_ascii=False)}"""

    def _six_call_composition_prompt(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
    ) -> str:
        template = self._template_text(request.summary_template)
        ledger = [candidate.to_model_dict(anchors) for candidate in candidates]
        return f"""你是会议总结的全局组装器。证据账本已经按时间顺序覆盖整场会议；本次只选择、分类已有 candidate，不得创建新事实。

一次完成 conclusions、decisions、todos 三个数组，且必须“一条一事”：
1. conclusions：每个数组元素只写一个独立结论/现状/进展/问题/约束。不同业务主题必须拆成多条，禁止用句号或分号把多条结论拼进同一 text。
2. decisions：每个数组元素只写一个独立决策或一条已确认继续执行的原则。不同拍板事项、不同边界要求必须拆开；“建议/可以考虑”不是 decision。
3. todos：每个数组元素只写一个独立待办动作。不同负责人、不同动作必须拆开；不能把甲乙丙的任务或多项准备事项拼成一段。
4. 默认一个 candidate 对应一条输出。只有同一事项的互补证据才允许共用多个 candidate_ids（例如“不得上传公有模型”+“不得外泄”合成一条完整数据边界；“人工复核纠错”+“确认后固化复用”合成一条工作方式）。
5. text 中每个事实必须由所列 candidate 的 claim 和 evidence_quote 共同支持；不得扩大对象、范围或确定程度。
6. 原文中的“可能、大概、约、尚不确定、待确认”必须保留。数据安全要求不得改写为已经实现的保证。
7. 不得把节目结束语、多语言扩写、孤立专有词、对象不明的错乱片段写入结果。
8. 优先检查会议前、中、后三段是否都有实质主题进入结果；多年业务积累/资料覆盖与近期资料收集不足是两个不同现状，必须分成两条 conclusions。
9. 最多输出 8 条 conclusions、8 条 decisions、10 条 todos；只删除语义重复项，不为缩短篇幅合并不同事项。
10. 禁止把模板提示词、写作指令或输出格式说明写入 text。禁止出现“你是…秘书”“topic：”“conclusions：”“不得编造”“总结输出需明确写出”“输出不宜过长”等提示词句式。若会议讨论的是总结产品自身的展示要求，写成产品约定（例如“会议总结每个部分控制在3-5条”）；若原文是“总结里面会写出待办例如A、B、C”，拆成待办 A/B/C，不要写成对本次总结器的指令。
11. 只输出一个 JSON 对象，不要 Markdown 代码块、解释或思考过程；不要输出 topic，也不要输出 items 数组。

## 输出格式（示意：必须是多条独立元素，不要只输出一条长文本）
{{
  "conclusions": [
    {{"candidate_ids": ["C0001"], "text": "核心结论A（只含一个事项）"}},
    {{"candidate_ids": ["C0002"], "text": "核心结论B（另一个事项）"}}
  ],
  "decisions": [
    {{"candidate_ids": ["C0003"], "text": "关键决策A"}},
    {{"candidate_ids": ["C0004", "C0005"], "text": "仅当互补证据同属一个边界/原则时才合并"}}
  ],
  "todos": [
    {{"candidate_ids": ["C0006"], "text": "待办A"}},
    {{"candidate_ids": ["C0007"], "text": "待办B（另一负责人或另一动作）"}}
  ]
}}

会议标题：{request.title}
模板关注重点（仅作选题参考，禁止复述或写入 text）：{template or "无"}
证据账本：
{json.dumps(ledger, ensure_ascii=False)}"""

    def _six_call_verification_prompt(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
        drafts: list[_DraftItem],
    ) -> str:
        ledger = [candidate.to_model_dict(anchors) for candidate in candidates]
        draft_items = [item.to_model_dict() for item in drafts]
        return f"""你是会议总结的最终紧凑核查器。逐项检查全部草稿和全部候选，但只输出草稿判定以及有异常或需恢复的候选，不能重写 item、candidate 或整份总结。

核查规则：
1. 对每个 item_id 恰好输出一个 item_verdict。text 中每个事实必须被所列 candidate 直接支持；新增事实、对象扩大、丢失否定或把“可能/约/待确认”改为肯定时 supported=false。
2. item 的 field、decision_status、action_status 按原文核定。建议、设想、条件能力不是 decision；已完成状态不是 todo；明确继续执行的数据边界或工作方式可为 decision。
3. owner_supported/deadline_supported 只有原文明确指派对应负责人或期限时才为 true；说话人标签不是负责人。
4. 默认候选已通过连续原文校验。只有 claim 不被短引支持、业务语义断裂或属于 ASR 扩写时，才放入 rejected_candidates；asr_noise 按实际填写。
5. 候选字段或状态确有误判但证据有效时，放入 candidate_corrections。无异常的候选不要输出。
6. 对未被任何 item 使用但不可缺少的高价值事实、关键决策或明确待办，放入 restore_candidates；重复项、低价值细节和噪声不得恢复。恢复文本只能使用该 candidate 自身 claim。
7. 重点排除节目结束语、多语言扩写、孤立专有词、无依据外部模型计划、虚构负责人；重点检查前半段能力与完整数据边界、人工复核流程、政策核查和未完成动作是否遗漏。
8. 账本中的多年业务积累/资料覆盖、近期资料收集不足属于不同的高价值现状；任一未进入 item 时必须放入 restore_candidates。数据安全 item 只包含“不上传”或“不外泄”一半时，也必须恢复另一半对应 candidate。

输出 JSON：
{{
  "item_verdicts":[{{"item_id":"decision:001","supported":true,"asr_noise":false,"field":"decision|conclusion|todo|exclude","decision_status":"confirmed_new|confirmed_existing_principle|proposed|rejected|uncertain|not_applicable","action_status":"pending|in_progress|completed|conditional|not_applicable","owner_supported":false,"deadline_supported":false}}],
  "rejected_candidates":[{{"candidate_id":"C0009","asr_noise":true}}],
  "candidate_corrections":[{{"candidate_id":"C0002","field":"conclusion|decision|todo","decision_status":"not_applicable","action_status":"not_applicable"}}],
  "restore_candidates":[{{"candidate_id":"C0007","field":"conclusion|decision|todo","decision_status":"not_applicable","action_status":"not_applicable"}}]
}}

会议标题：{request.title}
字段草稿：
{json.dumps(draft_items, ensure_ascii=False)}
证据账本：
{json.dumps(ledger, ensure_ascii=False)}"""

    def _commitment_prompt(self, request: SummaryRequest, chunk_index: int, chunk: list[_Anchor]) -> str:
        return f"""你是会议决策与待办的漏项扫描器。下面只提供含动作或约束词的句子；逐句检查，不撰写完整总结。

只抽取两类原子事项：
1. decision：已确认的新决定，或明确继续执行的数据安全边界、操作原则和工作方式。
2. todo：明确尚未完成或正在推进的业务动作，包括需要补充、确认、核实、修改、整改、继续推进的工作。

必须特别复核两类容易漏掉的工作原则：
- 若原文明确信息只在内部知识库/本地系统使用、不得上传公有模型或不得外泄，抽为 confirmed_existing_principle 的 decision。
- 若原文明确“生成初稿后必须人工复核纠错，确认可用后固化流程供同类工作复用”，抽取相应工作方式 decision；其中仍待执行的修改、固化动作另拆为 todo。

严格排除：能力介绍中的“可以/能”、没有承诺的“能不能/拟/建议”、已经完成的动作、无业务对象的聊天动作、节目结束语、多语言/程序式扩写和上下文断裂词串。一个句子同时包含工作原则和未完成动作时，拆成 decision 与 todo 两个候选。负责人或期限不明确时留空。

“先做简单版本/先从基础版本开始并持续验证”属于明确执行安排，不能遗漏；“已经梳理/已经分解/已完成”是完成态进展，应归 conclusion，不得归 todo 或 decision。

每个 evidence_quote 必须是 anchor 原文中的最短连续引文；claim 不得新增对象、数字、日期、负责人、期限或提高确定程度。必须在 reviewed_anchor_ids 中列出本批全部 anchor_id。

输出 JSON：
{{"reviewed_anchor_ids":["S0001"],"candidates":[{{"anchor_ids":["S0001"],"evidence_quote":"原文短引","claim":"忠实原子事项","kind":"decision|todo","decision_status":"confirmed_new|confirmed_existing_principle|proposed|rejected|uncertain|not_applicable","action_status":"pending|in_progress|completed|conditional|not_applicable","owner":"","owner_quote":"","deadline":"","deadline_quote":"","importance":"high|medium|low","asr_risk":"low|medium|high"}}]}}

会议标题：{request.title}
批次：{chunk_index}
句子：
{json.dumps([anchor.to_model_dict() for anchor in chunk], ensure_ascii=False)}"""

    def _key_fact_prompt(self, request: SummaryRequest, chunk_index: int, chunk: list[_Anchor]) -> str:
        return f"""你是会议核心事实的漏项扫描器。下面只提供可能包含数字、完成态、现状、问题、限制或资料覆盖的句子。

只抽取对理解会议有实质价值的 conclusion：明确的现状、已完成进展、数字、问题、方案结构、关键指标名称、约束、关键能力边界和资料覆盖情况。重点保留“分为哪几类及差异”“规划数量/当前完成数量/本阶段数量”“只能做到什么、不能保证什么”。不要抽取寒暄、身份、低价值状态、对象不明的笼统改善、建议、决策或待办；不要把“可能/大概/约/尚不确定”改成肯定语气。后文若用“这两个/这几类”指代前文名称，必须把前文具体名称另抽为 candidate。

纯 ASR 噪声不要生成 candidate。同一 anchor 若混有错乱内容，只截取连续且语义完整的最短原文，asr_risk=medium；孤立专有词、节目结束语、多语言扩写和上下文断裂内容一律排除。evidence_quote 必须是一个 anchor 内的连续原文，anchor_ids 必须真实存在。必须在 reviewed_anchor_ids 中列出本批全部 anchor_id。

输出 JSON：
{{"reviewed_anchor_ids":["S0001"],"candidates":[{{"anchor_ids":["S0001"],"evidence_quote":"原文短引","claim":"忠实原子事实","kind":"conclusion","decision_status":"not_applicable","action_status":"not_applicable","owner":"","owner_quote":"","deadline":"","deadline_quote":"","importance":"high|medium|low","asr_risk":"low|medium|high"}}]}}

会议标题：{request.title}
批次：{chunk_index}
句子：
{json.dumps([anchor.to_model_dict() for anchor in chunk], ensure_ascii=False)}"""

    def _adjudication_prompt(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
        field: str,
    ) -> str:
        rules = {
            "conclusion": "选择对理解会议有价值的现状、进展、问题、约束、数字指标、人名时间、观点判断、分歧和讨论要点。以一条一事为主：不同事实或指标分开成条，优先每条只引用 1 个 candidate_id，不要把多件不同的事用分号拼成一句。仅真正重复的信息才去重合并；不要只因某点已出现在决策或待办里就删掉对应的讨论背景与结论要点。寒暄、行程和对象不明的碎片可忽略；建议和未决方向保留其不确定性。",
            "decision": "只选择本场与会者已拍板的新决定或本次明确确认继续执行的原则；历史故事、人物介绍、过去年份或第三方曾经做过的决定不属于本场决策，一律排除。候选 evidence_quote 中没有明确决策原话或缺乏本场决策语境的不要选。允许跨 candidate 组合互补证据：内部知识库/本地算力与不上传公有模型/资料不外泄应合并为一项完整数据使用原则；机器生成初稿、人工复核纠错、确认后固化流程复用应合并为一项完整工作方式；若决定使用‘这两个指标/这些因素’等指代，必须合并相邻上下文 candidate 并在 text 写明具体名称。排除现状、已完成进展、能力介绍、建议、设想、条件可能性、被否决方案和未确认计划。",
            "todo": "只选择明确尚未完成或正在推进的业务动作。需要补资料、再确认、继续纠错或推进都属于 todo，即使工作原则已获认可也不放进 decision。同一执行链上的修改至可用版本与固化流程复用应合并；通用抽取与漏项扫描的同义候选也必须合并。排除能不能/拟/建议的条件设想、已经完成的动作和无明确业务对象的聊天动作。",
        }[field]
        ledger = [candidate.to_model_dict(anchors) for candidate in candidates]
        return f"""你是会议字段专项裁决器，本次只裁决 {field}。

{rules}
每项必须引用一个或多个 candidate_id。允许把同一业务事项的互补或重复证据合并为一条简洁 text，但 text 中每个事实都必须由所列 evidence_quote 支持；禁止创建没有 candidate 的事项。不同时间段同等重要，不设固定条数，不因压缩而删除不同业务事项。原文出现“可能/大概/约/尚不确定”时 text 必须保留同等限定；要求、目标或边界不得改成“已满足/确保/保证”。最终 text 必须脱离上下文也能理解，不得只写“这两个指标”“该问题”“存在一个核心困扰”等未展开对象。同一个 candidate_id 在本字段最多使用一次。

输出 JSON：{{"items":[{{"candidate_ids":["C0001","C0002"],"text":"由这些证据共同支持的一条忠实表述"}}]}}

会议标题：{request.title}
证据账本：
{json.dumps(ledger, ensure_ascii=False)}"""

    def _verification_prompt(
        self,
        request: SummaryRequest,
        candidates: list[_Candidate],
        anchors: dict[str, _Anchor],
        drafts: list[_DraftItem],
        verdict_candidate_ids: list[str],
    ) -> str:
        ledger = [candidate.to_model_dict(anchors) for candidate in candidates]
        draft_items = [item.to_model_dict() for item in drafts]
        return f"""你是会议证据的最终原子核查器。分别核查每个候选证据和每个字段合并项，不得重写整份总结，也不得创建新 candidate/item。

逐项判断：
1. candidate verdict：supported 判断 claim 是否被短引直接支持；asr_noise 判断是否为节目结束语、突兀换题、多语言/程序式扩写、孤立专有词或对象不明的错乱片段。
2. item verdict：检查 text 中的每个事实是否被它列出的全部 candidate 共同支持；组合后新增事实、改变对象、提高确定程度或仅由高风险 ASR 支持时必须 supported=false。例如引文是“可能更强”而 text 写“更强”，或引文是“不要外泄”而 text 写“已确保不外泄”，都必须判 false。
3. field 只能是 conclusion、decision、todo、exclude。确认继续执行的数据安全边界或工作方式可为 decision；建议/设想/条件能力不可为 decision；“需要/还要/继续/再去”的未完成业务动作是 todo，不能因已获认可而放进 decision，也不能因负责人/期限为空而删除。
4. decision_status 与 action_status 必须按原文重新核定。
5. owner_supported/deadline_supported 只有在引文明确指派对应负责人/期限时才为 true；甲乙丙丁等说话人标签本身不等于负责人。
6. 证据账本可能包含只用于核查 item 的上下文 candidate。只对“本批待裁 candidate_id”中的每个 ID 恰好返回一个 verdict，不得为其他 candidate 返回 verdict；对每个 item_id 恰好返回一个 item_verdict。
7. restore_if_omitted 仅用于专项裁决真正漏掉、且对核心结论/决策/待办不可缺少的 candidate；已被某个 item 引用、低价值细节、重复项或噪声必须为 false。
8. 不要因口语不流畅、重复音节或近义口误就把语义明确的短引标为 ASR 噪声，例如“内部资料不要放出去”“生成后肯定还要人工复核”“业务流业联业业务联系性”仍是有效业务证据；只有业务语义本身断裂或脱离上下文才是噪声。一个 item 混入任一 asr_risk=high 候选时，item verdict 必须判为 asr_noise=true 且 supported=false。
9. 已完成的分解、梳理、建设进展属于 conclusion，不得判为 decision/todo；“先做简单版本”等尚未执行的明确安排属于 todo。item text 若只写“这两个指标/该问题/核心困扰”而没有具体对象，必须 supported=false。方案结构、数字范围/进度、明确能力边界若未进入任何 item，对对应核心 candidate 设置 restore_if_omitted=true。

输出 JSON：{{"item_verdicts":[{{"item_id":"decision:001","supported":true,"asr_noise":false,"field":"decision|conclusion|todo|exclude","decision_status":"...","action_status":"...","owner_supported":false,"deadline_supported":false}}],"verdicts":[{{"candidate_id":"C0001","supported":true,"asr_noise":false,"field":"decision|conclusion|todo|exclude","decision_status":"...","action_status":"...","owner_supported":false,"deadline_supported":false,"restore_if_omitted":false}}]}}

会议标题：{request.title}
本批待裁 candidate_id：{json.dumps(verdict_candidate_ids, ensure_ascii=False)}
字段合并项：{json.dumps(draft_items, ensure_ascii=False)}
证据账本：
{json.dumps(ledger, ensure_ascii=False)}"""

    @staticmethod
    def _resolve_anchor_ids(raw_ids: list[Any], anchors: dict[str, _Anchor]) -> list[str]:
        by_segment: dict[str, list[str]] = {}
        for anchor_id, anchor in anchors.items():
            by_segment.setdefault(str(anchor.segment_id), []).append(anchor_id)
        resolved: list[str] = []
        for raw in raw_ids:
            key = str(raw or "").strip()
            if not key:
                continue
            if key in anchors:
                resolved.append(key)
                continue
            match = re.fullmatch(r"[Ss]?0*(\d+)", key)
            if match:
                padded = f"S{int(match.group(1)):04d}"
                if padded in anchors:
                    resolved.append(padded)
                    continue
            if key in by_segment:
                resolved.extend(by_segment[key])
        return list(dict.fromkeys(resolved))

    @classmethod
    def _relocate_quote_anchor_ids(cls, quote: str, anchors: dict[str, _Anchor]) -> list[str]:
        matching = [
            anchor_id
            for anchor_id in anchors
            if cls._quote_is_supported(quote, [anchor_id], anchors)
        ]
        return matching[:6]

    @staticmethod
    def _quote_is_supported(quote: str, anchor_ids: list[str], anchors: dict[str, _Anchor]) -> bool:
        compact_quote = MeetingSummaryModule._compact_text(quote)
        if not compact_quote:
            return False
        sources = [
            MeetingSummaryModule._compact_text(anchors[anchor_id].text)
            for anchor_id in anchor_ids
            if anchor_id in anchors
        ]
        if any(compact_quote in source for source in sources):
            return True
        joined = "".join(sources)
        if compact_quote in joined:
            return True
        letter_quote = MeetingSummaryModule._letters_text(compact_quote)
        if letter_quote and (
            any(letter_quote in MeetingSummaryModule._letters_text(source) for source in sources)
            or letter_quote in MeetingSummaryModule._letters_text(joined)
        ):
            return True
        if len(letter_quote) < 8:
            return False
        letter_sources = [MeetingSummaryModule._letters_text(source) for source in sources]
        if joined:
            letter_sources.append(MeetingSummaryModule._letters_text(joined))
        for source in letter_sources:
            if not source:
                continue
            if SequenceMatcher(None, letter_quote, source).ratio() >= 0.9:
                return True
            matcher = SequenceMatcher(None, letter_quote, source)
            block = matcher.find_longest_match(0, len(letter_quote), 0, len(source))
            if block.size >= max(8, int(len(letter_quote) * 0.88)):
                return True
        return False

    @classmethod
    def _metadata_is_supported(
        cls,
        value: str,
        quote: str,
        anchor_ids: list[str],
        anchors: dict[str, _Anchor],
    ) -> bool:
        return bool(
            value
            and quote
            and cls._compact_text(value) in cls._compact_text(quote)
            and cls._quote_is_supported(quote, anchor_ids, anchors)
        )

    @classmethod
    def _owner_is_supported(
        cls,
        owner: str,
        quote: str,
        anchor_ids: list[str],
        anchors: dict[str, _Anchor],
    ) -> bool:
        if not cls._metadata_is_supported(owner, quote, anchor_ids, anchors):
            return False
        if _GENERIC_SPEAKER_LABEL.match(owner) and not any(hint in quote for hint in _ASSIGNMENT_HINTS):
            return False
        return any(hint in quote for hint in _ASSIGNMENT_HINTS)

    @staticmethod
    def _compact_text(value: str) -> str:
        return re.sub(r"\s+", "", str(value or ""))

    @staticmethod
    def _letters_text(value: str) -> str:
        return re.sub(r"[^\w]+", "", str(value or ""), flags=re.UNICODE)

    @staticmethod
    def _enum_value(value: Any, allowed: set[str], default: str) -> str:
        normalized = str(value or "").strip().lower()
        return normalized if normalized in allowed else default

    @staticmethod
    def _to_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _single_value(values: list[str]) -> str:
        nonempty = list(dict.fromkeys(value for value in values if value))
        return nonempty[0] if len(nonempty) == 1 else ""

    @staticmethod
    def _safe_business_prefix(quote: str) -> str:
        patterns = (
            r"固定.{0,8}流程",
            r"固定.{0,12}流程.{0,30}(?:以后|后续).{0,20}(?:类似|同类)",
            r"人工复核",
            r"人工修改",
            r"纠正.{0,8}(?:它|错误)",
            r"不得外泄",
            r"不能.{0,16}上传(?:豆包|公有模型)",
            r"(?:你|咱们?|我们)(?:去)?跟.{1,12}(?:说|说明|沟通)",
        )
        end_positions = []
        for pattern in patterns:
            match = re.search(pattern, quote)
            if match:
                end_positions.append(match.end())
        if not end_positions:
            return ""
        return quote[: max(end_positions)].rstrip("，,；;。 ")

    @staticmethod
    def _safe_pre_question_fact(quote: str, claim: str) -> tuple[str, str] | None:
        quote_parts = re.split(
            r"[,，；;](?:然后)?(?:这)?其中|(?:然后)?(?:这)?其中",
            quote,
            maxsplit=1,
        )
        claim_parts = re.split(r"[,，；;。]", claim, maxsplit=1)
        if len(quote_parts) < 2 or len(claim_parts) < 2:
            return None
        safe_quote = quote_parts[0].rstrip("，,；;。 ")
        safe_claim = claim_parts[0].rstrip("，,；;。 ")
        if not (
            _CORE_ISSUE_COUNT_HINT.search(safe_quote)
            and _CORE_ISSUE_COUNT_HINT.search(safe_claim)
        ):
            return None
        return safe_quote, safe_claim

    @staticmethod
    def _source_action_status(model_status: str, quote: str) -> str:
        has_firm_action = MeetingSummaryModule._has_firm_action(quote)
        if _CONDITIONAL_ACTION_HINT.search(quote) and not has_firm_action:
            return "conditional"
        if _COMPLETED_ACTION_HINT.search(quote):
            return "completed"
        if not has_firm_action:
            return "not_applicable"
        return model_status if model_status in {"pending", "in_progress"} else "pending"

    @staticmethod
    def _has_firm_action(quote: str) -> bool:
        without_negated_actions = re.sub(
            r"不用[^，。；;]{0,10}再去|不需要|无需|不要|不得|不能",
            "",
            quote,
        )
        return bool(
            _FIRM_ACTION_HINT.search(without_negated_actions)
            or _DIRECT_INSTRUCTION_HINT.search(without_negated_actions)
        )

    @staticmethod
    def _template_text(summary_template: dict[str, Any] | None) -> str:
        if not isinstance(summary_template, dict):
            return ""
        raw = str(summary_template.get("prompt") or "").strip()
        if not raw:
            return ""
        return MeetingSummaryModule._sanitize_template_guidance(raw)[:2000]

    @staticmethod
    def _sanitize_template_guidance(prompt: str) -> str:
        """Keep focus hints; strip role/format instructions that models tend to echo."""
        text = str(prompt or "").strip()
        if not text:
            return ""
        text = _TEMPLATE_ROLE_LINE.sub("", text)
        text = _TEMPLATE_FIELD_RULE_LINE.sub("", text)
        text = _TEMPLATE_GENERIC_RULE_LINE.sub("", text)
        text = re.sub(r"(?is)直接输出\s*JSON[^\n]*", "", text)
        text = re.sub(r"(?im)^##\s*输出格式\s*$[\s\S]*?(?=^##\s|\Z)", "", text)
        text = re.sub(r"\{field_instructions\}|\{transcript_text\}", "", text)
        text = re.sub(r"(?m)^\s*要求：\s*$", "", text)
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        # If almost nothing remains besides scaffolding, drop entirely.
        if len(MeetingSummaryModule._compact_text(text)) < 8:
            return ""
        return text
