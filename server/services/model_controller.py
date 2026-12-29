"""Manage local FunASR and Qwen3.5 summary workers. External Qwen ASR is probe-only."""
from __future__ import annotations

import atexit
from http.client import HTTPConnection, HTTPException
import json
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


def worker_command(name: str) -> list[str]:
    """Share the exact interpreter and module between the launcher and on-demand mode."""
    if name == "funasr":
        return [str(_SERVER_DIR / "venv" / "bin" / "python"), "-m", "model_services.funasr_server"]
    if name == "summary":
        return [_summary_server_python(), "-m", "model_services.summary_server"]
    raise ValueError(name)


def _port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _worker_ready(port: int, mode: str, *, timeout: float | None = None) -> bool:
    """Only accept our local worker's schema. Never follow redirects from a busy port."""
    if timeout is None:
        timeout = int(os.getenv("MODEL_HEALTH_TIMEOUT_SEC") or "15")
    client = HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        client.request("GET", "/health")
        response = client.getresponse()
        if response.status != 200:
            return False
        data = json.loads(response.read(65536))
        if not isinstance(data, dict) or data.get("status") != "ok":
            return False
        if mode == "summary":
            return data.get("backend") == "transformers"
        speaker = data.get("speakerEmbedding")
        streaming = data.get("streaming")
        if not isinstance(speaker, dict) or speaker.get("status") != "ok" or not isinstance(streaming, dict):
            return False
        return streaming.get("status") == "ok" or (mode == "offline" and streaming.get("status") == "disabled")
    except (OSError, HTTPException, ValueError):
        return False
    finally:
        client.close()


def _wait_for_worker(process: subprocess.Popen, port: int, mode: str, timeout: int) -> bool:
    """Spend one startup budget on binding and model warmup, including first inference."""
    deadline = time.monotonic() + timeout
    while process.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if _port_in_use(port):
            # FunASR initializes its models during the first GET. Repeating a
            # short request while that load is pending can allocate them twice.
            return _worker_ready(port, mode, timeout=remaining) and process.poll() is None
        time.sleep(min(1, remaining))
    return False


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


def _ensure_funasr_service_started(funasr_port: int, *, streaming: bool = False) -> bool:
    """确保 FunASR 服务已启动并通过 /health。"""
    global _FUNASR_PROCESS
    mode = "realtime" if streaming else "offline"
    wait_max = int(os.getenv("FUNASR_WARMUP_TIMEOUT_SEC") or "300")
    if _port_in_use(funasr_port):
        # A manually launched server also loads FunASR on its first request.
        return _worker_ready(funasr_port, mode, timeout=wait_max)
    if os.environ.get("OLUME_SUPERVISED_APP") == "1":
        # The foreground launcher owns the model layer, including --no-models.
        return False
    log_path = _LOG_DIR / "funasr.log"
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            worker_command("funasr"),
            cwd=str(_SERVER_DIR),
            env=os.environ.copy(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        _FUNASR_PROCESS = proc
    if _wait_for_worker(proc, funasr_port, mode, wait_max):
        return True
    _stop_child(_FUNASR_PROCESS)
    _FUNASR_PROCESS = None
    return False


def _ensure_summary_service_started() -> bool:
    global _SUMMARY_PROCESS
    wait_max = int(os.getenv("SUMMARY_HEALTH_TIMEOUT_SEC") or "120")
    if _port_in_use(_summary_port()):
        return _worker_ready(_summary_port(), "summary", timeout=wait_max)
    if os.environ.get("OLUME_SUPERVISED_APP") == "1":
        return False
    log_path = _LOG_DIR / "summary.log"
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(log_path, "a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            worker_command("summary"),
            cwd=str(_SERVER_DIR),
            env=os.environ.copy(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        _SUMMARY_PROCESS = proc
    if _wait_for_worker(proc, _summary_port(), "summary", wait_max):
        return True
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
        running = _CURRENT_MODE == "realtime" and _port_in_use(funasr_port)
        if not _ensure_funasr_service_started(funasr_port, streaming=True):
            return {"mode": "realtime", "status": "error", "error": "FunASR 实时模型未就绪，请检查端口和模型服务"}

        _CURRENT_MODE = "realtime"
        return {"mode": "realtime", "status": "already_running" if running else "ok", "funasr": True}


def _ensure_offline() -> dict:
    """Warm up FunASR alone. Summary loads on demand after recognition."""
    global _CURRENT_MODE
    with _LOCK:
        if not _ensure_funasr_service_started(_funasr_port()):
            return {"mode": "offline", "status": "error", "error": "FunASR 未就绪，请检查端口和模型服务"}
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
            timeout = int(os.getenv("SUMMARY_HEALTH_TIMEOUT_SEC") or "120")
            if not _worker_ready(_summary_port(), "summary", timeout=timeout):
                return {"mode": "summary", "status": "error", "error": "总结模型未就绪，请检查端口和模型服务"}
            return {"mode": _CURRENT_MODE or "summary", "status": "already_running", "summary": True}
        if os.environ.get("OLUME_SUPERVISED_APP") == "1":
            return {"mode": "summary", "status": "error", "error": "总结服务未运行，请检查模型启动日志"}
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
        funasr_ok = _port_in_use(_funasr_port()) and _worker_ready(_funasr_port(), "offline")
        summary_ok = _port_in_use(_summary_port()) and _worker_ready(_summary_port(), "summary")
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
