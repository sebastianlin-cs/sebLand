import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime

import pytest

from sebland import state as state_module
from sebland.events import append_event
from sebland.lock import TaskLockedError, task_lock
from sebland.state import State, load_state, save_state, transition


@pytest.fixture
def task_dir(sebland_home):
    directory = sebland_home / "tasks" / "261209-01"
    directory.mkdir(parents=True)
    return directory


def initial_state(task_dir):
    return State.new(task_dir.name, title="测试", repo="/tmp/repo")


def test_state_round_trip_and_created_event(task_dir):
    state = initial_state(task_dir)
    with task_lock(task_dir) as lock:
        save_state(task_dir, state, lock)
        append_event(task_dir, "created", {"id": state.id}, lock)
        append_event(task_dir, "run_started", {}, lock)
    assert load_state(task_dir) == state
    assert state.runs == [] and state.branch == "sebland/261209-01"
    assert state.verify == {"exit_code": None, "duration_s": None}
    assert datetime.fromisoformat(state.created_at).utcoffset() is not None
    events = [json.loads(line) for line in (task_dir / "events.jsonl").read_text().splitlines()]
    assert [event["type"] for event in events] == ["created", "run_started"]
    assert events[0]["data"] == {"id": state.id}
    assert datetime.fromisoformat(events[0]["ts"]).utcoffset() is not None


def test_only_matching_active_lock_can_write(task_dir, tmp_path):
    state = initial_state(task_dir)
    inactive = task_lock(task_dir)
    with pytest.raises(RuntimeError, match="必须持有"):
        save_state(task_dir, state, inactive)
    with task_lock(tmp_path) as wrong_lock:
        with pytest.raises(RuntimeError, match="必须持有"):
            save_state(task_dir, state, wrong_lock)
    with task_lock(task_dir) as lock:
        save_state(task_dir, state, lock)
    with pytest.raises(RuntimeError, match="必须持有"):
        append_event(task_dir, "created", {}, lock)


@pytest.mark.parametrize("failure", ["dump", "fsync", "replace"])
def test_failed_atomic_write_preserves_old_state(task_dir, monkeypatch, failure):
    original = initial_state(task_dir)
    with task_lock(task_dir) as lock:
        save_state(task_dir, original, lock)
        def fail(*args, **kwargs):
            if failure == "dump":
                args[1].write('{"partially_written":')
            raise OSError("injected write failure")
        if failure == "dump":
            monkeypatch.setattr(state_module.json, "dump", fail)
        else:
            monkeypatch.setattr(state_module.os, failure, fail)
        with pytest.raises(OSError, match="injected"):
            save_state(task_dir, replace(original, title="new"), lock)
    assert load_state(task_dir) == original
    assert not (task_dir / "state.json.tmp").exists()


def test_second_lock_fails_immediately(task_dir):
    with task_lock(task_dir):
        with pytest.raises(TaskLockedError, match="任务正在运行"):
            with task_lock(task_dir):
                pytest.fail("不应拿到第二把锁")
    with task_lock(task_dir):
        pass


def test_lock_is_released_when_process_exits_without_cleanup(task_dir):
    code = """import os, sys
from pathlib import Path
from sebland.lock import task_lock
lock = task_lock(Path(sys.argv[1]))
lock.__enter__()
print('locked', flush=True)
sys.stdin.readline()
os._exit(0)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(task_dir)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        assert process.stdout.readline().strip() == "locked"
        with pytest.raises(TaskLockedError):
            with task_lock(task_dir):
                pytest.fail("子进程仍持锁")
        process.communicate("exit\n", timeout=5)
        assert process.returncode == 0
        with task_lock(task_dir):
            pass
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()


def test_state_machine_allows_stage_progression_and_review(task_dir):
    created = initial_state(task_dir)
    design = transition(created, "running")
    implement = transition(design, "running", stage="implement")
    verify = transition(implement, "running", stage="verify")
    review = transition(verify, "review")
    assert transition(review, "accepted").status == "accepted"
    assert transition(review, "rejected").status == "rejected"
    assert transition(review, "running", stage="implement").stage == "implement"
    assert created.status == "created"


def test_state_machine_questions_gate_failure_and_retry(task_dir):
    running = transition(initial_state(task_dir), "running")
    waiting = transition(running, "waiting_user")
    assert transition(waiting, "running").stage == "design"
    waiting.gate = "design_review"
    approved = transition(waiting, "running", stage="implement")
    assert approved.stage == "implement" and approved.gate is None
    failed = transition(approved, "failed")
    assert transition(failed, "running", stage="design").status == "running"


def test_illegal_transition_lists_allowed_states(task_dir):
    with pytest.raises(ValueError, match="允许：running/design"):
        transition(initial_state(task_dir), "accepted")
    accepted = replace(initial_state(task_dir), status="accepted", stage="verify")
    with pytest.raises(ValueError, match="终态"):
        transition(accepted, "running", stage="design")


@pytest.mark.parametrize("changes", [
    {"status": "unknown"}, {"created_at": "2026-12-09T12:00:00"},
    {"schema": True}, {"verify": {}}, {"stage": "implement"},
])
def test_invalid_state_is_rejected_before_writing(task_dir, changes):
    with task_lock(task_dir) as lock:
        with pytest.raises(ValueError):
            save_state(task_dir, replace(initial_state(task_dir), **changes), lock)
    assert not (task_dir / "state.json").exists()
