"""适配器协议与本地 CLI 进程调用。"""

import os
import signal
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sebland.config import Config
from sebland.schema import StageResult as StageResult


@dataclass(frozen=True)
class CLIResult:
    returncode: int
    duration_s: float
    stdout_path: Path
    stderr_path: Path


class CLIExitError(RuntimeError):
    def __init__(self, message: str, *, returncode: int | None):
        super().__init__(message)
        self.returncode = returncode


class CLITimeoutError(TimeoutError):
    pass


class Adapter(Protocol):
    def run(self, *, cwd: Path, prompt: str, run_dir: Path, config: Config) -> StageResult: ...


def _agent_environment() -> dict[str, str]:
    session_keys = {
        "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
        "CODEX_CI", "CODEX_SESSION_ID", "CODEX_SHELL", "CODEX_THREAD_ID",
        "CODEX_PERMISSION_PROFILE", "CODEX_VERSION",
    }
    session_prefixes = (
        "CODEX_APP_", "CODEX_INTERNAL_", "CODEX_TOOL_", "CODEX_SAGE_", "CODEX_TASK_WORKSPACE_",
    )
    return {
        key: value for key, value in os.environ.items()
        if key not in session_keys and not key.startswith(session_prefixes)
    }


def _terminate_group(process: subprocess.Popen, *, grace_s: float = 10.0) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            process.poll()
            os.killpg(process.pid, 0)
            time.sleep(0.025)
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        process.wait()


def run_cli(
    argv: Sequence[str], *, cwd: Path, stdin_text: str, run_dir: Path, timeout_s: float
) -> CLIResult:
    stdout_path, stderr_path = run_dir / "stdout.log", run_dir / "stderr.log"
    started = time.monotonic()
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        try:
            process = subprocess.Popen(
                argv, cwd=cwd, env=_agent_environment(), stdin=subprocess.PIPE,
                stdout=stdout, stderr=stderr, start_new_session=True,
            )
        except OSError as exc:
            raise CLIExitError(f"无法启动 {argv[0]}：{exc}", returncode=None) from exc
        with process:
            try:
                process.communicate(stdin_text.encode("utf-8"), timeout=timeout_s)
            except subprocess.TimeoutExpired as exc:
                _terminate_group(process)
                raise CLITimeoutError(f"{argv[0]} 超时（{timeout_s:g} 秒）") from exc
            except BaseException:
                _terminate_group(process)
                raise
    return CLIResult(process.returncode, time.monotonic() - started, stdout_path, stderr_path)


def reject_overrides(extra_args: Sequence[str], protected: set[str]) -> None:
    for argument in extra_args:
        option = argument.split("=", 1)[0]
        if option in protected or (
            option.startswith("-") and not option.startswith("--") and option[:2] in protected
        ):
            raise CLIExitError(f"extra_args 不可覆盖参数 {option}", returncode=None)
