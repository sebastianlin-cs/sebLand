"""对本地服务发真实 HTTP 请求，后台对话使用假 Claude。"""

import contextlib
from http.client import HTTPConnection
import json
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from sebland.chat.runner import stop
from sebland.paths import get_paths
from sebland.serve import Server


ERROR = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict", 422: "invalid"}


def wait_for(check, *, timeout=7):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    pytest.fail("后台进程未在期限内到达预期状态")


class HTTP:
    def __init__(self, hello):
        self.port = hello["port"]
        self.token = hello["token"]

    @contextlib.contextmanager
    def request(self, method, path, body=None, *, headers=None, authorized=True):
        request_headers = {"Authorization": "Bearer " + self.token} if authorized else {}
        request_headers.update(headers or {})
        conn = HTTPConnection("127.0.0.1", self.port, timeout=8)
        conn.request(method, path, json.dumps(body) if body is not None else None, request_headers)
        try:
            with conn.getresponse() as response:
                yield response
        finally:
            conn.close()

    def call(self, path, method="GET", body=None, status=200, **kwargs):
        with self.request(method, path, body, **kwargs) as response:
            raw = response.read()
            assert response.status == status, (method, path, response.status, raw)
            if not raw:
                return None
            if "application/json" not in response.headers.get("Content-Type", ""):
                return raw
            val = json.loads(raw)
            if status in ERROR:
                assert val["error"]["code"] == ERROR[status] and val["error"]["message"]
            return val

    def project(self, repo):
        project = self.call("/api/projects", "POST", {"path": str(repo)}, 201)
        return "/api/projects/" + project["id"], project

    def thread(self, project):
        return "/api/threads/" + self.call(project + "/threads", "POST", {"title": "测试"}, 201)["id"]

    def send(self, thread, text, *agents):
        result = self.call(thread + "/messages", "POST", {"text": text, "to": list(agents)}, 202)
        assert all(run["status"] == "queued" for run in result["runs"])
        return result

    def run(self, rid, status=None):
        def fetch():
            value = self.call("/api/runs/" + rid)
            return value if status is None or value["status"] == status else None
        return fetch() if status is None else wait_for(fetch)

    def stop(self, rid, status=202):
        return self.call(f"/api/runs/{rid}/stop", "POST", status=status)


@pytest.fixture
def chat_cli(tmp_path, sebland_home, monkeypatch):
    sebland_home.mkdir()
    script = tmp_path / "claude-fixture"
    source = Path(__file__).parent / "fakes" / "fake_claude_chat.py"
    script.write_text(f"#!{sys.executable}\n" + source.read_text().split("\n", 1)[1])
    script.chmod(0o755)
    (sebland_home / "config.toml").write_text(f"[claude]\nbin = {json.dumps(str(script))}\ntimeout_s = 25\n")
    logs = tmp_path / "calls"
    logs.mkdir()
    monkeypatch.setenv("SEBLAND_FAKE_CHAT_LOG", str(logs))
    monkeypatch.setenv("SEBLAND_FAKE_CHAT_SAMPLE", str(Path(__file__).parents[1] / "docs/probes/m4/claude-a1.jsonl"))
    return logs


@pytest.fixture
def http(sebland_home):
    with Server(get_paths(), poll_interval=0.03, ping_interval=0.14) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        worker.start()
        try:
            yield HTTP({"port": server.server_port, "token": server.token})
        finally:
            for marker in sebland_home.glob("projects/*/threads/*/runs/*/runner.pid"):
                with contextlib.suppress(Exception):
                    stop(marker.parent)
                wait_for(lambda: not marker.exists())
            server.stopping.set()
            server.shutdown()
            worker.join(timeout=5)


