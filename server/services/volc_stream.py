"""Volcengine SAUC adapter for an authorized live meeting.

Ported from horacejett/olume-meet@b53e100 server/services/cloud_realtime_asr.py.
Protocol and speaker options:
https://docs.volcengine.com/docs/doubao-voice/large-model-streaming-automatic-speech-recognition-api-1?lang=en
https://docs.volcengine.com/docs/doubao-voice/speaker-separation?lang=zh
"""
from __future__ import annotations

import gzip
import io
import json
import os
from queue import Empty, Queue
import re
import shutil
import struct
import subprocess
import threading
import time
from uuid import uuid4

from services.realtime_asr import _normalize_audio_format
from services.realtime_asr_funasr import FunASRStreamingSession
from services.volc_audio import VolcError, app_id, check_access, require_env

_ENDPOINT = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async"
_STRIDE = 6400  # 200ms, 16kHz mono signed 16-bit
_FINAL_TIMEOUT = 8
_MAX_RESPONSE = 4 * 1024 * 1024
_FORMATS = "matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,wav,mp3,ogg,aac,flac"


def _resource() -> str:
    check_access()
    resource = os.getenv("VOLC_STREAM_RESOURCE", "volc.seedasr.sauc.duration").strip()
    if os.getenv("VOLC_REALTIME_ENABLED") != "1" or not re.fullmatch(
        r"volc\.(seedasr|bigasr)\.sauc\.(duration|concurrent)", resource,
    ):
        raise VolcError("请检查火山实时语音开关和资源配置")
    return resource


def _client():
    import websocket

    version = tuple(int(v) for v in websocket.__version__.split(".")[:2])
    if not (1, 8) <= version < (2, 0) or not callable(websocket.create_connection):
        raise ImportError
    return websocket


def is_ready() -> bool:
    """Local checks only. Live PCM never needs a publicly reachable file URL."""
    try:
        _resource()
        _client()
        return bool(shutil.which("ffmpeg"))
    except (ImportError, AttributeError, ValueError, VolcError, OSError):
        return False


def encode_frame(kind: int, payload: bytes, sequence: int) -> bytes:
    flags = 3 if sequence < 0 else 1
    serialization = 1 if kind == 1 else 0
    compressed = gzip.compress(payload)
    return bytes((0x11, (kind << 4) | flags, (serialization << 4) | 1, 0)) + struct.pack(
        ">iI", sequence, len(compressed),
    ) + compressed


def decode_frame(frame: bytes) -> tuple[dict, bool]:
    if not isinstance(frame, bytes) or len(frame) < 8 or frame[0] >> 4 != 1:
        raise ValueError("无效语音响应帧")
    kind, flags = frame[1] >> 4, frame[1] & 15
    pos = (frame[0] & 15) * 4
    if kind == 15:
        raise RuntimeError("火山实时转写错误")
    if kind != 9 or flags > 3 or pos < 4 or frame[2] not in (0x10, 0x11):
        raise ValueError("无效语音响应头")
    if pos + (8 if flags & 1 else 4) > len(frame):
        raise ValueError("语音响应头不完整")
    if flags & 1:
        seq = struct.unpack_from(">i", frame, pos)[0]
        if not seq or (seq < 0) != bool(flags & 2):
            raise ValueError("无效语音响应序号")
        pos += 4
    size = struct.unpack_from(">I", frame, pos)[0]
    if not 0 < size <= _MAX_RESPONSE or pos + 4 + size != len(frame):
        raise ValueError("语音响应长度不匹配")
    payload = frame[pos + 4:]
    if frame[2] & 1:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as source:
            payload = source.read(_MAX_RESPONSE + 1)
        if len(payload) > _MAX_RESPONSE:
            raise ValueError("语音响应过长")
    result = json.loads(payload)
    if not isinstance(result, dict) or result.get("error") or str(result.get("code", 0)) not in {"0", "20000000"}:
        raise RuntimeError("火山实时转写错误")
    return result, bool(flags & 2)


