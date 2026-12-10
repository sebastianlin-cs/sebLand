"""Run conversation acceptance cases through the same HTTP API as the desktop."""

import json
import subprocess
from pathlib import Path

import pytest

from sebland.chat.codex import CodexEvents
from test_m5a_serve import agent, chat_cli, http, wait_for  # Existing HTTP and Claude fixtures.


SAMPLE_USAGE = {
    "models": ["gpt-6.2-sol"], "input_tokens": 17_578, "cache_read_tokens": 76_544,
    "output_tokens": 256, "reasoning_tokens": 0,
}


def folder(home, thread):
    return next(home.glob(f"projects/*/threads/{Path(thread).name}"))


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def calls(log):
    return [lines(path) for path in sorted(log.glob("*.jsonl"))]


def last_call(log, prompt):
    return next(call for call in calls(log) if any(
        row.get("frame", {}).get("method") == "turn/start"
        and row["frame"]["params"]["input"][0]["text"].endswith(prompt) for row in call
    ))


def run_id(http, thread, text, name="codex"):
    return http.send(thread, text, name)["runs"][0]["id"]


def events(http, thread, rid):
    return [(event["type"], event["data"]) for event in http.call(thread + "/events")["events"] if event["run"] == rid]


def assert_exited(pid):
    def gone():
        states = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        return not states.stdout.strip()
    wait_for(gone, timeout=5)


def test_d4_replay_and_session_transitions(http, git_repo, sebland_home, codex_app_server, monkeypatch):
    log = codex_app_server()
    monkeypatch.setenv("M5B_PASSTHROUGH", "per-agent")
    project, _ = http.project(git_repo)
    thread = http.thread(project)
    http.call("/api/agents")
    http.call("/api/agents/codex", "PUT", {
        **agent("codex"), "runtime": "codex", "access": "write", "instructions": "角色",
        "model": "gpt-6.2-sol", "extra_args": ["-c", "features.plugins=false", "--disable", "example"],
        "env_passthrough": ["M5B_PASSTHROUGH"],
    })
    skills = sebland_home / "agents/codex/skills/example"
    skills.mkdir(parents=True)
    (skills / "SKILL.md").write_text("skill")
    directory = folder(sebland_home, thread)

    rid = run_id(http, thread, "回放 D4")
    run = http.run(rid, "done")
    call = last_call(log, "回放 D4")
    assert call[0]["argv"] == ["app-server", "--listen", "stdio://", "-c", 'approval_policy="never"',
                               "-c", 'sandbox_mode="read-only"', "-c", "features.plugins=false", "--disable", "example"]
    assert call[0]["cwd"] == str(git_repo.resolve()) and call[0]["passed"] == "per-agent"
    rpc = [row["frame"] for row in call[1:]]
    assert [frame["method"] for frame in rpc] == [
        "initialize", "initialized", "skills/extraRoots/set", "thread/start", "turn/start",
    ]
    assert rpc[0]["params"]["capabilities"] == {"experimentalApi": True}
    assert rpc[2]["params"] == {"extraRoots": [str(skills.parent)]}
    assert rpc[3]["params"] == {
        "approvalPolicy": "never", "sandbox": "workspace-write", "model": "gpt-6.2-sol",
        "developerInstructions": "角色", "ephemeral": False,
    }
    assert rpc[-1]["params"]["input"] == [{"type": "text", "text": "回放 D4", "text_elements": []}]
    raw = lines(directory / "runs" / rid / "raw.jsonl")
    assert [row["rpc"] for row in raw if row["direction"] == "client_to_server"] == rpc
    assert any(row["direction"] == "server_to_client" and row["rpc"].get("method") == "turn/completed" for row in raw)
    mapped = [(event["type"], event["data"]) for event in lines(directory / "events.jsonl") if event["run"] == rid]
    assert ("run.status", {"status": "running", "session": run["session"], "new_session": True, "model": "gpt-6.2-sol"}) in mapped
    assert {kind for kind, _ in mapped} >= {"text.delta", "text.done", "tool.start", "tool.end", "file.change", "usage"}
    assert ("file.change", {"path": "arithmetic.py", "kind": "edit", "outside": False}) in mapped
    command = next(data for kind, data in mapped if kind == "tool.start" and data["name"] == "commandExecution")
    assert command["input"]["cwd"] == str(git_repo.resolve())
    assert any(kind == "tool.end" and data["item"] == command["item"] and data["output"]["exitCode"] == 0 for kind, data in mapped)
    reply = (directory / "runs" / rid / "reply.md").read_text()
    assert "ROLE-M4B-FIR-720" in reply
    assert ("message.agent", {"text": reply, "truncated": False}) in mapped
    assert run["changed_files"] == ["arithmetic.py"] and run["usage"] == SAMPLE_USAGE

    resumed = http.run(run_id(http, thread, "接着运行"), "done")
    call = last_call(log, "接着运行")
    assert call[3]["frame"]["params"] == {"extraRoots": [str(skills.parent)]}
    assert call[4]["frame"]["params"] == {
        "threadId": run["session"], "excludeTurns": True, "sandbox": "workspace-write", "approvalPolicy": "never",
    }
    assert call[4]["frame"]["method"] == "thread/resume"
    assert resumed["session"] == run["session"] and not resumed["new_session"]
    assert resumed["usage"] == SAMPLE_USAGE
    sessions = {resumed["session"]}
    for reason in ("reset", "config", "worktree"):
        if reason == "reset":
            http.call(thread + "/agents/codex/reset", "POST")
        elif reason == "config":
            (skills / "SKILL.md").write_text("new skill")
        else:
            http.call(thread, "PATCH", {"mode": "worktree"})
        rid = run_id(http, thread, "desktop gate " + reason)
        wait_for(lambda: any(kind == "file.change" for kind, _ in events(http, thread, rid)))
        info = json.loads((directory / "thread.json").read_text())["agents"]["codex"]
        assert info["usage_base"] == 0
        (log / "desktop.release").touch()
        result = http.run(rid, "done")
        (log / "desktop.release").unlink()
        assert result["new_session"] and result["session"] not in sessions
        assert any(kind == "notice" for kind, _ in events(http, thread, rid))
        assert last_call(log, reason)[4]["frame"]["method"] == "thread/start"
        sessions.add(result["session"])


