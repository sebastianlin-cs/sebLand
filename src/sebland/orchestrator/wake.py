"""启动处理会话中控事件的后台进程。"""

import sys
from pathlib import Path

from sebland.background import start_background
from sebland.paths import Paths


def wake(paths: Paths, thread_dir: Path) -> None:
    directory = thread_dir / "orchestrator"
    directory.mkdir(exist_ok=True)
    start_background(
        [sys.executable, "-m", "sebland", "_orchestrate", thread_dir.name],
        log_path=directory / "turn.log", pid_path=directory / "turn.pid",
    )
