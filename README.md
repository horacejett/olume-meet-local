# OLume 会议本地版（AI Recording）

基于 **Qwen3-ASR**、**FunASR**、**Qwen3.5-4B** 的本地化会议转录与总结系统，同时包含 B端管理后台。

本仓库以 [keepreal-kaka/airecording](https://gitee.com/keepreal-kaka/airecording/tree/6e8ebbcd0872507677627a2c2d1275097cacda34) 的 `master` 提交 `6e8ebbcd0872507677627a2c2d1275097cacda34` 为起点。上游历史中有会议录音和凭据，因此从清理后的源码快照开始独立迭代，未导入原始历史、录音、会议原件和运行数据库。

**本地版支持一键启动。** 新机器先完成[环境初始化](#快速启动)和模型准备，之后在仓库根目录执行 `./start.sh`。量化 Qwen ASR 由外部独立部署。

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

### 本机开发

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

### 一键启动

支持 Linux 和 macOS。已有环境升级时，先执行一次 `server/venv/bin/python -m pip install -r server/requirements.txt` 补齐进程检查依赖 psutil。模型相关依赖、权重、FFmpeg 和 ffprobe 需事先准备好。独立部署量化 Qwen ASR 后，在 `server/.env` 填写 `QWEN_ASR_ENDPOINT_FOR_OFFLINE`、`QWEN_ASR_MODEL_NAME` 和实际服务所需的鉴权。旧配置中的 `START_QWEN_ASR` 不生效。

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

**停止和异常重启**。正常退出按 Ctrl+C。异常退出后，在原目录用原账号重新执行相同命令。应用层和模型层各有一把进程锁。脚本确认相应启动器已退出后，会核对系统用户、项目目录、进程组和启动标记，回收遗留进程后再检查端口。保留 `server/.run/`，锁文件存在不代表程序在运行。重复启动、其他程序占用端口或归属无法核实，脚本会保留现有进程并提示冲突。不得按端口批量结束进程。若模型在会议期间退出，请先保存录音，再查日志并重启。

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
