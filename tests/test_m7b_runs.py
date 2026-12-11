"""中控分派用现有的 Store 和后台 runner，HTTP 仍可查看和停止运行。"""

import json
import os
import signal
import tomllib

import pytest

from sebland.chat import git as chat_git
from sebland.chat.agents import Agents
from sebland.chat.context import HANDOFF_REQUIREMENT, PROMPT_LIMIT, compose, orchestrated_prompt, resolve_attachment
from sebland.chat.runner import ChatRun, launch
from sebland.chat.store import Problem, Store, append, events, locked, read_json, write_json
from sebland.config import load_config
from sebland.paths import get_paths
from test_m5a_serve import agent, chat_cli, git, http, wait_for
from test_m5b_codex_chat import SAMPLE_USAGE, last_call


@pytest.fixture
def dispatch():
    paths = get_paths()
    store = Store(paths)

    def enqueue(thread, name, *, start=True, workdir=None, **options):
        with locked(thread / "thread.lock"):
            info = read_json(thread / "thread.json")
            if workdir is None:
                store.prepare_workdir(thread, info, read_json(thread.parent.parent / "project.json"))
                write_json(thread / "thread.json", info)
                workdir = info["workdir"]
            path, run = store.create_run(
                thread, Agents(paths).read(name), str(workdir), "0",
                info["agents"].get(name, {}), origin="orchestrator", **options,
            )
            if start:
                launch(path)
        return path, run

    return enqueue


def thread_path(url):
    return Store(get_paths()).thread(url.rsplit("/", 1)[1])


def status_events(thread, rid):
    return [
        event["data"] for event in events(thread)
        if event["type"] == "run.status" and event["run"] == rid
    ]


def claude_call(logs, prompt):
    for path in logs.glob("*.json"):
        call = read_json(path)
        if call["stdin"] == prompt:
            return call
    pytest.fail(f"未找到 Claude 输入 {prompt!r}")


@pytest.mark.parametrize("runtime", ["claude", "codex"])
def test_read_override_prompt_and_seen(http, chat_cli, git_repo, codex_app_server, dispatch, runtime):
    codex_logs = codex_app_server() if runtime == "codex" else None
    http.call("/api/agents")
    if runtime == "claude":
        http.call("/api/agents/claude", "PUT", agent("claude", access="write", allowed_tools=["Bash(git log:*)"]))
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    initial = http.send(url, "直接消息一", runtime)
    previous = http.run(initial["runs"][0]["id"], "done")
    with locked(thread / "thread.lock"):
        append(thread, "message.user", text="留给中控的原始消息", targets=[], orchestrator=True)
        append(thread, "message.orchestrator", text="现在请检查设计", truncated=False)

    prompt = "  中控交代的指令\r\n第二行\001\n"
    path, run = dispatch(thread, runtime, access="read", prompt=prompt)
    result = http.run(run["id"], "done")
    assert result["session"] == previous["session"] and result["new_session"] is False
    assert result["git"] is None and result["access"] == "read"
    assert status_events(thread, run["id"])[0] == {"status": "queued", "origin": "orchestrator"}
    assert "git" not in status_events(thread, run["id"])[-1]
    assert (path / "prompt.md").read_bytes() == prompt.encode("utf-8")
    assert read_json(thread / "thread.json")["agents"][runtime]["seen"] == initial["cursor"]
    if runtime == "claude":
        argv = claude_call(chat_cli, prompt)["argv"]
        assert argv[argv.index("--permission-mode") + 1] == "plan"
        assert "--allowedTools" not in argv
    else:
        rpc = [row["frame"] for row in last_call(codex_logs, prompt)[1:]]
        assert next(frame for frame in rpc if frame["method"] == "thread/resume")["params"]["sandbox"] == "read-only"
        assert rpc[-1]["params"]["input"][0]["text"] == prompt

    followup = http.send(url, "直接消息二", runtime)["runs"][0]["id"]
    http.run(followup, "done")
    text = (thread / "runs" / followup / "prompt.md").read_text()
    assert "[你] 留给中控的原始消息" in text and "[中控] 现在请检查设计" in text
    assert text.endswith("直接消息二")

    new_thread = thread_path(http.thread(project))
    new_path, first = dispatch(new_thread, runtime, access="read", prompt="")
    assert http.run(first["id"], "done")["new_session"] is True
    assert (new_path / "prompt.md").read_bytes() == b""
    assert read_json(new_thread / "thread.json")["agents"][runtime]["seen"] == "0"

    http.call(url + f"/agents/{runtime}/reset", "POST")
    _, reset = dispatch(thread, runtime, access="read", prompt="重置后的中控指令")
    assert http.run(reset["id"], "done")["new_session"] is True
    assert read_json(thread / "thread.json")["agents"][runtime]["seen"] == "0"


