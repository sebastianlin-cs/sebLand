"""每个测试都使用临时 home，假 CLI 不会调用真实 agent。"""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from sebland.config import load_config


@pytest.fixture(autouse=True)
def sebland_home(tmp_path, monkeypatch):
    home = tmp_path / "sebland-home"
    monkeypatch.setenv("SEBLAND_HOME", str(home))
    monkeypatch.delenv("EDITOR", raising=False)
    for key in tuple(os.environ):
        if key.startswith("SEBLAND_FAKE_") or key.startswith("GIT_"):
            monkeypatch.delenv(key, raising=False)
    return home


@pytest.fixture
def git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(repo)], check=True, capture_output=True)
    # 仅在临时测试仓库使用明确的测试身份，不改用户的 Git 配置。
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test Fixture", "-c",
         "user.email=fixture@example.invalid", "commit", "--allow-empty", "-m", "test fixture"],
        check=True, capture_output=True,
    )
    return repo


@pytest.fixture
def fake_cli(tmp_path, sebland_home, monkeypatch):
    def create(scenario="done"):
        bin_dir = tmp_path / "fake-bin"
        bin_dir.mkdir(exist_ok=True)
        for name in ("claude", "codex"):
            source = Path(__file__).parent / "fakes" / f"fake_{name}.py"
            script = bin_dir / f"fake_{name}.py"
            body = source.read_text(encoding="utf-8").split("\n", 1)[1]
            script.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
            script.chmod(0o755)
        sebland_home.mkdir(exist_ok=True)
        sebland_home.joinpath("config.toml").write_text(
            "\n".join(
                f"[{name}]\nbin = {json.dumps(str(bin_dir / f'fake_{name}.py'))}\n"
                for name in ("claude", "codex")
            ), encoding="utf-8",
        )
        log = tmp_path / "fake-cli.jsonl"
        monkeypatch.setenv("SEBLAND_FAKE_SCENARIO", scenario)
        monkeypatch.setenv("SEBLAND_FAKE_LOG", str(log))
        monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "10")
        return SimpleNamespace(config=load_config(), log=log)
    return create
