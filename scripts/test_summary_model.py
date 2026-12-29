#!/usr/bin/env python3
"""单独启动会议总结模型服务，调用接口测试可用性，并输出 GPU 显存占用。

用法:
  python scripts/test_summary_model.py
  # 指定模型: SUMMARY_MODEL=Qwen/Qwen3.5-4B python scripts/test_summary_model.py
  # 指定端口: SUMMARY_SERVER_PORT=8002 python scripts/test_summary_model.py

环境变量（与 summary_server 一致）:
  SUMMARY_MODEL, SUMMARY_SERVER_PORT, SUMMARY_SERVER_PYTHON,
  SUMMARY_DEVICE_MAP, SUMMARY_TORCH_DTYPE, SUMMARY_HEALTH_TIMEOUT_SEC
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVER_DIR = os.path.join(ROOT, "server")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 加载 .env
_env_path = os.path.join(SERVER_DIR, ".env")
if os.path.isfile(_env_path):
    with open(_env_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v


def _summary_python() -> str:
    configured = (os.environ.get("SUMMARY_SERVER_PYTHON") or "").strip()
    if configured:
        return configured
    venv = os.path.join(SERVER_DIR, "venv_summary", "bin", "python")
    if os.path.isfile(venv) and os.access(venv, os.X_OK):
        return venv
    return os.path.join(SERVER_DIR, "venv", "bin", "python")


def _port() -> int:
    return int(os.environ.get("SUMMARY_SERVER_PORT", "8001"))


def _base_url() -> str:
    return f"http://127.0.0.1:{_port()}"


def _http_get(path: str, timeout: int = 30) -> tuple[int, dict | None]:
    try:
        req = urllib.request.Request(_base_url() + path)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw.strip() else None
    except Exception as e:
        return -1, {"error": str(e)}


def _http_post(path: str, data: dict, timeout: int = 120) -> tuple[int, dict | None]:
    try:
        body = json.dumps(data).encode()
        req = urllib.request.Request(
            _base_url() + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return r.status, json.loads(raw) if raw.strip() else None
    except Exception as e:
        return -1, {"error": str(e)}


def main() -> int:
    port = _port()
    health_timeout = int(os.environ.get("SUMMARY_HEALTH_TIMEOUT_SEC", "300"))
    py_bin = _summary_python()
    log_path = os.path.join(SERVER_DIR, "logs", "summary.log")
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    print("=" * 60)
    print("会议总结模型可用性测试")
    print("=" * 60)
    print(f"模型: {os.environ.get('SUMMARY_MODEL', 'Qwen/Qwen3.5-4B')}")
    print(f"端口: {port}")
    print(f"Python: {py_bin}")
    print(f"device_map: {os.environ.get('SUMMARY_DEVICE_MAP', 'auto')}")
    print(f"quantization: {os.environ.get('SUMMARY_QUANTIZATION', 'none')}")
    print()

    # 1) 启动服务
    print("[1/4] 启动 summary_server（首次加载模型可能需 2–5 分钟）...")
    with open(log_path, "a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            [py_bin, "-m", "model_services.summary_server"],
            cwd=SERVER_DIR,
            env=os.environ.copy(),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    pid = proc.pid
    print(f"      进程 PID: {pid}，日志: server/logs/summary.log")
    print()

    try:
        # 2) 等待 /health 就绪
        print(f"[2/4] 等待 /health 就绪（最多 {health_timeout}s）...")
        start = time.monotonic()
        while (time.monotonic() - start) < health_timeout:
            code, body = _http_get("/health", timeout=min(60, health_timeout))
            if code == 200:
                print(f"      就绪（耗时 {int(time.monotonic() - start)}s）")
                break
            time.sleep(3)
        else:
            print("      超时，请检查 server/logs/summary.log")
            return 1
        print()

        # 3) 调用 /health、/gpu_info、/summary
        print("[3/4] 调用接口测试...")
        code, body = _http_get("/health")
        print(f"      GET /health  -> {code} {json.dumps(body or {}, ensure_ascii=False)[:80]}")
        if code != 200:
            return 1

        code, body = _http_get("/gpu_info")
        print(f"      GET /gpu_info -> {code}")
        if code == 200 and body:
            gpu = body.get("gpu") or {}
            if gpu.get("cuda_available") and gpu.get("devices"):
                print()
                print("      [GPU 显存占用]")
                for d in gpu["devices"]:
                    print(f"        GPU {d['index']} ({d.get('name', 'N/A')}):")
                    print(f"          已分配: {d['allocated_gb']} GB")
                    print(f"          已预留: {d['reserved_gb']} GB")
            else:
                print(f"      CPU 模式（无 GPU）: {gpu}")
        else:
            print(f"      gpu_info 响应: {body}")
        print()

        code, body = _http_post(
            "/summary",
            {
                "title": "测试会议",
                "transcripts": [{"content": "张三：我们下周一下午三点开会讨论新项目。李四：好的，我会准备材料。"}],
                "focusSegments": [],
            },
            timeout=90,
        )
        print(f"      POST /summary -> {code}")
        if code == 200 and body:
            all_s = body.get("all") or {}
            print(f"        主题: {all_s.get('topic', 'N/A')}")
            print(f"        结论数: {len(all_s.get('conclusions') or [])}")
            print(f"        决策数: {len(all_s.get('decisions') or [])}")
        else:
            print(f"        错误: {body}")
            return 1
        print()

        # 4) 汇总
        print("[4/4] 测试完成")
        print("=" * 60)
        print("模型可用，接口正常。按 Ctrl+C 可停止 summary_server。")
        print("=" * 60)
        proc.wait()
        return 0
    except KeyboardInterrupt:
        print("\n已停止")
        proc.terminate()
        proc.wait(timeout=5)
        return 0
    except Exception as e:
        print(f"错误: {e}")
        proc.terminate()
        proc.wait(timeout=5)
        return 1


if __name__ == "__main__":
    sys.exit(main())
