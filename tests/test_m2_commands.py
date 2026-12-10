import builtins
import shlex
import subprocess
import sys
from datetime import datetime

import pytest

from sebland.answers import append_answer, read_answers
from sebland.adapters.base import CLIExitError, CLITimeoutError
from sebland.cli import main
from sebland.config import Config
from sebland.gitops import WorktreeInfo, ensure_worktree
from sebland.lock import task_lock
from sebland.runner import _Runner, _StopSignal
from sebland.schema import BadOutputError, StageResult
from sebland.state import State, load_state, save_state
from sebland.taskfile import TaskSpec


def _git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), *args], text=True).strip()


def _event(task, name):
    return [event["data"] for event in task.events() if event["type"] == name]


def _waiting_questions(task, *, extra=()):
    with task_lock(task.directory) as lock:
        state = load_state(task.directory)
        state.status = "waiting_user"
        state.pending_questions = [
            {"id": "Q1", "question": "第一个选择？", "options": ["A", "B"], "default": "A"},
            {"id": "Q2", "question": "补充说明？", "options": None, "default": None},
            *extra,
        ]
        save_state(task.directory, state, lock)


def _worktree_in_review(task):
    info = ensure_worktree(repo=task.repo, base="main", task_id=task.id, path=task.worktree)
    with task_lock(task.directory) as lock:
        state = load_state(task.directory)
        state.stage, state.status = "verify", "review"
        state.worktree, state.base_sha = str(info.path), info.base_sha
        save_state(task.directory, state, lock)


def test_ask_once_answers_one_question_at_a_time(m2_flow, capsys):
    task = m2_flow(design="ask_once")
    assert task.call("run", "--fg") == 0
    assert task.state()["status"] == "waiting_user"
    assert [question["id"] for question in task.state()["pending_questions"]] == ["Q1", "Q2"]
    assert task.call("answer", "Q1", "B") == 0
    assert task.state()["status"] == "waiting_user"
    assert [question["id"] for question in task.state()["pending_questions"]] == ["Q2"]
    assert task.call("answer", "Q2", "选择理由", "--no-run") == 0
    assert task.state()["status"] == "running" and task.state()["stage"] == "design"
    assert len(task.agents()) == 1
    with task_lock(task.directory):
        assert not (task.directory / "runner.pid").exists()
    assert task.call("run", "--fg") == 0
    agents = task.agents()
    assert [record["agent"] for record in agents] == ["claude", "claude", "codex"]
    assert "**答**：B" in agents[1]["prompt"] and "**答**：选择理由" in agents[1]["prompt"]
    assert task.state()["status"] == "review"
    assert [data["qid"] for data in _event(task, "answered")] == ["Q1", "Q2"]
    assert [run["n"] for run in task.state()["runs"] if run["stage"] == "design"] == [1, 2]
    _check_review_decision_and_clean(task, capsys, "accept")


def test_interactive_answers_number_text_default_and_interrupt(m2_flow, monkeypatch, capsys):
    task = m2_flow()
    _waiting_questions(task, extra=[{"id": "Q3", "question": "最后一个选择？", "options": ["X"], "default": "X"}])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)

    def early_response(_):
        if len(task.state()["pending_questions"]) == 3:
            return "2"
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", early_response)
    assert task.call("answer") == 130
    assert [q["id"] for q in task.state()["pending_questions"]] == ["Q2", "Q3"]
    replies = iter(["", "自由文本", ""])
    monkeypatch.setattr(builtins, "input", lambda _: next(replies))
    assert task.call("answer", "--no-run") == 0
    assert "请填写回答" in capsys.readouterr().out
    answers = read_answers(task.directory)
    assert all(part in answers for part in (
        f"### {task.id} · design · Q1（", "**答**：B", "**答**：自由文本", "**答**：X",
    ))
    assert task.state()["status"] == "running"


def test_answers_file_format_and_lock(tmp_path):
    lock = task_lock(tmp_path)
    assert read_answers(tmp_path) == ""
    kwargs = dict(
        task_id="261209-01", stage="design", question={"id": "Q1", "question": "空结果？"},
        answer="显示「暂无」", lock=lock, now=datetime(2026, 12, 9, 14, 20, 59),
    )
    with pytest.raises(RuntimeError, match="锁"):
        append_answer(tmp_path, **kwargs)
    with lock:
        append_answer(tmp_path, **kwargs)
    assert read_answers(tmp_path) == (
        "### 261209-01 · design · Q1（2026-12-09 14:20）\n"
        "**问**：空结果？\n**答**：显示「暂无」\n\n"
    )


