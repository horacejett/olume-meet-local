"""远端 OpenAI/vLLM 兼容推理后端测试（禁止真实网络请求与本地模型加载）。"""
from __future__ import annotations

import io
import json
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from model_services import summary_server  # noqa: E402

_REMOTE_ENV_KEYS = (
    "SUMMARY_INFERENCE_BACKEND",
    "SUMMARY_OPENAI_BASE_URL",
    "SUMMARY_OPENAI_MODEL",
    "SUMMARY_OPENAI_API_KEY",
    "SUMMARY_ENABLE_THINKING",
    "SUMMARY_THINKING_MAX_NEW_TOKENS",
    "SUMMARY_TRANSFORMERS_MAX_NEW_TOKENS",
    "SUMMARY_THINKING_TEMPERATURE",
    "SUMMARY_TRANSFORMERS_TEMPERATURE",
    "SUMMARY_THINKING_TOP_P",
    "SUMMARY_TRANSFORMERS_TOP_P",
    "ASR_CORRECT_TEMPERATURE",
    "ASR_CORRECT_TOP_P",
)


class _FakeResponse:
    def __init__(self, payload: dict, status: int = 200):
        self.status = status
        self._body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._body


def _chat_payload(content: str = '{"ok": true}') -> dict:
    return {"choices": [{"message": {"content": content}}]}


def _http_error(code: int, message: str = "error") -> urllib.error.HTTPError:
    body = json.dumps({"error": {"message": message}}).encode("utf-8")
    return urllib.error.HTTPError(
        "http://127.0.0.1:8000/v1/chat/completions", code, "err", hdrs=None, fp=io.BytesIO(body)
    )


@pytest.fixture
def remote_env(monkeypatch):
    for key in _REMOTE_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "openai")
    monkeypatch.setattr(
        summary_server,
        "_get_tf_components",
        lambda: (_ for _ in ()).throw(AssertionError("_get_tf_components 不应在远端模式下调用")),
    )
    monkeypatch.setattr(summary_server.time, "sleep", lambda *_: None)

    def _no_http(*args, **kwargs):
        raise AssertionError("测试未预期的真实 HTTP 请求")

    monkeypatch.setattr(urllib.request, "urlopen", _no_http)
    return monkeypatch


def _capture_urlopen(monkeypatch, contents: list[str] | None = None, side_effects: list | None = None):
    calls: list[tuple] = []
    queue = list(side_effects or [])
    texts = list(contents or [])

    def fake_urlopen(req, timeout=None):
        calls.append((req, timeout))
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return _FakeResponse(item)
        if texts:
            return _FakeResponse({"choices": [{"message": {"content": texts.pop(0)}}]})
        return _FakeResponse(_chat_payload())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


def _body_of(call) -> dict:
    req = call[0]
    return json.loads(req.data.decode("utf-8"))


def test_backend_env_aliases_defaults_and_invalid(monkeypatch):
    monkeypatch.delenv("SUMMARY_INFERENCE_BACKEND", raising=False)
    assert summary_server._is_remote_backend() is False
    for value in ("local", "LOCAL", "transformers", "", "  "):
        monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", value)
        assert summary_server._is_remote_backend() is False
    for value in ("openai", "vLLM", "REMOTE", " OpenAI "):
        monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", value)
        assert summary_server._is_remote_backend() is True
    monkeypatch.setenv("SUMMARY_INFERENCE_BACKEND", "ollama")
    with pytest.raises(ValueError):
        summary_server._is_remote_backend()


@pytest.mark.parametrize(
    "raw_url,expected",
    [
        (None, "http://127.0.0.1:8000/v1/chat/completions"),
        ("http://127.0.0.1:8000/v1/", "http://127.0.0.1:8000/v1/chat/completions"),
        ("http://10.0.0.5:9000", "http://10.0.0.5:9000/v1/chat/completions"),
        ("http://10.0.0.5:9000/v1", "http://10.0.0.5:9000/v1/chat/completions"),
        ("http://10.0.0.5:9000/v1/chat/completions", "http://10.0.0.5:9000/v1/chat/completions"),
        ("http://10.0.0.5:9000/v1/chat/completions/", "http://10.0.0.5:9000/v1/chat/completions"),
        ("http://10.0.0.5:9000/openai/v1/chat/completions", "http://10.0.0.5:9000/openai/v1/chat/completions"),
    ],
)
def test_url_normalization_and_model_default(remote_env, raw_url, expected):
    if raw_url is not None:
        remote_env.setenv("SUMMARY_OPENAI_BASE_URL", raw_url)
    calls = _capture_urlopen(remote_env, contents=["ok"])
    result = summary_server._call_transformers("hi", enable_thinking=False)
    assert result == "ok"
    assert calls[0][0].full_url == expected
    assert _body_of(calls[0])["model"] == "qwen3.5-4b-awq"

    remote_env.setenv("SUMMARY_OPENAI_MODEL", "custom-qwen")
    summary_server._call_transformers("hi", enable_thinking=False)
    assert _body_of(calls[-1])["model"] == "custom-qwen"


