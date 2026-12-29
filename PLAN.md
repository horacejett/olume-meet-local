# 证据账本会议总结 Module 实施与单场回归计划

## 目标、范围与成功标准

将现有“分块直接总结 → LLM reduce → 强制并集”改为一个深 `MeetingSummaryModule`：调用方只需要调用 `summarize(request) -> SummaryOutcome`，module 内部完成句子锚定、分块原子证据抽取、确定性账本归并、字段专项裁决、原子核查和最终组装。

范围只覆盖通用会议总结主链路，不修改前端、数据库结构、分组纪要和问答链路，不增加独立服务或第三方依赖。生产仍调用 Linux 上现有 Qwen3.5-4B 总结进程。

成功标准：

- 对外继续返回 `topic/conclusions/decisions/todos`，现有调用方和前端无需改造。
- 每个最终条目都有句子 ID、时间范围和原文短引；无有效证据的条目不能进入结果。
- 负责人、期限分别校验；原文未明确时保持空字符串。
- 建议、设想、条件能力不能升级为决策；明确确认继续执行的既有原则可以进入决策。
- ASR 异常扩写不进入最终总结；核查只操作原子条目，不重写整份总结。
- 质量门禁不通过时返回 `review_required`，生产 provider 不静默保存不完整结果。
- 会议 324 的证据支持率、姓名/数字/日期/负责人/期限忠实度为 100%，事实强度升级和已知 ASR 噪声泄漏为 0；关键决策与待办召回为 100%，加权核心结论召回不低于 95%。
- 同一输入连续运行三次，关键决策和待办语义保持一致。

## 已确认的 Interface 与测试 Seam

- 外部 interface：`MeetingSummaryModule.summarize(SummaryRequest) -> SummaryOutcome`。
- 生产 adapter：模型服务内的本地 Transformers/Qwen 结构化生成 adapter。
- 测试 adapter：按阶段返回固定 JSON 的脚本 adapter；测试只通过 module 外部 interface 断言结果，不测试私有步骤和调用顺序。
- HTTP seam：`HttpSummaryProvider` 继续调用 `/summary`，但一次发送全量转录并读取 module 的 `quality` 与 `metadata`。

## 执行步骤

- [completed] 1. 固化 module interface 和失败用例
  - 修改位置：新增 `server/services/meeting_summary_module.py`、新增 `server/tests/test_meeting_summary_module.py`。
  - 验证方式：先编写 324 的前半段决策/待办召回、无证据条目删除、负责人期限不补造、`review_required` 四类 interface 测试并确认失败。
  - 预期结果：旧链路无法满足测试；测试不依赖真实模型或私有实现。
- [completed] 2. 实现句子锚点、证据账本和确定性校验
  - 修改位置：`server/services/meeting_summary_module.py`。
  - 验证方式：逐个红绿循环；检查候选证据引用、全程时间覆盖、重复归并、owner/deadline 独立证据。
  - 预期结果：所有候选可追溯，跨块不漏源句，不合规候选在组装前被拒绝或降级。
- [completed] 3. 实现字段专项裁决、批量原子核查与质量门禁
  - 修改位置：`server/services/meeting_summary_module.py`。
  - 验证方式：使用脚本 adapter 覆盖结论、决策、待办、ASR 噪声和缺失裁决；运行 module interface 测试。
  - 预期结果：核查只能保留、删除、移动或恢复已有证据候选，不能自由重写整份摘要；门禁状态可解释。
- [completed] 4. 接入现有本地模型和 provider
  - 修改位置：`server/model_services/summary_server.py`、`server/services/summary_provider.py`，按需同步 `server/.env.example`。
  - 验证方式：增加 `/summary` 与 provider 兼容测试；运行现有总结相关测试。
  - 预期结果：provider 不再分块 reduce；本地 Qwen 通过内部 adapter 多阶段生成；返回结构保持兼容。
- [completed] 5. 会议 324 自动回归和失败分类 loop
  - 修改位置：新增 `server/scripts/eval_meeting_summary_module.py`；运行产物写入 `review/meeting-summary-module/`，数据库只读。
  - 验证方式：使用 324 的原始转录自动生成；逐项对照已冻结的证据基线，每次修改后只重跑该会议。
  - 预期结果：先记录真实失败阶段，只修改对应抽取/裁决/核查环节，直到核心结论、关键决策和待办达到成功标准。
