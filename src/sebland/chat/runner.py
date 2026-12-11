"""后台对话 runner、停止与意外退出的恢复。"""

import json
import os
import selectors
import signal
import subprocess
import sys
import time
import traceback
from collections import deque
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from sebland.adapters.base import build_agent_env
from sebland.background import runner_marker_is_active, start_background
from sebland.chat import claude, codex, git
from sebland.chat.agents import Agents, validate_extra_args
from sebland.chat.context import REPLY_LIMIT, compose
from sebland.chat.store import ACTIVE, Problem, Store, append, atomic_write, events, locked, read_json, write_json, write_lock
from sebland.config import Config
from sebland.orchestrator.wake import wake
from sebland.paths import Paths
from sebland.proc import signal_residual_processes, terminate_process_group
from sebland.runner import StopRequested, _StopSignal, _process_start_time, _recover_child, _runner_pid
from sebland.state import now_iso


def launch(path: Path) -> None:
    start_background(
        [sys.executable, "-m", "sebland", "_chat", path.name],
        log_path=path / "runner.log", pid_path=path / "runner.pid",
    )


def _pid(path: Path) -> int | None:
    marker_path = path / "runner.pid"
    try:
        with marker_path.open(encoding="utf-8") as marker:
            if runner_marker_is_active(marker, marker_path):
                record = json.load(marker)
                pid = record.get("pid")
                if type(pid) is int and 1 < pid < 2**31:
                    return pid
    except (FileNotFoundError, ValueError):
        pass
    return None


def _git_diagnostic(path: Path, exc: Exception) -> None:
    reason = " ".join(str(exc).splitlines())
    message = f"[sebland] Git 运行记录失败：{reason}"
    try:
        with (path / "stderr.log").open("a", encoding="utf-8") as stderr:
            stderr.write(message + "\n")
    except OSError:
        print(message, file=sys.stderr)


def _finish_git(path: Path, run: dict) -> None:
    try:
        start = read_json(path / "git-before.json")
    except FileNotFoundError:
        return
    try:
        run["git"], committed = git.run_end(Path(run["workdir"]).resolve(), start)
    except git.GitError as exc:
        _git_diagnostic(path, exc)
    else:
        run["changed_files"] = sorted(committed.union(run["changed_files"]))


def _finish(thread: Path, path: Path, run: dict, status: str, error: str | None = None) -> None:
    ended_at = now_iso()
    started = run["started_at"] or ended_at
    duration = (datetime.fromisoformat(ended_at) - datetime.fromisoformat(started)).total_seconds()
    run.update(status=status, ended_at=ended_at, error=error)
    data = {
        "status": status, "changed_files": run["changed_files"], "denials": run["denials"],
        "duration_s": max(0, duration),
    }
    if error is not None:
        data["error"] = error
    if run["access"] == "write":
        data["git"] = run["git"]
    write_json(path / "finishing.json", {"run": run, "data": data})
    _publish_finish(thread, path, run, data)


def _publish_finish(thread: Path, path: Path, run: dict, data: dict, *, recovering: bool = False) -> None:
    write_json(path / "run.json", run)
    if not recovering or not any(
        event["run"] == run["id"] and event["type"] == "run.status" and event["data"]["status"] not in ACTIVE
        for event in events(thread)
    ):
        append(thread, "run.status", run=run, **data)
    thread_info = read_json(thread / "thread.json")
    if datetime.fromisoformat(thread_info["updated_at"]) < datetime.fromisoformat(run["ended_at"]):
        thread_info["updated_at"] = run["ended_at"]
        write_json(thread / "thread.json", thread_info)
    state_path = thread / "orchestrator" / "state.json"
    if run.get("origin") == "orchestrator" and state_path.is_file() and read_json(state_path)["status"] != "stopped":
        try:
            wake(Paths(thread.parents[3]), thread)
        except (OSError, RuntimeError):
            print("无法唤醒中控，请查看 turn.log", file=sys.stderr)
    (path / "git-before.json").unlink(missing_ok=True)
    (path / "finishing.json").unlink(missing_ok=True)


def _load_run(path: Path) -> dict:
    run = read_json(path / "run.json")
    run.setdefault("origin", "user")
    run.setdefault("git", None)
    return run


