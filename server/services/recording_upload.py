"""Persistence helpers shared by first saves and resumed browser recordings."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory


def recording_digests(files, *, folio_wav=False):
    # Hash the ordered inputs, never the encoder's output (a new WebM mux can
    # generate different container metadata after a lost HTTP response).
    combined = hashlib.sha256(b"olume-recording-parts-v1")
    pcm = None
    for file in files:
        digest = hashlib.sha256()
        size = 0
        for chunk in iter(lambda: file.stream.read(1024 * 1024), b""):
            digest.update(chunk)
            # Folio wraps the exact streamed PCM in a canonical 44-byte header.
            if (size == 0 and folio_wav and len(files) == 1 and chunk[:4] == b"RIFF"
                    and chunk[8:16] == b"WAVEfmt " and chunk[36:40] == b"data"):
                pcm = hashlib.sha256(chunk[44:])
            elif pcm is not None:
                pcm.update(chunk)
            size += len(chunk)
        if not size:
            raise ValueError("录音文件为空，请重新保存")
        file.stream.seek(0)
        combined.update(digest.digest())
    return (digest if len(files) == 1 else combined).hexdigest(), pcm.hexdigest() if pcm else None


def store_recording(files, extensions, path: Path) -> tuple[int, int | None]:
    """Promote a complete recording atomically. Never expose an intermediate part."""
    path.parent.mkdir(parents=True, exist_ok=True)
    duration_ms = None
    with TemporaryDirectory(dir=path.parent) as temp:
        output = Path(temp) / path.name
        if len(files) == 1:
            files[0].save(output)
        else:
            from services.recording_join import join_recording_parts

            parts = []
            for index, (file, ext) in enumerate(zip(files, extensions)):
                source = Path(temp) / f"{index:04d}.{ext}"
                file.save(source)
                parts.append(source)
            duration_ms = join_recording_parts(parts, output)
        size = output.stat().st_size
        os.replace(output, path)
    return size, duration_ms
