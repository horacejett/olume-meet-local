"""离线会议端到端性能测试。

覆盖场景：用户上传语音文件 → 离线 ASR 全部转录完成。
测量项：
- 端到端总耗时（秒）
- 转录过程中的 CPU 占用（整机平均、每核、负载、内存）
- 转录过程中的 GPU 占用（Jetson tegrastats / 桌面 NVIDIA pynvml 二选一）

实现原则：
1. 仅依赖项目已具备的能力，不引入新的运行时依赖；
2. 不影响既有单测，独立放在 ``test_offline_meeting_performance.py``；
3. 离线 ASR 服务不可达或测试音频缺失时自动 skip，不阻塞 CI；
4. 每次运行落地一份独立日志到 ``server/logs/offline_asr_perf/`` 便于回溯。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import statistics
import subprocess
import sys
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


SERVER_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SERVER_ROOT.parent
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.offline_asr import call_offline_asr  # noqa: E402


PERF_LOG_DIR = SERVER_ROOT / "logs" / "offline_asr_perf"
DEFAULT_AUDIO_CANDIDATES = (
    PROJECT_ROOT / "test_voice" / "test.mp3",
    PROJECT_ROOT / "test_voice" / "dbe5r-fu2tl.mp3",
)
SAMPLE_INTERVAL_SEC = float(os.getenv("PERF_TEST_SAMPLE_INTERVAL_SEC", "1.0"))


def _resolve_audio_path() -> Path | None:
    override = os.getenv("PERF_TEST_AUDIO")
    if override:
        path = Path(override).expanduser().resolve()
        return path if path.is_file() else None
    for candidate in DEFAULT_AUDIO_CANDIDATES:
        if candidate.is_file():
            return candidate
    return None


def _resolve_endpoint() -> str:
    return (os.getenv("OFFLINE_ASR_ENDPOINT") or "http://127.0.0.1:8787/asr/offline").strip()


def _endpoint_reachable(endpoint: str, timeout: float = 2.0) -> bool:
    """仅做 TCP 探活，避免对 ASR 服务发出业务请求。"""
    try:
        parsed = urlparse(endpoint)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# CPU 采样
# ---------------------------------------------------------------------------
class _CpuSampler:
    def __init__(self) -> None:
        try:
            import psutil  # noqa: F401
        except ImportError:
            self.available = False
            self._psutil = None
        else:
            import psutil

            self.available = True
            self._psutil = psutil
            self._psutil.cpu_percent(interval=None)
        self.samples: list[dict[str, Any]] = []

    def sample(self) -> None:
        if not self.available:
            return
        psutil = self._psutil
        per_cpu = psutil.cpu_percent(interval=None, percpu=True)
        mem = psutil.virtual_memory()
        try:
            load1, load5, load15 = os.getloadavg()
        except (AttributeError, OSError):
            load1 = load5 = load15 = 0.0
        self.samples.append(
            {
                "ts": time.time(),
                "cpu_percent_total": float(sum(per_cpu) / len(per_cpu)) if per_cpu else 0.0,
                "cpu_percent_per_core": [float(v) for v in per_cpu],
                "memory_percent": float(mem.percent),
                "memory_used_mb": round(mem.used / (1024 * 1024), 1),
                "memory_total_mb": round(mem.total / (1024 * 1024), 1),
                "loadavg": [float(load1), float(load5), float(load15)],
            }
        )

    def summary(self) -> dict[str, Any]:
        if not self.samples:
            return {"available": False}
        totals = [s["cpu_percent_total"] for s in self.samples]
        mems = [s["memory_percent"] for s in self.samples]
        peak_idx = max(range(len(totals)), key=lambda i: totals[i])
        return {
            "available": True,
            "sample_count": len(self.samples),
            "cpu_avg_percent": round(statistics.fmean(totals), 2),
            "cpu_peak_percent": round(max(totals), 2),
            "cpu_peak_per_core": self.samples[peak_idx]["cpu_percent_per_core"],
            "memory_avg_percent": round(statistics.fmean(mems), 2),
            "memory_peak_percent": round(max(mems), 2),
            "memory_total_mb": self.samples[-1]["memory_total_mb"],
            "loadavg_last": self.samples[-1]["loadavg"],
        }


# ---------------------------------------------------------------------------
# GPU 采样：Jetson 优先 tegrastats，否则尝试 pynvml
# ---------------------------------------------------------------------------
class _GpuSampler:
    """统一封装 GPU 采样能力，避免外层关心具体后端。"""

    def __init__(self) -> None:
        self.backend: str = "none"
        self._proc: subprocess.Popen | None = None
        self._reader: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self.samples: list[dict[str, Any]] = []
        self._tegrastats_path = shutil.which("tegrastats")
        self._pynvml = None
        self._pynvml_handles: list[Any] = []

    def start(self) -> None:
        if self._tegrastats_path:
            self._start_tegrastats()
        else:
            self._start_pynvml()

    def stop(self) -> None:
        if self.backend == "tegrastats":
            self._stop_evt.set()
            try:
                if self._proc and self._proc.poll() is None:
                    try:
                        subprocess.run(
                            [self._tegrastats_path or "tegrastats", "--stop"],
                            timeout=3,
                            check=False,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                    except Exception:
                        pass
                    try:
                        self._proc.terminate()
                    except Exception:
                        pass
                    try:
                        self._proc.wait(timeout=3)
                    except Exception:
                        try:
                            self._proc.kill()
                        except Exception:
                            pass
            finally:
                if self._reader and self._reader.is_alive():
                    self._reader.join(timeout=3)
                if self._proc is not None:
                    for stream in (self._proc.stdout, self._proc.stderr, self._proc.stdin):
                        try:
                            if stream is not None:
                                stream.close()
                        except Exception:
                            pass
        elif self.backend == "pynvml":
            try:
                if self._pynvml is not None:
                    self._pynvml.nvmlShutdown()
            except Exception:
                pass

    def _start_tegrastats(self) -> None:
        interval_ms = max(200, int(SAMPLE_INTERVAL_SEC * 1000))
        try:
            self._proc = subprocess.Popen(
                [self._tegrastats_path or "tegrastats", "--interval", str(interval_ms)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
        except OSError:
            self.backend = "none"
            return
        self.backend = "tegrastats"
        self._reader = threading.Thread(target=self._consume_tegrastats, daemon=True)
        self._reader.start()

    def _consume_tegrastats(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            if self._stop_evt.is_set():
                break
            parsed = self._parse_tegrastats(line)
            if parsed:
                self.samples.append(parsed)

    @staticmethod
    def _parse_tegrastats(line: str) -> dict[str, Any] | None:
        line = line.strip()
        if not line:
            return None
        sample: dict[str, Any] = {"ts": time.time(), "raw": line}
        # GR3D_FREQ <gpu>%
        marker = "GR3D_FREQ"
        if marker in line:
            try:
                tail = line.split(marker, 1)[1].strip()
                pct_token = tail.split("%", 1)[0].split()[0]
                sample["gpu_percent"] = float(pct_token)
            except (IndexError, ValueError):
                pass
        # gpu@<temp>C
        if "gpu@" in line:
            try:
                token = line.split("gpu@", 1)[1].split("C", 1)[0]
                sample["gpu_temp_c"] = float(token)
            except (IndexError, ValueError):
                pass
        # VDD_GPU_SOC <cur>mW/<avg>mW
        if "VDD_GPU_SOC" in line:
            try:
                token = line.split("VDD_GPU_SOC", 1)[1].strip().split()[0]
                cur, _avg = token.split("/")
                sample["gpu_power_mw"] = float(cur.replace("mW", ""))
            except (IndexError, ValueError):
                pass
        return sample if "gpu_percent" in sample else None

    def _start_pynvml(self) -> None:
        try:
            import pynvml  # type: ignore
        except ImportError:
            self.backend = "none"
            return
        try:
            pynvml.nvmlInit()
            count = pynvml.nvmlDeviceGetCount()
            self._pynvml_handles = [pynvml.nvmlDeviceGetHandleByIndex(i) for i in range(count)]
        except Exception:
            self.backend = "none"
            return
        if not self._pynvml_handles:
            self.backend = "none"
            return
        self._pynvml = pynvml
        self.backend = "pynvml"

    def sample(self) -> None:
        if self.backend != "pynvml" or self._pynvml is None:
            return
        per_gpu: list[dict[str, Any]] = []
        try:
            for idx, handle in enumerate(self._pynvml_handles):
                util = self._pynvml.nvmlDeviceGetUtilizationRates(handle)
                mem = self._pynvml.nvmlDeviceGetMemoryInfo(handle)
                per_gpu.append(
                    {
                        "index": idx,
                        "gpu_percent": float(util.gpu),
                        "memory_percent": float(util.memory),
                        "memory_used_mb": round(mem.used / (1024 * 1024), 1),
                        "memory_total_mb": round(mem.total / (1024 * 1024), 1),
                    }
                )
        except Exception:
            return
        if per_gpu:
            self.samples.append({"ts": time.time(), "per_gpu": per_gpu})

    def summary(self) -> dict[str, Any]:
        if self.backend == "none" or not self.samples:
            return {"available": False, "backend": self.backend}
        if self.backend == "tegrastats":
            pct = [s["gpu_percent"] for s in self.samples if "gpu_percent" in s]
            temps = [s["gpu_temp_c"] for s in self.samples if "gpu_temp_c" in s]
            powers = [s["gpu_power_mw"] for s in self.samples if "gpu_power_mw" in s]
            return {
                "available": True,
                "backend": "tegrastats",
                "sample_count": len(pct),
                "gpu_avg_percent": round(statistics.fmean(pct), 2) if pct else 0.0,
                "gpu_peak_percent": round(max(pct), 2) if pct else 0.0,
                "gpu_temp_avg_c": round(statistics.fmean(temps), 2) if temps else None,
                "gpu_temp_peak_c": round(max(temps), 2) if temps else None,
                "gpu_power_avg_mw": round(statistics.fmean(powers), 2) if powers else None,
                "gpu_power_peak_mw": round(max(powers), 2) if powers else None,
            }
        # pynvml
        flat = [g for s in self.samples for g in s["per_gpu"]]
        if not flat:
            return {"available": False, "backend": "pynvml"}
        pct = [g["gpu_percent"] for g in flat]
        mem_used = [g["memory_used_mb"] for g in flat]
        return {
            "available": True,
            "backend": "pynvml",
            "device_count": len(self._pynvml_handles),
            "sample_count": len(self.samples),
            "gpu_avg_percent": round(statistics.fmean(pct), 2),
            "gpu_peak_percent": round(max(pct), 2),
            "memory_used_avg_mb": round(statistics.fmean(mem_used), 2),
            "memory_used_peak_mb": round(max(mem_used), 2),
        }


# ---------------------------------------------------------------------------
# 性能监控总入口
# ---------------------------------------------------------------------------
class _PerfMonitor:
    def __init__(self, interval_sec: float = SAMPLE_INTERVAL_SEC) -> None:
        self.interval_sec = max(0.2, interval_sec)
        self.cpu = _CpuSampler()
        self.gpu = _GpuSampler()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    def __enter__(self) -> "_PerfMonitor":
        self.gpu.start()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._stop_evt.set()
        if self._thread:
            self._thread.join(timeout=3)
        self.gpu.stop()

    def _loop(self) -> None:
        while not self._stop_evt.is_set():
            try:
                self.cpu.sample()
                self.gpu.sample()
            except Exception:
                pass
            self._stop_evt.wait(self.interval_sec)


# ---------------------------------------------------------------------------
# 测试用例
# ---------------------------------------------------------------------------
class OfflineMeetingPerformanceTest(unittest.TestCase):
    """端到端性能验证：上传 → 转录完成 的耗时与算力占用。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.audio_path = _resolve_audio_path()
        cls.endpoint = _resolve_endpoint()
        if cls.audio_path is None:
            raise unittest.SkipTest(
                "未找到测试音频，可设置环境变量 PERF_TEST_AUDIO 指定，"
                f"或在 {DEFAULT_AUDIO_CANDIDATES[0].parent} 放置 test.mp3。"
            )
        if not _endpoint_reachable(cls.endpoint):
            raise unittest.SkipTest(f"离线 ASR 服务不可达：{cls.endpoint}")
        PERF_LOG_DIR.mkdir(parents=True, exist_ok=True)

    def test_offline_transcription_end_to_end_latency_and_load(self) -> None:
        meeting_title = "性能测试_离线会议"
        audio = self.audio_path
        audio_size_mb = round(audio.stat().st_size / (1024 * 1024), 3)
        started_at = datetime.now().astimezone()
        wall_t0 = time.perf_counter()
        proc_t0 = time.process_time()

        with _PerfMonitor() as monitor:
            try:
                asr_result = call_offline_asr(meeting_title, str(audio))
            except Exception as exc:  # 服务返回结构异常
                self.fail(f"离线 ASR 调用失败: {exc}")

        wall_elapsed = time.perf_counter() - wall_t0
        proc_elapsed = time.process_time() - proc_t0
        finished_at = datetime.now().astimezone()

        rows = asr_result.get("rows") or []
        provider = asr_result.get("provider")
        total_chars = sum(len(r.get("content") or "") for r in rows)
        last_end_ms = max((r.get("end_ms") or 0) for r in rows) if rows else 0
        rtf = round(wall_elapsed / (last_end_ms / 1000.0), 4) if last_end_ms > 0 else None

        report: dict[str, Any] = {
            "test": "offline_transcription_end_to_end",
            "started_at": started_at.isoformat(timespec="seconds"),
            "finished_at": finished_at.isoformat(timespec="seconds"),
            "audio": {
                "path": str(audio),
                "size_mb": audio_size_mb,
                "duration_ms_estimated": last_end_ms,
            },
            "asr": {
                "endpoint": self.endpoint,
                "provider": provider,
                "row_count": len(rows),
                "total_chars": total_chars,
            },
            "timing_sec": {
                "upload_to_complete_wall": round(wall_elapsed, 3),
                "current_process_cpu": round(proc_elapsed, 3),
                "real_time_factor": rtf,
            },
            "cpu": monitor.cpu.summary(),
            "gpu": monitor.gpu.summary(),
        }

        log_path = PERF_LOG_DIR / f"offline_asr_perf_{started_at.strftime('%Y%m%d_%H%M%S')}.log"
        self._write_log(log_path, report, monitor)

        self.assertGreater(len(rows), 0, "离线 ASR 返回的转录条目为空，疑似服务异常")
        self.assertLess(
            wall_elapsed,
            float(os.getenv("PERF_TEST_MAX_WALL_SEC", "1800")),
            f"端到端耗时过长：{wall_elapsed:.2f}s",
        )

    @staticmethod
    def _write_log(log_path: Path, report: dict[str, Any], monitor: _PerfMonitor) -> None:
        lines: list[str] = []
        lines.append("===== 离线会议端到端性能日志 =====")
        lines.append(f"开始时间: {report['started_at']}")
        lines.append(f"结束时间: {report['finished_at']}")
        lines.append("")
        lines.append("[音频信息]")
        lines.append(f"  路径       : {report['audio']['path']}")
        lines.append(f"  大小(MB)   : {report['audio']['size_mb']}")
        lines.append(f"  估算时长ms : {report['audio']['duration_ms_estimated']}")
        lines.append("")
        lines.append("[ASR 服务]")
        lines.append(f"  端点       : {report['asr']['endpoint']}")
        lines.append(f"  Provider   : {report['asr']['provider']}")
        lines.append(f"  转录条数   : {report['asr']['row_count']}")
        lines.append(f"  字符总数   : {report['asr']['total_chars']}")
        lines.append("")
        lines.append("[端到端耗时]")
        lines.append(f"  上传->完成(wall) : {report['timing_sec']['upload_to_complete_wall']} s")
        lines.append(f"  当前进程CPU耗时   : {report['timing_sec']['current_process_cpu']} s")
        rtf = report["timing_sec"]["real_time_factor"]
        lines.append(f"  实时倍率(RTF)     : {rtf}{' (越小越快)' if rtf else ''}")
        lines.append("")
        lines.append("[CPU 占用]")
        cpu = report["cpu"]
        if cpu.get("available"):
            lines.append(f"  采样数        : {cpu['sample_count']}")
            lines.append(f"  平均/峰值(%)  : {cpu['cpu_avg_percent']} / {cpu['cpu_peak_percent']}")
            lines.append(f"  内存平均/峰值 : {cpu['memory_avg_percent']}% / {cpu['memory_peak_percent']}%")
            lines.append(f"  系统总内存(MB): {cpu['memory_total_mb']}")
            lines.append(f"  最近 loadavg  : {cpu['loadavg_last']}")
            peak_per_core = cpu.get("cpu_peak_per_core") or []
            if peak_per_core:
                cores = ", ".join(f"{v:.1f}" for v in peak_per_core)
                lines.append(f"  峰值各核(%)   : [{cores}]")
        else:
            lines.append("  (psutil 不可用，跳过 CPU 采样)")
        lines.append("")
        lines.append("[GPU 占用]")
        gpu = report["gpu"]
        if gpu.get("available"):
            lines.append(f"  采集后端      : {gpu['backend']}")
            lines.append(f"  采样数        : {gpu['sample_count']}")
            lines.append(f"  GPU 平均/峰值 : {gpu['gpu_avg_percent']}% / {gpu['gpu_peak_percent']}%")
            if gpu.get("gpu_temp_avg_c") is not None:
                lines.append(f"  GPU 温度平均/峰值 : {gpu['gpu_temp_avg_c']}℃ / {gpu['gpu_temp_peak_c']}℃")
            if gpu.get("gpu_power_avg_mw") is not None:
                lines.append(f"  GPU 功耗平均/峰值 : {gpu['gpu_power_avg_mw']}mW / {gpu['gpu_power_peak_mw']}mW")
            if "memory_used_avg_mb" in gpu:
                lines.append(
                    f"  显存使用平均/峰值 : {gpu['memory_used_avg_mb']}MB / {gpu['memory_used_peak_mb']}MB"
                )
        else:
            lines.append(f"  (GPU 采样不可用，backend={gpu.get('backend')})")
        lines.append("")
        lines.append("[结构化报告(JSON)]")
        lines.append(json.dumps(report, ensure_ascii=False, indent=2))
        lines.append("")

        with open(log_path, "w", encoding="utf-8") as fp:
            fp.write("\n".join(lines))


if __name__ == "__main__":
    unittest.main()
