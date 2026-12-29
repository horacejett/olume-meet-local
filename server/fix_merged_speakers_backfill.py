"""一次性脚本：把已经合并（``meeting_speakers.merged_into_speaker_id`` 非空）的发言人，
回填到对应 ``transcript_segments`` 行上。

背景：旧版 ``_resolve_canonical_speakers`` 在合并 canonical speaker 后只更新了
当前批次的内存数据，未把 ``speaker_id == drop_id`` 的历史 transcript 行同步到
``keep`` 上。结果是前端会议详情仍能看到已被识破的占位"发言人B"等标签
（详见 m_128 故障记录）。新版已在实时链路里 backfill，此脚本用于清理历史数据。

使用：
    cd server && source venv/bin/activate
    python fix_merged_speakers_backfill.py            # 修全部会议
    python fix_merged_speakers_backfill.py 128        # 只修 meeting_id=128
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import create_app
from extensions import db
from models.meeting_speaker import MeetingSpeaker
from models.transcript_segment import TranscriptSegment


def backfill(meeting_id: int | None = None) -> None:
    query = MeetingSpeaker.query.filter(MeetingSpeaker.merged_into_speaker_id.isnot(None))
    if meeting_id is not None:
        query = query.filter_by(meeting_id=meeting_id)
    drops = query.all()
    if not drops:
        print("没有需要回填的合并发言人记录")
        return

    # 解析每个 drop → keep 的映射（按 meeting 分组，避免跨会议串）
    by_meeting: dict[int, list[MeetingSpeaker]] = {}
    for sp in drops:
        by_meeting.setdefault(int(sp.meeting_id), []).append(sp)

    total_changed = 0
    for mid, drop_list in by_meeting.items():
        # 这个会议下所有 keep 的 (id, display_name)
        keep_rows = MeetingSpeaker.query.filter_by(meeting_id=mid).filter(
            MeetingSpeaker.merged_into_speaker_id.is_(None)
        ).all()
        keep_map = {sp.speaker_id: sp for sp in keep_rows}

        for drop in drop_list:
            keep = keep_map.get(drop.merged_into_speaker_id)
            if keep is None:
                print(
                    f"[meeting={mid}] drop={drop.speaker_id} 的目标 keep={drop.merged_into_speaker_id} 不存在，跳过"
                )
                continue
            rows = TranscriptSegment.query.filter_by(
                meeting_id=mid, speaker_id=drop.speaker_id
            ).all()
            if not rows:
                continue
            for row in rows:
                row.speaker_id = keep.speaker_id
                row.speaker = keep.display_name
            total_changed += len(rows)
            print(
                f"[meeting={mid}] {drop.speaker_id}({drop.display_name}) → "
                f"{keep.speaker_id}({keep.display_name}): {len(rows)} 行"
            )

    if total_changed:
        db.session.commit()
        print(f"完成：共回填 {total_changed} 行 transcript_segments")
    else:
        print("没有 transcript_segments 需要更新")


if __name__ == "__main__":
    target = None
    if len(sys.argv) > 1:
        try:
            target = int(sys.argv[1])
        except ValueError:
            print(f"usage: {sys.argv[0]} [meeting_id]")
            sys.exit(2)

    app = create_app()
    with app.app_context():
        backfill(target)
