#!/usr/bin/env python3
"""预下载并校验 FunASR paraformer-zh-streaming 流式 ASR 模型（实时主链路）。

2026-05-13 起实时 ASR 由 Qwen3-ASR vLLM 切到 FunASR paraformer-zh-streaming
（CIF 架构，物理上不会复读）。本脚本在首次部署 / 升级时把模型预下载到
ModelScope cache，避免 funasr_server 启动时再阻塞下载。

用法:
  # 走 server 的 venv（推荐；与 scripts/install_funasr_model.py 行为一致）
  ./server/venv/bin/python scripts/install_funasr_streaming_model.py

  # 或直接用当前解释器
  python scripts/install_funasr_streaming_model.py

环境变量:
  FUNASR_STREAMING_MODEL_ID   alias 或 modelscope 完整 id；默认 paraformer-zh-streaming
                              支持 alias: paraformer-zh-streaming / paraformer-zh-online /
                              paraformer-streaming
                              完整 id 例: iic/speech_paraformer_asr_nat-zh-cn-16k-common-vocab8404-online
  MODELSCOPE_CACHE            ModelScope 缓存目录；默认 ~/.cache/modelscope
  FUNASR_STREAMING_DEVICE     仅影响校验阶段；默认强制 cpu，避免无 GPU / driver 不匹配
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER = os.path.join(ROOT, "server")
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

# 下载 + 校验阶段强制 CPU，避免 CUDA 缺失 / driver 不匹配导致脚本失败
# （生产推理时 FUNASR_STREAMING_DEVICE 由 server/.env 控制，与本脚本无关）
os.environ.setdefault("FUNASR_STREAMING_DEVICE", "cpu")
os.environ.setdefault("FUNASR_DEVICE", "cpu")


def resolve_streaming_model_id(value: str | None) -> str:
    """与 server/model_services/funasr_server.py 中
    ``_resolve_streaming_model_id`` 行为保持完全一致。
    """
    model_id = (value or "").strip()
    if not model_id:
        return "paraformer-zh-streaming"
    aliases = {
        "paraformer-zh-online": "paraformer-zh-streaming",
        "paraformer-streaming": "paraformer-zh-streaming",
    }
    return aliases.get(model_id, model_id)


def main() -> int:
    model_id = resolve_streaming_model_id(os.environ.get("FUNASR_STREAMING_MODEL_ID"))
    ms_cache = os.environ.get("MODELSCOPE_CACHE") or os.path.expanduser("~/.cache/modelscope")

    print(f"预下载 FunASR streaming ASR 模型: {model_id}")
    print(f"  缓存目录: {ms_cache}")
    print("  paraformer-zh-streaming ≈70MB（CIF 架构，实时主链路）")
    print("  默认从 ModelScope 下载，国内网络可直连，首次较慢")
    print("")

    try:
        from funasr import AutoModel
    except ImportError as exc:
        print(f"未安装 funasr: {exc}", file=sys.stderr)
        print("请先在 server/venv 中执行: pip install 'funasr[all]>=1.0.0'", file=sys.stderr)
        return 1

    try:
        model = AutoModel(
            model=model_id,
            device="cpu",
            disable_update=True,
        )
        print("模型加载成功（已落入本地缓存）。")
    except Exception as exc:
        print(f"模型加载 / 下载失败: {exc}", file=sys.stderr)
        print("常见原因:", file=sys.stderr)
        print("  1) 网络不可达 ModelScope；可重试或配置代理", file=sys.stderr)
        print("  2) modelscope 包过旧；尝试: pip install -U modelscope", file=sys.stderr)
        print("  3) 磁盘不足或缓存目录无写入权限", file=sys.stderr)
        return 1

    print("")
    print("跑一次 600ms 静音 PCM 推理校验流式协议 ...")
    try:
        import numpy as np

        # paraformer-zh-streaming chunk_size[1]=10 → 一个 chunk = 10 帧 × 60ms = 600ms
        # 16kHz 单通道下 = 10 * 60 * 16 = 9600 samples
        chunk_samples = 10 * 60 * 16
        speech_chunk = np.zeros(chunk_samples, dtype=np.float32)
        cache: dict = {}
        out = model.generate(
            input=speech_chunk,
            cache=cache,
            is_final=True,
            chunk_size=[0, 10, 5],
            encoder_chunk_look_back=4,
            decoder_chunk_look_back=1,
        )
        text = ""
        if isinstance(out, list) and out and isinstance(out[0], dict):
            text = str(out[0].get("text", ""))
        print(f"推理校验通过（返回 {len(out) if isinstance(out, list) else 0} 段，静音 text='{text}'）。")
    except Exception as exc:
        print(f"推理校验失败（不影响下载完成，仅说明运行时可能需调参）: {exc}", file=sys.stderr)
        return 1

    print("")
    print("下载 + 校验完成。下一步：")
    print("  1) 确认 server/.env 已包含：")
    print("     FUNASR_STREAMING_ENDPOINT=ws://127.0.0.1:10095/ws/asr/streaming")
    print("     FUNASR_STREAMING_CHUNK_SIZE=0,10,5")
    print("     FUNASR_STREAMING_ENCODER_LOOK_BACK=4")
    print("     FUNASR_STREAMING_DECODER_LOOK_BACK=1")
    print("  2) 重启 FunASR：./start-models.sh （或单独重启 funasr_server）")
    print("  3) 探活：curl -s http://127.0.0.1:10095/health | jq .streaming")
    print("     期望: status=\"ready\", modelId=\"paraformer-zh-streaming\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())
