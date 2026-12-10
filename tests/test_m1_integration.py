import json
import subprocess
import sys
import time
from pathlib import Path

import pytest


@pytest.fixture
def flow(tmp_path, git_repo, sebland_home, fake_cli, monkeypatch):
    def prepare(*, accept="test -f fake_codex_change.txt", design="done", implement="done",
                gate="auto", auto_commit=True):
        fake = fake_cli()
        monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", design)
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", implement)
        config_path = sebland_home / "config.toml"
        with config_path.open("a", encoding="utf-8") as stream:
            stream.write(f'[flow]\ndesign_gate = "{gate}"\nauto_commit = {str(auto_commit).lower()}\n'
                         "[verify]\ntimeout_s = 1\n")
        command = [sys.executable, "-m", "sebland"]

        def cli(*args):
            return subprocess.run([*command, *args], cwd=tmp_path, capture_output=True, text=True, timeout=20)

        for key, value in (
            ("user.name", "Integration Fixture"), ("user.email", "integration@example.invalid"),
            ("commit.gpgsign", "false"),
        ):
            subprocess.run(["git", "-C", str(git_repo), "config", "--local", key, value], check=True)
        result = cli("new", "--repo", str(git_repo), "--title", "集成测试", "--accept", accept, "--no-edit")
        assert result.returncode == 0, result.stderr
        task_id = result.stdout.strip()
        return cli, command, task_id, sebland_home / "tasks" / task_id, fake.log
    return prepare


def _git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.mark.parametrize(("accept", "verify_code"), [
    ("test -f fake_codex_change.txt", 0), ("exit 7", 7), ("sleep 15", 124),
])
def test_full_foreground_flow_and_verification(flow, git_repo, accept, verify_code):
    cli, _, task_id, task_dir, cli_log = flow(accept=accept)
    original = _git(git_repo, "rev-parse", "main")
    result = cli("run", task_id[4:], "--fg")
    assert result.returncode == 0, result.stderr
    show = cli("show", task_id, "--json")
    assert show.returncode == 0
    state = json.loads(show.stdout)
    assert state["status"] == "review" and state["stage"] == "verify"
    assert state["verify"]["exit_code"] == verify_code
    assert state["base_sha"] == original and state["id"] == task_id
    assert state["branch"] == f"sebland/{task_id}"
    worktree = Path(state["worktree"])
    assert _git(worktree, "rev-list", "--count", f"{original}..HEAD") == "1"
    assert _git(git_repo, "rev-parse", "main") == original
    assert _git(git_repo, "status", "--porcelain") == ""
    assert _git(worktree, "status", "--porcelain") == ""
    assert "fake_codex_change.txt" in state["diffstat"]
    assert f"验收退出码：{verify_code}" in cli("show", task_id).stdout
    assert f"退出码：{verify_code}" in (task_dir / "verify.log").read_text()

    records = [json.loads(line) for line in cli_log.read_text().splitlines()]
    assert [record["agent"] for record in records] == ["claude", "codex"]
    assert [record["cwd"] for record in records] == [str(git_repo.resolve()), str(worktree)]
    assert (task_dir / "task.md").read_text() in records[0]["prompt"]
    assert (task_dir / "design.md").read_text() in records[1]["prompt"]
    assert [run["stage"] for run in state["runs"]] == ["design", "implement", "verify"]
    assert [run["exit_code"] for run in state["runs"]] == [0, 0, verify_code]
    assert all(run["n"] == 1 and run["ended_at"] for run in state["runs"])
    for stage in ("design", "implement"):
        artifacts = task_dir / "runs" / f"{stage}-1"
        assert {"prompt.md", "output.json", "stdout.log", "stderr.log"} <= {p.name for p in artifacts.iterdir()}
        payload = json.loads((artifacts / "output.json").read_text())
        assert payload["document"] == (task_dir / ("design.md" if stage == "design" else "result.md")).read_text()
    assert not (task_dir / "runs" / "verify-1" / "output.json").exists()
    events = [json.loads(line) for line in (task_dir / "events.jsonl").read_text().splitlines()]
    assert [event["data"]["run"] for event in events if event["type"] == "stage_finished"] == [
        "design-1", "implement-1", "verify-1",
    ]
    assert sum(event["type"] == "committed" for event in events) == 1
    assert cli("run", task_id, "--fg").returncode == 4


@pytest.mark.parametrize(("design", "implement", "gate", "expected", "kind"), [
    ("ask", "done", "auto", "waiting_user", None),
    ("done", "ask", "auto", "waiting_user", None),
    ("done", "done", "always", "waiting_user", None),
    ("done", "blocked", "auto", "failed", "exit"),
    ("done", "bad_json", "auto", "failed", "bad_output"),
    ("fail", "done", "auto", "failed", "exit"),
])
def test_foreground_stops_before_commit_and_verify(flow, git_repo, design, implement, gate, expected, kind):
    cli, _, task_id, task_dir, cli_log = flow(design=design, implement=implement, gate=gate)
    result = cli("run", task_id, "--fg", "--json")
    assert result.returncode == (1 if kind else 0)
    state = json.loads(result.stdout)
    assert state["status"] == expected
    assert state["verify"] == {"exit_code": None, "duration_s": None}
    assert not (task_dir / "verify.log").exists()
    agents = [json.loads(line)["agent"] for line in cli_log.read_text().splitlines()]
    assert agents == (["claude", "codex"] if design == "done" and gate == "auto" else ["claude"])
    if state["worktree"]:
        assert _git(state["worktree"], "rev-parse", "HEAD") == _git(git_repo, "rev-parse", "main")
    assert (state["error"] or {}).get("kind") == kind
    if implement == "blocked":
        assert state["error"]["message"] == "假 CLI 无法继续"
        assert state["runs"][-1]["outcome"] == "blocked" and state["runs"][-1]["exit_code"] == 0
    if design == "ask" or implement == "ask":
        assert len(state["pending_questions"]) == 2
    if gate == "always":
        assert state["gate"] == "design_review" and state["stage"] == "design" and state["worktree"] is None


