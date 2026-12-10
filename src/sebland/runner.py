"""阶段执行，统一维护任务状态和产物。"""

import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from sebland.adapters.base import CLIExitError, CLITimeoutError
from sebland.adapters.claude import ClaudeAdapter
from sebland.adapters.codex import CodexAdapter
from sebland.answers import read_answers
from sebland.config import Config
from sebland.events import append_event
from sebland.gitops import GitError, commit_changes, ensure_worktree
from sebland.lock import TaskLock, task_lock
from sebland.paths import Paths
from sebland.proc import terminate_process_group_by_id
from sebland.prompts import render_design_prompt, render_implement_prompt
from sebland.schema import BadOutputError
from sebland.state import State, allowed_transitions, load_state, now_iso, save_state, transition
from sebland.taskfile import TaskSpec, parse_task, validation_errors
from sebland.verify import run_verify


def _read_text(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


class StopRequested(BaseException):
    pass


@dataclass
class _StopSignal:
    requested: bool = False
    waiting: bool = False

    def receive(self, signum, frame) -> None:
        if not self.requested:
            self.requested = True
            if self.waiting:
                raise StopRequested

    def check(self) -> None:
        if self.requested:
            raise StopRequested

    @contextmanager
    def interruptible(self):
        try:
            self.waiting = True
            self.check()
            yield
        finally:
            self.waiting = False


@contextmanager
def _runner_pid(task_dir: Path):
    path = task_dir / "runner.pid"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=task_dir, prefix=".runner-", delete=False) as marker:
        temporary = Path(marker.name)
        try:
            fcntl.flock(marker.fileno(), fcntl.LOCK_EX)
            json.dump({"pid": os.getpid()}, marker)
            marker.flush()
            os.replace(temporary, path)
            try:
                yield
            finally:
                path.unlink(missing_ok=True)
        finally:
            temporary.unlink(missing_ok=True)


