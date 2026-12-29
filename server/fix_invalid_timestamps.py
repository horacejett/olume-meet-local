"""One-time script: fix TranscriptSegment rows where end_ms < start_ms."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import create_app
from extensions import db
from models.transcript_segment import TranscriptSegment


def fix_invalid_timestamps():
    app = create_app()
    with app.app_context():
        rows = TranscriptSegment.query.filter(
            TranscriptSegment.end_ms < TranscriptSegment.start_ms
        ).all()
        print(f"Found {len(rows)} rows with end_ms < start_ms")
        for row in rows:
            row.end_ms = row.start_ms
        if rows:
            db.session.commit()
            print(f"Fixed {len(rows)} rows")
        else:
            print("No rows to fix")


if __name__ == "__main__":
    fix_invalid_timestamps()
