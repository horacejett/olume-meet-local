"""Exercise the real launcher against disposable subprocesses, never meeting services."""
from contextlib import ExitStack
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time

import pytest

from scripts import start_local as launcher

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(sys.platform not in ("darwin", "linux"), reason="POSIX launcher")


def _ports(count):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in sockets]


# The only listeners used by these tests are HTTPServer stubs on random loopback
# ports. No Flask application, DB, real node, GPU or cloud endpoint is loaded.
FAKE_SERVICE = '''
import json, os, signal, subprocess, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

if "funasr_server" in __file__:
    name, port = "funasr", int(os.environ["FUNASR_PORT"])
elif "summary_server" in __file__:
    name, port = "summary", int(os.environ["SUMMARY_SERVER_PORT"])
elif "--app" in sys.argv:
    name = "gateway" if "gateway.app:app" in sys.argv else "backend"
    port = int(sys.argv[sys.argv.index("--port") + 1])
    assert "--no-reload" in sys.argv and "--no-debugger" in sys.argv
    assert os.environ["OLUME_SUPERVISED_APP"] == "1"
else:
    name, port = "client", int(sys.argv[sys.argv.index("--port") + 1])
    assert "--strictPort" in sys.argv and "SECRET_KEY" not in os.environ and os.environ["CI"] == "true"

Path(name+".pid").write_text(str(os.getpid()))
if os.getenv("STUB_EXIT") == name:
    sys.exit(9)
if os.getenv("STUB_IGNORE_TERM") == name:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
if os.getenv("VITE_STUB_FORK") == name:
    env = os.environ.copy()
    del env["VITE_STUB_FORK"]
    worker = subprocess.Popen([sys.executable, *sys.argv], env=env)
    Path(name+".leader").write_text(str(os.getpid()))
    sys.exit(worker.wait())

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        if name == "client":
            self.wfile.write(b'<script src="/@vite/client"></script>')
            return
        payload = {
            "backend": {"status":"healthy", "database":"connected"},
            "gateway": {"status":"ok", "service":"gateway"},
            "funasr": {"status":"ok", "speakerEmbedding":{"status":"ok"}, "streaming":{"status":"disabled"}},
            "summary": {"status":"ok", "backend":"transformers"},
        }[name]
        self.wfile.write(json.dumps(payload).encode())
HTTPServer(("127.0.0.1",port),Handler).serve_forever()
'''


@pytest.fixture
def sandbox(tmp_path):
    root = tmp_path / "本地 会议"
    server = root / "server"
    client = root / "client"
    for path in ["venv/bin", "services", "scripts", "model_services"]:
        (server / path).mkdir(parents=True)
    (client / "node_modules/vite/bin").mkdir(parents=True)
    for path in ["start.sh", "start-app.sh", "start-models.sh", "server/scripts/start_local.py",
                 "server/scripts/check_recognition.py", "server/services/model_controller.py",
                 "server/services/qwen_asr_config.py", "server/services/runtime_settings.py"]:
        shutil.copy(ROOT / path, root / path)
    # A symlink to another virtualenv's Python bypasses that env's pyvenv.cfg.
    # Execute pytest's interpreter by its original path to retain dependencies.
    python = server / "venv/bin/python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o700)
    for filename in ["flask.py", "model_services/funasr_server.py", "model_services/summary_server.py"]:
        (server / filename).write_text(FAKE_SERVICE)
    (client / "node_modules/vite/bin/vite.js").write_text(FAKE_SERVICE)
    (server / "venv/bin/node").symlink_to(sys.executable)
    ports = _ports(6)
    # Only substitute the two ports hard-coded in the Vite proxy contract.
    entry = server / "scripts/start_local.py"
    entry.write_text(entry.read_text().replace("API_PORT = 9527", f"API_PORT = {ports[3]}")
                     .replace("WEB_PORT = 5173", f"WEB_PORT = {ports[4]}"))
    (server / ".env").write_text(
        "SECRET_KEY=do-not-print\nJWT_SECRET_KEY=abc\nSTART_QWEN_ASR=1\n"
        "REALTIME_TRANSCRIPTION_ALLOWED=0\nSUMMARY_MIN_FREE_VRAM_MIB=0\n"
        "SUMMARY_PROMPT_FULL='$(touch should-never-exist)'\n"
        f"FUNASR_PORT={ports[0]}\nSUMMARY_SERVER_PORT={ports[1]}\nGATEWAY_PORT={ports[2]}\n"
        f"QWEN_ASR_ENDPOINT_FOR_OFFLINE=http://127.0.0.1:{ports[5]}/v1/audio/transcriptions\n")
    env = {"PATH": str(server / "venv/bin") + ":/usr/bin:/bin", "HOME": str(tmp_path),
           "PYTHONPATH": os.getenv("PYTHONPATH", "")}
    processes = []

    def launch(*args, script="start.sh", **extra):
        out = tmp_path / f"run-{len(processes)}.log"
        with out.open("wb") as f:
            p = subprocess.Popen([str(root / script), *args], cwd=tmp_path, env=dict(env, **extra),
                                 stdout=f, stderr=subprocess.STDOUT)
        processes.append(p)
        p.output = out.read_text
        return p

    yield root, ports, launch
    for p in processes:
        if p.poll() is None:
            p.terminate()
            p.wait(timeout=20)
    # On an assertion failure after simulated SIGKILL, remove only test children.
    for pid in root.glob("*/*.pid"):
        try:
            import psutil
            proc = psutil.Process(int(pid.read_text()))
            if Path(proc.cwd()).resolve() == pid.parent.resolve():
                proc.kill()
        except (psutil.Error, OSError):
            pass


