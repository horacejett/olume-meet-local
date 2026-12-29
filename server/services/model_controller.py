"""Manage local FunASR and Qwen3.5 summary workers. External Qwen ASR is probe-only."""
from __future__ import annotations

import atexit
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_SERVER_DIR = Path(__file__).resolve().parent.parent
_LOG_DIR = _SERVER_DIR / "logs"
_LOCK = threading.Lock()
_FUNASR_PROCESS: subprocess.Popen | None = None
_SUMMARY_PROCESS: subprocess.Popen | None = None
_CURRENT_MODE: str | None = None  # "realtime" | "offline" | "summary" | None


def _summary_server_python() -> str:
    configured = (os.getenv("SUMMARY_SERVER_PYTHON") or "").strip()
    if configured:
        return configured
    summary_env = _SERVER_DIR / "venv_summary" / "bin" / "python"
    if summary_env.exists():
        return str(summary_env)
    return str(_SERVER_DIR / "venv" / "bin" / "python")


def _summary_port() -> int:
    return int(os.getenv("SUMMARY_SERVER_PORT", "8001"))


def _funasr_port() -> int:
    return int(os.getenv("FUNASR_PORT", "10095"))


def _port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _qwen_api_ready() -> bool:
    from services.qwen_asr_config import ready
    return ready()


def _stop_child(process: subprocess.Popen | None) -> None:
    """Only stop a live process we launched. A cached PID might have been reused."""
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
    except ProcessLookupError:
        pass


def _ensure_funasr_service_started(funasr_port: int) -> bool:
    """确保 FunASR 服务已启动并通过 /health。"""
    global _FUNASR_PROCESS
    if _port_in_use(funasr_port):
        return True
    py_bin = _SERVER_DIR / "venv" / "bin" / "python"
    funasr_module = "model_services.funasr_server"
    log_path = _LOG_DIR / "funasr.log"
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            [str(py_bin), "-m", funasr_module],
            cwd=str(_SERVER_DIR),
            env=os.environ.copy(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        _FUNASR_PROCESS = proc
    wait_max = int(os.getenv("FUNASR_WARMUP_TIMEOUT_SEC", "300"))
    for _ in range(wait_max):
        if proc.poll() is not None:
            break
        time.sleep(1)
        try:
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{funasr_port}/health")
            with urllib.request.urlopen(req, timeout=5) as _:
                return True
        except Exception:
            pass
    _stop_child(_FUNASR_PROCESS)
    _FUNASR_PROCESS = None
    return False


def _ensure_summary_service_started() -> bool:
    global _SUMMARY_PROCESS
    if _port_in_use(_summary_port()):
        return True
    py_bin = _summary_server_python()
    summary_module = "model_services.summary_server"
    log_path = _LOG_DIR / "summary.log"
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            [py_bin, "-m", summary_module],
            cwd=str(_SERVER_DIR),
            env=os.environ.copy(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        _SUMMARY_PROCESS = proc
    for _ in range(60):
        if proc.poll() is not None:
            break
        time.sleep(1)
        try:
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{_summary_port()}/health")
            with urllib.request.urlopen(req, timeout=120) as _:
                return True
        except Exception:
            pass
    _stop_child(_SUMMARY_PROCESS)
    _SUMMARY_PROCESS = None
    return False


def _ensure_realtime() -> dict:
    """确保实时模式依赖可用：FunASR 单进程承载 streaming ASR + 说话人分离。"""
    global _CURRENT_MODE
    from services.recognition import realtime_allowed
    if not realtime_allowed():
        return {"mode": "realtime", "status": "disabled", "error": "实时转写已停用"}
    with _LOCK:
        funasr_port = _funasr_port()
        if _CURRENT_MODE == "realtime" and _port_in_use(funasr_port):
            return {"mode": "realtime", "status": "already_running", "funasr": True}

        if not _ensure_funasr_service_started(funasr_port):
            return {"mode": "realtime", "status": "error", "error": "FunASR 启动超时，实时 ASR 不可用"}

        _CURRENT_MODE = "realtime"
        return {"mode": "realtime", "status": "ok", "funasr": True}


def _ensure_offline() -> dict:
    """Warm up FunASR alone. Summary loads on demand after recognition."""
    global _CURRENT_MODE
    with _LOCK:
        if not _ensure_funasr_service_started(_funasr_port()):
            return {"mode": "offline", "status": "error", "error": "FunASR 启动超时"}
        _CURRENT_MODE = "offline"
        return {"mode": "offline", "status": "ok", "funasr": True,
                "summary": _port_in_use(_summary_port()), "qwen_asr": _qwen_api_ready()}


def _gpu_free_mib() -> int | None:
    """读取 GPU0 空闲显存（MiB）；失败返回 None。"""
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.free",
                "--format=csv,noheader,nounits",
                "-i", "0",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode != 0:
            return None
        line = (out.stdout or "").strip().splitlines()[0].strip()
        return int(float(line))
    except Exception:
        return None


def _summary_capacity() -> dict:
    """Wait briefly before starting a local model, never terminate an external process."""
    try:
        minimum = int(os.getenv("SUMMARY_MIN_FREE_VRAM_MIB") or "2048")
        wait = max(0, int(os.getenv("SUMMARY_VRAM_WAIT_SEC") or "30"))
    except ValueError:
        minimum, wait = 2048, 30
    deadline = time.monotonic() + wait
    free = _gpu_free_mib()
    while free is not None and free < minimum:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {"action": "insufficient", "free_mib": free, "min_free_mib": minimum}
        time.sleep(min(remaining, 2))
        free = _gpu_free_mib()
    return {"action": "ok" if free is not None else "unknown", "free_mib": free}


def _ensure_summary() -> dict:
    global _CURRENT_MODE
    with _LOCK:
        if _port_in_use(_summary_port()):
            return {"mode": _CURRENT_MODE or "summary", "status": "already_running", "summary": True}
        vram = _summary_capacity()
        if vram["action"] == "insufficient":
            return {"mode": "summary", "status": "error", "vram": vram,
                    "error": "空闲显存不足，未启动总结模型。请释放显存后重试生成纪要。"}

        if not _ensure_summary_service_started():
            return {"mode": "summary", "status": "error", "error": "会议总结服务启动超时"}

        if _CURRENT_MODE is None:
            _CURRENT_MODE = "summary"
        return {
            "mode": _CURRENT_MODE,
            "status": "ok",
            "summary": True,
            "vram": vram,
        }


def get_status() -> dict:
    """返回当前模型运行状态"""
    with _LOCK:
        funasr_ok = _port_in_use(_funasr_port())
        summary_ok = _port_in_use(_summary_port())
        qwen_ok = _qwen_api_ready()
        mode = _CURRENT_MODE
        if funasr_ok and summary_ok and qwen_ok:
            mode = "all"
        elif funasr_ok and summary_ok:
            mode = mode or "offline"
        elif funasr_ok:
            mode = mode or "realtime"
        elif summary_ok:
            mode = "summary"
        elif not funasr_ok and not summary_ok and not qwen_ok:
            mode = "none"
        return {
            "mode": mode,
            "funasr": funasr_ok,
            "summary": summary_ok,
            "qwen_asr": qwen_ok,
        }


def _cleanup():
    """进程退出时清理子进程。

    Qwen3-ASR 服务由部署方独立管理，本模块不持有其 PID。
    """
    with _LOCK:
        if _FUNASR_PROCESS:
            _stop_child(_FUNASR_PROCESS)
        if _SUMMARY_PROCESS:
            _stop_child(_SUMMARY_PROCESS)


atexit.register(_cleanup)
