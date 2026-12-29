"""模型服务控制器。

2026-05-13 实时链路重构后，运行模式调整：

- ``realtime``：仅依赖 FunASR（streaming + 说话人分离），不再依赖 Qwen3-ASR vLLM
- ``offline``：依赖 FunASR + Qwen3-ASR vLLM (端口 8000，供 OFFLINE_ASR_USE_QWEN=1
  的离线混合模式调用 /v1/audio/transcriptions) + transformers 总结服务
- ``summary``：transformers 总结服务（端口 8001）独立进程

Qwen3-ASR vLLM 在实时链路中已下线，但**离线混合模式仍依赖**该服务，
所以本控制器保留 Qwen 状态追踪与端口探测；只是 ``_ensure_realtime`` 不再
主动启动它。Qwen3-ASR vLLM 进程在 ``start.sh`` 启动模型阶段统一拉起。

不主动关闭其它已运行模型（避免影响全模型常驻体验）。
"""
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
_FUNASR_PID: int | None = None
_SUMMARY_PID: int | None = None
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


def _qwen_asr_port() -> int:
    """Qwen3-ASR vLLM 端口（仅供离线混合模式探测，不在 _ensure_realtime 中启动）。"""
    return int(os.getenv("QWEN_ASR_PORT", "8000"))


