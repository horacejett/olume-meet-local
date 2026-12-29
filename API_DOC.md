# 会议助手服务端 API 接口文档

本项目基于 **Flask + Flask-JWT-Extended + SQLAlchemy**，由三个独立进程组成：

| 服务 | 默认端口 | 说明 |
|------|---------|------|
| **主 API 服务** | `9527`（`run.py`）/ `5000`（`app.py` 直接运行） | 核心业务 API + WebSocket |
| **模型网关 Gateway** | `8787` | 转发 ASR/摘要请求到本地模型 |
| **FunASR 服务** | `10095` | 离线 ASR + 说话人分离 |
| **总结服务** | `8001` | 会议总结 + 问答（transformers 推理） |

**认证方式**：JWT Bearer Token，通过 `Authorization: Bearer <token>` 请求头传递，Token 有效期 24 小时。

---

## 一、公共接口

### 1.1 健康检查

```
GET /api/health
```

**认证**：不需要

**响应示例**：
```json
{
  "status": "healthy",
  "database": "connected",
  "database_engine": "sqlite"
}
```

### 1.2 静态文件访问

```
GET /uploads/<path:filename>
```

**认证**：不需要

**说明**：返回上传目录下的文件（音频等）。

---

## 二、认证模块 `/api/auth`

### 2.1 用户注册

```
POST /api/auth/register
```

**认证**：不需要

**请求体**：
```json
{
  "username": "string (必填)",
  "password": "string (必填)",
  "email": "string (可选)",
  "displayName": "string (可选，默认等于 username)",
  "role": "string (可选，默认 'ADMIN')"
}
```

**响应** `201`：
```json
{
  "message": "注册成功",
  "user": { "id": "m_1", "username": "...", "displayName": "...", "role": "ADMIN" }
}
```

**错误**：`400` 用户名/密码为空、用户名已存在、邮箱已存在

### 2.2 用户登录

```
POST /api/auth/login
```

**认证**：不需要

**请求体**：
```json
{
  "username": "string (必填)",
  "password": "string (必填)"
}
```

**响应** `200`：
```json
{
  "access_token": "JWT token string",
  "user": { "id": "m_1", "username": "..." }
}
```

**错误**：`400` 用户名/密码为空，`401` 用户名或密码错误

### 2.3 获取当前用户信息

```
GET /api/auth/me
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "id": "m_1", "username": "...", "displayName": "...", "email": "...", "role": "ADMIN", "status": "ACTIVE" }
```

### 2.4 用户登出

```
POST /api/auth/logout
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "message": "登出成功" }
```

---

## 三、会议模块 `/api/meetings`

### 3.1 获取会议列表

```
GET /api/meetings
```

**认证**：JWT 必填

**查询参数**：

| 参数 | 类型 | 说明 |
|------|------|------|
| `keyword` | string | 按标题模糊搜索 |
| `sourceType` | string | 来源类型筛选（如 `UPLOAD`、`REALTIME`） |
| `status` | string | 状态筛选（`CREATED`、`UPLOADED`、`TRANSCRIBING`、`COMPLETED`、`FAILED` 等） |
| `date` | string | 按创建日期筛选（`YYYY-MM-DD`） |
| `page` | int | 页码，默认 1 |
| `pageSize` | int | 每页条数，默认 12，最大 100 |

**响应** `200`：
```json
{
  "items": [{ "id": "m_1", "title": "...", "audioFiles": [], "speakerNames": [], "speakerCount": 2 }],
  "page": 1,
  "pageSize": 12,
  "total": 50
}
```

### 3.2 创建会议

```
POST /api/meetings
```

**认证**：JWT 必填

**请求体**：
```json
{
  "title": "string (必填)",
  "description": "string (可选)，也可用 note",
  "status": "string (可选，默认 'CREATED')",
  "sourceType": "string (可选，默认 'UPLOAD'，可选 'REALTIME')",
  "liveSource": "string (可选)",
  "taskType": "string (可选，默认 'REALTIME_SUMMARY')",
  "audioFileName": "string (可选)",
  "audioUrl": "string (可选)",
  "audioDurationSec": "int (可选，默认 0)",
  "isEncrypted": "bool (可选，默认 true)",
  "password": "string (可选，isEncrypted 为 true 时设置访问密码)",
  "requestId": "string (可选)"
}
```

**响应** `201`：会议完整信息（含 audioFiles、speakerNames 等）

### 3.3 获取会议基本信息

```
GET /api/meetings/<meeting_id>
```

