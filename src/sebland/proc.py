"""清理以 start_new_session 启动的子进程组。"""

import os
import signal
import time
from subprocess import Popen


def terminate_process_group(process: Popen, *, grace_s: float = 10.0) -> None:
    group = process.pid
    try:
        os.killpg(group, signal.SIGTERM)
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            # 回收 leader，但继续检查同组的其他进程。
            process.poll()
            try:
                os.killpg(group, 0)
            except PermissionError:
                # macOS 可在组消失的瞬间返回 EPERM，继续探测。
                pass
            time.sleep(min(0.025, max(0, deadline - time.monotonic())))
        os.killpg(group, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        process.wait()
