"""FunASR streaming ASR 客户端。

替代旧 Qwen3-ASR 流式实现（``services/realtime_asr.streaming_asr_worker``），
作为 2026-05-13 实时链路重构的核心组件。

Why FunASR streaming
--------------------
- 模型 ``paraformer-zh-streaming`` 基于 CIF（Continuous Integrate-and-Fire）架构，
  按音频帧计数对齐输出，**物理上不会出现"复读"**——这是替换 Qwen3-ASR
  的根本动机（详见 ``docs/ARCHITECTURE.md`` §6 的设计分析）。
- 跨 chunk 通过 ``cache`` dict 维持上下文，免去旧实现"全量重转 webm + 边界裁剪"
  的所有补丁逻辑。

会话模型
--------
``FunASRStreamingSession`` 持有一条到 FunASR 服务端 ``/ws/asr/streaming`` 的
**长连接**：

- :meth:`start`             建立 WS 连接，发送 start 信令
- :meth:`submit_segment`    把"截至当前的 webm 累积"全量解码 → 切出新增 PCM →
                            推送上游；发完用 ``flush{batch_id}`` 信令强制 fire
                            cache 内的右前瞻文本，**等到匹配 batch_id 的 flush_ack**
                            才把当前 buffer 文本作为 ``complete`` 投递（保留
                            realtime_ws 主循环既有的 partial/complete 协议）。
- :meth:`maybe_reset_cache` 长静默检测：若距上次 submit 超过阈值秒数，主动发
                            ``reset_cache`` 清空模型 attention，避免上一句污染
                            下一句的识别。
- :meth:`flush_final`       上游 ``end`` 信令 + 把残余 buffer 输出为最后 complete
- :meth:`close`             关闭 WS 连接

线程模型
--------
- 调用方（realtime_ws）在 ASR executor 线程中调用 :meth:`submit_segment`
- 内部启动一条 receiver 线程，从上游 WS 持续 ``recv()`` 累加文本到 buffer，
  并 set 对应 batch_id 的 ``Event`` 通知主提交线程
- 一份 ``threading.Lock`` 保护 buffer / pending_acks / 状态变量
- 任何上游异常都被 catch 并写日志；调用方应当捕获 :class:`RuntimeError` 并按
  与旧实现一致的方式发送 complete=空文本，触发后续 enrich 跳过本批

关键修复（2026-05-13 Round 1）
-------------------------------
**旧版本的致命问题**：
1. ``_wait_drain_idle`` 基于"上游一段时间没新消息就认为 drain 完"的时间启发式，
   在批次间 gap 可能 > idle_threshold 时会**立即 return**（``last_message_at``
   是会议级状态，不会因新批次开始而重置），导致本批的 partial 文本还没到达
   就被错位归到下一批。
2. paraformer-zh-streaming 的右前瞻 ``chunk_size[2]`` 帧会让 ``is_final=False``
   的最后一段输出永远滞留 cache，旧版本只在会议 ``end`` 才 flush，
   **每批稳定丢失 300-600ms 文本**。

**新版本**：发完 PCM 后通过 ``flush`` 信令显式 fire 残余 + 右前瞻文本，
等到服务端回 ``flush_ack`` 才认为本批 drain 完成。基于 ``Event`` 的严格同步
彻底消除时间启发式带来的批次错位。
"""
from __future__ import annotations

import array
import json
import logging
import os
import struct
import threading
import time
from queue import Queue
from typing import Any
from urllib.parse import urlparse

from services.realtime_asr import convert_full_and_trim
from services.asr_hotwords import hotword_words, load_hotword_entries

logger = logging.getLogger(__name__)


