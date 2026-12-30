"""
FunASR 本地服务：单进程承载离线 + 实时所有 ASR 能力。

HTTP 端点：
- POST /asr/offline       离线转写（VAD + paraformer-zh + ct-punc + 说话人聚类）
- POST /diarize           实时窗口说话人分离（cam++ + ERes2NetV2）
- POST /punctuate         裸文本标点恢复（ct-punc）
- POST /speaker/embedding 单段音频声纹 embedding 提取
- GET  /health            模型加载状态

WebSocket 端点（实时 ASR 主链路，2026-05-13 新增以替代 Qwen3-ASR）：
- /ws/asr/streaming       paraformer-zh-streaming 流式识别 + 跨 chunk cache 持续

依赖: pip install "funasr[all]" modelscope soundfile flask-sock
模型组合:
- paraformer-zh + ct-punc + cam++   离线主链路（已有）
- paraformer-zh-streaming           实时主链路（新增，CIF 架构，无复读病态）
- ERes2NetV2                        高质量声纹 embedding
"""
from __future__ import annotations

import base64
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

# 未命中预录声纹时的占位发言人名：天干（甲乙丙丁戊己庚辛壬癸）。
# 与主服务 services/realtime_speaker.py:speaker_label 保持一致。
_HEAVENLY_STEMS = "甲乙丙丁戊己庚辛壬癸"


def _speaker_label(index: int) -> str:
    """按序号返回占位发言人名：甲、乙、丙…；超过 10 人时循环并加序号保证唯一。"""
    i = max(0, int(index))
    stem = _HEAVENLY_STEMS[i % len(_HEAVENLY_STEMS)]
    cycle = i // len(_HEAVENLY_STEMS)
    return f"{stem}{cycle + 1}" if cycle else stem


logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)
if not logger.handlers:
    _h = logging.StreamHandler(sys.stderr)
    _h.setFormatter(logging.Formatter("[%(name)s] %(levelname)s: %(message)s"))
    logger.addHandler(_h)

# 日志中长文本截断长度，便于查看模型返回是否带标点
_LOG_TEXT_MAX = 500


def _truncate(s: str, max_len: int = _LOG_TEXT_MAX) -> str:
    if not s or len(s) <= max_len:
        return s or ""
    return s[:max_len] + "…"


def _configured_hotword_entries(extra: Any = None):
    from services.asr_hotwords import load_hotword_entries
    return load_hotword_entries(extra=extra)


def _funasr_hotword_arg_from_entries(entries) -> str:
    from services.asr_hotwords import funasr_hotword_text
    return funasr_hotword_text(entries)


def _qwen_hotwords():
    return _configured_hotword_entries()


def _qwen_hotword_options(entries) -> dict[str, Any]:
    from services.asr_hotwords import qwen_hotword_options
    return qwen_hotword_options(entries)


def _qwen_hotword_prompt(entries) -> str:
    from services.asr_hotwords import qwen_hotword_prompt
    return qwen_hotword_prompt(entries)


def _generate_with_hotwords(model, **kwargs):
    """Call FunASR generate with hotwords, retrying only if this version rejects the param."""
    try:
        return model.generate(**kwargs)
    except TypeError as exc:
        if "hotword" in kwargs and "hotword" in str(exc).lower():
            hotword = kwargs.pop("hotword", "")
            logger.warning("[FunASR] 当前模型版本不接受 hotword=%s，已退化为无热词推理: %s", hotword, exc)
            return model.generate(**kwargs)
        raise


# 确保能导入 server 根目录
SERVER_DIR = Path(__file__).resolve().parent.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from flask import Flask, jsonify, request as flask_request
from flask_sock import Sock
from services import qwen_asr_config

app = Flask(__name__)
sock = Sock(app)

_FUNASR_MODEL = None
_FUNASR_STREAMING_MODEL = None
_FUNASR_STREAMING_LOCK = threading.Lock()
_SPEAKER_EMBED_MODEL = None
_SPEAKER_EMBED_MODEL_INFO = None


def _resolve_funasr_model_id(value: str | None) -> str:
    model_id = (value or "").strip()
    if not model_id:
        return "paraformer-zh"
    aliases = {
        "paraformer-zh-diar": "paraformer-zh",
    }
    return aliases.get(model_id, model_id)


def _resolve_speaker_model_id(value: str | None) -> str:
    model_id = (value or "").strip()
    return model_id or "cam++"


def _embedding_list(value) -> list[float]:
    if value is None:
        return []
    raw = value.tolist() if hasattr(value, "tolist") else value
    if not isinstance(raw, (list, tuple)):
        return []
    # FunASR cam++ may return 2D arrays like [[0.1, 0.2, ...]]; flatten to 1D.
    if raw and isinstance(raw[0], (list, tuple)):
        raw = raw[0]
    cleaned: list[float] = []
    for item in raw:
        try:
            cleaned.append(float(item))
        except (TypeError, ValueError):
            return []
    return cleaned if cleaned else []


def _collect_embeddings(payload) -> list[list[float]]:
    found: list[list[float]] = []

    def _visit(obj):
        if obj is None:
            return
        if isinstance(obj, dict):
            for key in ("spk_embedding", "embedding"):
                emb = _embedding_list(obj.get(key))
                if emb:
                    found.append(emb)
            for value in obj.values():
                _visit(value)
            return
        if isinstance(obj, (list, tuple)):
            for item in obj:
                _visit(item)

    _visit(payload)
    if not found:
        return []
    dim = len(found[0])
    return [emb for emb in found if len(emb) == dim]


def _average_embeddings(embeddings: list[list[float]]) -> list[float]:
    if not embeddings:
        return []
    dim = len(embeddings[0])
    return [sum(item[idx] for item in embeddings) / len(embeddings) for idx in range(dim)]


def _cosine_sim(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return -1.0
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(x * x for x in b))
    if norm_a <= 0 or norm_b <= 0:
        return -1.0
    return sum(x * y for x, y in zip(a, b)) / (norm_a * norm_b)


def _get_model():
    global _FUNASR_MODEL
    if _FUNASR_MODEL is not None:
        return _FUNASR_MODEL
    from funasr import AutoModel
    model_id = _resolve_funasr_model_id(os.getenv("FUNASR_MODEL_ID"))
    vad_model_id = (os.getenv("FUNASR_VAD_MODEL_ID") or "fsmn-vad").strip()
    punc_model_id = (os.getenv("FUNASR_PUNC_MODEL_ID") or "ct-punc").strip()
    spk_model_id = (os.getenv("FUNASR_SPK_MODEL_ID") or "cam++").strip()
    device = (os.getenv("FUNASR_DEVICE") or "cuda:0").strip()
    devices_to_try = [device] if device == "cpu" else [device, "cpu"]
    last_err = None
    for dev in devices_to_try:
        try:
            _FUNASR_MODEL = AutoModel(
                model=model_id,
                vad_model=vad_model_id,
                punc_model=punc_model_id,
                spk_model=spk_model_id,
                device=dev,
                disable_update=True,
            )
            logger.info(
                "[FunASR] 模型加载成功 (组件模式: model=%s vad=%s punc=%s spk=%s) device=%s",
                model_id, vad_model_id, punc_model_id, spk_model_id, dev,
            )
            return _FUNASR_MODEL
        except Exception as e:
            last_err = e
            logger.warning("[FunASR] 加载含 spk_model 失败 device=%s: %s，尝试无 spk_model 回退", dev, e)
            try:
                _FUNASR_MODEL = AutoModel(
                    model=model_id,
                    vad_model=vad_model_id,
                    punc_model=punc_model_id,
                    device=dev,
                    disable_update=True,
                )
                logger.info("[FunASR] 模型加载成功 (无说话人分离) device=%s", dev)
                return _FUNASR_MODEL
            except Exception as e2:
                last_err = e2
                if dev == "cpu":
                    raise RuntimeError(f"FunASR model load failed: {e2}") from e2
    raise RuntimeError(f"FunASR model load failed: {last_err}") from last_err


def _resolve_streaming_model_id(value: str | None) -> str:
    """支持 alias 与完整 modelscope id 两种写法。"""
    model_id = (value or "").strip()
    if not model_id:
        return "paraformer-zh-streaming"
    aliases = {
        "paraformer-zh-online": "paraformer-zh-streaming",
        "paraformer-streaming": "paraformer-zh-streaming",
    }
    return aliases.get(model_id, model_id)


def _get_streaming_model():
    """加载 paraformer-zh-streaming 流式 ASR 模型。

    与离线模型 (``_get_model``) 隔离的独立 ``AutoModel`` 实例：
    - 离线模型：``paraformer-zh + vad + punc + spk``，整段一次性识别
    - 流式模型：``paraformer-zh-streaming``，单链路无 vad/punc/spk，依赖客户端按
      ``chunk_size`` 切片送入，并在跨 chunk 间维持 ``cache`` dict

    标点恢复在写库前由后端 ``services/realtime_punc.py`` 走 ``/punctuate`` 端点
    复用同一进程的 ct-punc 模型，故流式模型不再加载 punc。
    """
    global _FUNASR_STREAMING_MODEL
    if _FUNASR_STREAMING_MODEL is not None:
        return _FUNASR_STREAMING_MODEL
    with _FUNASR_STREAMING_LOCK:
        if _FUNASR_STREAMING_MODEL is not None:
            return _FUNASR_STREAMING_MODEL
        from funasr import AutoModel
        model_id = _resolve_streaming_model_id(os.getenv("FUNASR_STREAMING_MODEL_ID"))
        device = (os.getenv("FUNASR_STREAMING_DEVICE") or os.getenv("FUNASR_DEVICE") or "cuda:0").strip()
        devices_to_try = [device] if device == "cpu" else [device, "cpu"]
        last_err: Exception | None = None
        for dev in devices_to_try:
            try:
                _FUNASR_STREAMING_MODEL = AutoModel(
                    model=model_id,
                    device=dev,
                    disable_update=True,
                )
                logger.info(
                    "[FunASR-streaming] 流式模型加载成功 model=%s device=%s",
                    model_id, dev,
                )
                return _FUNASR_STREAMING_MODEL
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "[FunASR-streaming] 加载失败 device=%s: %s",
                    dev, exc,
                )
        raise RuntimeError(f"FunASR streaming model load failed: {last_err}") from last_err