def _wait_ready(p):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and p.poll() is None:
        if "启动完成" in p.output():
            return
        time.sleep(0.05)
    pytest.fail(p.output())


def _alive(port):
    with socket.socket() as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


@pytest.mark.parametrize("args,script,expected", [
    ([], "start.sh", ["funasr", "summary", "gateway", "backend", "client"]),
    (["all", "--no-models"], "start.sh", ["gateway", "backend", "client"]),
    (["--no-client"], "start-app.sh", ["gateway", "backend"]),
    ([], "start-models.sh", ["funasr", "summary"]),
])
def test_launcher_check_is_read_only(sandbox, args, script, expected):
    root, ports, launch = sandbox
    p = launch(*args, "--check", script=script)
    assert p.wait(timeout=5) == 0, p.output()
    for name in ["funasr", "summary", "backend", "gateway", "client"]:
        assert (name + "(" in p.output()) == (name in expected)
    assert "do-not-print" not in p.output() and str(ports[5]) not in p.output()
    assert not any((root / "server" / path).exists() for path in [".run", "logs", "should-never-exist"])
    assert not list(root.rglob("*.pid"))


def test_all_layers_foreground_cleanup_and_external_qwen_untouched(sandbox):
    root, ports, launch = sandbox
    with socket.socket() as qwen:
        qwen.bind(("127.0.0.1", ports[5]))
        qwen.listen()
        p = launch()
        _wait_ready(p)
        assert all(map(_alive, ports[:5]))
        qwen.settimeout(.1)
        with pytest.raises(socket.timeout):
            qwen.accept()
        p.send_signal(signal.SIGINT)
        assert p.wait(timeout=15) == 0
        assert not any(map(_alive, ports[:5]))
        assert _alive(ports[5])
        assert not (root / "server/should-never-exist").exists()


def test_killed_supervisor_reclaims_only_its_orphans(sandbox):
    root, ports, launch = sandbox
    models = launch("models")
    _wait_ready(models)
    app = launch("app")
    _wait_ready(app)
    duplicate = launch("all")
    assert duplicate.wait(timeout=5) != 0 and "仍在运行" in duplicate.output()
    previous = (root / "server/backend.pid").read_text()
    app.kill()
    app.wait(timeout=5)
    assert _alive(ports[3])
    restarted = launch("app")
    _wait_ready(restarted)
    assert "回收" in restarted.output()
    assert previous != (root / "server/backend.pid").read_text()
    assert models.poll() is None and all(map(_alive, ports[:5]))
    restarted.terminate()
    assert restarted.wait(timeout=15) == 0
    assert all(map(_alive, ports[:2])) and not any(map(_alive, ports[2:5]))


