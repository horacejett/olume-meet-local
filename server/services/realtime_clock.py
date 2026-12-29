"""Helpers for keeping realtime meeting clocks stable across frontend and WS events."""
from __future__ import annotations

from typing import Any


def choose_realtime_clock_base_ms(
    latest_end_ms: int | float | None,
    wall_elapsed_ms: int | float | None,
    *,
    max_latest_ahead_ms: int = 2500,
) -> int:
    """Pick a stable meeting clock base without trusting badly drifted transcript offsets."""
    latest = max(0, int(latest_end_ms or 0))
    wall = max(0, int(wall_elapsed_ms or 0))
    if latest <= 0:
        return wall
    if latest <= wall + max_latest_ahead_ms:
        return max(latest, wall)
    return wall


def choose_focus_marker_ms(
    server_elapsed_ms: int | float | None,
    client_offset_ms: Any,
    *,
    max_client_drift_ms: int = 4000,
) -> int:
    """Accept the client marker only when it stays close to the server session clock."""
    server = max(0, int(server_elapsed_ms or 0))
    try:
        client = int(client_offset_ms)
    except (TypeError, ValueError):
        return server
    if client < 0:
        return server
    if abs(client - server) <= max_client_drift_ms:
        return client
    return server


def choose_focus_clock_ms(
    wall_elapsed_ms: int | float | None,
    stream_offset_ms: int | float | None,
    latest_end_ms: int | float | None,
) -> int:
    """Keep focus operations on the same timeline as committed/streaming transcript offsets.

    重点边界必须落在「转录/音频时间轴」上，因为高亮匹配用的是 transcript 的
    ``start_ms``/``end_ms``（按已处理 PCM 位置计时）。当设备缓冲 / 上传延迟导致
    音频明显滞后墙钟时（例如墙钟 9:13 但音频才到 8:40），如果把墙钟也并入
    ``max`` 会让 marker 跑到转录时间轴前面，结束重点时框不到刚说完的那句话。

    因此只要音频时间轴（stream / latest 转录 end）已经存在，就以它为准；
    仅在尚无任何音频进度时（会议刚开始）回退到墙钟，避免 marker 卡在 0。
    """
    wall = max(0, int(wall_elapsed_ms or 0))
    stream = max(0, int(stream_offset_ms or 0))
    latest = max(0, int(latest_end_ms or 0))
    audio_timeline = max(stream, latest)
    if audio_timeline > 0:
        return audio_timeline
    return wall
