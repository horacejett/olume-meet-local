## 1. Goal & Outcome（目的与结果）
- 目标：将当前目录各子目录中的 `code.html` 页面抽取到项目根目录，依据页面内容重命名为可识别文件名，并补齐页面间的关键交互跳转。
- 成功结果：
- 所有 HTML 页面位于项目根目录，不再需要进入子目录查看页面。
- 每个 HTML 文件名能表达页面职责，例如启动页、登录页、会议列表、录音中、纪要详情。
- 关键业务流可点击串联：启动/登录 -> 首页 -> 创建实时会议或导入本地文件 -> 会议列表/录音中 -> 纪要详情 -> AI 问答详情。

## 2. Scope & Non-Goals（范围与非范围）
- Scope: 识别现有 11 个 HTML 页面；将页面移动到根目录并重命名；为关键按钮、返回按钮、主要卡片增加页面跳转；记录页面流转关系。
- Non-Goals: 不重构页面视觉设计；不引入打包工具；不处理 `screen.png` 图片；不新增复杂状态管理或后端逻辑。

## 3. Current Context（当前上下文）
- 已知信息与前置条件：
- 当前目录 `/Users/liukai/Desktop/工作项目/airecording/huiyi/stitch_` 下存在 `_1` 至 `_9`、`ai_1`、`ai_2` 共 11 个子目录。
- 每个子目录仅包含 `code.html` 与 `screen.png`，HTML 基本为单文件页面，主要依赖 CDN，不依赖本地静态资源。
- 关键文件/目录：
- `./_9/code.html`: 品牌启动页。
- `./_7/code.html`: 微信/手机号授权登录页。
- `./_5/code.html`、`./_8/code.html`: 智能会议助手首页（存在重复版本）。
- `./_6/code.html`: 创建实时会议页。
- `./_4/code.html`: 导入本地音视频弹层页。
- `./_2/code.html`: 会议列表页。
- `./_1/code.html`: 当前会议录音中页。
- `./_3/code.html`: 纪要详情页。
- `./ai_1/code.html`: AI 纪要对话页（概览 + 深聊）。
- `./ai_2/code.html`: AI 纪要深聊页。
- 依赖与约束：
- 环境无 `rg`，探索与验证改用 `find`、`grep`、`sed`。
- 文件操作和 HTML 编辑必须避免破坏现有页面布局。
- Spec 沟通记录摘要：无单独 Spec；当前任务来自用户直接要求“抽离 HTML、按内容改名并按交互逻辑连接页面”。

## 4. Plan of Action（工作计划）
- Step 1: 生成页面命名与流转映射，明确每个页面的角色与目标文件名。
- 涉及文件：`EXECPLAN.md`
- 命令：目录扫描、HTML 关键文案读取。
- 可验证结果：形成完整的页面重命名清单和交互流。
- Step 2: 将各子目录 `code.html` 移动到根目录并按内容重命名。
- 涉及文件：项目根目录下各个新文件名的 HTML。
- 命令：`mv`。
- 可验证结果：根目录出现具名 HTML 文件，原子目录中不再保留 `code.html`。
- Step 3: 为各页面补充关键跳转。
- 涉及文件：所有重命名后的 HTML 页面。
- 操作：给主 CTA、列表项、返回按钮、Tab/快捷入口添加 `onclick` 或锚点跳转。
- 可验证结果：通过静态 HTML 即可从入口页逐步点进主要业务链路。
- Step 4: 复查链接与文案，回写计划结果。
- 涉及文件：`EXECPLAN.md`
- 命令：搜索 `window.location.href`、列出根目录 HTML。
- 可验证结果：链接目标全部存在，计划文档反映真实执行结果。

## 5. Milestones & Validation（里程碑与验证）
- Milestone 1: 页面命名完成。
- 验证方法：列出根目录 HTML 文件名，人工检查是否能从文件名判断页面角色。
- 通过标准：11 个页面均有可读名称。
- Milestone 2: 主链路打通。
- 验证方法：检查 HTML 中的跳转目标与页面角色映射。
- 通过标准：至少覆盖以下链路：
- `splash` -> `login` -> `home`
- `home` -> `create realtime` -> `recording` -> `meeting detail`
- `home` -> `import local`
- `home` -> `meeting list` -> `meeting detail`
- `meeting detail` -> `AI chat`
- `AI chat` -> `AI deep dive`