def test_read_agent_cannot_request_write(http, git_repo, dispatch):
    http.call("/api/agents")
    project, _ = http.project(git_repo)
    thread = thread_path(http.thread(project))
    with pytest.raises(Problem, match="claude") as error:
        dispatch(thread, "claude", access="write", prompt="尝试超出配置")
    assert error.value.status == 422
    assert not list((thread / "runs").glob("*"))


def test_fresh_uses_project_lock_and_keeps_codex_state(http, chat_cli, git_repo, codex_app_server, dispatch):
    logs = codex_app_server()
    http.call("/api/agents")
    http.call("/api/agents", "POST", agent("writer", access="write"), 201)
    project, _ = http.project(git_repo)
    worktree = http.thread(project)
    http.call(worktree, "PATCH", {"mode": "worktree"})
    initial = http.send(worktree, "worktree 会话", "codex")["runs"][0]["id"]
    old_run = http.run(initial, "done")
    thread = thread_path(worktree)
    old_agents = read_json(thread / "thread.json")["agents"]
    assert old_agents["codex"]["usage_base"]
    codex = http.call("/api/agents")["agents"][1]
    http.call("/api/agents/codex", "PUT", {**codex, "confirm_write": False})

    path, fresh = dispatch(thread, "codex", workdir=git_repo, fresh=True, access="write", prompt="codex hold release")
    fresh_id = fresh["id"]
    wait_for(lambda: any(event["type"] == "tool.start" for event in events(thread) if event["run"] == fresh_id))
    running = http.run(fresh_id, "running")
    assert running["workdir"] == str(git_repo.resolve())
    assert running["new_session"] is True and running["session"] != old_run["session"]
    call = last_call(logs, "codex hold release")
    assert call[0]["cwd"] == str(git_repo.resolve())
    assert any(row.get("frame", {}).get("method") == "thread/start" for row in call)
    assert read_json(thread / "thread.json")["agents"] == old_agents

    project_thread = http.thread(project)
    other_id = http.send(project_thread, "项目目录里的下一位", "writer")["runs"][0]["id"]
    assert http.run(other_id)["status"] == "queued"
    (logs / "hold.release").touch()
    done = http.run(fresh_id, "done")
    other = http.run(other_id, "done")
    assert done["ended_at"] <= other["started_at"]
    assert read_json(thread / "thread.json")["agents"] == old_agents
    assert done["usage"] == SAMPLE_USAGE
    assert (path / "prompt.md").read_text() == "codex hold release"
    assert not any(event["type"] == "notice" and "新开会话" in event["data"]["text"]
                   for event in events(thread) if event["run"] == fresh_id)


@pytest.mark.parametrize(("count", "outcome"), [(0, "done"), (2, "done"), (25, "done"), (1, "fail"), (1, "hold"), (1, "crash")])
def test_run_git_records_writes_at_every_exit(http, chat_cli, git_repo, count, outcome):
    http.call("/api/agents", "POST", agent("writer", access="write"), 201)
    project, _ = http.project(git_repo)
    url = http.thread(project)
    thread = thread_path(url)
    before = git(git_repo, "rev-parse", "HEAD").strip()
    if outcome == "crash":
        git(git_repo, "checkout", "--detach")
    prompt = f"m7b commits {count} {'hold' if outcome == 'crash' else outcome}"
    queued = http.send(url, prompt, "writer")["runs"][0]
    assert queued["git"] is None and queued["origin"] == "user"
    rid = queued["id"]
    if outcome in {"hold", "crash"}:
        running = http.run(rid, "running")
        wait_for((chat_cli / f"{running['session']}.child").is_file)
        if outcome == "hold":
            http.stop(rid)
        else:
            os.kill(read_json(thread / "runs" / rid / "runner.pid")["pid"], signal.SIGKILL)
    result = http.run(rid, {"fail": "failed", "hold": "stopped", "crash": "failed"}.get(outcome, "done"))
    after = git(git_repo, "rev-parse", "HEAD").strip()
    shas = git(git_repo, "log", "-20", "--format=%H", f"{before}..{after}").splitlines()
    expected = {
        "branch": None if outcome == "crash" else "main", "head_before": before, "head_after": after,
        "commits": [{"sha": sha, "subject": f"改动 {count - index}"} for index, sha in enumerate(shas)],
    }
    assert len(shas) == min(count, 20)
    assert (before == after) == (count == 0)
    assert result["git"] == read_json(thread / "runs" / rid / "run.json")["git"] == expected
    assert status_events(thread, rid)[-1]["git"] == expected
    assert result["changed_files"] == sorted(f"m7b-{number}.txt" for number in range(1, count + 1))


