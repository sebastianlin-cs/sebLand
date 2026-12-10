"""流水线任务操作，由命令行和本地服务共用。"""

import json
import os
import signal
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from sebland.answers import append_answer
from sebland.background import BackgroundStartError, runner_marker_is_active, start_background
from sebland.events import append_event
from sebland.gitops import GitError, diffstat, remove_worktree, reset_worktree
from sebland.ids import allocate_id, list_task_ids
from sebland.lock import TaskLock, TaskLockedError, task_lock
from sebland.paths import Paths
from sebland.runner import validate_run
from sebland.state import STAGES, State, load_state, now_iso, save_state, transition
from sebland.taskfile import read_task, render_task, validate_repo, validation_errors


class ActionInvalid(ValueError):
    pass


class ActionConflict(ValueError):
    pass


class StopError(RuntimeError):
    pass


def create(paths: Paths, *, repo: str, title: str, base: str, accept: str, goal: str | None = None) -> State:
    repo = validate_repo(repo)
    base = base or "main"
    text = render_task(repo=repo, title=title, accept=accept, base=base)
    if goal is not None:
        text = text.replace(f"## 目标\n{title}\n", f"## 目标\n{goal}\n", 1)
    task_id = allocate_id(paths.tasks)
    directory = paths.task(task_id)
    state = State.new(task_id, title=title, repo=repo, base=base)
    with task_lock(directory) as lock:
        (directory / "task.md").write_text(text, encoding="utf-8")
        save_state(directory, state, lock)
        append_event(directory, "created", {"id": task_id}, lock)
    return state


def idle_task(directory: Path) -> State | None:
    try:
        with task_lock(directory):
            return load_state(directory)
    except TaskLockedError:
        return None


def state_for_display(directory: Path) -> tuple[State, bool]:
    state = load_state(directory)
    if state.status == "running":
        idle = idle_task(directory)
        if idle is not None:
            # 锁可能在初次读取状态后刚刚释放。
            return idle, idle.status == "running"
    return state, False


def list_states(paths: Paths, *, include_closed: bool = False, repo: str | None = None) -> list[tuple[State, bool]]:
    states = []
    for task_id in list_task_ids(paths.tasks):
        directory = paths.task(task_id)
        # new 在原子 mkdir 后才写 state；尚未发布状态的目录不是可见任务。
        if not (directory / "state.json").exists():
            continue
        state, interrupted = state_for_display(directory)
        if repo is not None and Path(state.repo).resolve() != Path(repo):
            continue
        if include_closed or state.status not in ("accepted", "rejected"):
            states.append((state, interrupted))
    states.sort(key=lambda item: (datetime.fromisoformat(item[0].updated_at), item[0].id), reverse=True)
    return states


def summary(state: State, interrupted: bool) -> dict:
    return {
        "id": state.id, "title": state.title, "status": state.status, "stage": state.stage,
        "interrupted": interrupted, "updated_at": state.updated_at,
    }


def detail(directory: Path) -> dict:
    try:
        state, interrupted = state_for_display(directory)
        try:
            errors = validation_errors(read_task(directory / "task.md"))
        except ValueError as exc:
            errors = [str(exc)]
    except FileNotFoundError as exc:
        raise ValueError(f"任务文件不存在：{exc.filename}") from exc
    artifacts = {name: str(directory / name) for name in (
        "task.md", "design.md", "answers.md", "result.md", "verify.log", "runner.log",
    )}
    recent_runs = state.runs[-3:]
    changes = {}
    if state.worktree and state.base_sha:
        try:
            changes["diffstat"] = diffstat(worktree=Path(state.worktree), base_sha=state.base_sha)
        except GitError as exc:
            changes["diffstat_error"] = str(exc)
    return {
        **state.to_dict(), "interrupted": interrupted, "validation_errors": errors, "artifacts": artifacts,
        "recent_runs": recent_runs, **changes,
    }


def start(directory: Path, *, interrupted_only: bool = False) -> tuple[State, bool]:
    with task_lock(directory):
        state = load_state(directory)
        if interrupted_only and state.status != "running":
            raise ValueError("仅中断的任务可以用 run 继续")
        validate_run(directory, state)
    ready = start_background(
        [sys.executable, "-m", "sebland", "_runner", directory.name],
        log_path=directory / "runner.log", pid_path=directory / "runner.pid",
    )
    return load_state(directory), ready


