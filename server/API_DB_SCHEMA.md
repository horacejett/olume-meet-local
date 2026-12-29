# 后端接口与数据库结构（完整版）

## 1. 鉴权接口

### 1.1 注册

- `POST /api/auth/register`
- 请求字段：
  - `username` string 必填
  - `password` string 必填
  - `email` string 可选
  - `displayName` string 可选
  - `role` string 可选（默认 `ADMIN`）

### 1.2 登录

- `POST /api/auth/login`
- 请求字段：
  - `username` string 必填
  - `password` string 必填
- 返回字段：
  - `access_token` string
  - `user` object

### 1.3 当前用户

- `GET /api/auth/me`
- Header: `Authorization: Bearer <token>`

### 1.4 微信小程序 + 盒子签名登录

- `POST /api/auth/miniapp-box-login`
- 仅限小程序端；PC 仍走 `1.2 用户登录`
- 前置：小程序调第三方授权服务拿到 `{ boxUrl, boxUuid, phone, timestamp, signature }`
  后用 `boxUrl` 替换 BASE_URL 再调本接口（见 `docs/WECHAT_BOX_AUTH_API.md`）
- 请求字段：
  - `boxUuid` string 必填
  - `phone` string 必填
  - `timestamp` number 必填（秒级 Unix）
  - `signature` string 必填（HMAC-SHA256 hex）
- 签名算法：`secret = BOX_UUID`，`message = ${timestamp}${phone}${secret}`，`signature = hex(HMAC_SHA256(message, secret))`
- 返回字段：
  - `access_token` string（JWT，附带 `client_type='MINIAPP'`）
  - `user` object
- 错误码（`{ error, code }` 结构）：
  - `400 PARAM_MISSING` 参数不完整
  - `401 BOX_MISMATCH` 盒子标识不匹配
  - `401 SIGN_INVALID` 签名无效
  - `401 SIGN_EXPIRED` 签名已过期
  - `409 PHONE_CONFLICT` 手机号已绑定其他账号

### 1.5 登出

- `POST /api/auth/logout`
- Header: `Authorization: Bearer <token>`
- 说明：将当前 token 写入黑名单（`token_blocklist`）

---

## 2. 会议接口

### 2.1 会议列表

- `GET /api/meetings`
- Query:
  - `keyword` string
  - `sourceType` string
  - `status` string
  - `date` string (`YYYY-MM-DD`)
  - `page` number
  - `pageSize` number

### 2.2 创建会议

- `POST /api/meetings`
- 请求字段：
  - `title` string 必填
  - `description`/`note` string 可选
  - `status` string 可选
  - `source_type`/`sourceType` string 可选（`UPLOAD`/`REALTIME`）
  - `live_source`/`liveSource` string 可选（`webrtc`/`mic`/`bridge`）
  - `task_type`/`taskType` string 可选（`REALTIME_SUMMARY`/`TRANSCRIPT_ONLY`/`BUSINESS`/`DIALECT`）
  - `audio_file_name`/`audioFileName` string 可选
  - `audio_url`/`audioUrl` string 可选
  - `audio_duration_sec`/`audioDurationSec` number 可选
  - `isEncrypted` boolean 可选
  - `requestId` string 可选

### 2.3 会议基础详情

- `GET /api/meetings/{meeting_id}`

### 2.4 会议聚合详情（用于详情页）

- `GET /api/meetings/{meeting_id}/detail`
- 包含：
  - meeting 基础信息
  - `audioFiles`
  - `focusSegments`
  - `transcripts`
  - `keywords`

### 2.5 更新会议

- `PUT /api/meetings/{meeting_id}`

### 2.6 删除会议

- `DELETE /api/meetings/{meeting_id}`

### 2.7 上传音频

- `POST /api/meetings/{meeting_id}/upload-audio`
- Content-Type: `multipart/form-data`
- 字段：
  - `file` 文件必填
  - `durationSec` number 可选

### 2.8 音频列表

- `GET /api/meetings/{meeting_id}/audio-files`

### 2.9 开始解析

- `POST /api/meetings/{meeting_id}/start-processing`

### 2.10 连接状态

- `GET /api/meetings/{meeting_id}/connection-status`

### 2.11 恢复会议

- `POST /api/meetings/{meeting_id}/resume`

### 2.12 结束会议

- `POST /api/meetings/{meeting_id}/end`

---

## 3. 转录/重点/关键词/总结接口

### 3.1 转录

- `GET /api/meetings/{meeting_id}/transcripts`
- `POST /api/meetings/{meeting_id}/transcripts`
  - `speaker` string
  - `role` string
  - `content` string 必填
  - `timestamp` string
  - `offsetMs` number
  - `startMs` number
  - `endMs` number
  - `isHighlight` boolean
- `PATCH /api/meetings/{meeting_id}/transcripts/{transcript_id}`
  - 支持编辑 `speaker/speakerId/role/timestamp/content/startMs/endMs/offsetMs/isHighlight`

### 3.2 重点段

- `GET /api/meetings/{meeting_id}/focus-segments`
- `POST /api/meetings/{meeting_id}/focus-segments`
  - `segmentId` string 可选（不传后端自动生成）
  - `startOffsetMs` number
  - `startClockHm` string
  - `createdBy` string
- `PATCH /api/meetings/{meeting_id}/focus-segments/{segment_id}`
  - `endOffsetMs` number
  - `endReason` string (`manual`/`meetingEnded`)

