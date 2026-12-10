"""清理以 start_new_session 启动的子进程组。"""

import os
import signal
import time
from subprocess import Popen, run


def signal_residual_processes(process: Popen) -> None:
    """验收 shell 已结束，只给它留下的进程组发一次 SIGTERM。"""
    try:
        os.killpg(process.pid, signal.SIGTERM)
        deadline = time.monotonic() + 1.0
        while time.monotonic() < deadline:
            try:
                os.killpg(process.pid, 0)
            except PermissionError:
                # macOS 在进程组消失时可能短暂返回 EPERM。
                pass
            time.sleep(0.025)
    except (ProcessLookupError, PermissionError):
        # 只剩僵尸进程的组在 macOS 上可能返回 EPERM。保留已取得的验收结果。
        pass


def terminate_process_group(process: Popen, *, grace_s: float = 10.0) -> None:
    try:
        _terminate_group(process.pid, grace_s=grace_s, process=process)
    finally:
        process.wait()


def terminate_process_group_by_id(group: int, *, grace_s: float = 10.0) -> None:
    """终止已核对身份的残留进程组，其组长不是当前进程的子进程。"""
    try:
        _terminate_group(group, grace_s=grace_s)
    except PermissionError:
        if _group_has_live_processes(group):
            raise


def _group_has_live_processes(group: int) -> bool:
    # macOS 上，组里只剩僵尸进程时 killpg 可能返回 EPERM。
    processes = run(["ps", "-ax", "-o", "pgid=,stat="], capture_output=True, text=True, check=False)
    if processes.returncode:
        return True
    for line in processes.stdout.splitlines():
        pgid, status = line.split()
        if pgid == str(group) and not status.startswith("Z"):
            return True
    return False


def _terminate_group(group: int, *, grace_s: float, process: Popen | None = None) -> None:
    try:
        try:
            os.killpg(group, signal.SIGTERM)
        except PermissionError:
            if process is None:
                raise
            if process.poll() is not None:
                return
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            # 回收 leader，但继续检查同组的其他进程。
            if process is not None:
                process.poll()
            try:
                os.killpg(group, 0)
            except PermissionError:
                # macOS 可在组消失的瞬间返回 EPERM，继续探测。
                if process is None and not _group_has_live_processes(group):
                    return
            time.sleep(min(0.025, max(0, deadline - time.monotonic())))
        try:
            os.killpg(group, signal.SIGKILL)
        except PermissionError:
            # 组无法接收信号时，仍可直接清理存活的直属子进程。
            if process is None:
                raise
            if process.poll() is None:
                process.kill()
    except ProcessLookupError:
        pass