def word_alignment(words: list[dict], base_offset_ms: int) -> list[dict]:
    """Convert timestamped cloud words to the existing boundary splitter's input."""
    alignment = []
    for word in words:
        start = word.get("start_time", word.get("begin_time"))
        end = word.get("end_time")
        text = str(word.get("text") or "")
        marks = str(word.get("punctuation") or "")
        letters = [char for char in text if not char.isspace()]
        if not letters or start is None or end is None:
            continue
        start = base_offset_ms + int(start)
        end = max(start, base_offset_ms + int(end))
        for index, char in enumerate(letters):
            alignment.append({
                "char": char,
                "start_ms": start + (end - start) * index // len(letters),
                "end_ms": start + (end - start) * (index + 1) // len(letters),
            })
        for char in marks.strip():
            alignment.append({"char": char, "start_ms": end, "end_ms": end})
    return alignment


class _Decoder:
    """One FFmpeg pipe per container stream. Never re-read a growing recording."""

    def __init__(self, session, raw_options: list[str]):
        self.session = session
        self.queue = Queue(maxsize=32)  # At most 2 MiB, then backpressure.
        self.ending = False
        self.proc = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-max_alloc", "16777216",
             "-protocol_whitelist", "pipe", "-format_whitelist", "s16le" if raw_options else _FORMATS,
             "-probesize", "32768", "-analyzeduration", "100000", *raw_options, "-i", "pipe:0",
             "-map", "0:a:0", "-ar", "16000", "-ac", "1", "-f", "s16le", "-flush_packets", "1", "pipe:1"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        self.writer = threading.Thread(target=self._write, name="volc-audio-in", daemon=True)
        self.reader = threading.Thread(target=self._read, name="volc-pcm-out", daemon=True)
        self.reader.start()
        self.writer.start()

    def feed(self, data: bytes):
        for offset in range(0, len(data), 65536):
            if not self.session.is_alive():
                raise ConnectionError
            self.queue.put(data[offset:offset + 65536], timeout=1)

    def _write(self):
        try:
            with self.proc.stdin as stream:
                while self.session.is_alive():
                    try:
                        data = self.queue.get(timeout=0.25)
                    except Empty:
                        continue
                    if data is None:
                        self.ending = True
                        break
                    stream.write(data)
                    stream.flush()
        except Exception:
            self.session._fail()

    def _read(self):
        try:
            with self.proc.stdout as stream:
                while self.session.is_alive():
                    data = stream.read1(_STRIDE)
                    if not data:
                        break
                    self.session._pcm(data)
            if self.proc.wait(timeout=2) or not self.ending:
                self.session._fail()
        except Exception:
            self.session._fail()

    def drain(self):
        self.queue.put(None, timeout=1)
        self.reader.join(timeout=4)
        if self.reader.is_alive() or self.proc.poll() != 0:
            raise RuntimeError("实时音频解码失败")

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(timeout=2)
        for thread in (self.writer, self.reader):
            if thread is not threading.current_thread():
                thread.join(timeout=1)