@pytest.mark.parametrize("unborn", [False, True])
def test_project_without_head_has_null_git(http, chat_cli, tmp_path, unborn):
    cwd = tmp_path / "workspace"
    cwd.mkdir()
    if unborn:
        git(cwd, "init", "-b", "main")
    http.call("/api/agents", "POST", agent("writer", access="write"), 201)
    project, _ = http.project(cwd)
    url = http.thread(project)
    queued = http.send(url, "edit fixture", "writer")["runs"][0]
    result = http.run(queued["id"], "done")
    assert result["git"] is None
    assert result["changed_files"] == (["created.txt", "tracked.txt"] if unborn else [])
    assert status_events(thread_path(url), result["id"])[-1]["git"] is None


@pytest.mark.parametrize("phase", ["run_start", "run_end"])
def test_git_error_does_not_fail_chat(http, chat_cli, git_repo, dispatch, monkeypatch, phase):
    http.call("/api/agents", "POST", agent("writer", access="write"), 201)
    project, _ = http.project(git_repo)
    thread = thread_path(http.thread(project))
    path, run = dispatch(thread, "writer", prompt="Git 记录出错时仍回复", start=False)

    def failed_git(*args):
        raise chat_git.GitError("模拟 Git 错误\n第二行")

    monkeypatch.setattr(chat_git, phase, failed_git)
    paths = get_paths()
    ChatRun(path, paths, load_config(paths.config)).execute()
    assert http.run(run["id"], "done")["git"] is None
    assert (path / "reply.md").is_file()
    assert (path / "stderr.log").read_text().splitlines() == ["[sebland] Git 运行记录失败：模拟 Git 错误 第二行"]
    assert status_events(thread, run["id"])[-1]["git"] is None


def test_attachments_format_truncation_and_validation(http, git_repo, dispatch):
    http.call("/api/agents")
    project, _ = http.project(git_repo)
    thread, other = (thread_path(http.thread(project)) for _ in range(2))
    original = " 保留消息的空格\r\n原样"
    message = "m" + append(thread, "message.user", text=original, targets=[])
    path, run = dispatch(thread, "claude", start=False)
    reply = "  回复正文\r\n" + "甲" * 4200 + "\n末尾"
    (path / "reply.md").write_bytes(reply.encode("utf-8"))
    run.update(status="done", changed_files=["src/counter.py", "tests/test_counter.py"], git={
        "commits": [{"sha": "1" * 40, "subject": "递增计数器"}],
    })
    write_json(path / "run.json", run)
    reply_cursor = "m" + append(thread, "message.agent", run=run, text=reply[:4000], truncated=True)
    _, active = dispatch(thread, "claude", start=False)
    other_path, elsewhere = dispatch(other, "claude", start=False)
    write_json(other_path / "run.json", {**elsewhere, "status": "done"})

    assert resolve_attachment(thread, message)["text"] == original
    assert resolve_attachment(thread, run["id"])["text"] == reply
    expected = (
        f"（中控的指令）\n请实现\n\n（附件 1：@claude 的回复，运行 {run['id']}）\n{reply}\n"
        f"（这个运行改动的文件：src/counter.py、tests/test_counter.py；提交：{'1' * 40} 递增计数器）"
        f"\n\n（附件 2：你的消息 {message}）\n{original}"
        f"\n\n{HANDOFF_REQUIREMENT}"
    )
    assert orchestrated_prompt(thread, "请实现", [run["id"], message]) == expected
    for ref, reason in [("m99999999", "不存在"), ("m" + "9" * 5000, "不存在"),
                        ("0" * 12, "不存在"), (elsewhere["id"], "不属于这个会话"),
                        (active["id"], "还没结束"), (reply_cursor, "不是你发的消息"),
                        ("../../outside", "编号无效")]:
        with pytest.raises(Problem) as error:
            resolve_attachment(thread, ref)
        assert error.value.status == 422
        assert ref in str(error.value) and reason in str(error.value)

    instructions = "请实现。" * 2000
    (path / "reply.md").write_text("长" * 21_000)
    output = orchestrated_prompt(thread, instructions, [run["id"], message])
    assert len(output) == PROMPT_LIMIT and output.startswith(f"（中控的指令）\n{instructions}")
    assert f"runs/{run['id']}/reply.md" in output and f"events.jsonl 中的消息 {message}" in output
    assert output.endswith(HANDOFF_REQUIREMENT)
    extra = "消息" * 11_000
    big_message = "m" + append(thread, "message.user", text=extra, targets=[])
    output = orchestrated_prompt(thread, instructions, [message, big_message])
    assert len(output) == PROMPT_LIMIT and original in output and big_message in output
    with pytest.raises(Problem, match=active["id"]):
        orchestrated_prompt(thread, instructions, [run["id"], active["id"]])

    (path / "reply.md").unlink()
    run.pop("git")
    write_json(path / "run.json", {**run, "status": "failed", "error": "CLI 提前退出"})
    output = orchestrated_prompt(thread, "再检查一次", [run["id"]])
    assert "运行状态：failed；原因：CLI 提前退出" in output and "提交：无" in output