def test_answer_and_approve_error_codes(m2_flow, capsys):
    task = m2_flow()
    assert task.call("answer", "Q1", "B") == 4
    assert task.call("approve") == 4
    _waiting_questions(task)
    assert task.call("answer") == 2
    assert task.call("answer", "bad", "B") == 2
    assert "Q1、Q2" in capsys.readouterr().err
    assert task.call("approve") == 4
    assert task.state()["status"] == "waiting_user"


def test_approve_design_gate(m2_flow, capsys):
    task = m2_flow(gate="always")
    assert task.call("run", "--fg") == 0
    assert task.state()["gate"] == "design_review"
    assert task.call("answer", "Q1", "B") == 4
    assert task.call("approve", "--no-run") == 0
    assert task.state()["status"] == "running" and task.state()["stage"] == "implement"
    assert len(task.agents()) == 1
    with task_lock(task.directory):
        pass
    assert task.call("run", "--fg") == 0
    assert task.state()["status"] == "review" and task.state()["gate"] is None
    assert len(_event(task, "approved")) == 1
    _check_review_decision_and_clean(task, capsys, "reject")


@pytest.mark.parametrize(("adapter", "stage"), [("ClaudeAdapter", "design"), ("CodexAdapter", "implement")])
@pytest.mark.parametrize(("scenario", "kind"), [
    ("fail", "exit"), ("timeout", "timeout"), ("bad_json", "bad_output"), ("blocked", "exit"),
])
def test_failure_classification_by_stage(tmp_path, monkeypatch, adapter, stage, scenario, kind):
    # M1 的假 CLI 测试覆盖适配器如何得到这些异常。这里验 runner
    # 如何将每种适配器结果落盘，避免为同一异常重复等待进程超时。
    directory = tmp_path / "261209-01"
    directory.mkdir()
    state = State.new(directory.name, title="分类", repo=str(tmp_path))
    state.status, state.stage = "running", stage
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    (directory / "design.md").write_text("设计")
    monkeypatch.setattr(
        "sebland.runner.ensure_worktree", lambda **_: WorktreeInfo("0" * 40, worktree, state.branch),
    )

    def run(_self, **_):
        if scenario == "fail":
            raise CLIExitError("CLI 退出", returncode=1)
        if scenario == "timeout":
            raise CLITimeoutError("CLI 超时")
        if scenario == "bad_json":
            raise BadOutputError("无效输出")
        return StageResult("blocked", "假 CLI 无法继续", "", [])

    monkeypatch.setattr(f"sebland.runner.{adapter}.run", run)
    with task_lock(directory) as lock:
        runner = _Runner(
            directory, worktree, Config(), lock, state, TaskSpec("", str(tmp_path), "main", "true", ""),
            "task", _StopSignal(),
        )
        state = runner.run()
    assert load_state(directory).error == state.error
    assert state.status == "failed" and state.stage == stage
    assert state.error["kind"] == kind and state.error["run"] == f"{stage}-1"
    assert state.error["stage"] == stage
    if scenario == "blocked":
        assert state.error["message"] == "假 CLI 无法继续"


def test_retry_implementation_reuses_worktree_and_keeps_design(m2_flow, monkeypatch):
    task = m2_flow(implement="blocked")
    assert task.call("run", "--fg") == 1
    result = (task.directory / "result.md").read_text()
    worktree = task.state()["worktree"]
    old_base = task.state()["base_sha"]
    (task.worktree / "draft").write_text("保留")
    task_file = task.directory / "task.md"
    original_task = task_file.read_text()
    task_file.write_text(original_task.replace('accept: "true"', 'accept: ""'))
    assert task.call("retry", "--from", "implement") == 4
    assert task.state()["status"] == "failed" and (task.directory / "result.md").read_text() == result
    task_file.write_text(original_task)
    monkeypatch.setenv("SEBLAND_FAKE_CODEX_SCENARIO", "done")
    assert task.call("retry", "--from", "implement", "--no-run") == 0
    assert task.state()["status"] == "running" and task.state()["stage"] == "implement"
    assert [record["agent"] for record in task.agents()] == ["claude", "codex"]
    assert task.call("run", "--fg") == 0
    assert task.state()["status"] == "review" and task.state()["error"] is None
    assert task.state()["worktree"] == worktree and task.state()["base_sha"] == old_base
    assert (task.worktree / "draft").read_text() == "保留"
    assert (task.directory / "result.prev.md").read_text() == result
    assert [record["agent"] for record in task.agents()] == ["claude", "codex", "codex"]
    assert [run["n"] for run in task.state()["runs"] if run["stage"] == "implement"] == [1, 2]


    _check_retry_from_design(task)