def _get_speaker_embedding_model():
    """Load ERes2NetV2 via ModelScope pipeline for high-quality speaker embeddings."""
    global _SPEAKER_EMBED_MODEL, _SPEAKER_EMBED_MODEL_INFO
    if _SPEAKER_EMBED_MODEL is not None and _SPEAKER_EMBED_MODEL_INFO is not None:
        return _SPEAKER_EMBED_MODEL, dict(_SPEAKER_EMBED_MODEL_INFO)

    from modelscope.pipelines import pipeline as ms_pipeline

    model_id = (os.getenv("SPEAKER_EMBED_MODEL_ID") or "iic/speech_eres2netv2_sv_zh-cn_16k-common").strip()
    try:
        sv = ms_pipeline(task="speaker-verification", model=model_id)
        _SPEAKER_EMBED_MODEL = sv
        _SPEAKER_EMBED_MODEL_INFO = {
            "backend": "modelscope_eres2netv2",
            "modelId": model_id,
        }
        logger.info("[ERes2NetV2] speaker embedding model loaded model=%s", model_id)
        return _SPEAKER_EMBED_MODEL, dict(_SPEAKER_EMBED_MODEL_INFO)
    except Exception as exc:
        raise RuntimeError(f"ERes2NetV2 speaker embedding model load failed: {exc}") from exc


def _extract_embedding_with_model(sv_pipeline, input_path: str) -> list[float]:
    """Extract a 192-dim speaker embedding using ERes2NetV2 pipeline."""
    try:
        result = sv_pipeline([input_path], output_emb=True)
    except Exception as exc:
        raise RuntimeError(f"ERes2NetV2 embedding extraction failed: {exc}") from exc

    embs = result.get("embs") if isinstance(result, dict) else None
    if embs is not None:
        import numpy as np
        if isinstance(embs, np.ndarray) and embs.size > 0:
            vec = embs.flatten() if embs.ndim == 1 else embs[0]
            embedding = vec.tolist()
            if embedding:
                logger.info("[ERes2NetV2] embedding extracted dim=%d", len(embedding))
                return embedding

    raise RuntimeError("ERes2NetV2 returned no usable embedding")


def _speaker_embedding_health() -> dict:
    try:
        _, info = _get_speaker_embedding_model()
        return {"status": "ok", **info}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def _remove_cjk_spaces(text: str) -> str:
    """去除中文字符之间的空格（FunASR 会在字间输出空格）。"""
    if not text or not text.strip():
        return text
    # 反复去掉「CJK 字符 + 空白 + CJK 字符」中的空白，直到不变
    cjk = r"\u4e00-\u9fff\u3000-\u303f\uff00-\uffef"
    pattern = re.compile(r"([%s])\s+([%s])" % (cjk, cjk))
    while True:
        new_text = pattern.sub(r"\1\2", text)
        if new_text == text:
            break
        text = new_text
    return text.strip()


def _has_punctuation(text: str) -> bool:
    """检查文本是否包含中文句末标点。"""
    if not text:
        return False
    return bool(re.search(r"[。！？]", text))


def _run_punc_on_text(model, text: str) -> str | None:
    """对整段文本运行标点模型，返回带标点文本；失败返回 None。"""
    if not text or not text.strip():
        return None
    punc_model = getattr(model, "punc_model", None)
    if punc_model is None:
        return None
    try:
        punc_kwargs = dict(getattr(model, "punc_kwargs", {}) or {})
        punc_kwargs.setdefault("data_type", "text")
        punc_res = model.inference(
            text.strip(),
            model=punc_model,
            kwargs=punc_kwargs,
        )
        if punc_res and isinstance(punc_res, list) and len(punc_res) > 0:
            out = punc_res[0]
            if isinstance(out, dict) and out.get("text"):
                return str(out["text"]).strip()
    except Exception as e:
        logger.warning("[FunASR] 标点后处理失败: %s", e)
    return None


def _split_sentences_with_punc(text: str) -> list[str]:
    """按句号、问号、感叹号分句，标点保留在句末。"""
    if not text or not text.strip():
        return []
    parts = re.split(r"([。！？])", text)
    sentences = []
    i = 0
    while i < len(parts):
        s = parts[i]
        if i + 1 < len(parts) and parts[i + 1] in "。！？":
            s += parts[i + 1]
            i += 2
        else:
            i += 1
        s = s.strip()
        if s:
            sentences.append(s)
    return sentences


def _b64_to_wav_path(audio_b64: str) -> str:
    raw = base64.b64decode(audio_b64 or "")
    fd, path = tempfile.mkstemp(suffix=".wav")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        return path
    except Exception:
        os.close(fd)
        raise


def _detect_audio_ext(raw: bytes) -> str:
    if not raw:
        return "wav"
    head = raw[:12]
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "webm"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"RIFF"):
        return "wav"
    return "wav"


def _b64_to_pcm_wav_path(audio_b64: str) -> str:
    """将任意常见容器音频转成 16k 单声道 wav，供 diarize 使用。"""
    raw = base64.b64decode(audio_b64 or "")
    src_ext = _detect_audio_ext(raw)
    in_fd, in_path = tempfile.mkstemp(suffix=f".{src_ext}")
    os.close(in_fd)
    out_fd, out_path = tempfile.mkstemp(suffix=".wav")
    os.close(out_fd)
    try:
        with open(in_path, "wb") as f:
            f.write(raw)
        if src_ext == "wav":
            # 已是 wav 时也强制重采样，保证后续参数一致。
            cmd = ["ffmpeg", "-y", "-i", in_path, "-ar", "16000", "-ac", "1", "-f", "wav", out_path]
        else:
            cmd = ["ffmpeg", "-y", "-i", in_path, "-ar", "16000", "-ac", "1", "-f", "wav", out_path]
        subprocess.run(cmd, capture_output=True, timeout=15, check=True)
        return out_path
    except Exception:
        # ffmpeg 不可用时尽力回退到原始 wav 写法（仅 wav 输入时可用）。
        if src_ext == "wav":
            try:
                with open(out_path, "wb") as f:
                    f.write(raw)
                return out_path
            except Exception:
                pass
        raise
    finally:
        if os.path.isfile(in_path):
            try:
                os.unlink(in_path)
            except Exception:
                pass


def _env_flag(name: str, default: bool = False) -> bool:
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    """读取整型环境变量；未设置或非法时回退 ``default``。"""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    """读取浮点型环境变量；未设置或非法时回退 ``default``。"""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _parse_qwen_asr_text(raw: str) -> str:
    """Extract visible text from Qwen3-ASR protocol wrapper.

    Typical raw: ``language Chinese<asr_text>你好世界</asr_text>``
    """
    if not raw:
        return ""
    parts = re.findall(r"<asr_text>(.*?)</asr_text>", raw, re.DOTALL)
    if parts:
        return " ".join(p.strip() for p in parts if p.strip()).strip()
    text = re.sub(r"language\s+\w+\s*<asr_text>", "", raw, flags=re.IGNORECASE)
    text = re.sub(r"</?asr_text>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\blanguage\s+\w+\b", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip()


def _qwen_asr_offline_endpoint() -> str:
    return qwen_asr_config.endpoint()


def _offline_qwen_extra_sampling() -> dict:
    """vLLM 采样参数 —— 离线比实时严格，专门抑制 m_132 那种「你你你...」复读病态。

    通过 ``extra_body`` 透传，未识别的字段会被 vLLM 忽略，所以即使部署版本
    不支持 ``no_repeat_ngram_size`` 也不会报错。
    """
    extras: dict[str, float | int] = {}
    try:
        rep = float(os.getenv("QWEN_ASR_OFFLINE_REPETITION_PENALTY") or "1.25")
        if rep > 0 and abs(rep - 1.0) > 1e-6:
            extras["repetition_penalty"] = rep
    except (TypeError, ValueError):
        pass
    try:
        freq = float(os.getenv("QWEN_ASR_OFFLINE_FREQUENCY_PENALTY") or "0.4")
        if freq:
            extras["frequency_penalty"] = freq
    except (TypeError, ValueError):
        pass
    try:
        pres = float(os.getenv("QWEN_ASR_OFFLINE_PRESENCE_PENALTY") or "0.2")
        if pres:
            extras["presence_penalty"] = pres
    except (TypeError, ValueError):
        pass
    try:
        no_rep = int(os.getenv("QWEN_ASR_OFFLINE_NO_REPEAT_NGRAM_SIZE") or "4")
        if no_rep > 0:
            extras["no_repeat_ngram_size"] = no_rep
    except (TypeError, ValueError):
        pass
    return extras


def _call_qwen_asr(wav_path: str, *, hotword_prompt: str | None = None) -> str:
    """Call Qwen3-ASR vLLM transcriptions endpoint with a WAV file."""
    with open(wav_path, "rb") as f:
        wav_bytes = f.read()
    if len(wav_bytes) < 100:
        return ""

    endpoint = _qwen_asr_offline_endpoint()
    model_name = qwen_asr_config.model_name()
    vllm = qwen_asr_config.api_style() == "vllm"
    language = (os.getenv("QWEN_ASR_LANGUAGE") or "auto").strip() or "auto"
    # 离线默认贪心解码（temperature=0）；复读惩罚参数容易压制 EOS 导致续写幻觉，默认关闭。
    temperature = float(os.getenv("QWEN_ASR_OFFLINE_TEMPERATURE")
                        or os.getenv("QWEN_ASR_TEMPERATURE", "0.1"))
    enable_itn = _env_flag("QWEN_ASR_ENABLE_ITN", default=False)
    timeout = int(os.getenv("QWEN_ASR_OFFLINE_TIMEOUT_SEC", "60"))
    max_tokens = int(os.getenv("QWEN_ASR_OFFLINE_MAX_TOKENS") or "384")
    extras = _offline_qwen_extra_sampling() if vllm else {}
    if hotword_prompt is None:
        hotword_prompt = _qwen_hotword_prompt(_qwen_hotwords())

    # vLLM Speech-to-Text 认 ``max_completion_tokens``；旧版/部分 fork 仍读 ``max_tokens``。
    # ``asr_options`` / ``extra_body`` / ``no_repeat_ngram_size`` 会被 OpenAI 协议忽略，不再下发。
    boundary = "----FunASRQwenBridge" + os.urandom(8).hex()
    parts: list[bytes] = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\n{model_name}\r\n".encode(),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"temperature\"\r\n\r\n{temperature}\r\n".encode(),
    ]
    if language.lower() not in ("", "auto"):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"language\"\r\n\r\n{language}\r\n".encode()
        )
    if vllm:
        parts.extend([
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"max_completion_tokens\"\r\n\r\n{max_tokens}\r\n".encode(),
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"max_tokens\"\r\n\r\n{max_tokens}\r\n".encode(),
        ])
    if hotword_prompt:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"prompt\"\r\n\r\n{hotword_prompt}\r\n".encode(),
        )
    # 只透传 vLLM STT 文档列出的采样字段，避免 protocol "ignored" 噪音。
    for key in ("frequency_penalty", "presence_penalty", "repetition_penalty", "top_p", "top_k"):
        if key not in extras:
            continue
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{extras[key]}\r\n".encode(),
        )
    parts.extend([
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode(),
        wav_bytes,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    body = b"".join(parts)

    chat_endpoint = qwen_asr_config.chat_endpoint()
    try:
        data = json.loads(qwen_asr_config.request(
            endpoint, timeout=timeout, body=body, content_type=f"multipart/form-data; boundary={boundary}",
        ))
        if not isinstance(data.get("text"), str):
            raise ValueError("Qwen ASR 结果缺少 text 字段")
        return _clamp_qwen_asr_text(_parse_qwen_asr_text(data["text"].strip()))
    except Exception as exc:
        if not chat_endpoint:
            raise
        logger.warning("[Qwen-ASR] 转写接口失败 (%s)，尝试同一服务的 chat/completions", type(exc).__name__)

    audio_b64 = base64.b64encode(wav_bytes).decode()

    if language.lower() in ("", "auto"):
        lang_hint = "请准确逐字转写下面这段音频，保持说话原语言，不要翻译，不要总结。"
    elif language.lower().startswith("zh"):
        lang_hint = "请将下面这段中文音频准确转写为中文文本。"
    else:
        lang_hint = f"请将下面这段{language}音频准确转写为原语言文本，不要翻译，不要总结。"
    if enable_itn:
        fmt_hint = "请输出经过ITN规范化后的文本，不要总结，不要翻译。"
    else:
        fmt_hint = "请输出原始转写文本，不要做ITN润饰，不要总结，不要翻译。"
    hint_text = f"{lang_hint}{hotword_prompt}{fmt_hint}"

    chat_payload = {
        "model": model_name,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": hint_text},
                {"type": "audio_url", "audio_url": {"url": f"data:audio/wav;base64,{audio_b64}"}},
            ],
        }],
        "stream": False,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if extras:
        # 顶层与 extra_body 同时挂，部分 vLLM 版本只读其一。
        chat_payload.update(extras)
        chat_payload["extra_body"] = {**chat_payload.get("extra_body", {}), **extras}
    chat_body = json.dumps(chat_payload).encode()
    data = json.loads(qwen_asr_config.request(
        chat_endpoint, timeout=timeout, body=chat_body, content_type="application/json",
    ))
    raw_text = (data.get("choices") or [{}])[0].get("message", {}).get("content", "")
    return _clamp_qwen_asr_text(_parse_qwen_asr_text(raw_text))