**认证**：JWT 必填

**响应** `200`：会议基本信息（含音频文件列表、发言人列表）

### 3.4 获取会议聚合详情

```
GET /api/meetings/<meeting_id>/detail
```

**认证**：JWT 必填

**响应** `200`：会议完整详情，额外包含 `focusSegments`、`transcripts`、`keywords`

```json
{
  "id": "m_1",
  "title": "...",
  "audioFiles": [],
  "focusSegments": [],
  "transcripts": [],
  "keywords": [],
  "speakerNames": [],
  "speakerCount": 2
}
```

### 3.5 更新会议

```
PUT /api/meetings/<meeting_id>
```

**认证**：JWT 必填

**请求体**（均为可选，支持 camelCase 和 snake_case）：
```json
{
  "title": "string",
  "description": "string",
  "note": "string (等价于 description)",
  "status": "string",
  "sourceType": "string",
  "liveSource": "string",
  "taskType": "string",
  "audioFileName": "string",
  "audioUrl": "string",
  "audioDurationSec": "int",
  "connectionStatus": "string",
  "endedAt": "truthy value (设为当前时间)"
}
```

**响应** `200`：更新后的会议信息

### 3.6 验证会议密码

```
POST /api/meetings/<meeting_id>/verify-password
```

**认证**：JWT 必填

**请求体**：
```json
{ "password": "string (必填)" }
```

**响应** `200`：
```json
{ "ok": true, "message": "密码正确" }
```

**错误**：`400` 密码为空，`403` 密码错误

### 3.7 删除会议

```
DELETE /api/meetings/<meeting_id>
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "message": "删除成功" }
```

### 3.8 上传音频文件

```
POST /api/meetings/<meeting_id>/upload-audio
```

**认证**：JWT 必填

**Content-Type**：`multipart/form-data`

**参数**：

| 字段 | 类型 | 说明 |
|------|------|------|
| `file` | File (必填) | 音频文件，支持 mp3/wav/mp4/m4a/aac/flac/ogg/webm |
| `durationSec` | form field (可选) | 音频时长（秒） |

**响应** `201`：
```json
{
  "message": "上传成功",
  "meeting": { "..." },
  "audioFile": { "id": 1, "originalName": "...", "filePath": "..." }
}
```

### 3.9 上传实时录音文件

```
POST /api/meetings/<meeting_id>/upload-realtime-audio
```

**认证**：JWT 必填

**Content-Type**：`multipart/form-data`

**参数**：同 3.8，支持对 webm/ogg 自动转 mp3

**响应** `201`：
```json
{
  "message": "实时录音上传成功",
  "meeting": { "..." },
  "audioFile": { "..." }
}
```

### 3.10 获取音频文件列表

```
GET /api/meetings/<meeting_id>/audio-files
```

**认证**：JWT 必填

**响应** `200`：音频文件数组

### 3.11 开始解析

```
POST /api/meetings/<meeting_id>/start-processing
```

**认证**：JWT 必填

**说明**：触发离线 ASR 转录任务。会议状态变为 `TRANSCRIBING`。

**响应** `200`：
```json
{ "message": "已开始解析", "meeting": { "..." } }
```

**错误**：`400` 未上传音频

### 3.12 恢复会议

```
POST /api/meetings/<meeting_id>/resume
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "message": "会议已恢复", "meeting": { "..." } }
```

### 3.13 结束会议

```
POST /api/meetings/<meeting_id>/end
```

**认证**：JWT 必填

**说明**：状态变为 `COMPLETED`，自动触发总结生成。

**响应** `200`：
```json
{ "message": "会议已结束", "meeting": { "..." } }
```

### 3.14 手动触发总结生成

```
POST /api/meetings/<meeting_id>/generate-summary
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "message": "已触发总结生成", "meeting": { "..." } }
```

### 3.15 获取连接状态

```
GET /api/meetings/<meeting_id>/connection-status
```

**认证**：JWT 必填

**响应** `200`：
```json
{
  "meetingId": "m_1",
  "connectionStatus": "CONNECTED",
  "status": "TRANSCRIBING"
}
```

### 3.16 获取解析/总结状态

```
GET /api/meetings/<meeting_id>/processing-status
```

**认证**：JWT 必填

**响应** `200`：
```json
{
  "meetingId": "m_1",
  "status": "TRANSCRIBING",
  "processingProgress": 50,
  "summaryStatus": "IDLE",
  "errorCode": null,
  "errorMessage": null
}
```