def _check_retry_from_design(task):
    agents_before = task.agents()
    for name in ("design.prev.md", "result.prev.md", "verify.prev.log"):
        (task.directory / name).write_text("obsolete")
    assert task.call("retry", "--from", "design", "--no-run") == 0
    assert task.state()["verify"] == {"exit_code": None, "duration_s": None}
    assert task.state()["status"] == "running" and task.state()["stage"] == "design"
    for name in ("design", "result", "verify"):
        suffix = "log" if name == "verify" else "md"
        assert not (task.directory / f"{name}.{suffix}").exists()
        assert (task.directory / f"{name}.prev.{suffix}").read_text() != "obsolete"
    assert task.agents() == agents_before
    with task_lock(task.directory):
        pass
    assert (task.directory / "runs/verify-1/verify.log").is_file()


def test_retry_prerequisites_and_verify_only(m2_flow, capsys):
    task = m2_flow()
    assert task.call("retry", "--from", "design", "--no-run") == 4
    assert "允许" in capsys.readouterr().err
    with task_lock(task.directory) as lock:
        state = load_state(task.directory)
        state.status = "failed"
        save_state(task.directory, state, lock)
    assert task.call("retry", "--from", "implement") == 4
    assert task.call("retry", "--from", "verify") == 4
    _worktree_in_review(task)
    (task.directory / "design.md").write_text("以前的设计")
    (task.directory / "result.md").write_text("以前的实现")
    assert task.call("retry", "--from", "verify", "--no-run") == 0
    assert task.call("run", "--fg") == 0
    assert task.state()["status"] == "review" and task.agents() == []
    assert (task.directory / "design.md").read_text() == "以前的设计"
    assert (task.directory / "result.md").read_text() == "以前的实现"


def test_reset_requires_confirmation_and_keeps_ignored_files(m2_flow, monkeypatch):
    task = m2_flow()
    (task.directory / "design.md").write_text("设计")
    _worktree_in_review(task)
    assert task.call("retry", "--from", "implement", "--reset") == 2
    worktree = task.worktree
    tracked = worktree / "fake_codex_change.txt"
    tracked.write_text("原实现")
    _git(worktree, "add", "--", tracked.name)
    _git(worktree, "commit", "-m", "实现")
    tracked.write_text("覆盖")
    (worktree / "untracked").write_text("删除")
    exclude = worktree / "ignore-this"
    exclude.write_text("保留")
    info_exclude = _git(worktree, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    with open(info_exclude, "a", encoding="utf-8") as stream:
        stream.write("\nignore-this\n")
    before = task.state()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(builtins, "input", lambda _: "n")
    args = ("--from", "implement", "--reset", "--no-run")
    assert task.call("retry", *args) == 0
    assert task.state() == before and tracked.read_text() == "覆盖"
    monkeypatch.setattr(builtins, "input", lambda _: "y")
    assert task.call("retry", *args) == 0
    assert _git(worktree, "rev-parse", "HEAD") == before["base_sha"]
    assert not tracked.exists() and not (worktree / "untracked").exists()
    assert exclude.read_text() == "保留"
    assert _event(task, "retried")[-1]["reset"] is True


def _check_review_decision_and_clean(task, capsys, decision):
    assert task.call("clean") == 4
    original = _git(task.repo, "rev-parse", "main")
    assert task.call(decision) == 0
    if decision == "accept":
        output = capsys.readouterr().out
        command = output.split("可在目标基础分支上执行：\n", 1)[1].split("\n可用 sebland", 1)[0]
        assert all(len(line) <= 60 for line in command.splitlines())
        assert shlex.split(command.replace("\\\n", "")) == [
            "git", "-C", str(task.repo.resolve()), "merge", f"sebland/{task.id}",
        ]
    terminal = "accepted" if decision == "accept" else "rejected"
    assert task.state()["status"] == terminal and _event(task, terminal) == [{}]
    assert task.call(decision) == 4
    (task.worktree / "uncommitted").write_text("remains")
    assert task.call("clean") == 4 and task.worktree.exists()
    assert "--force" in capsys.readouterr().err
    assert task.call("clean", "--force") == 0
    assert not task.worktree.exists() and task.state()["worktree"] is None
    assert _git(task.repo, "rev-parse", "main") == original
    assert _git(task.repo, "rev-parse", f"sebland/{task.id}")
    assert len(_event(task, "cleaned")) == 1
    assert main(["show", task.id]) == 0
    assert "worktree 已清理" in capsys.readouterr().out