## 6. Commands to Run（需要执行的命令）
- `find . -name '*.html' | sort`
- 目的：确认 HTML 文件位置。成功标志：能看到 11 个页面路径。
- `find . -maxdepth 1 -type f -name '*.html' | sort`
- 目的：确认移动后的根目录文件。成功标志：根目录出现具名 HTML 文件。
- `grep -R "window.location.href" ./*.html`
- 目的：确认跳转已写入页面。成功标志：关键页面包含目标链接。

## 7. Progress（进度追踪）
- [x] Step 1
- [x] Step 2
- [x] Step 3
- [x] Step 4

## 8. Decision Log（决策日志）
- 保留重复首页页面，分别命名而不是删除，避免未经确认直接删减用户素材。
- 以“关键业务链路”优先连接页面，不为每个次要控件补齐复杂交互，避免静态页面伪造过多不存在的状态。
- 录音结束后默认跳转到纪要详情页，因为这最符合会议记录产品的主完成路径。

## 9. Risks & Rollback（风险与回滚）
- 风险点：重命名后若跳转目标拼写错误，会导致页面链路断裂。
- 应对：统一命名后再集中写链接，并通过 `grep` 与文件列表交叉检查。
- 风险点：部分按钮原本仅作展示，增加跳转可能改变视觉状态。
- 应对：仅修改关键入口按钮与返回按钮，不改动核心布局。
- 回滚步骤：
- 将根目录 HTML 按记录名称移回原子目录并恢复为 `code.html`。
- 使用 `screen.png` 对照页面内容重新识别。

## 10. Surprises & Discoveries（意外与发现）
- 发现 `_5/code.html` 与 `_8/code.html` 为同一类首页页面，可能是重复稿。
- 发现 `ai_1` 与 `ai_2` 都属于纪要详情下的 AI 对话态，可组成连续问答流。
- HTML 页面均为单文件结构，未发现本地 CSS/JS/图片依赖，因此移动到根目录后无需修正静态资源路径。

## 11. Outcomes & Retrospective（结果与复盘）
- 实际结果：
- 已将 11 个页面全部移动到项目根目录，并重命名为：
- `splash_enterprise.html`
- `login_wechat_phone.html`
- `home_dashboard.html`
- `home_dashboard_alt.html`
- `create_realtime_meeting.html`
- `import_local_media.html`
- `meeting_list.html`
- `meeting_recording_live.html`
- `meeting_detail_summary.html`
- `meeting_ai_chat.html`
- `meeting_ai_chat_deep_dive.html`
- 已打通主链路：
- `splash_enterprise.html` -> `login_wechat_phone.html` -> `home_dashboard.html`
- `home_dashboard.html` -> `create_realtime_meeting.html` -> `meeting_recording_live.html` -> `meeting_detail_summary.html`
- `home_dashboard.html` -> `import_local_media.html` -> `meeting_detail_summary.html`
- `home_dashboard.html` -> `meeting_list.html` -> `meeting_detail_summary.html`
- `meeting_detail_summary.html` -> `meeting_ai_chat.html` -> `meeting_ai_chat_deep_dive.html`
- 执行命令与结果：
- `find . -maxdepth 1 -type f -name '*.html' | sort`
- 结果：根目录已出现 11 个具名 HTML 文件。
- `find . -mindepth 2 -name 'code.html' | sort`
- 结果：无输出，说明子目录已不再保留旧 `code.html`。
- `grep -n "window.location.href" ./*.html`
- 结果：关键页面均已写入静态跳转。
- 经验与改进建议：
- 用户素材存在重复页面时，优先保留并显式命名，比直接删除更安全。
- 对静态原型页面补链路时，应优先连接主业务流，避免过度模拟不存在的交互状态。