def _port_in_use(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def _qwen_api_ready() -> bool:
    """Qwen3-ASR 基于 OpenAI API，使用 /v1/models 判断可用性。

    仅供 ``get_status`` 反馈给前端"离线混合模式可用性"面板，
    实时 ASR 链路不再依赖此探测。
    """
    try:
        import urllib.request
        req = urllib.request.Request(f"http://127.0.0.1:{_qwen_asr_port()}/v1/models")
        timeout = int(os.getenv("QWEN_ASR_HEALTH_TIMEOUT_SEC", "5"))
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _kill_by_pid(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        os.kill(pid, 9)
        return True
    except (ProcessLookupError, OSError):
        pass
    try:
        out = subprocess.run(
            ["kill", "-9", str(pid)],
            capture_output=True,
            timeout=5,
        )
        return out.returncode == 0
    except Exception:
        return False


def _kill_by_port(port: int) -> bool:
    """通过端口查找并终止进程（Linux）"""
    try:
        out = subprocess.run(
            ["fuser", "-k", f"{port}/tcp"],
            capture_output=True,
            timeout=5,
        )
        return out.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        try:
            subprocess.run(
                ["sh", "-c", f"lsof -ti :{port} 2>/dev/null | xargs -r kill -9"],
                capture_output=True,
                timeout=5,
            )
        except Exception:
            pass
        return False


def _ensure_funasr_service_started(funasr_port: int) -> bool:
    """确保 FunASR 服务已启动并通过 /health。"""
    global _FUNASR_PID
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
        _FUNASR_PID = proc.pid
    wait_max = int(os.getenv("FUNASR_WARMUP_TIMEOUT_SEC", "300"))
    for _ in range(wait_max):
        time.sleep(1)
        try:
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{funasr_port}/health")
            with urllib.request.urlopen(req, timeout=5) as _:
                return True
        except Exception:
            pass
    _kill_by_pid(_FUNASR_PID)
    _FUNASR_PID = None
    return False


def _ensure_summary_service_started() -> bool:
    global _SUMMARY_PID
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
        _SUMMARY_PID = proc.pid
    for _ in range(60):
        time.sleep(1)
        try:
            import urllib.request
            req = urllib.request.Request(f"http://127.0.0.1:{_summary_port()}/health")
            with urllib.request.urlopen(req, timeout=120) as _:
                return True
        except Exception:
            pass
    _kill_by_pid(_SUMMARY_PID)
    _SUMMARY_PID = None
    return False


def _ensure_realtime() -> dict:
    """确保实时模式依赖可用：FunASR 单进程承载 streaming ASR + 说话人分离。"""
    global _CURRENT_MODE
    with _LOCK:
        funasr_port = _funasr_port()
        if _CURRENT_MODE == "realtime" and _port_in_use(funasr_port):
            return {"mode": "realtime", "status": "already_running", "funasr": True}

        if not _ensure_funasr_service_started(funasr_port):
            return {"mode": "realtime", "status": "error", "error": "FunASR 启动超时，实时 ASR 不可用"}

        _CURRENT_MODE = "realtime"
        return {"mode": "realtime", "status": "ok", "funasr": True}


def _ensure_offline() -> dict:
    """确保离线模式依赖可用：FunASR + transformers 总结服务。

    若启用了 ``OFFLINE_ASR_USE_QWEN=1`` 离线混合模式，则还要求 Qwen3-ASR vLLM
    在端口 8000 已就绪——本控制器**不主动启动** Qwen，由 start.sh 拉起；
    这里仅在 Qwen 不就绪时记录 warn，让 ``funasr_server.py`` 的 ``_call_qwen_asr``
    走异常分支自然回退。
    """
    global _CURRENT_MODE
    with _LOCK:
        funasr_port = _funasr_port()
        if _CURRENT_MODE == "offline" and _port_in_use(funasr_port) and _port_in_use(_summary_port()):
            return {
                "mode": "offline",
                "status": "already_running",
                "funasr": True,
                "summary": True,
                "qwen_asr": _qwen_api_ready(),
            }

        if not _ensure_funasr_service_started(funasr_port):
            return {"mode": "offline", "status": "error", "error": "FunASR 启动超时"}

        if not _ensure_summary_service_started():
            return {"mode": "offline", "status": "error", "error": "会议总结服务(Transformers) 启动超时"}

        qwen_ok = _qwen_api_ready()
        offline_use_qwen = (os.getenv("OFFLINE_ASR_USE_QWEN") or "").strip().lower() in {"1", "true", "yes", "on"}
        if offline_use_qwen and not qwen_ok:
            logger.warning(
                "[ModelController] OFFLINE_ASR_USE_QWEN=1 但 Qwen3-ASR (端口 %d) 未就绪，"
                "离线混合模式可能失败；start.sh 会拉起该进程，请检查 server/logs/qwen_asr.log",
                _qwen_asr_port(),
            )

        _CURRENT_MODE = "offline"
        return {
            "mode": "offline",
            "status": "ok",
            "funasr": True,
            "summary": True,
            "qwen_asr": qwen_ok,
        }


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


def _iter_qwen_vllm_pids() -> list[int]:
    """找出 Qwen3-ASR / vLLM 相关 PID（含孤儿 EngineCore）。"""
    pids: list[int] = []
    seen: set[int] = set()

    def _add(pid: int) -> None:
        if pid > 1 and pid not in seen:
            seen.add(pid)
            pids.append(pid)

    try:
        out = subprocess.run(
            ["ps", "-eo", "pid=,cmd="],
            capture_output=True,
            text=True,
            timeout=5,
        )
        for line in (out.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            parts = line.split(None, 1)
            if len(parts) < 2:
                continue
            try:
                pid = int(parts[0])
            except ValueError:
                continue
            cmd = parts[1]
            if "VLLM::EngineCore" in cmd:
                _add(pid)
                continue
            low = cmd.lower()
            if "vllm" in low and ("qwen" in low or "qwen3-asr" in low):
                _add(pid)
    except Exception as exc:
        logger.warning("[ModelController] ps 扫描 vLLM 失败: %s", exc)

    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,process_name",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        for line in (out.stdout or "").splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 2:
                continue
            try:
                pid = int(parts[0])
            except ValueError:
                continue
            name = parts[1]
            if "VLLM" in name or "vllm" in name.lower():
                _add(pid)
    except Exception as exc:
        logger.warning("[ModelController] nvidia-smi 扫描 vLLM 失败: %s", exc)

    return pids


def _stop_qwen_asr_process() -> bool:
    """停止 Qwen3-ASR vLLM（端口 QWEN_ASR_PORT）及其残留 EngineCore。

    vLLM 常把 API server 与 ``VLLM::EngineCore`` 拆成父子进程；只按端口杀父进程
    时，EngineCore 会成孤儿仍占 ~8GiB 显存（会议 328 OOM 现场）。
    """
    port = _qwen_asr_port()
    had_port = _port_in_use(port)
    logger.warning(
        "[ModelController] 总结前释放显存：停止 Qwen3-ASR (port=%d had_listen=%s)",
        port, had_port,
    )
    if had_port:
        _kill_by_port(port)

    killed_orphans = 0
    for pid in _iter_qwen_vllm_pids():
        if _kill_by_pid(pid):
            killed_orphans += 1
            logger.warning("[ModelController] 已杀残留 vLLM 进程 pid=%d", pid)
        else:
            logger.warning("[ModelController] 杀残留 vLLM 失败 pid=%d", pid)

    for _ in range(30):
        time.sleep(0.5)
        if _port_in_use(port):
            continue
        if _iter_qwen_vllm_pids():
            continue
        break

    free = _gpu_free_mib()
    stopped = (not _port_in_use(port)) and not _iter_qwen_vllm_pids()
    logger.info(
        "[ModelController] Qwen3-ASR 停止完成 stopped=%s orphans=%d free_vram=%sMiB",
        stopped, killed_orphans, free,
    )
    return stopped


def _maybe_free_vram_for_summary() -> dict:
    """总结推理需要峰值显存；三模型常驻时易 OOM（会议 328）。

    当空闲显存低于 ``SUMMARY_MIN_FREE_VRAM_MIB``（默认 2048）时，临时停掉
    Qwen3-ASR。实时/离线 ASR 之后的总结阶段不依赖 Qwen；需要时可再由
    start-models / 运维拉起。
    """
    try:
        min_free = int(os.getenv("SUMMARY_MIN_FREE_VRAM_MIB") or "2048")
    except (TypeError, ValueError):
        min_free = 2048
    free = _gpu_free_mib()
    if free is None:
        return {"action": "skip", "reason": "nvidia-smi_unavailable"}
    if free >= min_free:
        return {"action": "ok", "free_mib": free, "min_free_mib": min_free}
    stopped = _stop_qwen_asr_process()
    free_after = _gpu_free_mib()
    return {
        "action": "stopped_qwen",
        "stopped": stopped,
        "free_mib_before": free,
        "free_mib_after": free_after,
        "min_free_mib": min_free,
    }


def _ensure_summary() -> dict:
    """确保总结模式依赖可用：transformers + summary_server。

    启动/复用前会按需释放 Qwen3-ASR 显存，避免与 FunASR + Summary 三进程常驻
    挤爆 GPU（见会议 328 SUMMARY_FAILED / CUDA OOM）。
    """
    global _CURRENT_MODE
    with _LOCK:
        vram = _maybe_free_vram_for_summary()
        if vram.get("action") == "stopped_qwen":
            logger.warning("[ModelController] summary VRAM relief: %s", vram)

        if _port_in_use(_summary_port()):
            return {
                "mode": _CURRENT_MODE or "summary",
                "status": "already_running",
                "summary": True,
                "vram": vram,
            }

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

    Qwen3-ASR vLLM 由 start.sh 单独管理生命周期，本模块不持有其 PID。
    """
    with _LOCK:
        if _FUNASR_PID:
            _kill_by_pid(_FUNASR_PID)
        if _SUMMARY_PID:
            _kill_by_pid(_SUMMARY_PID)


atexit.register(_cleanup)
