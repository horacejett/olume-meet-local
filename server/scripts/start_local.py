"""Foreground launcher for the local meeting stack on Linux and macOS."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import fcntl
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

from scripts.check_recognition import _load_env
from services import model_controller as models, qwen_asr_config

SERVER = Path(__file__).resolve().parents[1]
CLIENT = SERVER.parent / "client"
LOGS = SERVER / "logs"
STATE = SERVER / ".run"
MARKER = "OLUME_MEET_LAUNCH_ID"
MODEL_NAMES = ("funasr", "summary")
API_PORT = 9527
WEB_PORT = 5173


class StartupError(Exception):
    pass


@dataclass
class Service:
    name: str
    port: int
    command: list[str]
    timeout: int = 60

    @property
    def layer(self):
        return "models" if self.name in MODEL_NAMES else "app"


def _options(argv):
    parser = argparse.ArgumentParser(
        prog="./start.sh", description="前台启动本地会议系统。量化 Qwen ASR 由外部独立管理。")
    parser.add_argument("mode", nargs="?", default="all", choices=["all", "app", "models"],
                        help="默认全部启动。app 仅应用，models 仅 FunASR 和会议总结")
    parser.add_argument("--no-models", action="store_true", help="只启动应用，复用独立运行的模型")
    parser.add_argument("--no-client", action="store_true", help="跳过网页端")
    parser.add_argument("--check", action="store_true", help="只核对配置与启动命令，不联网、不清理、不启动")
    args = parser.parse_args(argv)
    if args.no_models:
        if args.mode == "models":
            parser.error("models 与 --no-models 不能同时使用")
        args.mode = "app"
    return args


def _positive(key, default):
    value = os.getenv(key) or str(default)
    if not value.isascii() or not value.isdigit() or len(value) > 5 or not 0 < int(value) <= 65535:
        raise StartupError(f"请检查 {key} 的数值")
    return int(value)


def _plan(args):
    services = []
    if args.mode != "app":
        services += [
            Service("funasr", _positive("FUNASR_PORT", 10095), models.worker_command("funasr"),
                    _positive("FUNASR_WARMUP_TIMEOUT_SEC", 300)),
            Service("summary", _positive("SUMMARY_SERVER_PORT", 8001), models.worker_command("summary"),
                    _positive("SUMMARY_HEALTH_TIMEOUT_SEC", 120)),
        ]
    if args.mode != "models":
        for key in ("SECRET_KEY", "JWT_SECRET_KEY"):
            if not os.getenv(key, "").strip():
                raise StartupError(f"请先按 README.md 在 server/.env 设置 {key}")
        for name, module, port in (("gateway", "gateway.app:app", _positive("GATEWAY_PORT", 8787)),
                                   ("backend", "app:app", API_PORT)):
            command = [sys.executable, "-m", "flask", "--app", module, "run", "--no-reload",
                       "--no-debugger", "--host", "127.0.0.1", "--port", str(port)]
            services.append(Service(name, port, command))
        if not args.no_client:
            vite = CLIENT / "node_modules/vite/bin/vite.js"
            if not vite.is_file() or not shutil.which("node"):
                raise StartupError("缺少 Node.js 或网页依赖，请执行 npm --prefix client ci 或使用 --no-client")
            services.append(Service("client", WEB_PORT, ["node", str(vite), "--host", "127.0.0.1",
                                                         "--port", str(WEB_PORT), "--strictPort"]))
    ports = {}
    try:
        for endpoint in [qwen_asr_config.endpoint(), qwen_asr_config.health_endpoint()]:
            if endpoint:
                url = urlsplit(endpoint)
                if url.hostname in ("127.0.0.1", "localhost", "::1", "0.0.0.0"):
                    ports[url.port or (443 if url.scheme == "https" else 80)] = "外部 Qwen ASR"
    except ValueError:
        raise StartupError("请检查外部 Qwen ASR 的转写和探活地址") from None
    for service in services:
        if service.port in ports:
            raise StartupError(f"{service.name} 与 {ports[service.port]} 的端口 {service.port} 重复")
        ports[service.port] = service.name
        if not shutil.which(service.command[0]):
            raise StartupError(f"{service.name} 的启动环境不可用，请检查 Python 解释器或 Node.js")
    return services


def _lock_layer(stack, layer):
    """Only a launcher holding the exclusive layer lock may collect its orphans."""
    STATE.mkdir(mode=0o700, exist_ok=True)
    file = stack.enter_context((STATE / f"{layer}.lock").open("a+"))
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise StartupError(f"{layer} 启动脚本仍在运行，已保留现有进程。请勿重复启动。") from None
    # Write the token *before* spawning. Even SIGKILL between fork and Popen's
    # return leaves the next launcher enough information to recognise the child.
    file.seek(0)
    token = file.read().strip()
    if not token:
        token = secrets.token_hex(24)
        file.write(token)
        file.flush()
        os.fsync(file.fileno())
    return f"{SERVER}:{layer}:{token}"


def _owned_groups(markers):
    """Match only our own user, project, launch token and private process session.

    A child (e.g. esbuild) can outlive its group leader. Never trust an old PID,
    service name or a port number, even if the listener looks like our model.
    """
    import psutil

    groups = set()
    for proc in psutil.process_iter():
        try:
            if proc.pid <= 1 or proc.uids().real != os.getuid():
                continue
            group = os.getpgid(proc.pid)
            if group <= 1 or group == os.getpgrp() or group != os.getsid(proc.pid):
                continue
            if Path(proc.cwd()) not in (SERVER, CLIENT):
                continue
            if proc.environ().get(MARKER) in markers and proc.is_running():
                groups.add(group)
        except (OSError, psutil.Error):
            continue
    return groups


def _stop(markers, children):
    groups = _owned_groups(markers)
    groups.update(p.pid for _, p in children if p.poll() is None)
    if not groups:
        return False
    if not children:
        print("检测到上次异常退出的本项目进程，正在回收进程组", sorted(groups))
    for sig, timeout in ((signal.SIGTERM, 8), (signal.SIGKILL, 3)):
        for group in groups:
            try:
                os.killpg(group, sig)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for _, process in children:
                process.poll()
            # Only escalate against groups whose identity can still be proven.
            groups &= _owned_groups(markers) | {p.pid for _, p in children if p.poll() is None}
            if not groups:
                return True
            time.sleep(0.2)
    raise StartupError(f"本项目旧进程尚未退出，请检查进程组 {sorted(groups)}")


def _check_ports(services, *, wait_sec=0):
    # Probe bindability, not just TCP accepts. A closing socket may not accept
    # new connections, and TIME_WAIT alone is harmless with SO_REUSEADDR.
    deadline = time.monotonic() + max(0, wait_sec)
    while True:
        for service in services:
            try:
                with socket.socket() as probe:
                    probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    probe.bind(("127.0.0.1", service.port))
            except OSError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise StartupError(
                        f"{service.name} 端口 {service.port} 被占用或无法绑定，未终止其他程序。请检查端口配置"
                    ) from None
                time.sleep(min(0.25, remaining))
                break
        else:
            return


def _app_ready(service):
    client = HTTPConnection("127.0.0.1", service.port, timeout=3)
    try:
        path = {"backend": "/api/health", "gateway": "/health", "client": "/"}[service.name]
        client.request("GET", path)
        reply = client.getresponse()
        if reply.status != 200:
            return False
        body = reply.read(65536)
        if service.name == "client":
            return b"/@vite/client" in body
        result = json.loads(body)
        if not isinstance(result, dict):
            return False
        if service.name == "gateway":
            return result.get("service") == "gateway" and result.get("status") == "ok"
        return result.get("database") == "connected" and result.get("status") == "healthy"
    except (OSError, ValueError, HTTPException):
        return False
    finally:
        client.close()


def _check_children(children, *, keep_recording=False):
    for service, proc in children.copy():
        if proc.poll() is None:
            continue
        # Once a browser may be recording, keep the API and upload path alive
        # even if a local speech or summary service runs out of memory.
        if keep_recording and service.name in (*MODEL_NAMES, "gateway"):
            children.remove((service, proc))
            print(f"{service.name} 已退出。录音服务仍在，请先保存会议，再检查 server/logs/{service.name}.log 并重启。",
                  file=sys.stderr)
            continue
        raise StartupError(f"{service.name} 意外退出（{proc.returncode}），请查看 server/logs/{service.name}.log")


def _launch(service, marker, children):
    if service.name == "summary" and models._summary_capacity()["action"] == "insufficient":
        raise StartupError("空闲显存不足，未启动总结模型。请核对 SUMMARY_MIN_FREE_VRAM_MIB 和显存占用")
    if service.name == "client":
        env = {k: v for k, v in os.environ.items()
               if k in ("PATH", "LANG", "HOME", "TMPDIR", "USER") or k.startswith(("VITE_", "LC_"))}
        # Vite treats EOF on its detached stdin as a shutdown unless in CI mode.
        env["CI"] = "true"
    else:
        env = dict(os.environ, FLASK_SKIP_DOTENV="1", FLASK_DEBUG="0", PYTHONUNBUFFERED="1",
                   OLUME_SUPERVISED_APP="1")
        env.setdefault("FUNASR_HOST", "127.0.0.1")
        env.setdefault("SUMMARY_SERVER_HOST", "127.0.0.1")
    env[MARKER] = marker
    print(f"正在启动 {service.name}（端口 {service.port}）")
    log = LOGS / f"{service.name}.log"
    with log.open("ab") as output:
        proc = subprocess.Popen(service.command, env=env, cwd=CLIENT if service.name == "client" else SERVER,
                                start_new_session=True, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
    children.append((service, proc))
    if service.layer == "models":
        streaming = os.getenv("REALTIME_TRANSCRIPTION_ALLOWED", "1").strip().lower() in {"1", "true", "on", "yes"}
        mode = "summary" if service.name == "summary" else ("realtime" if streaming else "offline")
        try:
            startup_wait = min(service.timeout, _positive("MODEL_STARTUP_WAIT_SEC", 60))
        except StartupError:
            startup_wait = 60
        if models._wait_for_worker(proc, service.port, mode, startup_wait):
            _check_children(children)
            return
        if proc.poll() is None:
            print(f"{service.name} 暂未在 {startup_wait}s 内就绪，主栈继续启动；该模型进程保持运行并在后台自愈。", file=sys.stderr)
            return
    else:
        deadline = time.monotonic() + service.timeout
        while time.monotonic() < deadline:
            _check_children(children)
            if models._port_in_use(service.port):
                if _app_ready(service):
                    _check_children(children)
                    return
                break
            time.sleep(0.25)
    raise StartupError(f"{service.name} 未就绪，请查看 server/logs/{service.name}.log")


def _run(services):
    layers = {s.layer for s in services}
    with ExitStack() as stack:
        # Take ALL requested locks before touching any processes.
        locks = {layer: _lock_layer(stack, layer) for layer in sorted(layers)}
        markers = set(locks.values())
        children = []
        reclaimed = _stop(markers, children)
        _check_ports(services, wait_sec=15 if reclaimed else 0)
        LOGS.mkdir(exist_ok=True)
        try:
            for service in services:
                _launch(service, locks[service.layer], children)
            print("启动完成。" + (f" 请打开 http://127.0.0.1:{WEB_PORT}" if any(s.name == "client" for s in services) else ""))
            watching = children.copy()
            while True:
                _check_children(watching, keep_recording="app" in layers)
                time.sleep(1)
        finally:
            for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(sig, signal.SIG_IGN)
            _stop(markers, children)


def main(argv=None):
    args = _options(argv)
    os.umask(0o077)
    try:
        import psutil  # noqa: F401
    except ImportError:
        print("启动依赖缺失，请执行 server/venv/bin/python -m pip install -r server/requirements.txt", file=sys.stderr)
        return 1
    try:
        if not (SERVER / ".env").is_file():
            raise StartupError("缺少 server/.env，请按 README.md 初始化配置")
        _load_env()
        services = _plan(args)
        print("启动范围", "、".join(f"{s.name}({s.port})" for s in services))
        print("量化 Qwen ASR 独立运行，本脚本不管理其进程。")
        if args.check:
            return 0

        def stop(*_):
            raise KeyboardInterrupt

        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, stop)
        _run(services)
    except KeyboardInterrupt:
        return 0
    except StartupError as exc:
        print(f"启动失败。{exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"启动失败，请检查配置、文件权限和依赖（{type(exc).__name__}）", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