- [completed] 6. 独立 Agent 三方核查
  - 修改位置：只读核查 `review/meeting-summary-module/final-delivery/meeting-324.json` 与原始转录。
  - 验证方式：独立 Agent 只读取 324 原始转录、未人工修改的自动输出和验收口径，给出 PASS/FAIL 与证据。
  - 预期结果：会议 324 无阻断级漏项、无新增事实、无错误负责人/期限、无 ASR 噪声；失败则回到步骤 2-5。
- [completed] 7. 简化审查和最终验证
  - 修改位置：仅本轮相关文件。
  - 验证方式：运行相关 Python 测试、`git diff --check`，再按 `code-simplifier` 检查不必要复杂度和本轮废弃代码。
  - 预期结果：改动可在 Python 3.9/Linux 运行，无新依赖，部署命令不变，用户可审查真实自动输出。

## 进度、发现与决策

- 2026-08-25：用户确认新增 module 并要求实际运行审查；确认 Linux 兼容、不新增服务/端口/数据库迁移。
- 2026-08-25：仓库根目录缺少项目规则提到的 `PLANS.md` 模板，因此按规则要求的“位置、验证、预期结果”字段重写已有 `PLAN.md`。
- 2026-08-25：当前分支为 `feat/meeting-summary-prompt-v2`；工作区已有用户的移动端、提示词、文档和审查产物改动，本轮不回退、不清理。
- 2026-08-25：确认 324 只有 3215 字且单块也漏前半段，根因不只是分块覆盖，而是小模型在混合有效内容与 ASR 扩写中同时承担抽取、去噪、分类、压缩和 JSON 生成，任务过载。
- 2026-08-25：确认旧的全摘要批判/重写 loop 会在恢复和删除同一事项间振荡；新核查只允许对证据候选执行原子操作。
- 2026-08-25：324 的正确决策基线以 `meeting-324-decisions-independent-review.md` 为准：保留内部资料使用公司知识库且不上公有模型、知识库生成后人工复核纠错并固化复用流程；不得恢复“进入第二阶段并引入外部大模型”。
- 2026-08-26：最新 module 基线为 11 项测试通过，相关 5 个 Python 文件静态编译通过，`git diff --check` 通过。仓库说明中的 `server/venv` 实际缺失，`server/venv_vllm` 在当前 macOS 上失效，因此依赖 Flask 的 `test_summary_optimization` 未完成运行。
- 2026-08-26：324 最新抽取阶段可完整命中共享 stage cache；确定性分类后候选发生变化，从 `adjudicate_conclusions` 起需重新调用云模型，不可用旧缓存冒充本轮输出。
- 2026-08-26：324 的 `final-v14` 已经独立审核通过；268 的 `final-v16` 独立审核失败。失败集中在跨批次压缩遗漏“技术/经验模型双轨、九类/当前一类/十三个模型状态、只能提醒和反向排查而不能保证预测预警”，以及完成态误入决策/待办、无对象结论、决策指代未展开。
- 2026-08-26：本轮先补 interface 失败用例，再只修改候选扫描、完成态分类、核心关系恢复与最终语义门禁；不得人工改 JSON/HTML 掩盖模型失败。268 通过后再以同一代码重跑其余五场。
- 2026-08-26：268 `final-v17` 自动门禁虽为 passed，但本地主线程硬检查判 FAIL：双轨架构与能力边界已召回，然而结论过载，十三个常见模型未进入最终条目，带名称的两个关键指标决策被指代门禁整体删除，且地质攻坚/两个待确认思路/白瓦斯释放现象等状态描述误入 todo。继续迭代，不提交独立终审。
- 2026-08-26：268 `final-v18` 已补回十三个常见模型并滤除三条状态型伪待办，但自动门禁为 review_required：跨字段共享候选被分批重复核查产生冲突；一个引用已拒绝 candidate 的压缩 item 仍被放行并触发 fact_strength_upgrade；简单版本锚点因口语省略对象被归为 not_applicable。修复核查分组和候选/item 一致性后再跑。
- 2026-08-26：268 `final-v19` 未产出结果。共享候选连通分组使单个 verify 请求过大，连续三次被云端断开。改为小批 item 核查仍携带完整 evidence，但通过 `verdict_candidate_ids` 规定每个 candidate 只返回一次 verdict；超载结论在核查前移除，其候选进入独立小批原子核查。
- 2026-08-26：用户将回归范围收缩为仅会议 268，以加快交付。`final-v21` 自动门禁虽为 passed，但主线程与独立 Agent 均判 FAIL：遗漏“自身健康状况评估/业务流关联性”两个关键指标决策和向海亮、王说明后续问题的动作，同时存在九大类进度重复结论、残缺枚举结论及一处范围过宽表述。只修对应的指代重建、显式指令召回、恢复项语义门禁和证据子集去重后复跑 268。
- 2026-08-26：最终交付范围调整为会议 324。`final-delivery/meeting-324.json` 自动门禁 passed，独立 Agent 对前中后段、核心结论、关键决策、待办、负责人/期限及 ASR 噪声完成核查并判定 PASS；不再运行其他会议。

