"""中控验收。后台使用正式入口，模型和 CLI 均为本机假服务。"""

import contextlib
import json
import os
import signal
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from fakes.fake_deepseek import (
    Error, Stream, done_frame, fake_deepseek, finish_frame, reasoning_frame, text_frame, token_usage, tool_frames,
)
from sebland.chat.context import HANDOFF_REQUIREMENT
from sebland.chat.store import events, read_json
from sebland.orchestrator.loop import COST_LIMIT, INTERRUPTED_TOOL, UNEXPECTED_EXIT, turn_active, view_state
from sebland.orchestrator.provider import ToolCall
from sebland.orchestrator.tools import Tools
from sebland.orchestrator.wake import wake
from sebland.paths import get_paths
from test_m5a_serve import agent, chat_cli, frame, frame_until, http, wait_for
from test_m7b_runs import thread_path


@pytest.fixture
def orchestrator(http, sebland_home, monkeypatch):
    @contextlib.contextmanager
    def start(*responses, cap=1):
        with fake_deepseek(*responses) as fake:
            monkeypatch.setenv("SEBLAND_M7C_CREDENTIAL", "mock-bearer-for-m7c")
            sebland_home.mkdir(exist_ok=True)
            with (sebland_home / "config.toml").open("a") as config:
                config.write(
                    '\n[orchestrator]\nprovider = "deepseek"\napi_key_env = "SEBLAND_M7C_CREDENTIAL"\n'
                    f'base_url = "{fake.base_url}"\nmax_cost_usd_per_thread = {cap}\n'
                    'timeout_s = 10\nio_timeout_s = 5\n'
                )
            try:
                yield fake
            finally:
                for path in sebland_home.glob("projects/*/threads/*/orchestrator/turn.lock"):
                    thread = path.parent.parent
                    if turn_active(thread):
                        http.call(f"/api/threads/{thread.name}/orchestrator/stop", "POST")
    return start


def answer(text="完成", *, calls=(), reasoning=None, finish=None, gate=None):
    frames = []
    if reasoning:
        frames.append(reasoning_frame(reasoning))
    if text:
        frames.append(text_frame(text))
    for index, (ident, name, body) in enumerate(calls):
        arguments = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        frames.extend(tool_frames(index, ident, name, arguments))
    frames.extend([finish_frame(finish or ("tool_calls" if calls else "stop"), usage=token_usage()), done_frame()])
    return Stream(frames, wait_after={1: gate} if gate is not None else {})


def send(http, thread, text, to=None):
    body = {"text": text}
    if to is not None:
        body["to"] = to
    result = http.call(thread + "/messages", "POST", body, 202)
    assert result["orchestrator"] is True and result["runs"] == []
    return result["cursor"]


def resolve(http, thread, ref, body, status=200):
    return http.call(f"{thread}/orchestrator/requests/{ref}", "POST", body, status)


def transcript(thread):
    return [json.loads(line) for line in (thread / "orchestrator" / "history.jsonl").read_text().splitlines()]


def model_input(request):
    return "\n".join(item["content"] for item in request.body["messages"] if item["role"] == "user")


def wait_idle(http, url, count):
    def finished():
        state = http.call(url)["orchestrator"]
        ended = sum(
            event["type"] == "orchestrator.status" and event["data"]["status"] == "idle"
            for event in events(thread_path(url))
        )
        return state if state["status"] == "idle" and ended >= count else None
    return wait_for(finished)


def waiting(http, url, kind):
    def fetch():
        state = http.call(url)
        if state["status"] == "waiting":
            return next((item for item in state["orchestrator"]["pending"] if item["kind"] == kind), None)
    return wait_for(fetch)


