"""保存每题的回答，供重跑阶段时读取。"""

from datetime import datetime
from pathlib import Path

from sebland.lock import TaskLock


def append_answer(
    task_dir: Path, *, task_id: str, stage: str, question: dict,
    answer: str, lock: TaskLock, now: datetime | None = None,
) -> None:
    lock.require(task_dir)
    timestamp = (now if now is not None else datetime.now().astimezone()).strftime("%Y-%m-%d %H:%M")
    with (task_dir / "answers.md").open("a", encoding="utf-8") as stream:
        stream.write(
            f"### {task_id} · {stage} · {question['id']}（{timestamp}）\n"
            f"**问**：{question['question']}\n**答**：{answer}\n\n"
        )


def read_answers(task_dir: Path) -> str:
    try:
        with (task_dir / "answers.md").open(encoding="utf-8", newline="") as stream:
            return stream.read()
    except FileNotFoundError:
        return ""
