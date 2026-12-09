"""使用目录创建的原子性分配任务编号。"""

import re
from datetime import date
from pathlib import Path

TASK_ID = re.compile(r"\d{6}-\d{2}\Z")


def allocate_id(tasks_dir: Path, *, today: date | None = None) -> str:
    tasks_dir.mkdir(parents=True, exist_ok=True)
    prefix = (today if today is not None else date.today()).strftime("%y%m%d")
    for sequence in range(1, 100):
        task_id = f"{prefix}-{sequence:02d}"
        try:
            (tasks_dir / task_id).mkdir()
        except FileExistsError:
            continue
        return task_id
    raise ValueError("当日两位任务编号已用尽（01–99）")


def list_task_ids(tasks_dir: Path) -> list[str]:
    if not tasks_dir.exists():
        return []
    return sorted(path.name for path in tasks_dir.iterdir() if path.is_dir() and TASK_ID.fullmatch(path.name))


def resolve_id(tasks_dir: Path, query: str) -> str:
    matches = [
        task_id for task_id in list_task_ids(tasks_dir)
        if query and (task_id.startswith(query) or task_id.endswith(query))
    ]
    if not matches:
        raise LookupError(f"任务不存在：{query}")
    if len(matches) > 1:
        raise LookupError(f"任务编号有歧义：{query}；匹配：{'、'.join(matches)}")
    return matches[0]
