"""本地服务的会话、项目和流水线操作。"""

import re
import shutil
import tomllib
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

from sebland import taskops
from sebland.background import BackgroundStartError
from sebland.chat import git, runner
from sebland.chat.agents import Agents
from sebland.chat.context import PROMPT_LIMIT
from sebland.chat.store import ACTIVE, Problem, Store, append, events, locked, new_directory, read_json, write_json, write_lock
from sebland.config import OrchestratorConfig, load_config
from sebland.orchestrator import loop
from sebland.orchestrator.deepseek import read_key
from sebland.orchestrator.provider import ProviderError
from sebland.orchestrator.tools import Tools, read_state, save_state
from sebland.orchestrator.wake import wake
from sebland.paths import Paths
from sebland.state import STAGES, now_iso


def string(body: dict, key: str, *, blank: bool = False, single_line: bool = False) -> str:
    if key not in body:
        raise Problem(400, f"缺少必填字段 {key}")
    value = body[key]
    if not isinstance(value, str) or "\0" in value or (not blank and not value.strip()):
        raise Problem(422, f"{key} 必须是{'非空' if not blank else ''}字符串")
    if single_line and ("\n" in value or "\r" in value):
        raise Problem(422, f"{key} 必须是单行文本")
    return value


def strings(body: dict, key: str) -> list[str]:
    value = body[key]
    if not isinstance(value, list):
        raise Problem(422, f"{key} 必须是字符串数组")
    return [string({key: item}, key) for item in value]


def optional_bool(body: dict, key: str) -> None:
    if key in body and type(body[key]) is not bool:
        raise Problem(422, f"{key} 必须是布尔值")


def mode(body: dict) -> str:
    value = body.get("mode", "project")
    if value not in ("project", "worktree"):
        raise Problem(422, "mode 必须为 project 或 worktree")
    return value


