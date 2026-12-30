# 火山引擎实时转写、会后转写与声纹配置

本地版保留原有录音、数据库和 Qwen3.5-4B 纪要服务。默认关闭火山识别。管理员启用后，会议创建者仍需主动选择火山并同意外发音频。实时开关决定会中是否发送音频。关闭实时转写并选择火山时，会中只录音，结束后才提交文件。文件导入也受相同授权约束。禁止将火山密钥放入网页、小程序或 Git 仓库。

## 新机器准备

在后端进程的环境或受保护的 `server/.env` 中配置。启用前，在火山控制台按需核实同一应用的流式语音识别、录音文件识别标准版和声纹权限。安装 FFmpeg，并确保会议进程能找到 `ffmpeg`。下列空值需由部署方填写。

```dotenv
VOLC_ASR_ENABLED=1
VOLC_APP_ID=
VOLC_VOICE_API_KEY=
MEETING_FILE_ASR_TIMEOUT=10800
VOLC_ASR_HOTWORDS_ENABLED=0
VOLC_FILE_CHUNK_DURATION_SEC=1800
```

- `VOLC_APP_ID` 用于隔离不同火山应用的声纹与会议。它应与密钥对应，不能靠改写此值迁移旧声纹。凭据通过服务端的 `X-Api-Key` 发送。
- 会后识别采用 [标准版文件接口](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-recognition-standard-version-api?lang=zh)，使用 `volc.seedasr.auc`。不指定语言，保留中英文及模型原生支持的方言。会先用 FFmpeg 转成 16 kHz、单声道、48 kbps MP3，去除原文件标签。
- **自动分段与续传**。后端用 `ffprobe` 探测原录音时长，超过 `VOLC_FILE_CHUNK_DURATION_SEC`（默认 `1800` 秒即 30 分钟，允许范围 60–7200 秒，超出范围或不合法时报配置错误）时自动切分为连续分段，无需人工提前处理。切分在系统临时目录中生成 16 kHz 单声道无损 WAV 分段，每段仍经 `private_audio_url` 转成 48 kbps MP3 并单独暂存交付，**每段完成后立即清理其中转 MP3 和临时链接**，整批分段文件在任务结束或异常退出时由临时目录统一清理。无法探测时长时会先按原单文件流程尝试，再根据火山返回的错误反应式处理。
- **分段幂等编号与恢复**。单文件或未超过阈值的录音沿用原任务 `request_id`（`X-Api-Request-Id` 不变）。多分段任务按分段序号确定性派生编号 `uuid5(原UUID, "chunk:<序号>")`（若某段因超限进一步细分，序号键为 `"0.0"`、`"0.1"` 等层级形式，不影响后续同级分段编号）。**每个分段在提交前都先用该派生编号查询原任务**，仅在火山明确返回任务不存在时才上传并提交，随后继续轮询；进程中断后以同一 `request_id` 恢复时，已完成的分段直接查询取回不重复提交计费，进行中或未提交的分段按各自编号续跑。火山状态码 `45000132`（文件大小限制）触发反应式细分重试（包括短录音单文件被拒的情况），逐级减半切分并受最小 60 秒与最大重切深度约束，不会无限重试；其他错误码不触发拆分。
- **分段合并与说话人标签**。各分段按 `ffprobe` 实测分段时长累加整数毫秒偏移量平移分句时间戳并统一按时间排序（保留 0 毫秒起点）。匿名数字簇编号（如 `speaker`/`speaker_id` 的 `0`、`1`）仅在同一分段内稳定，跨分段会做分段命名空间隔离，避免把不同分段里同为 `0` 号的人误并成一人；已匹配声纹的别名/声纹 ID 不改写，同一位已登记说话人仍可跨分段合并显示本地姓名。某个中间分段返回无清晰语音（`20000003`）或空结果时该段按空稿跳过，只有全部分段都无有效语音时才返回“未识别到清晰语音”错误；未分段的小录音保留原有空结果报错行为。
- 开启 `VOLC_ASR_HOTWORDS_ENABLED=1` 才会外发本地热词表。内部术语也可能含有敏感信息，启用前请确认允许发送。
- 不需要 `MEETING_CLOUD`、百炼凭据或额外实时服务。后端的可用状态只检查本机配置和依赖，无法证明密钥有效或火山能下载录音。

