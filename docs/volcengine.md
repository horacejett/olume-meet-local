# 火山引擎会后转写与声纹配置

本地版保留原有录音、数据库和 Qwen3.5-4B 纪要服务。默认关闭火山识别。管理员启用后，会议创建者仍需主动选择火山并同意外发音频。该模式在会中只录音，结束后才向火山提交文件。文件导入也受相同授权约束。禁止将火山密钥放入网页、小程序或 Git 仓库。

## 新机器准备

在后端进程的环境或受保护的 `server/.env` 中配置。启用前，在火山控制台核实同一应用拥有录音文件识别标准版和所需声纹权限。安装 FFmpeg，并确保会议进程能找到 `ffmpeg`。下列空值需由部署方填写。

```dotenv
VOLC_ASR_ENABLED=1
VOLC_APP_ID=
VOLC_VOICE_API_KEY=
MEETING_FILE_ASR_TIMEOUT=10800
VOLC_ASR_HOTWORDS_ENABLED=0
```

- `VOLC_APP_ID` 用于隔离不同火山应用的声纹与会议。它应与密钥对应，不能靠改写此值迁移旧声纹。凭据通过服务端的 `X-Api-Key` 发送。
- 会后识别采用 [标准版文件接口](https://docs.volcengine.com/docs/doubao-voice/large-model-recording-file-recognition-standard-version-api?lang=zh)，使用 `volc.seedasr.auc`。不指定语言，保留中英文及模型原生支持的方言。会先用 FFmpeg 转成 16 kHz、单声道、48 kbps MP3，去除原文件标签。超过接口时长的录音应提前分段。
- 开启 `VOLC_ASR_HOTWORDS_ENABLED=1` 才会外发本地热词表。内部术语也可能含有敏感信息，启用前请确认允许发送。
- 不需要 `MEETING_CLOUD`、百炼凭据或额外实时服务。后端的可用状态只检查本机配置和依赖，无法证明密钥有效或火山能下载录音。

## 选择一种临时音频交付方式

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

1. 使用获准的测试账号和短录音。分别测试本地流程及关闭外发的场景，确认没有火山请求。选择火山模式后，确认会中没有向云端发送音频，并可回听原录音。
2. 先测[匿名多人分离](https://docs.volcengine.com/docs/doubao-voice/llm-asr-speaker-separation-best-practice?lang=zh)，验证 0 毫秒首句、时间轴、说话人切换与纪要。再通过[声纹管理接口](https://docs.volcengine.com/docs/doubao-voice/voice-print-registration-management-api?lang=zh)注册获准的 5–30 秒单人样本。仅将随机别名与样本发给火山。展示名保留在本机，改名也在本地完成。当前按会议创建人和火山应用筛选最多 50 个已登记声纹，未匹配时沿用匿名标签。停用自动标注后不会随请求发送声纹 ID。
3. 验证同名用户隔离、跨账号不可见、撤销登记和删除失败提示。删除临时音频不会撤销声纹。按官方接口说明，删除声纹属于逻辑删除。若需物理清除或管理员将停用外发，先在原应用完成撤销并向服务商确认保留策略。
4. 模拟中断和限流。转写开始前，后端持久化任务 UUID。连接异常和轮询超时后重试会优先查原任务。仅在确认任务不存在时才会用相同编号重提文件。静音、格式错误等明确失败需核查录音后重试。云端失败时不得自动切换到另一服务。用临时副本的过期链接确认无法再下载。

## 代码来源与离线测试

语音提交、分句映射、声纹管理、签名下载及部分测试移植自 [在线版 b53e100](https://github.com/horacejett/olume-meet/tree/b53e100/server)。本地版单独限制出网、应用和账号范围，加入持久任务编号的重试处理与私有 COS 临时传输。COS 复用项目原有 SDK 体系，选装 [cos-python-sdk-v5](https://pypi.org/project/cos-python-sdk-v5/)（MIT）。

在已安装基础依赖及 pytest 的测试环境中，从 `server/` 运行下列命令。测试使用临时目录、内存数据库和模拟网络响应；有 FFmpeg 时还会转码合成静音，不连接云服务。

```bash
SQLITE_DB_PATH=:memory: python -m pytest -q tests/test_volcengine.py tests/test_volc_audio.py
```
