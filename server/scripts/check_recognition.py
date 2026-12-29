#!/usr/bin/env python3
"""Read-only recognition checks. Only explicit Qwen probes may use the network."""
from __future__ import annotations

import argparse
import io
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlsplit
import wave

SERVER_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = SERVER_ROOT / ".env"
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services import qwen_asr_config as qwen  # noqa: E402


def _load_env() -> None:
    # Mirror config._load_env_file without importing Config, which creates DB directories.
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _origin(url: str) -> str:
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (parsed.scheme not in ("http", "https") or parsed.username is not None
            or not re.fullmatch(r"[a-z0-9_.:-]+", host) or parsed.port == 0
            or any(ch.isspace() for ch in url)):
        raise ValueError
    if ":" in host:
        host = f"[{host}]"
    return f"{parsed.scheme}://{host}" + (f":{parsed.port}" if parsed.port else "")


def _check_policy() -> bool:
    from services.recognition import recognition_options
    from services.volc_audio import VolcError, check_config, delivery_mode

    options = recognition_options()
    realtime = "默认开启" if options["realtimeDefault"] else "默认关闭"
    if not options["realtimeAllowed"]:
        realtime = "管理员已关闭"
    print(f"实时转写{realtime}，默认引擎 {options['defaultEngine']}")
    live_requested = os.getenv("VOLC_REALTIME_ENABLED") == "1"
    if os.getenv("VOLC_ASR_ENABLED") != "1":
        print("火山语音未启用（VOLC_ASR_ENABLED=1 时检查配置）")
        return not live_requested
    live = options["volcengineRealtimeAvailable"]
    if live:
        print("火山实时转写静态检查通过。未测试网络和账号权限")
    elif live_requested:
        print("火山实时转写不可用，请检查实时总开关、应用凭据、VOLC_STREAM_RESOURCE、FFmpeg 和 requirements-volc-stream.txt")
    else:
        print("火山实时转写未启用")
    if options["volcengineAvailable"]:
        print(f"火山语音静态检查通过，会后文件投递方式 {delivery_mode()}。未测试网络和账号权限")
        return live or not live_requested
    if live:
        print("火山文件转写不可用。仅可使用实时转写，不能整场补转或登记声纹样本")
        return True
    try:
        check_config()
    except VolcError as exc:
        print(f"火山语音配置不完整，{exc}")
    else:
        print("请检查 MEETING_FILE_ASR_TIMEOUT（1 至 86400 秒）")
    return False


def _read_sample(path: Path) -> bytes:
    # Send only validated PCM, excluding metadata, trailing bytes and local filenames.
    if not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        data = stream.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise ValueError
    with wave.open(io.BytesIO(data), "rb") as src:
        count = src.getnframes()
        if (src.getparams()[:3] != (1, 2, 16000) or src.getcomptype() != "NONE"
                or not 0 < count <= 30 * 16000):
            raise ValueError
        pcm = src.readframes(count)
        if len(pcm) != count * 2:
            raise ValueError
        return pcm


def _check_qwen(probe: bool, sample: Path | None) -> bool:
    try:
        endpoint = _origin(qwen.endpoint())
        health = _origin(qwen.health_endpoint() or "")
        style = qwen.api_style()
        if not qwen.model_name() or int(os.getenv("QWEN_ASR_HEALTH_TIMEOUT_SEC") or "5") <= 0:
            raise ValueError
    except ValueError:
        print("请检查 Qwen ASR 转写地址、健康检查地址、模型名、协议和探活超时设置")
        return False
    print(f"外部 Qwen ASR 配置通过，协议 {style}，转写 {endpoint}，探活 {health}")
    if not probe:
        return True
    if sample is not None:
        try:
            pcm = _read_sample(sample)
        except (OSError, EOFError, wave.Error, ValueError):
            print("样本无效，请提供 30 秒以内的 16 kHz 单声道 16 位 PCM WAV，文件不超过 1 MiB")
            return False
    if not qwen.ready():
        print("Qwen ASR 探活失败，请检查服务、模型名和鉴权。未发送音频")
        return False
    print("Qwen ASR 探活通过")
    if sample is None:
        return True

    from model_services.funasr_server import _call_qwen_asr

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "audio.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(pcm)
        text = _call_qwen_asr(str(path))
    if not text.strip():
        print("Qwen ASR 返回空文本，请使用有人声的授权样本复查")
        return False
    print("Qwen ASR 样本转写通过，已收到非空文本")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="语音预检。默认只读配置，不启动模型或联网")
    parser.add_argument("--probe-qwen", action="store_true", help="向配置的 Qwen ASR 服务发送健康检查请求")
    parser.add_argument("--qwen-wav", type=Path, metavar="WAV", help="探活通过后向 Qwen ASR 发送获授权的短 WAV")
    args = parser.parse_args(argv)
    if args.qwen_wav is not None and not args.probe_qwen:
        parser.error("--qwen-wav 需要同时指定 --probe-qwen")
    try:
        _load_env()
        policy_ok = _check_policy()
        qwen_ok = _check_qwen(args.probe_qwen, args.qwen_wav)
    except ImportError:
        print("请检查服务端 Python 环境及 requirements.txt 中的依赖")
        return 1
    except Exception:
        # Never echo exception details containing URLs, server payloads or filenames.
        print("语音预检失败，请检查配置文件、服务状态和请求参数")
        return 1
    return 0 if policy_ok and qwen_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
