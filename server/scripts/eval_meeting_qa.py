#!/usr/bin/env python3
"""基于 SQLite 中真实会议的转录 + 纪要，评测会议 QA 效果。

两种模式：
  retrieval — 只测 ``_build_qa_context`` 拼出的上下文是否包含预期要点（快、无需 GPU）。
  full       — 额外 POST ``summary_server`` 的 ``/qa``，检查回答是否含预期短语（需 8001 服务）。

示例：
  cd server && ./venv/bin/python scripts/eval_meeting_qa.py --golden tests/fixtures/qa_eval/coal_shift_meeting_158.json
  ./venv/bin/python scripts/eval_meeting_qa.py --list-uploads
  QA_EVAL_MODE=full ./venv/bin/python scripts/eval_meeting_qa.py --golden tests/fixtures/qa_eval/coal_shift_meeting_158.json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path


SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from model_services.summary_server import _build_qa_context  # noqa: E402


def _db_path() -> Path:
    raw = os.getenv("SQLITE_DB_PATH", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return SERVER_ROOT / "meeting_assistant.db"


def load_meeting_bundle(conn: sqlite3.Connection, meeting_id: int) -> tuple[list[dict], dict]:
    rows = conn.execute(
        """
        SELECT content, speaker, speaker_id, offset_ms, start_ms, end_ms, is_highlight
        FROM transcript_segments
        WHERE meeting_id = ?
        ORDER BY offset_ms ASC, id ASC
        """,
        (meeting_id,),
    ).fetchall()
    transcripts: list[dict] = []
    for content, speaker, speaker_id, offset_ms, start_ms, end_ms, is_highlight in rows:
        om = int(offset_ms or 0)
        transcripts.append({
            "content": content or "",
            "speaker": (speaker or "").strip(),
            "speaker_id": (speaker_id or "").strip(),
            "start_ms": int(start_ms or om),
            "end_ms": int(end_ms or om),
            "offset_ms": om,
            "is_highlight": bool(is_highlight),
        })

    row = conn.execute(
        "SELECT topic, conclusions, decisions, todos FROM meeting_summaries WHERE meeting_id = ? AND mode = 'all'",
        (meeting_id,),
    ).fetchone()
    summary: dict = {}
    if row:
        topic, conclusions, decisions, todos = row
        try:
            summary = {
                "topic": topic or "",
                "conclusions": json.loads(conclusions) if conclusions else [],
                "decisions": json.loads(decisions) if decisions else [],
                "todos": json.loads(todos) if todos else [],
            }
        except json.JSONDecodeError:
            summary = {"topic": topic or "", "conclusions": [], "decisions": [], "todos": []}
    return transcripts, summary


def list_upload_meetings(conn: sqlite3.Connection, limit: int = 30) -> None:
    rows = conn.execute(
        """
        SELECT id, title, status, source_type
        FROM meetings
        WHERE source_type = 'UPLOAD'
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    print(f"{'id':>5}  {'status':12}  title")
    for mid, title, status, stype in rows:
        print(f"{mid:5d}  {status or '':12}  {title}")


def eval_retrieval(case: dict, transcripts: list[dict], summary: dict) -> tuple[bool, str]:
    ctx = _build_qa_context(
        transcripts=transcripts,
        summary=summary if summary.get("topic") or summary.get("todos") else None,
        history=case.get("history") or [],
        question=case["question"],
    )
    blob = "\n".join([
        ctx.get("summary_text", ""),
        ctx.get("history_text", ""),
        ctx.get("retrieved_text", ""),
        ctx.get("recent_text", ""),
    ])
    keywords = case.get("must_contain_any") or []
    ok = any(kw in blob for kw in keywords)
    return ok, blob


def call_qa_http(payload: dict, timeout_sec: int) -> dict:
    endpoint = (os.getenv("SUMMARY_HTTP_ENDPOINT") or "http://127.0.0.1:8001/summary").strip()
    qa_url = endpoint.rsplit("/", 1)[0] + "/qa"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(qa_url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="会议 QA 评测（检索 / 可选全链路）")
    parser.add_argument("--golden", type=Path, help="黄金用例 JSON（含 meeting_id、cases）")
    parser.add_argument("--meeting-id", type=int, help="覆盖 golden 中的 meeting_id")
    parser.add_argument("--list-uploads", action="store_true", help="列出最近离线导入会议")
    parser.add_argument(
        "--mode",
        choices=("retrieval", "full"),
        default=os.getenv("QA_EVAL_MODE", "retrieval"),
        help="retrieval=仅上下文召回；full=再调用 summary_server /qa",
    )
    args = parser.parse_args()

    db = _db_path()
    if not db.is_file():
        print(f"数据库不存在: {db}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(db)

    if args.list_uploads:
        list_upload_meetings(conn)
        return 0

    if not args.golden:
        print("请指定 --golden JSON 或使用 --list-uploads", file=sys.stderr)
        return 2

    spec = json.loads(args.golden.read_text(encoding="utf-8"))
    meeting_id = int(args.meeting_id or spec["meeting_id"])
    transcripts, summary = load_meeting_bundle(conn, meeting_id)
    if not transcripts and not summary.get("topic"):
        print(f"会议 {meeting_id} 无转录且无纪要，无法评测", file=sys.stderr)
        return 3

    print(f"会议 id={meeting_id}  转录段数={len(transcripts)}  模式={args.mode}")
    print(f"纪要主题: {summary.get('topic') or '（空）'}")
    print("---")

    hits = 0
    total = len(spec["cases"])
    timeout_sec = int(os.getenv("SUMMARY_HTTP_TIMEOUT_SEC") or "600")

    for case in spec["cases"]:
        cid = case.get("id", "?")
        q = case["question"]
        rec_ok, blob = eval_retrieval(case, transcripts, summary)

        if args.mode == "retrieval":
            ok = rec_ok
            detail = "上下文命中" if ok else "上下文未命中任一关键词"
        else:
            payload = {
                "question": q,
                "history": case.get("history") or [],
                "summary": summary,
                "transcripts": transcripts,
            }
            try:
                result = call_qa_http(payload, timeout_sec)
                answer = (result.get("answer") or "").strip()
                kws = case.get("must_contain_any") or []
                ans_ok = any(kw in answer for kw in kws)
                ok = ans_ok
                detail = f"模型回答命中={ans_ok}" + (f"；检索上下文命中={rec_ok}" if not ans_ok else "")
                if not ans_ok and answer:
                    detail += f"\n  回答摘要: {answer[:200]}..."
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as e:
                ok = False
                detail = f"调用 /qa 失败: {e}"

        if ok:
            hits += 1
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {cid}: {q[:60]}...")
        print(f"       {detail}")

    acc = hits / total if total else 0.0
    print("---")
    print(f"准确率: {hits}/{total} = {acc:.1%}")
    return 0 if hits == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