### 3.3 关键词

- `GET /api/meetings/{meeting_id}/keywords`
- `POST /api/meetings/{meeting_id}/keywords`
  - `keywords` array
    - `keyword` string
    - `weight` number
    - `isFocus` boolean

### 3.4 总结

- `GET /api/meetings/{meeting_id}/summary?mode=all|focus`
- `PUT /api/meetings/{meeting_id}/summary`
  - `mode` string (`all`/`focus`)
  - `topic` string
  - `conclusions` array
  - `decisions` array
  - `todos` array
- `POST /api/meetings/{meeting_id}/generate-summary`
- `POST /api/meetings/{meeting_id}/todos/push`
  - `channel` string (`wechat`/`dingtalk`)
  - `todos` array（至少一条）
    - `title` string 必填
    - `owner` string 可选
    - `deadline` string 可选
    - `description` string 可选

### 3.5 声纹设置

- `GET /api/meetings/voiceprint/settings`
- `PUT /api/meetings/voiceprint/settings`
  - `autoLabelEnabled` boolean
  - `syncLabelsEnabled` boolean
  - `sampleCount` number 可选
  - `refreshSampleAt` boolean 可选

### 3.6 渠道管理

- `GET /api/meetings/channel-config/{channel}`
  - `channel`: `wechat`/`dingtalk`
- `PUT /api/meetings/channel-config/{channel}`
  - `appKey` string
  - `appSecret` string
  - `enabled` boolean 可选
- `POST /api/meetings/channel-config/{channel}/test`

---

## 4. 数据库表结构（SQLAlchemy 对照）

## 4.1 users

- `id` PK
- `username` varchar(64) unique index
- `password_hash` varchar(256)
- `email` varchar(120) unique nullable
- `display_name` varchar(64) nullable
- `role` varchar(32) default `ADMIN`
- `status` varchar(16) default `ACTIVE`
- `last_login_at` datetime nullable
- `created_at` datetime
- `updated_at` datetime

## 4.2 token_blocklist

- `id` PK
- `jti` varchar(128) unique index
- `token_type` varchar(16)
- `user_id` FK -> users.id
- `created_at` datetime

## 4.3 meetings

- `id` PK
- `user_id` FK -> users.id index
- `title` varchar(256)
- `description` text nullable
- `status` varchar(32) default `CREATED`
- `source_type` varchar(32) default `UPLOAD`
- `live_source` varchar(32) nullable
- `task_type` varchar(32) default `REALTIME_SUMMARY`
- `audio_file_name` varchar(512) nullable
- `audio_url` varchar(1024) nullable
- `audio_duration_sec` int default 0
- `transcript_count` int default 0
- `focus_segment_count` int default 0
- `is_encrypted` bool default true
- `connection_status` varchar(16) default `CONNECTED`
- `started_at` datetime nullable
- `ended_at` datetime nullable
- `error_code` varchar(64) nullable
- `error_message` text nullable
- `request_id` varchar(128) nullable
- `created_at` datetime
- `updated_at` datetime

## 4.4 audio_files

- `id` PK
- `meeting_id` FK -> meetings.id index
- `original_name` varchar(512)
- `stored_name` varchar(512)
- `file_path` varchar(1024)
- `mime_type` varchar(128) nullable
- `size_bytes` bigint
- `duration_sec` int
- `created_at` datetime

## 4.5 transcript_segments

- `id` PK
- `meeting_id` FK -> meetings.id index
- `speaker` varchar(64) nullable
- `role` varchar(64) nullable
- `content` text
- `timestamp_label` varchar(16) nullable
- `offset_ms` int
- `start_ms` int
- `end_ms` int
- `speaker_id` varchar(64) nullable
- `is_highlight` bool
- `created_at` datetime

## 4.6 focus_segments

- `id` PK
- `meeting_id` FK -> meetings.id index
- `segment_code` varchar(64) unique index
- `start_offset_ms` int
- `end_offset_ms` int nullable
- `start_clock_hm` varchar(8) nullable
- `end_reason` varchar(32) nullable
- `created_by` varchar(64) nullable
- `created_at` datetime
- `ended_at` datetime nullable

## 4.7 meeting_keywords

- `id` PK
- `meeting_id` FK -> meetings.id index
- `keyword` varchar(128) index
- `weight` float
- `is_focus` bool
- `created_at` datetime

## 4.8 meeting_summaries

- `id` PK
- `meeting_id` FK -> meetings.id index
- `mode` varchar(16) (`all`/`focus`)
- `topic` varchar(512) nullable
- `conclusions` text（JSON 字符串）
- `decisions` text（JSON 字符串）
- `todos` text（JSON 字符串）
- `updated_at` datetime

## 4.9 channel_configs

- `id` PK
- `user_id` FK -> users.id index
- `channel` varchar(32) index（`wechat`/`dingtalk`）
- `app_key` varchar(256) nullable
- `app_secret` varchar(512) nullable
- `enabled` bool
- `tested_at` datetime nullable
- `created_at` datetime
- `updated_at` datetime

## 4.10 voiceprint_settings

- `id` PK
- `user_id` FK -> users.id unique index
- `auto_label_enabled` bool
- `sync_labels_enabled` bool
- `sample_count` int
- `last_sample_at` datetime nullable
- `updated_at` datetime
