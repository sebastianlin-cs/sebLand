"""中控的后台循环、历史修复、状态与停止。"""

import fcntl
import json
import os
import signal
import sys
import time
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from tempfile import NamedTemporaryFile

from sebland.background import runner_marker_is_active
from sebland.chat.agents import Agents
from sebland.chat.context import REPLY_LIMIT
from sebland.chat.store import Problem, Store, append, events, locked, read_json
from sebland.config import OrchestratorConfig, load_config
from sebland.orchestrator.deepseek import DeepSeek
from sebland.orchestrator.prompt import system_prompt, triggers_turn, turn_input
from sebland.orchestrator.provider import ProviderError, Usage, estimate
from sebland.orchestrator.tools import TOOLS, Tools, read_state, save_state
from sebland.paths import Paths
from sebland.runner import StopRequested, _StopSignal
from sebland.state import now_iso

MAX_CALLS = 20
UNEXPECTED_EXIT = "中控进程意外退出"
COST_LIMIT = "中控在这个会话的花费已到上限"
CALL_LIMIT = "中控这一轮调用了 20 次模型，先停下；发消息可以让它继续"
INTERRUPTED_TOOL = {"error": "中控进程中断，这个调用没有执行"}


def set_status(thread: Path, state: dict, status: str, error: str | None = None) -> None:
    """调用方持有 thread.lock。"""
    state.update(status=status, error=error)
    save_state(thread, state)
    data = {"status": status}
    if error is not None:
        data["error"] = error
    append(thread, "orchestrator.status", **data)


def turn_active(thread: Path) -> bool:
    path = thread / "orchestrator" / "turn.lock"
    try:
        with path.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except FileNotFoundError:
        pass
    return False


def view_state(thread: Path, *, under_lock: bool = False) -> dict:
    state = read_state(thread)
    if state["status"] == "thinking" and not turn_active(thread):
        with nullcontext() if under_lock else locked(thread / "thread.lock"):
            state = read_state(thread)
            if state["status"] == "thinking" and not turn_active(thread):
                set_status(thread, state, "idle", UNEXPECTED_EXIT)
    return {key: state[key] for key in ("status", "error", "pending", "cost_usd")}


@contextmanager
def _turn_marker(directory: Path):
    path = directory / "turn.pid"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, prefix=".turn-", delete=False) as marker:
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


def _owner(path: Path) -> tuple[int, int, int] | None:
    try:
        with path.open(encoding="utf-8") as marker:
            if runner_marker_is_active(marker, path):
                identity = os.fstat(marker.fileno())
                pid = json.load(marker).get("pid")
                if type(pid) is int and 1 < pid < 2**31:
                    return pid, identity.st_dev, identity.st_ino
    except (FileNotFoundError, ValueError):
        pass
    return None


def stop(thread: Path) -> None:
    path = thread / "orchestrator" / "turn.pid"
    with locked(thread / "thread.lock"):
        set_status(thread, read_state(thread), "stopped")
        owner = _owner(path)
    if owner is not None:
        deadline = time.monotonic() + 5
        try:
            if _owner(path) == owner:
                os.kill(owner[0], signal.SIGTERM)
            while turn_active(thread) and time.monotonic() < deadline:
                time.sleep(0.025)
            if _owner(path) == owner:
                os.kill(owner[0], signal.SIGKILL)
                deadline = time.monotonic() + 1
                while turn_active(thread) and time.monotonic() < deadline:
                    time.sleep(0.025)
        except ProcessLookupError:
            pass
    with locked(thread / "thread.lock"):
        state = read_state(thread)
        for request in state["pending"]:
            append(thread, "orchestrator.resolve", request=request["id"], action="cancel", reason="停止了中控")
        state["pending"] = []
        save_state(thread, state)


def _append_line(path: Path, value: dict) -> None:
    with path.open("ab") as stream:
        stream.write((json.dumps(value, ensure_ascii=True, separators=(",", ":")) + "\n").encode())


def _history(path: Path) -> list[dict]:
    try:
        with path.open("r+b") as stream:
            history = []
            while line := stream.readline():
                if not line.endswith(b"\n"):
                    stream.truncate(stream.tell() - len(line))
                    break
                history.append(json.loads(line))
            return history
    except FileNotFoundError:
        return []


