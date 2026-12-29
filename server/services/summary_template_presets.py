"""Preset meeting summary templates."""
from __future__ import annotations

import logging

from models.summary_template import SummaryTemplate

LOGGER = logging.getLogger(__name__)


STANDARD_MEETING_PROMPT = """你是企业会议秘书。请基于会议逐字稿生成客观、简洁、可执行的会议总结，重点参考“会议概览、关键结论、决策、待办”的结构。

要求：
1. topic：用一句话概括会议主题和会议结果，控制在 40 字以内。
2. conclusions：提炼 3-6 条关键结论，覆盖背景、讨论重点、风险/争议、当前进展；保留重要数字、人名、时间节点，不要写成发言流水账。
3. decisions：只记录已经明确达成的决议、共识或取舍；未确认事项不要写成决策。
4. todos：提取可执行待办，每条必须是具体动作；能识别负责人和截止时间就填写，无法识别则留空字符串。
5. 自动忽略寒暄、重复表达、口癖和无信息量内容；不得编造逐字稿中没有的信息。"""


PROJECT_CUSTOMER_PROMPT = """你是项目推进和客户拜访场景的会议纪要助手。请从会议逐字稿中提取能推动后续交付、销售跟进或客户成功动作的信息。

要求：
1. topic：概括客户/项目名称、会议目的和当前结论。
2. conclusions：优先提炼客户诉求、业务背景、问题痛点、方案要点、风险阻塞、里程碑进展；重要数字、版本、价格、时间节点必须保留。
3. decisions：记录双方已经确认的方案、范围、排期、资源投入、验收口径或商务口径；有分歧但未拍板的内容不要放入 decisions。
4. todos：输出下一步行动清单，动作要能直接分派；尽量提取负责人、协作方、截止时间和交付物。
5. 对不确定信息使用谨慎表述，不补充会议中没有出现的承诺。"""


PRESET_SUMMARY_TEMPLATES = (
    {
        "name": "标准会议纪要",
        "description": "通用会议默认模板，突出会议概览、关键结论、明确决策和行动待办。",
        "prompt": STANDARD_MEETING_PROMPT,
        "is_default": True,
    },
    {
        "name": "项目推进/客户拜访纪要",
        "description": "适合项目周会、客户拜访、交付推进，聚焦诉求、风险、决策和下一步行动。",
        "prompt": PROJECT_CUSTOMER_PROMPT,
        "is_default": False,
    },
)


def ensure_preset_summary_templates(db) -> int:
    """Create missing global preset templates without overwriting user edits."""
    created = 0
    existing_by_name = {
        row.name: row
        for row in SummaryTemplate.query.filter(
            SummaryTemplate.name.in_([item["name"] for item in PRESET_SUMMARY_TEMPLATES])
        ).all()
    }
    has_default = SummaryTemplate.query.filter_by(status="ENABLED", is_default=True).first() is not None

    for item in PRESET_SUMMARY_TEMPLATES:
        if item["name"] in existing_by_name:
            continue
        template = SummaryTemplate(
            user_id=None,
            name=item["name"],
            description=item["description"],
            prompt=item["prompt"],
            status="ENABLED",
            is_default=bool(item["is_default"] and not has_default),
        )
        db.session.add(template)
        created += 1
        if template.is_default:
            has_default = True

    if created:
        db.session.commit()
        LOGGER.info("已创建 %d 个预置会议总结模板", created)
    return created
