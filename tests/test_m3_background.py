import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from sebland import background
from sebland.background import runner_marker_is_active
from sebland.lock import task_lock
from sebland.state import load_state, save_state, transition


def _wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not (result := predicate()):
        if time.monotonic() >= deadline:
            pytest.fail(f"等待测试状态超时：{predicate}")
        time.sleep(0.02)
    return result


def _active_pid(path):
    try:
        with path.open(encoding="utf-8") as marker:
            if runner_marker_is_active(marker, path):
                return json.load(marker)["pid"]
    except FileNotFoundError:
        pass
    return None


@pytest.fixture
def m3(tmp_path, git_repo, sebland_home, fake_cli, monkeypatch):
    fake_cli()
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "1.2")
    config = sebland_home / "config.toml"
    with config.open("a", encoding="utf-8") as stream:
        stream.write('\n[flow]\ndesign_gate = "auto"\nauto_commit = true\n')
    for key, value in (
        ("user.name", "M3 Fixture"), ("user.email", "m3-fixture@example.invalid"), ("commit.gpgsign", "false"),
    ):
        subprocess.run(["git", "-C", str(git_repo), "config", "--local", key, value], check=True)
    command = [sys.executable, "-m", "sebland"]
    tasks = []

    def cli(*args):
        return subprocess.run([*command, *args], cwd=tmp_path, capture_output=True, text=True, timeout=8)

    def new(accept="test -f fake_codex_change.txt"):
        result = cli("new", "--repo", str(git_repo), "--title", "M3", "--accept", accept, "--no-edit")
        assert result.returncode == 0, result.stderr
        task_id = result.stdout.strip()
        directory = sebland_home / "tasks" / task_id
        task = SimpleNamespace(
            id=task_id, directory=directory, pid_path=directory / "runner.pid", child=directory / "child.json",
            call=lambda action, *args: cli(action, task_id, *args), state=lambda: load_state(directory),
        )
        tasks.append(task)
        return task

    yield SimpleNamespace(cli=cli, new=new, command=command, config=config, cwd=tmp_path)
    for task in tasks:
        if _active_pid(task.pid_path):
            task.call("stop")


def _start(task, action="run", *args):
    started = time.monotonic()
    result = task.call(action, *args)
    assert "已在后台运行" in result.stdout and result.returncode == 0, result
    assert f"sebland logs {task.id} -f" in result.stdout
    assert time.monotonic() - started < 3
    assert _active_pid(task.pid_path)
    return result


def _finished(task, status="review"):
    _wait_for(lambda: task.state().status == status and not task.pid_path.exists())
    assert not task.child.exists()


def _events(task):
    return [json.loads(line) for line in (task.directory / "events.jsonl").read_text().splitlines()]


def _implementation_times(task):
    return [
        datetime.fromisoformat(event["ts"]) for event in _events(task)
        if event["type"] in {"stage_started", "stage_finished"} and event["data"]["stage"] == "implement"
    ]


def test_parallel_runs_overlap_and_keep_distinct_artifacts(m3, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    a, b = m3.new(), m3.new()
    _start(a)
    _start(b)
    assert (a.directory / "runner.log").is_file()
    duplicate = a.call("run")
    assert duplicate.returncode == 4 and "任务正在运行" in duplicate.stderr
    for task in (a, b):
        _finished(task)
        state = task.state()
        assert state.branch == f"sebland/{task.id}"
        assert (Path(state.worktree) / "fake_codex_change.txt").is_file()
        assert (task.directory / "runs" / "implement-1" / "stdout.log").is_file()
        assert sum(event["type"] == "run_started" for event in _events(task)) == 1
    a_start, a_end = _implementation_times(a)
    b_start, b_end = _implementation_times(b)
    assert max(a_start, b_start) < min(a_end, b_end)
    assert a.state().worktree != b.state().worktree


def test_stop_only_stops_the_selected_background_task(m3, monkeypatch):
    release = m3.cwd / "release-b"
    a = m3.new()
    b = m3.new(f"until test -f '{release}'; do sleep 0.025; done")
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "8")
    _start(a)
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "done")
    _start(b)
    try:
        _wait_for(lambda: a.child.exists() and a.state().stage == "implement")
        group = json.loads(a.child.read_text())["pgid"]
        assert a.call("stop").returncode == 0
        _finished(a, "failed")
        assert a.state().error["kind"] == "stopped"
        with pytest.raises(ProcessLookupError):
            os.getpgid(group)
        assert _active_pid(b.pid_path)
    finally:
        release.touch()
    _finished(b)


