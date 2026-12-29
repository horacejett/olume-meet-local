# 服务器部署方案（Qwen3-ASR + FunASR + Qwen3.5-4B + Flask）

> 三模型 + Flask 后端的服务器采购与部署策略：单机部署（方案 A）。

---

## 一、各组件资源需求汇总

| 组件 | 显存 (GPU) | 内存 (RAM) | CPU | 说明 |
|------|------------|------------|-----|------|
| **Qwen3-ASR-1.7B** | ~5GB | ~4GB | 4核+ | 实时流式 ASR，常驻 |
| **FunASR paraformer-zh-diar** | ~3–4GB | ~4GB | 4核+ | 离线转写 + 实时说话人滑动窗口 |
| **Qwen3.5-4B** | ~8GB | ~5GB | 4核+ | 会议总结 LLM，启动即预热 |
| **Flask 后端** | 0 | ~2GB | 2核 | 轻量，可与模型同机 |

### 并发场景与显存峰值

| 场景 | 同时加载的模型 | 显存峰值 |
|------|----------------|----------|
| 实时会议进行中 | Qwen3-ASR + FunASR | ~9GB |
| 离线转写中 | FunASR | ~4GB |
| 会议结束生成总结 | Qwen3.5-4B | ~8GB |
| **最坏情况**（实时 + 会后总结重叠） | 三者同时 | ~15–16GB |

---

## 二、方案 A：单机部署

**适用**：单会议室、并发会议 ≤ 2、国企内网、预算有限。

| 项目 | 配置 |
|------|------|
| **GPU** | 1 × NVIDIA 24GB（RTX 4090 / A10 / L4 / T4 24GB） |
| **CPU** | 16 核+ |
| **内存** | 32GB |
| **存储** | 256GB SSD（系统 + 模型缓存） |
| **网络** | 千兆内网 |

**显存分配**（单卡 24GB）：
- vLLM 会议总结：~9.6GB（`VLLM_GPU_MEMORY_UTILIZATION=0.4`，需模型+KV cache）
- Qwen3-ASR：不预设显存占用比例，使用 vLLM 默认策略
- FunASR 离线+说话人：~4GB（使用剩余显存，不足时可设 `FUNASR_DEVICE=cpu`）
- `VLLM_MAX_MODEL_LEN=2048` 降低 KV 占用，会议总结足够

**优点**：
- 部署简单，无跨机网络
- 延迟低，服务间走 localhost
- 采购与运维成本低
- 适合国企内网、单点部署

**缺点**：
- 单点故障，需做好备份与恢复
- 多会议室高并发时可能显存紧张

---

## 三、云厂商机型参考（方案 A）

### 阿里云

| 机型 | GPU | 显存 | 说明 |
|------|-----|------|------|
| **gn7i** | NVIDIA A10 | 24GB | 方案 A 单机 |
| **gn7** | NVIDIA A100 | 40/80GB | 显存富余 |

### 腾讯云

| 机型 | GPU | 显存 | 说明 |
|------|-----|------|------|
| **GN7vw** | NVIDIA L4 | 24GB | 方案 A |
| **GN10Xp** | NVIDIA V100 | 32GB | 方案 A 富余 |

### 华为云 / 天翼云

- 选择 24GB 显存规格（如 A10、L4）对应方案 A

---

## 四、架构示意（方案 A）

```
┌─────────────────────────────────────────────────────────────────┐
│  单台服务器（24GB GPU + 32GB RAM）                                │
├─────────────────────────────────────────────────────────────────┤
│  GPU 0 (24GB)                                                    │
│  ├ Qwen3-ASR-1.7B     :8000    (~5GB)  实时 ASR                  │
│  ├ FunASR paraformer   :10095   (~4GB)  离线 + 说话人             │
│  └ Qwen3.5-4B (vLLM) :8001 (~8GB) 会议总结                        │
│                                                                  │
│  CPU 进程                                                         │
│  └ Flask 后端         :5000/9527        业务 API + WebSocket     │
└─────────────────────────────────────────────────────────────────┘
```

**理由**：
1. 三模型显存合计 ~15GB，24GB 卡有余量
2. 部署简单，适合国企内网
3. 延迟最低，无跨机调用
4. 成本可控，单机即可满足典型会议场景

---

## 五、端口规划

