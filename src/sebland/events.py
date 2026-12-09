"""追加式事件日志；状态来源仍是 state.json。"""

import json
import os
from datetime import datetime
from pathlib import Path

from sebland.lock import TaskLock

EVENT_TYPES = frozenset((
    "created", "run_started", "stage_started", "stage_finished", "question_asked",
    "answered", "approved", "failed", "retried", "stopped", "committed", "verified",
    "accepted", "rejected", "cleaned",
))


def append_event(task_dir: Path, event_type: str, data: dict, lock: TaskLock) -> None:
    lock.require(task_dir)
    if event_type not in EVENT_TYPES:
        raise ValueError(f"未知事件类型：{event_type}")
    event = {"ts": datetime.now().astimezone().isoformat(), "type": event_type, "data": data}
    line = json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
    with (task_dir / "events.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(line)
        stream.flush()
        os.fsync(stream.fileno())
