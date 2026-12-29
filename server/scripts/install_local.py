"""First installation, after install.sh has bootstrapped the server virtualenv."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile

from scripts import check_recognition, start_local

SERVER = Path(__file__).resolve().parents[1]
SCRIPTS = SERVER.parent / "scripts"
ENV = SERVER / ".env"
MAIN = SERVER / "venv/bin/python"
SUMMARY = SERVER / "venv_summary/bin/python"
EXTERNAL = ("QWEN_ASR_ENDPOINT_FOR_OFFLINE", "QWEN_ASR_API_STYLE", "QWEN_ASR_API_KEY",
            "QWEN_ASR_MODEL_NAME", "QWEN_ASR_HEALTH_ENDPOINT")


class InstallError(Exception):
    pass


def initialize_env(path=ENV):
    """Never replace an existing installation or expose a partially written .env."""
    if path.exists():
        print("保留已有 server/.env，密钥及转写设置不变。")
        return
    values = {key: secrets.token_hex(32) for key in ("SECRET_KEY", "JWT_SECRET_KEY")}
    for key in EXTERNAL:
        if key in os.environ:
            value = os.environ[key]
            if len(value.splitlines()) > 1 or value.strip().strip('"').strip("'") != value:
                raise InstallError(f"请检查 {key}，需要单行值且不能包含首尾引号或空白")
            values[key] = value
    lines = []
    for line in path.with_name(".env.example").read_text(encoding="utf-8").splitlines():
        key = line.partition("=")[0]
        lines.append(f"{key}={values.pop(key)}" if key in values else line)
    if values:
        raise InstallError("server/.env.example 缺少配置项，请核对当前分支")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as tmp:
        tmp.write("\n".join(lines) + "\n")
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name, path)
    print("已创建仅当前账号可读写的 server/.env，生成两份独立密钥。")


def run(label, *command, env=None):
    print(f"→ {label}", flush=True)
    try:
        subprocess.run(command, cwd=SERVER, env=env, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise InstallError(f"{label}失败，请核对上方提示后重试") from exc


def check_media():
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise InstallError("需要 FFmpeg 和 ffprobe")
    result = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
    if result.returncode or not all(f" {codec} " in result.stdout for codec in ("libopus", "libmp3lame")):
        raise InstallError("需要带 libopus 和 libmp3lame 编码器的 FFmpeg")


GPU_CHECK = """
import torch
if not torch.cuda.is_available():
    raise SystemExit("PyTorch 未检测到 CUDA。请检查 NVIDIA 驱动、CUDA_VISIBLE_DEVICES 和 PyTorch 安装源。")
torch.zeros(1, device="cuda").sum().item()
print("PyTorch", torch.__version__, "CUDA", torch.version.cuda)
"""
SUMMARY_CHECK = """
from transformers.models.auto.configuration_auto import CONFIG_MAPPING
if 'qwen3_5' not in CONFIG_MAPPING:
    raise SystemExit('当前 transformers 不支持 Qwen3.5，请核对纪要环境。')
import accelerate, bitsandbytes
"""


def validate(offline, no_client):
    check_media()
    if not ENV.is_file():
        raise InstallError("缺少 server/.env，请先执行 ./install.sh")
    check_recognition._load_env()
    for key in ("SECRET_KEY", "JWT_SECRET_KEY"):
        if not os.getenv(key, "").strip():
            raise InstallError(f"已有 server/.env 中缺少 {key}，请补齐密钥。不会覆盖原配置。")
    configured = os.getenv("SUMMARY_SERVER_PYTHON", "").strip()
    if configured and Path(configured).absolute() != SUMMARY:
        raise InstallError("请核对 SUMMARY_SERVER_PYTHON。自动安装只管理 server/venv_summary，不修改自定义环境。")
    if not offline:
        extras = []
        if os.getenv("VOLC_ASR_ENABLED") == "1":
            if os.getenv("VOLC_REALTIME_ENABLED") == "1":
                extras.append("requirements-volc-stream.txt")
            if os.getenv("VOLC_AUDIO_DELIVERY", "cos") == "cos":
                extras.append("requirements-volc.txt")
        for requirement in extras:
            run("安装火山可选依赖", MAIN, "-m", "pip", "install", "-r", requirement)
    if check_recognition.main([]):
        raise InstallError("语音配置检查失败")
    # Validate port collisions and Vite before any large model downloads.
    start_local._plan(start_local._options(["--no-client"] if no_client else []))


def install(*, offline=False, no_client=False):
    if not offline:
        initialize_env()
    # Only selected settings from the server config belong in downloader processes.
    base = os.environ.copy()
    for key in EXTERNAL:
        base.pop(key, None)
    validate(offline, no_client)
    if offline:
        base.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", MODELSCOPE_OFFLINE="1")
    else:
        env = dict(base, SUMMARY_VENV_PATH=str(SUMMARY.parents[1]),
                   SUMMARY_PYTHON_BIN=str(MAIN))
        run("安装 FunASR 和独立纪要环境", "bash", SCRIPTS / "install_models.sh",
            "--external-qwen", env=env)
    for name, python, imports in (
        ("主环境", MAIN, "import torchaudio, funasr, soundfile\nfrom modelscope.pipelines import pipeline"),
        ("纪要环境", SUMMARY, SUMMARY_CHECK),
    ):
        run(name + "依赖检查", python, "-m", "pip", "check", env=base)
        run(name + "显卡与组件检查", python, "-B", "-c", GPU_CHECK + imports, env=base)

    env = {**base, **{k: v for k, v in os.environ.items() if k.startswith(
        ("HF_", "HUGGINGFACE_", "MODELSCOPE_", "FUNASR_", "SPEAKER_EMBED_")) or k == "SUMMARY_MODEL"}}
    # Runtime defaults to offline. Enable fetching only inside the installation
    # subprocess, then verify the exact same snapshot using only the disk cache.
    if not offline:
        env.update(HF_HUB_OFFLINE="0", TRANSFORMERS_OFFLINE="0", MODELSCOPE_OFFLINE="0")
        cpu = dict(env, CUDA_VISIBLE_DEVICES="", FUNASR_DEVICE="cpu", FUNASR_STREAMING_DEVICE="cpu")
        run("下载并校验 FunASR 组件和声纹", MAIN, "-B", SCRIPTS / "install_funasr_model.py",
            "--meeting", env=cpu)
        from services.recognition import realtime_allowed
        if realtime_allowed():
            run("下载并校验流式 FunASR", MAIN, "-B", SCRIPTS / "install_funasr_streaming_model.py", env=cpu)
        run("下载会议总结模型", SUMMARY, "-B", SCRIPTS / "download_llm_model.py", "--meeting", env=env)
    run("离线复核纪要缓存", SUMMARY, "-B", SCRIPTS / "download_llm_model.py",
        "--meeting", "--cache-only", env=dict(env, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"))
    run("检查启动配置", SERVER.parent / "start.sh", "--check", *(["--no-client"] if no_client else []))
    print("检查完成。未启动服务，未请求外部 Qwen ASR。请确认量化服务的实际地址和模型名。")
    print("启动命令  ./start.sh" + (" --no-client" if no_client else ""))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-client", action="store_true")
    parser.add_argument("--skip-system", action="store_true")
    args = parser.parse_args(argv)
    try:
        install(offline=args.check, no_client=args.no_client)
    except (InstallError, start_local.StartupError) as exc:
        print(f"安装检查未通过。{exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"请检查配置文件和目录权限（{type(exc).__name__}）", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