def _wire_messages(history: list[dict]) -> list[dict]:
    messages = []
    for record in history:
        if record["role"] != "user":
            messages.append(record)
            continue
        text = record["content"]
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"] += "\n\n" + text
        else:
            messages.append({"role": "user", "content": text})
    return messages


def _tool_message(call_id: str, result: dict) -> dict:
    return {
        "role": "tool", "tool_call_id": call_id,
        "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
    }


def _estimate_interrupted(config: OrchestratorConfig, system: str, messages: list[dict]) -> Usage:
    # A signal can interrupt the provider before it returns its own request-size estimate.
    payload = {
        "model": config.model, "messages": [{"role": "system", "content": system}, *messages],
        "stream": True, "stream_options": {"include_usage": True}, "max_tokens": config.max_tokens,
        "thinking": {"type": "disabled" if config.reasoning_effort == "none" else "enabled"},
        "tools": [{"type": "function", "function": tool} for tool in TOOLS], "tool_choice": "auto",
    }
    if config.reasoning_effort != "none":
        payload["reasoning_effort"] = config.reasoning_effort
    return estimate(len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()), config)


class Orchestrator:
    def __init__(self, paths: Paths, thread: Path):
        self.paths = paths
        self.thread = thread
        self.directory = thread / "orchestrator"
        self.thread_lock = thread / "thread.lock"
        self.history_file = self.directory / "history.jsonl"
        self.history: list[dict] = []
        self.boundary = 0
        self.cursor = 0
        self.signal = _StopSignal()
        self.tools = Tools(paths, thread)

    def _take_lock(self, owner: ExitStack) -> bool:
        deadline = time.monotonic() + 0.1
        while not self.signal.requested:
            try:
                owner.enter_context(locked(self.directory / "turn.lock", blocking=False))
                return True
            except FileNotFoundError:
                return False
            except BlockingIOError:
                if _owner(self.directory / "turn.pid") is not None or time.monotonic() >= deadline:
                    return False
                # A reader probing turn.lock holds it briefly without publishing a PID.
                time.sleep(0.005)
        return False

    def execute(self) -> None:
        previous = signal.signal(signal.SIGTERM, self.signal.receive)
        try:
            while not self.signal.requested:
                with ExitStack() as owner:
                    if not self._take_lock(owner):
                        return
                    owner.enter_context(_turn_marker(self.directory))
                    self._turn()
                # A wake that raced the final state update may have found the lock held.
                if self.signal.requested or read_state(self.thread)["status"] == "stopped":
                    return
                if not any(triggers_turn(self.thread, event) for event in events(self.thread, self.boundary)):
                    return
        finally:
            signal.signal(signal.SIGTERM, previous)

    def _turn(self) -> None:
        self.history = _history(self.history_file)
        self.cursor = next((int(item["cursor"]) for item in reversed(self.history) if "cursor" in item), 0)
        with locked(self.thread_lock):
            recent = list(events(self.thread, self.cursor))
            self.boundary = int(recent[-1]["cursor"]) if recent else self.cursor
            state = read_state(self.thread)
            if state["status"] == "stopped" or not any(triggers_turn(self.thread, item) for item in recent):
                return
            set_status(self.thread, state, "thinking")
        error = None
        try:
            self.signal.check()
            config = load_config(self.paths.config).orchestrator
            if config.provider:
                self._repair_history()
                error = self._complete_turn(config)
        except StopRequested:
            return
        except (ProviderError, ValueError) as exc:
            error = str(exc)
        except Exception as exc:
            print(f"中控内部错误：{type(exc).__name__}", file=sys.stderr)
            error = "中控内部错误，请查看 turn.log"
        finally:
            with locked(self.thread_lock):
                state = read_state(self.thread)
                if state["status"] == "thinking" and not self.signal.requested:
                    set_status(self.thread, state, "idle", error)

    def _add(self, record: dict) -> None:
        _append_line(self.history_file, record)
        self.history.append(record)

    def _repair_history(self) -> None:
        for index in range(len(self.history) - 1, -1, -1):
            item = self.history[index]
            if item["role"] == "assistant":
                break
        else:
            return
        tool_results = {item.get("tool_call_id") for item in self.history[index + 1:]}
        missing = [call["id"] for call in self.history[index].get("tool_calls", []) if call["id"] not in tool_results]
        if not missing:
            self.tools.intent_file.unlink(missing_ok=True)
            return
        results = {}
        for event in events(self.thread):
            data = event["data"]
            if data.get("call") not in missing:
                continue
            if event["type"] == "orchestrator.delegate":
                results[data["call"]] = {"run": event["run"], "status": "queued"}
            elif event["type"] == "orchestrator.request":
                request = data["request"]
                status = "waiting_confirmation" if request["kind"] == "confirm" else "waiting"
                results[data["call"]] = {"request": request["id"], "status": status}
        recovered = self.tools.recover_intent(set(missing) - results.keys())
        if recovered:
            call_id, result = recovered
            results[call_id] = result
        for call_id in missing:
            self._add(_tool_message(call_id, results.get(call_id, INTERRUPTED_TOOL)))
        self.tools.intent_file.unlink(missing_ok=True)

    def _prepare(self, config: OrchestratorConfig) -> list[dict]:
        with locked(self.thread_lock):
            self.signal.check()
            state = read_state(self.thread)
            if state["status"] == "stopped":
                raise StopRequested
            if config.max_cost_usd_per_thread and state["cost_usd"] >= config.max_cost_usd_per_thread:
                raise ValueError(COST_LIMIT)
            recent = list(events(self.thread, self.cursor))
            if recent:
                self.cursor = self.boundary = int(recent[-1]["cursor"])
            text = turn_input(self.thread, recent, state["pending"])
            if text:
                self._add({"role": "user", "content": text, "cursor": str(self.cursor)})
        return _wire_messages(self.history)

    def _complete_turn(self, config: OrchestratorConfig) -> str | None:
        project = read_json(self.thread.parent.parent / "project.json")
        thread = read_json(self.thread / "thread.json")
        agents = Agents(self.paths)
        system = system_prompt(project, thread, [agents.read(name) for name in agents.names()])
        provider = DeepSeek(config)
        retrying = False
        for _ in range(MAX_CALLS):
            messages = self._prepare(config)
            self.signal.check()
            started = time.monotonic()
            try:
                with self.signal.interruptible():
                    completion = provider.complete(system=system, messages=messages, tools=TOOLS)
            except StopRequested:
                self._record(
                    _estimate_interrupted(config, system, messages), config.model,
                    time.monotonic() - started, error="stopped",
                )
                raise
            except ProviderError as exc:
                usage = exc.usage or Usage(0, 0, 0, 0, 0, False)
                self._record(usage, config.model, time.monotonic() - started,
                             request_id=exc.request_id, error=exc.kind)
                if exc.kind in {"timeout", "incomplete"} and not retrying:
                    retrying = True
                    continue
                return str(exc)
            retrying = False
            self._record(completion.usage, completion.model, completion.duration_s,
                         request_id=completion.request_id, finish_reason=completion.finish_reason)
            self.signal.check()
            if completion.finish_reason == "length":
                reasoning = completion.usage.reasoning_tokens
                detail = f"（其中思考 {reasoning} 个 token）" if reasoning else ""
                return f"中控的输出超过了 max_tokens{detail}。再发一条消息可以让它继续"
            with locked(self.thread_lock):
                if read_state(self.thread)["status"] == "stopped":
                    raise StopRequested
                self._add(completion.message)
                text = completion.message.get("content")
                if text:
                    append(self.thread, "message.orchestrator", text=text[:REPLY_LIMIT], truncated=len(text) > REPLY_LIMIT)
            if not completion.tool_calls:
                return None
            for call in completion.tool_calls:
                self.signal.check()
                self._add(_tool_message(call.id, self.tools.execute(call)))
        return CALL_LIMIT

    def _record(
        self, usage: Usage, model: str, duration: float, *, request_id: str | None = None,
        finish_reason: str | None = None, error: str | None = None,
    ) -> None:
        with locked(self.thread_lock):
            data = {"model": model, **usage.event_data()}
            state = read_state(self.thread)
            state["cost_usd"] += usage.cost_usd
            save_state(self.thread, state)
            append(self.thread, "orchestrator.usage", **data)
            _append_line(self.directory / "calls.jsonl", {
                "ts": now_iso(), "duration_s": duration, "request_id": request_id,
                "finish_reason": finish_reason, "error": error, **data,
            })


def run_orchestrator(tid: str, paths: Paths) -> None:
    try:
        thread = Store(paths).thread(tid)
    except Problem as exc:
        if exc.status == 404:
            return
        raise
    Orchestrator(paths, thread).execute()