def read_run(path: Path, *, under_lock: bool = False) -> dict:
    run = _load_run(path)
    finishing = path / "finishing.json"
    if (run["status"] not in ACTIVE and not finishing.is_file()) or _pid(path) is not None:
        return run
    thread = path.parent.parent
    if not under_lock:
        with locked(thread / "thread.lock"):
            return read_run(path, under_lock=True)
    # Both enqueue/launch and normal completion use thread.lock.
    _recover_child(path)
    (path / "runner.pid").unlink(missing_ok=True)
    if finishing.is_file():
        result = read_json(finishing)
        _publish_finish(thread, path, result["run"], result["data"], recovering=True)
        return _load_run(path)
    _finish_git(path, run)
    _finish(thread, path, run, "failed", "runner 意外退出")
    return run


def stop(path: Path) -> dict:
    thread = path.parent.parent
    with locked(thread / "thread.lock"):
        run = read_run(path, under_lock=True)
        if run["status"] not in ACTIVE:
            raise Problem(409, "运行已结束")
        pid = _pid(path)
        if pid is not None:
            try:
                os.kill(pid, signal.SIGTERM)
                return run
            except ProcessLookupError:
                pass
        run = read_run(path, under_lock=True)
        if run["status"] not in ACTIVE:
            raise Problem(409, "运行已结束")
        raise Problem(409, "runner 尚未就绪")


@contextmanager
def _wait_lock(path: Path, stop_signal: _StopSignal):
    with ExitStack() as stack:
        while True:
            stop_signal.check()
            try:
                stack.enter_context(locked(path, blocking=False))
                break
            except BlockingIOError:
                time.sleep(0.05)
        stop_signal.check()
        yield


