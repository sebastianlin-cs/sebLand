"""任务级非阻塞 flock；文件存在不代表锁仍被持有。"""

import fcntl
from pathlib import Path
from typing import TextIO


class TaskLockedError(ValueError):
    pass


class TaskLock:
    def __init__(self, task_dir: Path):
        self.task_dir = task_dir.resolve()
        self._stream: TextIO | None = None

    def __enter__(self) -> "TaskLock":
        if self._stream is not None:
            raise RuntimeError("不能重复进入同一个锁对象")
        stream = (self.task_dir / ".lock").open("a", encoding="utf-8")
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            stream.close()
            raise TaskLockedError("任务正在运行") from exc
        except BaseException:
            stream.close()
            raise
        self._stream = stream
        return self

    def require(self, task_dir: Path) -> None:
        if self._stream is None or self.task_dir != task_dir.resolve():
            raise RuntimeError("写入任务数据必须持有该任务的锁")

    def __exit__(self, exc_type, exc, traceback) -> None:
        if self._stream is not None:
            try:
                fcntl.flock(self._stream.fileno(), fcntl.LOCK_UN)
            finally:
                self._stream.close()
                self._stream = None


def task_lock(task_dir: Path) -> TaskLock:
    return TaskLock(task_dir)
