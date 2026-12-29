# AI Recording 会议助手 - Agent 指南

## 项目概述

本地化会议转录与总结系统 + B端管理后台。

| 子项目 | 技术栈 | 说明 |
|--------|--------|------|
| `client/` | React 18 + Vite + TypeScript + Tailwind | 会议助手 H5/PC 前端 |
| `server/` | Flask + JWT + WebSocket + SQLite | 会议助手后端 API |
| `cool-admin-vue/` | Vue3 + TypeScript + Element Plus + Vite | B端管理后台前端 |
| `cool-admin-midway/` | Node.js + Midway + TypeORM + MySQL | B端管理后台后端 |
| 模型服务 | Qwen3-ASR、FunASR、Qwen3.5-4B | 本地 LLM + ASR 模型 |

---

## 启动命令

### 会议助手（主项目）

```bash
# 推荐：模型和应用分层启动
./start-models.sh      # 仅启动 FunASR 和 Qwen3.5 纪要服务
./start-app.sh         # 启动网关(8787) + 后端(9527) + 前端(5173)
./start-app.sh --no-client  # 仅网关 + 后端

# 全部一起启动
./start.sh

# 仅核对启动配置
./start.sh --check

# 移动端 H5
npm --prefix client_mobile run dev:h5
```

**启动前检查**:
- `server/.env` 必须存在（从 `server/.env.example` 复制）
- 量化 Qwen ASR 独立部署。预先准备模型权重，按 server/.env 配置使用缓存。

### B端管理后台

```bash
# 后端 (cool-admin-midway)
cd cool-admin-midway
npm i
npm run dev        # 开发模式 (默认端口 8001)
npm run build     # 生产构建

# 前端 (cool-admin-vue)
cd cool-admin-vue
npm i
npm run dev       # 开发模式 (默认端口 9000)
npm run build     # 生产构建
```

---

## 服务端口

| 服务 | 端口 | 说明 |
|------|------|------|
| 前端开发 | 5173 | Vite dev server (会议助手) |
| 后端 API | 9527 (`run.py`) / 5000 (`app.py`) | Flask 主服务 (会议助手) |
| 模型网关 | 8787 | 转发 ASR/摘要到本地模型 |
| Qwen3-ASR | 8000（示例） | 独立部署的量化会后转写服务 |
| FunASR | 10095 | 离线 ASR + 说话人分离 |
| 总结服务 | 8001 | Qwen3.5-4B 推理 |
| **B端后台前端** | 9000 | cool-admin-vue 开发服务器 |
| **B端后台后端** | 8001 | cool-admin-midway API 服务 |

---

## 开发环境

### 前端 (`client/`)

```bash
cd client && npm install
npm run dev    # 开发 (http://localhost:5173，/api 代理到 127.0.0.1:9527)
npm run build  # 生产构建
npm run lint   # ESLint 检查
```

### 后端 (`server/`)

```bash
cd server
source venv/bin/activate   # 激活虚拟环境 (必须!)
python run.py              # 启动服务 (端口 9527)
```

**注意**: `ModuleNotFoundError: No module named 'flask'` = 未激活 venv

### Python 虚拟环境

- `server/venv` - 主后端 (Flask 等)
- `server/venv_summary` - 总结服务 (transformers)
- `server/venv_vllm` - vLLM (Qwen3-ASR)

---

## 数据库

### 会议助手
- **默认**: `server/meeting_assistant.db` (SQLite)
- **自定义**: 设置 `SQLITE_DB_PATH` 环境变量
- **迁移**: 轻量级迁移在 `app.py` 的 `_ensure_legacy_columns()`，生产环境建议用 Alembic

### B端管理后台
- **MySQL**: 通过云数据库连接（连接信息在 `cool-admin-midway/src/config`)
- **ORM**: TypeORM

---

## 前端/后端 API 代理

开发环境 Vite 配置：`/api` → `http://127.0.0.1:9527`

---

## 关键配置文件

- `server/.env` - 运行时环境变量
- `server/.env.example` - 全部配置项注释
- `server/requirements.txt` - Python 依赖
- `client/package.json` - Node 依赖
- `cool-admin-midway/src/config/` - B端后端配置
- `cool-admin-vue/src/config/` - B端前端配置

---

## 关键架构点

### JWT 认证（会议助手）
- `Authorization: Bearer <token>` 请求头
- WebSocket 认证：`?token=<JWT>` (URL 参数)
- Token 黑名单：`TokenBlocklist` 表

### 会议状态机
```
CREATED → UPLOADED → TRANSCRIBING → COMPLETED
                   ↘ FAILED → TRANSCRIBING (resume)
```

### 实时转录 (WebSocket)
- 路径: `/ws/meetings/<id>/realtime?token=<JWT>`
- 客户端发送二进制音频，服务器返回 `partial_transcript` / `final_transcript`

### B端管理后台 - 多租户数据隔离
- 租户（Tenant）→ 员工（Employee）→ 算力盒子（ComputeBox）模型
- 所有业务数据按 `tenant_id` 隔离
- 员工归属租户，租户管理员可管理本租户数据

### 轻量级迁移（会议助手）
- 不用 Alembic
- `app.py` 启动时自动执行 `_ensure_legacy_columns()` 检测并添加缺失列

---

## 文档索引

- `README.md` - 项目总览
- `API_DOC.md` - 完整 API 文档 (会议助手, 51 个接口)
- `docs/ARCHITECTURE.md` - 完整项目架构 (实时/离线/总结/focus/refine/模型治理 全链路)
- `docs/SERVER_DEPLOYMENT_GUIDE.md` - 部署指南
- `docs/B端管理后台开源方案调研.md` - B端管理后台选型调研
- `docs/多租户管理后台调研报告.md` - 多租户方案对比报告
- `docs/OPENCODE交接-租户员工模型-2026-04-21.md` - 租户员工模型交接文档
- `server/README.md` - 后端说明
- `cool-admin-midway/README.md` - B端后端说明
- `cool-admin-vue/README.md` - B端前端说明

---

## 常见陷阱

1. **venv 未激活**: 绝大多数 `ModuleNotFoundError` 的原因
2. **端口冲突**: 启动前检查 8000/8001/8787/9527/10095 是否被占用
3. **模型未下载**: 首次启动会联网下载，可设 `HF_HUB_OFFLINE=1` / `MODELSCOPE_OFFLINE=1` 跳过
4. **前端代理**: Vite 只代理 `/api`，其他路径直接请求后端端口
5. **.env 缺失**: `server/.env` 不存在会导致配置读取失败
6. **cool-admin 后端端口**: B端后端默认占用 8001，与总结服务端口冲突，启动前确认端口占用情况

---

## 技术栈

**会议助手后端**: Flask, Flask-Sock, Flask-SQLAlchemy, Flask-JWT-Extended, Flask-CORS, SQLite
**会议助手前端**: React 18, TypeScript, Vite, Tailwind CSS, React Router, Axios, Headless UI
**会议助手模型**: Qwen3-ASR-1.7B, FunASR paraformer-zh-diar, Qwen3.5-4B
**B端管理后台后端**: Node.js, TypeScript, Midway.js, TypeORM, MySQL
**B端管理后台前端**: Vue 3, TypeScript, Vite, Element Plus, Pinia