def _merge_same_speaker_segments(
    segments: list[dict],
    gap_threshold_ms: int = 1200,
    max_chunk_ms: int = 25_000,
) -> list[dict]:
    """Merge consecutive same-speaker segments when the gap is within threshold.

    A new segment is created when:
    - The speaker changes, or
    - The gap between consecutive segments from the same speaker exceeds ``gap_threshold_ms``, or
    - Continuing the merge would push the merged duration past ``max_chunk_ms``
      （防止把幽灵发言人的零散爆点拼成 50s+ 的"长静音音频"，那会触发 Qwen3-ASR
      的单字复读病态，详见 m_132 故障 server/docs/ANALYSIS_M132.md）

    ``gap_threshold_ms`` 之所以从 3000 收紧到 1200：实际语句间停顿 ~1.7~2.0s
    完全在 3000ms 阈值内，会被错误地聚成同一段。1200ms ≈ 一个语义停顿，
    既能把同一个人连续讲话的多个 VAD 子句合起来，又能在真正的换轮 / 静音时
    及时断开。
    """
    if not segments:
        return []
    merged: list[dict] = []
    current = dict(segments[0])
    for seg in segments[1:]:
        gap = seg["start_ms"] - current["end_ms"]
        merged_duration = max(current["end_ms"], seg["end_ms"]) - current["start_ms"]
        if (
            seg["speaker_id"] == current["speaker_id"]
            and gap <= gap_threshold_ms
            and merged_duration <= max_chunk_ms
        ):
            current["end_ms"] = max(current["end_ms"], seg["end_ms"])
        else:
            merged.append(current)
            current = dict(seg)
    merged.append(current)

    for seg in merged:
        seg["offset_ms"] = seg["start_ms"]
        seg["timestamp"] = f"{seg['start_ms'] // 60000:02d}:{(seg['start_ms'] % 60000) // 1000:02d}"

    logger.info(
        "[offline] 合并同发言人片段: %d → %d (gap_threshold=%dms, max_chunk=%dms)",
        len(segments), len(merged), gap_threshold_ms, max_chunk_ms,
    )
    return merged


# 复读病态正则：``(.{1,3})\1{N,}`` 表示 1~3 字 token 连续重复 N+1 次。
# ``OFFLINE_QWEN_DEGEN_REPEAT_TIMES`` 控制 N（默认 8，即连续重复 ≥ 9 次判定病态）。
_DEGENERATE_REPEAT_TIMES = max(1, _env_int("OFFLINE_QWEN_DEGEN_REPEAT_TIMES", 8))
_DEGENERATE_REPEAT_RE = re.compile(rf"(.{{1,3}})\1{{{_DEGENERATE_REPEAT_TIMES},}}")


def _is_degenerate_asr_text(text: str) -> bool:
    """Detect Qwen3-ASR repetition pathology in offline transcriptions.

    病态特征任一命中即判定（m_132 实证），阈值均可用环境变量覆盖：
    - 1~3 字 token 连续重复 ≥ ``OFFLINE_QWEN_DEGEN_REPEAT_TIMES``+1 次（``你你你你...``）
    - 去掉空白后单字符占比 > ``OFFLINE_QWEN_DEGEN_CHAR_RATIO``
    - 文本长度 > ``OFFLINE_QWEN_DEGEN_LONG_LEN`` 且去重后唯一字符 ≤ ``OFFLINE_QWEN_DEGEN_LONG_UNIQUE``
    """
    if not text:
        return False
    stripped = "".join(text.split())
    if len(stripped) < _env_int("OFFLINE_QWEN_DEGEN_MIN_CHARS", 12):
        return False
    if _DEGENERATE_REPEAT_RE.search(stripped):
        return True
    most_count = 0
    for ch in set(stripped):
        c = stripped.count(ch)
        if c > most_count:
            most_count = c
    if most_count / len(stripped) > _env_float("OFFLINE_QWEN_DEGEN_CHAR_RATIO", 0.7):
        return True
    if (
        len(stripped) > _env_int("OFFLINE_QWEN_DEGEN_LONG_LEN", 60)
        and len(set(stripped)) <= _env_int("OFFLINE_QWEN_DEGEN_LONG_UNIQUE", 3)
    ):
        return True
    return False


# m_316：Qwen 在 Folio 底噪上语义续写祝福语/成语墙。字密闸门 + 套话标记互补。
# 正常中文口语约 4~6 字/秒；12 字/秒已远超连续快语，149 字/秒必为幻觉。
_SEMANTIC_HALLUCINATION_MARKERS = (
    "好好学习天天向上",
    "下期节目见",
    "阖家欢乐",
    "祝各位观众",
    "财源滚滚",
    "大家晚安",
    "谢谢老师再见",
    "节日愉快万事如意",
)


def _strip_asr_chars(text: str) -> str:
    return "".join((text or "").split())


def _is_latin_dominant(text: str) -> bool:
    letters = [ch for ch in (text or "") if ch.isalpha()]
    if not letters:
        return False
    ascii_alpha = sum(1 for ch in letters if ord(ch) < 128)
    return ascii_alpha / len(letters) > 0.8


def _is_overdense_asr_text(text: str, duration_ms: int) -> bool:
    """字密 / 词密闸门：单位时长产出过高则判定语义幻觉（m_316）。

    中文按非空白字数/秒（``OFFLINE_QWEN_MAX_CHARS_PER_SEC`` 默认 12）；
    英文等拉丁文本按词数/秒（``OFFLINE_QWEN_MAX_WORDS_PER_SEC`` 默认 7，
    ``OFFLINE_QWEN_OVERDENSE_MIN_WORDS`` 默认 25），避免正常英文语速被误杀。
    """
    if _is_latin_dominant(text):
        words = (text or "").split()
        if len(words) < _env_int("OFFLINE_QWEN_OVERDENSE_MIN_WORDS", 25):
            return False
        duration_sec = max(int(duration_ms), 1) / 1000.0
        max_wps = _env_float("OFFLINE_QWEN_MAX_WORDS_PER_SEC", 7.0)
        if max_wps <= 0:
            return False
        return len(words) / duration_sec > max_wps
    stripped = _strip_asr_chars(text)
    min_chars = _env_int("OFFLINE_QWEN_OVERDENSE_MIN_CHARS", 80)
    if len(stripped) < min_chars:
        return False
    duration_sec = max(int(duration_ms), 1) / 1000.0
    max_cps = _env_float("OFFLINE_QWEN_MAX_CHARS_PER_SEC", 12.0)
    if max_cps <= 0:
        return False
    return len(stripped) / duration_sec > max_cps


def _has_semantic_hallucination_markers(text: str) -> bool:
    """高频节目口播 / 祝福套话标记（m_316 截图实证），长文本命中即判幻觉。"""
    stripped = _strip_asr_chars(text)
    min_chars = _env_int("OFFLINE_QWEN_HALLUCINATION_MARKER_MIN_CHARS", 120)
    if len(stripped) < min_chars:
        return False
    hits = sum(1 for m in _SEMANTIC_HALLUCINATION_MARKERS if m in stripped)
    need = max(1, _env_int("OFFLINE_QWEN_HALLUCINATION_MARKER_HITS", 1))
    return hits >= need


def _is_unusable_qwen_asr_text(text: str, duration_ms: int) -> bool:
    """综合判定：复读病态 / 字密过高 / 语义套话 → 弃用 Qwen 输出。"""
    if _is_degenerate_asr_text(text):
        return True
    if _is_overdense_asr_text(text, duration_ms):
        return True
    if _has_semantic_hallucination_markers(text):
        return True
    return False


def _clamp_qwen_asr_text(text: str) -> str:
    """客户端硬截断：transcriptions 常忽略 max_tokens，超预算则截断。

    中文场景近似 1 字 ≈ 1 token；预算取 ``QWEN_ASR_OFFLINE_MAX_TOKENS``。
    """
    stripped_len_budget = max(32, _env_int("QWEN_ASR_OFFLINE_MAX_TOKENS", 384))
    raw = (text or "").strip()
    if not raw:
        return ""
    if _is_latin_dominant(raw):
        max_words = max(16, int(stripped_len_budget * 0.8))
        words = raw.split()
        if len(words) <= max_words:
            return raw
        clipped = " ".join(words[:max_words]).rstrip("，,、；; ")
        logger.warning(
            "[Qwen-ASR] 英文输出超过词预算 %d，硬截断 %d→%d 词",
            max_words, len(words), len(clipped.split()),
        )
        return clipped
    # 按去空白字符数计量；保留原文切片避免破坏标点位置过多
    compact = _strip_asr_chars(raw)
    if len(compact) <= stripped_len_budget:
        return raw
    # 按原文前进直到累计非空白字符达到预算
    kept: list[str] = []
    seen = 0
    for ch in raw:
        if not ch.isspace():
            if seen >= stripped_len_budget:
                break
            seen += 1
        kept.append(ch)
    clipped = "".join(kept).rstrip("，,、；; ")
    logger.warning(
        "[Qwen-ASR] 输出超过 token 预算 %d，硬截断 %d→%d 字",
        stripped_len_budget, len(compact), len(_strip_asr_chars(clipped)),
    )
    return clipped


