"""M5c 的 SSE 推送回归与稳态文件读取开销。"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from itertools import repeat
from pathlib import Path

import pytest

from sebland import taskops
from sebland.chat import runner, store
from sebland.chat.watch import ThreadWatch
from sebland.lock import task_lock
from sebland.paths import Paths
from sebland.serve import Server
from sebland.state import save_state, transition


PING = (None, None, None)


@pytest.fixture
def local_server(tmp_path, monkeypatch):
    paths = Paths(tmp_path / "home")
    monkeypatch.setenv("SEBLAND_HOME", str(paths.home))
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True)
    with Server(paths, ping_interval=0.1) as server:
        project = server.local.add_project({"path": str(repo)})
        project_path = server.local.store.project(project["id"])
        thread = server.local.store.create_thread(project_path, "测试", "project")
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        try:
            yield server, repo, project_path, thread
        finally:
            server.stopping.set()
            server.shutdown()
            worker.join(timeout=2)
            assert not worker.is_alive()


@contextmanager
def request(server, path, method="GET", body=None):
    connection = HTTPConnection("127.0.0.1", server.server_port, timeout=1)
    try:
        connection.request(method, path, None if body is None else json.dumps(body),
                           {"Authorization": f"Bearer {server.token}"})
        with connection.getresponse() as response:
            yield response
    finally:
        connection.close()


@contextmanager
def stream(server, path):
    with request(server, path) as response:
        assert response.status == 200
        assert response.headers["Content-Type"] == "text/event-stream"
        assert response.headers["Cache-Control"] == "no-store"
        yield response


def frame(response):
    fields = {}
    while True:
        raw = response.readline()
        assert raw, "SSE 提前结束"
        if raw == b"\n":
            return fields.get("event"), fields.get("id"), json.loads(fields.get("data", "null"))
        if not raw.startswith(b":"):
            key, value = raw.decode().rstrip("\n").split(": ", 1)
            fields[key] = value


def frame_until(response, kind, match, *, deadline):
    while time.monotonic() < deadline:
        event, cursor, data = frame(response)
        if event == kind and match(data):
            assert time.monotonic() < deadline, f"SSE 帧 {kind} 到达超时"
            return cursor, data
    pytest.fail(f"SSE 未在期限内发出 {kind}")


def event_line(kind, run=None, **data):
    return (json.dumps({"ts": "2026-12-10T12:00:00+00:00", "type": kind, "run": run,
                        "agent": "claude" if run else None, "data": data}) + "\n").encode()


@pytest.mark.parametrize("scope", ["thread", "global"])
def test_idle_poll_does_not_read_history(local_server, monkeypatch, scope):
    server, repo, project, thread = local_server
    paths = server.local.paths
    task = taskops.create(paths, repo=str(repo), title="关联任务", base="main", accept="true")
    directory = paths.task(task.id)
    with task_lock(directory) as lock:
        save_state(directory, transition(task, "running"), lock)
    log = thread / "events.jsonl"
    with log.open("wb") as history:
        for index in range(200):
            run = f"{index:012x}"
            directory = thread / "runs" / run
            directory.mkdir(parents=True)
            store.write_json(directory / "run.json", {"id": run, "status": "done", "thread": thread.name,
                                                       "agent": "claude", "error": None})
            history.write(event_line("run.status", run, status="queued"))
            history.write(event_line("text.delta", run, text="x" * 240) * (97 if index == 0 else 98))
            history.write(event_line("run.status", run, status="done"))
    store.append(thread, "task.created", task=task.id, title=task.title)

    path = (f"/api/threads/{thread.name}/stream?after={log.stat().st_size}"
            if scope == "thread" else "/api/stream")
    with stream(server, path) as response:
        if scope == "global":
            assert frame(response) == ("thread.status", None, {"thread": thread.name, "project": project.name,
                                                                "status": "idle"})
        assert frame(response) == PING
        opened = []
        original_open = Path.open

        def count_open(path, mode="r", *args, **kwargs):
            if "r" in mode and path.name in {"events.jsonl", "run.json", "thread.json", "state.json"}:
                opened.append(path)
            return original_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", count_open)
        for _ in range(3):
            assert frame(response) == PING
        assert not opened


def test_live_sse_recovers_killed_runner(local_server, tmp_path):
    server, _, project, thread = local_server
    fake = tmp_path / "claude-m5c-fixture"
    fake.write_text(f"#!{sys.executable}\n"
                    "import signal\n"
                    "signal.alarm(10)\n"
                    "print('{\"type\":\"system\",\"subtype\":\"init\"}', flush=True)\n"
                    "signal.pause()\n")
    fake.chmod(0o755)
    server.local.paths.config.write_text(f"[claude]\nbin = {json.dumps(str(fake))}\n")

    endpoint = f"/api/threads/{thread.name}"
    with stream(server, endpoint + "/stream") as chat, stream(server, "/api/stream") as sidebar:
        assert frame(chat) == PING
        assert frame(sidebar) == ("thread.status", None, {"thread": thread.name, "project": project.name,
                                                           "status": "idle"})
        deadline = time.monotonic() + 1
        cursor = store.append(thread, "thread.update", title="实时事件")
        assert frame_until(chat, "thread.update", lambda event: event["cursor"] == cursor,
                           deadline=deadline)[0] == cursor

        with request(server, endpoint + "/messages", "POST", {"text": "hold", "to": ["claude"]}) as response:
            assert response.status == 202
            run = json.load(response)["runs"][0]["id"]
        directory = thread / "runs" / run
        try:
            deadline = time.monotonic() + 3
            frame_until(chat, "run.status", lambda event: event["run"] == run and event["data"]["status"] == "running",
                        deadline=deadline)
            frame_until(sidebar, "thread.status", lambda status: status["status"] == "running", deadline=deadline)
            pid = store.read_json(directory / "runner.pid")["pid"]
            child = store.read_json(directory / "child.json")["pgid"]
            deadline = time.monotonic() + 1
            os.kill(pid, signal.SIGKILL)
            cursor, failed = frame_until(
                chat, "run.status", lambda event: event["run"] == run and event["data"]["status"] == "failed",
                deadline=deadline,
            )
            assert cursor == failed["cursor"] and failed["data"]["error"] == "runner 意外退出"
            frame_until(sidebar, "thread.status", lambda status: status["status"] == "idle", deadline=deadline)
            assert frame_until(sidebar, "notify", lambda note: note["thread"] == thread.name, deadline=deadline) == (
                None, {"thread": thread.name, "title": "@claude 运行失败", "body": "runner 意外退出"},
            )
            assert frame(sidebar) == frame(sidebar) == PING
            assert not (directory / "runner.pid").exists() and not (directory / "child.json").exists()
            status = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True).stdout.strip()
            assert not status or status.startswith("Z")
        finally:
            if (directory / "runner.pid").exists():
                try:
                    runner.stop(directory)
                except store.Problem as error:
                    assert error.status == 409
                deadline = time.monotonic() + 3
                while (directory / "runner.pid").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                assert not (directory / "runner.pid").exists()


def test_task_updates_lock_changes_and_new_threads(local_server):
    server, repo, project, thread = local_server
    paths = server.local.paths
    state = taskops.create(paths, repo=str(repo), title="关联任务", base="main", accept="true")
    directory = paths.task(state.id)
    endpoint = f"/api/threads/{thread.name}/stream"
    with stream(server, endpoint) as chat, stream(server, "/api/stream") as sidebar:
        assert frame(chat) == PING
        assert frame(sidebar)[2]["status"] == "idle"
        with task_lock(directory) as lock:
            state = transition(state, "running")
            save_state(directory, state, lock)
            state_file = directory / "state.json"
            original = state_file.stat()
            store.append(thread, "task.created", task=state.id, title=state.title)
            cursor, running = frame_until(chat, "task.update", lambda task: task["status"] == "running",
                                          deadline=time.monotonic() + 1)
            assert cursor is None and running["interrupted"] is False
        cursor, interrupted = frame_until(chat, "task.update", lambda task: task["interrupted"],
                                          deadline=time.monotonic() + 1)
        assert cursor is None and interrupted == {**running, "interrupted": True}
        assert state_file.stat().st_mtime_ns == original.st_mtime_ns

        with task_lock(directory) as lock:
            save_state(directory, transition(state, "waiting_user"), lock)
        deadline = time.monotonic() + 1
        cursor, waiting = frame_until(chat, "task.update", lambda task: task["status"] == "waiting_user",
                                      deadline=deadline)
        assert cursor is None and waiting["interrupted"] is False
        frame_until(sidebar, "thread.status", lambda status: status["status"] == "waiting", deadline=deadline)
        assert frame_until(sidebar, "notify", lambda note: note["thread"] == thread.name, deadline=deadline) == (
            None, {"thread": thread.name, "title": state.title, "body": "任务在等你"},
        )
        with request(server, f"/api/tasks/{state.id}") as response:
            assert response.status == 200 and json.load(response) == waiting

        with request(server, f"/api/projects/{project.name}/threads", "POST", {"title": "新会话"}) as response:
            assert response.status == 201
            new = json.load(response)
        assert frame_until(sidebar, "thread.status", lambda status: status["thread"] == new["id"],
                           deadline=time.monotonic() + 1) == (
            None, {"thread": new["id"], "project": project.name, "status": "idle"},
        )


def test_global_completions_are_notified_once(local_server, monkeypatch):
    server, _, _, thread = local_server
    monkeypatch.setattr(server, "tick", lambda: repeat(True))
    old = {"id": "0" * 12, "agent": "claude"}
    store.append(thread, "run.status", run=old, status="done")
    with closing(server.global_stream()) as sidebar:
        assert next(sidebar).startswith(b"event: thread.status\n")
        assert next(sidebar) == b": ping\n\n"
        new = {"id": "1" * 12, "agent": "claude"}
        store.append(thread, "run.status", run=new, status="queued")
        store.append(thread, "run.status", run=new, status="done")
        assert next(sidebar).startswith(b"event: notify\n")
        assert next(sidebar) == next(sidebar) == b": ping\n\n"

        # run.json can become terminal before the corresponding log entry is visible.
        later = {"id": "2" * 12, "agent": "claude", "status": "failed", "error": "测试"}
        directory = thread / "runs" / later["id"]
        directory.mkdir(parents=True)
        store.write_json(directory / "run.json", later)
        store.append(thread, "run.status", run=later, status="queued")
        assert next(sidebar).startswith(b"event: notify\n")
        store.append(thread, "run.status", run=later, status="failed", error=later["error"])
        assert next(sidebar) == next(sidebar) == b": ping\n\n"


def test_watch_reads_complete_lines_and_rebuilds_after_truncation(tmp_path):
    paths = Paths(tmp_path)
    watch = ThreadWatch(tmp_path, paths)
    log = tmp_path / "events.jsonl"
    store.append(tmp_path, "task.created", task="261210-01", title="旧任务")
    active = event_line("run.status", "a" * 12, status="queued")
    with log.open("ab") as history:
        history.write(active[:-1])
    assert [event["type"] for event in watch.new_events()] == ["task.created"]
    assert list(watch.new_events()) == []
    with log.open("ab") as history:
        history.write(b"\n")
    assert [event["type"] for event in watch.new_events()] == ["run.status"]
    assert watch.active_runs == {"a" * 12}
    log.write_bytes(event_line("thread.update", title="重写"))
    assert [event["type"] for event in watch.new_events()] == ["thread.update"]
    assert not watch.active_runs and not watch.tasks