def test_stale_marker_does_not_hide_startup_failure(m3):
    task = m3.new()
    task.pid_path.write_text(json.dumps({"pid": os.getpid()}))
    events = task.directory / "events.jsonl"
    events.unlink()
    events.mkdir()
    failed = task.call("run")
    assert failed.returncode == 1 and "后台 runner 启动失败" in failed.stderr
    assert "events.jsonl" in failed.stderr and "已在后台运行" not in failed.stdout
    assert task.state().status == "created" and _active_pid(task.pid_path) is None


def test_killed_runner_is_interrupted_and_recovers_its_child_group(m3, interruptible_tree, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "interrupt")
    monkeypatch.setenv("SEBLAND_FAKE_TREE_SCRIPT", str(interruptible_tree.script))
    monkeypatch.setenv("SEBLAND_FAKE_TREE_READY", str(interruptible_tree.ready))
    task = m3.new()
    _start(task)
    _wait_for(lambda: interruptible_tree.ready.is_file() and task.child.is_file())
    runner = _active_pid(task.pid_path)
    group, grandchild = map(int, interruptible_tree.ready.read_text().split())
    assert json.loads(task.child.read_text())["pgid"] == group
    try:
        running = json.loads(task.call("show", "--json").stdout)
        assert running["status"] == "running" and running["interrupted"] is False
        os.kill(runner, signal.SIGKILL)
        _wait_for(lambda: not _active_pid(task.pid_path))
        assert json.loads(task.pid_path.read_text()) == {"pid": runner}
        assert os.getpgid(grandchild) == group
        for cli in (lambda *args: m3.cli("ls", *args), lambda *args: task.call("show", *args)):
            assert "中断" in cli().stdout
            data = json.loads(cli("--json").stdout)
            state = data[0] if isinstance(data, list) else data
            assert state["status"] == "running" and state["interrupted"] is True
        assert "interrupted" not in json.loads((task.directory / "state.json").read_text())

        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
        monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "0.35")
        _start(task)
        assert _active_pid(task.pid_path) != runner
        for pid in (group, grandchild):
            with pytest.raises(ProcessLookupError):
                os.getpgid(pid)
        _finished(task)
        assert [(run["stage"], run["outcome"]) for run in task.state().runs] == [
            ("design", "done"), ("implement", "interrupted"), ("implement", "done"), ("verify", "review"),
        ]
    finally:
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_mismatched_child_start_time_leaves_group_alive(m3, monkeypatch):
    task = m3.new()
    with task_lock(task.directory) as lock:
        save_state(task.directory, transition(task.state(), "running", stage="design"), lock)
    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "0.25")
    with subprocess.Popen(["sleep", "15"], start_new_session=True) as child:
        try:
            task.child.write_text(json.dumps({"pgid": child.pid, "started": "invalid start time"}))
            _start(task)
            assert child.poll() is None
            assert f"可能有残留进程（进程组 {child.pid}）" in (task.directory / "runner.log").read_text()
            _finished(task)
        finally:
            child.terminate()