## 可复现记录

- 分支与工作区：`git status --short --branch`
- module 测试：`python3 -m unittest server.tests.test_meeting_summary_module`
- 总结回归：`python3 -m unittest server.tests.test_summary_optimization server.tests.test_meeting_summary_module`
- 数据库只读连接：`sqlite3 'file:/Users/liukai/Downloads/ToDesk/meeting_assistant.db?mode=ro&immutable=1'`
- 差异检查：`git diff --check -- PLAN.md server/services/meeting_summary_module.py server/services/summary_provider.py server/model_services/summary_server.py server/tests/test_meeting_summary_module.py`

## 2026-08-27 六调用实验

目标：保留当前证据账本结果质量，同时把会议 324 的完整冷运行从 24 次模型调用压缩为 6 次。实验阶段不切换生产默认，只由评测脚本显式启用；用户审查 HTML 确认后再替换生产路径。

成功标准：

- 继续通过公开 interface `MeetingSummaryModule.summarize(SummaryRequest) -> SummaryOutcome` 验证，不测试私有调用顺序。
- 会议 324 的 4 个转录块各调用一次统一证据抽取，全局组装一次、最终核查一次，共 6 次；正常路径不做专项重复扫描。
- 核心结论、关键决策、待办不低于已通过独立审核的 24-call 版本；不得恢复旧版的外部模型计划、虚构负责人或 ASR 噪声。
- 输出保留 evidence ledger、句子 ID、时间范围和质量门禁；负责人、期限无证据时继续留空。
- 单场真实运行后生成新旧 HTML，由用户决定是否将 6-call 路径切为生产默认。

执行步骤：

- [completed] 1. 用失败测试固定 6-call 预算与输出契约
  - 修改位置：`server/tests/test_meeting_summary_module.py`。
  - 验证方式：构造 4 块转录，通过公开 `summarize()` 断言结果和调用总数为 6，先确认旧实现失败。
  - 预期结果：失败原因明确为尚未提供六调用实验路径。
- [completed] 2. 实现统一抽取、一次组装、一次核查
  - 修改位置：`server/services/meeting_summary_module.py`。
  - 验证方式：让步骤 1 通过，并运行现有 module 测试防止旧路径回归。
  - 预期结果：实验路径为 `N + 2` 次调用；会议 324 的 `N=4`，因此恰好 6 次。
- [completed] 3. 接入单场评测并真实运行会议 324
  - 修改位置：`server/scripts/eval_meeting_summary_module.py`、`review/meeting-summary-module/six-call/`。
  - 验证方式：只读加载 `meeting_id=324`，使用通义千问兼容接口冷运行并记录每阶段耗时与 token。
  - 预期结果：自动门禁 passed、调用次数为 6，产物未经人工修改。
- [completed] 4. 生成离线 HTML 并完成质量复核
  - 修改位置：`docs/会议总结新旧对比-2026-09-16-综采二队常英祥-1.html`。
  - 验证方式：对照原始转录和 24-call 基线，检查前中后段、结论、决策、待办、Owner/deadline、ASR；浏览器验证桌面与手机。
  - 预期结果：用户可直接双击 HTML 判断是否切换生产默认。
- [completed] 5. code-simplifier 与最终验证
  - 修改位置：仅本轮相关文件。
  - 验证方式：运行 module 测试、Python 3.9 编译和 `git diff --check`。
  - 预期结果：无新增依赖、端口或数据库迁移；旧生产路径仍可用。

实验结果：

