#!/usr/bin/env python3
"""预下载 FunASR 最新模型套件（FunASR 1.3.x 官方推荐组合）。"""
from __future__ import annotations

import os
import sys
import tempfile
import wave
from dataclasses import dataclass

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVER = os.path.join(ROOT, "server")
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

# 下载阶段强制 CPU，避免与线上 GPU 服务抢显存
os.environ.setdefault("FUNASR_DEVICE", "cpu")


@dataclass
class ModelSpec:
    name: str
    kwargs: dict


LATEST_MODELS: list[ModelSpec] = [
    ModelSpec(
        "SenseVoiceSmall（170× GPU / 多任务 ASR+情感+事件）",
        {
            "model": "iic/SenseVoiceSmall",
            "vad_model": "fsmn-vad",
            "spk_model": "cam++",
        },
    ),
    ModelSpec(
        "Fun-ASR-Nano-2512（最新 LLM-ASR，31 语言 + 时间戳）",
        {
            "model": "FunAudioLLM/Fun-ASR-Nano-2512",
            "hub": "hf",
            "trust_remote_code": True,
            "vad_model": "fsmn-vad",
            "vad_kwargs": {"max_single_segment_time": 30000},
        },
    ),
    ModelSpec(
        "paraformer-zh-streaming（实时 CIF 流式 ASR）",
        {"model": "paraformer-zh-streaming"},
    ),
    ModelSpec(
        "paraformer-zh（离线生产：VAD + 标点 + 说话人）",
        {
            "model": "paraformer-zh",
            "vad_model": "fsmn-vad",
            "punc_model": "ct-punc",
            "spk_model": "cam++",
        },
    ),
]


def _silent_wav(path: str, frames: int = 8000) -> None:
    with wave.open(path, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * frames)


def _verify_model(model, spec: ModelSpec) -> None:
    if "streaming" in spec.kwargs.get("model", ""):
        import numpy as np

        out = model.generate(
            input=np.zeros(10 * 60 * 16, dtype=np.float32),
            cache={},
            is_final=True,
            chunk_size=[0, 10, 5],
            encoder_chunk_look_back=4,
            decoder_chunk_look_back=1,
        )
        text = ""
        if isinstance(out, list) and out and isinstance(out[0], dict):
            text = str(out[0].get("text") or "")
        print(f"  校验通过（streaming 静音 text='{text}'）")
        return

    fd, wav_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        _silent_wav(wav_path)
        out = model.generate(input=wav_path)
        preview = ""
        if isinstance(out, list) and out and isinstance(out[0], dict):
            preview = str(out[0].get("text") or "")[:80]
        print(f"  校验通过（静音 text='{preview}'）")
    finally:
        if os.path.isfile(wav_path):
            os.unlink(wav_path)


def download_one(spec: ModelSpec) -> bool:
    from funasr import AutoModel

    print(f"\n>>> {spec.name}")
    print(f"    配置: {spec.kwargs}")
    try:
        model = AutoModel(device="cpu", disable_update=True, **spec.kwargs)
        print("    下载 / 加载成功。")
        _verify_model(model, spec)
        return True
    except Exception as exc:
        print(f"    失败: {exc}", file=sys.stderr)
        return False


def main() -> int:
    only = (os.getenv("FUNASR_DOWNLOAD_ONLY") or "").strip()
    specs = LATEST_MODELS
    if only:
        specs = [s for s in LATEST_MODELS if only.lower() in s.name.lower() or only in s.kwargs.get("model", "")]
        if not specs:
            print(f"未匹配 FUNASR_DOWNLOAD_ONLY={only!r}", file=sys.stderr)
            return 1

    print("FunASR 最新模型预下载（CPU，写入 ModelScope / HuggingFace 缓存）")
    print(f"缓存目录: {os.getenv('MODELSCOPE_CACHE') or os.path.expanduser('~/.cache/modelscope')}")
    print(f"共 {len(specs)} 个模型，首次下载可能需较长时间…")

    ok, fail = 0, 0
    for spec in specs:
        if download_one(spec):
            ok += 1
        else:
            fail += 1

    print("\n" + "=" * 50)
    print(f"完成: 成功 {ok}，失败 {fail}")
    if fail:
        print("部分模型失败时可重试，或设置 FUNASR_DOWNLOAD_ONLY=Fun-ASR-Nano 单独下载。")
        return 1
    print("启动演示: ./scripts/funasr_perf_demo/start_demo.sh")
    return 0


if __name__ == "__main__":
    sys.exit(main())