def test_message_routing_and_readiness(http, chat_cli, git_repo, orchestrator):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    assert http.call(url)["orchestrator"] is None
    http.call(url + "/messages", "POST", {"text": "还没启用", "to": []}, 422)
    http.run(http.send(url, "启用前直接发", "claude")["runs"][0]["id"], "done")
    with orchestrator(answer("第一条"), answer("第二条")) as fake:
        info = http.call("/api/orchestrator")
        assert info == {
            "enabled": True, "provider": "deepseek", "model": "deepseek-v4-pro",
            "ready": True, "problem": None, "max_cost_usd_per_thread": 1,
        }
        assert http.call(url)["orchestrator"] == {"status": "idle", "error": None, "pending": [], "cost_usd": 0}
        first = send(http, url, "不指定收件人")
        wait_idle(http, url, 1)
        second = send(http, url, "选两位", ["claude", "codex"])
        wait_idle(http, url, 2)
        direct = http.send(url, "启用后直接发", "claude")["runs"][0]
        http.run(direct["id"], "done")
        assert len(fake.requests) == 2
        by_cursor = {event["cursor"]: event for event in events(thread_path(url))}
        assert by_cursor[first]["data"] == {"text": "不指定收件人", "targets": [], "orchestrator": True}
        assert by_cursor[second]["data"] == {"text": "选两位", "targets": ["claude", "codex"], "orchestrator": True}


def test_review_implement_and_summarize(http, chat_cli, codex_app_server, orchestrator, git_repo):
    codex_app_server()
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    hold = {"agent": "claude", "access": "read", "instructions": "（这次的消息）\nhold plan"}
    plan = answer("我先请 Claude 看方案", calls=[("plan", "delegate", hold)], reasoning="先只读")

    def implement(request):
        rid = next(json.loads(item["content"])["run"] for item in request.body["messages"]
                   if item.get("tool_call_id") == "plan")
        assert f"运行 {rid} 结束：done" in model_input(request)
        return answer("请确认实现", calls=[("code", "delegate", {
            "agent": "codex", "access": "write", "instructions": "请实现方案", "attach": [rid],
        })], reasoning="沿用原文")

    with orchestrator(plan, answer("等待方案"), implement, answer("等待确认"), answer("已经实现")) as fake:
        send(http, url, "Claude 出方案，Codex 实现", ["claude", "codex"])
        wait_idle(http, url, 1)
        state = next(event for event in events(thread) if event["type"] == "orchestrator.delegate")
        claude = http.run(state["run"], "running")
        wait_for((chat_cli / f"{claude['session']}.child").is_file)
        (chat_cli / f"{claude['session']}.release").touch()
        request = waiting(http, url, "confirm")
        approval = resolve(http, url, request["id"], {"action": "run"})
        assert approval["request"] == request
        codex = http.run(approval["run"]["id"], "done")
        view = wait_idle(http, url, 3)
        assert view["error"] is None
        directory = thread / "runs" / codex["id"]
        prompt = (directory / "prompt.md").read_text()
        assert prompt.startswith("（中控的指令）\n请实现方案\n\n（附件 1：@claude")
        assert (thread / "runs" / claude["id"] / "reply.md").read_text() in prompt
        all_events = list(events(thread))
        types = [event["type"] for event in all_events]
        assert types.index("orchestrator.delegate") < types.index("orchestrator.request") < types.index("orchestrator.resolve")
        assert [event["data"]["text"] for event in all_events if event["type"] == "message.orchestrator"][-1] == "已经实现"
        assert read_json(thread / "thread.json")["agents"]["claude"]["seen"] == "0"
        assert read_json(thread / "thread.json")["agents"]["codex"]["seen"] == "0"
        usages = [event["data"]["cost_usd"] for event in all_events if event["type"] == "orchestrator.usage"]
        assert len(usages) == 5 and view["cost_usd"] == sum(usages)
        history = transcript(thread)
        assistant = next(item for item in history if item["role"] == "assistant")
        assert assistant["reasoning_content"] == "先只读"
        assert assistant["tool_calls"][0]["id"] == "plan"
        assert [item["tool_call_id"] for item in history if item["role"] == "tool"] == ["plan", "code"]
        assert len(fake.requests) == 5
        messages = [request.body["messages"] for request in fake.requests]
        assert all(message[0] == messages[0][0] for message in messages)
        for previous, current in zip(messages, messages[1:]):
            assert current[:len(previous)] == previous
        quoted = (thread / "runs" / claude["id"] / "reply.md").read_text().splitlines()[0]
        assert quoted not in model_input(fake.requests[2])
        assert "交接：（没有写交接）" in model_input(fake.requests[2])