def _detect_silences(wav_path: str, *, noise_db: float | None = None, min_silence_ms: int | None = None) -> list[tuple[int, int]]:
    """Run ``ffmpeg silencedetect`` and return ``[(silence_start_ms, silence_end_ms), ...]``.

    失败时返回空列表（调用方按"无法识别静音"处理，回退到固定时长切分）。

    ``noise_db`` / ``min_silence_ms`` 未显式传入时从环境变量读取：
    ``OFFLINE_QWEN_SILENCE_NOISE_DB``（默认 -35.0）、``OFFLINE_QWEN_MIN_SILENCE_MS``（默认 800）。
    """
    if noise_db is None:
        noise_db = _env_float("OFFLINE_QWEN_SILENCE_NOISE_DB", -35.0)
    if min_silence_ms is None:
        min_silence_ms = _env_int("OFFLINE_QWEN_MIN_SILENCE_MS", 800)
    try:
        proc = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-nostats", "-nostdin",
                "-i", wav_path,
                "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_ms / 1000.0:.3f}",
                "-f", "null", "-",
            ],
            capture_output=True, timeout=30,
        )
    except Exception as exc:
        logger.warning("[silencedetect] ffmpeg 调用失败: %s", exc)
        return []
    stderr = proc.stderr.decode(errors="replace") if proc.stderr else ""
    if not stderr:
        return []
    silences: list[tuple[int, int]] = []
    pending_start: float | None = None
    for line in stderr.splitlines():
        if "silence_start:" in line:
            try:
                pending_start = float(line.rsplit("silence_start:", 1)[1].strip().split()[0])
            except (ValueError, IndexError):
                pending_start = None
            continue
        if "silence_end:" in line and pending_start is not None:
            try:
                end = float(line.rsplit("silence_end:", 1)[1].split("|", 1)[0].strip())
            except (ValueError, IndexError):
                pending_start = None
                continue
            silences.append((int(pending_start * 1000), int(end * 1000)))
            pending_start = None
    return silences


def _vad_split_for_qwen(
    wav_path: str,
    start_ms: int,
    end_ms: int,
    *,
    max_chunk_ms: int = 25_000,
    min_silence_ms: int | None = None,
) -> list[tuple[int, int]]:
    """Split [start_ms, end_ms) into sub-chunks ≤ ``max_chunk_ms`` along silences.

    优先在静音中点切断；如果切完仍有 chunk 超长，则在该 chunk 中点强制切。
    返回的区间用整段 wav 的绝对时间（毫秒）。
    """
    if end_ms - start_ms <= max_chunk_ms:
        return [(start_ms, end_ms)]
    silences = _detect_silences(wav_path, min_silence_ms=min_silence_ms)
    boundaries: list[int] = [start_ms]
    for s_ms, e_ms in silences:
        mid = (s_ms + e_ms) // 2
        if start_ms < mid < end_ms:
            boundaries.append(mid)
    boundaries.append(end_ms)
    boundaries = sorted(set(boundaries))

    chunks: list[tuple[int, int]] = []
    cur_start = boundaries[0]
    for i in range(1, len(boundaries)):
        if boundaries[i] - cur_start >= max_chunk_ms or i == len(boundaries) - 1:
            chunks.append((cur_start, boundaries[i]))
            cur_start = boundaries[i]

    refined: list[tuple[int, int]] = []
    for chunk_start, chunk_end in chunks:
        if chunk_end - chunk_start <= max_chunk_ms:
            refined.append((chunk_start, chunk_end))
            continue
        n_parts = (chunk_end - chunk_start + max_chunk_ms - 1) // max_chunk_ms
        step = (chunk_end - chunk_start) // n_parts
        cursor = chunk_start
        for j in range(n_parts):
            seg_end = chunk_end if j == n_parts - 1 else cursor + step
            refined.append((cursor, seg_end))
            cursor = seg_end
    return refined


# sub-chunk 结尾省略号：Qwen3-ASR 在静音切片处把句子切断后会补出「……」，拼接回
# 整段前先剥掉，避免卡片内部/结尾残留省略号。只匹配省略号，单个句末标点保留。
_QWEN_TRAILING_ELLIPSIS_RE = re.compile(r"(?:…|⋯|\.{2,}|．{2,})+$")
_QWEN_SUBJOIN_END_PUNCT = frozenset("。！？；，、,.!?;…（([{《「『\"'")
_QWEN_SUBJOIN_START_PUNCT = frozenset("。！？；，、,.!?;…）)]}》」』\"'")


def _strip_trailing_ellipsis(text: str) -> str:
    s = (text or "").rstrip()
    while True:
        new = _QWEN_TRAILING_ELLIPSIS_RE.sub("", s).rstrip()
        if new == s:
            break
        s = new
    return s


def _join_qwen_sub_texts(sub_texts: list[str]) -> str:
    """拼接同一片段的多个 sub-chunk 文本：剥掉各 sub-chunk 结尾被切断补出的省略号，
    衔接处若两端都无标点则补「，」保持可读。"""
    parts = [str(t or "").strip() for t in sub_texts if str(t or "").strip()]
    out = ""
    for piece in parts:
        piece = _strip_trailing_ellipsis(piece) or piece
        if not out:
            out = piece
            continue
        if out[-1] not in _QWEN_SUBJOIN_END_PUNCT and piece[0] not in _QWEN_SUBJOIN_START_PUNCT:
            out = f"{out}，{piece}"
        else:
            out = f"{out}{piece}"
    return out


def _transcribe_segments_with_qwen(
    wav_path: str,
    segments: list[dict],
    *,
    max_chunk_ms: int = 25_000,
    require_success: bool = False,
) -> list[dict]:
    """Re-transcribe each segment using Qwen3-ASR, replacing FunASR text.

    针对每个片段：
    1. 先按内部静音 + ``max_chunk_ms`` 上限切成多个 sub-chunk
       —— 单次 Qwen 调用音频不超过 ~25s，避免 m_132 那种 51s 长音频引发的复读病态；
    2. sub-chunk 转写文本若被 :func:`_is_unusable_qwen_asr_text` 判定（复读 / 字密 /
       语义套话），直接丢弃该 sub-chunk 的 Qwen 输出，保留 FunASR 原文兜底；
    3. 所有 sub-chunk 文本按时间序拼接回 ``seg["content"]``。
    """
    total = len(segments)
    success_count = 0
    qwen_lang = (os.getenv("QWEN_ASR_LANGUAGE") or "auto").strip().lower()
    base_hotword_prompt = _qwen_hotword_prompt(_qwen_hotwords())
    for idx, seg in enumerate(segments):
        seg_start = int(seg["start_ms"])
        seg_end = int(seg["end_ms"])
        seg_dur = max(0, seg_end - seg_start)
        sub_ranges = _vad_split_for_qwen(
            wav_path,
            seg_start,
            seg_end,
            max_chunk_ms=max_chunk_ms,
        )
        fallback_text = str(seg.get("content") or "").strip()
        if not sub_ranges:
            logger.warning(
                "[Qwen-ASR] 片段 %d/%d 无可用静音切分 [%d-%d ms]，保留 FunASR 原文",
                idx + 1, total, seg_start, seg_end,
            )
            continue

        # 中文上下文 prompt 会干扰纯英文识别（导致空输出或句尾续写碎片），仅对中文片段下发。
        allow_hotwords = qwen_lang.startswith("zh") or bool(re.search(r"[\u3400-\u9fff]", fallback_text))
        seg_prompt = base_hotword_prompt if allow_hotwords else ""
        sub_texts: list[str] = []
        any_qwen_text = False
        degenerate_count = 0
        for sub_idx, (sub_start, sub_end) in enumerate(sub_ranges):
            slice_path = _concat_wav_ranges(wav_path, [(sub_start, sub_end)])
            if not slice_path:
                logger.warning(
                    "[Qwen-ASR] 片段 %d/%d sub %d/%d 音频切片失败 [%d-%d ms]",
                    idx + 1, total, sub_idx + 1, len(sub_ranges), sub_start, sub_end,
                )
                continue
            try:
                text = _call_qwen_asr(slice_path, hotword_prompt=seg_prompt)
                if not text and seg_prompt:
                    text = _call_qwen_asr(slice_path, hotword_prompt="")
                if not text:
                    continue
                sub_dur = max(0, int(sub_end) - int(sub_start))
                if _is_unusable_qwen_asr_text(text, sub_dur):
                    degenerate_count += 1
                    logger.warning(
                        "[Qwen-ASR] 片段 %d/%d sub %d/%d 检测到不可用输出 "
                        "(degen/overdense/halluc) [%d-%d ms] %s: '%s'，弃用",
                        idx + 1, total, sub_idx + 1, len(sub_ranges),
                        sub_start, sub_end, seg.get("speaker") or "?",
                        _truncate(text, 60),
                    )
                    continue
                sub_texts.append(text)
                any_qwen_text = True
            except Exception as exc:
                logger.warning(
                    "[Qwen-ASR] 片段 %d/%d sub %d/%d 转录失败 [%d-%d ms]: %s",
                    idx + 1, total, sub_idx + 1, len(sub_ranges), sub_start, sub_end, exc,
                )
            finally:
                try:
                    os.unlink(slice_path)
                except Exception:
                    pass

        if any_qwen_text:
            joined = _join_qwen_sub_texts(sub_texts).strip()
            if joined and not _is_unusable_qwen_asr_text(joined, seg_dur):
                seg["content"] = joined
                seg["qwen_asr_applied"] = True
                success_count += 1
                logger.info(
                    "[Qwen-ASR] 片段 %d/%d [%d-%d ms] %s (subs=%d, drop_degen=%d): %s",
                    idx + 1, total, seg_start, seg_end,
                    seg["speaker"], len(sub_ranges), degenerate_count,
                    _truncate(joined, 80),
                )
            else:
                logger.warning(
                    "[Qwen-ASR] 片段 %d/%d 拼接后仍不可用 [%d-%d ms]，保留 FunASR 原文: '%s'",
                    idx + 1, total, seg_start, seg_end,
                    _truncate(fallback_text, 60),
                )
        else:
            logger.warning(
                "[Qwen-ASR] 片段 %d/%d 所有 sub-chunk 均无可用输出 [%d-%d ms]，保留 FunASR 原文: '%s'",
                idx + 1, total, seg_start, seg_end,
                _truncate(fallback_text, 60),
            )
    if require_success and segments and success_count <= 0:
        raise RuntimeError("OFFLINE_ASR_USE_QWEN 已启用，但 Qwen3-ASR 没有成功重转任何片段，请检查 QWEN_ASR_ENDPOINT_FOR_OFFLINE 和模型名")
    return segments


