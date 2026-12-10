"""启动独立会话中的 runner，并等待它发布持锁的 PID 文件。"""

import fcntl
import json
import os
import shutil
import subprocess
import time
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO


class BackgroundStartError(RuntimeError):
    def __init__(self, message: str, tail: str, *, exit_code: int = 1):
        super().__init__(message)
        self.tail = tail
        self.exit_code = exit_code


def runner_marker_is_active(marker: TextIO, path: Path) -> bool:
    try:
        if not os.path.samestat(os.fstat(marker.fileno()), path.lstat()):
            return False
        fcntl.flock(marker.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    fcntl.flock(marker.fileno(), fcntl.LOCK_UN)
    return False


def _owns_marker(pid_path: Path, group: int) -> bool:
    try:
        with pid_path.open(encoding="utf-8") as marker:
            if not runner_marker_is_active(marker, pid_path):
                return False
            entry = json.load(marker)
            pid = entry.get("pid") if isinstance(entry, dict) else None
            # 同时启动时，不能把另一个进程发布的标记当成本次启动成功。
            return type(pid) is int and 1 < pid < 2**31 and os.getpgid(pid) == group
    except (FileNotFoundError, ProcessLookupError, ValueError):
        return False


def start_background(command: Sequence[str], *, log_path: Path, pid_path: Path) -> bool:
    """返回时 runner 已就绪（True）或已正常退出（False）；最多等待 3 秒。"""
    caffeinate = shutil.which("caffeinate")
    argv = [caffeinate, "-i", *command] if caffeinate else command
    with log_path.open("ab") as log:
        log_offset = log.tell()
        if not caffeinate:
            log.write("警告：找不到 caffeinate，后台运行期间系统仍可能进入空闲睡眠。\n".encode())
            log.flush()
        try:
            process = subprocess.Popen(
                argv, start_new_session=True, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            log.write(f"无法启动 runner：{exc}\n".encode(errors="replace"))
            process = None

    returncode = None
    if process is not None:
        deadline = time.monotonic() + 3.0
        while True:
            if _owns_marker(pid_path, process.pid):
                return True
            returncode = process.poll()
            if returncode == 0:
                return False
            remaining = deadline - time.monotonic()
            if returncode is not None or remaining <= 0:
                break
            time.sleep(min(0.05, remaining))

    with log_path.open("rb") as log:
        end = log.seek(0, os.SEEK_END)
        log.seek(max(log_offset, end - 8192))
        tail = b"".join(deque(log, maxlen=6)).decode(errors="replace").rstrip()
    if process is not None and returncode is None:
        raise BackgroundStartError("等待后台 runner 就绪超时，可用 show 查看状态", tail)
    raise BackgroundStartError("后台 runner 启动失败", tail, exit_code=4 if returncode == 4 else 1)