def test_occupied_port_and_bad_config_never_kill_the_listener(sandbox):
    root, ports, launch = sandbox
    with socket.socket() as foreign:
        foreign.bind(("127.0.0.1", ports[3]))
        foreign.listen()
        p = launch()
        assert p.wait(timeout=8) != 0 and str(ports[3]) in p.output()
        assert _alive(ports[3]) and not list(root.rglob("*.pid"))
    for key, value in [("FUNASR_PORT", "bad"), ("SUMMARY_SERVER_PORT", str(ports[5])),
                       ("FUNASR_PORT", str(ports[1])), ("SECRET_KEY", "")]:
        p = launch("--check", **{key: value})
        assert p.wait(timeout=5) != 0
    (root / "server/.env").unlink()
    p = launch()
    assert p.wait(timeout=5) != 0 and "server/.env" in p.output()


def test_orphaned_grandchild_holding_port_after_leader_is_gone(sandbox):
    root, ports, launch = sandbox
    p = launch("app", VITE_STUB_FORK="client")
    _wait_ready(p)
    p.kill()
    p.wait(timeout=5)
    os.kill(int((root / "client/client.leader").read_text()), signal.SIGKILL)
    assert _alive(ports[4])
    again = launch("app")
    _wait_ready(again)
    assert _alive(ports[4]) and "回收" in again.output()


def test_stubborn_orphan_and_unrelated_same_directory_process(sandbox):
    root, ports, launch = sandbox
    p = launch("app", "--no-client", STUB_IGNORE_TERM="backend")
    _wait_ready(p)
    p.kill()
    p.wait(timeout=5)
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(40)"],
                          cwd=root / "server", start_new_session=True,
                          env={launcher.MARKER: "different-instance"}) as other:
        try:
            again = launch("app", "--no-client")
            _wait_ready(again)
            assert "回收" in again.output() and other.poll() is None and _alive(ports[3])
        finally:
            other.terminate()


def test_partial_start_failure_cleans_children_and_unlocks(sandbox):
    root, ports, launch = sandbox
    p = launch("app", STUB_EXIT="backend")
    assert p.wait(timeout=10) != 0 and "backend.log" in p.output()
    assert not _alive(ports[2])
    retry = launch("--no-models", "--no-client")
    _wait_ready(retry)
    assert not _alive(ports[4])
    os.kill(int((root / "server/backend.pid").read_text()), signal.SIGTERM)
    assert retry.wait(timeout=10) != 0 and not _alive(ports[2])


def test_supervised_app_does_not_start_untracked_model_processes(monkeypatch):
    monkeypatch.setenv("OLUME_SUPERVISED_APP", "1")
    monkeypatch.setattr(launcher.models, "_port_in_use", lambda _: False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected autostart"))
    for ensure in (launcher.models._ensure_offline, launcher.models._ensure_summary, launcher.models._ensure_realtime):
        assert ensure()["status"] == "error"


def test_model_failure_during_meeting_keeps_api_and_upload_path(sandbox):
    root, ports, launch = sandbox
    p = launch("all", "--no-client")
    _wait_ready(p)
    os.kill(int((root / "server/funasr.pid").read_text()), signal.SIGTERM)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and "录音服务仍在" not in p.output():
        time.sleep(.05)
    assert "录音服务仍在" in p.output()
    assert p.poll() is None and _alive(ports[3]) and not _alive(ports[0])


def test_reused_summary_venv_and_no_local_qwen(monkeypatch, tmp_path):
    server = tmp_path / "server"
    for name in ["venv", "venv_summary"]:
        binary = server / name / "bin/python"
        binary.parent.mkdir(parents=True)
        binary.symlink_to(sys.executable)
    monkeypatch.setattr(launcher.models, "_SERVER_DIR", server)
    monkeypatch.delenv("SUMMARY_SERVER_PYTHON", raising=False)
    monkeypatch.setenv("START_QWEN_ASR", "1")
    monkeypatch.setenv("OFFLINE_ASR_USE_QWEN", "1")
    plan = launcher._plan(launcher._options(["models"]))
    assert [s.name for s in plan] == ["funasr", "summary"]
    assert plan[0].command[0] == str(server / "venv/bin/python")
    assert plan[1].command[0] == str(server / "venv_summary/bin/python")


def test_check_ports_waits_after_orphan_cleanup():
    import threading

    with socket.socket() as holder:
        holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        port = holder.getsockname()[1]
        service = launcher.Service("funasr", port, [sys.executable, "-c", "pass"])
        with pytest.raises(launcher.StartupError):
            launcher._check_ports([service], wait_sec=0)
        timer = threading.Timer(0.4, holder.close)
        timer.start()
        try:
            launcher._check_ports([service], wait_sec=5)
        finally:
            timer.join(timeout=5)