def _normalize_segment(item: dict, idx: int) -> dict:
    content = str(
        item.get("text") or item.get("content") or item.get("value") or ""
    ).strip()
    content = _remove_cjk_spaces(content)
    start_ms = int(item.get("start_ms") or item.get("start") or item.get("begin_time", 0) or 0)
    if "begin_time" in item and start_ms == 0:
        begin = item.get("begin_time")
        if isinstance(begin, (int, float)):
            start_ms = int(begin * 1000) if begin < 1e6 else int(begin)
    end_ms = int(item.get("end_ms") or item.get("end") or item.get("end_time", start_ms + 3000) or start_ms + 3000)
    if "end_time" in item and end_ms <= start_ms:
        et = item.get("end_time")
        if isinstance(et, (int, float)):
            end_ms = int(et * 1000) if et < 1e6 else int(et)

    spk = item.get("spk")
    if spk is not None:
        spk_int = int(spk)
        speaker_id = f"spk_{spk_int}"
        speaker = _speaker_label(spk_int)
    else:
        speaker_id = str(item.get("speaker_id") or item.get("speaker") or f"spk_local_{idx}")
        speaker = str(item.get("speaker") or item.get("speaker_label") or "")
        if not speaker:
            m = re.search(r"(\d+)$", speaker_id)
            order = int(m.group(1)) if m else idx
            speaker = _speaker_label(order)
    seg = {
        "content": content or "(空)",
        "start_ms": start_ms,
        "end_ms": max(end_ms, start_ms),
        "speaker_id": speaker_id,
        "speaker": speaker,
        "offset_ms": start_ms,
        "timestamp": f"{start_ms // 60000:02d}:{(start_ms % 60000) // 1000:02d}",
    }
    raw_emb = item.get("spk_embedding")
    if raw_emb is not None:
        emb = _embedding_list(raw_emb)
        if emb:
            seg["spk_embedding"] = emb
    return seg


@app.route("/asr/offline", methods=["POST"])
def asr_offline():
    payload = flask_request.get_json(silent=True) or {}
    audio_b64 = payload.get("audio_base64") or ""
    audio_url = (payload.get("audio_url") or "").strip()
    meeting_title = str(payload.get("meeting_title") or "离线会议")
    fmt = (payload.get("format") or "wav").strip().lower()
    hotword_entries = _configured_hotword_entries(payload.get("hotwords") or payload.get("hotword"))

    if not audio_b64 and not audio_url:
        return jsonify({"error": "audio_base64 or audio_url required"}), 400

    try:
        model = _get_model()
    except RuntimeError as e:
        return jsonify({"error": str(e), "provider": "funasr"}), 503

    input_path = None
    _tmp_src_path = None  # 非 wav 时原始格式临时文件，需在 finally 中清理
    _generated_input_path = None
    try:
        payload_use_qwen = payload.get("use_qwen")
        if isinstance(payload_use_qwen, bool):
            qwen_enabled = payload_use_qwen
        else:
            from services.runtime_settings import effective_offline_use_qwen
            qwen_enabled = effective_offline_use_qwen()

        if audio_b64:
            if fmt != "wav":
                # 非 wav 时用 ffmpeg 转为 16kHz 单声道 wav，避免 torchaudio 对 mp3 等格式兼容性问题
                raw = base64.b64decode(audio_b64)
                fd, _tmp_src_path = tempfile.mkstemp(suffix="." + (fmt or "mp3"))
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                wav_fd, input_path = tempfile.mkstemp(suffix=".wav")
                os.close(wav_fd)
                try:
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", _tmp_src_path, "-ar", str(_env_int("OFFLINE_QWEN_SAMPLE_RATE", 16000)), "-ac", "1", "-f", "wav", input_path],
                        capture_output=True,
                        timeout=120,
                        check=True,
                    )
                except subprocess.CalledProcessError as e:
                    raise RuntimeError(
                        f"ffmpeg 转换失败（格式 {fmt}），请确保音频文件有效且已安装 ffmpeg: {e.stderr.decode(errors='replace')[:200]}"
                    ) from e
                _generated_input_path = input_path
            else:
                input_path = _b64_to_wav_path(audio_b64)
                _generated_input_path = input_path
        else:
            # 仅 URL 时需模型支持；部分版本需本地路径。
            # 本地非 WAV 文件若启用 Qwen 混合模式，必须先转 WAV：FunASR 可直接读 MP3，
            # 但后续 Qwen 分段切片使用 wave.open，只接受 RIFF/WAV。
            input_path = audio_url
            if qwen_enabled and os.path.isfile(input_path):
                ext = os.path.splitext(input_path)[1].lstrip(".").lower()
                if ext and ext != "wav":
                    wav_fd, wav_path = tempfile.mkstemp(suffix=".wav")
                    os.close(wav_fd)
                    try:
                        subprocess.run(
                            ["ffmpeg", "-y", "-i", input_path, "-ar", str(_env_int("OFFLINE_QWEN_SAMPLE_RATE", 16000)), "-ac", "1", "-f", "wav", wav_path],
                            capture_output=True,
                            timeout=180,
                            check=True,
                        )
                    except subprocess.CalledProcessError as e:
                        raise RuntimeError(
                            f"ffmpeg 转换失败（格式 {ext}），请确保音频文件有效且已安装 ffmpeg: {e.stderr.decode(errors='replace')[:200]}"
                        ) from e
                    input_path = wav_path
                    _generated_input_path = wav_path

        batch_size_s = int(os.getenv("FUNASR_BATCH_SIZE_S") or "300")
        batch_size_s = max(2, min(batch_size_s, 600))
        generate_kwargs: dict[str, Any] = {
            "input": input_path,
            "batch_size_s": batch_size_s,
        }
        if hotword_entries:
            generate_kwargs["hotword"] = _funasr_hotword_arg_from_entries(hotword_entries)
            logger.info("[FunASR] offline hotwords=%s meeting=%s", hotword_entries, meeting_title)
        result = _generate_with_hotwords(model, **generate_kwargs)
        if isinstance(result, list):
            r0 = result[0] if result and isinstance(result[0], dict) else {}
            si = r0.get("sentence_info") or []
            logger.info(
                "[FunASR] result keys=%s, sentence_info 条数=%d, 首条 spk=%s",
                list(r0.keys()),
                len(si) if isinstance(si, list) else 0,
                si[0].get("spk") if isinstance(si, list) and si and isinstance(si[0], dict) else "无",
            )
        elif isinstance(result, dict):
            si = result.get("sentence_info") or []
            logger.info(
                "[FunASR] result keys=%s, sentence_info 条数=%d",
                list(result.keys()),
                len(si) if isinstance(si, list) else 0,
            )
        segments = []
        if isinstance(result, list):
            for r in result:
                if isinstance(r, dict):
                    # sentence_info 包含说话人分离结果（spk_model 启用时），优先使用
                    si = r.get("sentence_info")
                    if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                        logger.info("[FunASR] 使用 sentence_info（含说话人标签）, 共 %d 句", len(si))
                        for s in si:
                            segments.append(_normalize_segment(s, len(segments)))
                    else:
                        segs = r.get("segments") or r.get("sentence_list") or r.get("result") or [r]
                        for i, s in enumerate(segs):
                            segments.append(_normalize_segment(s, len(segments)))
                elif hasattr(r, "get"):
                    segments.append(_normalize_segment(r, len(segments)))
        elif isinstance(result, dict):
            si = result.get("sentence_info")
            if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                logger.info("[FunASR] 使用 sentence_info（含说话人标签）, 共 %d 句", len(si))
                for s in si:
                    segments.append(_normalize_segment(s, len(segments)))
            else:
                segs = (
                    result.get("segments")
                    or result.get("sentence_list")
                    or result.get("result")
                    or [result]
                )
                for i, s in enumerate(segs):
                    segments.append(_normalize_segment(s, i))

        # 判断是否来自 sentence_info（说话人分离模式，文本已含标点，无需顶层覆盖）
        _used_sentence_info = False
        if isinstance(result, list) and result and isinstance(result[0], dict):
            si = result[0].get("sentence_info")
            if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                _used_sentence_info = True
        elif isinstance(result, dict):
            si = result.get("sentence_info")
            if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                _used_sentence_info = True

        top_text = None
        if isinstance(result, list) and len(result) > 0 and isinstance(result[0], dict):
            top_text = (result[0].get("text") or "").strip()
        elif isinstance(result, dict):
            top_text = (result.get("text") or "").strip()
        if top_text and segments and not _used_sentence_info:
            top_text = _remove_cjk_spaces(top_text)
            if not _has_punctuation(top_text):
                punc_text = _run_punc_on_text(model, top_text)
                if punc_text:
                    top_text = _remove_cjk_spaces(punc_text)
                    logger.info("[FunASR] 已对整段文本做标点后处理，预览: %s", _truncate(top_text))
            sentences = _split_sentences_with_punc(top_text)
            logger.info(
                "[FunASR] 顶层 text 分句数=%d, segment 数=%d, 是否用顶层覆盖=%s",
                len(sentences),
                len(segments),
                len(sentences) == len(segments),
            )
            if len(sentences) == len(segments):
                for i, seg in enumerate(segments):
                    seg["content"] = sentences[i]
                logger.info("[FunASR] 已用顶层带标点文本覆盖各 segment")
            elif len(segments) == 1 and top_text:
                segments[0]["content"] = top_text
                logger.info("[FunASR] 单 segment，已用整段带标点文本覆盖")
            else:
                logger.info(
                    "[FunASR] 分句数≠segment 数，未覆盖；首句预览: %s",
                    _truncate(sentences[0]) if sentences else "无",
                )

        if not segments:
            return jsonify({"segments": [], "provider": "local", "is_mock": False})

        # ── Qwen3-ASR hybrid mode: keep FunASR VAD/speaker, replace transcription ──
        # ``payload.use_qwen`` 由后端在调用时显式传入（True/False），优先级高于环境变量。
        # 这样"实时会议 refine"可以独立关闭 Qwen 混合（避免 m_136 那种语言模型幻听），
        # 而用户主动上传的离线会议仍按 OFFLINE_ASR_USE_QWEN 全局开关行为。
        if qwen_enabled and input_path and os.path.isfile(input_path):
            gap_ms = int(os.getenv("OFFLINE_SPEAKER_MERGE_GAP_MS", "1200"))
            max_chunk_ms = int(os.getenv("OFFLINE_QWEN_MAX_CHUNK_MS", "25000"))
            qwen_strict = _env_flag("OFFLINE_ASR_QWEN_STRICT", default=True)
            logger.info(
                "[offline] Qwen3-ASR 混合模式启用，原始片段 %d 条，合并阈值 %dms，单chunk上限 %dms，strict=%s",
                len(segments), gap_ms, max_chunk_ms, qwen_strict,
            )
            merged = _merge_same_speaker_segments(
                segments, gap_threshold_ms=gap_ms, max_chunk_ms=max_chunk_ms,
            )
            segments = _transcribe_segments_with_qwen(
                input_path, merged, max_chunk_ms=max_chunk_ms, require_success=qwen_strict,
            )
            logger.info("[offline] Qwen3-ASR 转录完成，最终片段 %d 条", len(segments))

        return jsonify({"segments": segments, "provider": "local", "is_mock": False})
    except Exception as e:
        logger.exception("[FunASR] /asr/offline 处理异常: %s", e)
        return jsonify({"error": str(e), "segments": []}), 500
    finally:
        for p in (_tmp_src_path, _generated_input_path):
            if p and os.path.isfile(p):
                try:
                    os.unlink(p)
                except Exception:
                    pass


