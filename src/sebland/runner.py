"""M1 前台阶段执行，统一维护任务状态和产物。"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from sebland.adapters.base import CLIExitError, CLITimeoutError
from sebland.adapters.claude import ClaudeAdapter
from sebland.adapters.codex import CodexAdapter
from sebland.config import Config
from sebland.events import append_event
from sebland.gitops import GitError, commit_changes, ensure_worktree
from sebland.lock import TaskLock, task_lock
from sebland.paths import Paths
from sebland.prompts import render_design_prompt, render_implement_prompt
from sebland.schema import BadOutputError
from sebland.state import State, allowed_transitions, load_state, now_iso, save_state, transition
from sebland.taskfile import TaskSpec, parse_task, validation_errors
from sebland.verify import run_verify


def _read_text(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


def run_task(task_id: str, paths: Paths, config: Config) -> State:
    task_dir = paths.task(task_id)
    with task_lock(task_dir) as lock:
        state = load_state(task_dir)
        if state.status != "created":
            options = "、".join(f"{status}/{stage}" for status, stage in allowed_transitions(state)) or "无"
            raise ValueError(f"当前状态 {state.status}/{state.stage} 不允许 run；可转移状态：{options}")
        try:
            task_text = _read_text(task_dir / "task.md")
        except FileNotFoundError as exc:
            raise ValueError("缺少任务文件 task.md") from exc
        spec = parse_task(task_text)
        errors = validation_errors(spec)
        if errors:
            raise ValueError("；".join(errors))
        state.title, state.repo, state.base = spec.title, str(Path(spec.repo).resolve()), spec.base
        runner = _Runner(task_dir, paths.worktrees / task_id, config, lock, state, spec, task_text)
        return runner.run()


@dataclass
class _Runner:
    task_dir: Path
    worktree_path: Path
    config: Config
    lock: TaskLock
    state: State
    spec: TaskSpec
    task_text: str

    def _save(self) -> None:
        self.state.updated_at = now_iso()
        save_state(self.task_dir, self.state, self.lock)

    def _event(self, event_type: str, **data) -> None:
        append_event(self.task_dir, event_type, data, self.lock)

    def run(self) -> State:
        self._event("run_started", id=self.state.id)
        self.state = transition(self.state, "running", stage="design")
        self._save()
        while self.state.status == "running":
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
                result = run_verify(
                    worktree=Path(self.state.worktree), accept=self.spec.accept,
                    log_path=self.task_dir / "verify.log", timeout_s=self.config.verify.timeout_s,
                )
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
        except KeyboardInterrupt:
            failure = ("stopped", "用户中断了前台运行")

        if failure:
            self._fail(stage, label, *failure)
        entry.update(ended_at=now_iso(), outcome=outcome)
        self._save()
        self._event("stage_finished", stage=stage, run=label, exit_code=entry["exit_code"], outcome=outcome)
        if self.state.status == "failed":
            if self.state.error["kind"] == "stopped":
                self._event("stopped", **self.state.error)
            self._event("failed", **self.state.error)

    def _fail(self, stage: str, label: str, kind: str, message: str) -> None:
        self.state = transition(self.state, "failed")
        self.state.error = {"stage": stage, "kind": kind, "message": message, "run": label}

    def _agent_stage(self, stage: str, label: str, directory: Path, entry: dict) -> str:
        answers_path = self.task_dir / "answers.md"
        answers = _read_text(answers_path) if answers_path.is_file() else ""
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
        result = adapter.run(cwd=cwd, prompt=prompt, run_dir=directory, config=self.config)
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
            commit = commit_changes(
                worktree=cwd, message=f"sebland: {self.state.id} implement (run {entry['n']})",
                enabled=self.config.flow.auto_commit,
            )
            if commit.status == "committed":
                self._event("committed", run=label, branch=self.state.branch, **asdict(commit))
            self.state = transition(self.state, "running", stage="verify")
        return result.status
