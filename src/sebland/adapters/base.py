"""适配器协议与本地 CLI 进程调用。"""

import os
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from sebland.config import Config
from sebland.proc import terminate_process_group
from sebland.schema import StageResult as StageResult

AGENT_ENV_ALLOWLIST: tuple[str, ...] = (
    "HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "SHELL", "LANG", "TERM",
    "CODEX_HOME", "CLAUDE_CONFIG_DIR",
)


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
    def run(
        self, *, cwd: Path, prompt: str, run_dir: Path, config: Config,
        on_spawn: Callable[[int], None] | None = None,
    ) -> StageResult: ...


def build_agent_env(
    passthrough: Sequence[str], *, source: Mapping[str, str] | None = None,
) -> dict[str, str]:
    if source is None:
        source = os.environ
    allowed = set(AGENT_ENV_ALLOWLIST).union(passthrough)
    return {
        key: value for key, value in source.items()
        if key in allowed or key.startswith(("LC_", "SEBLAND_FAKE_"))
    }


def run_cli(
    argv: Sequence[str], *, cwd: Path, stdin_text: str, run_dir: Path, timeout_s: float,
    env: Mapping[str, str], on_spawn: Callable[[int], None] | None = None,
) -> CLIResult:
    stdout_path, stderr_path = run_dir / "stdout.log", run_dir / "stderr.log"
    started = time.monotonic()
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        try:
            process = subprocess.Popen(
                argv, cwd=cwd, env=env, stdin=subprocess.PIPE,
                stdout=stdout, stderr=stderr, start_new_session=True,
            )
        except OSError as exc:
            raise CLIExitError(f"无法启动 {argv[0]}：{exc}", returncode=None) from exc
        with process:
            try:
                if on_spawn is not None:
                    on_spawn(process.pid)
                process.communicate(stdin_text.encode("utf-8"), timeout=timeout_s)
            except subprocess.TimeoutExpired as exc:
                terminate_process_group(process)
                raise CLITimeoutError(f"{argv[0]} 超时（{timeout_s:g} 秒）") from exc
            except BaseException:
                terminate_process_group(process)
                raise
    return CLIResult(process.returncode, time.monotonic() - started, stdout_path, stderr_path)


def reject_overrides(extra_args: Sequence[str], protected: set[str]) -> None:
    for argument in extra_args:
        option = argument.split("=", 1)[0]
        if option in protected or (
            option.startswith("-") and not option.startswith("--") and option[:2] in protected
        ):
            raise CLIExitError(f"extra_args 不可覆盖参数 {option}", returncode=None)
