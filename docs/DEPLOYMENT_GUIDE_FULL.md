# AI Recording 会议助手 — 安装、模型下载与部署发布完整文档

> 适用范围：**会议助手 PC 端前端（`client/`）+ 后端（`server/`）+ 本地模型服务**。
> B 端管理后台（`cool-admin-vue` / `cool-admin-midway`）不在本文档范围内，单独参考各自 README。
>
> 文档版本：v1.0 ｜ 适用单机 GPU 部署（方案 A）

---

## 量化 ASR 新机器入口

Ubuntu / Debian + NVIDIA 的首次安装请先看[新机一键安装](../README.md#新机一键安装)。在仓库根目录执行 `./install.sh`，核对独立部署的量化 Qwen ASR 地址和模型名，随后执行 `./start.sh`。首次安装成功后可以跳过下方手动安装、下载旧版 ASR 和创建配置的步骤。请保留 `server/.env`。

## 目录

1. [整体链路与架构](#一整体链路与架构)
2. [环境要求](#二环境要求)
3. [获取代码](#三获取代码)
4. [后端安装（server/）](#四后端安装-server)
5. [模型服务安装与模型下载](#五模型服务安装与模型下载)
6. [环境变量配置（server/.env）](#六环境变量配置-serverenv)
7. [前端 PC 端构建与部署（client/）](#七前端-pc-端构建与部署-client)
8. [启动与发布](#八启动与发布)
9. [生产发布建议（Nginx / systemd / HTTPS）](#九生产发布建议nginx--systemd--https)
10. [健康检查与验证](#十健康检查与验证)
11. [升级与回滚](#十一升级与回滚)
12. [常见问题排查](#十二常见问题排查)

---

## 一、整体链路与架构

会议助手由 **6 个进程** 组成，全部可单机部署：

```
┌──────────────────────────────────────────────────────────────────┐
│  浏览器 (PC 端 H5/Web)                                              │
│  React 18 + Vite 静态资源                                          │
└───────────┬──────────────────────────────┬───────────────────────┘
            │ HTTP  /api  /uploads          │ WebSocket  /ws/...
            ▼                                ▼
┌──────────────────────────────────────────────────────────────────┐
│  后端 Flask  (server/app.py)            端口 9527                  │
│  · REST API (/api/*)                                               │
│  · 实时转写 WebSocket (/ws/meetings/<id>/realtime)                 │
│  · 静态文件 /uploads/*                                             │
│  · SQLite: meeting_assistant.db                                    │
└───┬───────────────┬───────────────────────────┬──────────────────┘
    │ 离线ASR/总结    │ 实时ASR streaming(WS直连)  │ 实时说话人/标点
    ▼               ▼                            ▼
┌─────────────┐  ┌─────────────────────────────────────────────────┐
│ 网关 Gateway │  │  FunASR 服务  (model_services/funasr_server.py)  │
│  端口 8787   │  │  端口 10095                                       │
│ 转发 离线ASR │  │  · 实时 streaming ASR (paraformer-zh-streaming)  │
│ / 总结 / QA  │  │  · 离线 ASR (paraformer-zh)                       │
│ / 模板分析   │  │  · 标点 (ct-punc) + 说话人分离 (cam++/ERes2NetV2) │
└──┬───────┬──┘  └─────────────────────────────────────────────────┘
   │       │
   │       └────────────┐
   ▼                    ▼
┌──────────────────┐  ┌────────────────────────────────────────────┐
│ 会议总结服务      │  │ Qwen3-ASR (vLLM)   端口 8000  [可选]          │
│ summary_server   │  │ · 离线混合模式精转 / 实时 per-segment 重转    │
│ 端口 8001         │  └────────────────────────────────────────────┘
│ Qwen3.5-4B       │  ┌────────────────────────────────────────────┐
│ (transformers)   │  │ ForcedAligner  端口 10096  [可选]             │
└──────────────────┘  │ · Qwen3-ForcedAligner-0.6B 精确时间戳对齐     │
                      └────────────────────────────────────────────┘
```

### 进程与端口一览

| 进程 | 启动方式 | 端口 | 必需性 | 说明 |
|------|----------|------|--------|------|
| 前端 client | `npm run dev` / 静态托管 | 5173（dev） | 必需 | React 静态资源 |
| 后端 Backend | `app.py` / `run.py` | 9527 | 必需 | 业务 API + WebSocket，SQLite |
| 网关 Gateway | `gateway/app.py` | 8787 | 必需 | 转发离线 ASR / 总结 / QA |
| FunASR | `model_services/funasr_server.py` | 10095 | 必需 | 实时 + 离线 ASR + 标点 + 说话人 |
| 会议总结 | `model_services/summary_server.py` | 8001 | 必需 | Qwen3.5-4B 会议总结 / 纠错 / QA |
| Qwen3-ASR | `qwen-asr-serve` (vLLM) | 8000 | 可选 | 离线混合/实时重转，需额外 ~16GB 显存 |
| ForcedAligner | `model_services/aligner_server.py` | 10096 | 可选 | 精确时间戳对齐 |

> **关键说明**：实时转写自 2026-05-13 起由后端 `services/realtime_asr_funasr.py` **直连 FunASR 的 streaming WebSocket**（不经网关）。网关仅承担「离线 ASR / 总结 / QA / 模板分析」的 HTTP 转发。

### 数据流关键点

- **JWT 认证**：HTTP 用 `Authorization: Bearer <token>`；WebSocket 用 URL 参数 `?token=<JWT>`。
- **会议状态机**：`CREATED → UPLOADED → TRANSCRIBING → COMPLETED`，失败可 `FAILED → TRANSCRIBING` 续跑。
- **前端代理**：开发态 Vite 仅代理 `/api`、`/ws`、`/uploads` 到 `127.0.0.1:9527`。

---

## 二、环境要求

| 组件 | 要求 | 备注 |
|------|------|------|
| 操作系统 | Ubuntu 22.04 LTS（推荐） | 其他 Linux 亦可 |
| Python | **3.10+**（推荐 3.11） | 总结模型 `transformers>=5` 需要 3.10+ |
| Node.js | **18+** | 含 npm；前端构建 |
| GPU | NVIDIA 24GB（RTX 4090 / A10 / L4 / T4 24G） | 含 CUDA 驱动 |
| 显存峰值 | 最坏 ~15–16GB（实时+总结重叠） | 单卡 24GB 有余量 |
| 内存 | 32GB | |
| 磁盘 | 256GB+ SSD | 含模型缓存（约 30–40GB） |

资源明细参见 [SERVER_DEPLOYMENT_GUIDE.md](SERVER_DEPLOYMENT_GUIDE.md)。

### 前置检查

```bash
python3 --version        # >= 3.10
node -v                  # >= 18
nvidia-smi               # 确认 GPU 与驱动可用
```

---

## 三、获取代码

```bash
git clone <仓库地址> airecording
cd airecording
```

目录结构（本文档涉及部分）：

```
airecording/
├── client/                 # 前端 PC 端 (React 18 + Vite)
├── server/                 # 后端 (Flask) + 模型服务 (model_services/)
│   ├── app.py              # 后端入口 (端口 9527)
│   ├── gateway/app.py      # 网关入口 (端口 8787)
│   ├── model_services/     # funasr / summary / aligner 服务
│   ├── requirements.txt    # 后端基础依赖
│   ├── requirements-models.txt  # 模型相关依赖
│   ├── .env.example        # 全部配置项注释
│   └── .env                # 运行时配置（需手动创建）
├── scripts/                # install_models.sh / download_llm_model.py 等
├── start.sh                # 一键启动（模型+网关+后端+前端）
├── start-models.sh         # 仅模型服务
└── start-app.sh            # 仅网关+后端+前端
```

---

## 四、后端安装（server/）

### 1. 创建主虚拟环境并安装基础依赖

```bash
cd server
python3 -m venv venv
./venv/bin/pip install -U pip wheel setuptools
./venv/bin/pip install -r requirements.txt
```

`requirements.txt` 内容（后端核心）：

```
Flask==3.0.0
Flask-Sock==0.7.0
Flask-SQLAlchemy==3.1.1
Flask-JWT-Extended==4.6.0
Flask-CORS==4.0.0
cryptography==41.0.7
urllib3>=2.0.0
docxtpl>=0.16.8
psutil>=5.9,<8
pypinyin>=0.56.0,<1.0.0
jieba>=0.42.1,<0.43
```

> 仅安装到这一步即可启动「后端 + 网关」，但模型相关接口（转写/总结）会返回 503，需继续完成第五步。

### 2. 数据库说明

- 默认使用 SQLite：`server/meeting_assistant.db`，**首次启动自动创建表**。
- 自定义路径：在 `.env` 设 `SQLITE_DB_PATH=/abs/path/xxx.db`。
- 轻量级迁移：`app.py` 启动时自动执行 `_ensure_legacy_columns()` 补齐历史缺列，无需 Alembic。

---

## 五、模型服务安装与模型下载

模型涉及 **3 套必需模型 + 2 套可选模型**：

| 模型 | 用途 | 默认 ID | 显存 | 必需性 |
|------|------|---------|------|--------|
| FunASR paraformer-zh-diar | 离线 ASR + 说话人 | `paraformer-zh-diar` | ~3-4GB | 必需 |
| FunASR paraformer-zh-streaming | 实时流式 ASR | `paraformer-zh-streaming` | 含上 | 必需 |
| Qwen3.5-4B | 会议总结 / 纠错 / QA | `Qwen/Qwen3.5-4B` | ~8GB | 必需 |
| Qwen3-ASR-1.7B | 离线混合 / 实时重转 | `Qwen/Qwen3-ASR-1.7B` | ~5GB（vLLM 更高） | 可选 |
| Qwen3-ForcedAligner-0.6B | 精确时间戳对齐 | `Qwen/Qwen3-ForcedAligner-0.6B` | 小 | 可选 |

### 1. 新机使用独立量化 ASR 时

量化 Qwen ASR 使用独立环境。先完成第四节，再按目标 GPU 安装兼容的 PyTorch 和模型依赖。在项目根目录执行以下命令，跳过旧版安装脚本中的 vLLM 和原版 ASR 权重。

```bash
server/venv/bin/python -m pip install 'funasr[all]>=1.0.0' 'modelscope[framework]' soundfile
python3.11 -m venv server/venv_summary
server/venv_summary/bin/python -m pip install 'Flask>=3,<4' 'transformers>=5,<6' torch accelerate bitsandbytes
```

按第 2 节方式 B 准备纪要权重，并准备 FunASR、流式模型和说话人模型。实际转写地址、模型名和协议按[语音预检](语音预检.md)填写。可选 ForcedAligner 由使用方单独启动。

#### 原版 ASR 的完整环境（仅供旧部署）

由于 `transformers>=5` 与 vLLM/ASR 的依赖可能冲突，**推荐分离 venv**：ASR/FunASR 装在主 `venv`，总结（transformers）装在 `venv_summary`。

```bash
# 在项目根目录执行
./scripts/install_models.sh --split-summary-venv
```

该脚本会：
1. 在主 `server/venv` 安装 `qwen-asr[vllm]>=0.0.6`、`funasr[all]>=1.0.0`、`modelscope`；
2. 创建 `server/venv_summary` 并安装 `transformers>=5,<6 + torch + accelerate + bitsandbytes + Flask`；
3. 校验总结环境是否支持 `qwen3_5`。

> 若主 venv Python < 3.10，脚本会自动尝试用 `python3.10` 创建 Summary 独立环境。手动指定：
> ```bash
> ./scripts/install_models.sh --split-summary-venv --summary-python python3.10
> ```

如不想分离环境（主 venv 已是 3.10+），可：

```bash
./venv/bin/pip install -r server/requirements-models.txt   # 单环境模式
```

### 2. 预下载模型（强烈推荐，避免首次启动联网超时）

**方式 A：随安装脚本一并下载**

```bash
./scripts/install_models.sh --split-summary-venv --download-models
```

会依次预下载 Qwen3-ASR、ForcedAligner、Qwen3.5-4B，并校验 FunASR paraformer-zh-diar。

**方式 B：单独预下载会议总结 LLM**

```bash
cd server
SUMMARY_MODEL=Qwen/Qwen3.5-4B ./venv_summary/bin/python ../scripts/download_llm_model.py
```

**方式 C：手动用 ModelScope / HuggingFace 下载**

```bash
# ModelScope（国内推荐）
./venv/bin/python -c "from modelscope.hub.snapshot_download import snapshot_download; snapshot_download('Qwen/Qwen3-ASR-1.7B')"

# HuggingFace（可配镜像）
export HF_ENDPOINT=https://hf-mirror.com
./venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen3.5-4B')"
```

### 3. 模型缓存位置与离线启动

- HuggingFace 缓存：`~/.cache/huggingface/hub/`
- ModelScope 缓存：`~/.cache/modelscope/hub/`

启动时沿用环境中的模型缓存与离线设置。示例配置启用 `HF_HUB_OFFLINE=1`，请提前准备好缓存。模型库首次加载缺失的模型时是否联网，取决于对应模型库的设置。

国内网络可在 `.env` 配置镜像：

```bash
HF_ENDPOINT=https://hf-mirror.com
```

---

## 六、环境变量配置（server/.env）

### 1. 创建 .env

```bash
cd server
cp .env.example .env
```

`.env.example` 含全部配置项注释，是配置权威来源。下面列出**必须确认 / 常改**的关键项。

### 2. 必须修改（安全）

```bash
SECRET_KEY=<改成随机强密钥>
JWT_SECRET_KEY=<改成随机强密钥>
FLASK_ENV=production         # 生产环境
```

### 3. Provider 与端点（保持默认即可单机运行）

```bash
# 必须走真实模型，无 mock 回退
REALTIME_ASR_PROVIDER=http
OFFLINE_ASR_PROVIDER=http
SUMMARY_PROVIDER=http
REALTIME_SPEAKER_PROVIDER=http

# 离线 ASR / 总结 经网关 8787
OFFLINE_ASR_ENDPOINT=http://127.0.0.1:8787/asr/offline
SUMMARY_HTTP_ENDPOINT=http://127.0.0.1:8787/summary

# 网关 -> 本地模型
LOCAL_OFFLINE_ASR_ENDPOINT=http://127.0.0.1:10095/asr/offline
LOCAL_SUMMARY_ENDPOINT=http://127.0.0.1:8001/summary

# 网关本体
GATEWAY_MODE=local
GATEWAY_HOST=0.0.0.0
GATEWAY_PORT=8787
```

### 4. 会议总结服务（Summary 独立 venv 时必填）

```bash
SUMMARY_SERVER_PORT=8001
SUMMARY_MODEL=Qwen/Qwen3.5-4B
# 使用独立环境时，指向 venv_summary 的解释器
SUMMARY_SERVER_PYTHON=/home/flycat/Documents/airecording/server/venv_summary/bin/python
# 单 GPU 推荐显式指定
# SUMMARY_DEVICE_MAP=cuda:0
# 显存紧张可开启量化
# SUMMARY_QUANTIZATION=4bit
```

### 5. FunASR（实时 + 离线主链路）

```bash
FUNASR_PORT=10095
FUNASR_MODEL_ID=paraformer-zh-diar
FUNASR_DEVICE=cuda:0          # 显存不足可设 cpu（流式延迟上升）
FUNASR_STREAMING_ENDPOINT=ws://127.0.0.1:10095/ws/asr/streaming
FUNASR_WARMUP_TIMEOUT_SEC=600 # 首次下载预热超时
```

### 6. 可选模型开关

```bash
# Qwen3-ASR vLLM：是否启用离线混合精转（占 ~16GB 显存；实时会议不依赖此项）
OFFLINE_ASR_USE_QWEN=1
# 精确时间戳对齐（置空则不启动 ForcedAligner）
FORCED_ALIGNER_ENDPOINT=http://127.0.0.1:10096/align
```

> 显存有限时建议先关闭 Qwen3-ASR（`OFFLINE_ASR_USE_QWEN=0`、不设 `START_QWEN_ASR`），仅用 FunASR + 总结即可正常使用核心功能；纯实时会议无需 Qwen3-ASR vLLM。

### 7. 前端跨域（生产分离部署时）

后端默认仅放行 `localhost:5173` / `127.0.0.1:5173`。若前端以独立域名/IP 访问后端，需追加：

```bash
CORS_ORIGINS=https://meeting.example.com,http://192.168.1.10:8080
```

---

## 七、前端 PC 端构建与部署（client/）

### 1. 安装依赖

```bash
cd client
npm install
# 或使用根目录脚本
# ./install-client.sh
```

### 2. 开发模式（本机联调）

```bash
npm run dev      # http://localhost:5173
```

Vite 开发服务器把 `/api`、`/ws`、`/uploads` 代理到 `127.0.0.1:9527`（见 `client/vite.config.ts`），无需额外配置。

### 3. 生产构建

```bash
npm run build    # 产物输出到 client/dist/
```

### 4. 前端环境变量（按部署形态选择）

前端通过两个变量决定后端地址（`client/src/services/api.ts`）：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `VITE_API_BASE_URL` | `/api` | REST API 基址 |
| `VITE_WS_BASE_URL` | 空（同源） | WebSocket 基址，空则用当前 host |

**形态一：同源部署（推荐）**——前端静态资源与后端经同一域名（由 Nginx 反代 `/api`、`/ws`、`/uploads` 到 9527）。此时 **无需设置任何变量**，构建后直接托管 `dist/`：

```bash
npm run build
```

**形态二：前后端分离**——前端独立域名，后端在另一地址。构建前创建 `client/.env.production`：

```bash
# client/.env.production
VITE_API_BASE_URL=https://api.meeting.example.com/api
VITE_WS_BASE_URL=wss://api.meeting.example.com
```

然后 `npm run build`。注意此时后端 `.env` 必须把前端域名加入 `CORS_ORIGINS`。

### 5. 静态资源托管

`dist/` 为纯静态文件，可用 Nginx / Caddy / 任意静态服务器托管。由于使用 React Router（前端路由），需配置 **history fallback**（所有未命中路径回退到 `index.html`），见第九节 Nginx 配置。

---

## 八、启动与发布

项目提供分层启动脚本（根目录）。**前置条件**：`server/venv` 已建、`server/.env` 已配好。

### 方式一：分层启动（推荐）

```bash
# 1) 先启动模型服务（FunASR + 总结）
./start-models.sh

# 2) 再启动网关 + 后端 + 前端(dev)
./start-app.sh

# 仅网关 + 后端（前端走静态托管时）
./start-app.sh --no-client
```

### 方式二：一键全启动

```bash
./start.sh                  # 模型 + 网关 + 后端 + 前端
./start.sh --no-client      # 不启动前端
./start.sh --no-models      # 复用已起的模型，仅启动应用
```

可先执行 `./start.sh --check` 离线检查参数和启动文件。量化 Qwen ASR 始终独立管理。启动器不会启动、停止或请求其接口。后端的探活和转写仍使用实际配置。

同一账号和项目路径下，启动脚本使用 `server/.run/` 分别锁定应用与模型。异常退出后直接重跑同一命令，启动器核实进程归属并回收残留，再检查端口和各服务健康状态。单独启动应用时后端不会自动拉起模型。若启动后模型意外退出，后端继续接收录音，先保存会议再查日志和重启。

### 日志位置

```
server/logs/
├── gateway.log     # 网关
├── backend.log     # 后端
├── client.log      # 前端 dev
├── funasr.log      # FunASR
└── summary.log     # 会议总结
```

### 停止服务

`start.sh` 前台运行，**按 `Ctrl+C`** 会触发 cleanup，停止本脚本拉起的所有子进程。

---

## 九、生产发布建议（Nginx / systemd / HTTPS）

生产环境建议：前端走 Nginx 静态托管 + 反向代理，后端/网关/模型用 systemd 守护，开发用的 Flask 内置 server 不适合长期暴露。

### 1. 前端 Nginx 配置（同源部署）

```nginx
server {
    listen 80;
    server_name meeting.example.com;

    # 前端静态资源
    root /home/flycat/Documents/airecording/client/dist;
    index index.html;

    # SPA history fallback（React Router）
    location / {
        try_files $uri $uri/ /index.html;
    }

    # REST API 反代到后端
    location /api/ {
        proxy_pass http://127.0.0.1:9527;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 600s;   # 总结深度思考模式可能耗时数分钟
    }

    # 上传文件
    location /uploads/ {
        proxy_pass http://127.0.0.1:9527;
        proxy_set_header Host $host;
    }

    # 实时转写 WebSocket
    location /ws/ {
        proxy_pass http://127.0.0.1:9527;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 3600s;  # 长会议保持连接
    }

    client_max_body_size 200m;     # 与后端 MAX_CONTENT_LENGTH 一致
}
```

> 启用 HTTPS（443 + 证书）后，前端 WS 会自动用 `wss://`（见 `buildRealtimeWsUrl`）。HTTPS/WSS 与轻量鉴权细节参见 [HTTPS_WSS_LIGHTWEIGHT_AUTH_SCHEME.md](HTTPS_WSS_LIGHTWEIGHT_AUTH_SCHEME.md)。

### 2. 后端 / 网关 用 systemd 守护（示例）

`/etc/systemd/system/meeting-backend.service`：

```ini
[Unit]
Description=Meeting Assistant Backend (Flask 9527)
After=network.target

[Service]
User=flycat
WorkingDirectory=/home/flycat/Documents/airecording/server
ExecStart=/home/flycat/Documents/airecording/server/venv/bin/python -c "from app import app; app.run(host='0.0.0.0', port=9527)"
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

> 高并发可改用 gunicorn/uwsgi；但本项目使用 `Flask-Sock` 处理 WebSocket，需选用支持 WS 的 worker（如 `gevent` / `gunicorn -k geventwebsocket.gunicorn.workers.GeventWebSocketWorker`），并保证单 worker 实例内存共享会议状态。简单场景沿用内置 server + systemd + 单实例即可。

网关同理（`gateway/app.py`，端口 8787）。模型服务建议沿用 `start-models.sh` 由一个守护进程管理，避免拆分维护。

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now meeting-backend
sudo systemctl status meeting-backend
```

### 3. 发布流程清单（每次上线）

```bash
# 1. 拉取代码
git pull

# 2. 后端依赖（如有变更）
cd server && ./venv/bin/pip install -r requirements.txt && cd ..

# 3. 前端构建
cd client && npm install && npm run build && cd ..

# 4. 重启服务
sudo systemctl restart meeting-backend meeting-gateway
# 模型服务通常无需重启（除非模型/依赖变更）

# 5. 验证健康检查（见第十节）
```

---

## 十、健康检查与验证

| 检查项 | 命令 | 期望 |
|--------|------|------|
| 后端 | `curl http://127.0.0.1:9527/api/health` | `{"status":"healthy"}` |
| 网关 | `curl http://127.0.0.1:8787/health` | `{"status":"ok"}` |
| 会议总结 | `curl http://127.0.0.1:8001/health` | 200 |
| FunASR | `curl http://127.0.0.1:10095/health` | 200 |
| Qwen3-ASR（可选） | `curl http://127.0.0.1:8000/v1/models` | 200 |
| ForcedAligner（可选） | `curl http://127.0.0.1:10096/health` | 200 |
| 前端 | 浏览器访问 / `curl -I http://站点/` | 200 + 页面 |

**端到端验证**：浏览器打开前端 → 注册/登录 → 新建实时会议（验证 WebSocket 转写）→ 上传音频会议（验证离线 ASR）→ 生成总结（验证总结服务）。

---

## 十一、升级与回滚

### 升级

1. 备份数据库：`cp server/meeting_assistant.db server/meeting_assistant.db.bak.$(date +%s)`；
2. `git pull` → 重装依赖（如变更）→ 重新构建前端；
3. 重启服务；后端启动时自动跑轻量迁移补列。

### 回滚

1. `git checkout <上个稳定 tag/commit>`；
2. 还原数据库备份（若新版本改了表结构）：`cp server/meeting_assistant.db.bak.xxx server/meeting_assistant.db`；
3. 重新构建前端、重启服务。

> 数据库迁移为「只增列」式轻量迁移，正向兼容性好；但跨大版本回滚前务必备份。

---

## 十二、常见问题排查

| 现象 | 可能原因 | 处理 |
|------|----------|------|
| `ModuleNotFoundError: No module named 'flask'` | 未激活/未指向 venv | 用 `server/venv/bin/python` 启动，或 `source venv/bin/activate` |
| 启动报端口占用 | 已有运行实例或其他服务监听 | 检查已有启动终端、systemd 实例和端口配置。脚本只清理身份核实的本项目残留，不要按端口结束进程 |
| 转写/总结接口返回 503 | 模型服务未起或未就绪 | 查 `server/logs/funasr.log`、`summary.log`；确认 `.env` 端点正确 |
| 模型首次启动卡住 | 联网下载大模型 | 预下载（第五步）或配 `HF_ENDPOINT=https://hf-mirror.com` |
| 前端能开页面但接口跨域报错 | CORS 未放行前端域名 | 后端 `.env` 设 `CORS_ORIGINS=<前端地址>` |
| 实时会议连不上 WebSocket | Nginx 未配 Upgrade 头 / token 失效 | 检查 `/ws/` 反代配置；确认登录态 token |
| 显存 OOM | 多模型同卡叠加 | 关闭 Qwen3-ASR（`OFFLINE_ASR_USE_QWEN=0`）；总结开 `SUMMARY_QUANTIZATION=4bit`；FunASR 设 `FUNASR_DEVICE=cpu` |
| 总结生成很慢（数分钟） | Qwen3 深度思考模式 | 正常；可在 `.env` 关 `SUMMARY_ENABLE_THINKING=0` 降时延 |
| `transformers>=5` 装不上 | 主 venv Python < 3.10 | 用 `--split-summary-venv --summary-python python3.10` 分离环境 |
| 前端刷新子路由 404 | Nginx 未配 history fallback | `try_files $uri $uri/ /index.html;` |

---

## 附：相关文档索引

- [项目总览 README](../README.md)
- [完整项目架构 ARCHITECTURE.md](ARCHITECTURE.md)
- [服务器采购与资源方案 SERVER_DEPLOYMENT_GUIDE.md](SERVER_DEPLOYMENT_GUIDE.md)
- [HTTPS/WSS 轻量鉴权方案](HTTPS_WSS_LIGHTWEIGHT_AUTH_SCHEME.md)
- [完整 API 文档 API_DOC.md](../API_DOC.md)
- 配置权威来源：`server/.env.example`

---

*本文档聚焦会议助手 PC 端前端 + 后端 + 本地模型服务的安装、模型下载与部署发布。*