def test_stop_and_usage_accounting(http, git_repo, codex_app_server):
    log = codex_app_server()
    thread = http.thread(http.project(git_repo)[0])
    first = http.run(run_id(http, thread, "第一轮"), "done")
    for prompt in ("codex hold", "codex hold unresponsive"):
        rid = run_id(http, thread, prompt)
        wait_for(lambda: any(kind == "tool.start" for kind, _ in events(http, thread, rid)))
        http.stop(rid)
        stopped = http.run(rid, "stopped")
        assert stopped["usage"] is None and stopped["session"] == first["session"]
        assert not {"usage", "message.agent", "tool.end"} & {kind for kind, _ in events(http, thread, rid)}
        call = last_call(log, prompt)
        interrupt = next(row["frame"] for row in call if row.get("frame", {}).get("method") == "turn/interrupt")
        assert interrupt["params"]["threadId"] == first["session"] and interrupt["params"]["turnId"]
        assert_exited(call[0]["pid"])
        assert_exited(next(row["descendant"] for row in call if "descendant" in row))
        if prompt.endswith("unresponsive"):
            sent = next(row["interrupt_at"] for row in call if "interrupt_at" in row)
            term = next(row["sigterm_at"] for row in call if "sigterm_at" in row)
            assert 1.85 <= term - sent < 4
        else:
            assert not any("sigterm_at" in row for row in call)
        http.stop(rid, 409)
    failed = http.run(run_id(http, thread, "codex failed"), "failed")
    assert failed["error"] == "fixture turn error"
    assert failed["usage"] == {**SAMPLE_USAGE, "input_tokens": SAMPLE_USAGE["input_tokens"] + 34}
    assert http.run(run_id(http, thread, "失败后的下一轮"), "done")["usage"] == SAMPLE_USAGE


