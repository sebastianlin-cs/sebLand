"""在任务 worktree 独立运行用户指定的验收命令。"""

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class VerifyResult:
    exit_code: int
    duration_s: float
    log_path: Path


def _terminate_group(process: subprocess.Popen, *, grace_s: float = 10.0) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            process.poll()
            try:
                os.killpg(process.pid, 0)
            except PermissionError:
                # macOS 可能在进程组消失的瞬间短暂返回 EPERM，继续确认组是否消失。
                pass
            time.sleep(0.025)
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        process.wait()


def run_verify(*, worktree: Path, accept: str, log_path: Path, timeout_s: float) -> VerifyResult:
    started = time.monotonic()
    timestamp = datetime.now().astimezone().isoformat()
    with log_path.open("wb") as log:
        log.write(f"命令：{accept}\n开始时间：{timestamp}\n\n".encode())
        log.flush()
        try:
            process = subprocess.Popen(
                ["/bin/sh", "-c", accept], cwd=worktree, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        except OSError as exc:
            log.write(f"启动失败：{exc}\n".encode(errors="replace"))
            raise
        with process:
            try:
                exit_code = process.wait(timeout=timeout_s)
            except subprocess.TimeoutExpired:
                _terminate_group(process)
                exit_code = 124
                log.write(f"\n验收超时（{timeout_s:g} 秒）\n".encode())
            except BaseException:
                _terminate_group(process)
                raise
        duration = time.monotonic() - started
        log.write(f"\n退出码：{exit_code}\n耗时：{duration:.3f} 秒\n".encode())
    return VerifyResult(exit_code, duration, log_path)
