# OLume 会议本地版（AI Recording）

基于 **Qwen3-ASR**、**FunASR**、**Qwen3.5-4B** 的本地化会议转录与总结系统，同时包含 B端管理后台。

本仓库以 [keepreal-kaka/airecording](https://gitee.com/keepreal-kaka/airecording/tree/6e8ebbcd0872507677627a2c2d1275097cacda34) 的 `master` 提交 `6e8ebbcd0872507677627a2c2d1275097cacda34` 为起点。上游历史中有会议录音和凭据，因此从清理后的源码快照开始独立迭代，未导入原始历史、录音、会议原件和运行数据库。

**新机首次安装用 [./install.sh](#新机一键安装)，以后启动用 [./start.sh](#一键启动)。** 量化 Qwen ASR 由外部独立部署。

## 录音与转写

新安装按 [配置示例](server/.env.example) 默认会中只录音，支持标记重点，结束后自动转写。网页、小程序和手动 Folio 同步可选择本地或火山引擎。网页与微信 Folio 会议可在建会时开启本地或火山实时字幕。火山默认关闭，启用后也须确认外发。纪要、纠错和问答沿用本地 Qwen3.5-4B。

- [阶段 1–4 交付与新机联调清单](docs/本地语音联调.md)覆盖推荐配置、已验证范围和故障恢复。
- [语音预检](docs/语音预检.md)可离线核对配置，再用新机器上的量化 Qwen ASR 验证。
- [火山配置](docs/volcengine.md)说明实时识别、账号授权、私有音频中转、云声纹和清理。
- [浏览器中断后续录](docs/本地语音联调.md#浏览器中断后续录)说明如何在原会议找回缓存、分段续录、保存和回听。

## 项目结构

```
olume-meet-local/
├── client/                    # 会议助手前端 (React 18 + Vite + Tailwind)
├── client_mobile/             # 移动端与微信小程序
├── server/                    # 会议助手后端 (Flask + SQLite)
├── cool-admin-vue/           # B端管理后台前端 (Vue3 + Element Plus)
├── cool-admin-midway/         # B端管理后台后端 (Node.js + Midway + MySQL)
├── docs/                      # 架构文档与调研报告
└── scripts/                   # 启动脚本
```

## 子项目说明

### 会议助手

- **前端** `client/` — React 18 + TypeScript + Vite + Tailwind + React Router
- **后端** `server/` — Flask + JWT + WebSocket + SQLite
- **模型** — FunASR（实时与离线识别、说话人分离）、Qwen3-ASR（混合模式精转）、Qwen3.5-4B（会议总结）

### B端管理后台

- **前端** `cool-admin-vue/` — Vue3 + TypeScript + Element Plus + Pinia + Vite
- **后端** `cool-admin-midway/` — Node.js + TypeScript + Midway + TypeORM + MySQL
- **功能** — 租户管理、员工管理、算力盒子配置
- **特性** — 多租户数据隔离、RBAC权限体系

---

## 快速启动

### 新机一键安装

面向 Ubuntu / Debian、NVIDIA GPU 和 Python 3.10 以上环境，建议 Python 3.11。先装好显卡驱动，确认 `nvidia-smi -L` 能列出显卡。以日常运行会议系统的账号执行，缺少系统包时安装器会调用 sudo。请预留下载模型和两套 PyTorch 环境所需的磁盘空间。

```bash
git clone --branch feat/record-only-volcengine-asr --single-branch https://github.com/horacejett/olume-meet-local.git
cd olume-meet-local
./install.sh
```

已经拉过这个分支时，进入仓库直接执行最后一行。安装完成后核对 `server/.env` 中的外部转写设置，再运行 `./start.sh`。安装器不启动常驻服务，也不安装显卡驱动、vLLM、原版 Qwen ASR 或可选 ForcedAligner。

- **外部量化 ASR**。首次运行前可设置环境变量 `QWEN_ASR_ENDPOINT_FOR_OFFLINE`、`QWEN_ASR_MODEL_NAME`、`QWEN_ASR_API_STYLE` 和按需提供的 `QWEN_ASR_API_KEY`、`QWEN_ASR_HEALTH_ENDPOINT`。首次新建的 `server/.env` 会保存这些值。未指定时采用示例地址和模型名，实际服务可能不同。安装不请求外部 ASR。服务部署后可用 `server/venv/bin/python server/scripts/check_recognition.py --probe-qwen` 单独验证。
- **安装范围**。安装系统包、FFmpeg、后端和网页依赖，分别创建 `server/venv` 与 `server/venv_summary`。系统 Node.js 版本不足时使用项目目录下的 Node.js 22。安装器根据[官方版本组合](https://pytorch.org/get-started/previous-versions/#v280)固定 PyTorch、torchvision 和 torchaudio 版本。可用 `TORCH_INDEX_URL` 指向匹配驱动的 PyTorch 软件源，例如 `https://download.pytorch.org/whl/cu126`。在两套环境中分别检测 CUDA。
- **模型**。准备本地 FunASR、VAD、标点、说话人分离和声纹模型。允许实时转写时也准备流式模型。按 `SUMMARY_MODEL` 下载纪要模型，默认 Qwen3.5-4B。校验权重分片和分词器后再次离线核对缓存。下载时仅对安装子进程临时允许联网，保留运行时离线配置。默认使用 `server/.env.example` 所列的下载源，可在安装前设置 `HF_ENDPOINT` 或编辑已有配置。
- **重试和检查**。首次初始化生成两份独立随机密钥，`server/.env` 权限为 600。重跑前先正常停止应用和模型。安装器保留已有配置、数据库、录音和模型缓存，重新安装网页锁文件中的依赖。若已有配置的密钥为空，先按提示补齐。运行 `./install.sh --check` 只检查已安装的依赖、显卡、配置和纪要缓存，不下载或启动服务。FunASR 全组件和真实推理仍需安装或启动时验证。
- **可选参数**。`--skip-system` 跳过 apt，适用于管理员已准备好系统依赖的机器。`--no-client` 跳过网页端，检查和启动也要带上相同参数。安装器不处理 B 端管理后台或小程序打包。

### 本机开发

以下为手工初始化方式。完成一键安装后可直接跳到[一键启动](#一键启动)。

在仓库根目录初始化。以下命令仅在 `server/.env` 不存在时生成独立的本机密钥。录音默认保存在本地，会议数据存储在 SQLite 中。

```bash
python3.11 -m venv server/venv
server/venv/bin/python -m pip install -r server/requirements.txt
npm --prefix client ci
server/venv/bin/python - <<'PY'
from pathlib import Path
import os, secrets
env = Path('server/.env')
if not env.exists():
    text = Path('server/.env.example').read_text()
    for key in ('SECRET_KEY', 'JWT_SECRET_KEY'):
        text = text.replace(f'\n{key}=\n', f'\n{key}={secrets.token_hex(32)}\n')
    with open(env, 'x', opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
        f.write(text)
PY
```


### 本机运行配置（默认本地模型即本机 vLLM 链路、80 端口与系统配置）

本机部署后的默认模型模式为**本地模型（`modelMode = "local"`）**：模型运行在本机（如 `127.0.0.1`），即使通过本机 HTTP 接口调用也属于本地模型。默认链路为本机 vLLM 托管的 `qwen3.5-4b-awq`（`http://127.0.0.1:8000/v1`）负责纪要与纠错，`qwen3-asr-1.7b-awq`（`http://127.0.0.1:8002/v1/audio/transcriptions`，默认 `QWEN_ASR_API_STYLE=vllm`）负责离线转写；本地 FunASR 框架保留 VAD/说话人分离与混合转写能力。**在线/外部模型（`modelMode = "online"`）**特指公网或局域网其他机器上的模型服务，可单独配置接口地址、模型名、接口协议与 API Key。

- **系统配置页 `/settings`**：登录后从顶部“系统配置”或右上角设置菜单进入。包含“品牌与标题”（上传 PNG/JPG/WEBP Logo、自定义客户名称，标题显示为“客户名称 · 智能会议助手”，同步到各页标题和浏览器标签标题）、“模型配置”（本地模型/在线·外部模型切换、两组接口地址与模型名分开保存互不覆盖、在线 API Key 写而不读只显示是否已保存、连接测试；在线模式须填全接口地址与模型名方可保存启用）和“实时转写配置”（允许实时转写总开关、新会议默认实时开关，点击即自动保存，立即作用于新会议策略）。运行时设置保存在 `server/.run/` 下的 0600 JSON 文件中，后端、纪要服务和 FunASR 进程按文件修改时间自动读取，无需重启。
- **火山离线分片**：`VOLC_FILE_CHUNK_DURATION_SEC`（默认 1800 秒，范围 60–7200）控制火山文件识别的自动分段阈值；超限或返回 `45000132` 时自动分片，逐段按确定性派生 request ID 先查后提避免重复计费，合并时间戳和声纹别名后返回。火山默认仍关闭（`VOLC_ASR_ENABLED=0`）。
- **开机自启、异常拉起与残留清理**：仓库 `deploy/install_systemd.sh` 生成并启用 `olome-vllm-summary.service`、`olome-vllm-asr.service`、`olome-meet.service` 以及 `olome-watchdog.timer`（Nginx 使用系统自带服务）。所有服务由 systemd cgroup 托管（异常退出自动重启），看门狗每 30 秒检查健康接口（连续 3 次失败且过冷却期才重启，正在录音时不重启会议栈），启动前运行 `deploy/cleanup_stale.py` 按可执行文件和精确 argv 结构清理本系统残留进程。安装与启动命令：

  ```bash
  sudo bash deploy/install_systemd.sh --start
  # 日常运维
  sudo systemctl restart olome-meet.service
  sudo systemctl status olome-meet.service olome-watchdog.timer
  ```

- **80 端口网页入口**：本机 Nginx 监听 80 并反向代理到内部 Vite `127.0.0.1:5173`（内部各服务端口不变），因此直接访问 `http://127.0.0.1/` 即可打开会议系统。重装 `deploy/install_systemd.sh` 时以 `SUDO_USER` 识别普通运行账号，避免误以 root 运行模型。

### 一键启动

nginx 80/443 默认直接服务预构建前端 `/var/www/olume` 并直连后端 API/WS；前端代码改动后执行 `sudo ./deploy/sync_frontend_dist.sh`（约 5 秒完成构建与同步）。

局域网其他设备通过 HTTP IP 访问时浏览器会禁用麦克风权限，可执行 `sudo deploy/setup_https_nginx.sh` 开启 nginx HTTPS（443 与 80 共存、不强制跳转），再用 `https://<局域网IP>/` 访问麦克风功能。 若希望局域网电脑访问 HTTPS 完全不弹证书警告，只需每台电脑一次性安装根证书：浏览器下载 `http://<局域网IP>/olume-ca.crt` 后导入系统“受信任的根证书颁发机构”（Windows 管理员 PowerShell 也可执行 `Import-Certificate -FilePath .\olume-local-ca.crt -CertStoreLocation Cert:\LocalMachine\Root`），之后访问 `https://<局域网IP>/` 永久免提示。

支持 Linux 和 macOS。已有环境升级时，先执行一次 `server/venv/bin/python -m pip install -r server/requirements.txt` 补齐进程检查依赖 psutil 与拼音热词对齐依赖 pypinyin。模型相关依赖、权重、FFmpeg 和 ffprobe 需事先准备好。独立部署量化 Qwen ASR 后，在 `server/.env` 填写 `QWEN_ASR_ENDPOINT_FOR_OFFLINE`、`QWEN_ASR_MODEL_NAME` 和实际服务所需的鉴权。旧配置中的 `START_QWEN_ASR` 不生效。

```bash
./start.sh --check  # 可选，只核对启动参数、解释器和配置，不联网、不清理进程
./start.sh          # FunASR、Qwen3.5-4B、网关、后端和网页
```

脚本读取 `server/.env`，已有环境变量优先。启动时依次验证模型健康、网关、后端数据库和网页。模型使用已有环境和缓存设置，脚本不会安装依赖或部署量化 Qwen ASR。外部 ASR 的连通性和模型名需按[语音预检](docs/语音预检.md)单独验证。默认网页地址为 [127.0.0.1:5173](http://127.0.0.1:5173)，日志在 `server/logs/`。

| 需要启动的部分 | 命令 |
|---|---|
| 模型、网关和后端，跳过网页 | `./start.sh --no-client` |
| 仅 FunASR 和纪要模型 | `./start-models.sh` 或 `./start.sh models` |
| 已有独立模型时启动应用 | `./start-app.sh`、`./start.sh app` 或 `./start.sh --no-models` |
| 仅网关和后端 | `./start-app.sh --no-client` |

**停止和异常重启**。正常退出按 Ctrl+C。异常退出后，在原目录用原账号重新执行相同命令。应用层和模型层各有一把进程锁。脚本确认相应启动器已退出后，会核对系统用户、项目目录、进程组和启动标记，回收遗留进程后再检查端口。保留 `server/.run/`，锁文件存在不代表程序在运行。重复启动、其他程序占用端口或归属无法核实，脚本会保留现有进程并提示冲突。若模型在会议期间退出，请先保存录音，再查日志并重启。

**分进程调试**。以下命令可分别在三个终端运行。不要与一键启动重复运行同一服务。

```bash
(cd server && venv/bin/python -m flask --app gateway.app:app run --host 127.0.0.1 --port 8787 --no-reload)
(cd server && venv/bin/python -m flask --app app:app run --host 127.0.0.1 --port 9527 --no-reload)
npm --prefix client run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

打开[本地网页](http://127.0.0.1:5173)注册账号。可分别检查[后端和 SQLite](http://127.0.0.1:9527/api/health) 与[网关](http://127.0.0.1:8787/health)的运行状态。这些检查不验证模型推理。

### 本地模型

实时转录、离线识别和纪要生成需要另行准备模型环境和权重。按[部署文档](docs/DEPLOYMENT_GUIDE_FULL.md)核对 GPU、模型依赖、缓存和参数。示例配置启用了离线混合模式。请独立管理量化 Qwen ASR，确认转写接口与实际服务模型名。使用火山实时或会后转写时，无需启动本地语音模型。

在 `server/` 下使用各自的模型环境运行以下入口。启动前向各进程传入所需环境变量，尤其是缓存路径与设备配置。手工启动的模型进程需单独传入配置。手工运行后端时，按需拉起的子进程会继承服务端环境。通过启动脚本运行的后端只连接已有模型，避免在应用层重复拉起模型。

| 服务 | 入口 | 端口 |
|---|---|---|
| FunASR | `FUNASR_HOST=127.0.0.1 python -m model_services.funasr_server` | 10095 |
| Qwen3.5 纪要 | `SUMMARY_SERVER_HOST=127.0.0.1 python -m model_services.summary_server` | 8001 |
| Qwen3-ASR 混合精转 | 独立启动量化服务，配置 `QWEN_ASR_ENDPOINT_FOR_OFFLINE` | 按服务配置 |

### 小程序与设备

将 `client_mobile/.env.example` 复制为 `client_mobile/.env.development`，为真机或打包环境指定设备可访问的 `VITE_API_BASE` 和授权地址。未配置会议服务地址时，HTTP 与 WebSocket 默认使用 127.0.0.1:9527。真机需要可达的盒子地址，微信登录返回的 boxUrl 仍优先。微信签名登录使用的 `BOX_UUID` 需与授权服务一致。Folio 示例通过微信开发者工具构建 npm 依赖，设备密钥由运行时配置 `folio.protocolAesKey` 提供。

### B端管理后台

这是独立的可选服务。复制 `cool-admin-vue/.env.example` 为同目录的 `.env`，另行设置管理员密码。原始管理员口令已禁用。通过环境变量配置 `MYSQL_PASSWORD`、`MIDWAY_KEYS`、`ADMIN_JWT_SECRET` 和 `USER_JWT_SECRET`。未配置的签名密钥会随机生成，重启后旧会话会失效。微信授权还需 `WECHAT_MINI_APP_ID` 和 `WECHAT_MINI_APP_SECRET`。与纪要模型同机部署时需避开端口 8001。

```bash
# 后端
(cd cool-admin-midway && npm i && npm run dev)

# 前端
(cd cool-admin-vue && npm i && npm run dev)
```

---

## 服务端口

| 服务 | 端口 | 所属 |
|------|------|------|
| 会议助手前端 | 5173 | client/ |
| 会议助手后端 | 9527 / 5000 | server/ |
| 模型网关 | 8787 | 模型服务 |
| Qwen3-ASR | 8000 | 模型服务 |
| FunASR | 10095 | 模型服务 |
| 总结服务 | 8001 | 模型服务 |
| B端后台前端 | 9000 | cool-admin-vue/ |
| B端后台后端 | 8001 | cool-admin-midway/ |

---

## 环境要求

### 会议助手

- **Python**: 3.10+ (推荐 3.11)
- **Node.js**: 18+
- **模型推理**: 需要 GPU (Qwen3.5-4B 总结)

### B端管理后台

- **Node.js**: 18+
- **MySQL**: 8.0+ (B端后端使用)
- **JDK**: 可选 (如有Java模块集成需求)

---

## 导入时的验证结果

以下保留初次导入记录。阶段 1–3 已修复表中五项失败，最新验证见[联调清单](docs/本地语音联调.md)。

导入时网页构建成功，网页端 10 项、小程序端 21 项测试通过。使用临时 SQLite 库实测了前端代理、注册、登录、创建和查询会议。未运行 GPU 模型、真机录音或管理后台。

在仓库根目录运行以下命令复测。后端用 pytest 加载 tests/conftest.py，默认使用内存数据库和临时上传目录。跨进程恢复测试另外使用临时 SQLite 文件。

```bash
npm --prefix client test
npm --prefix client run build
node --test client_mobile/tests/*.test.mjs
server/venv/bin/python -m pip install pytest
(cd server && venv/bin/python -m pytest -q tests)
```

后端导入基线为 239 项通过、5 项失败。另有 1 项离线性能测试缺少测试音频而跳过，可用 `PERF_TEST_AUDIO` 指向自备测试音频。

| 测试文件 | 已知差异 |
|---|---|
| `test_m132_fixes.py` | 3 项转录快照测试引用了当前源码中缺失的 `_snapshot_transcript_segments` |
| `test_folio_offline_records.py` | 更新时未传文件大小，产生了新的记录 ID |
| `test_meeting_scheduler.py` | 用例预期拒绝第二场会议，当前实现释放了数据库中不存在的第一场会议的占用 |

## 文档

- [完整项目架构 (实时/离线/总结/模型治理 全链路)](docs/ARCHITECTURE.md)
- [服务器部署方案](docs/SERVER_DEPLOYMENT_GUIDE.md)
- [API 文档](API_DOC.md)
- [B端管理后台开源方案调研](docs/B端管理后台开源方案调研.md)
- [多租户管理后台调研报告](docs/多租户管理后台调研报告.md)
- [租户员工模型交接文档](docs/OPENCODE交接-租户员工模型-2026-04-21.md)

---

## 技术栈

| 组件 | 技术 |
|------|------|
| 会议助手前端 | React 18, TypeScript, Vite, Tailwind CSS, React Router, Axios |
| 会议助手后端 | Flask, Flask-Sock, Flask-SQLAlchemy, Flask-JWT-Extended, SQLite |
| ASR 模型 | Qwen3-ASR-1.7B, FunASR paraformer-zh-diar |
| 总结模型 | Qwen3.5-4B (transformers) |
| B端前台 | Vue 3, TypeScript, Element Plus, Pinia, Vite |
| B端后台 | Node.js, TypeScript, Midway.js, TypeORM, MySQL |