def _read_wav_params(wav_path: str):
    """Return (rate, n_channels, samp_width, total_frames, all_frames_bytes)."""
    import wave
    with wave.open(wav_path, "rb") as wf:
        rate = wf.getframerate()
        n_channels = wf.getnchannels()
        samp_width = wf.getsampwidth()
        total_frames = wf.getnframes()
        all_data = wf.readframes(total_frames)
    return rate, n_channels, samp_width, total_frames, all_data


def _concat_wav_ranges(wav_path: str, ranges_ms: list[tuple[int, int]]) -> str | None:
    """Concatenate multiple [start_ms, end_ms) ranges from a WAV into one temp file."""
    import wave
    if not ranges_ms:
        return None
    try:
        rate, n_channels, samp_width, total_frames, all_data = _read_wav_params(wav_path)
        bytes_per_frame = n_channels * samp_width
        chunks: list[bytes] = []
        for s_ms, e_ms in ranges_ms:
            s_frame = max(0, int(s_ms * rate / 1000))
            e_frame = min(total_frames, int(e_ms * rate / 1000))
            if e_frame <= s_frame:
                continue
            offset = s_frame * bytes_per_frame
            length = (e_frame - s_frame) * bytes_per_frame
            chunks.append(all_data[offset:offset + length])
        if not chunks:
            return None
        fd, out_path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        with wave.open(out_path, "wb") as wf_out:
            wf_out.setnchannels(n_channels)
            wf_out.setsampwidth(samp_width)
            wf_out.setframerate(rate)
            wf_out.writeframes(b"".join(chunks))
        return out_path
    except Exception as exc:
        logger.warning("[diarize] _concat_wav_ranges failed: %s", exc)
        return None


def _backfill_grouped_embeddings(wav_path: str, segments: list[dict]):
    """Group segments by FunASR's local ``spk`` label, extract ONE embedding per
    speaker group from the concatenated audio using ERes2NetV2, then assign
    that embedding to every segment in the group.

    Grouping by local spk label means ERes2NetV2 gets 10-20+ seconds of a
    single speaker's voice, producing highly stable 192-dim embeddings.
    """
    try:
        spk_model, _ = _get_speaker_embedding_model()
    except RuntimeError as exc:
        logger.warning("[diarize] cannot load speaker model for grouped backfill: %s", exc)
        return

    groups: dict[str, list[dict]] = {}
    for seg in segments:
        if seg.get("spk_embedding"):
            continue
        local_id = seg.get("speaker_id") or "unknown"
        groups.setdefault(local_id, []).append(seg)

    if not groups:
        return

    filled_groups = 0
    for local_id, group_segs in groups.items():
        ranges = [(seg["start_ms"], seg["end_ms"]) for seg in group_segs]
        total_dur = sum(e - s for s, e in ranges)
        concat_path = _concat_wav_ranges(wav_path, ranges)
        if not concat_path:
            continue
        try:
            emb = _extract_embedding_with_model(spk_model, concat_path)
            if emb:
                for seg in group_segs:
                    seg["spk_embedding"] = emb
                filled_groups += 1
                logger.info(
                    "[diarize] group %s: %d segs, %dms total → embedding dim=%d",
                    local_id, len(group_segs), total_dur, len(emb),
                )
        except Exception as exc:
            logger.warning("[diarize] grouped embedding failed for %s: %s", local_id, exc)
        finally:
            try:
                os.unlink(concat_path)
            except Exception:
                pass

    total_filled = sum(1 for seg in segments if seg.get("spk_embedding"))
    logger.info(
        "[diarize] grouped backfill: %d groups filled, %d/%d segments have embeddings",
        filled_groups, total_filled, len(segments),
    )


_PER_SEG_MIN_DURATION_MS = int(os.getenv("DIARIZE_PER_SEG_MIN_MS", "1000"))
_AHC_SIMILARITY_THRESHOLD = float(os.getenv("DIARIZE_CLUSTER_THRESHOLD", "0.55"))


def _extract_per_segment_embeddings(wav_path: str, segments: list[dict], min_duration_ms: int = _PER_SEG_MIN_DURATION_MS):
    """Extract one ERes2NetV2 embedding per segment independently.

    Unlike ``_backfill_grouped_embeddings`` which groups by cam++ label and
    produces mixed-speaker embeddings when cam++ is wrong, this function
    ensures each embedding represents exactly one utterance.
    """
    try:
        spk_model, _ = _get_speaker_embedding_model()
    except RuntimeError as exc:
        logger.warning("[diarize] cannot load speaker model for per-segment extraction: %s", exc)
        return

    filled = 0
    for seg in segments:
        if seg.get("spk_embedding"):
            continue
        duration = seg["end_ms"] - seg["start_ms"]
        if duration < min_duration_ms:
            continue
        concat_path = _concat_wav_ranges(wav_path, [(seg["start_ms"], seg["end_ms"])])
        if not concat_path:
            continue
        try:
            emb = _extract_embedding_with_model(spk_model, concat_path)
            if emb:
                seg["spk_embedding"] = emb
                filled += 1
        except Exception as exc:
            logger.warning("[diarize] per-segment embedding failed [%d-%d]: %s",
                           seg["start_ms"], seg["end_ms"], exc)
        finally:
            try:
                os.unlink(concat_path)
            except Exception:
                pass

    logger.info("[diarize] per-segment extraction: %d/%d segments have embeddings",
                filled, len(segments))


def _cluster_and_relabel(segments: list[dict], threshold: float = _AHC_SIMILARITY_THRESHOLD):
    """Re-assign speaker labels via average-linkage AHC on ERes2NetV2 embeddings.

    Completely replaces cam++ local labels with new globally consistent labels
    derived from actual voice similarity.
    """
    embedded_idx = [i for i, s in enumerate(segments) if s.get("spk_embedding")]

    if len(embedded_idx) <= 1:
        for seg in segments:
            seg["speaker_id"] = "spk_0"
            seg["speaker"] = _speaker_label(0)
        return

    embs = [segments[i]["spk_embedding"] for i in embedded_idx]
    n = len(embs)

    sim = [[0.0] * n for _ in range(n)]
    for i in range(n):
        sim[i][i] = 1.0
        for j in range(i + 1, n):
            s = _cosine_sim(embs[i], embs[j])
            sim[i][j] = s
            sim[j][i] = s

    labels = list(range(n))

    while True:
        unique = sorted(set(labels))
        if len(unique) <= 1:
            break
        best_avg, merge_a, merge_b = -1.0, -1, -1
        for ci in range(len(unique)):
            for cj in range(ci + 1, len(unique)):
                li, lj = unique[ci], unique[cj]
                mi = [k for k in range(n) if labels[k] == li]
                mj = [k for k in range(n) if labels[k] == lj]
                avg = sum(sim[a][b] for a in mi for b in mj) / (len(mi) * len(mj))
                if avg > best_avg:
                    best_avg = avg
                    merge_a, merge_b = li, lj
        if best_avg < threshold:
            break
        labels = [merge_a if l == merge_b else l for l in labels]

    remap = {old: new for new, old in enumerate(sorted(set(labels)))}
    final = [remap[l] for l in labels]

    for pos, seg_i in enumerate(embedded_idx):
        c = final[pos]
        segments[seg_i]["speaker_id"] = f"spk_{c}"
        segments[seg_i]["speaker"] = _speaker_label(c)

    embedded_set = set(embedded_idx)
    for i, seg in enumerate(segments):
        if i in embedded_set:
            continue
        mid = (seg["start_ms"] + seg["end_ms"]) / 2
        nearest = min(embedded_idx,
                      key=lambda j: abs((segments[j]["start_ms"] + segments[j]["end_ms"]) / 2 - mid))
        seg["speaker_id"] = segments[nearest]["speaker_id"]
        seg["speaker"] = segments[nearest]["speaker"]

    n_speakers = len(set(final))
    logger.info("[diarize] AHC clustering: %d embedded segments → %d speakers (threshold=%.2f)",
                n, n_speakers, threshold)


