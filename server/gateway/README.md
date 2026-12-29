# Local Model Gateway

This gateway exposes unified endpoints for the main backend:

- `POST /asr/realtime`
- `POST /asr/offline`
- `POST /summary`

生产环境仅支持真实模型调用，无 mock 回退。模式：

- `GATEWAY_MODE=local`：转发到本地 ASR/LLM 服务

## Quick start

1. Set env vars in `server/.env`
2. Run:

```bash
cd server
python3 gateway/run.py
```

3. Configure main backend `.env`:

```env
REALTIME_ASR_PROVIDER=http
OFFLINE_ASR_PROVIDER=http
SUMMARY_PROVIDER=http
REALTIME_SPEAKER_PROVIDER=http

REALTIME_ASR_ENDPOINT=http://127.0.0.1:8787/asr/realtime
OFFLINE_ASR_ENDPOINT=http://127.0.0.1:8787/asr/offline
SUMMARY_HTTP_ENDPOINT=http://127.0.0.1:8787/summary
REALTIME_DIARIZATION_ENDPOINT=http://127.0.0.1:10095/diarize
OFFLINE_ASR_MAX_INLINE_MB=20
OFFLINE_ASR_FORCE_BASE64=0
SUMMARY_HTTP_CHUNK_CHARS=1800
```

## Local model mode

```env
GATEWAY_MODE=local
LOCAL_MODEL_TIMEOUT_SEC=30

# Optional bearer token for local model service
LOCAL_MODEL_TOKEN=

# Local model service endpoints
LOCAL_REALTIME_ASR_ENDPOINT=http://127.0.0.1:8000/asr/realtime
LOCAL_OFFLINE_ASR_ENDPOINT=http://127.0.0.1:10095/asr/offline
LOCAL_SUMMARY_ENDPOINT=http://127.0.0.1:8001/summary
```

若本地端点未配置或调用失败，网关将返回 503，需确保模型服务已正确配置并启动。