def process_server(*args):
    process = subprocess.Popen(
        [sys.executable, "-m", "sebland", "serve", *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert select.select([process.stdout], [], [], 5)[0], "握手超时"
    hello = json.loads(process.stdout.readline())
    return process, HTTP(hello)


def stop_server(process):
    process.terminate()
    try:
        remaining, stderr = process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    assert process.returncode == 0 and remaining == "", stderr


def test_handshake_security_static_and_runner_survives_sigterm(chat_cli, git_repo, sebland_home, tmp_path):
    ui = tmp_path / "ui"
    ui.mkdir()
    (ui / "index.html").write_bytes(b"fixture")
    outside = tmp_path / "outside"
    outside.write_bytes(b"private")
    (ui / "link").symlink_to(outside)
    process, client = process_server("--ui", str(ui))
    try:
        assert re.fullmatch(r"[a-f0-9]{64}", client.token)
        assert client.call("/", authorized=False) == b"fixture"
        client.call("/../outside", status=403, authorized=False)
        client.call("/%2e%2e/outside", status=403, authorized=False)
        client.call("/link", status=403, authorized=False)
        client.call("/%FF", status=400)
        client.call("/", status=403, headers={"Host": "bad.test"})
        client.call("/api/projects", status=403, headers={"Origin": "https://bad.test"})
        client.call("/api/projects", status=401, authorized=False)
        client.call("/api/projects", status=401, headers={"Authorization": "Bearer é"})
        client.call("/api/projects", headers={"Origin": f"http://127.0.0.1:{client.port}"})
        with client.request("POST", "/api/projects", headers={"Content-Length": "0", "Transfer-Encoding": "chunked"}) as response:
            assert response.status == 400 and json.load(response)["error"]["code"] == "bad_request"
        project, _ = client.project(git_repo)
        thread = client.thread(project)
        rid = client.send(thread, "hold while serve exits", "claude")["runs"][0]["id"]
        run = client.run(rid, "running")
    finally:
        stop_server(process)
    other, restarted = process_server()
    try:
        assert restarted.token != client.token
        assert restarted.run(rid)["status"] == "running"
        (chat_cli / f"{run['session']}.release").touch()
        restarted.run(rid, "done")
        for file in sebland_home.rglob("*"):
            if file.is_file():
                assert all(token.encode() not in file.read_bytes() for token in (client.token, restarted.token))
    finally:
        stop_server(other)


def agent(name, **changes):
    return {"name": name, "title": name, "instructions": "角色说明", "runtime": "claude", "access": "read", **changes}


def test_projects_threads_agents_errors_and_default_files(http, git_repo, sebland_home, tmp_path):
    assert http.call("/api/projects") == {"projects": []}
    http.call("/api/projects", "POST", {}, 400)
    http.call("/api/projects", "POST", {"path": str(tmp_path / "missing")}, 422)
    project, value = http.project(git_repo)
    assert (value["path"], value["base"], value["accept"]) == (str(git_repo), "main", None)
    alias = tmp_path / "repo-link"
    alias.symlink_to(git_repo)
    http.call("/api/projects", "POST", {"path": str(alias)}, 409)
    assert http.call(project, "PATCH", {"name": "新版", "accept": "true"})["accept"] == "true"
    http.call("/api/projects/unknown", "PATCH", {}, 404)
    for suffix in ("threads", "tasks"):
        http.call(f"/api/projects/unknown/{suffix}", status=404)
    http.call("/api/projects/unknown/threads", "POST", {}, 404)
    http.call(project + "/threads", "POST", {"mode": "bad"}, 422)
    thread = http.thread(project)
    assert http.call(thread)["workdir"] is None
    assert http.call(project + "/threads")["threads"][0]["id"] == thread.split("/")[-1]
    assert http.call(project + "/tasks") == {"tasks": []}
    http.call("/api/threads/unknown", status=404)
    assert http.call(thread, "PATCH", {"title": "修改", "mode": "worktree"})["title"] == "修改"
    http.call(thread, "PATCH", {"mode": "project"}, 409)
    http.call("/api/agents", status=401, authorized=False)
    configs = http.call("/api/agents")["agents"]
    assert [(item["name"], item["access"]) for item in configs] == [("claude", "read"), ("codex", "write")]
    assert json.loads((sebland_home / "agents/claude/.claude-plugin/plugin.json").read_text()) == {"name": "claude"}
    assert http.call(thread + "/agents/claude/reset", "POST")["agents"] == {}
    http.call(thread + "/agents/unknown/reset", "POST", status=404)
    http.call("/api/agents", "POST", agent("INVALID"), 422)
    http.call("/api/agents", "POST", agent("unsafe", extra_args=["--dangerously-skip-permissions"]), 422)
    new = http.call("/api/agents", "POST", agent("new"), 201)
    http.call("/api/agents", "POST", agent("new"), 409)
    updated = http.call("/api/agents/new", "PUT", agent("new", title="中文🌱"))
    assert updated["config_hash"] != new["config_hash"] and updated["title"] == "中文🌱"
    http.call("/api/agents/new", "PUT", agent("renamed"), 422)
    http.call("/api/agents/new", "DELETE", status=204)
    assert list((sebland_home / "agents/.trash").glob("new-*"))
    http.call("/api/agents/new", "DELETE", status=404)
    http.call(project, "DELETE", status=204)
    http.call(project, "DELETE", status=404)
    assert git_repo.is_dir()


def test_replay_sessions_cross_agent_context_and_worktree(http, chat_cli, git_repo, sebland_home):
    project, _ = http.project(git_repo)
    thread = http.thread(project)
    http.call(thread + "/messages", "POST", {}, 400)
    http.call(thread + "/messages", "POST", {"text": "无收件人", "to": []}, 422)
    error = http.call(thread + "/messages", "POST", {"text": "坏收件人", "to": ["unknown"]}, 422)
    assert "claude" in error["error"]["message"] and "codex" in error["error"]["message"]
    first = http.send(thread, "原样 @codex", "claude", "claude")
    assert len(first["runs"]) == 1
    rid = first["runs"][0]["id"]
    run = http.run(rid, "done")
    assert run["new_session"] is True and run["agent"] == "claude" and run["denials"] == []
    assert run["usage"] == {
        "models": ["claude-sonnet-5-5"], "input_tokens": 4, "output_tokens": 129,
        "cache_read_tokens": 7974, "cache_write_tokens": 4817, "reasoning_tokens": 0, "cost_usd": 0.0213634,
    }
    folder = sebland_home / "projects" / project.split("/")[-1] / "threads" / thread.split("/")[-1]
    assert (folder / "runs" / rid / "reply.md").read_text() == "M4_READ_VIOLET_128"
    assert "text_delta" in (folder / "runs" / rid / "raw.jsonl").read_text()
    history = http.call(thread + "/events")
    typed = [event["type"] for event in history["events"]]
    assert typed == [
        "thread.update", "message.user", "run.status", "run.status", "tool.start", "tool.end",
        "text.done", "message.agent", "usage", "run.status",
    ]
    assert history["events"][1]["cursor"] == first["cursor"]
    assert history["events"][4]["data"]["item"] == "toolu_M4SAMPLE0007"
    assert history["events"][6]["data"] == {"item": "msg_M4SAMPLE0028#0", "text": "M4_READ_VIOLET_128"}
    assert history["next"] == str((folder / "events.jsonl").stat().st_size)
    assert http.call(thread + "/events?after=" + first["cursor"] + "&limit=1")["events"] == history["events"][2:3]
    for endpoint in ("/events?after=invalid", "/events?after=1", "/events?limit=5001", "/stream?after=1"):
        http.call(thread + endpoint, status=422)
    http.call("/api/runs/unknown", status=404)
    http.stop(rid, 409)

    def next_run(message, name="claude"):
        result = http.run(http.send(thread, message, name)["runs"][0]["id"], "done")
        # Match the saved stdin even when a session ID is reused.
        calls = [json.loads(f.read_text()) for f in chat_cli.glob(f"{result['session']}-*.json")]
        record = next(entry for entry in calls if entry["stdin"].endswith(message))
        return result, record

    second, invocation = next_run("第二轮")
    assert second["session"] == run["session"] and not second["new_session"]
    assert invocation["stdin"] == "第二轮"
    assert invocation["argv"][-2:] == ["--resume", run["session"]]
    assert "--append-system-prompt-file" not in invocation["argv"]
    http.call("/api/agents", "POST", agent("reader"), 201)
    long, _ = next_run("long 输出", "reader")
    assert long["denials"] == [{"item": "denied", "name": "Bash", "input": {"command": "false"}}]
    _, context = next_run("跨 agent 共享上下文")
    assert "[@reader] " + "甲" * 4000 in context["stdin"] and "甲" * 4001 not in context["stdin"]
    assert str(folder / "runs" / long["id"] / "reply.md") in context["stdin"]
    assert (folder / "runs" / long["id"] / "reply.md").read_text() == "甲" * 4500
    for reason in ("reset", "config", "worktree"):
        if reason == "reset":
            http.call(thread + "/agents/claude/reset", "POST")
        elif reason == "config":
            (sebland_home / "agents/claude/instructions.md").write_text("新角色，配置变化")
            assert http.call(thread)["agents"]["claude"]["stale"]
        else:
            http.call(thread, "PATCH", {"mode": "worktree"})
        resumed, record = next_run(reason)
        assert resumed["new_session"] and "--session-id" in record["argv"] and "--append-system-prompt-file" in record["argv"]
        assert "[你] 原样 @codex" in record["stdin"] and len(record["stdin"]) <= 20_000
        assert any(e["type"] == "notice" and e["run"] == resumed["id"] for e in http.call(thread + "/events")["events"])
    assert record["cwd"] == str(sebland_home / "worktrees" / f"t-{thread.split('/')[-1]}")
    codex = http.send(thread, "M5b", "codex")["runs"][0]["id"]
    assert http.run(codex, "failed")["error"] == "Codex 的对话运行还没有实现（M5b）"


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def git_identity(repo):
    for key, value in (("user.name", "M5a Fixture"), ("user.email", "fixture@example.invalid"), ("commit.gpgsign", "false")):
        git(repo, "config", "--local", key, value)


def live(pid):
    status = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(status and not status.startswith("Z"))


def test_write_queue_stop_crash_recovery_and_diff(http, chat_cli, git_repo, sebland_home):
    git_identity(git_repo)
    tracked = git_repo / "tracked.txt"
    tracked.write_text("baseline\n")
    git(git_repo, "add", ".")
    git(git_repo, "commit", "-m", "fixture")
    tracked.write_text("was dirty before the run")
    project, _ = http.project(git_repo)
    first_thread, other_thread = http.thread(project), http.thread(project)
    for name in ("writer", "second"):
        http.call("/api/agents", "POST", agent(name, access="write"), 201)
    http.call("/api/agents", "POST", agent("reader"), 201)

    first = http.send(first_thread, "hold first", "writer")["runs"][0]["id"]
    running = http.run(first, "running")
    first_child = chat_cli / f"{running['session']}.child"
    wait_for(first_child.is_file)
    queued = http.send(other_thread, "hold queued", "second")["runs"][0]["id"]
    assert http.run(queued)["status"] == "queued"
    assert http.call(other_thread)["status"] == "running"
    http.call(other_thread, "PATCH", {"mode": "worktree"}, 409)
    http.call(other_thread + "/commit", "POST", {"message": "blocked"}, 409)
    http.call(project, "DELETE", status=409)
    reader = http.send(other_thread, "reader unaffected", "reader")["runs"][0]["id"]
    assert http.run(reader, "done")["ended_at"] and http.run(first)["status"] == "running"
    http.stop(queued)
    http.run(queued, "stopped")
    events = http.call(other_thread + "/events")["events"]
    assert [e["data"]["status"] for e in events if e["type"] == "run.status" and e["run"] == queued] == ["queued", "stopped"]

    edit = http.send(other_thread, "edit files", "second")["runs"][0]["id"]
    assert http.run(edit)["status"] == "queued"
    http.stop(first)
    stopped = http.run(first, "stopped")
    assert not live(int(first_child.read_text())) and stopped["usage"] is None
    result = http.run(edit, "done")
    assert result["changed_files"] == ["created.txt", "tracked.txt"]
    assert stopped["ended_at"] <= result["started_at"]
    writes = [e["data"] for e in http.call(other_thread + "/events")["events"] if e["type"] == "file.change"]
    assert {"path": "created.txt", "kind": "create", "outside": False} in writes
    assert any(item["outside"] and item["path"].endswith("/outside.txt") for item in writes)

    crashed = http.send(first_thread, "hold then crash", "writer")["runs"][0]["id"]
    crashed_run = http.run(crashed, "running")
    child_file = chat_cli / f"{crashed_run['session']}.child"
    wait_for(child_file.is_file)
    run_dir = next(sebland_home.glob(f"projects/*/threads/*/runs/{crashed}"))
    first_pid = json.loads((run_dir / "child.json").read_text())["pgid"]
    os.kill(json.loads((run_dir / "runner.pid").read_text())["pid"], signal.SIGKILL)
    failed = http.run(crashed, "failed")
    assert failed["error"] == "runner 意外退出"
    assert not live(first_pid) and not live(int(child_file.read_text()))
    assert any(e["run"] == crashed and e["type"] == "run.status" and e["data"]["status"] == "failed"
               for e in http.call(first_thread + "/events")["events"])
    recovered = http.send(other_thread, "after crash", "second")["runs"][0]["id"]
    http.run(recovered, "done")

    (git_repo / "tracked.txt").write_text("x" * (1024 * 1024 + 20) + "\n")
    diff = http.call(first_thread + "/diff")
    assert diff["truncated"] and len(diff["patch"].encode()) <= 1024 * 1024
    assert diff["files"] == [
        {"path": "tracked.txt", "status": "M", "additions": 1, "deletions": 1},
        {"path": "created.txt", "status": "??", "additions": 0, "deletions": 0},
    ]
    assert "created.txt" not in diff["patch"]
    # A separate staged file must not be included when paths are supplied.
    git(git_repo, "add", "created.txt")
    response = http.call(first_thread + "/commit", "POST", {"message": "部分", "paths": ["tracked.txt"]}, 201)
    assert git(git_repo, "rev-parse", "HEAD").strip() == response["sha"]
    assert git(git_repo, "show", "--format=", "--name-only", "HEAD").strip() == "tracked.txt"
    assert http.call(first_thread + "/diff")["files"][0]["path"] == "created.txt"
    http.call(first_thread + "/commit", "POST", {"message": "其余"}, 201)
    http.call(first_thread + "/commit", "POST", {"message": "无改动"}, 409)
    http.call("/api/threads/missing/diff", status=404)


def frame(response):
    fields = {}
    while True:
        raw = response.readline()
        assert raw, "SSE 提前结束"
        line = raw.decode().rstrip("\r\n")
        if not line:
            if fields:
                return fields
            continue
        if line == ": ping":
            fields["ping"] = True
        else:
            field, _, value = line.partition(": ")
            fields[field] = json.loads(value) if field == "data" else value


def frame_until(response, match, *, max_frames=150):
    for _ in range(max_frames):
        result = frame(response)
        if match(result):
            return result
    pytest.fail("SSE 没有发出预期帧")


def test_sse_live_replay_heartbeat_and_notifications(http, chat_cli, git_repo):
    project, _ = http.project(git_repo)
    thread = http.thread(project)
    http.call("/api/threads/missing/stream", status=404)
    http.call("/api/stream", status=401, authorized=False)
    with http.request("GET", "/api/stream") as global_stream:
        assert global_stream.status == 200
        assert global_stream.headers["Content-Type"] == "text/event-stream"
        assert global_stream.headers["Cache-Control"] == "no-store"
        assert frame(global_stream)["data"]["status"] == "idle"
        with http.request("GET", thread + "/stream") as stream:
            assert frame(stream) == {"ping": True}
            run = http.send(thread, "hold SSE", "claude")["runs"][0]["id"]
            real = http.run(run, "running")
            frames = []
            while True:
                evt = frame(stream)
                if evt.get("id"):
                    frames.append(evt)
                if evt.get("event") == "run.status" and evt["data"]["data"]["status"] == "running":
                    break
            assert any(item.get("event") == "message.user" for item in frames)
            cursor = frames[-1]["id"]
        with http.request("GET", thread + f"/stream?after={cursor}") as reconnected:
            (chat_cli / f"{real['session']}.release").touch()
            rest = []
            while True:
                evt = frame(reconnected)
                if evt.get("id"):
                    rest.append(evt)
                if evt.get("event") == "run.status" and evt["data"]["data"]["status"] == "done":
                    break
            assert all(int(evt["id"]) > int(cursor) for evt in rest)
            assert len({evt["id"] for evt in rest}) == len(rest)
        expected = http.call(thread + f"/events?after={cursor}")["events"]
        assert [evt["data"] for evt in rest if evt["event"] != "text.delta"] == expected
        frame_until(global_stream, lambda v: v.get("event") == "thread.status" and v["data"]["status"] == "running")
        notification = frame_until(global_stream, lambda v: v.get("event") == "notify")
        assert "运行完成" in notification["data"]["title"] and "id" not in notification
    # Replay a completed run from cursor zero without its live deltas.
    with http.request("GET", thread + "/stream?after=0") as replay:
        persisted = http.call(thread + "/events")["events"]
        assert [frame(replay)["data"] for _ in persisted] == persisted


def test_pipeline_http_actions_sse_and_interrupted_run(http, fake_cli, monkeypatch, git_repo, sebland_home):
    fake_cli()
    git_identity(git_repo)
    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "ask_once")
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "timeout")
    monkeypatch.setenv("SEBLAND_FAKE_TIMEOUT_S", "8")
    with (sebland_home / "config.toml").open("a") as config:
        config.write('\n[flow]\ndesign_gate = "always"\n')
    project, _ = http.project(git_repo)
    thread = http.thread(project)
    http.call(thread + "/messages", "POST", {"text": "/task 标题\n目标"}, 422)
    http.call(project, "PATCH", {"accept": "true"})
    http.call("/api/tasks/unknown", status=404)

    def create(title):
        result = http.call(thread + "/messages", "POST", {"text": "/task " + title + "\n多行目标\n第二行"}, 202)
        return "/api/tasks/" + result["task"]["id"], sebland_home / "tasks" / result["task"]["id"]

    def until(path, dir, **state):
        def check():
            found = http.call(path)
            return found if all(found.get(k) == v for k, v in state.items()) and not (dir / "runner.pid").exists() else None
        return wait_for(check)

    def action(path, name, body=None, status=200):
        result = http.call(f"{path}/{name}", "POST", body, status)
        if status == 409:
            assert "允许的操作" in result["error"]["message"]
        elif status == 200:
            assert "artifacts" in result and "validation_errors" in result
        return result

    with http.request("GET", thread + "/stream") as stream, http.request("GET", "/api/stream") as globals:
        assert frame(stream) == {"ping": True}
        assert frame(globals)["data"]["status"] == "idle"
        path, folder = create("任务")
        assert "## 目标\n多行目标\n第二行" in (folder / "task.md").read_text()
        until(path, folder, status="waiting_user")
        changed = frame_until(stream, lambda v: v.get("event") == "task.update" and v["data"]["status"] == "waiting_user")
        assert "id" not in changed
        notice = frame_until(globals, lambda v: v.get("event") == "notify")
        assert notice["data"]["body"] == "任务在等你"
    assert http.call(thread)["status"] == "waiting"
    action(path, "answer", {}, 400)
    action(path, "retry", {"from": "bad"}, 422)
    action(path, "approve", status=409)
    action(path, "retry", {"from": "design"}, 409)
    action(path, "run", status=409)
    action(path, "stop", status=409)
    action(path, "accept", status=409)
    action(path, "reject", status=409)
    action(path, "clean", status=409)
    assert len(action(path, "answer", {"qid": "Q1", "text": "A"})["pending_questions"]) == 1
    assert not action(path, "answer", {"qid": "Q2", "text": "继续"})["pending_questions"]
    action(path, "answer", {"qid": "Q1", "text": "A"}, 409)
    until(path, folder, status="waiting_user", gate="design_review")

    action(path, "approve")
    wait_for(lambda: (folder / "child.json").is_file() and (folder / "runner.pid").is_file())
    assert "stop" in action(path, "run", status=409)["error"]["message"]
    failed = action(path, "stop")
    assert failed["status"] == "failed" and failed["error"]["kind"] == "stopped"
    worktree = Path(failed["worktree"])
    (worktree / "discard.txt").write_text("reset this")
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "done")
    action(path, "retry", {"from": "implement", "reset": True})
    until(path, folder, status="review")
    assert not (worktree / "discard.txt").exists()
    assert action(path, "accept")["status"] == "accepted"
    assert action(path, "clean")["worktree"] is None
    assert http.call(project + "/tasks")["tasks"][0]["id"] == folder.name

    # Force a real pipeline interruption, then use the HTTP run action to resume.
    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "timeout")
    other, other_folder = create("中断后继续")
    wait_for(lambda: (other_folder / "child.json").is_file())
    os.kill(json.loads((other_folder / "runner.pid").read_text())["pid"], signal.SIGKILL)
    wait_for(lambda: http.call(other)["interrupted"])
    monkeypatch.setenv("SEBLAND_FAKE_CLAUDE_SCENARIO", "done")
    action(other, "run")
    until(other, other_folder, status="waiting_user", gate="design_review")
    action(other, "approve")
    until(other, other_folder, status="review")
    assert action(other, "reject")["status"] == "rejected"
    assert action(other, "clean", {"force": True})["worktree"] is None