def test_payload_fields_sampling_and_thinking_resolution(remote_env):
    remote_env.setenv("SUMMARY_TRANSFORMERS_MAX_NEW_TOKENS", "555")
    remote_env.setenv("SUMMARY_TRANSFORMERS_TEMPERATURE", "0.2")
    remote_env.setenv("SUMMARY_TRANSFORMERS_TOP_P", "0.8")
    calls = _capture_urlopen(remote_env, contents=["a", "b", "c", "d", "e"])

    summary_server._call_transformers("正文", enable_thinking=False)
    payload = _body_of(calls[0])
    assert payload["messages"] == [
        {"role": "system", "content": summary_server.SUMMARY_SYSTEM},
        {"role": "user", "content": "正文"},
    ]
    assert payload["max_tokens"] == 555
    assert payload["temperature"] == pytest.approx(0.2)
    assert payload["top_p"] == pytest.approx(0.8)
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}

    summary_server._call_transformers(
        "正文", max_new_tokens_override=64, enable_thinking=False, system_prompt="自定义系统"
    )
    payload = _body_of(calls[1])
    assert payload["max_tokens"] == 64
    assert payload["messages"][0] == {"role": "system", "content": "自定义系统"}

    # enable_thinking=None 时默认读 SUMMARY_ENABLE_THINKING（默认 True）
    summary_server._call_transformers("思考")
    payload = _body_of(calls[2])
    assert payload["chat_template_kwargs"] == {"enable_thinking": True}
    assert payload["max_tokens"] == 8192
    assert payload["temperature"] == pytest.approx(0.6)
    assert payload["top_p"] == pytest.approx(0.95)

    remote_env.setenv("SUMMARY_THINKING_MAX_NEW_TOKENS", "4096")
    summary_server._call_transformers("思考")
    assert _body_of(calls[3])["max_tokens"] == 4096

    remote_env.setenv("SUMMARY_ENABLE_THINKING", "0")
    summary_server._call_transformers("非思考")
    assert _body_of(calls[4])["chat_template_kwargs"] == {"enable_thinking": False}


def test_bearer_token_header_and_key_never_leaked(remote_env, caplog):
    calls = _capture_urlopen(remote_env, contents=["ok", "ok"])
    summary_server._call_transformers("hi", enable_thinking=False)
    assert calls[0][0].get_header("Authorization") is None

    remote_env.setenv("SUMMARY_OPENAI_API_KEY", "   ")
    summary_server._call_transformers("hi", enable_thinking=False)
    assert calls[1][0].get_header("Authorization") is None

    secret = "sk-super-secret-key-999"
    remote_env.setenv("SUMMARY_OPENAI_API_KEY", secret)
    fail_calls = _capture_urlopen(
        remote_env, side_effects=[_http_error(401, f"bad token {secret}")]
    )
    with pytest.raises(RuntimeError) as exc_info:
        summary_server._call_transformers("hi", enable_thinking=False)
    assert fail_calls[0][0].get_header("Authorization") == f"Bearer {secret}"
    assert fail_calls[0][0].get_header("Content-type") == "application/json"
    assert secret not in str(exc_info.value)
    assert secret not in caplog.text


def test_strip_thinking_and_empty_content(remote_env):
    _capture_urlopen(remote_env, contents=["<think>内部推理</think>\n  最终答案  "])
    assert summary_server._call_transformers("hi", enable_thinking=False) == "最终答案"

    calls = _capture_urlopen(remote_env, contents=[""])
    with pytest.raises(RuntimeError):
        summary_server._call_transformers("hi", enable_thinking=False)
    assert len(calls) == 1


def test_timeout_forwarded_and_http_4xx_not_retried(remote_env):
    calls = _capture_urlopen(remote_env, contents=["ok"])
    summary_server._call_transformers("hi", timeout=17, enable_thinking=False)
    assert calls[0][1] == 17.0

    calls = _capture_urlopen(remote_env, side_effects=[_http_error(400, "invalid request")])
    with pytest.raises(RuntimeError) as exc_info:
        summary_server._call_transformers("hi", timeout=9, enable_thinking=False)
    assert "400" in str(exc_info.value)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failures",
    [
        [TimeoutError("timed out"), TimeoutError("timed out")],
        [urllib.error.URLError("connection refused"), urllib.error.URLError("connection refused")],
        [_http_error(503, "overloaded"), _http_error(503, "overloaded")],
    ],
)
def test_transient_errors_retried_once_then_runtime_error(remote_env, failures):
    calls = _capture_urlopen(remote_env, side_effects=failures)
    with pytest.raises(RuntimeError) as exc_info:
        summary_server._call_transformers("hi", timeout=2, enable_thinking=False)
    assert len(calls) == 2
    assert str(exc_info.value)
    assert "traceback" not in str(exc_info.value).lower()


