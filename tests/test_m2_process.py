import errno
import json
import os
import shlex
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from textwrap import dedent
from unittest.mock import Mock

import pytest

from sebland.cli import _stop
from sebland.gitops import ensure_worktree
from sebland.lock import task_lock
from sebland.proc import terminate_process_group
from sebland.state import load_state, save_state, transition
from sebland.verify import run_verify


def _wait_for(predicate, *, seconds=5):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            pytest.fail("等待测试进程状态超时")
        time.sleep(0.02)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _signal_group(pid, sig):
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass


@contextmanager
def _slow_implementation(task, tree, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_TREE_SCRIPT", str(tree.script))
    monkeypatch.setenv("SEBLAND_FAKE_TREE_READY", str(tree.ready))
    process = subprocess.Popen(
        [*task.cli, "run", task.id, "--fg", "--json"], cwd=task.repo,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        _wait_for(lambda: tree.ready.exists() or process.poll() is not None)
        assert tree.ready.is_file(), process.communicate(timeout=1)
        leader, grandchild = map(int, tree.ready.read_text().split())
        assert os.getpgid(leader) == os.getpgid(grandchild) == leader
        yield process, leader, grandchild
    finally:
        if tree.ready.is_file():
            leader, grandchild = map(int, tree.ready.read_text().split())
            if _alive(leader) or _alive(grandchild):
                _signal_group(leader, signal.SIGKILL)
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=3)


def test_stop_cleans_up_tree_and_locked_commands_fail(m2_flow, interruptible_tree, monkeypatch, capsys):
    task = m2_flow(implement="interrupt")
    with _slow_implementation(task, interruptible_tree, monkeypatch) as (runner, leader, grandchild):
        before = task.state()
        assert json.loads((task.directory / "runner.pid").read_text()) == {"pid": runner.pid}
        for args in (
            ("answer", "Q1", "B"), ("approve",), ("retry", "--from", "design"), ("accept",),
            ("reject",), ("clean",),
        ):
            assert task.call(*args) == 4
        assert task.state() == before
        assert task.call("stop") == 0
        with task_lock(task.directory):
            pass
        assert "失败" in capsys.readouterr().out
        stdout, stderr = runner.communicate(timeout=5)
        assert runner.returncode == 143, stderr
        state = task.state()
        assert json.loads(stdout) == state
        assert state["status"] == "failed" and state["error"]["kind"] == "stopped"
        assert state["error"]["run"] == "implement-1"
        assert {"stopped", "failed"}.issubset(event["type"] for event in task.events())
        assert not {"committed", "verified"}.intersection(event["type"] for event in task.events())
        _wait_for(lambda: not _alive(leader) and not _alive(grandchild), seconds=2)
        assert not (task.directory / "runner.pid").exists()
        with task_lock(task.directory):
            pass
        assert task.call("stop") == 4


def test_sigkill_interruption_can_resume_same_implementation(m2_flow, interruptible_tree, monkeypatch, capsys):
    task = m2_flow(implement="interrupt")
    info = ensure_worktree(repo=task.repo, base="main", task_id=task.id, path=task.worktree)
    (task.directory / "design.md").write_text("已完成设计")
    with task_lock(task.directory) as lock:
        state = load_state(task.directory)
        state.status, state.stage = "running", "implement"
        state.worktree, state.base_sha = str(info.path), info.base_sha
        save_state(task.directory, state, lock)
    with _slow_implementation(task, interruptible_tree, monkeypatch) as (runner, leader, grandchild):
        initial = task.state()
        runner.kill()
        runner.wait(timeout=5)
        assert runner.returncode == -signal.SIGKILL
        # M2 不接管 SIGKILL 时已脱离 runner 的子进程组。
        _signal_group(leader, signal.SIGTERM)
        _wait_for(lambda: not _alive(leader) and not _alive(grandchild), seconds=4)
        assert (task.directory / "runner.pid").is_file()
        assert task.call("stop") == 4
        assert "任务已中断" in capsys.readouterr().err
        monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "done")
        assert task.call("run", "--fg") == 0
    resumed = task.state()
    assert resumed["status"] == "review"
    assert resumed["base_sha"] == initial["base_sha"] and resumed["worktree"] == initial["worktree"]
    runs = resumed["runs"]
    assert [item["stage"] for item in runs] == ["implement", "implement", "verify"]
    assert runs[0]["outcome"] == "interrupted" and runs[0]["ended_at"]
    assert runs[1]["n"] == 2 and runs[1]["outcome"] == "done"
    assert [record["agent"] for record in task.agents()] == ["codex", "codex"]
    assert not (task.directory / "runner.pid").exists()


