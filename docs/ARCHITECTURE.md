# AI Recording 会议助手 - 完整项目架构

> 版本：v5.1 · 更新日期：2026-05-16 · 维护范围：会议助手（PC 端 + 移动端 H5 / 小程序 + 后端 + 模型服务）
>
> 部署变更：2026-05-16 起，所有服务统一部署在 x86 云桌面（单节点），Jetson 已下线。

本文档基于仓库实际代码梳理，覆盖会议助手主体（不含 B 端管理后台 `cool-admin-*`）。所有端口、函数名、状态机字段与 [`server/`](../server)、[`client/`](../client)、[`client_mobile/`](../client_mobile)、根目录启动脚本一一对齐。B 端管理后台另见 [`cool-admin-midway/README.md`](../cool-admin-midway/README.md) 与 [`cool-admin-vue/README.md`](../cool-admin-vue/README.md)。

---

## 目录

1. [项目总览](#1-项目总览)
2. [服务拓扑与端口](#2-服务拓扑与端口)
3. [代码目录结构](#3-代码目录结构)
4. [数据模型与状态机](#4-数据模型与状态机)
5. [认证与安全](#5-认证与安全)
6. [核心链路 A：实时会议（WebSocket）](#6-核心链路-a实时会议websocket)
7. [核心链路 B：离线导入会议](#7-核心链路-b离线导入会议)
8. [核心链路 C：总结生成](#8-核心链路-c总结生成)
9. [辅助链路 D：focus 边界精修](#9-辅助链路-dfocus-边界精修)
10. [辅助链路 E：实时录音 refine 重跑](#10-辅助链路-e实时录音-refine-重跑)
11. [模型治理](#11-模型治理)
12. [启动与运行](#12-启动与运行)
13. [客户端架构](#13-客户端架构)
14. [配置与环境变量速查](#14-配置与环境变量速查)
15. [运维与常见陷阱](#15-运维与常见陷阱)
16. [延伸阅读](#16-延伸阅读)

---

## 1. 项目总览

AI Recording 会议助手是一套**完全本地化**的会议转录与纪要系统，覆盖**实时录音**与**离线导入**两条主链路，并在线生成结构化纪要（主题 / 结论 / 决策 / 待办）。系统不依赖任何公有云 LLM/ASR，全部模型在本地 GPU 上运行。

### 1.1 子项目矩阵

| 子项目 | 路径 | 技术栈 | 角色 |
|---|---|---|---|
| PC 端前端 | [`client/`](../client) | React 18 + Vite 5 + TypeScript + Tailwind 3 + axios + react-router-dom 6 | 桌面浏览器主入口，含实时录音、导入、纪要、声纹、设置 |
| 移动端 | [`client_mobile/`](../client_mobile) | uni-app 3 + Vue 3 + Vite 5 | 同时编译 H5（`dev:h5`）与微信小程序（`dev:mp-weixin`） |
| 业务后端 | [`server/`](../server) | Flask 3 + Flask-Sock + Flask-SQLAlchemy + Flask-JWT-Extended + SQLite | REST + WebSocket，业务编排、JWT 鉴权、数据持久化、任务队列 |
| 模型网关 | [`server/gateway/`](../server/gateway) | Flask（独立进程） | 统一对外暴露 `/asr/realtime`、`/asr/offline`、`/asr/align`、`/summary` |
| FunASR 服务 | [`server/model_services/funasr_server.py`](../server/model_services/funasr_server.py) | `funasr.AutoModel` + ModelScope | 离线 ASR + VAD + 标点 + cam++ 说话人 |
| ForcedAligner 服务 | [`server/model_services/aligner_server.py`](../server/model_services/aligner_server.py) | `Qwen3ForcedAligner` | 实时链路里的句级 / 词级时间戳强制对齐 |
| 总结服务 | [`server/model_services/summary_server.py`](../server/model_services/summary_server.py) | `transformers` + Qwen3.5-4B | 本地 LLM 推理，输出 JSON 结构化纪要 |
| Qwen3-ASR | `qwen-asr-serve`（venv 内安装） | vLLM | OpenAI 兼容 `chat/completions` 流式实时 ASR |

### 1.2 功能边界

- **实时会议**：浏览器麦克风采集 → WebSocket → 流式 ASR（Qwen3-ASR / vLLM）→ 异步对齐 + 说话人分离 → 写库 + 前端实时下发。
- **离线会议**：用户上传 mp3 / wav / m4a / mp4 等 → FunASR 一体化（VAD + paraformer-zh-diar）→ 写库 → 自动总结。
- **会议总结**：分块送 Qwen3.5-4B → 合并 → 同时支持 `mode=all` 与 `mode=focus` 双视角。
- **重点段落（focus）**：实时打点、离线音频回看后再用 ffmpeg + 离线 ASR 精修起止边界。
- **refine 重跑**：实时会议结束后自动用离线 pipeline 整段重跑覆盖近似稿。
- **声纹识别**：跨会议匹配说话人，用户可注册说话人样本与命名映射。

---

## 2. 服务拓扑与端口

> 2026-05-13 实时链路重构后：实时 ASR 已从 Qwen3-ASR vLLM **迁移到 FunASR
> paraformer-zh-streaming**（CIF 架构，物理上不会复读）。Qwen3-ASR vLLM 仅在
> `OFFLINE_ASR_USE_QWEN=1` 离线混合模式下使用；网关的 `/asr/realtime` 路由
> 已下线。

```mermaid
flowchart LR
    subgraph Browser["浏览器 / 小程序"]
        PC["client (5173)"]
        H5["client_mobile (5173)"]
        MP["微信小程序"]
    end

    subgraph Backend["业务后端"]
        Flask["Flask 9527<br/>routes + WS + task_runner"]
        SQLite[("SQLite<br/>meeting_assistant.db")]
        Upload[("uploads/<br/>本地音频")]
    end

    subgraph Gateway["模型网关 8787 (gateway/app.py)"]
        GW["HTTP 转发<br/>/asr/offline /asr/align<br/>/summary /health"]
    end

    subgraph Models["本地模型进程"]
        Qwen["Qwen3-ASR vLLM<br/>8000<br/>(仅离线混合模式)"]
        Funasr["FunASR 10095<br/>实时 streaming + 离线<br/>+ ct-punc + cam++"]
        Aligner["ForcedAligner<br/>10096"]
        Summary["Qwen3.5-4B (transformers)<br/>8001"]
    end

    PC -->|"REST /api/*"| Flask
    PC -->|"WS /ws/meetings/:id/realtime?token="| Flask
    H5 -->|"REST + WS"| Flask
    MP -->|"REST + WS"| Flask

    Flask -->|"WS /ws/asr/streaming<br/>实时 ASR 长连接，直连"| Funasr
    Flask -->|"HTTP POST /diarize<br/>说话人分离"| Funasr
    Flask -->|"HTTP POST /punctuate<br/>实时标点"| Funasr
    Flask -->|"HTTP POST /align<br/>(可选) 时间戳对齐"| Aligner
    Flask -->|"HTTP POST /asr/offline"| GW
    Flask -->|"HTTP POST /summary"| GW

    GW -->|"LOCAL_OFFLINE_ASR_ENDPOINT"| Funasr
    GW -->|"FORCED_ALIGNER_ENDPOINT"| Aligner
    GW -->|"LOCAL_SUMMARY_ENDPOINT"| Summary

    Funasr -.->|"OFFLINE_ASR_USE_QWEN=1<br/>/v1/audio/transcriptions"| Qwen

    Flask --- SQLite
    Flask --- Upload
```

### 2.1 核心进程一览

| 进程 | 默认端口 | 启动方式 | 关键代码 |
|---|---|---|---|
| 前端开发服务 (PC) | 5173 | `cd client && npm run dev` | [client/vite.config.ts](../client/vite.config.ts) |
| 移动端 H5 | 5173 | `cd client_mobile && npm run dev:h5` | [client_mobile/package.json](../client_mobile/package.json) |
| Flask 后端 | 9527 | `python run.py` 或 `start.sh app` | [server/run.py](../server/run.py), [server/app.py](../server/app.py) |
| 模型网关 | 8787 | `python -c "from gateway.app import app; app.run(..., port=8787)"` | [server/gateway/app.py](../server/gateway/app.py) |
| Qwen3-ASR (vLLM) | 8000 | `venv/bin/qwen-asr-serve Qwen/Qwen3-ASR-1.7B`（仅 `OFFLINE_ASR_USE_QWEN=1` 时启动） | [start.sh](../start.sh) |
| FunASR (实时 streaming + 离线 + 标点 + 说话人) | 10095 | `python -m model_services.funasr_server` | [server/model_services/funasr_server.py](../server/model_services/funasr_server.py) |
| ForcedAligner | 10096 | `python model_services/aligner_server.py` | [server/model_services/aligner_server.py](../server/model_services/aligner_server.py) |
| 总结服务 | 8001 | `python -m model_services.summary_server`（独立 venv） | [server/model_services/summary_server.py](../server/model_services/summary_server.py) |

> 端口冲突警告：总结服务 **8001** 与 B 端管理后台 `cool-admin-midway` 默认端口相同。同机部署时必须改其中之一。

### 2.2 协议矩阵

| 链路 | 协议 | 直连 / 经网关 | 说明 |
|---|---|---|---|
| 浏览器 ↔ 后端业务 API | HTTP/JSON | — | `axios` + `JWT Bearer` |
| 浏览器 ↔ 后端 WebSocket | WS（二进制 + JSON） | — | token 走 URL `?token=`，二进制帧为音频 |
| 后端 ↔ FunASR streaming `/ws/asr/streaming` | **WebSocket（长连接）** | **直连 10095** | 整个会议共享一条连接 + 服务端 cache，按 chunk_size 切片送 PCM；返回 partial / final 文本帧 |
| 后端 ↔ FunASR `/diarize` | HTTP/JSON | **直连 10095** | base64 音频 + 窗口元数据 |
| 后端 ↔ FunASR `/punctuate` | HTTP/JSON | **直连 10095** | 实时写库前补中文句末标点 |
| 后端 ↔ ForcedAligner `/align` | HTTP/JSON | **直连 10096** | base64 音频 + 文本组合 |
| 后端 ↔ FunASR 离线 | HTTP/JSON | 经网关 8787 `/asr/offline` | 长音频整文件交付 |
| 后端 ↔ 总结服务 | HTTP/JSON | 经网关 8787 `/summary` 或直连 8001 | `.env` 二选一 |
| FunASR 离线 ↔ Qwen3-ASR | HTTP/JSON | **直连 8000** | 仅 `OFFLINE_ASR_USE_QWEN=1` 时调用 `/v1/audio/transcriptions` |

---

## 3. 代码目录结构

### 3.1 后端 `server/`

| 路径 | 职责 |
|---|---|
| [`app.py`](../server/app.py) | `create_app()` 工厂、CORS、JWT、Sock 初始化、`_ensure_legacy_columns()` 轻量迁移；`/api/health` 与 `/uploads/<path>` |
| [`run.py`](../server/run.py) | 监听 9527，仅 4 行 |
| [`config.py`](../server/config.py) | `.env` 读取、SQLite URI、JWT 过期 24h、`JWT_TOKEN_LOCATION = ['headers']` |
| [`extensions.py`](../server/extensions.py) | `db = SQLAlchemy()` / `sock = Sock()` 单例 |
| `routes/` | `auth.py`（注册/登录/微信小程序 phoneLogin/me/logout）、`meetings.py`（业务主入口）、`models.py`（实时/离线/总结 ensure）、`realtime_ws.py`（`@sock.route('/ws/meetings/<id>/realtime')`） |
| `services/` | `realtime_asr.py`（vLLM SSE 客户端 + ffmpeg 转 WAV 工具）、`realtime_speaker.py`（FunASR `/diarize` 客户端 + 声纹匹配 + canonical EMA 更新）、`realtime_punc.py`（FunASR `/punctuate` 客户端，实时标点恢复）、`realtime_commit.py`（合并写库判定）、`realtime_clock.py`（focus 时钟解析）、`forced_aligner.py`（ForcedAligner 客户端 + 切分）、`offline_asr.py`（HTTP 离线 ASR 客户端）、`summary_provider.py`（分块 + 合并）、`mock_ai.py`（`chunk_transcripts` / `merge_chunk_summaries` / `build_keywords`，纯算法）、`task_runner.py`（线程池：offline / refine / summary）、`focus_boundary.py`（边界精修与重叠计算）、`meeting_finalize.py`（结束/开始解析的决策器）、`model_controller.py`（`subprocess.Popen` 拉起模型）、`model_health.py`（四类能力探活）、`speaker_profile_match.py`（声纹库匹配） |
| `models/` | 12 张 SQLAlchemy 表：`user.py` / `token_blocklist.py` / `meeting.py` / `audio_file.py` / `transcript_segment.py` / `transcript_segment_history.py` / `focus_segment.py` / `meeting_speaker.py` / `meeting_keyword.py` / `meeting_summary.py` / `channel_config.py` / `voiceprint_setting.py`（含 `VoiceprintSetting` + `SpeakerProfile`） |
| `gateway/` | `app.py`（独立 Flask 网关）、`run.py`（开发态启动） |
| `model_services/` | `funasr_server.py`、`aligner_server.py`、`summary_server.py` 三个独立 Flask 进程 |
| `utils/` | `timezone.py`（统一北京时区 `now_china()`）、`uploadcos.py`（腾讯云 COS，可选） |
| `logs/` | `gateway.log` / `backend.log` / `client.log` / `qwen_asr.log` / `funasr.log` / `aligner.log` / `summary.log` |
| `tests/` | pytest 用例 |

### 3.2 前端 `client/src/`

| 路径 | 内容 |
|---|---|
| `main.tsx` | `BrowserRouter` 包裹 `App`，挂载 `#root` |
| `App.tsx` | 路由表 + `RequireAuth` 守卫 + 退出登录浮按钮 |
| `pages/` | `HomePage` / `MeetingsPage` / `RealtimePage` / `SummaryPage` / `ImportPage` / `InterruptedPage` / `VoiceprintPage` / `LoginPage` / `RegisterPage` |
| `services/api.ts` | axios 实例 + JWT 拦截器 + 401 跳登录 + `buildRealtimeWsUrl()` + 全部业务 API |
| `components/ExportPreview.tsx` | 导出预览模态 |
| `utils/exportUtils.ts` | docx / png / xmind 三种导出格式 |
| `index.css` | 玻璃拟物、渐变背景、动画等大量全局样式 |

### 3.3 移动端 `client_mobile/`

uni-app 3.0 标准结构：`src/pages/` 下页面、`pages.json` 配置；通过 `npm run dev:h5` 与 `npm run dev:mp-weixin` 同源编译。复用同一套 9527 后端 API 与 WebSocket。

---

## 4. 数据模型与状态机

### 4.1 ER 关系

```mermaid
erDiagram
    USERS ||--o{ MEETINGS : owns
    USERS ||--o{ TOKEN_BLOCKLIST : revokes
    USERS ||--o{ CHANNEL_CONFIGS : configures
    USERS ||--|| VOICEPRINT_SETTINGS : has
    USERS ||--o{ SPEAKER_PROFILES : registers

    MEETINGS ||--o{ AUDIO_FILES : contains
    MEETINGS ||--o{ TRANSCRIPT_SEGMENTS : has
    MEETINGS ||--o{ TRANSCRIPT_SEGMENT_HISTORY : snapshots
    MEETINGS ||--o{ FOCUS_SEGMENTS : marks
    MEETINGS ||--o{ MEETING_KEYWORDS : extracts
    MEETINGS ||--o{ MEETING_SUMMARIES : outputs
    MEETINGS ||--o{ MEETING_SPEAKERS : indexes

    MEETINGS {
        int id PK
        int user_id FK
        string title
        string status "CREATED/UPLOADED/TRANSCRIBING/COMPLETED/FAILED"
        string source_type "UPLOAD/REALTIME"
        string live_source "webrtc/mic/bridge"
        string task_type "REALTIME_SUMMARY/TRANSCRIPT_ONLY/BUSINESS/DIALECT"
        string summary_status "IDLE/GENERATING/COMPLETED/FAILED"
        string refine_status "IDLE/PENDING/RUNNING/COMPLETED/FAILED"
        string connection_status "CONNECTED/INTERRUPTED"
        bool is_encrypted
        string password_hash
        int processing_progress
        int transcript_count
        int focus_segment_count
    }

    TRANSCRIPT_SEGMENTS {
        int id PK
        int meeting_id FK
        string speaker
        string speaker_id
        text content
        string timestamp_label
        int offset_ms
        int start_ms
        int end_ms
        int source_chunk_key
        bool is_highlight
    }

    FOCUS_SEGMENTS {
        int id PK
        int meeting_id FK
        string segment_code "UNIQUE"
        int start_offset_ms
        int end_offset_ms
        int raw_start_offset_ms
        int raw_end_offset_ms
        string boundary_status "raw/pending_full_audio/refined"
        string boundary_source
        string end_reason
        string start_clock_hm
        string created_by
    }

    MEETING_SPEAKERS {
        int meeting_id
        string speaker_id
        string display_name
        blob embedding
    }

    SPEAKER_PROFILES {
        int id PK
        int user_id FK
        string name
        blob embedding
    }

    MEETING_SUMMARIES {
        int meeting_id FK
        string mode "all/focus"
        text topic
        text conclusions
        text decisions
        text todos
    }
```

> 表结构来源：[server/models/](../server/models)。`embedding` 为说话人特征向量；`is_encrypted=true` 表示会议受密码保护，前端在 `MeetingsPage` 用 `sessionStorage.verified_meetings` 缓存验证态。

### 4.2 状态机

`meeting.status` 主状态机：

```mermaid
stateDiagram-v2
    direction LR
    [*] --> CREATED
    CREATED --> UPLOADED: 上传文件(UPLOAD)
    CREATED --> TRANSCRIBING: 实时WS握手成功
    UPLOADED --> TRANSCRIBING: start-processing
    TRANSCRIBING --> COMPLETED: 离线任务完成 / 实时end
    TRANSCRIBING --> FAILED: 处理异常
    FAILED --> TRANSCRIBING: POST /resume
    COMPLETED --> [*]
```

`meeting.summary_status` 总结状态机：

```mermaid
stateDiagram-v2
    direction LR
    [*] --> IDLE
    IDLE --> GENERATING: 结束/COMPLETED/手动
    GENERATING --> COMPLETED_S: 写库成功
    GENERATING --> FAILED_S: 模型/解析失败
    FAILED_S --> GENERATING: 重新触发
    COMPLETED_S --> GENERATING: refine 完成后再次覆盖
```

`meeting.refine_status` 实时录音离线修正状态机：

```mermaid
stateDiagram-v2
    direction LR
    [*] --> IDLE
    IDLE --> PENDING: upload-realtime-audio
    PENDING --> RUNNING: ThreadPool 拾起
    RUNNING --> COMPLETED_R: 离线重跑覆盖
    RUNNING --> FAILED_R: 任何异常(保留实时稿)
    FAILED_R --> PENDING: POST /refine 手动重试
```

`focus_segments.boundary_status` 焦点边界状态机：

```mermaid
stateDiagram-v2
    direction LR
    [*] --> raw
    raw --> pending_full_audio: 会议结束 / 实时端未给终点
    pending_full_audio --> refined: ffmpeg + 离线 ASR 对齐
```

`connection_status` 只有两个值：`CONNECTED` / `INTERRUPTED`，由实时 WS 断线和 `POST /resume` 切换。

### 4.3 ID 约定

后端整型主键，对外统一加前缀：`m_<id>`（会议）、`tr_<id>`（转录），路由层用 `_normalize_meeting_pk` / `_normalize_transcript_pk` 反向解析。

### 4.4 轻量迁移

[server/app.py](../server/app.py) 启动时调用 `_ensure_legacy_columns(db)`：扫描表结构，对缺失列直接 `ALTER TABLE`，并对 `transcript_segments` 在 SQLite 下做 `AUTOINCREMENT` 重建。**不使用 Alembic**，生产部署也是同一套流程。

---

## 5. 认证与安全

| 项目 | 说明 |
|---|---|
| 鉴权方式 | JWT（HS256），[server/config.py](../server/config.py) `JWT_ACCESS_TOKEN_EXPIRES = 3600 * 24`（24h） |
| Header | `Authorization: Bearer <token>`，axios 拦截器自动注入 |
| WebSocket | 仅支持 URL 查询参数 `?token=`，[server/routes/realtime_ws.py](../server/routes/realtime_ws.py) 内 `decode_token(token).get('sub')` 解析 |
| 401 处理 | 后端拒绝；前端 [client/src/services/api.ts](../client/src/services/api.ts) 拦截器清除 `token`/`user`，强制跳 `/login` |
| 黑名单 | `TokenBlocklist` 表 + `token_in_blocklist_loader` 检查 `jti`，登出写入 |
| 微信小程序登录 | `POST /api/auth/wechat-phone-login`（用 code → wx OpenAPI 解码手机号）→ 自动注册 / 关联用户 |
| CORS | `/api/*` 与 `/uploads/*` 白名单：`localhost:5173`、`127.0.0.1:5173`，可通过 `CORS_ORIGINS` 追加；`supports_credentials=True` |
| 加密会议 | `Meeting.is_encrypted` + `password_hash`，前端 `POST /verify-password` 通过后写 `sessionStorage` |

---

## 6. 核心链路 A：实时会议（WebSocket）

实时链路是系统最复杂的部分，涉及 1 个本地模型服务（FunASR 单进程承载 streaming + 离线 + 标点 + 说话人分离）、1 个 ForcedAligner 服务、1 个 Flask 工作线程池与 WS 双向通信。下面按顺序拆解。

> 2026-05-13 重构：实时 ASR 已从 Qwen3-ASR vLLM 切换为 FunASR
> ``paraformer-zh-streaming``。Paraformer 的 CIF 架构按音频帧计数对齐输出，
> 物理上不会出现"复读"病态——这是替换的根本动机。后端
> ``services/realtime_asr_funasr.py`` 与 FunASR 服务建立**会议级长连接**，
> 整个会议共享同一份 cache。上方卡片与底部流式草稿均来自 FunASR：
> streaming partial → ``partial_transcript``；enrich（diarize / align / 标点）→ ``final_transcript``。

### 6.1 端到端时序

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户
    participant FE as RealtimePage
    participant API as Flask REST
    participant WS as realtime_ws
    participant ASR as FunASR streaming<br/>(10095 /ws/asr/streaming)
    participant ALN as ForcedAligner (10096)
    participant DIA as FunASR diarize (10095)
    participant DB as SQLite

    U->>FE: 选择会议类型 + 加密选项
    FE->>API: POST /api/meetings (sourceType=REALTIME)
    API->>DB: meeting.status=CREATED
    FE->>FE: getUserMedia + AudioContext + 噪声门
    FE->>WS: 连接 /ws/meetings/m_xx/realtime?token=JWT
    WS->>DB: status=TRANSCRIBING
    WS->>ASR: WebSocket 长连接 + start{chunk_size,sr}
    ASR-->>WS: ready{sessionId}
    WS-->>FE: ready

    loop 每 2 秒 webm/opus 分片
        FE->>WS: 二进制 chunk
        WS->>WS: all_raw_audio.extend(chunk)
        alt 满足 REALTIME_ASR_INTERVAL_CHUNKS
            WS->>WS: ffmpeg webm→WAV，抽取增量 PCM
            WS->>ASR: 推送 PCM 切片（按 stride，cache 持续）
            ASR-->>WS: partial{text} （CIF 增量）
            WS-->>FE: partial_transcript (不入库)
            WS->>WS: idle drain → 把累积 buffer 切为 complete
            WS->>WS: pending_enrich.append(item)
        end
        alt 满足 REALTIME_ENRICH_INTERVAL_CHUNKS 或 pending 累积
            WS->>WS: _trigger_enrich (背景线程)
            par 并行
                WS->>DIA: POST /diarize (近 30s WAV)
            and
                WS->>ALN: POST /align (combined text)
            end
            DIA-->>WS: [{start, end, speaker, embedding}]
            ALN-->>WS: [{char, start_ms, end_ms}]
            WS->>WS: assign_speaker + align_segments_timestamps
            WS->>DB: TranscriptSegment insert/update
            WS-->>FE: final_transcript / transcript_update
            WS-->>FE: keyword_update（每 2 次 commit）
        end
    end

    U->>FE: 点重点开始
    FE->>WS: {type:"start_focus", clientOffsetMs}
    WS->>DB: focus_segments(boundary_status="raw")
    WS-->>FE: focus_ack(started)
    U->>FE: 点重点结束
    FE->>WS: {type:"end_focus", clientOffsetMs}
    WS->>DB: 写 end_offset_ms + 重算 is_highlight
    WS-->>FE: focus_ack(ended)

    U->>FE: 结束会议
    FE->>WS: {type:"end"}
    FE->>WS: close
    FE->>API: POST /upload-realtime-audio (完整 webm)
    API->>DB: audio_files + refine_status=PENDING
    API->>API: enqueue_realtime_refine
    FE->>API: POST /meetings/m_xx/end
    API->>DB: status=COMPLETED + summary_status=GENERATING
    API->>API: enqueue_summary_generation
    FE-->>U: 跳转 /summary?meetingId=
```

### 6.2 前端音频采集

[client/src/pages/RealtimePage.tsx](../client/src/pages/RealtimePage.tsx) 内部完成全部音频流：

1. `navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } })`。
2. 建立 `AudioContext` + `AnalyserNode` + 自实现的 RMS **噪声门**（阈值 `0.015`，约 30ms 轮询，`hold 400ms`）。
3. 经 `MediaStreamDestination` 得到 `recordStream`，再交给 `MediaRecorder`。
4. MIME 优先 `audio/webm;codecs=opus`，回退到浏览器默认；`MediaRecorder.start(2000)` 触发每 2 秒一次 `ondataavailable`，回调里将 Blob 转 `ArrayBuffer` 后用 `ws.send(buffer)` 发送二进制帧。
5. JSON 信令：`{type:"start"}`、`{type:"end"}`、`{type:"start_focus", clientOffsetMs, segmentId}`、`{type:"end_focus", clientOffsetMs, segmentId, endReason}`。
6. 接收端处理：
   - `partial_transcript` → 仅驱动底部「正在生成转写文本」区逐字/逐词流式展示，不写入上方卡片；
   - `final_transcript` → 展示 FunASR 成段文本；
   - `transcript_update` → 按 `updateSource` / `replaceContent` 判断是否整段替换正文；Qwen3 完成后一次性覆盖同段 FunASR 文本；
   - `transcript_delete` → 删除列表项；
   - `keyword_update` → 整表替换关键词；
   - `focus_ack` / `focus_reconciled` → 同步焦点状态；超时 5s 未 ack 则 `refreshRealtimeData` 兜底。

### 6.3 后端 WebSocket 处理（[realtime_ws.py](../server/routes/realtime_ws.py)）

握手阶段：

```python
@sock.route("/ws/meetings/<meeting_id>/realtime")
def ws_meeting_realtime(ws, meeting_id):
    user_id = _extract_user_id()  # 从 ?token= 解 JWT
    meeting = Meeting.query.filter_by(id=_normalize_meeting_pk(meeting_id),
                                     user_id=user_id).first()
    meeting.status = "TRANSCRIBING"
    ws.send(json.dumps({"type": "ready"}))
```

核心循环（简化版）：

| 阶段 | 触发条件 | 关键函数 | 输出 |
|---|---|---|---|
| 累积 | 每个二进制帧 | `all_raw_audio.extend(buf)` | — |
| ASR | `chunk_count % REALTIME_ASR_INTERVAL_CHUNKS == 0`（默认 2 ≈ 4s） | [`services/realtime_asr_funasr.FunASRStreamingSession.submit_segment`](../server/services/realtime_asr_funasr.py) | streaming session 推送增量 PCM；接收线程把 `partial` / `complete` 写入 `token_queue` |
| ASR drain | 主循环 `_drain_asr` 周期消费 | — | WS 下发 `partial_transcript`；`complete` 入 `pending_enrich` |
| enrich | `chunk_count % REALTIME_ENRICH_INTERVAL_CHUNKS == 0`（默认 5 ≈ 10s）或 `pending_enrich` 累积 | `_trigger_enrich` | `ThreadPoolExecutor` 提交后台 `_worker()` |
| diarize | `_worker` 内 | `call_speaker_diarization(diarize_wav, base_offset_ms)` | `[{start, end, speaker, spk_embedding}]` |
| align（可选） | `_worker` 内，仅当配置了 `FORCED_ALIGNER_ENDPOINT` | `call_forced_aligner(align_wav, combined)` | 词/句时间戳 |
| commit | enrich Future 完成回主线程 | `_build_committable_segments` + `_commit_segments` | DB insert/update + WS `final_transcript`/`transcript_update` |
| keywords | 每约 2 次成功 commit | `_publish_keywords` → `build_keywords` | 删表重建 + WS `keyword_update` |

### 6.4 FunASR 流式 ASR（[realtime_asr_funasr.py](../server/services/realtime_asr_funasr.py) + [funasr_server.py](../server/model_services/funasr_server.py)）

后端通过 `simple_websocket.Client` **直连 10095** 上的 ``/ws/asr/streaming``：

```python
ws = simple_websocket.Client.connect("ws://127.0.0.1:10095/ws/asr/streaming")
ws.send(json.dumps({"type": "start", "sample_rate": 16000,
                    "chunk_size": [0, 10, 5],
                    "encoder_chunk_look_back": 4,
                    "decoder_chunk_look_back": 1}))
# 后续：直接 ws.send(pcm_bytes) 推送增量；接收线程消费 partial / final 文本帧
```

**关键工程要点**：

1. **整个会议共享一条 WS 长连接**：FunASR 服务端 `cache` dict 跨 chunk 持续，
   Paraformer streaming 推理状态不会因为分批而重置。
2. **PCM 增量解码**：`convert_full_and_trim` 用 ffmpeg 把累计的 webm/opus 容器
   转为 16k 单声道 WAV，再按 `last_processed_pcm_ms` 抽取新增 PCM 字节段
   推送给上游。每次都从完整容器转，不分块传给 ffmpeg（容器头丢失会失败）。
3. **段尾 idle drain**：客户端发完一批 PCM 后，等接收线程在
   `_DRAIN_IDLE_THRESHOLD_SEC` 内没有新 partial 消息时，把累积 buffer 文本作为
   `complete{start_ms, end_ms, text}` 投递到 `token_queue`，触发 enrich。
4. **不再需要复读裁剪**：旧 Qwen3-ASR 流式实现里的
   `_strip_boundary_overlap(prev, curr, min_overlap=3, max_overlap=32)`
   补丁被彻底移除——CIF 架构物理上不会复读。

服务端（funasr_server.py）的 ``/ws/asr/streaming`` 端点：

```python
@sock.route("/ws/asr/streaming")
def ws_asr_streaming(ws):
    cache = {}                           # 会议级 cache，断连自动清理
    pcm_buffer = bytearray()             # 未足 stride 的尾部留待下次拼接
    chunk_size = [0, 10, 5]              # ≈ 600ms 输出延迟 / 300ms 右前瞻
    while True:
        msg = ws.receive()
        if isinstance(msg, bytes):
            pcm_buffer.extend(msg)
            stride = chunk_size[1] * 60 * 16000 // 1000 * 2  # 19200 bytes
            while len(pcm_buffer) >= stride:
                speech = numpy.frombuffer(pcm_buffer[:stride], np.int16) / 32768.0
                del pcm_buffer[:stride]
                text = streaming_model.generate(speech, cache=cache, is_final=False,
                                                chunk_size=chunk_size, ...)[0]["text"]
                if text: ws.send({"type": "partial", "text": text})
        else:
            handle_signal(json.loads(msg))   # start / end / ping
```

### 6.5 enrich 批次的"伪滑动窗口"

文档历史版本曾描述为"30~60s 环形缓冲 + 定时器"，**实际代码不是这样**。真正的逻辑在 `_trigger_enrich`：

```python
# 最小窗口可通过环境变量 REALTIME_ENRICH_MIN_AUDIO_MS 覆盖，默认 30000
_ENRICH_MIN_AUDIO_MS = int(os.getenv("REALTIME_ENRICH_MIN_AUDIO_MS") or "30000")
items_span_ms = latest - earliest + 2000
if items_span_ms < _ENRICH_MIN_AUDIO_MS:
    audio_start = max(base_offset_ms, latest + 2000 - _ENRICH_MIN_AUDIO_MS)
else:
    audio_start = earliest
audio_end = latest + 2000
```

- "窗口"取自 `pending_enrich` 列表中各 ASR `complete` item 的最早/最晚时间戳；
- 若跨度 < `REALTIME_ENRICH_MIN_AUDIO_MS`（默认 30 s），**向前补足**给 diarize 足够统计样本；下限 5 s。
- 同时构造一份按 item 跨度精修后的 `align_wav` 送 ForcedAligner（默认开启，见 §6.10）。
- 旧环境变量 `REALTIME_SPEAKER_WINDOW_CHUNKS` 在新版代码中**已不再使用**。

### 6.6 说话人分配与声纹匹配（[realtime_speaker.py](../server/services/realtime_speaker.py)）

- 调用 `POST {REALTIME_DIARIZATION_ENDPOINT}` 默认 `http://127.0.0.1:10095/diarize`，body：
  ```json
  {"audio_base64": "...", "sample_rate": 16000, "language": "zh", "window_duration_ms": 30000}
  ```
- 返回的 segments 内含 `spk_embedding`，缺失时用 `backfill_diarization_segment_embeddings` 重新切窗补齐。
- `assign_speaker_to_segment` 在窗口内匹配；`match_segment_to_canonical` 跨窗口用余弦相似度 ≥ `REALTIME_EMBEDDING_MATCH_THRESHOLD`（默认 0.7） 复用同一 `speaker_id`。
- 声纹库匹配：若用户已注册 `SpeakerProfile`，余弦 ≥ `REALTIME_VOICEPRINT_MATCH_THRESHOLD`（默认 0.75）会把 `speaker_id` 替换为登记的 `display_name`，否则保持匿名 `Speaker N`。
- 短发言聚类降噪：累计时长 < `REALTIME_MIN_SPEAKER_DURATION_MS`（默认 3000ms）的发言人会被合并到时间最近的主发言人，但若文本长度超过 `REALTIME_MERGE_PROTECT_CHARS`（默认 10 字）则视为有效插话不合并。
- **Canonical embedding EMA 平滑**：`_update_canonical_speaker` 命中已有发言人后，用 `blend_embeddings(base_weight=min(prev_count, REALTIME_SPEAKER_EMA_MAX_BASE), incoming_weight=1)` 把新 embedding 滚动融合到 canonical 表。`REALTIME_SPEAKER_EMA_MAX_BASE` 默认 20，相当于 EMA α ≈ 0.048：既保留早期样本的稳定锚定，又让最近样本始终有可见权重，跟踪嗓音漂移；设为 0 退回严格算术平均。

### 6.7 写库合并判定（[realtime_commit.py](../server/services/realtime_commit.py)）

`can_append_transcript(prev, curr)` 判断是否把当前 enrich 后的片段并入数据库已存在的"卡片"（同 `TranscriptSegment` 行）：

| 条件 | 行为 |
|---|---|
| `prev.speaker_id != curr.speaker_id` | 不合并 |
| `prev.is_highlight != curr.is_highlight` | 不合并（避免高亮区跨界） |
| 间隔 `curr.start_ms - prev.end_ms > REALTIME_MERGE_MAX_GAP_MS`（默认 12000ms） | 不合并 |
| 跨越焦点边界 | 不合并 |
| `prev` 长度 ≥ `REALTIME_MERGE_MAX_CHARS`（默认 70 字） | 不合并 |
| `prev` 已以句末标点 `。！？；…` 结尾 | 不合并 |
| 其它情况 | 合并并 `transcript_update`；合并阈值参考 `REALTIME_MERGE_SHORT_CHARS`（默认 22 字） |

### 6.8 实时标点恢复（[realtime_punc.py](../server/services/realtime_punc.py)）

为了让"标点 / 分句受 chunk 边界影响"这一短板在实时阶段就被缓解（而不是仅在 refine 时通过 paraformer-zh-diar 自带的 ct-punc 解决），写库前会主动调一次 ct-punc：

- FunASR 服务暴露 [`POST /punctuate`](../server/model_services/funasr_server.py)，body `{"text": "..."}`，复用启动时加载的 `ct-punc` 模型；
- 实时端 [`services/realtime_punc.py`](../server/services/realtime_punc.py) 的 `punctuate_if_needed(text)` 在三处入口前调用：写已有行覆盖前、与已有行合并前、新开 row 之前；
- **前置过滤**：已带 `。！？` 或文本短于 `REALTIME_PUNC_MIN_CHARS`（默认 8 字）直接返回原文，避免无谓 RTT；
- **失败回退**：HTTP / JSON / 超时任一异常 catch + log，返回原文，**绝不抛出**；
- **可关闭**：`REALTIME_PUNC_ENABLED=0` 跳过整个能力；
- **收益**：标点更准 → `can_append_transcript` 中"句末标点结尾"判定更准 → 卡片合并粒度合理；同时让前端看到的每条 `final_transcript` 自带分句，对齐离线稿的可读性。

### 6.9 焦点（focus）实时打点

- 前端通过 WS 发 `start_focus` / `end_focus`，body 含 `clientOffsetMs`（客户端的录音偏移）与 `segmentId`（前端生成的 segment_code）。
- 后端 [`services/realtime_clock.py`](../server/services/realtime_clock.py) 的 `choose_focus_marker_ms` / `choose_focus_clock_ms` 把客户端时钟与服务器认知合并，得到最终 `start_offset_ms`。
- 写库的同时调 [`services/focus_boundary.update_meeting_transcript_highlights`](../server/services/focus_boundary.py)：遍历所有 `transcript_segments`，按 `[start_ms, end_ms]` 与各 focus 区间是否重叠重算 `is_highlight`。
- WS 下发 `focus_ack`；遇到漂移再发 `focus_reconciled`。

### 6.10 ForcedAligner 词级时间戳

- 端点 `FORCED_ALIGNER_ENDPOINT` 默认 `http://127.0.0.1:10096/align`（`.env.example` 已默认启用）；不配置则跳过对齐，回落到 ASR 自身的 offset。
- 每次 enrich 都会构造一份按 item 跨度精修的 `align_wav` + combined text，调 `call_forced_aligner(audio, text, base_offset_ms)`，返回字符级 `[{char, start_ms, end_ms}]`。
- 用于：(a) 修正 transcript_segment 的 `start_ms/end_ms`；(b) 协助焦点边界对齐；(c) 让说话人切换匹配更准（精确的 segment 时间戳 → 精确的 diarize 区间重叠）。

### 6.11 会议结束（[meetings.py `end_meeting`](../server/routes/meetings.py)）

```python
plan = plan_meeting_finalize(meeting.source_type, has_local_audio=bool(local_audio))
# REALTIME 来源 -> run_offline_processing=False, status=COMPLETED, summary_status=GENERATING
meeting.status = plan.status
meeting.summary_status = plan.summary_status
enqueue_summary_generation(app_obj, meeting.id)
```

而**整段录音的精修**走的不是 `end` 接口，而是前端额外发 `POST /upload-realtime-audio`，那里设置 `refine_status='PENDING'` 并 `enqueue_realtime_refine`（详见 [第 10 节](#10-辅助链路-e实时录音-refine-重跑)）。

---

## 7. 核心链路 B：离线导入会议

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户
    participant FE as ImportPage
    participant API as Flask REST
    participant TASK as ThreadPool offline-task
    participant GW as gateway 8787
    participant FA as FunASR 10095
    participant DB as SQLite

    U->>FE: 选文件 + 任务类型(regular/dialect) + 加密
    FE->>API: POST /api/models/offline/ensure
    API->>API: model_controller._ensure_offline (subprocess.Popen)
    FE->>API: POST /api/meetings (sourceType=UPLOAD)
    API->>DB: status=CREATED
    FE->>API: POST /meetings/m_xx/upload-audio (multipart)
    API->>DB: AudioFile + status=UPLOADED
    FE->>API: POST /meetings/m_xx/start-processing
    API->>DB: status=TRANSCRIBING (plan_meeting_finalize)
    API->>TASK: enqueue_offline_processing
    TASK->>API: call_offline_asr(title, audio_path)
    API->>GW: POST /asr/offline
    GW->>FA: POST LOCAL_OFFLINE_ASR_ENDPOINT
    FA-->>GW: {segments:[{speaker,start,end,text}, ...]}
    GW-->>API: 透传
    API-->>TASK: rows
    TASK->>DB: delete transcript_segments + 批量 insert
    TASK->>DB: update_meeting_transcript_highlights
    TASK->>DB: meeting_keywords 重建
    TASK->>DB: status=COMPLETED, progress=100
    TASK->>TASK: enqueue_summary_generation
    loop 2.5s
        FE->>API: GET /processing-status
        API-->>FE: {status, processingProgress, summaryStatus, refineStatus}
    end
```

### 7.1 上传约束

[ImportPage](../client/src/pages/ImportPage.tsx) accept：`.mp3,.wav,.mp4,.m4a,.aac,.flac,.ogg`；后端 `ALLOWED_AUDIO_EXT` 再加 `.webm`（实时录音用）。

任务类型：
- `regular` → 后端 `task_type='REALTIME_SUMMARY'`
- `dialect` → 后端 `task_type='DIALECT'`

### 7.2 任务执行（[task_runner._run_offline_processing](../server/services/task_runner.py)）

- `ThreadPoolExecutor(max_workers=4, thread_name_prefix='offline-task')`，每个 meeting 用 `_meeting_lock(meeting_id)` 串行；
- 调用前先尝试 `_ensure_offline`（如 FunASR 进程未就绪则拉起）；
- `call_offline_asr` 经网关 8787 `/asr/offline` 转发给 FunASR；
- FunASR 内部完成：**VAD（fsmn-vad）→ paraformer-zh-diar 转写 + cam++ 说话人 → ct-punc 标点恢复**；`FUNASR_MERGE_LENGTH_S`（默认 45）控制 VAD 合并粒度，`FUNASR_BATCH_SIZE_S`（默认 120）控制每批秒数；
- 长音频**不在 Flask 后端做切分**，整文件交给 FunASR 服务；
- 转录返回后**清空再批量 insert**，然后重建关键词、刷高亮、`status=COMPLETED`、`processing_progress=100`，最后 `enqueue_summary_generation`。

### 7.3 进度反馈

无 WebSocket 推送，前端 [SummaryPage](../client/src/pages/SummaryPage.tsx) 与 [InterruptedPage](../client/src/pages/InterruptedPage.tsx) 均使用 2.5 秒轮询 `GET /api/meetings/:id/processing-status`，返回：

```json
{
  "status": "TRANSCRIBING",
  "processingProgress": 60,
  "summaryStatus": "IDLE",
  "refineStatus": "IDLE",
  "errorCode": null,
  "errorMessage": null
}
```

---

## 8. 核心链路 C：总结生成

### 8.1 触发四源

| 来源 | 触发点 | 关键代码 |
|---|---|---|
| 离线 COMPLETED | `_run_offline_processing` 结尾自动 | [task_runner.py](../server/services/task_runner.py) |
| 实时 end | `plan_meeting_finalize(REALTIME, _)` → `run_offline_processing=False` → `summary_status=GENERATING` + 入队 | [meetings.py `end_meeting`](../server/routes/meetings.py) |
| refine 完成 | `_run_realtime_refine` 末尾再次入队，**覆盖**先前总结 | [task_runner.py](../server/services/task_runner.py) |
| 手动 | `POST /api/meetings/:id/generate-summary` | [meetings.py `generate_summary`](../server/routes/meetings.py) |

### 8.2 分块 + 合并（[summary_provider.HttpSummaryProvider.summarize](../server/services/summary_provider.py)）

```python
chunks = chunk_transcripts(transcript_rows,
                          max_chunk_chars=int(os.getenv("SUMMARY_HTTP_CHUNK_CHARS") or 1800))
for idx, chunk in enumerate(chunks):
    payload = {"title": title, "transcripts": chunk,
               "focusSegments": focus_rows if idx == len(chunks) - 1 else []}
    data = _post_json(endpoint, payload, timeout=600)  # SUMMARY_HTTP_TIMEOUT_SEC
    chunk_summaries.append(_normalize_summary(data["all"], title))
if focus_transcript_rows:
    payload = {"title": title, "transcripts": focus_transcript_rows,
               "focusSegments": focus_rows, "focusTranscripts": focus_transcript_rows}
    data = _post_json(endpoint, payload, timeout=600)
    focus_summary = _normalize_summary(data["focus"] or data["all"], title)
merged_all = merge_chunk_summaries(title, chunk_summaries)
return {"all": merged_all, "focus": focus_summary}
```

- **拒绝 mock**：若任何块返回 `provider in {"mock", "mock_fallback"}` 直接抛错；
- **重点总结**：当存在 `focus_transcript_rows` 时单独再发一次 HTTP 请求，仅传焦点窗口内的转录；模型未返回 `focus` 字段时退回截断 `all`；
- **合并算法**在 [services/mock_ai.py](../server/services/mock_ai.py) 的 `merge_chunk_summaries`，做去重 + 排序。

### 8.3 LLM 端（[summary_server.py](../server/model_services/summary_server.py)）

- 用 `transformers` 直接加载 `SUMMARY_MODEL`（默认 `Qwen/Qwen3.5-4B`），**不是 vLLM**；
- 启动时按 `SUMMARY_PRELOAD=1`（默认开）预热模型；
- Prompt 模板（节选）：

```python
SUMMARY_SYSTEM = "你是一个会议纪要助手。只输出 JSON，不要输出任何解释、思考过程或多余文字。"

SUMMARY_PROMPT = """请根据以下会议转录文本，生成结构化的会议总结。直接输出 JSON，不要输出其他任何内容。
## 转录文本
{transcript_text}
## 输出格式
{{
  "topic": "...",
  "conclusions": ["..."],
  "decisions": ["..."],
  "todos": [{{"title": "...", "owner": "...", "deadline": "..."}}]
}}
"""
```

- 路由：`POST /summary` / `POST /qa` / `GET /health` / `GET /gpu_info`；
- 推理参数：`SUMMARY_TRANSFORMERS_MAX_NEW_TOKENS`（默认 1024）、`SUMMARY_TRANSFORMERS_TEMPERATURE`（0.3）、`SUMMARY_TRANSFORMERS_TOP_P`（0.9）、`SUMMARY_DEVICE_MAP`（auto / cuda:0 / cpu）、`SUMMARY_QUANTIZATION`（none / 4bit / 8bit）；
- 显存：Qwen3.5-4B bf16 约 8GB；bitsandbytes 4-bit 通常约 3GB 起，实际显存还受上下文长度与 KV cache 影响；全部模型（FunASR ~4GB + Aligner ~1.5GB + Qwen3-ASR ~4.3GB + Summary ~8GB）同机部署需 ≥ 20GB 显存，可通过 `OFFLINE_ASR_USE_QWEN=0` 关闭 Qwen3-ASR 降低需求。

### 8.4 前端展示（[SummaryPage](../client/src/pages/SummaryPage.tsx)）

- Tab：`all`（全程总结）/ `focus`（重点总结）/ `transcript`（全程转录）；
- 处于 `summary_status === 'GENERATING'` 时显示"AI 总结生成中…"，由 2.5 秒轮询 `processing-status` 驱动；
- 编辑保存通过 `PUT /api/meetings/:id/summary`；待办为多行 `title|owner|deadline`；
- 导出：[utils/exportUtils.ts](../client/src/utils/exportUtils.ts) 提供 `exportFullText`（docx）、`exportWord`（docx）、`exportSummaryWithDiagram`（PNG via html2canvas）、`exportMindMap`（XMind via JSZip）；
- 待办推送：`POST /todos/push`，固定 `channel: 'wechat'`（企业微信），渠道凭证在 `ChannelConfig` 表；
- 声纹与渠道配置入口：右上角设置下拉，渠道支持 URL 参数 `?openChannelConfig=1` 拉起。

---

## 9. 辅助链路 D：focus 边界精修

实时打的 focus 点通常贴近用户操作时刻，与语音真实边界存在 1-3 秒偏移。系统在以下时机做精修：

1. **会议结束时**：`active_focus.boundary_status = 'pending_full_audio'`，等整段录音上传后处理；
2. **离线 refine 完成时**：[`focus_boundary.resolve_pending_focus_segments`](../server/services/focus_boundary.py) 扫描所有 `pending_full_audio` 焦点，按窗口用 ffmpeg 切音频 → `call_offline_asr` 局部转写 → 对齐起止 → 更新 `start_offset_ms` / `end_offset_ms` / `boundary_status='refined'` / `boundary_source='offline_asr'`；
3. **每次写转录后**：`update_meeting_transcript_highlights(meeting_id)` 用最新焦点边界回算所有 `transcript_segments.is_highlight`。

```mermaid
flowchart LR
    raw["focus raw\n(实时打点)"] -->|结束/无终点| pending["pending_full_audio"]
    pending -->|"ffmpeg + offline ASR"| refined["refined\nboundary_source=offline_asr"]
    refined -->|"重算"| highlight["is_highlight"]
```

---

## 10. 辅助链路 E：实时录音 refine 重跑

### 10.1 实时阶段已经在做的质量保障

为了避免「实时稿一定是粗稿、要等 refine 才可读」的误解，先列出实时链路自身已经具备的质量手段（在 [核心链路 A](#6-核心链路-a实时会议websocket) 中分散提及，这里集中说明）：

| 短板维度 | 实时端已有缓解 | 关键代码 |
|---|---|---|
| 复读 / 重复尾巴 | `repetition_penalty=1.1` + `_strip_boundary_overlap(min=3, max=32)` 裁剪相邻 chunk 重叠前缀 | [services/realtime_asr.py](../server/services/realtime_asr.py) [routes/realtime_ws.py](../server/routes/realtime_ws.py) |
| 跨窗口说话人聚类 | `match_segment_to_canonical` 用 cam++ embedding + cosine 阈值 0.68 跨窗口复用 `speaker_id`；命中后 EMA 平滑更新 canonical embedding（默认 `REALTIME_SPEAKER_EMA_MAX_BASE=20`） | [services/realtime_speaker.py](../server/services/realtime_speaker.py) |
| 说话人 stickiness | 短发言聚类降噪 + 多通道判据（长段 / 大间隔 / 多 speaker 区分度）防止灰色区间抖动 | [routes/realtime_ws.py](../server/routes/realtime_ws.py) `_NEW_SPK_*` 阈值组 |
| 标点 / 分句 | 写库前调 FunASR `/punctuate` 补中文句末标点（`REALTIME_PUNC_ENABLED=1`，默认开），失败 / 已带标点 / 短文本自动跳过，**不阻塞主链路** | [services/realtime_punc.py](../server/services/realtime_punc.py) |
| 词级时间戳 | ForcedAligner `/align` 在每个 enrich 批次内做字符级对齐，默认开启（`FORCED_ALIGNER_ENDPOINT` 已在 `.env.example` 提供默认值） | [services/forced_aligner.py](../server/services/forced_aligner.py) |
| 合并启发式 | `can_append_transcript` 综合 speaker_id 一致性、间隔、长度、句末标点、焦点边界做合并判断；标点准了 → 合并准 | [services/realtime_commit.py](../server/services/realtime_commit.py) |
| 声纹库映射 | 余弦 ≥ `REALTIME_VOICEPRINT_MATCH_THRESHOLD` 把 `speaker_id` 替换为登记的真实姓名 | [services/realtime_speaker.py](../server/services/realtime_speaker.py) + [speaker_profile_match.py](../server/services/speaker_profile_match.py) |

### 10.2 refine 仍然要做的场景

refine 不是「让实时稿可读」的必经步骤，而是在以下情况显著超越实时稿时才划算：

- **长会议（> 30 分钟）**：embedding EMA 在长会议上仍可能累积偏移；离线 paraformer-zh-diar 拿到完整音频后做全局聚类比滑动窗口更稳；
- **极低音量段 / 噪声段**：实时端为了控延迟会跳过低 RMS 段，离线 pipeline 可以更耐心地重试；
- **跨小时级会议的 ITN 与术语**：离线总结时配合更长上下文窗口；
- **校对场景**：用户希望"留底"，把实时近似稿和离线精修稿都存进 `transcript_segment_history` 以备复核。

短会议（< 10 分钟、单人发言、无明显噪声）触发 refine 并不会带来明显收益；后续 Roadmap 中会加入"条件触发"开关（见 [§10.5](#105-质量演进-roadmap)）。

### 10.3 端到端时序

```mermaid
sequenceDiagram
    participant FE as RealtimePage
    participant API as Flask
    participant T as ThreadPool offline-task
    participant FA as FunASR
    participant DB as SQLite

    FE->>API: POST /upload-realtime-audio (完整 webm)
    API->>DB: refine_status='PENDING'
    API->>T: enqueue_realtime_refine
    T->>DB: refine_status='RUNNING'
    Note over T: sleep REALTIME_REFINE_DRAIN_WAIT_SEC(默认3s)<br/>等实时 WS in-flight 任务排空
    T->>FA: call_offline_asr(整段)
    FA-->>T: rows
    T->>DB: TranscriptSegmentHistory 快照 (pre_refine)
    T->>DB: 删 transcript_segments + meeting_speakers
    T->>DB: 批量插入新 transcript_segments
    T->>DB: update_meeting_transcript_highlights
    T->>DB: 关键词重建
    T->>DB: refine_status='COMPLETED', transcript_count=N
    T->>T: enqueue_summary_generation (覆盖原纪要)
```

### 10.4 关键设计点

- **不动 `meeting.status`**：始终保持 `COMPLETED`，靠 `refine_status` 单独表达进度；
- **失败不删旧数据**：先拿到完整 rows 再做事务覆盖，任何异常都保留实时近似稿；
- **快照入历史表**：覆盖前把实时阶段的 `transcript_segments` 全量复制到 `transcript_segment_history`（`reason='pre_refine'`），便于复盘；
- **drain wait**：sleep 3s 等待实时 WS 在飞行的 ASR / aligner 任务完成（避免 stale 写覆盖 refine 结果）；
- **TRANSCRIPT_ONLY 任务跳过**：仅当 `task_type != 'TRANSCRIPT_ONLY'` 才触发 refine；
- **可手动重跑**：`POST /api/meetings/:id/refine`（仅 REALTIME 来源、且 `refine_status` 不在 `PENDING/RUNNING`）。

### 10.5 质量演进 Roadmap

下表是把"完全依赖 refine 兜底"逐步退化为"refine 仅在长会议 / 难案例上有显著收益"的具体演进路径。**已落地**的项目已经写进 §10.1 表格；**计划中**的项目作为后续改进备忘。

| 状态 | 项 | 收益 | 主要风险 |
|---|---|---|---|
| 已落地 | 实时 ct-punc 标点恢复（`REALTIME_PUNC_*`） | 写库前每行有句末标点；`can_append_transcript` 判断更准；前端阅读体验对齐离线 | FunASR 不可用时优雅回退原文，无新增故障面 |
| 已落地 | Canonical embedding EMA（`REALTIME_SPEAKER_EMA_MAX_BASE`） | 跟踪嗓音漂移，长会议中段说话人不再"飘到陌生人" | 默认值偏稳；遇异常发言可临时调高 |
| 已落地 | ForcedAligner 默认开启 + `REALTIME_ENRICH_MIN_AUDIO_MS` 暴露为环境变量 | 词级时间戳精度提升；可按部署能力把 enrich 窗口从 30s 降到 15-20s | 缩短窗口前需验证 cam++ 在短窗口的稳定性 |
| 计划中 | enrich 重叠窗口（相邻 enrich 共享 5-10 s） | 抹平窗口边界的 speaker 跳变 | 需要细致处理"重叠区只算一次"，否则文本重复 |
| 计划中 | refine 条件触发（字数 / speaker 切换数 / 长段无标点） | 短会议跳过 refine，省 GPU、降低覆盖用户编辑风险 | 阈值需调，触发判定准确性需测试 |
| 计划中 | refine 与手动编辑的 3-way merge（保护用户编辑） | 不再静默覆盖用户改过的纪要 | 需要 `transcript_segment_history` 新增 `manual_edit` 标记 + 迁移 |
| 长期 | AudioWorklet PCM 直传（替代 webm/opus + ffmpeg） | partial 体感更快、ASR 触发频率可降到 2-3 s | iOS Safari 兼容性、需 https |

### 10.6 实时链路鲁棒性修复（2026-05-11）

这一轮聚焦"实时链路全链端到端审计"后发现并修复的 6 类隐患，所有修复都不引入新依赖、可通过环境变量回滚（或自然失活），并附带 24 个新单元测试（[`server/tests/test_realtime_helpers.py`](../server/tests/test_realtime_helpers.py)）。

| # | 问题 | 现象 | 修复要点 |
|---|------|------|---------|
| 1 | `_drain_optimize` 整段覆盖擦掉已补标点 | batch ASR 跑完写回 row.content 时不过 `punctuate_if_needed`，把 `_commit_segments` 阶段补好的标点擦掉，用户看到"标点先出现再消失" | [`_drain_optimize`](../server/routes/realtime_ws.py) 写库前先调 `punctuate_if_needed(text)` |
| 2 | `end` / `finally` 的 batch optimize 清理死循环 | `optimize_future.result(timeout=30)` 抛 `TimeoutError` 后 future 仍未完成且未置 None → 下一轮再 `result(timeout=30)` → 死循环，会议状态卡 `TRANSCRIBING` | 抽 `_force_drain_optimize_until_empty(total_timeout, per_job_timeout)`，单次超时 `cancel()` + 强制置 None + `continue`；整体设上限（end 120s / finally 60s） |
| 3 | EMA 重复叠加 | 30 s enrich 滑窗让同一段 speaker segment 在多次 enrich 中重复进入 `_resolve_canonical_speakers`，旧实现每次 MATCH 都做 EMA，让旧段被叠加抢权重 | 引入 `should_update_canonical(last_seen_ms, seg_end_ms)` 幂等守卫，仅当 `seg_end_ms > row.last_seen_ms` 时更新；MATCH / WEAK-MATCH / SHORT-NOEMB 三条路径都加守卫 |
| 4 | `REALTIME_MERGE_MAX_GAP_MS<=0` 退化为"无限大" | 配置 0 / 负值时旧实现赋 `10**9` → 同一发言人跨任意长静默都被合并到同一张卡片 | 抽 `parse_merge_max_gap_ms(raw, default=3000)`：非法值（含 0 / 负值 / 空 / 非整数）一律退回默认 3000 |
| 5 | cam++ 失败 → default speaker 兜底过早，多人会议归一人 | `raw_speakers=[]` 时直接捏一个 default speaker，整批 chunk 错误归到同一发言人 | 抽 `should_fallback_to_default_speaker(items_snapshot, max_defer_retries=2)`：首次失败让 chunk **自然 defer** 等下一轮 enrich 重试，只有 `_defer_count >= max-1`（再 defer 就要被丢弃）时才 fallback 兜底落库 |
| 6 | 标点恢复默认超时 5 s 过长 | FunASR 短暂异常时 `_commit_segments` 内每个 piece 可阻塞 5 s | 默认 `REALTIME_PUNC_TIMEOUT_SEC=3`；并在单次耗时 ≥ 1 s 时打 INFO 日志便于生产排查 |

涉及变量速查表见 §14.3 表新增项。修复后的 cleanup 与守卫逻辑被抽到 [`services/realtime_commit.py`](../server/services/realtime_commit.py) 三个纯函数（`parse_merge_max_gap_ms` / `should_update_canonical` / `should_fallback_to_default_speaker`），均有覆盖正常值 / 边界 / 异常输入的单元测试。

---

## 11. 模型治理

### 11.1 网关 8787（[gateway/app.py](../server/gateway/app.py)）

| 路由 | 上游环境变量 | 协议转换 |
|---|---|---|
| `POST /asr/offline` | `LOCAL_OFFLINE_ASR_ENDPOINT` | JSON 透传 |
| `POST /asr/align` | `FORCED_ALIGNER_ENDPOINT` | JSON 透传 |
| `POST /summary` | `LOCAL_SUMMARY_ENDPOINT` | JSON 透传，并兼容 `choices[0].message.content` 中嵌入的 JSON 字符串 |
| `GET /health` | — | 自身存活 |

> 2026-05-13 起 `/asr/realtime` 路由及全部 Qwen3-ASR 适配代码已下线。
> 实时 ASR 由后端 `services/realtime_asr_funasr.py` 通过 WebSocket
> **直连 FunASR 10095** 的 `/ws/asr/streaming`，不再经过网关。

### 11.2 模型拉起（[model_controller.py](../server/services/model_controller.py)）

`_ensure_realtime` / `_ensure_offline` / `_ensure_summary` 用 `subprocess.Popen(cmd, start_new_session=True)` 启动对应模型进程，输出重定向到 `server/logs/*.log`，并轮询健康端点：

| 服务 | 探活路径 | 何时启动 |
|---|---|---|
| FunASR (含 streaming + 离线 + 标点 + 说话人) | `GET http://127.0.0.1:{FUNASR_PORT}/health` | 实时 / 离线 / 总结模式都需要 |
| ForcedAligner | `GET http://127.0.0.1:10096/health` | 实时 / 离线模式（精确时间戳） |
| 总结 | `GET http://127.0.0.1:{SUMMARY_SERVER_PORT}/health` | 离线 / 总结模式 |
| Qwen3-ASR vLLM | `GET http://127.0.0.1:8000/v1/models` | 仅 `OFFLINE_ASR_USE_QWEN=1` 启用离线混合模式时 |

`model_controller._ensure_realtime` 不再启动 Qwen3-ASR；`get_status()` 会探测端口
8000 的 vLLM 服务，用于前端"模型健康看板"展示离线混合模式可用性。

### 11.3 健康聚合（[model_health.py](../server/services/model_health.py)）

`GET /api/meetings/model-health` 内部对四类能力探活：

```python
items = [
    ("realtime_asr", FUNASR /health → streaming.status),     # 2026-05-13 起改为探活 FunASR streaming
    ("offline_asr", OFFLINE_ASR_ENDPOINT, {"meeting_title": "health-check", ...}),
    ("realtime_speaker", REALTIME_DIARIZATION_ENDPOINT, {"audio_base64": silent, "window_duration_ms": 300}),
    ("summary", SUMMARY_HTTP_ENDPOINT, {"title": "health-check", "transcripts": [...]}),
]
```

`realtime_asr` 项不再走 HTTP 探测某个 `/asr/realtime` 端点；改为 `_probe_funasr_streaming`
直接 GET FunASR 的 `/health`，解析 `streaming.status` 字段（`/health` 中含
`{"streaming": {"status": "ok", "modelId": "paraformer-zh-streaming"}}`）。

返回结构：

```json
{
  "overall": "healthy|degraded|down",
  "updatedAt": 1714123456789,
  "items": [{"name": "realtime_asr", "status": "healthy", "latency_ms": 120, "detail": "streaming model: paraformer-zh-streaming", "provider": "funasr"}],
  "counts": {"healthy": 4, "degraded": 0, "down": 0, "mock": 0}
}
```

HomePage 每 30 秒轮询此接口刷新顶部"模型健康看板"。

---

## 12. 启动与运行

### 12.1 启动脚本拓扑

```mermaid
flowchart LR
    A[start.sh] -->|all/默认| Models
    A -->|models| Models
    A -->|app| AppLayer
    SM[start-models.sh] -->|exec| Mexec["start.sh models"]
    SA[start-app.sh] -->|exec| Aexec["start.sh app"]
    SH5[start-apph5.sh] -->|set CLIENT_DIR + dev:h5<br/>then exec| AexecH5["start.sh app"]

    subgraph Models["模式 models"]
        M1["清理端口 8000 8001 FUNASR ALIGNER"]
        M2["qwen-asr-serve 8000<br/>(仅 OFFLINE_ASR_USE_QWEN=1)"]
        M3["funasr_server 10095<br/>(streaming + 离线 + 标点 + 说话人)"]
        M4["aligner_server 10096"]
        M5["summary_server 8001<br/>(SUMMARY_SERVER_PYTHON)"]
    end
    subgraph AppLayer["模式 app"]
        L1["网关 8787 (gateway.app)"]
        L2["Flask 后端 9527"]
        L3["前端 dev server 5173"]
    end
```

### 12.2 [start.sh](../start.sh) 关键约定

- 模式 `all`（默认）启动模型 + 网关 + 后端 + 前端；`models` 只启模型；`app` 只启网关/后端/前端；
- 支持 `--no-client` 跳过前端、`--no-models` 在 `all` 模式下不拉起模型；
- 子进程用 `(... ) >> log 2>&1 &` 后台运行；脚本退出时按记录的 PID `kill`，并 `pkill -P $$` 兜底；
- 日志路径：`server/logs/{gateway,backend,client,qwen_asr,funasr,aligner,summary}.log`；
- 网关启动命令在脚本中**硬编码 8787**（不读 `GATEWAY_PORT`），独立运行 `python -m gateway.app` 时才读环境变量。

### 12.3 移动端 H5

`start-apph5.sh` 仅做环境变量替换后转调 `start.sh app`：

```bash
export CLIENT_DIR="${ROOT_DIR}/client_mobile"
export CLIENT_START_CMD="npm run dev:h5"
exec bash "${ROOT_DIR}/start.sh" app "$@"
```

小程序模式（`dev:mp-weixin`）需要在微信开发者工具里加载 `client_mobile/dist/dev/mp-weixin`，目前未集成进 start.sh，需手动执行 `npm run dev:mp-weixin` + 工具导入。

### 12.4 Python 虚拟环境分工

| 路径 | 谁在用 | 备注 |
|---|---|---|
| `server/venv` | Flask 主进程、网关、FunASR、Aligner、`qwen-asr-serve`（CLI 入口安装在 `venv/bin/`） | 安装见 [scripts/install_models.sh](../scripts/install_models.sh) |
| `server/venv_summary` | 仅总结服务（启动脚本检测到则优先用），可与主 venv 隔离 transformers 依赖 | 通过 `SUMMARY_SERVER_PYTHON` 覆盖 |
| `server/venv_vllm` | 仓库存在但当前 `start.sh` 与 `model_controller` **均未引用**；若要把 vLLM 与主 venv 隔离，需自行安装 `qwen-asr-serve` 到该 venv 并改启动命令 | — |

依赖清单：[server/requirements.txt](../server/requirements.txt)（Flask 栈，仅 8 行）+ [server/requirements-models.txt](../server/requirements-models.txt)（funasr / qwen-asr / transformers / ModelScope 等）。

---

## 13. 客户端架构

### 13.1 PC 端 [client/](../client)

#### 路由表

| 路径 | 组件 | 鉴权 | 说明 |
|---|---|---|---|
| `/login` | `LoginPage` | 公开 | 账号密码 |
| `/register` | `RegisterPage` | 公开 | 注册后自动登录 |
| `/` | `HomePage` | RequireAuth | 实时会议入口 + 导入入口 + 模型健康看板 |
| `/meetings` | `MeetingsPage` | RequireAuth | 列表 + 筛选 + 加密验证 |
| `/transcript` | `RealtimePage` | RequireAuth | 实时录音页（query: `meetingId`） |
| `/summary` | `SummaryPage` | RequireAuth | 纪要 + 转录 + 编辑 + 导出 |
| `/import` | `ImportPage` | RequireAuth | 文件上传 + 任务类型 + 加密 |
| `/interrupted` | `InterruptedPage` | RequireAuth | 中断会议恢复/结束 |
| `/voiceprint` | `VoiceprintPage` | RequireAuth | 声纹设置 + Speaker CRUD |
| `*` | Navigate `/` | — | 兜底 |

`RequireAuth` 在 [client/src/App.tsx](../client/src/App.tsx) 内，读 `localStorage.token`，无则 `<Navigate to="/login" />`。

#### Vite 代理（[client/vite.config.ts](../client/vite.config.ts)）

```ts
server: {
  port: 5173,
  proxy: {
    '/api':     { target: 'http://127.0.0.1:9527', changeOrigin: true },
    '/ws':      { target: 'ws://127.0.0.1:9527',   ws: true, changeOrigin: true },
    '/uploads': { target: 'http://127.0.0.1:9527', changeOrigin: true },
  },
}
```

#### Axios 拦截器（[client/src/services/api.ts](../client/src/services/api.ts)）

- `baseURL = import.meta.env.VITE_API_BASE_URL || '/api'`；超时 30s；
- 请求拦截器：有 token 则添加 `Authorization: Bearer <token>`；
- 响应拦截器：401 → 清 `localStorage` + `location.href = '/login'`；
- `buildRealtimeWsUrl(meetingId, token)`：拼 `ws(s)://${VITE_WS_BASE_URL || window.location.host}/ws/meetings/${id}/realtime?token=${token}`。

#### 状态管理

- 不使用 Context API、Zustand、Redux；
- 全靠 `useState` / `useRef` / `useMemo` / `useEffect` / `useCallback`；
- 持久化：登录态在 `localStorage`，加密会议验证态在 `sessionStorage.verified_meetings`；
- 无独立 `hooks/` 目录，WebSocket / 音频管线 / 噪声门等全部内联在 `RealtimePage.tsx`。

#### 类型定义

全部集中在 [client/src/services/api.ts](../client/src/services/api.ts)：`User` / `Meeting` / `Transcript` / `FocusSegment` / `Keyword` / `SummaryPayload` / `VoiceprintSettings` / `SpeakerProfileItem` / `ChannelConfigPayload` / `ModelHealthItem` / `ModelHealthPayload`。

#### 导出能力（[utils/exportUtils.ts](../client/src/utils/exportUtils.ts)）

| 方法 | 产物 | 依赖 |
|---|---|---|
| `exportFullText` | `*_全程撰写.docx` | `docx` + `file-saver` |
| `exportWord` | `*_会议纪要.docx` | 同上 |
| `exportSummaryWithDiagram` | `*_摘要图示.png` | `html2canvas` |
| `exportMindMap` | `*.xmind` | `jszip` |

### 13.2 移动端 [client_mobile/](../client_mobile)

- uni-app `3.0.0-4060620250520001` + Vue 3.4，Vite 5.4；
- 同时支持 H5（`uni -p h5`）与微信小程序（`uni -p mp-weixin`）；
- H5 模式经 Vite dev server 直连 9527 后端；
- 微信小程序模式建议在编译后用微信开发者工具加载 `dist/dev/mp-weixin`，请求域名需在小程序后台配置白名单（指向公网部署的后端）；
- 录音能力：H5 端 `getUserMedia` 与 PC 端一致；小程序端使用 `wx.getRecorderManager()` 并上传 PCM/AAC 到 `upload-realtime-audio`（具体见各页面实现）。

---

## 14. 配置与环境变量速查

完整列表见 [server/.env.example](../server/.env.example)。按域分组：

### 14.1 Flask 基础

| 变量 | 默认 | 作用 |
|---|---|---|
| `SECRET_KEY` | 必填 | Flask session |
| `FLASK_ENV` | `development` | 开发/生产 |
| `SQLITE_DB_PATH` | `meeting_assistant.db` | 数据库文件，支持绝对路径 |
| `JWT_SECRET_KEY` | 必填 | JWT 签名密钥 |
| `CORS_ORIGINS` | — | 追加 CORS 白名单（逗号分隔） |

### 14.2 Provider 与端点（业务后端读取）

| 变量 | 默认 | 作用 |
|---|---|---|
| `REALTIME_ASR_PROVIDER` | `http` | 当前仅 `http` |
| `OFFLINE_ASR_PROVIDER` | `http` | 同上 |
| `SUMMARY_PROVIDER` | `http` | 同上 |
| `REALTIME_SPEAKER_PROVIDER` | `http` | 同上 |
| `REALTIME_ASR_ENDPOINT` | （置空） | 2026-05-13 起仅作向后兼容占位；实时 ASR 直连 FunASR streaming WS |
| `OFFLINE_ASR_ENDPOINT` | `http://127.0.0.1:8787/asr/offline` | 离线 ASR 经网关 |
| `SUMMARY_HTTP_ENDPOINT` | `http://127.0.0.1:8787/summary` | 总结，可改直连 `:8001/summary` |
| `REALTIME_DIARIZATION_ENDPOINT` | `http://127.0.0.1:10095/diarize` | 实时说话人，**直连 FunASR** |
| `FUNASR_STREAMING_ENDPOINT` | `ws://127.0.0.1:10095/ws/asr/streaming` | **实时 ASR 主链路**：后端通过 WebSocket 直连 FunASR streaming |
| `FORCED_ALIGNER_ENDPOINT` | `http://127.0.0.1:10096/align`（已默认启用） | 实时词级时间戳对齐；置空则跳过 |

### 14.3 实时链路参数

| 变量 | 默认 | 作用 |
|---|---|---|
| `REALTIME_CHUNK_MS` | 2000 | 前端分片大小提示（参考） |
| `REALTIME_ASR_INTERVAL_CHUNKS` | 2 | 每 N 个 chunk 触发一次流式 ASR（≈4s） |
| `REALTIME_ENRICH_INTERVAL_CHUNKS` | 5 | 每 N 个 chunk 触发一次 enrich（≈10s） |
| `REALTIME_MAX_BUFFER_CHUNKS` | 90 | 缓冲区最大 chunk 数 |
| `REALTIME_MERGE_MAX_GAP_MS` | 3000 | 同 speaker 合并最大间隔（毫秒）。<=0 / 非法值由 `parse_merge_max_gap_ms` 自动兜底成 3000，避免旧实现把 0 错误解释为「无限大」 |
| `REALTIME_MERGE_SHORT_CHARS` | 22 | 短句合并阈值 |
| `REALTIME_MERGE_MAX_CHARS` | 70 | 单条 transcript 最长字符数 |
| `REALTIME_MIN_SPEAKER_DURATION_MS` | 3000 | 低于此值且文本短的发言人合并到主发言人 |
| `REALTIME_MERGE_PROTECT_CHARS` | 10 | 文本超此值的短发言不合并 |
| `REALTIME_SPEAKER_GAP_MS` | 2000 | 切换发言人最小间隔（兜底） |
| `REALTIME_EMBEDDING_MATCH_THRESHOLD` | 0.7 | 匿名发言人跨窗口聚合阈值 |
| `REALTIME_VOICEPRINT_MATCH_THRESHOLD` | 0.75 | 注册声纹库匹配阈值 |
| `REALTIME_SPEAKER_EMA_MAX_BASE` | 20 | Canonical embedding EMA 平滑：base_weight 封顶值；0 退回算术平均 |
| `REALTIME_ENRICH_MIN_AUDIO_MS` | 30000 | 最小 enrich 窗口（毫秒），下限 5000；可降到 15000-20000 缩短 diarize 延迟 |
| `REALTIME_PUNC_ENABLED` | 1 | 写库前调 FunASR `/punctuate` 给 transcript 补中文句末标点 |
| `REALTIME_PUNC_ENDPOINT` | `http://127.0.0.1:10095/punctuate` | FunASR 标点恢复端点 |
| `REALTIME_PUNC_TIMEOUT_SEC` | 3 | 标点调用超时秒（2026-05-11 从 5 调到 3）；超时回退原文不阻断主链路，单次 ≥ 1s 自动打 INFO 日志 |
| `REALTIME_PUNC_MIN_CHARS` | 8 | 文本短于此值跳过标点调用 |
| `REALTIME_REFINE_ENABLED` | true | 上传完整音频后自动 refine |
| `REALTIME_REFINE_DRAIN_WAIT_SEC` | 3 | refine 前等待 WS in-flight 任务排空的秒数 |

### 14.4 离线 / 总结

| 变量 | 默认 | 作用 |
|---|---|---|
| `OFFLINE_ASR_MAX_INLINE_MB` | 20 | 超过该值用 audio_url 而非 base64 |
| `OFFLINE_ASR_FORCE_BASE64` | 0 | 强制 base64 内联 |
| `OFFLINE_ASR_TIMEOUT_SEC` | 600 | 离线 ASR 超时 |
| `LOCAL_OFFLINE_ASR_TIMEOUT_SEC` | 600 | 网关→FunASR 超时 |
| `SUMMARY_HTTP_CHUNK_CHARS` | 1800 | 分块送总结服务的最大字符数 |
| `SUMMARY_HTTP_TIMEOUT_SEC` | 600 | 总结 HTTP 超时 |
| `MODEL_HEALTH_TIMEOUT_SEC` | 15 | 健康检查超时（冷启动建议 30） |

### 14.5 网关与本地模型

| 变量 | 默认 | 作用 |
|---|---|---|
| `GATEWAY_MODE` | `local` | 预留扩展 |
| `GATEWAY_HOST` / `GATEWAY_PORT` | `0.0.0.0` / `8787` | `python -m gateway.app` 时生效（start.sh 硬编码 8787） |
| `LOCAL_MODEL_TIMEOUT_SEC` | 30 | 网关→上游超时 |
| `LOCAL_MODEL_TOKEN` | — | 上游鉴权 token（FunASR 等开放时可留空） |
| `LOCAL_OFFLINE_ASR_ENDPOINT` | `http://127.0.0.1:10095/asr/offline` | 网关上游：FunASR |
| `LOCAL_SUMMARY_ENDPOINT` | `http://127.0.0.1:8001/summary` | 网关上游：总结 |

> 2026-05-13 已下线：`LOCAL_REALTIME_ASR_ENDPOINT` / `VLLM_ASR_ENDPOINT` /
> `REALTIME_ASR_FALLBACK_TO_FUNASR` / `REALTIME_ASR_PREFER_FUNASR`。
> 实时 ASR 由后端直连 FunASR streaming WS，不再经网关也无需 fallback 切换。

### 14.6 模型自身参数

| 变量 | 默认 | 作用 |
|---|---|---|
| `OFFLINE_ASR_USE_QWEN` | 1 | 启用离线混合模式：1=离线转录走 Qwen3-ASR；0=离线全程走 FunASR paraformer-zh |
| `QWEN_ASR_ENDPOINT_FOR_OFFLINE` | `http://127.0.0.1:8000/v1/audio/transcriptions` | 离线混合模式调用 Qwen3-ASR 的 transcriptions 端点 |
| `QWEN_ASR_PORT` | 8000 | Qwen3-ASR vLLM 端口（仅供探活） |
| `QWEN_ASR_MAX_MODEL_LEN` | 2048 | vLLM 最大上下文 |
| `START_QWEN_ASR` | （空） | start.sh 是否拉起 Qwen3-ASR：1=强制启动；0=跳过；空=按 `OFFLINE_ASR_USE_QWEN` 自动判断 |
| `FUNASR_STREAMING_MODEL_ID` | `paraformer-zh-streaming` | FunASR 流式模型 ID；可填 modelscope 完整 ID |
| `FUNASR_STREAMING_DEVICE` | 继承 `FUNASR_DEVICE` | 流式推理设备；失败自动回退到 cpu |
| `FUNASR_STREAMING_CHUNK_SIZE` | `0,10,5` | [左 look-back, 当前帧, 右 look-ahead]，单位 60ms 帧。[0,10,5] = 600ms 输出延迟 + 300ms 右前瞻 |
| `FUNASR_STREAMING_ENCODER_LOOK_BACK` | 4 | Encoder 跨 chunk 注意力 look-back（chunks） |
| `FUNASR_STREAMING_DECODER_LOOK_BACK` | 1 | Decoder 跨 chunk 注意力 look-back（chunks） |
| `FUNASR_PORT` | 10095 | FunASR 端口 |
| `FUNASR_MODEL_ID` | `paraformer-zh-diar` | 主模型 |
| `FUNASR_PUNC_MODEL_ID` | `iic/punc_ct-transformer_cn-en-...` | 标点模型 |
| `FUNASR_DEVICE` | `cuda:0` | 也可 `cpu` |
| `FUNASR_MERGE_LENGTH_S` | 45 | VAD 合并秒数 |
| `FUNASR_BATCH_SIZE_S` | 120 | 每批秒数 |
| `FUNASR_WARMUP_TIMEOUT_SEC` | 600 | 启动预加载超时 |
| `SUMMARY_MODEL` | `Qwen/Qwen3.5-4B` | LLM 模型 |
| `SUMMARY_SERVER_PORT` | 8001 | 总结服务端口 |
| `SUMMARY_DEVICE_MAP` | auto | auto / cuda:0 / cpu |
| `SUMMARY_TRANSFORMERS_MAX_NEW_TOKENS` | 1024 | 生成长度 |
| `SUMMARY_TRANSFORMERS_TEMPERATURE` | 0.3 | 采样温度 |
| `SUMMARY_TRANSFORMERS_TOP_P` | 0.9 | top-p |
| `SUMMARY_PRELOAD` | 1 | 启动时预加载模型 |
| `HF_HUB_OFFLINE` / `MODELSCOPE_OFFLINE` | — | 离线模式开关 |
| `HF_ENDPOINT` | — | huggingface 镜像（国内推荐 `https://hf-mirror.com`） |

### 14.7 COS（可选）

代码中引用但 `.env.example` 未列出，需要按需添加：`COS_BUCKET`、`COS_REGION`、`COS_SECRET_ID`、`COS_SECRET_KEY`、`COS_CDN_BASE_URL`。全部配置则上传走 COS，否则回退本地 `uploads/`。

### 14.8 前端

| 变量 | 作用 |
|---|---|
| `VITE_API_BASE_URL` | 覆盖默认 `/api` |
| `VITE_WS_BASE_URL` | 覆盖默认 `ws://${window.location.host}` |

---

## 15. 运维与常见陷阱

| 现象 | 排查 |
|---|---|
| `ModuleNotFoundError: No module named 'flask'` | 未激活 `server/venv`。所有 Python 命令必须先 `source server/venv/bin/activate` 或用 `start.sh` |
| 端口冲突：8001 | 总结服务与 B 端 `cool-admin-midway` 默认同端口；同机部署时改 `SUMMARY_SERVER_PORT` 或 cool-admin |
| 端口冲突：5173 | 移动端 H5 与 PC 端共用 5173；同时调试需要给其中一个改 `vite.config.*` |
| 首次启动慢 / 失败 | 模型首次下载约 10-30 分钟；可设 `HF_HUB_OFFLINE=1` / `MODELSCOPE_OFFLINE=1` 跳过；网络受限设 `HF_ENDPOINT=https://hf-mirror.com` |
| WebSocket 401 | token 必须放 URL 查询参数 `?token=`，**不能**用 Header（浏览器 WS API 不支持自定义 Header） |
| 实时录音卡顿 | 检查 `REALTIME_ASR_INTERVAL_CHUNKS` 与显存占用；同机跑全部模型需 ≥ 20GB 显存，可关闭 Qwen3-ASR（`OFFLINE_ASR_USE_QWEN=0`）降至 ~14GB |
| `realtime` 总结结果异常 | 默认实时结束直接生成总结，**待 refine 完成后会再生成一次覆盖**。前端在 `refine_status` 仍是 `PENDING`/`RUNNING` 时应提示用户"AI 整段修正中" |
| 离线进度卡 60-90% | `processing_progress` 在 [_run_offline_processing](../server/services/task_runner.py) 内是阶段性手动更新，真正在跑的是 FunASR `/asr/offline`，可观察 `logs/funasr.log` |
| Vite 代理 404 | 仅 `/api`、`/ws`、`/uploads` 三个前缀被代理，其他路径需手动用绝对 URL |
| `.env` 缺失 | `server/.env` 必须存在，可从 `.env.example` 复制；网关也会 `_load_env_file()` 自行读取 |
| FunASR `/diarize` 返回空 | `window_duration_ms` 太短（< 2000）会被服务侧拒绝；后端默认 30000，正常不应触发 |
| refine 任务覆盖了用户手动编辑 | refine 完成后会再触发一次 summary 生成；如果用户已手动编辑过纪要，会被新一次自动生成覆盖。需要在产品层加"锁定"开关或在前端阻止自动覆盖 |
| `transcript_segment_history` 越积越大 | 当前未做定期清理；如音频量大可加定时任务 |

---

## 16. 延伸阅读

- [API_DOC.md](../API_DOC.md) - 完整 REST + WebSocket 接口字典（51 个接口）
- [docs/SERVER_DEPLOYMENT_GUIDE.md](SERVER_DEPLOYMENT_GUIDE.md) - 生产部署指南（systemd / nginx / 模型缓存）
- [docs/B端管理后台开源方案调研.md](B端管理后台开源方案调研.md) - B 端选型背景
- [docs/多租户管理后台调研报告.md](多租户管理后台调研报告.md) - 多租户方案对比
- [docs/OPENCODE交接-租户员工模型-2026-04-21.md](OPENCODE交接-租户员工模型-2026-04-21.md) - 租户员工模型交接
- B 端管理后台（`cool-admin-vue/` + `cool-admin-midway/`）：另见各自 README，与会议助手共用同一台机器时注意端口冲突
- [server/README.md](../server/README.md) - 后端开发说明
- [scripts/install_models.sh](../scripts/install_models.sh) - 模型与依赖安装脚本

---

*若文档与代码不一致，以代码为准。维护者修改实现后请同步更新本文件对应章节。*