def test_cards_revalidation_edit_cancel_and_answer(http, chat_cli, orchestrator, git_repo):
    http.call("/api/agents", "POST", agent("writer", access="write"), 201)
    project, _ = http.project(git_repo)
    url = http.thread(project)
    details = {"agent": "writer", "instructions": "原来的指令", "access": "write"}
    script = answer(calls=[
        ("edit", "delegate", details), ("cancel", "delegate", details),
        ("question", "ask_user", {"question": "提交到哪里？", "options": ["main", "暂不提交"]}),
    ])
    with orchestrator(script, answer(), answer(), answer(), answer()) as fake:
        send(http, url, "先问用户")
        cards = wait_idle(http, url, 1)["pending"]
        todo, cancel, question = [card["id"] for card in cards]
        assert question == "q3"
        http.call("/api/agents/writer", "PUT", agent("writer", access="read"))
        resolve(http, url, todo, {"action": "run"}, 409)
        assert [item["id"] for item in http.call(url)["orchestrator"]["pending"]] == [todo, cancel, question]
        http.call("/api/agents/writer", "PUT", agent("writer", access="write"))
        run = resolve(http, url, todo, {"action": "edit", "instructions": "改过的指令"})["run"]
        http.run(run["id"], "done")
        prompt = (thread_path(url) / "runs" / run["id"] / "prompt.md").read_text()
        assert prompt == f"（中控的指令）\n改过的指令\n\n{HANDOFF_REQUIREMENT}"
        wait_idle(http, url, 2)
        resolve(http, url, todo, {"action": "run"}, 409)
        resolve(http, url, "q1", {"answer": "不存在"}, 404)
        resolve(http, url, cancel, {"action": "cancel", "reason": "先别提交"})
        wait_idle(http, url, 3)
        resolve(http, url, question, {"answer": "保留在分支"})
        assert wait_idle(http, url, 4)["pending"] == []
        assert "先别提交" in model_input(fake.requests[3])
        assert "保留在分支" in model_input(fake.requests[4])


def test_validation_then_project_confirmation_and_readable_run_status(http, chat_cli, orchestrator, git_repo):
    project, project_info = http.project(git_repo)
    url = http.thread(project)
    http.call(url, "PATCH", {"mode": "worktree"})
    thread = thread_path(url)
    http.call("/api/agents")
    http.call("/api/agents", "POST", agent("writer", access="write", confirm_write=False), 201)
    hold_id = http.send(url, "hold active", "claude")["runs"][0]["id"]
    holding = http.run(hold_id, "running")
    good = {"agent": "writer", "instructions": "检查", "access": "write"}
    invalid = [
        {**good, "agent": "claude"}, {**good, "attach": ["bad-id"]}, {**good, "attach": [hold_id]},
        {**good, "attach": ["m123"] * 6}, {**good, "instructions": "甲" * 8001}, "{not JSON",
        {**good, "attach": ["m123", "m123"]}, {**good, "attach": ["m999999999"]},
        r'{"agent":"writer","access":"write","instructions":"\ud800"}',
    ]
    with orchestrator(
        answer(calls=[(str(i), "delegate", body) for i, body in enumerate(invalid)]
                     + [("status", "run_status", {"run": hold_id})]),
        answer(), answer(), answer(),
    ) as fake:
        send(http, url, "校验输入")
        wait_idle(http, url, 1)
        results = [json.loads(row["content"]) for row in transcript(thread) if row["role"] == "tool"]
        assert all("error" in item for item in results[:-1])
        assert results[-1]["status"] == "running" and "note" in results[-1]
        assert len(list((thread / "runs").glob("*"))) == 1
        assert len(fake.requests) == 2

        tools = Tools(get_paths(), thread)
        normal = tools.execute(ToolCall("normal", "delegate", json.dumps(good)))
        assert normal["status"] == "queued"
        run = http.run(normal["run"], "done")
        assert run["workdir"] != project_info["path"] and run["origin"] == "orchestrator"
        wait_idle(http, url, 2)
        approval = tools.execute(ToolCall("project", "delegate", json.dumps({**good, "workdir": "project"})))
        assert approval["status"] == "waiting_confirmation"
        result = resolve(http, url, approval["request"], {"action": "run"})["run"]
        assert http.run(result["id"], "done")["workdir"] == project_info["path"]
        wait_idle(http, url, 3)
        wait_for((chat_cli / f"{holding['session']}.child").is_file)
        http.stop(hold_id)
        http.run(hold_id, "stopped")