### 3.17 会议问答

```
POST /api/meetings/<meeting_id>/qa
```

**认证**：JWT 必填

**请求体**：
```json
{ "question": "string (必填)" }
```

**响应** `200`：
```json
{ "answer": "AI 回答内容", "provider": "transformers" }
```

**错误**：`400` question 为空，`503` AI 服务不可用

---

## 四、转录模块 `/api/meetings/<meeting_id>/transcripts`

### 4.1 获取转录列表

```
GET /api/meetings/<meeting_id>/transcripts
```

**认证**：JWT 必填

**响应** `200`：转录片段数组，按 `offset_ms` 升序排列

### 4.2 新增转录片段

```
POST /api/meetings/<meeting_id>/transcripts
```

**认证**：JWT 必填

**请求体**：
```json
{
  "content": "string (必填)",
  "speaker": "string (可选)",
  "speakerId": "string (可选)",
  "role": "string (可选)",
  "timestamp": "string (可选)",
  "offsetMs": "int (可选，默认 0)",
  "startMs": "int (可选)",
  "endMs": "int (可选)",
  "isHighlight": "bool (可选，默认 false)"
}
```

**响应** `201`：新增的转录片段

### 4.3 更新转录片段

```
PATCH /api/meetings/<meeting_id>/transcripts/<transcript_id>
```

**认证**：JWT 必填

**请求体**（均为可选）：
```json
{
  "speaker": "string",
  "speakerId": "string",
  "role": "string",
  "timestamp": "string",
  "content": "string",
  "startMs": "int",
  "endMs": "int",
  "offsetMs": "int",
  "isHighlight": "bool"
}
```

**响应** `200`：更新后的转录片段

---

## 五、重点段模块 `/api/meetings/<meeting_id>/focus-segments`

### 5.1 获取重点段列表

```
GET /api/meetings/<meeting_id>/focus-segments
```

**认证**：JWT 必填

**响应** `200`：重点段数组，按 `start_offset_ms` 升序

### 5.2 创建重点段

```
POST /api/meetings/<meeting_id>/focus-segments
```

**认证**：JWT 必填

**请求体**：
```json
{
  "segmentId": "string (可选，自动生成)",
  "startOffsetMs": "int (可选，默认 0)",
  "startClockHm": "string (可选)",
  "createdBy": "string (可选，默认 '管理员')"
}
```

**响应** `201`：新建的重点段

**错误**：`409` 已有进行中的重点段

### 5.3 结束重点段

```
PATCH /api/meetings/<meeting_id>/focus-segments/<segment_id>
```

**认证**：JWT 必填（`segment_id` 为 `segment_code`）

**请求体**：
```json
{
  "endOffsetMs": "int (可选)",
  "endReason": "string (可选，默认 'manual')"
}
```

**响应** `200`：更新后的重点段

---

## 六、关键词模块 `/api/meetings/<meeting_id>/keywords`

### 6.1 获取关键词列表

```
GET /api/meetings/<meeting_id>/keywords
```

**认证**：JWT 必填

**响应** `200`：关键词数组，按权重降序

### 6.2 批量写入关键词

```
POST /api/meetings/<meeting_id>/keywords
```

**认证**：JWT 必填

**请求体**：
```json
{
  "keywords": [
    { "keyword": "string", "weight": 0.9, "isFocus": true }
  ]
}
```

**响应** `200`：替换后的关键词数组

---

## 七、会议总结模块 `/api/meetings/<meeting_id>/summary`

### 7.1 获取总结

```
GET /api/meetings/<meeting_id>/summary
```

**认证**：JWT 必填

**查询参数**：`mode` - `all`（默认）或 `focus`

**响应** `200`：
```json
{
  "meetingId": "m_1",
  "mode": "all",
  "topic": "会议主题",
  "conclusions": ["结论1", "结论2"],
  "decisions": ["决策1"],
  "todos": [{ "title": "待办", "owner": "张三", "deadline": "2026-04-01" }],
  "summaryStatus": "COMPLETED",
  "updatedAt": "2026-03-24T10:00:00"
}
```

### 7.2 更新总结

```
PUT /api/meetings/<meeting_id>/summary
```

**认证**：JWT 必填

**请求体**：
```json
{
  "mode": "all | focus (可选，默认 all)",
  "topic": "string (可选)",
  "conclusions": ["string"],
  "decisions": ["string"],
  "todos": [{ "title": "string", "owner": "string", "deadline": "string" }]
}
```

**响应** `200`：更新后的总结