def _save_answer(directory: Path, state: State, lock: TaskLock, question: dict, text: str) -> State:
    append_answer(directory, task_id=state.id, stage=state.stage, question=question, answer=text, lock=lock)
    state.pending_questions.remove(question)
    if not state.pending_questions:
        state = transition(state, "running")
    append_event(directory, "answered", {"stage": state.stage, "qid": question["id"]}, lock)
    state.updated_at = now_iso()
    save_state(directory, state, lock)
    return state


def answer(directory: Path, state: State, lock: TaskLock, *, qid: str | None, text: str | None,
           ask: Callable[[dict], str] | None = None) -> State:
    if state.status != "waiting_user" or state.gate or not state.pending_questions:
        raise ValueError(f"当前状态 {state.status} 没有待答问题")
    if (qid is None) != (text is None):
        raise ActionInvalid("用法：sebland answer ID [QID TEXT] [--no-run]")
    if qid is None and ask is None:
        raise ActionInvalid("非终端请使用 sebland answer ID QID TEXT")
    if qid is not None:
        question = next((item for item in state.pending_questions if item["id"] == qid), None)
        if question is None:
            ids = "、".join(item["id"] for item in state.pending_questions)
            raise ActionInvalid(f"未知问题编号 {qid}。待答问题：{ids}")
        state = _save_answer(directory, state, lock, question, text)
    else:
        while state.pending_questions:
            question = state.pending_questions[0]
            state = _save_answer(directory, state, lock, question, ask(question))
    return state


def approve(directory: Path, state: State, lock: TaskLock) -> State:
    if state.status != "waiting_user" or state.gate != "design_review":
        raise ValueError(f"当前状态 {state.status} 未在等待设计批准")
    state = transition(state, "running", stage="implement")
    append_event(directory, "approved", {"stage": "design"}, lock)
    save_state(directory, state, lock)
    return state


def retry(
    directory: Path, state: State, lock: TaskLock, paths: Paths, *, stage: str,
    reset: bool = False, no_run: bool = False, reset_available: bool = True,
    confirm_reset: Callable[[Path, str], bool] | None = None,
) -> State | None:
    if state.status not in ("failed", "review"):
        raise ValueError(f"当前状态 {state.status} 不允许重试。仅 failed 或 review 可用 retry")
    if reset and stage == "verify":
        raise ActionInvalid("--reset 只支持 --from design 或 --from implement")
    if reset and not reset_available:
        raise ActionInvalid("retry --reset 需要在终端中确认")
    state = transition(state, "running", stage=stage)
    if stage == "implement" and not (directory / "design.md").is_file():
        raise ValueError("缺少 design.md，可从 design 重试")
    worktree = Path(state.worktree) if state.worktree else None
    if stage == "verify" and (not worktree or not worktree.is_dir()):
        raise ValueError("从 verify 重试需要现有 worktree，可从 implement 或 design 重试")
    if not no_run or reset:
        try:
            errors = validation_errors(read_task(directory / "task.md"))
        except FileNotFoundError as exc:
            raise ValueError("缺少任务文件 task.md") from exc
        if errors:
            raise ValueError("；".join(errors))
    if reset:
        if not worktree or not worktree.is_dir() or not state.base_sha:
            raise ValueError("--reset 需要现有的任务 worktree 及基线提交")
        if worktree.resolve() != (paths.worktrees / state.id).resolve():
            raise ValueError("记录的 worktree 与当前任务不匹配")
        if confirm_reset is not None and not confirm_reset(worktree, state.base_sha):
            return None
        reset_worktree(worktree=worktree, base_sha=state.base_sha)
    names = ("design.md", "result.md", "verify.log")
    for name in names[STAGES.index(stage):]:
        artifact = directory / name
        if artifact.exists():
            artifact.replace(artifact.with_suffix(f".prev{artifact.suffix}"))
    state.error, state.pending_questions, state.gate = None, [], None
    state.verify = {"exit_code": None, "duration_s": None}
    event = {"from": stage}
    if reset:
        event["reset"] = True
    append_event(directory, "retried", event, lock)
    save_state(directory, state, lock)
    return state


