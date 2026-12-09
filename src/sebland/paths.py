"""统一解析本机数据目录；不在导入时创建目录。"""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    home: Path

    @property
    def config(self) -> Path:
        return self.home / "config.toml"

    @property
    def tasks(self) -> Path:
        return self.home / "tasks"

    @property
    def worktrees(self) -> Path:
        return self.home / "worktrees"

    def task(self, task_id: str) -> Path:
        return self.tasks / task_id


def get_paths() -> Paths:
    value = os.environ.get("SEBLAND_HOME")
    home = Path(value).expanduser() if value else Path.home() / ".sebland"
    return Paths(home.resolve())