_DEFAULT_ENDPOINT = "ws://127.0.0.1:10095/ws/asr/streaming"
# 默认 chunk_size：FunASR paraformer-zh-streaming 推荐值 [0, 10, 5] ≈ 600ms 延迟
_DEFAULT_CHUNK_SIZE: tuple[int, int, int] = (0, 10, 5)
# flush_ack 等待超时：服务端单 chunk 推理 ~50-200ms，10 chunks ≈ 2s，
# is_final=True 末段额外 ~200ms。理论上 5s 足够，但 funasr_server 是**单进程**
# 把流式 ASR / 离线 ASR / 说话人 / 标点 全跑在同一张 GPU 上，会议结束触发
# refine 时 paraformer-large 整段推理 ~10s，期间所有 enrich 请求排队，
# streaming flush 推理被挤压到 15-25s 是常态（参见 m_145 的故障）。
# 默认放宽到 30s 应对最常见的并发压力；超时配合下面的重试机制再多容忍一轮。
_FLUSH_ACK_TIMEOUT_SEC = 30.0
# flush_ack 超时后**主动重发** flush 信令的次数。设为 1 时，首次超时会再多等一轮，
# 累积容忍时间 = (1 + retries) * timeout。彻底失败才会断开 session。
_FLUSH_ACK_RETRY_COUNT = 1
# 长静默触发 reset_cache 的阈值：超过此秒数没新批次提交，认为发言人停顿很久，
# 上一句的 attention 状态不再有助于下一句识别，反而会污染。
_LONG_SILENCE_RESET_SEC = 8.0
# 端到端总超时（发 end 信令后等服务端回 final + closed）
_END_DRAIN_TOTAL_TIMEOUT_SEC = 6.0

# ── 静音门限（VAD gating）─────────────────────────────────────────────
# 流式链路（paraformer-zh-streaming 单链路无 vad/punc/spk）在静音 / 低能量段
# 会"脑补"出重复幻觉短语（"你好你好"、"喂喂喂"、"Wait wait wait"），并因长静默
# 触发说话人重分配。这里在 PCM 送入上游模型前做一道轻量能量门限：
# 若本批新增 PCM 的有效语音时长低于阈值（基本是静音），则**跳过发送**、仅推进
# 进度，不喂给模型 → 从源头消除静音幻觉。对真实含语音的批次完全不改变行为。
_VAD_ENABLED_DEFAULT = True
# 单帧能量低于此 dBFS 视为静音帧（满量程 = 0 dBFS）。
# -35dB 与离线链路 funasr_server._detect_silences 默认一致；实测 Folio 设备底噪
# 偏高（整段 mean ≈ -30dB），-40dB 会把底噪当语音放行导致模型幻听出零碎字母。
_VAD_SILENCE_DBFS_DEFAULT = -35.0
# 本批有效语音时长低于此毫秒数则判定为"静音批次"，跳过发送。
# 单字发音约 200-400ms，200ms 门限可保留正常单字、滤掉更短的底噪毛刺。
_VAD_MIN_VOICED_MS_DEFAULT = 200
# 能量统计的分帧长度（毫秒）。
_VAD_FRAME_MS = 30


def _vad_enabled() -> bool:
    raw = (os.getenv("FUNASR_STREAMING_VAD_ENABLED") or "").strip().lower()
    if raw in {"0", "false", "off", "no"}:
        return False
    if raw in {"1", "true", "on", "yes"}:
        return True
    return _VAD_ENABLED_DEFAULT


def _vad_silence_dbfs() -> float:
    try:
        return float(os.getenv("FUNASR_STREAMING_VAD_SILENCE_DBFS") or _VAD_SILENCE_DBFS_DEFAULT)
    except (TypeError, ValueError):
        return _VAD_SILENCE_DBFS_DEFAULT


def _vad_min_voiced_ms() -> int:
    try:
        return max(0, int(os.getenv("FUNASR_STREAMING_VAD_MIN_VOICED_MS") or _VAD_MIN_VOICED_MS_DEFAULT))
    except (TypeError, ValueError):
        return _VAD_MIN_VOICED_MS_DEFAULT


