#!/usr/bin/env python3
"""FunASR 性能验证：静态 HTML + 转写 API（同端口，避免 CORS）。"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

try:
    from fastapi import FastAPI, File, Form, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse, JSONResponse
    import uvicorn
except ImportError as exc:
    raise SystemExit(
        "缺少依赖，请执行: server/venv/bin/pip install fastapi uvicorn python-multipart"
    ) from exc

HERE = Path(__file__).resolve().parent
DEVICE = (os.getenv("FUNASR_DEMO_DEVICE") or "cuda:0").strip()
MODEL_ID = (os.getenv("FUNASR_DEMO_MODEL") or "iic/SenseVoiceSmall").strip()
PORT = int(os.getenv("FUNASR_DEMO_PORT") or "8898")

_MODEL = None


def _get_model():
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    from funasr import AutoModel

    devices = [DEVICE] if DEVICE == "cpu" else [DEVICE, "cpu"]
    last_err: Exception | None = None
    for dev in devices:
        try:
            _MODEL = AutoModel(
                model=MODEL_ID,
                vad_model="fsmn-vad",
                spk_model="cam++",
                device=dev,
                disable_update=True,
            )
            print(f"[demo] 模型就绪 model={MODEL_ID} device={dev}")
            return _MODEL
        except Exception as exc:
            last_err = exc
            print(f"[demo] 加载失败 device={dev}: {exc}")
    raise RuntimeError(f"模型加载失败: {last_err}")


def _audio_duration_sec(raw: bytes, filename: str) -> float:
    import io
    import wave

    name = (filename or "").lower()
    if name.endswith(".wav"):
        try:
            with wave.open(io.BytesIO(raw), "rb") as wf:
                return wf.getnframes() / float(wf.getframerate())
        except Exception:
            pass
    try:
        import soundfile as sf
        import numpy as np

        data, sr = sf.read(io.BytesIO(raw), dtype="float32")
        if isinstance(data, np.ndarray) and sr:
            return len(data) / float(sr)
    except Exception:
        pass
    return 0.0


def _clean_sensevoice_text(text: str) -> str:
    import re

    cleaned = re.sub(r"<\|[^|]+\|>", "", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_text(result) -> str:
    if isinstance(result, list) and result:
        item = result[0]
        if isinstance(item, dict):
            text = _clean_sensevoice_text(str(item.get("text") or ""))
            if text:
                return text
            parts = []
            for seg in item.get("sentence_info") or []:
                if isinstance(seg, dict) and seg.get("text"):
                    parts.append(_clean_sensevoice_text(str(seg["text"])))
            if parts:
                return "".join(parts)
    if isinstance(result, dict):
        return _clean_sensevoice_text(str(result.get("text") or ""))
    return _clean_sensevoice_text(str(result or ""))


app = FastAPI(title="FunASR Perf Demo", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _warmup():
    _get_model()


@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


@app.get("/health")
def health():
    try:
        _get_model()
        return {"status": "ok", "model": MODEL_ID, "device": DEVICE}
    except Exception as exc:
        return JSONResponse({"status": "error", "detail": str(exc)}, status_code=503)


@app.post("/api/transcribe")
async def transcribe(
    file: UploadFile = File(...),
    language: str = Form("auto"),
):
    raw = await file.read()
    if not raw:
        return JSONResponse({"error": "空文件"}, status_code=400)

    duration_sec = _audio_duration_sec(raw, file.filename or "")
    tmp_path = HERE / f"_upload_{int(time.time() * 1000)}.bin"
    try:
        tmp_path.write_bytes(raw)
        model = _get_model()
        t0 = time.perf_counter()
        result = model.generate(input=str(tmp_path), language=language)
        elapsed = time.perf_counter() - t0
        text = _extract_text(result)
        rtf = (elapsed / duration_sec) if duration_sec > 0 else None
        speed_x = (duration_sec / elapsed) if elapsed > 0 and duration_sec > 0 else None
        return {
            "text": text,
            "model": MODEL_ID,
            "device": DEVICE,
            "audioDurationSec": round(duration_sec, 3),
            "processSec": round(elapsed, 3),
            "rtf": round(rtf, 4) if rtf is not None else None,
            "speedX": round(speed_x, 1) if speed_x is not None else None,
        }
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        if tmp_path.is_file():
            tmp_path.unlink(missing_ok=True)


def main():
    print(f"FunASR 性能演示 → http://127.0.0.1:{PORT}/")
    print(f"  模型: {MODEL_ID}")
    print(f"  设备: {DEVICE}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")


if __name__ == "__main__":
    main()