def test_transient_error_retry_then_success(remote_env):
    calls = _capture_urlopen(
        remote_env, contents=["成功"], side_effects=[_http_error(500, "boom")]
    )
    # side_effects 与 contents 混用时优先消费 side_effects，再回落到 contents
    result = summary_server._call_transformers("hi", enable_thinking=False)
    assert result == "成功"
    assert len(calls) == 2


def test_call_transformers_with_system_remote(remote_env):
    remote_env.setenv("ASR_CORRECT_TEMPERATURE", "0.15")
    remote_env.setenv("ASR_CORRECT_TOP_P", "0.75")
    calls = _capture_urlopen(remote_env, contents=["<think>x</think>纠错后"])
    result = summary_server._call_transformers_with_system("纠错规则", "待纠错文本", max_new_tokens=77)
    assert result == "纠错后"
    payload = _body_of(calls[0])
    assert payload["messages"] == [
        {"role": "system", "content": "纠错规则"},
        {"role": "user", "content": "待纠错文本"},
    ]
    assert payload["max_tokens"] == 77
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}
    assert payload["temperature"] == pytest.approx(0.15)
    assert payload["top_p"] == pytest.approx(0.75)


def test_health_remote_success_and_failure(remote_env):
    calls = _capture_urlopen(remote_env, contents=["你好"])
    client = summary_server.app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data == {"status": "ok", "backend": "transformers"}
    payload = _body_of(calls[0])
    assert payload["max_tokens"] == 8
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}

    _capture_urlopen(remote_env, side_effects=[TimeoutError("down"), TimeoutError("down")])
    resp = client.get("/health")
    assert resp.status_code == 503
    data = resp.get_json()
    assert data["status"] == "error"
    assert data["backend"] == "transformers"


def test_preload_remote_skips_local_model_and_logs_no_key(remote_env, caplog):
    remote_env.setenv("SUMMARY_PRELOAD", "1")
    secret = "sk-preload-secret-000"
    remote_env.setenv("SUMMARY_OPENAI_API_KEY", secret)
    with caplog.at_level("INFO", logger=summary_server.__name__):
        summary_server._preload_on_startup()
    assert secret not in caplog.text
    assert summary_server._openai_base_url() in caplog.text


def test_gpu_info_remote_skips_local_model(remote_env):
    remote_env.setattr(
        summary_server, "_get_gpu_info", lambda: {"cuda_available": False, "device": "cpu"}
    )
    client = summary_server.app.test_client()
    resp = client.get("/gpu_info")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["status"] == "ok"
    assert data["gpu"]["mode"] == "remote"
    assert data["gpu"]["model"] == "qwen3.5-4b-awq"


def test_local_mode_preload_gpu_and_transformers_no_http(monkeypatch):
    for key in _REMOTE_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SUMMARY_PRELOAD", "1")

    loaded = []
    sentinel = (object(), object())
    monkeypatch.setattr(summary_server, "_get_tf_components", lambda: loaded.append(1) or sentinel)
    monkeypatch.setattr(summary_server, "_get_gpu_info", lambda: {"cuda_available": False})
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("本地模式不应发起 HTTP 请求")),
    )

    summary_server._preload_on_startup()
    assert loaded == [1]

    client = summary_server.app.test_client()
    resp = client.get("/gpu_info")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok", "gpu": {"cuda_available": False}}

    class _FakeTensor:
        def __init__(self, shape=(1, 3)):
            self.shape = shape

        def dim(self):
            return len(self.shape)

        def unsqueeze(self, _axis):
            return self

        def to(self, _device):
            return self

        def __getitem__(self, _item):
            return _FakeTensor((2,))

    class _FakeModel:
        def parameters(self):
            yield types.SimpleNamespace(device="cpu")

        def generate(self, input_ids=None, **kwargs):
            return [input_ids]

    fake_torch = types.SimpleNamespace(
        Tensor=_FakeTensor,
        long="long",
        tensor=lambda *a, **k: _FakeTensor(),
        inference_mode=lambda: _NullContext(),
    )
    fake_tokenizer = types.SimpleNamespace(
        pad_token_id=0,
        eos_token_id=2,
        apply_chat_template=lambda messages, **kw: [[1, 2, 3]],
        decode=lambda ids, skip_special_tokens=True: "本地生成结果",
    )
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    monkeypatch.setattr(summary_server, "_get_tf_components", lambda: (_FakeModel(), fake_tokenizer))
    assert summary_server._call_transformers("hi", enable_thinking=False) == "本地生成结果"

    monkeypatch.setenv("SUMMARY_PRELOAD", "0")
    loaded.clear()
    summary_server._preload_on_startup()
    assert loaded == []


class _NullContext:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False