## 实时字幕

新机需要出站 HTTPS 和 WebSocket 访问。仅做实时识别时，无需配置对象存储或公网下载入口。先在 `server/` 执行 `venv/bin/python -m pip install -r requirements-volc-stream.txt`，安装 [websocket-client](https://github.com/websocket-client/websocket-client)（Apache-2.0）。在上面的共用凭据之外加入以下配置，再用 `venv/bin/python scripts/check_recognition.py` 检查。

```dotenv
REALTIME_TRANSCRIPTION_ALLOWED=1
REALTIME_TRANSCRIPTION_DEFAULT=0
VOLC_REALTIME_ENABLED=1
VOLC_STREAM_RESOURCE=volc.seedasr.sauc.duration
```

`VOLC_STREAM_RESOURCE` 按账号开通的流式资源填写。默认示例按时长计费。预检只核对配置和依赖。后端通过 `wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async` 发送 16 kHz 单声道 16 位 PCM，按 200 毫秒打包，末包可短于该时长。WebM、Ogg、分片 MP4 使用一条持续运行的 FFmpeg 管道。Folio 的同规格 PCM 直接分包。协议与分人参数见[流式识别文档](https://docs.volcengine.com/docs/doubao-voice/large-model-streaming-automatic-speech-recognition-api-1?lang=en)与[说话人分离文档](https://docs.volcengine.com/docs/doubao-voice/speaker-separation?lang=zh)。

- **选择与授权**。网页和小程序从 `recognition-options` 分别读取 `volcengineRealtimeAvailable` 和 `volcengineAvailable`。建会时需同时确认 `cloudConsent` 和 `cloudRealtimeConsent` 才能发送实时音频。仅文件授权的旧会议不会升级成流式外发。仅启用火山实时转写时，关闭开关会将会后处理改为本地，界面会提示。
- **实时处理**。临时文字用于预览，确定的语句按时间去重并入库，保留重点和说话人。只引用会议创建者在当前应用已登记的声纹 ID，显示名在本地查找。未匹配时显示匿名标签。实时结果跳过本地 ASR、分人、标点及对齐推理。
- **正常收尾**。客户端先停止录音并发完尾帧，再通知结束，最多等待 12 秒后保存本地录音。后端在收到火山结束确认并写入文字后记录音频摘要，再发送 `session_closed`。若上传内容与整场已确认的流一致，即使确认消息在下行丢失也不再发起文件识别。需要纪要时仍调用本地 Qwen3.5-4B。
- **中断和续录**。字幕异常时录音继续。只有建会时文件能力可用且授权文案包含整场补转（`cloudFileFallback=true`），才允许在实时稿未确认、音频不一致或浏览器中断后续录时发送整段文件，可能另行计费。未获文件授权时保留本地录音和已有文字，提示 `CLOUD_LIVE_INCOMPLETE`，不自动生成不完整的纪要。停用火山或切换应用后也不会自动改用其他引擎。
- **关闭**。单场关闭实时开关仍可录音、标重点。设置 `VOLC_REALTIME_ENABLED=0` 只关闭火山实时转写，`REALTIME_TRANSCRIPTION_ALLOWED=0` 同时禁止本地和火山实时转写。更改服务环境后需由管理员重启后端生效。

## 文件转写、补转和声纹登记的临时音频交付

以下两种方式任选其一。仅使用实时字幕可跳过本节。

### 仅允许出网的机器，使用私有 COS 存储

为中转音频准备独立的腾讯云私有存储桶。仅给后端账号授予桶中 `meeting-asr/` 前缀的上传、签名下载、删除权限。给该前缀设置过期清理，覆盖机器中断或删除失败的情况。如果启用版本控制，需同时配置历史版本清理。后端环境另装 `server/requirements-volc.txt`。

```dotenv
VOLC_AUDIO_DELIVERY=cos
VOLC_COS_BUCKET=
VOLC_COS_REGION=
VOLC_COS_SECRET_ID=
VOLC_COS_SECRET_KEY=
VOLC_COS_TOKEN=
```

临时密钥应填写 `VOLC_COS_TOKEN` 且覆盖整个任务周期。此模式单独使用 `VOLC_COS_*`，请保持原有 `COS_*` 和 `COS_CDN_BASE_URL` 为空，以免原录音走既有持久存储通道。转码副本经 HTTPS 私有上传后，只提供[临时下载签名](https://cloud.tencent.com/document/product/436/35153)，任务结束后请求删除。录音副本会经过腾讯云和火山引擎两家服务，部署方应先确认允许的存储地域、数据范围与保留期限。

### 已有可对外提供受控 HTTPS 下载的中转网关

```dotenv
VOLC_AUDIO_DELIVERY=relay
MEETING_RELAY_BASE_URL=https://relay.example.com
MEETING_RELAY_DIR=/var/lib/olume/asr-relay
```

只将 `/__meeting_asr/audio/` 下带签名的 GET、HEAD 请求转发到后端，支持 Range 请求，禁用访问日志和缓存。不要向公网开放 `/uploads`、模型端口或整个会议站点。中转路径必须是独立的私有目录，不能放在上传目录或静态文件根下。后端需设置独立随机的 `SECRET_KEY`，至少 32 个字符。多进程部署时签名密钥和中转目录要共享，并确保轮询期间能并行响应下载。

中转链接对持有者有效，切勿把完整地址写入日志。会后音频链接有效期为轮询超时加 15 分钟，注册样本为 10 分钟。正常结束和异常退出都会尝试立即删除副本。进程重启及下次中转时也会清理已过期文件。若离线机器长时间不运行服务，应安排临时目录的独立清理。内网既不允许外发也不开放下载时，请保持 `VOLC_ASR_ENABLED=0`。

## 如何验证

1. 使用获准的测试账号和短录音。分别测试本地流程及关闭外发的场景，确认没有火山请求。选择火山并关闭实时开关，确认仅会后外发且原录音可回听。再打开实时开关，检查首句、尾音、重复响应、重点和回听。在火山控制台核对正常结束只有实时请求。
2. 先测[匿名多人分离](https://docs.volcengine.com/docs/doubao-voice/llm-asr-speaker-separation-best-practice?lang=zh)，验证 0 毫秒首句、时间轴、说话人切换与纪要。再通过[声纹管理接口](https://docs.volcengine.com/docs/doubao-voice/voice-print-registration-management-api?lang=zh)注册获准的 5–30 秒单人样本。仅将随机别名与样本发给火山。展示名保留在本机，改名也在本地完成。当前按会议创建人和火山应用筛选最多 50 个已登记声纹，未匹配时沿用匿名标签。停用自动标注后不会随请求发送声纹 ID。
3. 验证同名用户隔离、跨账号不可见、撤销登记和删除失败提示。删除临时音频不会撤销声纹。按官方接口说明，删除声纹属于逻辑删除。若需物理清除或管理员将停用外发，先在原应用完成撤销并向服务商确认保留策略。
4. 模拟中断和限流，分别验证有无文件授权时的行为。会后转写开始前，后端持久化任务 UUID。连接异常和轮询超时后重试会优先查原任务。仅在确认任务不存在时才会用相同编号重提文件。静音、格式错误等明确失败需核查录音后重试。云端失败时不得自动切换到另一服务。用临时副本的过期链接确认无法再下载。

## 代码来源与离线测试

实时协议、语音提交、分句映射、声纹管理、签名下载及部分测试移植自 [在线版 b53e100](https://github.com/horacejett/olume-meet/tree/b53e100/server)。本地版单独限制出网、应用和账号范围，加入持久任务编号的重试处理与私有 COS 临时传输。COS 复用项目原有 SDK 体系，选装 [cos-python-sdk-v5](https://pypi.org/project/cos-python-sdk-v5/)（MIT）。

在已安装基础依赖及 pytest 的测试环境中，从 `server/` 运行下列命令。测试使用临时目录、内存数据库和模拟网络响应。有 FFmpeg 时还会转码合成静音，不连接云服务。

```bash
SQLITE_DB_PATH=:memory: python -m pytest -q tests/test_volcengine.py tests/test_volc_audio.py tests/test_volc_chunking.py tests/test_volc_stream.py tests/test_recording_policy.py tests/test_recording_join.py
```