def _estimate_voiced_ms(
    pcm_bytes: bytes,
    *,
    sample_rate: int = 16000,
    frame_ms: int = _VAD_FRAME_MS,
    silence_dbfs: float = _VAD_SILENCE_DBFS_DEFAULT,
) -> tuple[int, int]:
    """统计 16bit 单声道 PCM 中的有效语音时长。

    按 ``frame_ms`` 分帧计算每帧 RMS，能量高于 ``silence_dbfs`` 的帧计入语音时长。

    Returns
    -------
    tuple[int, int]
        ``(voiced_ms, total_ms)``。输入异常时返回 ``(0, 0)``。
    """
    if not pcm_bytes or sample_rate <= 0:
        return 0, 0
    usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if usable <= 0:
        return 0, 0
    samples = array.array("h")
    samples.frombytes(pcm_bytes[:usable])
    n = len(samples)
    if n == 0:
        return 0, 0
    total_ms = int(n / sample_rate * 1000)
    frame_len = max(1, int(sample_rate * frame_ms / 1000))
    threshold_rms = 32768.0 * (10.0 ** (silence_dbfs / 20.0))
    voiced_ms = 0
    for start in range(0, n, frame_len):
        frame = samples[start : start + frame_len]
        flen = len(frame)
        if flen == 0:
            continue
        ss = 0
        for s in frame:
            ss += s * s
        rms = (ss / flen) ** 0.5
        if rms >= threshold_rms:
            voiced_ms += int(flen / sample_rate * 1000)
    return voiced_ms, total_ms


def _streaming_endpoint() -> str:
    return (
        os.getenv("FUNASR_STREAMING_ENDPOINT")
        or os.getenv("REALTIME_ASR_STREAMING_ENDPOINT")
        or _DEFAULT_ENDPOINT
    ).strip() or _DEFAULT_ENDPOINT


def _chunk_size_from_env() -> tuple[int, int, int]:
    raw = (os.getenv("FUNASR_STREAMING_CHUNK_SIZE") or "").strip()
    if not raw:
        return _DEFAULT_CHUNK_SIZE
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) != 3:
        return _DEFAULT_CHUNK_SIZE
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except (TypeError, ValueError):
        return _DEFAULT_CHUNK_SIZE


def _encoder_look_back() -> int:
    try:
        return int(os.getenv("FUNASR_STREAMING_ENCODER_LOOK_BACK") or "6")
    except (TypeError, ValueError):
        return 4


def _decoder_look_back() -> int:
    try:
        return int(os.getenv("FUNASR_STREAMING_DECODER_LOOK_BACK") or "2")
    except (TypeError, ValueError):
        return 1


def _flush_ack_timeout() -> float:
    try:
        return float(os.getenv("FUNASR_STREAMING_FLUSH_ACK_TIMEOUT_SEC") or _FLUSH_ACK_TIMEOUT_SEC)
    except (TypeError, ValueError):
        return _FLUSH_ACK_TIMEOUT_SEC


def _flush_ack_retry_count() -> int:
    try:
        return max(0, int(os.getenv("FUNASR_STREAMING_FLUSH_ACK_RETRY_COUNT") or _FLUSH_ACK_RETRY_COUNT))
    except (TypeError, ValueError):
        return _FLUSH_ACK_RETRY_COUNT


def _long_silence_reset_sec() -> float:
    try:
        return float(os.getenv("FUNASR_STREAMING_LONG_SILENCE_RESET_SEC") or _LONG_SILENCE_RESET_SEC)
    except (TypeError, ValueError):
        return _LONG_SILENCE_RESET_SEC


