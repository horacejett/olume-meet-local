#!/usr/bin/env python3
"""预下载并校验 FunASR paraformer-zh-diar 模型（使用 CPU 确保无 GPU 也能成功）。"""
import os
import sys

# 使用 server 的 venv 或当前解释器
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER = os.path.join(ROOT, "server")
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

# 强制 CPU 下载/加载，避免 CUDA 未安装导致失败
os.environ["FUNASR_DEVICE"] = "cpu"


def resolve_funasr_model_id(value: str | None) -> str:
    model_id = (value or "").strip()
    if not model_id:
        return "iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch"
    aliases = {
        "paraformer-zh-diar": "iic/speech_paraformer-large-vad-punc_asr_nat-zh-cn-16k-common-vocab8404-pytorch",
    }
    return aliases.get(model_id, model_id)

def meeting_model():
    """Use the exact runtime choices, but never accept a degraded diarizer on install."""
    from model_services.funasr_server import _get_model, _get_speaker_embedding_model
    model = _get_model()
    for field in ("vad_model", "punc_model", "spk_model"):
        if getattr(model, field, None) is None:
            raise RuntimeError(f"FunASR 缺少 {field}，请检查模型缓存和依赖")
    _get_speaker_embedding_model()
    return model


def main():
    try:
        if "--meeting" in sys.argv:
            print("准备 FunASR 离线识别、VAD、标点、说话人分离和声纹模型……")
            model = meeting_model()
        else:
            from funasr import AutoModel
            model_id = resolve_funasr_model_id(os.environ.get("FUNASR_MODEL_ID"))
            print(f"正在加载 FunASR 并下载 {model_id}（首次较慢）...")
            model = AutoModel(model=model_id, device="cpu", disable_update=True)
        print("模型加载成功。")
        # 简单推理校验
        import tempfile
        import wave
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            wav_path = f.name
        try:
            with wave.open(wav_path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"\x00\x00" * 1600)
            model.generate(input=wav_path, batch_size_s=10)
            print("推理校验通过。")
        finally:
            if os.path.isfile(wav_path):
                os.unlink(wav_path)
        return 0
    except Exception as e:
        print(f"失败: {e}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    sys.exit(main())