def test_stop_timeout_kills_only_the_unresponsive_runner(m2_flow, capsys):
    task = m2_flow()
    with task_lock(task.directory) as lock:
        state = transition(load_state(task.directory), "running", stage="design")
        save_state(task.directory, state, lock)
    fixture = dedent("""\
        import signal
        import sys
        from pathlib import Path
        from sebland.lock import task_lock
        from sebland.runner import _runner_pid

        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        directory = Path(sys.argv[1])
        with task_lock(directory), _runner_pid(directory):
            signal.alarm(10)
            while True:
                signal.pause()
        """)
    runner = subprocess.Popen([sys.executable, "-c", fixture, str(task.directory)], cwd=task.repo)
    before = task.state()
    try:
        _wait_for(lambda: (task.directory / "runner.pid").exists() or runner.poll() is not None)
        assert runner.poll() is None
        assert _stop(task.directory, timeout_s=0.15, poll_s=0.025) == 1
        assert "已强制结束" in capsys.readouterr().err
        assert runner.wait(timeout=2) == -signal.SIGKILL
    finally:
        if runner.poll() is None:
            runner.kill()
        runner.wait(timeout=3)
    assert task.state() == before
    with task_lock(task.directory):
        pass


def test_stop_does_not_signal_stale_pid_when_another_command_holds_lock(m2_flow, monkeypatch):
    task = m2_flow()
    (task.directory / "runner.pid").write_text(json.dumps({"pid": os.getpid()}))
    monkeypatch.setattr(os, "kill", lambda *_: pytest.fail("旧 PID 文件不应触发信号"))
    with task_lock(task.directory):
        assert task.call("stop") == 4


def test_successful_verify_terminates_background_process(tmp_path):
    ready = tmp_path / "background.pid"
    program = tmp_path / "background.py"
    program.write_text(dedent("""\
        import os
        import signal
        import sys
        from pathlib import Path

        ready = Path(sys.argv[1])
        temporary = ready.with_suffix(".tmp")
        temporary.write_text(str(os.getpid()))
        temporary.replace(ready)
        signal.alarm(15)
        while True:
            signal.pause()
        """))
    command = shlex.join([sys.executable, str(program), str(ready)])
    accept = f"{command} & while [ ! -f {shlex.quote(str(ready))} ]; do sleep 0.01; done"
    try:
        result = run_verify(worktree=tmp_path, accept=accept, log_path=tmp_path / "verify.log", timeout_s=3)
        assert result.exit_code == 0 and ready.is_file()
        assert not _alive(int(ready.read_text()))
    finally:
        if ready.is_file():
            pid = int(ready.read_text())
            if _alive(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass


def test_verify_preserves_exit_code_when_first_residual_signal_gets_eperm(tmp_path, monkeypatch):
    signals = []

    def killpg(_group, sig):
        signals.append(sig)
        raise PermissionError(errno.EPERM, "cannot signal zombie process group")

    monkeypatch.setattr("sebland.proc.os.killpg", killpg)
    log_path = tmp_path / "verify.log"
    result = run_verify(worktree=tmp_path, accept="exit 7", log_path=log_path, timeout_s=3)
    assert result.exit_code == 7
    assert "退出码：7" in log_path.read_text()
    assert signals == [signal.SIGTERM]


@pytest.mark.parametrize("leader_alive", [False, True])
def test_group_cancellation_handles_eperm_on_first_signal(monkeypatch, leader_alive):
    process = Mock(pid=12345)
    process.poll.return_value = None if leader_alive else 0
    killpg = Mock(side_effect=PermissionError(errno.EPERM, "group cannot receive signals"))
    monkeypatch.setattr("sebland.proc.os.killpg", killpg)

    terminate_process_group(process, grace_s=0)

    signals = [call.args[1] for call in killpg.call_args_list]
    if leader_alive:
        assert signals == [signal.SIGTERM, signal.SIGKILL]
        process.kill.assert_called_once_with()
    else:
        assert signals == [signal.SIGTERM]
        process.kill.assert_not_called()
    process.wait.assert_called_once_with()
