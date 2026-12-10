"""在任务 worktree 独立运行用户指定的验收命令。"""

import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sebland.proc import signal_residual_processes, terminate_process_group


@dataclass(frozen=True)
class VerifyResult:
    exit_code: int
    duration_s: float
    log_path: Path


def run_verify(
    *, worktree: Path, accept: str, log_path: Path, timeout_s: float,
    on_spawn: Callable[[int], None] | None = None,
) -> VerifyResult:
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
                if on_spawn is not None:
                    on_spawn(process.pid)
                exit_code = process.wait(timeout=timeout_s)
                signal_residual_processes(process)
            except subprocess.TimeoutExpired:
                terminate_process_group(process)
                exit_code = 124
                log.write(f"\n验收超时（{timeout_s:g} 秒）\n".encode())
            except BaseException:
                terminate_process_group(process)
                raise
        duration = time.monotonic() - started
        log.write(f"\n退出码：{exit_code}\n耗时：{duration:.3f} 秒\n".encode())
    return VerifyResult(exit_code, duration, log_path)