| 服务 | 端口 | 说明 |
|------|------|------|
| Gateway | 8787 | 统一代理 ASR/总结，后端请求此处 |
| Backend (Flask) | 9527 | 主 API + WebSocket |
| Client (Vite) | 5173 | 前端开发服务器 |
| Qwen3-ASR | 8000 | 流式 ASR（qwen-asr-serve） |
| 会议总结 HTTP 包装 | 8001 | 接收转录并调用 vLLM |
| vLLM (Qwen3.5-4B) | 8002 | 会议总结 LLM |
| FunASR | 10095 | 离线转写 + 说话人分离 |

---

## 五.1、生产环境一键启动与模型安装

### 1. 安装基础依赖与模型依赖（推荐：vLLM 与 ASR 分离 venv）

```bash
# 1) 创建虚拟环境并安装 Flask 等
cd server
python3 -m venv venv
./venv/bin/pip install -r requirements.txt

# 2) 安装模型依赖（推荐分离 venv：ASR/FunASR 在 venv，Summary 在 venv_summary）
# 默认会创建 server/venv_summary，并在其中安装 transformers>=5,<6
./scripts/install_models.sh --split-summary-venv

# 3) 可选：同时预下载模型
./scripts/install_models.sh --split-summary-venv --download-models
```

### 2. 配置环境变量

将 `server/.env.example` 中与模型、网关相关的配置合并到 `server/.env`，重点包括：

- `REALTIME_ASR_ENDPOINT=http://127.0.0.1:8787/asr/realtime`
- `OFFLINE_ASR_ENDPOINT=http://127.0.0.1:8787/asr/offline`
- `SUMMARY_HTTP_ENDPOINT=http://127.0.0.1:8787/summary`
- `REALTIME_DIARIZATION_ENDPOINT=http://127.0.0.1:10095/diarize`
- `GATEWAY_MODE=local`
- `LOCAL_REALTIME_ASR_ENDPOINT`、`LOCAL_OFFLINE_ASR_ENDPOINT`、`LOCAL_SUMMARY_ENDPOINT`（见 .env.example）

若使用 Summary 独立虚拟环境，还需配置：
- `SUMMARY_SERVER_PYTHON=/path/to/server/venv_summary/bin/python`

**显存权重**（单卡 24GB，vLLM/Qwen3-ASR 需模型+KV cache，0.25 过小会报错）：
- `VLLM_GPU_MEMORY_UTILIZATION=0.4`、`VLLM_MAX_MODEL_LEN=2048`
- Qwen3-ASR 不预设显存占用比例，使用 vLLM 默认策略
- FunASR 使用剩余显存；不足时设 `FUNASR_DEVICE=cpu`

### 3. 一键启动

在项目根目录执行：

```bash
./start.sh
```

- 会依次启动：vLLM(8002) → Qwen3-ASR(8000) → FunASR(10095) → 会议总结服务(8001) → 网关(8787) → 后端(9527) → 前端(5173)。
- 生产环境仅支持真实模型调用，无 mock 回退，请确保 ASR/总结等模型服务已正确配置并启动。
- 仅启动业务服务、不启动模型：`./start.sh --no-models`
- 不启动前端：`./start.sh --no-client`

### 4. 健康检查

后端提供模型健康接口（若已实现），可检查各 provider（ASR、总结、说话人）是否可用。日志位于 `server/logs/`（gateway.log、backend.log、vllm.log、qwen_asr.log、funasr.log、summary.log）。

---

## 六、采购清单示例（方案 A）

| 项目 | 规格 | 预算参考 |
|------|------|----------|
| 服务器 | 1U/2U 机架式，支持单卡 GPU | - |
| GPU | NVIDIA RTX 4090 24GB / A10 24GB / L4 24GB | 按市价 |
| CPU | Intel Xeon / AMD EPYC 16核+ | - |
| 内存 | 32GB DDR4 | - |
| 系统盘 | 256GB NVMe SSD | - |
| 数据盘 | 500GB+（音频、数据库） | 可选 |
| 操作系统 | Ubuntu 22.04 LTS | - |

**云主机**：按需选择 24GB 显存规格，月费约 3000–8000 元（视厂商与地域）。

---

*文档版本：v1.1 | 更新日期：2026-03-10 | 方案 A 单机 + Qwen3.5-4B 会议总结*