def _wav_data_offset(wav_bytes: bytes) -> tuple[int, int]:
    """返回 WAV 文件中 ``data`` 子块的 ``(offset, byte_rate)``，失败返回 ``(0, 0)``。

    与 ``services/realtime_asr._find_wav_data`` 等价；这里独立实现避免循环导入
    （``realtime_asr`` 也会引用 ffmpeg 工具，且未来可能演进为不同模块）。
    """
    if not wav_bytes or len(wav_bytes) < 44:
        return 0, 0
    if wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        return 0, 0
    byte_rate = struct.unpack_from("<I", wav_bytes, 28)[0]
    if byte_rate == 0:
        return 0, 0
    pos = 12
    limit = len(wav_bytes) - 8
    while pos < limit:
        chunk_id = wav_bytes[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", wav_bytes, pos + 4)[0]
        if chunk_id == b"data":
            return pos + 8, byte_rate
        pos += 8 + chunk_size
        if chunk_size & 1:
            pos += 1
    return 0, 0


def _extract_pcm_range(wav_bytes: bytes, start_ms: int, end_ms: int) -> bytes:
    """从 WAV 文件的 ``data`` 区中切出 ``[start_ms, end_ms)`` 的纯 PCM 字节。"""
    if end_ms <= start_ms:
        return b""
    data_offset, byte_rate = _wav_data_offset(wav_bytes)
    if data_offset == 0 or byte_rate == 0:
        return b""
    start_byte = data_offset + int(start_ms / 1000 * byte_rate)
    end_byte = data_offset + int(end_ms / 1000 * byte_rate)
    start_byte -= start_byte % 2  # 16-bit sample 对齐
    end_byte -= end_byte % 2
    return bytes(wav_bytes[start_byte:end_byte])


class FunASRStreamingSession:
    """FunASR streaming WS 客户端会话。

    与上游建立单条长连接，整个会议共享 cache。线程安全：``submit_segment``
    可被多个调用线程串行调用，``token_queue`` 写入由内部 lock 保护。

    Parameters
    ----------
    token_queue
        上游 partial / complete 消息会被翻译成 realtime_ws 主循环熟悉的
        协议写入此队列，元素 schema：
        - ``{"type": "partial", "text": str}``
        - ``{"type": "complete", "text": str, "start_ms": int, "end_ms": int}``
    base_offset_ms
        会议级时钟基准，所有 ``start_ms`` / ``end_ms`` 均相对此基准。
    audio_stream_config
        前端 ``audio_config`` 上报的容器格式，决定 ffmpeg 解码方式。
    """

    def __init__(
        self,
        *,
        token_queue: Queue,
        base_offset_ms: int,
        audio_stream_config: dict[str, Any] | None = None,
        hotwords: list[str] | str | None = None,
    ) -> None:
        self._queue = token_queue
        self._base_offset_ms = int(base_offset_ms or 0)
        self._audio_stream_config = audio_stream_config or {}
        self._endpoint = _streaming_endpoint()
        self._chunk_size = _chunk_size_from_env()
        self._encoder_look_back = _encoder_look_back()
        self._decoder_look_back = _decoder_look_back()
        self._flush_ack_timeout = _flush_ack_timeout()
        self._flush_ack_retry_count = _flush_ack_retry_count()
        self._long_silence_reset_sec = _long_silence_reset_sec()
        self._vad_enabled = _vad_enabled()
        self._vad_silence_dbfs = _vad_silence_dbfs()
        self._vad_min_voiced_ms = _vad_min_voiced_ms()
        self._hotword_entries = load_hotword_entries(extra=hotwords)
        self._hotwords = hotword_words(self._hotword_entries)

        self._ws = None  # simple_websocket.Client | None
        self._lock = threading.RLock()
        self._receiver_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

        self._buffer_text = ""           # 自上次 yield complete 起的累计文本
        self._segment_start_ms = self._base_offset_ms  # 本段 complete 的起点
        self._last_processed_pcm_ms = 0  # 自会议起始 PCM 已推送给上游的截止毫秒
        self._last_submit_at = 0.0       # 上次 submit_segment 完成的 monotonic 时间

        # batch_id → Event 映射，flush 同步用。接收线程匹配到 ack 后 set；
        # 主提交线程发完 flush 后 wait()。
        self._batch_counter = 0
        self._pending_acks: dict[int, threading.Event] = {}
        # reset_cache 同步：发出 reset 后等服务端 reset_ack
        self._reset_event = threading.Event()
        # end 同步：上游回 closed 时 set
        self._closed_event = threading.Event()
        # 上游致命错误（如 inference_failed / 模型崩溃）：接收线程写入，
        # 主循环通过 pop_last_error() 消费一次后展示给前端并把会议标 FAILED。
        self._last_error: dict[str, Any] | None = None

    # ── 生命周期 ─────────────────────────────────────────────────────

    def start(self) -> bool:
        """建立 WS 连接并发送 start 信令；失败时不抛异常，返回 False 由调用方决定。"""
        try:
            from simple_websocket import Client as WsClient
        except ImportError as exc:
            logger.error("[FunASR-streaming-client] simple_websocket 未安装: %s", exc)
            return False
        try:
            url = self._endpoint
            parsed = urlparse(url)
            if parsed.scheme not in {"ws", "wss"}:
                url = "ws://" + url.lstrip("/")
            self._ws = WsClient.connect(url)
        except Exception as exc:
            logger.warning("[FunASR-streaming-client] 连接 %s 失败: %s", self._endpoint, exc)
            self._ws = None
            return False
        try:
            start_payload = {
                "type": "start",
                "sample_rate": 16000,
                "chunk_size": list(self._chunk_size),
                "encoder_chunk_look_back": self._encoder_look_back,
                "decoder_chunk_look_back": self._decoder_look_back,
            }
            if self._hotwords:
                start_payload["hotwords"] = [
                    {"word": entry.word, "weight": entry.weight}
                    for entry in self._hotword_entries
                ]
            self._ws.send(json.dumps(start_payload, ensure_ascii=False))
        except Exception as exc:
            logger.warning("[FunASR-streaming-client] 发送 start 失败: %s", exc)
            self._safe_close()
            return False

        self._receiver_thread = threading.Thread(
            target=self._receiver_loop, name="funasr-streaming-recv", daemon=True,
        )
        self._receiver_thread.start()
        logger.info(
            "[FunASR-streaming-client] connected endpoint=%s chunk_size=%s base_offset=%dms "
            "flush_ack_timeout=%.1fs flush_ack_retry=%d long_silence_reset=%.1fs "
            "vad=%s(silence=%.1fdBFS min_voiced=%dms) hotwords=%s",
            self._endpoint, list(self._chunk_size), self._base_offset_ms,
            self._flush_ack_timeout, self._flush_ack_retry_count, self._long_silence_reset_sec,
            self._vad_enabled, self._vad_silence_dbfs, self._vad_min_voiced_ms,
            self._hotword_entries,
        )
        return True

    def is_alive(self) -> bool:
        return self._ws is not None and not self._stop_event.is_set()

    def update_audio_stream_config(self, config: dict[str, Any]) -> None:
        if config:
            self._audio_stream_config = dict(config)

    def get_last_processed_pcm_ms(self) -> int:
        """返回已推送给上游的 PCM 总毫秒；供 realtime_ws 复用避免二次 ffmpeg 调用。"""
        with self._lock:
            return int(self._last_processed_pcm_ms)

    def pop_last_error(self) -> dict[str, Any] | None:
        """取出并清空上游最近一次致命 error 的 payload；无错时返回 ``None``。

        主循环用于：``not is_alive()`` 时调用一次，把原因（如 inference_failed）
        透传给前端再把会议状态置 FAILED。
        """
        with self._lock:
            err = self._last_error
            self._last_error = None
            return err

    # ── 接收线程 ─────────────────────────────────────────────────────

    def _receiver_loop(self) -> None:
        ws = self._ws
        if ws is None:
            return
        try:
            while not self._stop_event.is_set():
                try:
                    raw = ws.receive(timeout=1.0)
                except Exception as exc:
                    if self._stop_event.is_set():
                        break
                    logger.info("[FunASR-streaming-client] receive 异常: %s", exc)
                    break
                if raw is None:
                    if self._stop_event.is_set():
                        break
                    continue
                self._handle_upstream_message(raw)
        finally:
            self._stop_event.set()
            # 唤醒所有等待中的 ack，避免上游异常时主线程永久阻塞
            with self._lock:
                for event in self._pending_acks.values():
                    event.set()
                self._pending_acks.clear()
            self._reset_event.set()
            self._closed_event.set()

    def _handle_upstream_message(self, raw: Any) -> None:
        if isinstance(raw, (bytes, bytearray)):
            return  # 上游不会主动发二进制
        try:
            payload = json.loads(raw) if isinstance(raw, str) else json.loads(raw.decode())
        except Exception:
            return
        if not isinstance(payload, dict):
            return
        ev = payload.get("type")
        if ev == "partial":
            text = str(payload.get("text") or "").strip()
            if text:
                with self._lock:
                    # streaming 服务端返回的 text 是**仅本 chunk 的增量**，直接拼接
                    self._buffer_text += text
                    self._queue.put({"type": "partial", "text": self._buffer_text})
        elif ev == "final":
            text = str(payload.get("text") or "").strip()
            if text:
                with self._lock:
                    # 上游 end 之后的最后残余文本
                    self._buffer_text += text
                    self._queue.put({"type": "partial", "text": self._buffer_text})
        elif ev == "flush_ack":
            try:
                batch_id = int(payload.get("batchId") or payload.get("batch_id") or 0)
            except (TypeError, ValueError):
                batch_id = 0
            with self._lock:
                event = self._pending_acks.pop(batch_id, None)
            if event is not None:
                event.set()
        elif ev == "reset_ack":
            self._reset_event.set()
        elif ev == "closed":
            self._closed_event.set()
            self._stop_event.set()
        elif ev == "error":
            logger.warning(
                "[FunASR-streaming-client] 上游 error: %s",
                payload.get("message") or payload,
            )
            # 记录致命错误并主动停机，让主循环通过 is_alive() 感知。
            with self._lock:
                self._last_error = {
                    "code": str(payload.get("code") or "asr_upstream_error"),
                    "message": str(payload.get("message") or "ASR 上游异常"),
                }
            self._stop_event.set()
        # ready / pong 等其它信令静默忽略

    # ── 主链路：提交一段音频 ──────────────────────────────────────────

    def submit_segment(
        self,
        full_audio_bytes: bytes,
        *,
        audio_format: str | None = None,
        sample_rate: int = 16000,
        channels: int = 1,
        bits_per_sample: int = 16,
    ) -> int:
        """把"截至当前的 webm 累积"中**新增的 PCM 段**送给上游。

        流程：
        1. **长静默检测**：若距上次 submit > 阈值秒，先发 ``reset_cache``
           清空 attention，避免污染下一句。
        2. ffmpeg 把累计 webm 转 WAV，抽取 [last_processed_pcm_ms, total_ms) 的 PCM
        3. 按上游 stride 大小分片发送 PCM
        4. 发 ``flush{batch_id}`` 信令，**等到匹配的 flush_ack** 才认为
           本批 drain 完成（彻底取代旧版基于时间启发式的 ``_wait_drain_idle``）
        5. 把 buffer 文本翻译成 ``complete{start_ms, end_ms}`` 投递

        Returns
        -------
        int
            本次实际推送给上游的 PCM 时长（毫秒）；0 表示无可用增量或失败。
        """
        if not self.is_alive():
            return 0
        if not full_audio_bytes:
            return 0

        # ── 长静默检测：上次 submit 超过阈值时先 reset_cache ──
        now = time.monotonic()
        if self._last_submit_at > 0 and (now - self._last_submit_at) >= self._long_silence_reset_sec:
            self._send_reset_cache()

        fmt = audio_format or self._audio_stream_config.get("format") or None
        sr = int(self._audio_stream_config.get("sample_rate") or sample_rate)
        ch = int(self._audio_stream_config.get("channels") or channels)
        bps = int(self._audio_stream_config.get("bits_per_sample") or bits_per_sample)

        full_wav, total_ms = convert_full_and_trim(
            full_audio_bytes,
            trim_start_ms=0,
            trim_end_ms=0,
            audio_format=fmt,
            sample_rate=sr,
            channels=ch,
            bits_per_sample=bps,
        )
        if not full_wav or total_ms <= 0:
            return 0

        with self._lock:
            start_ms = self._last_processed_pcm_ms
            end_ms = total_ms

        if end_ms <= start_ms + 50:  # 没有足够新增音频
            return 0

        pcm_bytes = _extract_pcm_range(full_wav, start_ms, end_ms)
        if not pcm_bytes:
            return 0

        # ── 静音门限：本批基本无语音时跳过发送，避免静音段触发幻觉 ──
        # 仅推进 _last_processed_pcm_ms（已"消费"这段音频），不发 PCM / flush，
        # 不更新 _last_submit_at —— 这样后续真正的语音批次到来时仍能正常触发
        # 长静默 reset_cache，清掉上一句残留的 attention。
        if self._vad_enabled:
            voiced_ms, batch_total_ms = _estimate_voiced_ms(
                pcm_bytes,
                sample_rate=16000,
                silence_dbfs=self._vad_silence_dbfs,
            )
            if voiced_ms < self._vad_min_voiced_ms:
                with self._lock:
                    self._last_processed_pcm_ms = end_ms
                logger.info(
                    "[FunASR-streaming-client] VAD 跳过静音批次 voiced=%dms/%dms "
                    "(threshold=%dms) range=[%d,%d)ms",
                    voiced_ms, batch_total_ms, self._vad_min_voiced_ms, start_ms, end_ms,
                )
                return 0

        ws = self._ws
        if ws is None:
            return 0

        # 注意：此处必须"全发或全不发"。若中途 ws.send 失败，已发送字节已经
        # 被服务端推理进 cache，但客户端不能记 _last_processed_pcm_ms = end_ms
        # （会导致下次 submit 跳过未发送字节，永久丢字）。_send_pcm_in_chunks
        # 在失败时返回 -1，并主动 close 上游连接让 is_alive() 翻 False，主循环
        # 据此感知 session 死亡。
        sent = self._send_pcm_in_chunks(ws, pcm_bytes)
        if sent < 0:
            logger.warning(
                "[FunASR-streaming-client] PCM 部分发送失败，回滚本批进度 "
                "expected=%d sent=%d", len(pcm_bytes), sent,
            )
            self._safe_close()
            return 0
        if sent == 0:
            return 0

        with self._lock:
            self._last_processed_pcm_ms = end_ms

        # ── 发 flush 信令 + 等 flush_ack（严格同步，取代旧时间启发式）──
        if not self._flush_and_wait_ack():
            # flush 阶段失败（连接断/超时），本批 buffer 未必完整，
            # 不再写 complete，直接关闭 session 让上层感知。
            self._safe_close()
            return 0

        with self._lock:
            text = self._buffer_text
            self._buffer_text = ""
            seg_start = self._segment_start_ms
            seg_end = self._base_offset_ms + end_ms
            self._segment_start_ms = seg_end
            self._last_submit_at = time.monotonic()

        self._queue.put({
            "type": "complete",
            "text": text,
            "start_ms": int(seg_start),
            "end_ms": int(seg_end),
        })
        return end_ms - start_ms

    def _send_pcm_in_chunks(self, ws, pcm_bytes: bytes) -> int:
        """按上游 stride 大小分片发送 PCM。

        Returns
        -------
        int
            ``len(pcm_bytes)`` 表示全部成功；``0`` 表示输入为空；``-1`` 表示
            中途失败（**任何字节都被视为不可信**，调用方必须回滚批次进度且不
            能再使用本 session）。
        """
        if not pcm_bytes:
            return 0
        # 与服务端保持一致的 stride 计算：chunk_size[1] 帧 * 60ms * sr * 2 bytes
        stride = max(1, self._chunk_size[1]) * 60 * 16000 // 1000 * 2
        sent = 0
        view = memoryview(pcm_bytes)
        for offset in range(0, len(view), stride):
            slice_bytes = bytes(view[offset:offset + stride])
            try:
                ws.send(slice_bytes)
            except Exception as exc:
                logger.info(
                    "[FunASR-streaming-client] 发送 PCM 片段失败 offset=%d/%d: %s",
                    offset, len(view), exc,
                )
                self._stop_event.set()
                # 已发送 sent 字节服务端可能已推理进 cache，但调用方一律按
                # "整批失败"处理，避免产生 PCM 进度与文本不一致。
                return -1
            sent += len(slice_bytes)
        return sent

    def _flush_and_wait_ack(self) -> bool:
        """发 ``flush`` 信令并等 ``flush_ack``；超时按 ``flush_ack_retry`` 次数重试。

        服务端处理：把残余 PCM + cache 内右前瞻文本通过 ``is_final=True`` 推出来，
        发 partial（接收线程会拼到 ``_buffer_text``），然后回 ``flush_ack``。
        本函数返回 ``True`` 时 buffer 内已包含本批所有应有的文本。

        重试策略
        --------
        funasr_server 是**单进程**把流式/离线/说话人/标点跑在同一进程，会议结束
        触发 refine 期间 flush 推理常被排队 10-25s。首次超时不立刻判死 session，
        再重发一次 flush（**注意**：原 batch_id 在服务端已经返回过 ack 但因为先前
        timeout pop 掉了 event，所以重新分配新的 batch_id 重新等待）。
        ``retries=0`` 表示恢复旧的"一次超时即断"行为。
        """
        ws = self._ws
        if ws is None or self._stop_event.is_set():
            return False
        attempts = self._flush_ack_retry_count + 1
        for attempt in range(attempts):
            with self._lock:
                self._batch_counter += 1
                batch_id = self._batch_counter
                event = threading.Event()
                self._pending_acks[batch_id] = event
            try:
                ws.send(json.dumps({"type": "flush", "batch_id": batch_id}))
            except Exception as exc:
                logger.info("[FunASR-streaming-client] 发送 flush 失败: %s", exc)
                with self._lock:
                    self._pending_acks.pop(batch_id, None)
                self._stop_event.set()
                return False
            got = event.wait(timeout=self._flush_ack_timeout)
            if got:
                if attempt > 0:
                    logger.info(
                        "[FunASR-streaming-client] flush_ack 第 %d 次重试后收到 batch=%d",
                        attempt, batch_id,
                    )
                return True
            with self._lock:
                self._pending_acks.pop(batch_id, None)
            if attempt < attempts - 1:
                logger.warning(
                    "[FunASR-streaming-client] flush_ack 超时 batch=%d timeout=%.1fs，"
                    "重试 %d/%d", batch_id, self._flush_ack_timeout, attempt + 1, attempts - 1,
                )
                # 上游可能在排队推理，给一点 RTT 间隔避免重发太密
                if self._stop_event.wait(timeout=0.5):
                    return False
            else:
                logger.warning(
                    "[FunASR-streaming-client] flush_ack 已重试 %d 次仍超时 batch=%d "
                    "timeout=%.1fs，放弃本批",
                    attempts - 1, batch_id, self._flush_ack_timeout,
                )
        return False

    def _send_reset_cache(self) -> None:
        """发 ``reset_cache`` 信令并等 ``reset_ack``，超时容忍（不阻塞主路径）。"""
        ws = self._ws
        if ws is None or self._stop_event.is_set():
            return
        self._reset_event.clear()
        try:
            ws.send(json.dumps({"type": "reset_cache"}))
        except Exception as exc:
            logger.info("[FunASR-streaming-client] 发送 reset_cache 失败: %s", exc)
            return
        # reset 是无 PCM 的轻量操作，1 秒已绰绰有余
        if self._reset_event.wait(timeout=1.0):
            logger.info("[FunASR-streaming-client] long-silence reset_cache 完成")

    # ── 关闭 ─────────────────────────────────────────────────────────

    def flush_final(self, total_audio_ms_hint: int | None = None) -> None:
        """会议结束时调用：发送上游 end 信令 + 把残余 buffer 翻译成最后一条 complete。

        与 ``submit_segment`` 不同，end 信令会让上游主动关闭连接（回 closed）。
        基于 ``_closed_event`` 严格等待而非时间窗口启发式。
        """
        if self._ws is None:
            return
        self._closed_event.clear()
        try:
            self._ws.send(json.dumps({"type": "end"}))
        except Exception as exc:
            logger.info("[FunASR-streaming-client] 发送 end 失败: %s", exc)
        # 等服务端把 final + closed 都发完
        self._closed_event.wait(timeout=_END_DRAIN_TOTAL_TIMEOUT_SEC)
        with self._lock:
            text = self._buffer_text
            self._buffer_text = ""
            seg_start = self._segment_start_ms
            seg_end = self._base_offset_ms + (
                total_audio_ms_hint if total_audio_ms_hint is not None else self._last_processed_pcm_ms
            )
            if seg_end < seg_start:
                seg_end = seg_start
            self._segment_start_ms = seg_end
        if text:
            self._queue.put({
                "type": "complete",
                "text": text,
                "start_ms": int(seg_start),
                "end_ms": int(seg_end),
            })

    def close(self) -> None:
        self._stop_event.set()
        self._safe_close()
        if self._receiver_thread is not None:
            self._receiver_thread.join(timeout=2.0)
            self._receiver_thread = None

    def _safe_close(self) -> None:
        if self._ws is None:
            return
        try:
            self._ws.close()
        except Exception:
            pass
        self._ws = None