class DoubaoStreamingSession(FunASRStreamingSession):
    """One SAUC connection, with the same transcript queue as FunASR."""

    def __init__(self, *, profiles: dict[str, tuple[str, str]], **kwargs):
        super().__init__(**kwargs)
        self._profiles = list(profiles)
        self._aliases = {alias for alias, _ in profiles.values()}
        self._sequence = 1
        self._sent_final = False
        self._final_ack = False
        self._committed = set()
        self._last_text = ""
        self._pending = []
        self._draft = ""
        self._tail = b""
        self._input_bytes = 0
        self._pcm_bytes = 0
        self._decoder = None
        self._app = app_id()

    def start(self) -> bool:
        if self._ws or self._stop_event.is_set():
            return False
        try:
            if not is_ready() or self._app != app_id():
                raise VolcError("火山实时转写不可用")
            connection_id = str(uuid4())
            headers = {
                "X-Api-Key": require_env("VOLC_VOICE_API_KEY"),
                "X-Api-Resource-Id": _resource(), "X-Api-Connect-Id": connection_id,
                "X-Api-Request-Id": connection_id, "X-Api-Sequence": "-1",
            }
            self._ws = _client().create_connection(
                _ENDPOINT, header=headers, timeout=8, enable_multithread=True, redirect_limit=0,
            )
            self._ws.settimeout(1)
            params = {
                "model_name": "bigmodel", "enable_nonstream": True, "show_utterances": True,
                "enable_speaker_info": True, "enable_punc": True, "enable_itn": True, "result_type": "single",
            }
            if self._profiles:
                params["voiceprints"] = [{"id": item} for item in self._profiles]
            if os.getenv("VOLC_ASR_HOTWORDS_ENABLED") == "1" and self._hotwords:
                params["corpus"] = {
                    "context": json.dumps({"hotwords": [{"word": word} for word in self._hotwords]}, ensure_ascii=False),
                }
            self._ws.send_binary(encode_frame(1, json.dumps({
                "user": {"uid": connection_id},
                "audio": {"format": "pcm", "rate": 16000, "bits": 16, "channel": 1, "codec": "raw"},
                "request": params,
            }).encode(), self._sequence))
            self._receiver_thread = threading.Thread(target=self._receiver_loop, name="doubao-asr-recv", daemon=True)
            self._receiver_thread.start()
            return True
        except Exception:
            self._fail()
            self._safe_close()
            return False

    def _fail(self):
        # Never expose upstream text, handshake details or connection credentials.
        with self._lock:
            if not self._stop_event.is_set():
                self._last_error = {"code": "asr_upstream_error", "message": "火山实时转写中断，请保留录音"}
                self._stop_event.set()
                self._closed_event.set()

    def _receiver_loop(self):
        try:
            client = _client()
            while self.is_alive():
                try:
                    raw = self._ws.recv()
                except (client.WebSocketTimeoutException, TimeoutError):
                    self._stop_event.wait(0.05)
                    continue
                if not raw:
                    self._fail()
                    break
                self._handle_upstream_message(raw)
        except Exception:
            self._fail()

    def _speaker(self, row: dict) -> str:
        details = row.get("additions") or {}
        ids = [str(item) for item in (
            details.get("speaker"), details.get("speaker_id"), row.get("speaker_id"), row.get("speaker"),
        ) if item is not None and item != ""]
        return next((item for item in ids if item in self._aliases), ids[0] if ids else "")

    def _commit(self, row: dict) -> bool:
        text = row["text"].strip()
        previous = self._segment_start_ms - self._base_offset_ms
        start = int(row.get("start_time", row.get("begin_time", previous)))
        end = int(row.get("end_time", max(start, self.get_last_processed_pcm_ms())))
        if start < 0 or end < start:
            raise ValueError
        if (start, end) in self._committed or not text:
            return False
        self._committed.add((start, end))
        self._last_text = text
        self._segment_start_ms = self._base_offset_ms + max(previous, end)
        self._queue.put({
            "type": "complete", "text": text,
            "start_ms": self._base_offset_ms + start, "end_ms": self._base_offset_ms + end,
            "cloud_speaker": self._speaker(row),
            "alignment": word_alignment(row.get("words") or [], self._base_offset_ms),
        })
        return True

    def _handle_upstream_message(self, raw):
        if self._stop_event.is_set():
            return
        try:
            response, last = decode_frame(raw)
            if last and not self._sent_final:
                raise ValueError
            if last and "result" not in response:
                if int(response["audio_info"]["duration"]) < 0:
                    raise ValueError
            result = response.get("result", {})
            parts = result if isinstance(result, list) else [result]
            drafts = []
            committed = False
            for part in parts:
                rows = part.get("utterances", [])
                if not isinstance(rows, list) or part.get("error"):
                    raise ValueError
                if not rows and part.get("text") and part["text"] != self._last_text:
                    rows = [{"text": part["text"]}]
                for row in rows:
                    if not row.get("text", "").strip():
                        continue
                    if row.get("definite") or last:
                        if self._commit(row):
                            committed = True
                    else:
                        drafts.append(row)
            # An empty ACK or a repeated older sentence must not clear a draft.
            if committed or drafts:
                self._pending = drafts
            if last:
                # Some servers return only the ACK after the last provisional text.
                for row in self._pending:
                    self._commit(row)
                self._pending = []
            draft = "".join(row["text"].strip() for row in self._pending)
            if draft != self._draft:
                self._draft = draft
                self._queue.put({"type": "partial", "text": draft})
            if last:
                with self._lock:
                    if not self._stop_event.is_set():
                        self._final_ack = True
                        self._stop_event.set()
                        self._closed_event.set()
        except Exception:
            self._fail()

    def _send_audio(self, data: bytes, *, final=False):
        if not self.is_alive() or self._app != app_id():
            raise ConnectionError
        _resource()
        self._sequence += 1
        self._ws.send_binary(encode_frame(2, data, -self._sequence if final else self._sequence))

    def _pcm(self, pcm: bytes):
        data = self._tail + pcm
        offset = 0
        while len(data) - offset > _STRIDE:
            self._send_audio(data[offset:offset + _STRIDE])
            offset += _STRIDE
        self._tail = data[offset:]
        self._pcm_bytes += len(pcm)
        with self._lock:
            self._last_processed_pcm_ms = self._pcm_bytes // 32

    def submit_chunk(self, data: bytes) -> int:
        """Append only new bytes. PCM can be split at any byte, even mid-sample."""
        if not data or not self.is_alive() or self._sent_final:
            return 0
        before = self.get_last_processed_pcm_ms()
        try:
            if not self._input_bytes:
                config = self._audio_stream_config
                fmt = _normalize_audio_format(config.get("format"))
                if fmt in {"pcm_s16le", "raw"}:
                    sr = int(config.get("sample_rate") or 16000)
                    ch = int(config.get("channels") or 1)
                    bits = int(config.get("bits_per_sample") or 16)
                    if sr not in (8000, 16000, 24000, 32000, 44100, 48000) or ch not in (1, 2) or bits != 16:
                        raise ValueError
                    if (sr, ch) != (16000, 1):
                        self._decoder = _Decoder(self, ["-f", "s16le", "-ar", str(sr), "-ac", str(ch)])
                else:
                    self._decoder = _Decoder(self, [])
            self._input_bytes += len(data)
            if self._decoder:
                self._decoder.feed(data)
            else:
                self._pcm(data)
            return self.get_last_processed_pcm_ms() - before
        except Exception:
            self._fail()
            return 0

    def submit_segment(self, full_audio_bytes: bytes, *, audio_format=None,
                       sample_rate=16000, channels=1, bits_per_sample=16) -> int:
        """Compatibility with callers that still provide a cumulative snapshot."""
        if not self._input_bytes:
            self.update_audio_stream_config({
                "sample_rate": sample_rate, "channels": channels, "bits_per_sample": bits_per_sample,
                **self._audio_stream_config, "format": audio_format or self._audio_stream_config.get("format"),
            })
        return self.submit_chunk(full_audio_bytes[self._input_bytes:])

    def flush_final(self, total_audio_ms_hint: int | None = None) -> bool:
        if self._sent_final or not self.is_alive():
            return self._final_ack
        try:
            deadline = time.monotonic() + _FINAL_TIMEOUT
            if self._decoder:
                self._decoder.drain()
            if not self._tail or len(self._tail) % 2:
                raise ValueError
            self._sent_final = True
            self._send_audio(self._tail, final=True)
            if not self._closed_event.wait(max(0, deadline - time.monotonic())):
                self._fail()
        except Exception:
            self._fail()
        return self._final_ack

    def close(self):
        self._stop_event.set()
        self._closed_event.set()
        try:
            if self._decoder:
                self._decoder.close()
                self._decoder = None
        finally:
            super().close()