def decide(directory: Path, state: State, lock: TaskLock, *, status: str) -> State:
    state = transition(state, status)
    append_event(directory, status, {}, lock)
    save_state(directory, state, lock)
    return state


def clean(directory: Path, state: State, lock: TaskLock, paths: Paths, *, force: bool) -> State:
    if state.status not in ("accepted", "rejected"):
        raise ValueError("仅已接受或已拒绝的任务可以 clean")
    if not state.worktree:
        raise ValueError("worktree 已清理")
    worktree = Path(state.worktree)
    if worktree.resolve() != (paths.worktrees / state.id).resolve():
        raise ValueError("记录的 worktree 与当前任务不匹配")
    try:
        remove_worktree(repo=Path(state.repo), path=worktree, force=force)
    except GitError as exc:
        hint = "。如确认丢弃未提交改动，可以加 --force" if not force else ""
        raise ValueError(f"{exc}{hint}") from exc
    append_event(directory, "cleaned", {"worktree": state.worktree}, lock)
    state.worktree = None
    state.updated_at = now_iso()
    save_state(directory, state, lock)
    return state


def stop(directory: Path, *, timeout_s: float = 15.0, poll_s: float = 0.2) -> State:
    idle = idle_task(directory)
    if idle:
        if idle.status == "running":
            raise ValueError("任务已中断，可用 run 继续")
        raise ValueError(f"任务未在运行（{idle.status}）")

    path = directory / "runner.pid"
    try:
        marker = path.open(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ValueError("任务锁已占用，但没有正在运行的 runner") from exc
    with marker:
        if not runner_marker_is_active(marker, path):
            raise ValueError("runner.pid 已失效")
        entry = json.load(marker)
        pid = entry.get("pid") if isinstance(entry, dict) else None
        if type(pid) is not int or not 1 < pid < 2**31:
            raise ValueError("runner.pid 无效")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + timeout_s
        while True:
            idle = idle_task(directory)
            if idle:
                return idle
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if not runner_marker_is_active(marker, path):
                    raise StopError("原 runner 已退出，任务锁仍被占用")
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise StopError("runner 未响应，已强制结束，子进程可能残留")
            time.sleep(min(remaining, poll_s))


ACTIONS = {"answer", "approve", "retry", "run", "stop", "accept", "reject", "clean"}


def allowed_actions(state: State, interrupted: bool) -> list[str]:
    if state.status == "running":
        return ["run" if interrupted else "stop"]
    if state.status == "waiting_user":
        if state.gate == "design_review":
            return ["approve"]
        if state.pending_questions:
            return ["answer"]
    if state.status == "review":
        return ["accept", "reject", "retry"]
    if state.status == "failed":
        return ["retry"]
    if state.status in ("accepted", "rejected") and state.worktree:
        return ["clean"]
    return []


def action(paths: Paths, directory: Path, name: str, payload: dict) -> dict:
    try:
        if name == "run":
            start(directory, interrupted_only=True)
        elif name == "stop":
            stop(directory)
        else:
            with task_lock(directory) as lock:
                state = load_state(directory)
                if name == "answer":
                    state = answer(directory, state, lock, qid=payload["qid"], text=payload["text"])
                elif name == "approve":
                    state = approve(directory, state, lock)
                elif name == "retry":
                    state = retry(directory, state, lock, paths, stage=payload["from"], reset=payload.get("reset", False))
                elif name in ("accept", "reject"):
                    state = decide(directory, state, lock, status="accepted" if name == "accept" else "rejected")
                else:
                    state = clean(directory, state, lock, paths, force=payload.get("force", False))
            if state is not None and state.status == "running":
                start(directory)
    except ActionInvalid:
        raise
    except (ValueError, BackgroundStartError) as exc:
        if isinstance(exc, BackgroundStartError) and exc.exit_code != 4:
            raise
        state, interrupted = state_for_display(directory)
        allowed = "、".join(allowed_actions(state, interrupted)) or "无"
        raise ActionConflict(f"{exc}；允许的操作：{allowed}") from exc
    return detail(directory)