@pytest.mark.parametrize(("implement", "auto_commit", "expect_changes"), [
    ("no_changes", True, False), ("done", False, True),
])
def test_show_distinguishes_no_changes_from_disabled_commit(flow, implement, auto_commit, expect_changes):
    cli, _, task_id, _, _ = flow(implement=implement, auto_commit=auto_commit, accept="true")
    assert cli("run", task_id, "--fg").returncode == 0
    state = json.loads(cli("show", task_id, "--json").stdout)
    assert state["status"] == "review"
    assert bool(state["diffstat"]) is expect_changes
    assert ("无代码改动" in cli("show", task_id).stdout) is not expect_changes
    assert _git(state["worktree"], "rev-parse", "HEAD") == state["base_sha"]


def test_running_task_rejects_second_run_without_mutating_state(flow, tmp_path, sebland_home):
    cli, command, task_id, task_dir, cli_log = flow(design="timeout")
    # 给假 Claude 设置短超时，确保第一条 run 持锁并能自行退出。
    config_file = sebland_home / "config.toml"
    config_file.write_text(config_file.read_text().replace("[claude]\n", "[claude]\ntimeout_s = 3\n", 1))
    with subprocess.Popen(
        [*command, "run", task_id, "--fg", "--json"], cwd=tmp_path,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as running:
        deadline = time.monotonic() + 2
        while not cli_log.exists() and running.poll() is None and time.monotonic() < deadline:
            time.sleep(0.025)
        assert cli_log.is_file()
        state_path = task_dir / "state.json"
        prior = state_path.read_bytes()
        concurrent = cli("run", task_id, "--fg")
        assert concurrent.returncode == 4 and "任务正在运行" in concurrent.stderr
        assert state_path.read_bytes() == prior
        stdout, stderr = running.communicate(timeout=9)
    assert running.returncode == 1, stderr
    state = json.loads(stdout)
    assert state["status"] == "failed" and state["error"]["kind"] == "timeout"


def test_background_launch_and_invalid_task_before_launch(flow):
    cli, _, task_id, task_dir, cli_log = flow()
    original = (task_dir / "state.json").read_bytes()
    task = task_dir / "task.md"
    task_text = task.read_text()
    task.write_text("\n".join(line for line in task_text.splitlines() if not line.startswith("accept:")))
    bad_task = cli("run", task_id, "--fg")
    assert bad_task.returncode == 4 and "缺少必填字段：accept" in bad_task.stderr
    assert not cli_log.exists()
    assert (task_dir / "state.json").read_bytes() == original
    task.write_text(task_text)
    started = cli("run", task_id)
    assert started.returncode == 0, started.stderr
    assert (task_dir / "runner.log").is_file()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = json.loads((task_dir / "state.json").read_text())
        if state["status"] == "review" and not (task_dir / "runner.pid").exists():
            break
        time.sleep(0.025)
    else:
        pytest.fail("后台 runner 未完成")


def test_unwritable_event_log_leaves_task_created(flow):
    cli, _, task_id, task_dir, cli_log = flow()
    events = task_dir / "events.jsonl"
    events.unlink()
    events.mkdir()
    result = cli("run", task_id, "--fg")
    assert result.returncode == 1 and "events.jsonl" in result.stderr
    assert json.loads((task_dir / "state.json").read_text())["status"] == "created"
    assert not cli_log.exists()


def test_sigint_stops_implementation_before_commit_or_verify(
    flow, git_repo, tmp_path, monkeypatch, interruptible_tree,
):
    _, command, task_id, task_dir, cli_log = flow(implement="interrupt", accept="touch verify-was-run")
    monkeypatch.setenv("SEBLAND_FAKE_TREE_SCRIPT", str(interruptible_tree.script))
    monkeypatch.setenv("SEBLAND_FAKE_TREE_READY", str(interruptible_tree.ready))
    original = _git(git_repo, "rev-parse", "main")
    result = interruptible_tree.interrupt([*command, "run", task_id, "--fg", "--json"], cwd=tmp_path)
    assert result.returncode == 130, result.stderr
    state = json.loads((task_dir / "state.json").read_text())
    assert json.loads(result.stdout) == state
    assert state["status"] == "failed" and state["stage"] == "implement"
    assert state["error"]["kind"] == "stopped" and state["error"]["run"] == "implement-1"
    assert [(run["stage"], run["exit_code"]) for run in state["runs"]] == [("design", 0), ("implement", None)]
    logs = [json.loads(line) for line in cli_log.read_text().splitlines()]
    assert [record["agent"] for record in logs] == ["claude", "codex"]
    events = [json.loads(line) for line in (task_dir / "events.jsonl").read_text().splitlines()]
    assert [event["data"] for event in events if event["type"] == "stopped"] == [state["error"]]
    assert not {"committed", "verified"}.intersection(event["type"] for event in events)
    worktree = Path(state["worktree"])
    assert _git(worktree, "rev-parse", "HEAD") == state["base_sha"] == original
    assert _git(worktree, "status", "--porcelain") == "?? fake_codex_change.txt"
    assert state["verify"]["exit_code"] is None and not (task_dir / "verify.log").exists()
    assert not (worktree / "verify-was-run").exists()
