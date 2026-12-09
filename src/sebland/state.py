"""状态数据、原子持久化及状态转移校验；不执行任何阶段。"""

import json
import os
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path

from sebland.lock import TaskLock

STAGES = ("design", "implement", "verify")
STATUSES = ("created", "running", "waiting_user", "failed", "review", "accepted", "rejected")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat()


def _timestamp(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value).utcoffset() is not None
    except ValueError:
        return False


@dataclass
class State:
    id: str
    title: str
    repo: str
    base: str = "main"
    schema: int = 1
    base_sha: str | None = None
    branch: str = ""
    worktree: str | None = None
    stage: str = "design"
    status: str = "created"
    gate: str | None = None
    pending_questions: list[dict] = field(default_factory=list)
    error: dict | None = None
    verify: dict = field(default_factory=lambda: {"exit_code": None, "duration_s": None})
    runs: list[dict] = field(default_factory=list)
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)

    @classmethod
    def new(cls, task_id: str, *, title: str, repo: str, base: str = "main") -> "State":
        timestamp = now_iso()
        return cls(
            id=task_id, title=title, repo=repo, base=base, branch=f"sebland/{task_id}",
            created_at=timestamp, updated_at=timestamp,
        )

    def validate(self) -> None:
        if type(self.schema) is not int or self.schema != 1:
            raise ValueError("state.json 不支持的 schema")
        if self.stage not in STAGES or self.status not in STATUSES:
            raise ValueError("state.json 的 stage 或 status 不合法")
        for key in ("id", "title", "repo", "base", "branch"):
            if not isinstance(getattr(self, key), str):
                raise ValueError(f"state.json 的 {key} 必须是字符串")
        for key in ("base_sha", "worktree", "gate"):
            value = getattr(self, key)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"state.json 的 {key} 必须是字符串或 null")
        if not _timestamp(self.created_at) or not _timestamp(self.updated_at):
            raise ValueError("state.json 的时间必须是带时区的 ISO 8601")
        if self.status == "created" and self.stage != "design":
            raise ValueError("created 状态只能处于 design 阶段")
        if self.status in ("review", "accepted", "rejected") and self.stage != "verify":
            raise ValueError(f"{self.status} 状态只能处于 verify 阶段")
        if self.status == "waiting_user" and self.stage == "verify":
            raise ValueError("verify 阶段不能等待 agent 问题的回答")
        if self.gate not in (None, "design_review"):
            raise ValueError("state.json 的 gate 不合法")
        if not isinstance(self.pending_questions, list) or not all(
            isinstance(item, dict) for item in self.pending_questions
        ):
            raise ValueError("state.json 的 pending_questions 必须是对象列表")
        if not isinstance(self.runs, list) or not all(isinstance(item, dict) for item in self.runs):
            raise ValueError("state.json 的 runs 必须是对象列表")
        if not isinstance(self.verify, dict) or set(self.verify) != {"exit_code", "duration_s"}:
            raise ValueError("state.json 的 verify 格式不合法")
        code, duration = self.verify["exit_code"], self.verify["duration_s"]
        if code is not None and type(code) is not int:
            raise ValueError("verify.exit_code 必须是整数或 null")
        if duration is not None and (type(duration) not in (int, float) or duration < 0):
            raise ValueError("verify.duration_s 必须是非负数或 null")
        if self.error is not None:
            if not isinstance(self.error, dict) or set(self.error) != {"stage", "kind", "message", "run"}:
                raise ValueError("state.json 的 error 格式不合法")
            if self.error["stage"] not in STAGES or self.error["kind"] not in (
                "exit", "timeout", "bad_output", "stopped", "git"
            ):
                raise ValueError("state.json 的 error.stage 或 error.kind 不合法")
            if not all(isinstance(self.error[key], str) for key in ("message", "run")):
                raise ValueError("state.json 的 error.message 和 error.run 必须是字符串")

    def to_dict(self) -> dict:
        self.validate()
        return asdict(self)


def load_state(task_dir: Path) -> State:
    try:
        data = json.loads((task_dir / "state.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict) or set(data) != set(State.__dataclass_fields__):
            raise ValueError("state.json 缺少字段或含有未知字段")
        state = State(**data)
        state.validate()
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"state.json 格式错误：{exc}") from exc
    if state.id != task_dir.name:
        raise ValueError("state.json 的 id 与任务目录不一致")
    return state


def save_state(task_dir: Path, state: State, lock: TaskLock) -> None:
    lock.require(task_dir)
    data = state.to_dict()
    if state.id != task_dir.name:
        raise ValueError("state.json 的 id 与任务目录不一致")
    temporary = task_dir / "state.json.tmp"
    try:
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, task_dir / "state.json")
    finally:
        temporary.unlink(missing_ok=True)


def allowed_transitions(state: State) -> list[tuple[str, str]]:
    """返回允许的 (status, stage)，供后续 runner 与错误提示复用。"""
    state.validate()
    if state.status == "created":
        return [("running", "design")]
    if state.status in ("failed", "review"):
        result = [("running", stage) for stage in STAGES]
        if state.status == "review":
            result += [("accepted", "verify"), ("rejected", "verify")]
        return result
    if state.status == "waiting_user":
        stage = "implement" if state.gate == "design_review" else state.stage
        return [("running", stage)]
    if state.status == "running":
        result = [("failed", state.stage)]
        if state.stage == "verify":
            return result + [("review", "verify")]
        next_stage = STAGES[STAGES.index(state.stage) + 1]
        return result + [("waiting_user", state.stage), ("running", next_stage)]
    return []


def transition(state: State, status: str, *, stage: str | None = None) -> State:
    target = (status, state.stage if stage is None else stage)
    allowed = allowed_transitions(state)
    if target not in allowed:
        options = "、".join(f"{status}/{stage}" for status, stage in allowed) or "无（终态）"
        raise ValueError(f"当前状态 {state.status}/{state.stage} 不允许此操作；允许：{options}")
    updated = replace(state, status=target[0], stage=target[1], updated_at=now_iso())
    if state.status == "waiting_user":
        updated.gate = None
    updated.validate()
    return updated