- 2026-08-27：会议 324 完整冷运行恰好 6 次调用，无缓存、无重试；4 次抽取、1 次组装、1 次核查。对应阶段总耗时约 197 秒（30.21、47.75、54.39、5.94、20.70、37.83 秒）。
- 2026-08-27：最终自动产物为 `review/meeting-summary-module/six-call-final/meeting-324.json`，质量门禁 passed，共 5 条核心结论、2 条关键决策、3 条待办，负责人和期限均未补造。
- 2026-08-27：独立 Agent 首轮发现“多数”范围限定丢失并判 FAIL；修复后复审 PASS，确认相较 24-call 基线无实质退化。另将“资料收集不足”收紧为原文的“资料收集较少”。
- 2026-08-27：离线审查页更新为 `docs/会议总结新旧对比-2026-09-16-综采二队常英祥-1.html`。Playwright 使用本机 Chrome 对 1440x900 与 390x844 两个视口验证通过，无横向溢出、面板重叠或控制台错误。
- 2026-08-27：`python3 -m unittest server.tests.test_meeting_summary_module` 共 42 项通过；本机 `python3` 为 3.9.6，相关 Python 文件静态编译通过；`git diff --check` 通过。生产默认尚未启用 `model_call_budget=6`，等待用户审查 HTML 后再切换。

## 2026-08-27 生产六调用启用

目标：在 Linux 现有 `Qwen/Qwen3.5-4B + Transformers 4bit` 总结服务上启用已验证的六调用链路，不引入 vLLM 总结端点或新依赖。

成功标准：

- 通过 `SUMMARY_LEDGER_MODEL_CALL_BUDGET=6` 显式启用，置空或删除后恢复原有证据账本链路。
- 生产构造器正确传入 `model_call_budget=6`，现有 Transformers adapter 保持串行推理。
- 不支持的预算值快速报错，避免静默运行未验证路径。
- 本轮总结链路文件全部加入 Git，不包含移动端等无关改动。

执行步骤：

- [completed] 1. 用失败测试固定生产配置映射
  - 修改位置：`server/tests/test_summary_optimization.py`。
  - 验证方式：设置/置空 `SUMMARY_LEDGER_MODEL_CALL_BUDGET`，通过总结服务构造边界断言 module 配置。
  - 预期结果：`6` 启用六调用，置空保持兼容，非法值明确报错。
- [completed] 2. 实现环境变量并补齐生产配置说明
  - 修改位置：`server/model_services/summary_server.py` 和 `server/.env.example`。
  - 验证方式：运行配置测试和 module 回归测试。
  - 预期结果：用户线上 `.env` 只需增加三个 `SUMMARY_LEDGER_*` 配置。
- [completed] 3. 简化审查、验证并加入 Git
  - 修改位置：仅本次总结链路文件。
  - 验证方式：运行相关 unittest、Python 静态编译、`git diff --check` 和 staged 文件核对。
  - 预期结果：启动依赖文件不遗漏，无关工作区改动不进入暂存区。

进度记录：

- 2026-08-27：确认线上总结模型为 `Qwen/Qwen3.5-4B`，由 Transformers + bitsandbytes 4bit 加载；vLLM 仅用于 Qwen3-ASR，本轮不接入 vLLM batch。
- 2026-08-27：本机 Flask 联合测试在导入阶段因缺少 `flask` 未能运行；该环境缺口与前轮一致，不通过临时安装依赖改动用户环境。
- 2026-08-27：六调用对超过 4 个证据块的长会议自动回退到原证据账本链路，避免生产开关造成请求不可用。
- 2026-08-27：`server.tests.test_meeting_summary_module` 43 项通过；生产配置映射独立检查通过；相关 Python 文件静态编译和 `git diff --check` 通过。
- 2026-08-27：合并前 Standards 审查发现旧自定义总结提示词兼容、六调用 token 上限可配置性、网关 30 秒超时和 422 状态传递四项风险；补回归测试后修复，未修复前不合并。
- 2026-08-27：上述四项已修复：旧自定义提示词作为补充关注要求；六调用使用 `SUMMARY_LEDGER_MAX_NEW_TOKENS`；网关优先使用 `LOCAL_SUMMARY_TIMEOUT_SEC` / `SUMMARY_HTTP_TIMEOUT_SEC`；上游质量门禁 422 保留状态和详情。
- 2026-08-27：修复后 module 43 项和总结配置 15 项测试通过，网关超时/422 兼容冒烟通过，Python 静态编译与 diff check 通过。本机无 Flask 依赖，新增的 Flask `test_client` 联合测试需在 Linux 虚拟环境执行。
