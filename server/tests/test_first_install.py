"""Run the actual install orchestration with an isolated PATH and fake package/model tools."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

from scripts import install_local as setup

ROOT = Path(__file__).resolve().parents[2]


def _tool(path, script):
    path.write_text("#!/bin/bash\nset -e\n" + script)
    path.chmod(0o700)


@pytest.fixture
def machine(tmp_path):
    root = tmp_path / "新机 模拟"
    root.mkdir()
    tools = tmp_path / "bin"
    tools.mkdir()
    trace = tmp_path / "trace"
    for path in ["install.sh", "start.sh", "install-client.sh", "scripts/install_models.sh",
                 "server/.env.example", "server/constraints-gpu.txt", "server/scripts/install_local.py",
                 "server/scripts/start_local.py", "server/scripts/check_recognition.py"]:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / path, root / path)
    shutil.copytree(ROOT / "server/services", root / "server/services", ignore=shutil.ignore_patterns("__pycache__"))
    (root / "client").mkdir()
    script = root / "install.sh"
    script.write_text(script.read_text().replace("/etc/debian_version", "./debian_version"))
    (root / "debian_version").touch()
    for name in ("bash", "dirname", "cat", "mkdir", "grep", "cp", "chmod"):
        (tools / name).symlink_to(shutil.which(name))
    for name in ("apt-get", "pip", "ffprobe", "flock"):
        _tool(tools / name, 'echo "${0##*/} $*" >> "$TRACE"\n')
    _tool(tools / "sudo", 'exec "$@"\n')
    _tool(tools / "dpkg-query", "exit 1\n")
    _tool(tools / "uname", "echo Linux\n")
    _tool(tools / "nvidia-smi", 'echo "GPU 0: Mock"\n')
    _tool(tools / "ffmpeg", 'echo " A libopus audio"; echo " A libmp3lame audio"\n')
    _tool(tools / "node", 'echo v22.14.0\n')
    _tool(tools / "npm", '''
echo "npm $*" >> "$TRACE"
if [[ $1 == ci ]]; then
  mkdir -p node_modules/vite/bin
  : > node_modules/vite/bin/vite.js
fi
''')
    _tool(tools / "python3", '''
echo "python $1 ${2:0:65} ${3:-}" >> "$TRACE"
if [[ $1 == -m && $2 == venv ]]; then
  mkdir -p "$3/bin"
  cp "$TOOLS/python3" "$3/bin/python"
  cp "$TOOLS/pip" "$3/bin/pip"
elif [[ $1 == -B && $2 == -u && $3 == -m ]]; then
  exec "$REAL_PY" "$@"
elif [[ $1 == - ]]; then
  cat > /dev/null
  echo 3.11
elif [[ $1 == -B && $2 == -c && ${BAD_CUDA:-} ]]; then
  exit 8
elif [[ $1 == -B && $2 == */*.py ]]; then
  echo "download ${2##*/} ${*:3} offline=${HF_HUB_OFFLINE:-}" >> "$TRACE"
  if [[ ${FAIL_DOWNLOAD:-} == "${2##*/}" ]]; then exit 3; fi
fi
''')
    # Neither real pip, apt, npm nor models are reachable through this PATH.
    env = dict(PATH=str(tools), HOME=str(tmp_path), TRACE=str(trace), REAL_PY=sys.executable,
               TOOLS=str(tools), PYTHONUTF8="1")

    def launch(*args, ok=True, **extra):
        trace.write_text("")
        result = subprocess.run([str(script), *args], cwd=tmp_path, env=dict(env, **extra),
                                capture_output=True, text=True, timeout=25)
        assert (result.returncode == 0) is ok, result.stdout + result.stderr
        return trace.read_text(), result.stdout + result.stderr

    return SimpleNamespace(root=root, tools=tools, env=root / "server/.env", launch=launch)


def test_fresh_machine_repeat_and_offline_check(machine):
    m = machine
    trace, out = m.launch(QWEN_ASR_MODEL_NAME="quantized-test", QWEN_ASR_API_KEY="no-log-please",
                          QWEN_ASR_ENDPOINT_FOR_OFFLINE="http://127.0.0.1:8134/v1/audio/transcriptions")
    assert "apt-get install" in trace and "npm ci" in trace
    assert "torch torchaudio" in trace and "modelscope[framework]" in trace
    assert "vllm" not in trace and "qwen-asr" not in trace
    assert "download install_funasr_model.py --meeting" in trace
    assert "download install_funasr_streaming_model.py" in trace
    assert "download download_llm_model.py --meeting offline=0" in trace
    assert "download download_llm_model.py --meeting --cache-only offline=1" in trace
    assert "no-log-please" not in trace + out
    assert stat.S_IMODE(m.env.stat().st_mode) == 0o600
    saved = m.env.read_text()
    assert "QWEN_ASR_MODEL_NAME=quantized-test" in saved and "8134/v1" in saved
    keys = [line.split("=", 1)[1] for line in saved.splitlines() if line.startswith(("SECRET_KEY=", "JWT_SECRET_KEY="))]
    assert len(set(keys)) == 2 and all(len(x) == 64 for x in keys)
    saved = saved.replace("REALTIME_TRANSCRIPTION_ALLOWED=1", "REALTIME_TRANSCRIPTION_ALLOWED=0")
    saved += "\nCUSTOM=$(touch injection)\n"
    m.env.write_text(saved)
    second, out = m.launch("--skip-system", "--no-client")
    assert not any(x in second for x in ("apt-get", "npm ", "install_funasr_streaming_model"))
    assert m.env.read_text() == saved and not (m.root / "server/injection").exists()
    check, out = m.launch("--check")
    assert "pip install" not in check and "npm ci" not in check and "apt-get" not in check
    assert "--cache-only" in check and "offline=0" not in check and m.env.read_text() == saved
    assert not (m.root / "server/meeting_assistant.db").exists()


@pytest.mark.parametrize("failure", ["driver", "cuda", "lock", "media", "config", "download"])
def test_first_install_fails_closed(machine, failure):
    m = machine
    args = {}
    if failure == "driver":
        _tool(m.tools / "nvidia-smi", "exit 1")
    if failure == "lock":
        _tool(m.tools / "flock", "exit 1")
    if failure == "media":
        _tool(m.tools / "ffmpeg", "echo ' A libopus test'")
    if failure == "config":
        m.env.write_text("SECRET_KEY=\nJWT_SECRET_KEY=\n")
    if failure == "cuda":
        args["BAD_CUDA"] = "1"
    if failure == "download":
        args["FAIL_DOWNLOAD"] = "install_funasr_model.py"
    trace, out = m.launch("--no-client", ok=False, **args)
    assert "检查完成" not in out and "download_llm_model.py" not in trace
    assert {"driver": "NVIDIA", "cuda": "主环境显卡", "lock": "正在运行", "media": "libmp3lame",
            "config": "SECRET_KEY", "download": "声纹失败"}[failure] in out
    if failure in ("driver", "lock"):
        assert not m.env.exists() and "apt-get" not in trace
    if failure == "config":
        assert m.env.read_text() == "SECRET_KEY=\nJWT_SECRET_KEY=\n"


def test_check_never_bootstraps(machine):
    trace, _ = machine.launch("--check", ok=False)
    assert not trace and not machine.env.exists() and not (machine.root / "server/.run").exists()


def test_env_injection_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("QWEN_ASR_MODEL_NAME", "test\nOTHER_SETTING=1")
    with pytest.raises(setup.InstallError):
        setup.initialize_env(tmp_path / ".env")
    assert not (tmp_path / ".env").exists()


def _script(name, monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(os, "environ", os.environ.copy())
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_incomplete_shards_are_not_a_cache_hit(tmp_path, monkeypatch):
    mod = _script("download_llm_model", monkeypatch)
    index = {"weight_map": {"a": "one.safetensors", "b": "two.safetensors"}}
    (tmp_path / "model.safetensors.index.json").write_text(json.dumps(index))
    (tmp_path / "one.safetensors").write_bytes(b"one")
    with pytest.raises(RuntimeError):
        mod.verify_weights(tmp_path)
    (tmp_path / "two.safetensors").touch()
    with pytest.raises(RuntimeError):
        mod.verify_weights(tmp_path)
    (tmp_path / "two.safetensors").write_bytes(b"two")
    mod.verify_weights(tmp_path)


def test_install_requires_actual_speaker_support(monkeypatch):
    from model_services import funasr_server as service
    mod = _script("install_funasr_model", monkeypatch)
    model = SimpleNamespace(vad_model=True, punc_model=True, spk_model=None)
    monkeypatch.setattr(service, "_get_model", lambda: model)
    called = []
    monkeypatch.setattr(service, "_get_speaker_embedding_model", lambda: called.append("voice"))
    with pytest.raises(RuntimeError, match="spk_model"):
        mod.meeting_model()
    model.spk_model = True
    assert mod.meeting_model() is model and called == ["voice"]