class LocalService:
    def __init__(self, paths: Paths):
        self.paths = paths
        self.store = Store(paths)
        self.agents = Agents(paths)

    def mutation_lock(self):
        self.paths.home.mkdir(parents=True, exist_ok=True)
        return locked(self.paths.home / ".serve.lock")

    def list_projects(self) -> list[dict]:
        return [read_json(p / "project.json") for p in sorted(self.store.projects())]

    def add_project(self, body: dict) -> dict:
        value = string(body, "path")
        try:
            real = Path(value).expanduser().resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise Problem(422, "项目目录不存在") from exc
        if not real.is_dir():
            raise Problem(422, "项目路径必须是目录")
        if any(item["path"] == str(real) for item in self.list_projects()):
            raise Problem(409, "项目已经添加")
        name = string(body, "name") if "name" in body else real.name or str(real)
        base = git.branch(real)
        path = new_directory(self.paths.projects, 8)
        value = {
            "id": path.name, "name": name, "path": str(real), "base": base,
            "accept": None, "created_at": now_iso(),
        }
        write_json(path / "project.json", value)
        return value

    def patch_project(self, path: Path, body: dict) -> dict:
        value = read_json(path / "project.json")
        for key in ("name", "base", "accept"):
            if key not in body:
                continue
            if key == "accept" and body[key] is None:
                value[key] = None
            else:
                value[key] = string(body, key, blank=key != "name", single_line=key != "name")
        write_json(path / "project.json", value)
        return value

    def delete_project(self, path: Path) -> None:
        with ExitStack() as locks:
            for thread in sorted(self.store.threads(path)):
                locks.enter_context(locked(thread / "thread.lock"))
                if self.active(thread, under_lock=True):
                    raise Problem(409, "项目还有未结束的运行")
                if loop.turn_active(thread):
                    raise Problem(409, "项目的中控还在处理")
            shutil.rmtree(path)

    def thread(self, path: Path) -> dict:
        value = read_json(path / "thread.json")
        view_agents = {}
        for name, entry in value["agents"].items():
            if not entry.get("session"):
                continue
            try:
                stale = self.agents.read(name)["config_hash"] != entry["config_hash"]
            except Problem as exc:
                if exc.status != 404:
                    raise
                stale = True
            view_agents[name] = {"session": entry["session"], "config_hash": entry["config_hash"], "stale": stale}
        orchestrator = loop.view_state(path) if self.orchestrator_enabled() else None
        status = self.thread_status(path, orchestrator)
        current = read_json(path / "thread.json")
        return {
            **{key: val for key, val in value.items() if key != "worktree_base"},
            "updated_at": current["updated_at"], "status": status, "agents": view_agents,
            "orchestrator": orchestrator,
        }

    def list_threads(self, project: Path) -> list[dict]:
        return sorted(
            (self.thread(path) for path in self.store.threads(project)),
            key=lambda info: datetime.fromisoformat(info["updated_at"]), reverse=True,
        )

    def create_thread(self, project: Path, body: dict) -> dict:
        title = string(body, "title") if "title" in body else "新会话"
        path = self.store.create_thread(project, title, mode(body))
        return self.thread(path)

    def active(self, thread: Path, *, under_lock: bool = False) -> list[dict]:
        active = []
        for path in self.store.runs(thread):
            run = runner.read_run(path, under_lock=under_lock)
            if run["status"] in ACTIVE:
                active.append(run)
        return active

    def thread_status(self, thread: Path, orchestrator: dict | None) -> str:
        if self.active(thread) or (orchestrator and orchestrator["status"] == "thinking"):
            return "running"
        if (orchestrator and orchestrator["pending"]) or any(
            item["status"] == "waiting_user" for item in self.task_summaries(thread).values()
        ):
            return "waiting"
        return "idle"

    def patch_thread(self, path: Path, body: dict) -> dict:
        with locked(path / "thread.lock"):
            value = read_json(path / "thread.json")
            updates = {}
            if "title" in body:
                updates["title"] = string(body, "title")
            if "mode" in body and mode(body) != value["mode"]:
                if self.active(path, under_lock=True):
                    raise Problem(409, "会话还有未结束的运行")
                if loop.turn_active(path):
                    raise Problem(409, "中控还在处理这个会话")
                if value["mode"] == "worktree":
                    raise Problem(409, "不能从 worktree 切回项目目录")
                updates.update(mode="worktree", workdir=None)
                for entry in value["agents"].values():
                    entry.update(session=None, seen="0", reset_reason="工作模式变了")
                value["branch"] = None
            if updates:
                value.update(**updates, updated_at=now_iso())
                write_json(path / "thread.json", value)
                if "mode" in updates:
                    updates["reset_agents"] = list(value["agents"])
                append(path, "thread.update", **updates)
        return self.thread(path)

    def reset(self, path: Path, name: str) -> dict:
        self.agents.path(name)
        with locked(path / "thread.lock"):
            value = read_json(path / "thread.json")
            previous = value["agents"].get(name, {})
            value["agents"][name] = {"generation": previous.get("generation", 0) + 1, "reset_reason": "会话已重置"}
            value["updated_at"] = now_iso()
            write_json(path / "thread.json", value)
            append(path, "thread.update", reset_agents=[name])
        return self.thread(path)

    def message(self, path: Path, body: dict) -> dict:
        text = string(body, "text")
        project = read_json(path.parent.parent / "project.json")
        if re.match(r"^/task(?:\s|$)", text):
            return self.create_task(path, project, text)
        if len(text) > PROMPT_LIMIT:
            raise Problem(422, f"消息不能超过 {PROMPT_LIMIT} 个字符")
        self.agents.ensure_defaults()
        names = list(dict.fromkeys(strings(body, "to"))) if "to" in body else []
        to_orchestrator = len(names) != 1 and self.orchestrator_enabled()
        if not names and not to_orchestrator:
            raise Problem(422, "请用 @ 选择 agent")
        available = self.agents.names()
        if unknown := [name for name in names if name not in available]:
            raise Problem(422, f"agent 不存在：{'、'.join(unknown)}；可用名字：{'、'.join(available)}")
        if to_orchestrator:
            with locked(path / "thread.lock"):
                info = read_json(path / "thread.json")
                info["updated_at"] = now_iso()
                write_json(path / "thread.json", info)
                cursor = append(path, "message.user", text=text, targets=names, orchestrator=True)
                state = read_state(path)
                if state["status"] == "stopped":
                    loop.set_status(path, state, "idle")
                else:
                    save_state(path, state)
            self._wake_orchestrator(path)
            return {"cursor": cursor, "runs": [], "orchestrator": True}
        selected = [self.agents.read(name) for name in names]

        with locked(path / "thread.lock"):
            thread = read_json(path / "thread.json")
            pending_workdir = thread["workdir"] is None
            self.store.prepare_workdir(path, thread, project)
            thread["updated_at"] = now_iso()
            write_json(path / "thread.json", thread)
            if pending_workdir:
                append(path, "thread.update", workdir=thread["workdir"])
            cursor = append(path, "message.user", text=text, targets=names)
            runs = [
                self.store.create_run(path, agent, thread["workdir"], cursor, thread["agents"].get(agent["name"], {}))
                for agent in selected
            ]
            startup_error = None
            for run_path, _ in runs:
                try:
                    runner.launch(run_path)
                except BackgroundStartError as exc:
                    # Finish the other dispatches even if one child could not start.
                    startup_error = exc
                    runner.read_run(run_path, under_lock=True)
            if startup_error is not None:
                raise startup_error
        return {"cursor": cursor, "runs": [run for _, run in runs]}

    def _orchestrator_settings(self) -> tuple[OrchestratorConfig, str | None]:
        try:
            return load_config(self.paths.config).orchestrator, None
        except ValueError as exc:
            # A readable provider selection still routes messages when another setting is invalid.
            provider = ""
            try:
                with self.paths.config.open("rb") as stream:
                    raw = tomllib.load(stream).get("orchestrator", {})
                if isinstance(raw, dict) and raw.get("provider") == "deepseek":
                    provider = "deepseek"
            except (FileNotFoundError, ValueError):
                pass
            return OrchestratorConfig(provider=provider), str(exc)

    def orchestrator_enabled(self) -> bool:
        config, _ = self._orchestrator_settings()
        return bool(config.provider)

    def orchestrator_info(self) -> dict:
        config, problem = self._orchestrator_settings()
        ready = False
        if config.provider and problem is None:
            try:
                read_key(config)
                ready = True
            except ProviderError as exc:
                problem = str(exc)
        return {
            "enabled": bool(config.provider), "provider": config.provider, "model": config.model,
            "ready": ready, "problem": problem, "max_cost_usd_per_thread": config.max_cost_usd_per_thread,
        }

    def _wake_orchestrator(self, path: Path) -> None:
        try:
            wake(self.paths, path)
        except BackgroundStartError:
            with locked(path / "thread.lock"):
                state = read_state(path)
                if state["status"] != "stopped" and not loop.turn_active(path):
                    loop.set_status(path, state, "idle", "无法启动中控，请查看 turn.log")

    def resolve_orchestrator_request(self, path: Path, ref: str, body: dict) -> dict:
        if not self.orchestrator_enabled():
            raise Problem(409, "中控未启用")
        result, resume = Tools(self.paths, path).resolve(ref, body)
        if resume:
            self._wake_orchestrator(path)
        return result

    def stop_orchestrator(self, path: Path) -> dict:
        if not self.orchestrator_enabled():
            raise Problem(409, "中控未启用")
        loop.stop(path)
        return self.thread(path)

    def create_task(self, thread: Path, project: dict, text: str) -> dict:
        if not (project["accept"] or "").strip():
            raise Problem(422, "请先为项目设置验收命令")
        first, _, goal = text.partition("\n")
        title = first[5:].strip()
        if not title or not goal.strip():
            raise Problem(422, "请在 /task 后填写标题，并在下一行填写目标")
        try:
            state = taskops.create(
                self.paths, repo=project["path"], title=title, base=project["base"],
                accept=project["accept"], goal=goal,
            )
        except ValueError as exc:
            raise Problem(422, str(exc)) from exc
        with locked(thread / "thread.lock"):
            cursor = append(thread, "message.user", text=text, task=state.id)
            append(thread, "task.created", task=state.id, title=title)
            info = read_json(thread / "thread.json")
            info["updated_at"] = now_iso()
            write_json(thread / "thread.json", info)
        state, ready = taskops.start(self.paths.task(state.id))
        return {"cursor": cursor, "task": taskops.summary(state, state.status == "running" and not ready)}

    def task_path(self, task: str) -> Path:
        if re.fullmatch(r"[0-9]{6}-[0-9]{2}", task):
            path = self.paths.task(task)
            if (path / "state.json").is_file():
                return path
        raise Problem(404, "任务不存在")

    def project_tasks(self, project: Path) -> list[dict]:
        path = read_json(project / "project.json")["path"]
        return [taskops.summary(state, stopped) for state, stopped in taskops.list_states(
            self.paths, include_closed=True, repo=path,
        )]

    def task_summaries(self, thread: Path) -> dict[str, dict]:
        result = {}
        for event in events(thread):
            if event["type"] == "task.created":
                task = event["data"]["task"]
                try:
                    state, interrupted = taskops.state_for_display(self.task_path(task))
                except Problem as exc:
                    if exc.status != 404:
                        raise
                    continue
                result[task] = taskops.summary(state, interrupted)
        return result

    def task_action(self, task: str, action: str, body: dict) -> dict:
        path = self.task_path(task)
        if action not in taskops.ACTIONS:
            raise Problem(404, "任务操作不存在")
        if action == "answer":
            string(body, "qid")
            string(body, "text")
        if action == "retry":
            if string(body, "from") not in STAGES:
                raise Problem(422, "from 必须为 design、implement 或 verify")
            optional_bool(body, "reset")
            if body.get("reset") and body["from"] == "verify":
                raise Problem(422, "只有从 design 或 implement 重试才可以 reset")
        if action == "clean":
            optional_bool(body, "force")
        try:
            return taskops.action(self.paths, path, action, body)
        except taskops.ActionInvalid as exc:
            raise Problem(422, str(exc)) from exc
        except taskops.ActionConflict as exc:
            raise Problem(409, str(exc)) from exc

    def commit(self, thread: Path, body: dict) -> dict:
        message = string(body, "message")
        paths = strings(body, "paths") if "paths" in body else None
        value = read_json(thread / "thread.json")
        if not value["workdir"]:
            raise Problem(409, "会话还没有工作目录")
        cwd = Path(value["workdir"]).resolve()
        for other in self.store.threads():
            for run in self.active(other):
                if run["access"] == "write" and Path(run["workdir"]).resolve() == cwd:
                    raise Problem(409, "工作目录还有未结束的可写运行")
        try:
            with locked(write_lock(self.paths, cwd), blocking=False):
                return {"sha": git.commit(cwd, message, paths)}
        except BlockingIOError as exc:
            raise Problem(409, "工作目录正在写入") from exc

    def history(self, thread: Path, after: int, limit: int | None = None) -> dict:
        ended = {
            path.name for path in self.store.runs(thread)
            if runner.read_run(path)["status"] not in ACTIVE
        }
        selected = []
        cursor = str(after)
        for event in events(thread, after):
            cursor = event["cursor"]
            if event["type"] == "text.delta" and event["run"] in ended:
                continue
            selected.append(event)
            if len(selected) == limit:
                break
        return {"events": selected, "next": cursor}