def test_one_process_handles_midturn_message(http, orchestrator, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    gate = Event()
    second_gate = Event()
    first = answer(calls=[("ask", "ask_user", {"question": "要保存吗？"})], gate=gate)
    with orchestrator(first, answer("收到后来输入", gate=second_gate)) as fake:
        try:
            send(http, url, "最早的一条")
            wait_for(lambda: len(fake.requests) == 1)
            original_pid = read_json(thread / "orchestrator" / "turn.pid")["pid"]
            assert http.call(url)["status"] == "running"
            http.call(url, "PATCH", {"mode": "worktree"}, 409)
            http.call(project, "DELETE", status=409)
            with ThreadPoolExecutor(max_workers=2) as pool:
                wakes = [pool.submit(wake, get_paths(), thread) for _ in range(2)]
                for result in wakes:
                    result.result()
            send(http, url, "处理过程中到达的消息")
            assert len(fake.requests) == 1
            gate.set()
            wait_for(lambda: len(fake.requests) == 2)
            assert read_json(thread / "orchestrator" / "turn.pid")["pid"] == original_pid
            assert "处理过程中到达的消息" in model_input(fake.requests[1])
        finally:
            gate.set()
            second_gate.set()
        wait_idle(http, url, 1)
        assert len(fake.requests) == 2


def test_stop_estimates_usage_and_resume_collects_finished_run(http, chat_cli, orchestrator, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    gate = Event()
    hold = {"agent": "claude", "instructions": "（这次的消息）\nhold until stopped", "access": "read"}
    first = answer(calls=[("delegate", "delegate", hold), ("ask", "ask_user", {"question": "还需要我做什么？"})])
    with orchestrator(first, answer("本次会被打断", gate=gate), answer("恢复")) as fake:
        try:
            send(http, url, "请先处理")
            wait_for(lambda: len(fake.requests) == 2)
            rid = next(event["run"] for event in events(thread) if event["type"] == "orchestrator.delegate")
            held = http.run(rid, "running")
            wait_for((chat_cli / f"{held['session']}.child").is_file)
            stop = http.call(url + "/orchestrator/stop", "POST")["orchestrator"]
            assert stop["status"] == "stopped" and stop["pending"] == []
        finally:
            gate.set()
        assert not turn_active(thread) and not (thread / "orchestrator" / "turn.pid").exists()
        all_events = list(events(thread))
        cancellation = next(event["data"] for event in all_events if event["type"] == "orchestrator.resolve")
        assert cancellation == {"request": "q1", "action": "cancel", "reason": "停止了中控"}
        usage = [event["data"] for event in all_events if event["type"] == "orchestrator.usage"][-1]
        byte_count = len(json.dumps(fake.requests[1].body, ensure_ascii=False, separators=(",", ":")).encode())
        assert usage["estimated"] is True and usage["input_tokens"] == (byte_count + 1) // 2
        assert usage["output_tokens"] == fake.requests[1].body["max_tokens"]
        assert stop["cost_usd"] == sum(event["data"]["cost_usd"] for event in all_events
                                       if event["type"] == "orchestrator.usage")
        (chat_cli / f"{held['session']}.release").touch()
        http.run(rid, "done")
        assert http.call(url)["orchestrator"]["status"] == "stopped" and len(fake.requests) == 2
        send(http, url, "继续")
        wait_for(lambda: len(fake.requests) == 3)
        wait_idle(http, url, 2)
        assert f"运行 {rid} 结束：done" in model_input(fake.requests[2])


def test_cost_limit_and_config_reload(http, orchestrator, git_repo, sebland_home):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    with orchestrator(answer("第一次"), answer("预算恢复"), cap=0.000001) as fake:
        send(http, url, "第一次")
        before = wait_idle(http, url, 1)
        assert before["cost_usd"] > 0.000001
        send(http, url, "达到上限后的消息")
        assert wait_idle(http, url, 2)["error"] == COST_LIMIT
        assert len(fake.requests) == 1
        config = sebland_home / "config.toml"
        config.write_text(config.read_text().replace("max_cost_usd_per_thread = 1e-06", "max_cost_usd_per_thread = 1"))
        send(http, url, "提高上限后继续")
        assert wait_idle(http, url, 3)["error"] is None
        assert len(fake.requests) == 2
        assert "达到上限后的消息" in model_input(fake.requests[1])


def test_auth_incomplete_retry_and_length(http, orchestrator, git_repo, monkeypatch):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    cut = answer("没有收完", calls=[("cut", "delegate", {"agent": "claude", "instructions": "误起运行", "access": "read"})])
    cut = Stream(cut.frames, disconnect_after=len(cut.frames) - 1)
    length = answer("截断的回复", calls=[("cut2", "ask_user", {"question": "不应该出现"} )], finish="length")
    secret = "auth-body-contains-secret"
    with orchestrator(Error(401, "认证失败的原文 " + secret), cut, answer("重试成功"), length) as fake:
        monkeypatch.setenv("SEBLAND_M7C_CREDENTIAL", secret)
        send(http, url, "模拟认证失败")
        assert "DeepSeek 认证失败" in wait_idle(http, url, 1)["error"]
        for filename in ("history.jsonl", "calls.jsonl", "state.json", "turn.log"):
            assert secret not in (thread / "orchestrator" / filename).read_text()
        assert secret not in (thread / "events.jsonl").read_text()
        send(http, url, "模拟断流")
        assert wait_idle(http, url, 2)["error"] is None
        assert len(fake.requests) == 3
        assert fake.requests[1].body == fake.requests[2].body
        send(http, url, "模拟输出截断")
        state = wait_idle(http, url, 3)
        assert state["error"] == "中控的输出超过了 max_tokens。再发一条消息可以让它继续"
        assert state["pending"] == []
        assert not list((thread / "runs").glob("*"))
        assert not any(row.get("tool_calls") or row.get("content") == "截断的回复" for row in transcript(thread))
        calls = [json.loads(line) for line in (thread / "orchestrator" / "calls.jsonl").read_text().splitlines()]
        assert [row["error"] for row in calls] == ["auth", "incomplete", None, None]
        assert calls[1]["estimated"] and calls[-1]["finish_reason"] == "length"


@pytest.mark.parametrize("checkpoint", ["execute", "_create_run"])
def test_repair_after_tool_process_is_killed(http, chat_cli, orchestrator, git_repo, monkeypatch, tmp_path, checkpoint):
    from sebland.chat import service
    from sebland.background import start_background

    script = """\
import sys, time
from pathlib import Path
from sebland.orchestrator.loop import run_orchestrator
from sebland.orchestrator.tools import Tools
from sebland.paths import get_paths

checkpoint = sys.argv[3]
original = getattr(Tools, checkpoint)
def paused(self, *args, **kwargs):
    result = original(self, *args, **kwargs)
    Path(sys.argv[1]).touch()
    time.sleep(20)
    return result
setattr(Tools, checkpoint, paused)
run_orchestrator(sys.argv[2], get_paths())
"""
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    directory = thread / "orchestrator"
    marker = tmp_path / "tool-committed"
    hold = {"agent": "claude", "instructions": "（这次的消息）\nhold for crash", "access": "read"}
    first = answer(calls=[("kept", "delegate", hold), ("lost", "ask_user", {"question": "没执行"})])

    def crash_wake(paths, thread_dir):
        start_background(
            [sys.executable, "-c", script, str(marker), thread_dir.name, checkpoint],
            log_path=directory / "turn.log", pid_path=directory / "turn.pid",
        )

    with orchestrator(first, answer("恢复成功")) as fake:
        monkeypatch.setattr(service, "wake", crash_wake)
        send(http, url, "发出两个调用")
        wait_for(marker.is_file)
        pid = read_json(directory / "turn.pid")["pid"]
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: not turn_active(thread))
        state = http.call(url)["orchestrator"] if checkpoint == "execute" else view_state(thread)
        assert state["error"] == UNEXPECTED_EXIT
        assert [row["role"] for row in transcript(thread)] == ["user", "assistant"]
        monkeypatch.setattr(service, "wake", wake)
        send(http, url, "补齐后继续")
        assert wait_idle(http, url, 2)["error"] is None
        rid = next(event["run"] for event in events(thread) if event["type"] == "orchestrator.delegate")
        results = {row["tool_call_id"]: json.loads(row["content"]) for row in fake.requests[1].body["messages"]
                   if row["role"] == "tool"}
        assert results == {"kept": {"run": rid, "status": "queued"}, "lost": INTERRUPTED_TOOL}
        assert not (directory / "tool-intent.json").exists()
        held = http.run(rid, "running")
        wait_for((chat_cli / f"{held['session']}.child").is_file)
        http.call(url + "/orchestrator/stop", "POST")
        http.stop(rid)
        http.run(rid, "stopped")


def test_recovered_terminal_run_wakes_orchestrator(http, chat_cli, orchestrator, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    hold = {"agent": "claude", "instructions": "（这次的消息）\nhold runner crash", "access": "read"}
    delegated = answer(calls=[("runner", "delegate", hold)])
    with orchestrator(delegated, answer("等运行结束"), answer("报告失败")) as fake:
        send(http, url, "检查 runner 崩溃")
        wait_idle(http, url, 1)
        rid = next(event["run"] for event in events(thread) if event["type"] == "orchestrator.delegate")
        held = http.run(rid, "running")
        wait_for((chat_cli / f"{held['session']}.child").is_file)
        os.kill(read_json(thread / "runs" / rid / "runner.pid")["pid"], signal.SIGKILL)
        failed = http.run(rid, "failed")
        assert failed["error"] == "runner 意外退出"
        wait_idle(http, url, 2)
        assert f"运行 {rid} 结束：failed" in model_input(fake.requests[2])


def test_call_limit(http, orchestrator, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    script = [answer(None, calls=[(str(index), "run_status", {"run": "bad"})]) for index in range(21)]
    with orchestrator(*script) as fake:
        send(http, url, "循环调用")
        assert "20 次模型" in wait_idle(http, url, 1)["error"]
        assert len(fake.requests) == 20
        assert sum(row["role"] == "tool" for row in transcript(thread_path(url))) == 20


def test_system_capabilities_reply_count_and_notifications(http, chat_cli, orchestrator, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    http.call("/api/agents")
    http.call("/api/agents/claude", "PUT", agent(
        "claude", access="write", allowed_tools=["Bash(git add:*)", "Bash(git commit:*)", "Bash(git merge:*)"],
    ))
    rid = http.send(url, "long upstream reply", "claude")["runs"][0]["id"]
    http.run(rid, "done")
    gate = Event()
    with orchestrator(
        answer(calls=[("choice", "ask_user", {"question": "确认下一步？"})], gate=gate),
        answer("等待选择"),
    ) as fake, http.request("GET", "/api/stream") as stream:
        assert frame(stream)["data"]["status"] == "idle"
        try:
            send(http, url, "给我一个选择")
            frame_until(stream, lambda row: row.get("event") == "thread.status" and row["data"]["status"] == "running")
        finally:
            gate.set()
        request_notice = frame_until(stream, lambda row: row.get("event") == "notify"
                                     and row["data"]["title"] == "中控有问题")
        finish_notice = frame_until(stream, lambda row: row.get("event") == "notify"
                                    and row["data"]["title"] == "中控处理完毕")
        assert request_notice["data"]["body"] == "确认下一步？"
        assert finish_notice["data"]["body"] == "等待选择"
        assert http.call(url)["status"] == "waiting"
        system = fake.requests[0].body["messages"][0]["content"]
        assert "@claude" in system and "能提交，能合并" in system
        assert "@codex" in system and "不能提交，不能合并" in system
        text = model_input(fake.requests[0])
        assert f"[@claude 的回复，运行 {rid}：4500 字，中控不读正文]" in text
        assert "甲" * 100 not in text


def test_no_key_readiness_explains_setup(http, orchestrator, monkeypatch, tmp_path):
    binary = tmp_path / "security"
    binary.write_text("#!/bin/sh\nexit 1\n")
    binary.chmod(0o755)
    with orchestrator() as fake:
        monkeypatch.delenv("SEBLAND_M7C_CREDENTIAL")
        monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
        state = http.call("/api/orchestrator")
        assert state["enabled"] and not state["ready"]
        assert "SEBLAND_M7C_CREDENTIAL" in state["problem"] and "sebland-deepseek" in state["problem"]
        assert not fake.requests


def test_invalid_enabled_config_still_routes_to_orchestrator(http, git_repo, orchestrator, sebland_home):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    with orchestrator() as fake:
        config = sebland_home / "config.toml"
        with config.open("a") as stream:
            stream.write("max_tokens = -1\n")
        info = http.call("/api/orchestrator")
        assert info["enabled"] and not info["ready"] and "max_tokens" in info["problem"]
        send(http, url, "启用了，但配置不合法")
        assert "max_tokens" in wait_idle(http, url, 1)["error"]
        assert not fake.requests