def _process_start_time(group: int) -> str:
    result = subprocess.run(
        ["ps", "-o", "lstart=", "-p", str(group)], env={**os.environ, "LC_ALL": "C"},
        capture_output=True, text=True, check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _recover_child(task_dir: Path) -> None:
    path = task_dir / "child.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    except ValueError:
        record = None
    group = record.get("pgid") if isinstance(record, dict) else None
    started = record.get("started") if isinstance(record, dict) else None
    if type(group) is int and 1 < group < 2**31:
        try:
            matches = (
                os.getpgid(group) == group and isinstance(started, str)
                and bool(started) and _process_start_time(group) == started
            )
        except ProcessLookupError:
            matches = False
        if matches:
            terminate_process_group_by_id(group)
        else:
            print(f"警告：可能有残留进程（进程组 {group}）", file=sys.stderr)
    else:
        print("警告：child.json 无效，可能有残留进程", file=sys.stderr)
    path.unlink()


def _read_task(task_dir: Path) -> tuple[str, TaskSpec]:
    try:
        task_text = _read_text(task_dir / "task.md")
    except FileNotFoundError as exc:
        raise ValueError("缺少任务文件 task.md") from exc
    spec = parse_task(task_text)
    errors = validation_errors(spec)
    if errors:
        raise ValueError("；".join(errors))
    return task_text, spec


def validate_run(task_dir: Path, state: State) -> TaskSpec:
    if state.status not in ("created", "running"):
        options = "、".join(f"{status}/{stage}" for status, stage in allowed_transitions(state)) or "无"
        raise ValueError(f"当前状态 {state.status}/{state.stage} 不允许 run；可转移状态：{options}")
    _, spec = _read_task(task_dir)
    return spec


def run_task(task_id: str, paths: Paths, config: Config) -> State:
    task_dir = paths.task(task_id)
    with task_lock(task_dir) as lock:
        state = load_state(task_dir)
        spec = validate_run(task_dir, state)
        if state.status == "running":
            _recover_child(task_dir)
        append_event(task_dir, "run_started", {"id": task_id}, lock)
        if state.status == "created":
            state = transition(state, "running", stage="design")
            state.title, state.repo, state.base = spec.title, str(Path(spec.repo).resolve()), spec.base
        else:
            state.updated_at = now_iso()
            for run in state.runs:
                if run["ended_at"] is None:
                    run.update(ended_at=state.updated_at, outcome="interrupted")
        save_state(task_dir, state, lock)
        return continue_task(task_dir, lock, state, paths=paths, config=config)


def continue_task(
    task_dir: Path, lock: TaskLock, state: State, *, paths: Paths, config: Config,
) -> State:
    lock.require(task_dir)
    if state.status != "running":
        raise ValueError("只能继续状态为 running 的任务")
    task_text, spec = _read_task(task_dir)
    stop = _StopSignal()
    previous_handler = signal.signal(signal.SIGTERM, stop.receive)
    try:
        with _runner_pid(task_dir):
            runner = _Runner(task_dir, paths.worktrees / state.id, config, lock, state, spec, task_text, stop)
            return runner.run()
    finally:
        signal.signal(signal.SIGTERM, previous_handler)


@dataclass
class _Runner:
    task_dir: Path
    worktree_path: Path
    config: Config
    lock: TaskLock
    state: State
    spec: TaskSpec
    task_text: str
    stop: _StopSignal

    def _save(self) -> None:
        self.state.updated_at = now_iso()
        save_state(self.task_dir, self.state, self.lock)

    def _event(self, event_type: str, **data) -> None:
        append_event(self.task_dir, event_type, data, self.lock)

    def _record_child(self, group: int) -> None:
        started = _process_start_time(group)
        if not started:
            return
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.task_dir, prefix=".child-", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            try:
                json.dump({"pgid": group, "started": started}, stream)
                stream.flush()
                os.replace(temporary, self.task_dir / "child.json")
            finally:
                temporary.unlink(missing_ok=True)

    @contextmanager
    def _track_child(self):
        try:
            with self.stop.interruptible():
                yield
        finally:
            (self.task_dir / "child.json").unlink(missing_ok=True)

    def run(self) -> State:
        while self.state.status == "running":
            if self.stop.requested:
                previous = next((run for run in reversed(self.state.runs) if run["stage"] == self.state.stage), None)
                label = f"{previous['stage']}-{previous['n']}" if previous else ""
                self._mark_stopped(self.state.stage, label, signal.SIGTERM)
                self._save()
                self._failure_events()
                break
            self._run_stage()
        return self.state

    def _run_stage(self) -> None:
        stage = self.state.stage
        number = 1 + max((run["n"] for run in self.state.runs if run["stage"] == stage), default=0)
        label = f"{stage}-{number}"
        directory = self.task_dir / "runs" / label
        entry = dict(stage=stage, n=number, started_at=now_iso(), ended_at=None, exit_code=None, outcome=None)
        self.state.runs.append(entry)
        self._save()

        failure = None
        outcome = "failed"
        try:
            self._event("stage_started", stage=stage, run=label)
            directory.mkdir(parents=True)
            if stage == "verify":
                if not self.state.worktree:
                    raise GitError("验收需要任务 worktree")
                log_path = self.task_dir / "verify.log"
                with self._track_child():
                    result = run_verify(
                        worktree=Path(self.state.worktree), accept=self.spec.accept,
                        log_path=log_path, timeout_s=self.config.verify.timeout_s, on_spawn=self._record_child,
                    )
                self.stop.check()
                shutil.copyfile(log_path, directory / "verify.log")
                entry["exit_code"] = result.exit_code
                self.state.verify = {"exit_code": result.exit_code, "duration_s": result.duration_s}
                self._event("verified", run=label, **self.state.verify)
                self.state = transition(self.state, "review")
                outcome = "review"
            else:
                outcome = self._agent_stage(stage, label, directory, entry)
        except CLIExitError as exc:
            entry["exit_code"] = exc.returncode
            failure = ("exit", str(exc))
        except CLITimeoutError as exc:
            failure = ("timeout", str(exc))
        except BadOutputError as exc:
            entry["exit_code"] = 0
            failure = ("bad_output", str(exc))
        except GitError as exc:
            failure = ("git", str(exc))
        except OSError as exc:
            failure = ("exit", str(exc))
        except (KeyboardInterrupt, StopRequested) as exc:
            stopped_by = signal.SIGTERM if isinstance(exc, StopRequested) else signal.SIGINT
            self._mark_stopped(stage, label, stopped_by)
            outcome = "stopped"

        if failure:
            self._fail(stage, label, *failure)
        entry.update(ended_at=now_iso(), outcome=outcome)
        self._save()
        self._event("stage_finished", stage=stage, run=label, exit_code=entry["exit_code"], outcome=outcome)
        if self.state.status == "failed":
            self._failure_events()

    def _failure_events(self) -> None:
        if self.state.error["kind"] == "stopped":
            self._event("stopped", **self.state.error)
        self._event("failed", **self.state.error)

    def _mark_stopped(self, stage: str, label: str, signum: int) -> None:
        message = "收到 stop 请求" if signum == signal.SIGTERM else "用户中断了前台运行"
        self._fail(stage, label, "stopped", message)
        self.state._foreground_exit_code = 128 + signum

    def _fail(self, stage: str, label: str, kind: str, message: str) -> None:
        self.state = transition(self.state, "failed")
        self.state.error = {"stage": stage, "kind": kind, "message": message, "run": label}

    def _agent_stage(self, stage: str, label: str, directory: Path, entry: dict) -> str:
        answers = read_answers(self.task_dir)
        if stage == "design":
            cwd = Path(self.state.repo)
            adapter = ClaudeAdapter()
            prompt = render_design_prompt(task_text=self.task_text, repo=cwd, answers_text=answers)
            document = "design.md"
        else:
            info = ensure_worktree(
                repo=Path(self.state.repo), base=self.state.base, task_id=self.state.id,
                path=self.worktree_path, base_sha=self.state.base_sha,
            )
            cwd = info.path
            self.state.base_sha, self.state.worktree, self.state.branch = info.base_sha, str(cwd), info.branch
            self._save()
            adapter = CodexAdapter()
            prompt = render_implement_prompt(
                task_text=self.task_text, design_text=_read_text(self.task_dir / "design.md"),
                accept=self.spec.accept, answers_text=answers,
            )
            document = "result.md"

        (directory / "prompt.md").write_text(prompt, encoding="utf-8")
        with self._track_child():
            result = adapter.run(
                cwd=cwd, prompt=prompt, run_dir=directory, config=self.config, on_spawn=self._record_child,
            )
        self.stop.check()
        entry["exit_code"] = 0
        payload = asdict(result)
        (directory / "output.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (self.task_dir / document).write_text(result.document, encoding="utf-8")

        if result.status == "blocked":
            self._fail(stage, label, "exit", result.summary)
        elif result.status == "needs_input":
            questions = payload["questions"]
            self._event("question_asked", stage=stage, run=label, questions=questions)
            self.state = transition(self.state, "waiting_user")
            self.state.pending_questions = questions
        elif stage == "design":
            if self.config.flow.design_gate == "always":
                self.state = transition(self.state, "waiting_user")
                self.state.gate = "design_review"
            else:
                self.state = transition(self.state, "running", stage="implement")
        else:
            self.stop.check()
            commit = commit_changes(
                worktree=cwd, message=f"sebland: {self.state.id} implement (run {entry['n']})",
                enabled=self.config.flow.auto_commit,
            )
            if commit.status == "committed":
                self._event("committed", run=label, branch=self.state.branch, **asdict(commit))
            self.state = transition(self.state, "running", stage="verify")
        return result.status