---

## 八、待办推送 `/api/meetings/<meeting_id>/todos/push`

```
POST /api/meetings/<meeting_id>/todos/push
```

**认证**：JWT 必填

**请求体**：
```json
{
  "channel": "wechat | dingtalk (可选，默认 wechat)",
  "todos": [
    { "title": "string (必填)", "owner": "string", "deadline": "string", "description": "string" }
  ]
}
```

**响应** `200`：
```json
{
  "ok": true,
  "meetingId": "m_1",
  "channel": "wechat",
  "pushedCount": 3,
  "message": "已推送 3 条待办到企业微信"
}
```

---

## 九、模型健康 & 声纹 & 渠道配置

### 9.1 模型健康检查

```
GET /api/meetings/model-health
```

**认证**：JWT 必填

**响应** `200`：各模型服务健康状态

### 9.2 获取声纹设置

```
GET /api/meetings/voiceprint/settings
```

**认证**：JWT 必填

**响应** `200`：
```json
{
  "autoLabelEnabled": true,
  "syncLabelsEnabled": true,
  "sampleCount": 2
}
```

### 9.3 更新声纹设置

```
PUT /api/meetings/voiceprint/settings
```

**认证**：JWT 必填

**请求体**（均可选）：
```json
{
  "autoLabelEnabled": true,
  "syncLabelsEnabled": true,
  "sampleCount": 2,
  "refreshSampleAt": true
}
```

### 9.4 获取渠道配置

```
GET /api/meetings/channel-config/<channel>
```

**认证**：JWT 必填，`channel` 支持 `wechat` / `dingtalk`

### 9.5 保存渠道配置

```
PUT /api/meetings/channel-config/<channel>
```

**认证**：JWT 必填

**请求体**：
```json
{
  "appKey": "string (必填)",
  "appSecret": "string (必填)",
  "enabled": true
}
```

### 9.6 测试渠道配置

```
POST /api/meetings/channel-config/<channel>/test
```

**认证**：JWT 必填

**响应** `200`：
```json
{ "ok": true, "channel": "wechat", "message": "企业微信连接测试通过", "testedAt": "..." }
```

---

## 十、模型管理模块 `/api/models`

### 10.1 确保实时 ASR 可用

```
POST /api/models/realtime/ensure
```

**认证**：JWT 必填

**说明**：确保 Qwen3-ASR + FunASR 就绪

**响应** `200`：
```json
{ "success": true }
```

### 10.2 确保离线 ASR 可用

```
POST /api/models/offline/ensure
```

**认证**：JWT 必填

### 10.3 确保总结模型可用

```
POST /api/models/summary/ensure
```

**认证**：JWT 必填

### 10.4 获取模型运行状态

```
GET /api/models/status
```

**认证**：JWT 必填

**响应** `200`：当前各模型进程的运行状态

---

## 十一、WebSocket 实时转录

```
WebSocket /ws/meetings/<meeting_id>/realtime?token=<JWT_TOKEN>
```

**认证**：通过 URL 查询参数 `token` 传递 JWT（不通过 Authorization 头）

**交互流程**：

1. **连接成功**，服务端发送：
```json
{ "type": "ready", "meetingId": "m_1", "status": "TRANSCRIBING" }
```

2. **客户端发送音频 chunk**：二进制数据（WebM/OGG/WAV 等）

3. **服务端返回部分转录草稿**（前端不直接展示该文本，仅作为实时处理信令）：
```json
{ "type": "partial_transcript", "text": "正在识别的文本", "provider": "local", "chunkCount": 10 }
```

4. **服务端返回 FunASR 成段转录**（新增段落，前端可展示）：
```json
{ "type": "final_transcript", "data": { "id": "tr_1", "content": "...", "speaker": "发言人A" }, "updateSource": "funasr_final" }
```

5. **服务端更新已有转录**：
```json
{ "type": "transcript_update", "data": { "id": "tr_1", "content": "Qwen3 整段修正后内容" }, "updateSource": "qwen_final", "replaceContent": true }
```
   - `replaceContent: true`：前端整段替换正文，如 `funasr_append`、`qwen_final`。
   - `replaceContent: false`：前端只同步说话人、角色、重点等元数据，不覆盖正文。

6. **关键词更新**：
```json
{ "type": "keyword_update", "data": [{ "keyword": "...", "weight": 0.9, "is_focus": false }] }
```