@pytest.mark.parametrize(("scenario", "detail"), [
    ("early-eof", "退出码 0，没有成功的 turn/completed：fixture diagnostic from stderr"),
    ("bad-cwd", "工作目录不符，预期"),
    ("bad-sandbox", "预期 workspaceWrite，实际 dangerFullAccess"),
])
def test_process_failures(http, git_repo, codex_app_server, scenario, detail):
    log = codex_app_server(scenario=scenario)
    thread = http.thread(http.project(git_repo)[0])
    result = http.run(run_id(http, thread, "fixture failure"), "failed")
    assert detail in result["error"] and result["usage"] is None
    call, = calls(log)
    assert_exited(call[0]["pid"])
    if scenario != "early-eof":
        assert not any(row.get("frame", {}).get("method") == "turn/start" for row in call)


def test_partially_reported_command_is_reaped_after_early_eof(http, git_repo, codex_app_server):
    log = codex_app_server(scenario="orphan-eof")
    thread = http.thread(http.project(git_repo)[0])
    rid = run_id(http, thread, "crash after starting a detached command")
    wait_for(lambda: any(kind == "tool.start" for kind, _ in events(http, thread, rid)))
    (log / "crash.release").touch()
    assert "退出码 0" in http.run(rid, "failed")["error"]
    call, = calls(log)
    assert_exited(call[0]["pid"])
    assert_exited(next(row["descendant"] for row in call if "descendant" in row))


def test_timeout_interrupts_before_reporting_failure(http, git_repo, codex_app_server):
    log = codex_app_server(timeout=1)
    thread = http.thread(http.project(git_repo)[0])
    result = http.run(run_id(http, thread, "codex hold timeout"), "failed")
    assert result["error"] == "Codex 超时（1 秒）"
    assert result["usage"]["input_tokens"] == 17
    call = last_call(log, "timeout")
    assert any(row.get("frame", {}).get("method") == "turn/interrupt" for row in call)
    assert_exited(call[0]["pid"])
    assert_exited(next(row["descendant"] for row in call if "descendant" in row))


def test_server_requests_keep_ids_and_emit_denials(http, git_repo, codex_app_server):
    log = codex_app_server(scenario="requests")
    thread = http.thread(http.project(git_repo)[0])
    rid = run_id(http, thread, "requests")
    result = http.run(rid, "done")
    assert result["denials"] == [
        {"item": "approval-1", "name": "commandExecution", "input": {"reason": "fixture"}},
        {"item": "approval-2", "name": "fileChange", "input": {"reason": "fixture"}},
    ]
    responses = [row["frame"] for row in last_call(log, "requests")[6:]]
    assert responses[:2] == [
        {"id": 1, "result": {"decision": "decline"}},
        {"id": "server-2", "result": {"decision": "decline"}},
    ]
    assert responses[2]["id"] == 3 and responses[2]["error"]["code"] == -32601
    assert sum(kind == "notice" for kind, _ in events(http, thread, rid)) == 3


def test_cross_runtime_write_lock_and_queued_stop(http, chat_cli, git_repo, codex_app_server):
    log = codex_app_server()
    http.call("/api/agents")
    http.call("/api/agents", "POST", {**agent("writer"), "access": "write"}, 201)
    project, _ = http.project(git_repo)
    threads = [http.thread(project) for _ in range(4)]
    codex_id = run_id(http, threads[0], "codex hold release")
    wait_for(lambda: any(kind == "tool.start" for kind, _ in events(http, threads[0], codex_id)))
    queued = run_id(http, threads[1], "排队时取消", "writer")
    assert http.run(queued)["status"] == "queued"
    http.stop(queued)
    http.run(queued, "stopped")
    assert [data["status"] for kind, data in events(http, threads[1], queued) if kind == "run.status"] == ["queued", "stopped"]
    writer = run_id(http, threads[2], "后来的写者", "writer")
    reader = run_id(http, threads[3], "可并行只读", "claude")
    http.run(reader, "done")
    assert http.run(writer)["status"] == "queued"
    (log / "hold.release").touch()
    codex_run = http.run(codex_id, "done")
    writer_run = http.run(writer, "done")
    reader_run = http.run(reader, "done")
    assert codex_run["started_at"] < reader_run["started_at"] < reader_run["ended_at"] < codex_run["ended_at"]
    assert codex_run["ended_at"] <= writer_run["started_at"]
    assert_exited(next(row["descendant"] for row in last_call(log, "release") if "descendant" in row))


