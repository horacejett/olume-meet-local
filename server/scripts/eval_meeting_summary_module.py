"""Run the evidence-ledger summary module against meetings in a read-only SQLite DB."""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from services.meeting_summary_module import MeetingSummaryModule, SummaryRequest  # noqa: E402


DEFAULT_MEETING_IDS = (268, 283, 284, 306, 311, 324)


class OpenAICompatibleAdapter:
    def __init__(self, api_url: str, api_key: str, model: str, cache_dir: Path) -> None:
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.cache_dir = cache_dir
        self.calls: list[dict[str, Any]] = []

    def generate(self, stage: str, prompt: str, max_output_tokens: int) -> dict[str, Any]:
        cache_key = hashlib.sha256(f"{self.model}\0{stage}\0{prompt}".encode("utf-8")).hexdigest()
        cache_path = self.cache_dir / f"{stage}-{cache_key}.json"
        if cache_path.exists():
            parsed = json.loads(cache_path.read_text(encoding="utf-8"))
            self.calls.append({"stage": stage, "elapsed_sec": 0, "usage": {}, "cached": True})
            print(f"  stage={stage} cached", flush=True)
            return parsed

        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "你是严谨的会议证据处理器。只依据用户提供的数据执行任务，只输出有效 JSON。",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            self.api_url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = time.monotonic()
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=240) as response:
                    result = json.load(response)
                content = (((result.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
                parsed = self._parse_json(content)
                self.calls.append(
                    {
                        "stage": stage,
                        "elapsed_sec": round(time.monotonic() - started, 2),
                        "usage": result.get("usage") or {},
                    }
                )
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(f"  stage={stage} elapsed={self.calls[-1]['elapsed_sec']}s", flush=True)
                return parsed
            except (
                urllib.error.URLError,
                http.client.RemoteDisconnected,
                TimeoutError,
                json.JSONDecodeError,
                ValueError,
            ) as exc:
                last_error = exc
                if attempt < 2:
                    print(f"  stage={stage} retry={attempt + 1} error={type(exc).__name__}", flush=True)
                    time.sleep(2 * (attempt + 1))
                continue
        raise RuntimeError(f"cloud model stage {stage} failed: {last_error}") from last_error

    @staticmethod
    def _parse_json(content: str) -> dict[str, Any]:
        text = str(content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("model response must be one JSON object")
        return parsed


def load_meeting(db_path: Path, meeting_id: int) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any] | None]:
    connection = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        meeting_row = connection.execute(
            "SELECT id, title, summary_template_id FROM meetings WHERE id = ?",
            (meeting_id,),
        ).fetchone()
        transcript_rows = connection.execute(
            "SELECT id, speaker, content, start_ms, end_ms FROM transcript_segments "
            "WHERE meeting_id = ? ORDER BY start_ms, id",
            (meeting_id,),
        ).fetchall()
        template_row = None
        if meeting_row and meeting_row["summary_template_id"]:
            template_row = connection.execute(
                "SELECT name, prompt FROM summary_templates WHERE id = ?",
                (meeting_row["summary_template_id"],),
            ).fetchone()
    finally:
        connection.close()
    if not meeting_row or not transcript_rows:
        raise RuntimeError(f"meeting {meeting_id} does not exist or has no transcript")
    meeting = dict(meeting_row)
    transcripts = [dict(row) for row in transcript_rows]
    template = dict(template_row) if template_row else None
    return meeting, transcripts, template


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--meeting-ids", type=int, nargs="+", default=list(DEFAULT_MEETING_IDS))
    parser.add_argument(
        "--api-url",
        default="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
    )
    parser.add_argument("--api-key-env", default="DASHSCOPE_API_KEY")
    parser.add_argument("--model", default=os.getenv("DASHSCOPE_MODEL", "qwen-plus"))
    parser.add_argument(
        "--chunk-target-chars",
        type=int,
        default=int(os.getenv("SUMMARY_LEDGER_CHUNK_TARGET_CHARS", "2000")),
    )
    parser.add_argument(
        "--chunk-max-chars",
        type=int,
        default=int(os.getenv("SUMMARY_LEDGER_CHUNK_MAX_CHARS", "2600")),
    )
    parser.add_argument("--model-call-budget", type=int, choices=(6,))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    api_key = os.environ.get(args.api_key_env)
    if not api_key:
        raise RuntimeError(f"environment variable {args.api_key_env} is required")
    args.output_dir.mkdir(parents=True, exist_ok=True)

    for meeting_id in args.meeting_ids:
        meeting, transcripts, template = load_meeting(args.db, meeting_id)
        adapter = OpenAICompatibleAdapter(
            args.api_url,
            api_key,
            args.model,
            (args.cache_dir or args.output_dir / ".stage-cache") / str(meeting_id),
        )
        started = time.monotonic()
        outcome = MeetingSummaryModule(
            adapter,
            chunk_target_chars=args.chunk_target_chars,
            chunk_max_chars=args.chunk_max_chars,
            model_call_budget=args.model_call_budget,
        ).summarize(
            SummaryRequest(
                title=str(meeting["title"]),
                transcripts=transcripts,
                summary_template=template,
            )
        )
        record = {
            "meeting_id": meeting_id,
            "title": meeting["title"],
            "model": args.model,
            "elapsed_sec": round(time.monotonic() - started, 2),
            "calls": adapter.calls,
            "summary": outcome.summary,
            "quality": outcome.quality,
            "metadata": outcome.metadata,
        }
        output_path = args.output_dir / f"meeting-{meeting_id}.json"
        output_path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(
            f"generated {meeting_id}: status={outcome.quality['status']} "
            f"items={outcome.quality['metrics']['final_item_count']} calls={len(adapter.calls)}",
            flush=True,
        )


if __name__ == "__main__":
    main()