def test_launch_session_hangup_does_not_reach_runner(m3, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "0.35")
    task = m3.new()
    ready = m3.cwd / "launcher-ready"
    starter = """
import signal
import sys
from pathlib import Path
from sebland.cli import main

code = main(["run", sys.argv[1]])
if code:
    sys.exit(code)
Path(sys.argv[2]).touch()
signal.pause()
"""
    with subprocess.Popen(
        [sys.executable, "-u", "-c", starter, task.id, str(ready)], cwd=m3.cwd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    ) as launcher:
        try:
            _wait_for(lambda: ready.is_file() or launcher.poll() is not None)
            assert ready.is_file() and _active_pid(task.pid_path)
            os.killpg(launcher.pid, signal.SIGHUP)
            out, err = launcher.communicate(timeout=3)
            assert launcher.returncode == -signal.SIGHUP and "已在后台运行" in out, err
            _finished(task)
        finally:
            if launcher.poll() is None:
                launcher.kill()


def test_logs_switch_stages_and_drain_verify_before_exit(m3, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "0.5")
    verify_release = m3.cwd / "verify-release"
    task = m3.new(
        f"printf 'verify-live\\n'; until test -f '{verify_release}'; do sleep 0.025; done; printf 'verify-last\\n'"
    )
    _start(task)
    _wait_for(lambda: task.state().stage == "implement" and task.child.is_file())
    with subprocess.Popen(
        [*m3.command, "logs", task.id, "-f"], cwd=m3.cwd, text=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    ) as follower:
        try:
            log = task.directory / "verify.log"
            _wait_for(lambda: log.is_file() and "\nverify-live\n" in log.read_text())
            current = task.call("logs")
            assert current.returncode == 0 and "\nverify-live\n" in current.stdout
            assert "thread.started" not in current.stdout
            verify_release.touch()
            out, err = follower.communicate(timeout=4)
            assert follower.returncode == 0, err
            assert out.index("thread.started") < out.index("\nverify-live\n") < out.index("\nverify-last\n")
            assert out.count("\nverify-live\n") == 1 and out.rstrip().endswith(f"{task.id} 待验收")
            assert task.call("logs").stdout == log.read_text()
            _finished(task)
        finally:
            verify_release.touch()
            if follower.poll() is None:
                follower.kill()


def test_answer_approve_and_retry_continue_in_background(m3, monkeypatch):
    m3.config.write_text(m3.config.read_text().replace('design_gate = "auto"', 'design_gate = "always"'))
    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "ask_once")
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "0.25")
    task = m3.new("sleep 0.25")
    assert task.call("run", "--fg").returncode == 0
    assert task.call("answer", "Q1", "B").returncode == 0
    assert task.state().status == "waiting_user" and not task.pid_path.exists()

    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "timeout")
    _start(task, "answer", "Q2", "完成回答")
    _finished(task, "waiting_user")
    assert task.state().gate == "design_review"
    _start(task, "approve")
    _finished(task)
    _start(task, "retry", "--from", "verify")
    _finished(task)
    assert task.state().runs[-1]["n"] == 2


def test_internal_runner_is_hidden_and_retries_short_lock(m3):
    assert "_runner" not in m3.cli("--help").stdout
    task = m3.new()
    with task_lock(task.directory):
        runner = subprocess.Popen([*m3.command, "_runner", task.id], cwd=m3.cwd)
        time.sleep(0.2)
        assert runner.poll() is None and task.state().status == "created"
    try:
        assert runner.wait(timeout=5) == 0
    finally:
        if runner.poll() is None:
            runner.kill()
            runner.wait(timeout=3)
    _finished(task)


def test_background_helper_works_without_caffeinate(tmp_path, monkeypatch):
    monkeypatch.setattr(background.shutil, "which", lambda _: None)
    log, marker = tmp_path / "runner.log", tmp_path / "runner.pid"
    assert background.start_background(
        [sys.executable, "-c", "print('finished')"], log_path=log, pid_path=marker,
    ) is False
    assert "找不到 caffeinate" in log.read_text() and "finished" in log.read_text()