class ChatRun:
    def __init__(self, path: Path, paths: Paths, config: Config):
        self.path = path
        self.thread = path.parent.parent
        self.run = _load_run(path)
        self.input = read_json(path / "input.json")
        self.agent = {**self.input["agent"], "access": self.run["access"]}
        self.cursor = self.input["cursor"]
        self.prompt = self.input.get("prompt")
        self.fresh = self.input.get("fresh", False)
        self.cwd = Path(self.run["workdir"]).resolve()
        self.agents = Agents(paths)
        self.paths = paths
        self.runtime = self.run["runtime"]
        self.config = getattr(config, self.runtime)
        self.signal = _StopSignal()
        self.lock = self.thread / "thread.lock"
        self.mapper = (codex.CodexEvents if self.runtime == "codex" else claude.ClaudeEvents)(self.cwd, self.emit)
        self.generation = 0
        self.new_session = False
        self.usage_base = {}

    def emit(self, event_type: str, **data) -> None:
        append(self.thread, event_type, run=self.run, **data)

    def execute(self) -> None:
        old_signal = signal.signal(signal.SIGTERM, self.signal.receive)
        try:
            with _runner_pid(self.path), ExitStack() as locks:
                try:
                    with locked(self.lock):
                        if read_json(self.path / "run.json")["status"] not in ACTIVE:
                            return
                    self.signal.check()
                    validate_extra_args(self.agent)
                    locks.enter_context(_wait_lock(self.thread / f"agent-{self.agent['name']}.lock", self.signal))
                    if self.run["access"] == "write":
                        locks.enter_context(_wait_lock(write_lock(self.paths, self.cwd), self.signal))
                    self._recover_predecessors()
                    self._invoke()
                except StopRequested:
                    self.run["denials"] = self.mapper.denials
                    with locked(self.lock):
                        _finish(self.thread, self.path, self.run, "stopped")
                except Exception as exc:
                    traceback.print_exc()
                    with locked(self.lock):
                        _finish(self.thread, self.path, self.run, "failed", str(exc) or "对话运行失败")
        finally:
            signal.signal(signal.SIGTERM, old_signal)

    def _recover_predecessors(self) -> None:
        store = Store(self.paths)
        for thread in store.threads():
            for path in store.runs(thread):
                if path == self.path:
                    continue
                try:
                    other = read_json(path / "run.json")
                    same_agent = thread == self.thread and other["agent"] == self.agent["name"]
                    same_writer = (
                        self.run["access"] == other["access"] == "write"
                        and Path(other["workdir"]).resolve() == self.cwd
                    )
                    if other["status"] in ACTIVE and (same_agent or same_writer):
                        read_run(path)
                except FileNotFoundError:
                    if (path / "run.json").exists():
                        raise

    def _session(self) -> tuple[str | None, int]:
        if self.fresh:
            self.new_session = True
            return None, 0
        with locked(self.lock):
            thread = read_json(self.thread / "thread.json")
            previous = thread["agents"].get(self.agent["name"], {})
            queued = self.input.get("session", {})
            self.generation = queued.get("generation", 0)
            if previous.get("generation", 0) != self.generation:
                previous = queued
        reason = previous.get("reset_reason")
        if previous.get("session") and previous["config_hash"] != self.agent["config_hash"]:
            reason = "配置变了"
        self.new_session = bool(reason or not previous.get("session"))
        if reason:
            self.emit("notice", level="info", text=f"@{self.agent['name']} 的{reason}，这次新开会话")
        if self.new_session:
            return None, 0
        self.usage_base = previous.get("usage_base") or {}
        return previous["session"], int(previous.get("seen", "0"))

    def _remember(self, **fields) -> None:
        if self.fresh:
            return
        thread = read_json(self.thread / "thread.json")
        info = thread["agents"].setdefault(self.agent["name"], {})
        if info.get("generation", 0) == self.generation:
            if "seen" in fields and not self.new_session:
                fields["seen"] = str(max(int(info.get("seen", "0")), int(fields["seen"])))
            info.update(**fields)
            if "session" in fields:
                info.pop("reset_reason", None)
            write_json(self.thread / "thread.json", thread)

    @contextmanager
    def _track_git(self):
        if self.run["access"] != "write":
            yield
            return
        marker = self.path / "git-before.json"
        before = None
        error = None
        try:
            start = git.run_start(self.cwd)
            if start is not None:
                before = git.snapshot(self.cwd)
                write_json(marker, start)
        except (git.GitError, OSError) as exc:
            error = exc
        try:
            yield
        finally:
            if error is None and before is not None:
                try:
                    after = git.snapshot(self.cwd)
                except (git.GitError, OSError) as exc:
                    error = exc
                else:
                    self.run["changed_files"] = sorted(
                        path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
                    )
                    _finish_git(self.path, self.run)
            if error is not None:
                _git_diagnostic(self.path, error)

    def _invoke(self) -> None:
        returncode = None
        failure = None
        with self._track_git():
            session, seen = self._session()
            prompt = self.prompt
            if prompt is None:
                prompt = compose(self.thread, self.agent["name"], seen, int(self.cursor))
            atomic_write(self.path / "prompt.md", prompt)
            try:
                self.signal.check()
                if self.runtime == "codex":
                    returncode = codex.run_app_server(
                        argv=codex.build_argv(self.config.bin, self.agent["extra_args"]),
                        env=self._environment(), path=self.path, mapper=self.mapper, stop=self.signal,
                        timeout=self.config.timeout_s, agent=self.agent,
                        skill_dir=self.paths.agents / self.agent["name"] / "skills",
                        session=session, prompt=prompt, on_thread=self._running, on_turn=self._seen,
                    )
                else:
                    returncode = self._invoke_claude(session or str(uuid4()))
            except Exception as exc:
                failure = str(exc) or "对话运行失败"
        self._complete(returncode, failure)

    def _invoke_claude(self, session: str) -> int:
        plugin = self.agents.plugin(self.agent["name"])
        instructions = plugin / "instructions.md"
        if not instructions.exists() or instructions.read_text(encoding="utf-8") != self.agent["instructions"]:
            instructions = self.path / "instructions.md"
            atomic_write(instructions, self.agent["instructions"])
        argv = claude.build_argv(self.agent, plugin, session, instructions, self.config.bin, new_session=self.new_session)
        return self._process(argv, session)

    def _environment(self) -> dict:
        return build_agent_env([*self.config.env_passthrough, *self.agent["env_passthrough"]])

    def _complete(self, returncode: int | None, failure: str | None) -> None:
        mapper = self.mapper
        if self.runtime == "codex":
            completed = mapper.result is not None and mapper.result.get("status") == "completed"
            label, missing = "Codex", "没有成功的 turn/completed"
            usage = mapper.usage_since(self.usage_base)
        else:
            completed = mapper.result is not None and mapper.error is None
            label, missing = "Claude", "没有 result"
            usage = mapper.usage
        error = failure or mapper.error
        if error is None and not completed:
            with (self.path / "stderr.log").open(encoding="utf-8", errors="replace") as stderr:
                tail = "".join(deque(stderr, maxlen=6)).strip()[-4000:]
            error = f"{label} 退出码 {returncode}，{missing}" + (f"：{tail}" if tail else "")
        with locked(self.lock):
            self.signal.check()
            self.run.update(denials=mapper.denials, usage=usage)
            if mapper.reply is not None:
                atomic_write(self.path / "reply.md", mapper.reply)
                self.emit("message.agent", text=mapper.reply[:REPLY_LIMIT], truncated=len(mapper.reply) > REPLY_LIMIT)
            if usage is not None:
                if self.runtime == "codex":
                    self._remember(usage_base=mapper.total)
                self.emit("usage", **usage)
            _finish(self.thread, self.path, self.run, "failed" if error else "done", error)

    def _running(self, session: str, model: str | None) -> None:
        with locked(self.lock):
            self.signal.check()
            self.run.update(status="running", started_at=now_iso(), session=session, new_session=self.new_session)
            state = {"session": session, "config_hash": self.agent["config_hash"]}
            if self.runtime == "claude" and self.prompt is None:
                state["seen"] = self.cursor
            elif self.new_session:
                state["seen"] = "0"
                if self.runtime == "codex":
                    state["usage_base"] = 0
            self._remember(**state)
            write_json(self.path / "run.json", self.run)
            self.emit("run.status", status="running", session=session, new_session=self.new_session,
                      model=model or self.agent["model"])

    def _seen(self) -> None:
        if self.fresh or self.prompt is not None:
            return
        with locked(self.lock):
            self._remember(seen=self.cursor)

    def _read_line(self, line: bytes, session: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            return
        if isinstance(event, dict) and self.mapper.feed(event):
            self._running(self.mapper.session or session, self.mapper.model)

    def _stream(self, process: subprocess.Popen, prompt: bytes, raw, session: str, deadline: float) -> None:
        pending = b""
        offset = 0
        with process.stdin, process.stdout, selectors.DefaultSelector() as selector:
            os.set_blocking(process.stdin.fileno(), False)
            selector.register(process.stdin, selectors.EVENT_WRITE)
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                self.signal.check()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"Claude 超时（{self.config.timeout_s} 秒）")
                for key, _ in selector.select(min(remaining, 0.2)):
                    if key.fileobj is process.stdin:
                        try:
                            offset += os.write(key.fd, prompt[offset:])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            selector.unregister(key.fd)
                            process.stdin.close()
                            continue
                        if offset == len(prompt):
                            selector.unregister(key.fd)
                            process.stdin.close()
                            self._seen()
                        continue
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fd)
                        continue
                    raw.write(chunk)
                    raw.flush()
                    *lines, pending = (pending + chunk).split(b"\n")
                    for line in lines:
                        self._read_line(line, session)
            if pending:
                self._read_line(pending, session)

    def _process(self, argv: list[str], session: str) -> int:
        env = self._environment()
        deadline = time.monotonic() + self.config.timeout_s
        prompt = (self.path / "prompt.md").read_bytes()
        with (self.path / "raw.jsonl").open("wb") as raw, (self.path / "stderr.log").open("wb") as stderr:
            process = subprocess.Popen(
                argv, cwd=self.cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=stderr, start_new_session=True,
            )
            try:
                write_json(self.path / "child.json", {"pgid": process.pid, "started": _process_start_time(process.pid)})
                self._stream(process, prompt, raw, session, deadline)
                with self.signal.interruptible():
                    returncode = process.wait(timeout=max(0, deadline - time.monotonic()))
                signal_residual_processes(process)
                return returncode
            except BaseException:
                terminate_process_group(process)
                raise
            finally:
                (self.path / "child.json").unlink(missing_ok=True)


def run_chat(rid: str, paths: Paths, config: Config) -> None:
    ChatRun(Store(paths).run(rid), paths, config).execute()