@app.route("/diarize", methods=["POST"])
def diarize():
    """实时说话人分离：对一段音频返回 speaker 区间。

    Pipeline:
    1. FunASR model.generate() → ASR + VAD + cam++ 局部分句 (with retry)
    2. 丢弃 cam++ 的 speaker label 和 embedding
    3. ERes2NetV2 对每个句子独立提取 192-dim embedding
    4. AHC 聚类（average-linkage）按余弦相似度重新分配全局一致的说话人标签
    """
    payload = flask_request.get_json(silent=True) or {}
    audio_b64 = payload.get("audio_base64") or ""
    window_duration_ms = int(payload.get("window_duration_ms") or 30000)
    if window_duration_ms <= 0:
        window_duration_ms = 30000

    if not audio_b64:
        return jsonify({"error": "audio_base64 required", "segments": []}), 400

    try:
        model = _get_model()
    except RuntimeError as e:
        return jsonify({"error": str(e), "segments": []}), 503

    input_path = None
    try:
        input_path = _b64_to_pcm_wav_path(audio_b64)

        # ── Step 1: FunASR ASR + VAD + cam++ with retry ──
        # batch_size_s MUST be > 0: value 0 causes an AssertionError inside
        # funasr/models/campplus/utils.py:postprocess because all_segments
        # and labels go out of sync when every VAD segment is crammed into a
        # single inference batch.  Use the same configurable value as the
        # /asr/offline endpoint (default 300 s ≫ any realtime window).
        batch_size_s = int(os.getenv("FUNASR_BATCH_SIZE_S") or "300")
        batch_size_s = max(2, min(batch_size_s, 600))
        result = None
        last_err = None
        for attempt in range(2):
            try:
                result = model.generate(input=input_path, batch_size_s=batch_size_s)
                break
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "[diarize] model.generate() attempt %d/2 failed: %s",
                    attempt + 1, exc, exc_info=(attempt == 1),
                )

        if result is None:
            logger.error("[diarize] model.generate() failed after 2 attempts: %s", last_err)
            return jsonify({"error": f"model.generate failed: {last_err}", "segments": []}), 500

        # ── Parse FunASR result into segments ──
        segments: list[dict] = []
        if isinstance(result, list):
            for r in result:
                if isinstance(r, dict):
                    si = r.get("sentence_info")
                    if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                        raw_emb_count = sum(1 for s in si if s.get("spk_embedding") is not None)
                        raw_emb_shape = ""
                        for s in si:
                            emb_val = s.get("spk_embedding")
                            if emb_val is not None:
                                raw_emb_shape = f"type={type(emb_val).__name__}"
                                if hasattr(emb_val, "shape"):
                                    raw_emb_shape += f" shape={emb_val.shape}"
                                elif isinstance(emb_val, (list, tuple)):
                                    raw_emb_shape += f" len={len(emb_val)}"
                                break
                        logger.info(
                            "[diarize] sentence_info: %d items, %d have raw spk_embedding (%s)",
                            len(si), raw_emb_count, raw_emb_shape,
                        )
                        for s in si:
                            segments.append(_normalize_segment(s, len(segments)))
                    else:
                        segs = r.get("segments") or r.get("sentence_list") or r.get("result") or [r]
                        for i, s in enumerate(segs):
                            segments.append(_normalize_segment(s, len(segments)))
        elif isinstance(result, dict):
            si = result.get("sentence_info")
            if si and isinstance(si, list) and len(si) > 0 and isinstance(si[0], dict) and "spk" in si[0]:
                for s in si:
                    segments.append(_normalize_segment(s, len(segments)))
            else:
                segs = (
                    result.get("segments")
                    or result.get("sentence_list")
                    or result.get("result")
                    or [result]
                )
                for i, s in enumerate(segs):
                    segments.append(_normalize_segment(s, i))

        # ── Step 2: Discard ALL cam++ speaker assignments and embeddings ──
        cam_embedded = sum(1 for seg in segments if seg.get("spk_embedding"))
        for seg in segments:
            seg.pop("spk_embedding", None)
        logger.info(
            "[diarize] discarded %d cam++ embeddings from %d segments",
            cam_embedded, len(segments),
        )

        # ── Step 3 & 4: Per-segment ERes2NetV2 embeddings + AHC clustering ──
        if segments:
            _extract_per_segment_embeddings(input_path, segments)
            _cluster_and_relabel(segments)

        final_embedded = sum(1 for seg in segments if seg.get("spk_embedding"))
        n_speakers = len(set(seg.get("speaker_id", "") for seg in segments)) if segments else 0
        logger.info(
            "[diarize] final: %d/%d segments have embeddings, %d speakers detected",
            final_embedded, len(segments), n_speakers,
        )

        return jsonify({"segments": segments, "provider": "local", "is_mock": False})
    except Exception as e:
        logger.exception("[diarize] unhandled exception: %s", e)
        return jsonify({"error": str(e), "segments": []}), 500
    finally:
        if input_path and os.path.isfile(input_path):
            try:
                os.unlink(input_path)
            except Exception:
                pass


@app.route("/speaker/embedding", methods=["POST"])
def speaker_embedding():
    """Extract a non-empty speaker embedding from a dedicated speaker model."""
    payload = flask_request.get_json(silent=True) or {}
    audio_b64 = payload.get("audio_base64") or ""
    if not audio_b64:
        return jsonify({"error": "audio_base64 required"}), 400

    try:
        model, info = _get_speaker_embedding_model()
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 503

    input_path = None
    try:
        input_path = _b64_to_pcm_wav_path(audio_b64)
        embedding = _extract_embedding_with_model(model, input_path)
        if not embedding:
            logger.warning("[speaker/embedding] model returned empty embedding")
            return jsonify({"error": "speaker embedding model returned empty embedding"}), 503
        logger.info("[speaker/embedding] extracted embedding dim=%d", len(embedding))
        return jsonify({"embedding": embedding, "count": 1, "backend": info})
    except Exception as e:
        logger.exception("[ERes2NetV2] /speaker/embedding 处理异常: %s", e)
        return jsonify({"error": str(e)}), 503
    finally:
        if input_path and os.path.isfile(input_path):
            try:
                os.unlink(input_path)
            except Exception:
                pass


@app.route("/punctuate", methods=["POST"])
def punctuate():
    """对裸文本运行 ct-punc 模型，恢复中文句末标点。

    设计目的：让实时 ASR 链路在写库前也能拿到带标点的文本，
    与离线/refine 共享同一份 punc 能力，从而不依赖 refine 作为
    唯一的"标点兜底"。

    Request JSON
    ------------
    ``{"text": "<原始 ASR 文本>"}``

    Response JSON
    -------------
    成功 ``{"text": "<带标点>", "applied": true}``；
    若文本已包含句末标点、或太短不值得调用、或推理失败，
    返回 ``{"text": "<原文>", "applied": false, "reason": "..."}``，
    上游可直接用 ``text`` 字段无差别覆盖。
    """
    payload = flask_request.get_json(silent=True) or {}
    raw_text = str(payload.get("text") or "").strip()
    if not raw_text:
        return jsonify({"text": "", "applied": False, "reason": "empty"})

    if _has_punctuation(raw_text):
        return jsonify({"text": raw_text, "applied": False, "reason": "already_has_punct"})

    if len(raw_text) < 4:
        return jsonify({"text": raw_text, "applied": False, "reason": "too_short"})

    try:
        model = _get_model()
    except Exception as e:
        logger.exception("[punctuate] 模型未就绪: %s", e)
        return jsonify({"text": raw_text, "applied": False, "reason": "model_unavailable"}), 503

    punctuated = _run_punc_on_text(model, raw_text)
    if not punctuated:
        return jsonify({"text": raw_text, "applied": False, "reason": "punc_failed"})

    cleaned = _remove_cjk_spaces(punctuated)
    return jsonify({"text": cleaned or raw_text, "applied": bool(cleaned)})


@app.route("/health", methods=["GET"])
def health():
    try:
        _get_model()
    except Exception as e:
        return jsonify({"status": "error", "detail": str(e)}), 503

    speaker_embedding = _speaker_embedding_health()
    streaming_status = (_streaming_model_health() if _env_flag("REALTIME_TRANSCRIPTION_ALLOWED", default=True)
                        else {"status": "disabled"})
    overall_ok = (
        speaker_embedding.get("status") == "ok"
        and streaming_status.get("status") in ("ok", "disabled")
    )
    payload = {
        "status": "ok" if overall_ok else "error",
        "model": os.getenv("FUNASR_MODEL_ID") or "paraformer-vad-punc",
        "speakerEmbedding": speaker_embedding,
        "streaming": streaming_status,
    }
    return jsonify(payload), (200 if overall_ok else 503)


# ── 实时流式 ASR (paraformer-zh-streaming) ───────────────────────────────────


def _streaming_model_health() -> dict:
    try:
        _get_streaming_model()
        return {
            "status": "ok",
            "modelId": _resolve_streaming_model_id(os.getenv("FUNASR_STREAMING_MODEL_ID")),
        }
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


def _parse_chunk_size(raw: Any, default: list[int]) -> list[int]:
    """支持 ``"0,10,5"`` 或 ``[0, 10, 5]`` 两种写法。"""
    if raw is None:
        return list(default)
    if isinstance(raw, (list, tuple)) and len(raw) == 3:
        try:
            return [int(v) for v in raw]
        except (TypeError, ValueError):
            return list(default)
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        if len(parts) == 3:
            try:
                return [int(v) for v in parts]
            except (TypeError, ValueError):
                return list(default)
    return list(default)


def _streaming_default_chunk_size() -> list[int]:
    return _parse_chunk_size(os.getenv("FUNASR_STREAMING_CHUNK_SIZE"), [0, 10, 5])


def _streaming_default_encoder_look_back() -> int:
    try:
        return int(os.getenv("FUNASR_STREAMING_ENCODER_LOOK_BACK") or "4")
    except (TypeError, ValueError):
        return 4


def _streaming_default_decoder_look_back() -> int:
    try:
        return int(os.getenv("FUNASR_STREAMING_DECODER_LOOK_BACK") or "1")
    except (TypeError, ValueError):
        return 1


def _pcm_chunk_stride_bytes(chunk_size: list[int], sample_rate: int = 16000) -> int:
    """``chunk_size[1]`` 个 60ms 帧的 PCM s16le 字节数。

    paraformer-zh-streaming 的 ``chunk_size[1]`` 单位是 60ms（即一帧 60ms），
    所以 PCM stride = ``chunk_size[1] * 60ms * sample_rate * 2 bytes``。
    例如 ``[0, 10, 5]`` 在 16k 采样下 = 10 * 60 * 16000 / 1000 * 2 = 19200 bytes。
    """
    frames_per_chunk = max(1, int(chunk_size[1]))
    return frames_per_chunk * 60 * sample_rate // 1000 * 2


def _pcm_to_speech_array(pcm_bytes: bytes):
    """PCM s16le bytes → numpy float32 数组 (paraformer-streaming 输入格式)。"""
    import numpy as np
    if not pcm_bytes:
        return np.zeros(0, dtype=np.float32)
    arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    return arr


def _run_streaming_inference(
    model,
    speech_chunk,
    cache: dict,
    *,
    is_final: bool,
    chunk_size: list[int],
    encoder_chunk_look_back: int,
    decoder_chunk_look_back: int,
    hotword: str = "",
) -> tuple[str, bool]:
    """对单个 chunk 跑一次推理；返回 ``(text, ok)``。

    paraformer-zh-streaming 的 ``model.generate`` 返回 ``[{"key": ..., "text": "..."}]``，
    其中 ``text`` 是**仅本 chunk 内的增量**——不含历史 chunk，所以调用方直接拼接即可。

    ``ok=False`` 表示推理抛异常（CUDA OOM / 模型未就绪 / 内部 corruption）；
    旧实现仅 return ""，会让客户端正常收到 flush_ack 但永远拿不到文本，
    用户感知是"屏幕一直没字且没错误提示"。新实现把异常状态上抛，由
    ``ws_asr_streaming`` 主动给客户端发 ``error`` 信令并断开。
    """
    try:
        generate_kwargs: dict[str, Any] = {
            "input": speech_chunk,
            "cache": cache,
            "is_final": is_final,
            "chunk_size": chunk_size,
            "encoder_chunk_look_back": encoder_chunk_look_back,
            "decoder_chunk_look_back": decoder_chunk_look_back,
        }
        if hotword:
            generate_kwargs["hotword"] = hotword
        res = _generate_with_hotwords(model, **generate_kwargs)
    except Exception as exc:
        logger.warning("[FunASR-streaming] generate 失败: %s", exc)
        return "", False
    if not res:
        return "", True
    item = res[0] if isinstance(res, list) else res
    if not isinstance(item, dict):
        return "", True
    text = str(item.get("text") or "").strip()
    return _remove_cjk_spaces(text), True