def test_extra_args_and_disk_rejection(http, git_repo, sebland_home, codex_app_server, chat_cli):
    log = codex_app_server()
    shared = ["--dangerously-no", "--allow-dangerously-no=yes", "arbitrary=danger-full-access"]
    claude = [
        "--session-id", "--resume", "-r", "--continue", "-c", "--fork-session", "--no-session-persistence",
        "--output-format", "--input-format", "--json-schema", "--permission-mode", "--allowedTools",
        "--allowed-tools", "--plugin-dir", "--append-system-prompt", "--append-system-prompt-file",
        "--setting-sources", "--strict-mcp-config", "--ignore-user-config",
    ]
    codex = ["--listen", "--stdio", "--ws-token", "--startup-sign-out", "--print-startup-config"]
    for runtime, flags in (("claude", claude), ("codex", codex)):
        for flag in [*shared, *flags, *[flag + "=value" for flag in flags if flag.startswith("--")]]:
            result = http.call("/api/agents", "POST", {
                **agent("illegal"), "runtime": runtime, "extra_args": [flag],
            }, 422)
            assert flag in result["error"]["message"]
    for key in ("approval_policy", "sandbox_mode"):
        value = f'{key}="blocked"'
        for args in (["-c", value], ["-c" + value], ["--config", value], ["--config=" + value], ["-c=" + value]):
            result = http.call("/api/agents", "POST", {
                **agent("illegal"), "runtime": "codex", "extra_args": args,
            }, 422)
            assert value in result["error"]["message"]
    project, _ = http.project(git_repo)
    thread = http.thread(project)
    http.call("/api/agents")
    for runtime, flag in (("codex", "--startup-sign-out"), ("claude", "--permission-mode")):
        config = sebland_home / "agents" / runtime / "agent.toml"
        config.write_text(config.read_text().replace("extra_args = []", f'extra_args = ["{flag}"]'))
        result = http.run(run_id(http, thread, "bad on disk", runtime), "failed")
        assert flag in result["error"] and not result["started_at"]
    assert not calls(log) and not list(chat_cli.glob("*.json"))


def test_claude_only_emits_successful_writes(http, chat_cli, git_repo):
    thread = http.thread(http.project(git_repo)[0])
    http.call("/api/agents", "POST", {**agent("writer"), "access": "write"}, 201)
    rid = run_id(http, thread, "rejected write", "writer")
    http.run(rid, "done")
    mapped = events(http, thread, rid)
    write_event = ("file.change", {"path": "success.txt", "kind": "create", "outside": False})
    assert [(kind, data) for kind, data in mapped if kind in {"notice", "file.change"}] == [write_event]
    assert mapped.index(write_event) > next(index for index, (kind, data) in enumerate(mapped)
                                            if kind == "tool.end" and data["item"] == "created")


def test_codex_renames_failed_tools_and_bounded_payloads(tmp_path):
    mapped = []
    adapter = CodexEvents(tmp_path, lambda event, **data: mapped.append((event, data)))
    adapter.thread_id, adapter.turn_id = "thread", "turn"
    header = {"threadId": "thread", "turnId": "turn"}
    outside = tmp_path.parent / "elsewhere"
    item = {"type": "fileChange", "id": "move", "status": "completed", "changes": [
        {"path": "old", "kind": {"type": "update", "move_path": str(outside)}},
    ]}
    adapter.feed("item/completed", {**header, "item": item})
    assert mapped[1:3] == [
        ("file.change", {"path": "old", "kind": "delete", "outside": False}),
        ("file.change", {"path": str(outside), "kind": "create", "outside": True}),
    ]
    assert mapped[3][0] == "notice"
    adapter.feed("item/completed", {**header, "item": {**item, "status": "declined"}})
    assert mapped[4:] == [("tool.end", {"item": "move", "ok": False, "output": None})]
    item = {"type": "mcpToolCall", "id": "mcp", "server": "test", "tool": "read",
            "arguments": {"value": "文" * 5000}, "result": {"x": "文" * 5000}, "status": "completed"}
    adapter.feed("item/started", {**header, "item": item})
    adapter.feed("item/completed", {**header, "item": item})
    assert mapped[-2][1]["name"] == "test.read"
    for value in (mapped[-2][1]["input"], mapped[-1][1]["output"]):
        assert len(value.encode()) <= 4096 and value.endswith("…")
