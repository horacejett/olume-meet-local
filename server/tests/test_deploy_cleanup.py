"""Safety tests for deploy/cleanup_stale.py argv matching (no processes touched)."""
import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "cleanup_stale", Path(__file__).resolve().parents[2] / "deploy" / "cleanup_stale.py"
)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)

PY = "/home/super/文档/install-meeting/olume-meet-local/server/venv/bin/python"
SERVER = "/home/super/文档/install-meeting/olume-meet-local/server"
CLIENT = "/home/super/文档/install-meeting/olume-meet-local/client"


def test_adversarial_inline_shell_text_never_matches():
    text = "kill -9 123; echo scripts.start_local model_services.funasr_server flask --app app:app"
    assert mod._matches("olome", ["/bin/bash", "-c", text], SERVER) is False
    assert mod._matches("summary-vllm", ["/bin/bash", "-c", "vllm serve models/Qwen3.5-4B-AWQ"], "/home/super/文档/install-meeting") is False
    assert mod._matches("olome", ["/usr/bin/python3", "-c", "x='-m scripts.start_local'"], SERVER) is False
    assert mod._matches("olome", ["/usr/bin/grep", "model_services.funasr_server"], SERVER) is False


def test_real_module_processes_match_exact_target():
    assert mod._matches("olome", [PY, "-B", "-u", "-m", "scripts.start_local"], SERVER) is True
    assert mod._matches("olome", [PY, "-m", "model_services.funasr_server"], SERVER) is True
    assert mod._matches("olome", [PY, "-m", "model_services.summary_server"], SERVER) is True
    assert mod._matches("olome", [PY, "-m", "flask", "--app", "gateway.app:app", "run"], SERVER) is True
    assert mod._matches("olome", [PY, "-m", "flask", "--app", "app:app", "run"], "/tmp/other-dir") is False
    assert mod._matches("olome", ["/usr/bin/node", CLIENT + "/node_modules/vite/bin/vite.js"], CLIENT) is True
    # cross-model isolation
    summary_args = ["/home/super/文档/install-meeting/.venv/bin/python", "/home/super/文档/install-meeting/.venv/bin/vllm", "serve", "models/Qwen3.5-4B-AWQ"]
    asr_args = ["/home/super/文档/install-meeting/.venv/bin/python", "/home/super/文档/install-meeting/.venv/bin/vllm", "serve", "models/Qwen3-ASR-1.7B-AWQ-W4A16"]
    assert mod._matches("summary-vllm", summary_args, "") is True
    assert mod._matches("asr-vllm", summary_args, "") is False
    assert mod._matches("asr-vllm", asr_args, "") is True
    assert mod._matches("summary-vllm", asr_args, "") is False