@sock.route("/ws/asr/streaming")
def ws_asr_streaming(ws):  # noqa: C901 – 实时握手 + 推理循环本身较长
    """实时流式 ASR WebSocket。

    协议
    ----
    Client → Server (JSON 文本帧):
      ``{"type": "start",
         "session_id": "<可选, 默认随机>",
         "sample_rate": 16000,
         "chunk_size": [0, 10, 5],         # 可选, 默认走环境变量
         "encoder_chunk_look_back": 4,     # 可选
         "decoder_chunk_look_back": 1,     # 可选
         "hotwords": [{"word": "打眼", "weight": 90}]}``   # 可选

    Client → Server (二进制帧):
      原始 PCM s16le 单声道音频字节流；服务端按 ``chunk_size`` 在内部切片推理。

    Client → Server (JSON 文本帧):
      ``{"type": "flush", "batch_id": <int>}``  本批 PCM 已发完，强制吐出尾部
                                                文本；不关闭连接，下一批继续。
      ``{"type": "reset_cache"}``               清空 cache + PCM buffer（长静默后调用）
      ``{"type": "end"}``                       会议结束，吐最后残余 + 关闭

    Server → Client:
      ``{"type": "ready",     "sessionId": "..."}``
      ``{"type": "partial",   "text": "...", "audioMs": 1234}``
      ``{"type": "flush_ack", "batchId": N, "audioMs": 1234}``
                              本批所有 PCM 已 is_final=True 推过模型，
                              对应的 partial 已全部发出，客户端可安全 drain buffer。
      ``{"type": "reset_ack"}``  cache 已重置
      ``{"type": "final",     "text": "...", "audioMs": 1234}``  end 之后最后残余
      ``{"type": "error",     "message": "..."}``
      ``{"type": "closed"}``

    设计原则
    --------
    - 每个连接独占一份 ``cache`` dict，断开自动释放。
    - 每个连接独立持有 PCM 缓冲区，未满 ``chunk_stride`` 的尾部留待下次 chunk 拼接。
    - 推理直接在当前 WS 线程内进行（顺序执行，cache 天然线程安全），
      不引入额外线程池避免 cache 竞争。
    - **flush 协议**（2026-05-13 修复"右前瞻文本被吞"问题）：
      客户端每批 PCM 发完后必须发 ``flush``，服务端把残余 + cache 内被
      ``is_final=False`` 压住的右前瞻文本通过 ``is_final=True`` 推出来，
      然后**重置 cache**让下一批从干净状态开始（FunASR 官方建议 is_final=True
      之后不再复用 cache）。客户端等到匹配 ``batch_id`` 的 ``flush_ack`` 才
      认为本批 drain 完成，再把 buffer 翻译成 complete 段——彻底消除时间
      启发式带来的批次错位。
    - 任何异常都 catch + 回 error；连接关闭时即使没有 final 也照常清理。
    """
    if not _env_flag("REALTIME_TRANSCRIPTION_ALLOWED", default=True):
        ws.send(json.dumps({"type": "error", "message": "实时转写已停用"}))
        return
    session_id = str(uuid.uuid4())
    cache: dict = {}
    chunk_size = _streaming_default_chunk_size()
    encoder_look_back = _streaming_default_encoder_look_back()
    decoder_look_back = _streaming_default_decoder_look_back()
    hotword_entries = _configured_hotword_entries()
    sample_rate = 16000
    pcm_buffer = bytearray()
    started = False
    total_pcm_bytes = 0

    def _send(payload: dict) -> bool:
        try:
            ws.send(json.dumps(payload, ensure_ascii=False))
            return True
        except Exception:
            return False

    try:
        model = _get_streaming_model()
    except Exception as exc:
        logger.exception("[FunASR-streaming] 模型未就绪: %s", exc)
        _send({"type": "error", "message": f"streaming model unavailable: {exc}"})
        return

    while True:
        try:
            message = ws.receive()
        except Exception as exc:
            logger.info("[FunASR-streaming] receive 异常: %s session=%s", exc, session_id)
            break
        if message is None:
            break

        if isinstance(message, (bytes, bytearray, memoryview)):
            if not started:
                _send({"type": "error", "message": "未发送 start 信令，拒绝音频帧"})
                continue
            if not isinstance(message, bytes):
                message = bytes(message)
            pcm_buffer.extend(message)
            total_pcm_bytes += len(message)
            stride = _pcm_chunk_stride_bytes(chunk_size, sample_rate)
            inference_failed = False
            while len(pcm_buffer) >= stride:
                slice_bytes = bytes(pcm_buffer[:stride])
                del pcm_buffer[:stride]
                speech_chunk = _pcm_to_speech_array(slice_bytes)
                if speech_chunk.size == 0:
                    continue
                text, ok = _run_streaming_inference(
                    model, speech_chunk, cache,
                    is_final=False,
                    chunk_size=chunk_size,
                    encoder_chunk_look_back=encoder_look_back,
                    decoder_chunk_look_back=decoder_look_back,
                    hotword=_funasr_hotword_arg_from_entries(hotword_entries),
                )
                if not ok:
                    # 模型推理异常：通知客户端并断开，避免静默吞文本。
                    inference_failed = True
                    _send({
                        "type": "error",
                        "code": "inference_failed",
                        "message": "streaming inference failed",
                        "sessionId": session_id,
                    })
                    break
                if text:
                    audio_ms = total_pcm_bytes // (sample_rate * 2 // 1000)
                    if not _send({"type": "partial", "text": text, "audioMs": audio_ms, "sessionId": session_id}):
                        return
            if inference_failed:
                break
            continue

        # 文本帧 = JSON 信令
        try:
            payload = json.loads(message) if isinstance(message, str) else json.loads(message.decode())
        except Exception:
            _send({"type": "error", "message": "无效 JSON"})
            continue
        ev = (payload or {}).get("type")
        if ev == "start":
            session_id = str(payload.get("session_id") or session_id)
            try:
                sample_rate = int(payload.get("sample_rate") or 16000) or 16000
            except (TypeError, ValueError):
                sample_rate = 16000
            chunk_size = _parse_chunk_size(payload.get("chunk_size"), chunk_size)
            hotword_entries = _configured_hotword_entries(payload.get("hotwords") or payload.get("hotword"))
            try:
                encoder_look_back = int(payload.get("encoder_chunk_look_back") or encoder_look_back)
            except (TypeError, ValueError):
                pass
            try:
                decoder_look_back = int(payload.get("decoder_chunk_look_back") or decoder_look_back)
            except (TypeError, ValueError):
                pass
            cache = {}
            pcm_buffer.clear()
            total_pcm_bytes = 0
            started = True
            logger.info(
                "[FunASR-streaming] session=%s started chunk_size=%s sr=%d enc_lb=%d dec_lb=%d hotwords=%s",
                session_id, chunk_size, sample_rate, encoder_look_back, decoder_look_back, hotword_entries,
            )
            _send({
                "type": "ready",
                "sessionId": session_id,
                "chunkSize": chunk_size,
                "sampleRate": sample_rate,
                "hotwords": [
                    {"word": entry.word, "weight": entry.weight}
                    for entry in hotword_entries
                ],
            })
        elif ev == "flush":
            # 客户端通知本批 PCM 已发完，强制 fire 残余 + 右前瞻被压住的文本。
            # paraformer-zh-streaming 的 chunk_size[2] 个 look-ahead 帧会让
            # is_final=False 的最后一段输出永远滞留在 cache 里，必须用
            # is_final=True 显式 flush 才能拿到。flush 后**重置 cache**，
            # 下一批从干净状态开始（is_final=True 之后官方不建议复用 cache）。
            if not started:
                _send({"type": "error", "message": "未发送 start 信令，flush 无效"})
                continue
            try:
                batch_id = int(payload.get("batch_id") or 0)
            except (TypeError, ValueError):
                batch_id = 0
            if pcm_buffer:
                speech_chunk = _pcm_to_speech_array(bytes(pcm_buffer))
                pcm_buffer.clear()
            else:
                import numpy as np
                speech_chunk = np.zeros(0, dtype=np.float32)
            tail_text, ok = _run_streaming_inference(
                model, speech_chunk, cache,
                is_final=True,
                chunk_size=chunk_size,
                encoder_chunk_look_back=encoder_look_back,
                decoder_chunk_look_back=decoder_look_back,
                hotword=_funasr_hotword_arg_from_entries(hotword_entries),
            )
            audio_ms = total_pcm_bytes // (sample_rate * 2 // 1000)
            if not ok:
                # flush 阶段推理失败：依然回 flush_ack 让客户端解除阻塞，
                # 同时附带 error 让上层能感知。
                _send({
                    "type": "error",
                    "code": "inference_failed",
                    "message": "streaming inference failed during flush",
                    "sessionId": session_id,
                })
                _send({"type": "flush_ack", "batchId": batch_id, "audioMs": audio_ms, "sessionId": session_id})
                break
            if tail_text:
                _send({"type": "partial", "text": tail_text, "audioMs": audio_ms, "sessionId": session_id})
            # 重置 cache，下一批从干净状态开始
            cache = {}
            _send({"type": "flush_ack", "batchId": batch_id, "audioMs": audio_ms, "sessionId": session_id})
        elif ev == "reset_cache":
            # 长静默后客户端主动调用：避免上一句的 attention 状态污染下一句识别。
            cache = {}
            pcm_buffer.clear()
            _send({"type": "reset_ack", "sessionId": session_id})
        elif ev == "end":
            if not started:
                _send({"type": "closed", "sessionId": session_id})
                break
            # 把残余不足 stride 的尾部 PCM 强制送一次 is_final=True，
            # 让 cache 内未被 fire 的注意力片段也输出文本。
            if pcm_buffer:
                speech_chunk = _pcm_to_speech_array(bytes(pcm_buffer))
                pcm_buffer.clear()
            else:
                # 仍需调用一次 is_final=True，让 streaming 模型 flush 内部状态
                import numpy as np
                speech_chunk = np.zeros(0, dtype=np.float32)
            final_text, _ok = _run_streaming_inference(
                model, speech_chunk, cache,
                is_final=True,
                chunk_size=chunk_size,
                encoder_chunk_look_back=encoder_look_back,
                decoder_chunk_look_back=decoder_look_back,
                hotword=_funasr_hotword_arg_from_entries(hotword_entries),
            )
            audio_ms = total_pcm_bytes // (sample_rate * 2 // 1000)
            if final_text:
                _send({"type": "final", "text": final_text, "audioMs": audio_ms, "sessionId": session_id})
            _send({"type": "closed", "sessionId": session_id})
            break
        elif ev == "ping":
            _send({"type": "pong", "sessionId": session_id})
        else:
            _send({"type": "error", "message": f"unknown event: {ev}"})

    # 连接结束清理
    cache.clear()
    pcm_buffer.clear()
    logger.info("[FunASR-streaming] session=%s closed total_pcm=%d bytes", session_id, total_pcm_bytes)


if __name__ == "__main__":
    port = int(os.getenv("FUNASR_PORT", "10095"))
    host = os.getenv("FUNASR_HOST", "0.0.0.0")
    app.run(host=host, port=port, debug=False, use_reloader=False)
