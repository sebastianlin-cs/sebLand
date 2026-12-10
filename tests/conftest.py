"""每个测试都使用临时 home，假 CLI 不会调用真实 agent。"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from textwrap import dedent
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


@pytest.fixture
def interruptible_tree(tmp_path):
    script = tmp_path / "process_tree.py"
    ready = tmp_path / "process_tree.ready"
    script.write_text(dedent("""\
        import os
        import signal
        import sys
        from pathlib import Path

        ready = Path(sys.argv[1])
        leader = os.getpid()
        signal.signal(signal.SIGTERM, lambda *_: None)
        child = os.fork()
        if child == 0:
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            signal.alarm(30)
            temporary = ready.with_suffix(".tmp")
            temporary.write_text(f"{leader} {os.getpid()}")
            temporary.replace(ready)
            while True:
                signal.pause()
        os.waitpid(child, 0)
        """), encoding="utf-8")

    def alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def interrupt(command, *, cwd):
        process = subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        group = None
        pids = ()
        try:
            deadline = time.monotonic() + 5
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            assert ready.is_file(), f"进程树未就绪，外层进程退出码：{process.poll()}"
            pids = tuple(map(int, ready.read_text().split()))
            leader, grandchild = pids
            assert os.getpgid(leader) == os.getpgid(grandchild) == leader
            group = leader
            process.send_signal(signal.SIGINT)
            stdout, stderr = process.communicate(timeout=13)
            deadline = time.monotonic() + 1
            while any(map(alive, pids)) and time.monotonic() < deadline:
                time.sleep(0.02)
            assert not any(map(alive, pids)), f"进程组仍有残留：{pids}"
            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        finally:
            if group is not None and any(map(alive, pids)):
                try:
                    os.killpg(group, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            if process.poll() is None:
                process.kill()
                process.communicate()

    return SimpleNamespace(script=script, ready=ready, interrupt=interrupt)


@pytest.fixture
def m2_flow(tmp_path, git_repo, sebland_home, fake_cli, monkeypatch):
    from sebland.cli import main

    def prepare(*, design="done", implement="done", gate="auto", accept="true", auto_commit=True):
        fake = fake_cli()
        monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", design)
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", implement)
        config_path = sebland_home / "config.toml"
        with config_path.open("a", encoding="utf-8") as stream:
            stream.write(f'\n[flow]\ndesign_gate = "{gate}"\nauto_commit = {str(auto_commit).lower()}\n')
        for role in ("AUTHOR", "COMMITTER"):
            monkeypatch.setenv(f"GIT_{role}_NAME", "M2 Fixture")
            monkeypatch.setenv(f"GIT_{role}_EMAIL", "m2-fixture@example.invalid")
        subprocess.run(["git", "-C", str(git_repo), "config", "--local", "commit.gpgsign", "false"], check=True)
        assert main(["new", "--repo", str(git_repo), "--accept", accept, "--no-edit"]) == 0
        directory = next((sebland_home / "tasks").iterdir())
        return SimpleNamespace(
            id=directory.name, directory=directory, log=fake.log, repo=git_repo,
            worktree=sebland_home / "worktrees" / directory.name,
            cli=[sys.executable, "-m", "sebland"],
            call=lambda action, *args: main([action, directory.name, *args]),
            state=lambda: json.loads((directory / "state.json").read_text()),
            events=lambda: [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()],
            agents=lambda: [json.loads(line) for line in fake.log.read_text().splitlines()] if fake.log.exists() else [],
        )
    return prepare


@pytest.fixture
def codex_app_server(tmp_path, sebland_home, monkeypatch):
    def create(*, scenario="", timeout=8):
        repo = Path(__file__).parents[1]
        script = tmp_path / "m5b-fake-app-server"
        source = repo / "tests/fakes/fake_codex_app_server.py"
        script.write_text(f"#!{sys.executable}\n" + source.read_text().split("\n", 1)[1])
        script.chmod(0o755)
        sebland_home.mkdir(exist_ok=True)
        with (sebland_home / "config.toml").open("a") as config:
            config.write(f"\n[codex]\nbin = {json.dumps(str(script))}\ntimeout_s = {timeout}\n")
        logs = tmp_path / "codex-calls"
        logs.mkdir()
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_LOG", str(logs))
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SAMPLE", str(repo / "docs/probes/m4b/codex-app-server-d4.jsonl"))
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", scenario)
        return logs
    return create


@pytest.fixture(autouse=True)
def codex_replay_for_m5a(request):
    if request.node.name == "test_replay_sessions_cross_agent_context_and_worktree":
        request.getfixturevalue("chat_cli")
        request.getfixturevalue("codex_app_server")()