def test_compose_orchestrator_history(http, git_repo):
    project, _ = http.project(git_repo)
    thread = thread_path(http.thread(project))
    append(thread, "message.orchestrator", text="甲" * 4000, truncated=True)
    cursor = append(thread, "message.user", text="继续", targets=["claude"])
    output = compose(thread, "claude", 0, int(cursor))
    assert f"[中控] {'甲' * 4000}\n（已截断，全文见 {thread / 'orchestrator/history.jsonl'}）" in output
    assert output.endswith("（这次的消息）\n继续")


def test_confirm_write_http_and_toml(http, sebland_home):
    defaults = http.call("/api/agents")["agents"]
    for default in defaults:
        assert default["confirm_write"] is True
        assert "confirm_write" not in tomllib.loads((sebland_home / "agents" / default["name"] / "agent.toml").read_text())
    initial = defaults[1]
    changed = http.call("/api/agents/codex", "PUT", {**initial, "confirm_write": False})
    assert changed["confirm_write"] is False and changed["config_hash"] != initial["config_hash"]
    assert http.call("/api/agents")["agents"][1] == changed
    config = sebland_home / "agents" / "codex" / "agent.toml"
    assert tomllib.loads(config.read_text())["confirm_write"] is False
    http.call("/api/agents/codex", "PUT", {**initial, "confirm_write": "no"}, 422)
    assert http.call("/api/agents")["agents"][1] == changed
    old_client = {key: value for key, value in initial.items() if key != "confirm_write"}
    edited = http.call("/api/agents/codex", "PUT", {**old_client, "title": "修改名称"})
    assert edited["title"] == "修改名称" and edited["confirm_write"] is False
    assert tomllib.loads(config.read_text())["confirm_write"] is False
    created = http.call("/api/agents", "POST", agent("custom", confirm_write=False), 201)
    assert created["confirm_write"] is False


def test_ordinary_and_legacy_run_shape(http, chat_cli, git_repo):
    project, _ = http.project(git_repo)
    url = http.thread(project)
    rid = http.send(url, "普通消息", "claude")["runs"][0]["id"]
    result = http.run(rid, "done")
    assert set(result) == {
        "id", "thread", "agent", "runtime", "access", "status", "session", "new_session",
        "workdir", "created_at", "started_at", "ended_at", "error", "changed_files",
        "denials", "usage", "origin", "git",
    }
    assert result["origin"] == "user" and result["git"] is None
    path = thread_path(url) / "runs" / rid
    legacy = {key: value for key, value in result.items() if key not in {"origin", "git"}}
    write_json(path / "run.json", legacy)
    assert http.run(rid) == result
    assert json.loads((path / "run.json").read_text()) == legacy