7. **客户端发送 JSON 消息**：
   - `{ "type": "ping" }` → 服务端回复 `{ "type": "pong" }`
   - `{ "type": "end" }` → 服务端回复 `{ "type": "session_closed", "audioBytes": 12345, "chunkCount": 100 }` 并断开

**错误消息**：
```json
{ "type": "error", "message": "未授权访问 / 会议ID非法 / 会议不存在" }
```

---

## 十二、模型网关（独立服务，端口 `8787`）

### 12.1 实时 ASR

```
POST /asr/realtime
```

**请求体**：
```json
{
  "audio_base64": "base64 编码的音频数据",
  "format": "wav | webm | ogg (默认 wav)"
}
```

**响应** `200`：
```json
{ "text": "识别文本", "provider": "local", "is_mock": false }
```

### 12.2 离线 ASR

```
POST /asr/offline
```

**请求体**：
```json
{
  "audio_base64": "base64 编码的音频数据",
  "format": "wav | mp3 | m4a ...",
  "meeting_title": "string"
}
```

**响应** `200`：
```json
{
  "segments": [
    { "content": "...", "start_ms": 0, "end_ms": 3000, "speaker_id": "spk_0", "speaker": "发言人A" }
  ],
  "provider": "local",
  "is_mock": false
}
```

### 12.3 会议总结

```
POST /summary
```

**请求体**：
```json
{
  "title": "string",
  "transcripts": [{ "content": "...", "speaker": "..." }],
  "focusSegments": []
}
```

**响应** `200`：
```json
{
  "all": { "topic": "...", "conclusions": [], "decisions": [], "todos": [] },
  "focus": null,
  "provider": "local",
  "is_mock": false
}
```

### 12.4 网关健康检查

```
GET /health
```

**响应** `200`：
```json
{ "status": "ok", "service": "gateway" }
```

---

## 十三、FunASR 服务（独立服务，端口 `10095`）

### 13.1 离线 ASR

```
POST /asr/offline
```

**请求体**：
```json
{
  "audio_base64": "base64 音频 (与 audio_url 二选一)",
  "audio_url": "string (可选)",
  "meeting_title": "string",
  "format": "wav (默认)"
}
```

**响应** `200`：
```json
{
  "segments": [
    { "content": "文本", "start_ms": 0, "end_ms": 3000, "speaker_id": "spk_0", "speaker": "发言人A", "offset_ms": 0, "timestamp": "00:00" }
  ],
  "provider": "local",
  "is_mock": false
}
```

### 13.2 说话人分离

```
POST /diarize
```

**请求体**：
```json
{
  "audio_base64": "base64 音频 (必填)",
  "window_duration_ms": 30000
}
```

**响应** `200`：同 13.1 格式的 segments 数组

### 13.3 健康检查

```
GET /health
```

**响应** `200`：
```json
{ "status": "ok", "model": "paraformer-vad-punc" }
```

---

## 十四、总结服务（独立服务，端口 `8001`）

### 14.1 会议总结

```
POST /summary
```

**请求体**：同 12.3

**响应** `200`：
```json
{
  "all": { "topic": "...", "conclusions": [], "decisions": [], "todos": [] },
  "focus": null,
  "provider": "transformers",
  "is_mock": false
}
```

### 14.2 会议问答

```
POST /qa
```

**请求体**：
```json
{
  "question": "string (必填)",
  "transcripts": [{ "content": "...", "speaker": "..." }]
}
```

**响应** `200`：
```json
{ "answer": "回答内容", "provider": "transformers" }
```

### 14.3 健康检查

```
GET /health
```

**响应** `200`：
```json
{ "status": "ok", "backend": "transformers" }
```

### 14.4 GPU 信息

```
GET /gpu_info
```

**响应** `200`：
```json
{
  "status": "ok",
  "gpu": {
    "cuda_available": true,
    "device_count": 1,
    "devices": [{ "index": 0, "name": "...", "allocated_gb": 2.5, "reserved_gb": 3.0 }]
  }
}
```

---

## 接口统计

| 模块 | 接口数 |
|------|--------|
| 公共 | 2 |
| 认证 | 4 |
| 会议核心 | 12 |
| 转录 | 3 |
| 重点段 | 3 |
| 关键词 | 2 |
| 总结 | 2 |
| 待办推送 | 1 |
| 声纹/渠道/模型健康 | 6 |
| 模型管理 | 4 |
| WebSocket | 1 |
| 网关（独立） | 4 |
| FunASR（独立） | 3 |
| 总结服务（独立） | 4 |
| **总计** | **51** |
