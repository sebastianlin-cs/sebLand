"""Codex App Server over stdio and its conversation event mapping."""

import json
import os
import select
import signal
import subprocess
import time
from pathlib import Path

from sebland.chat.context import bound_tool_value
from sebland.chat.store import write_json
from sebland.proc import terminate_process_group
from sebland.runner import StopRequested, _process_start_time

APPROVALS = {
    "item/commandExecution/requestApproval": "commandExecution",
    "item/fileChange/requestApproval": "fileChange",
}
FILE_KINDS = {"add": "create", "update": "edit", "delete": "delete"}
USAGE_FIELDS = {
    "inputTokens": "input_tokens",
    "cachedInputTokens": "cache_read_tokens",
    "cacheWriteInputTokens": "cache_write_tokens",
    "outputTokens": "output_tokens",
    "reasoningOutputTokens": "reasoning_tokens",
}


def build_argv(executable: str, extra_args: list[str]) -> list[str]:
    return [executable, "app-server", "--listen", "stdio://",
            "-c", 'approval_policy="never"', "-c", 'sandbox_mode="read-only"', *extra_args]


class CodexEvents:
    def __init__(self, workdir, emit):
        self.workdir = workdir
        self.emit = emit
        self.thread_id = None
        self.turn_id = None
        self.model = None
        self.result = None
        self.total = None
        self.denials = []
        self.last_text = None
        self.final_text = None

    @property
    def reply(self) -> str | None:
        if self.result is None:
            return None
        return self.final_text if self.final_text is not None else self.last_text

    @property
    def error(self) -> str | None:
        if self.result and self.result.get("status") != "completed":
            error = (self.result.get("error") or {}).get("message")
            if isinstance(error, str) and error:
                return error
        return None

    def usage_since(self, baseline: dict) -> dict | None:
        if self.total is None:
            return None
        usage = {"models": [self.model]}
        for source, target in USAGE_FIELDS.items():
            usage[target] = self.total.get(source, 0) - baseline.get(source, 0)
        usage["input_tokens"] -= usage["cache_read_tokens"]
        if not usage["cache_write_tokens"]:
            del usage["cache_write_tokens"]
        return usage

    def feed(self, method: str, params: dict) -> None:
        if self.turn_id is None or params.get("threadId") != self.thread_id:
            return
        if method == "turn/completed":
            if params["turn"]["id"] == self.turn_id:
                self.result = params["turn"]
            return
        if params.get("turnId") != self.turn_id:
            return
        if method == "thread/tokenUsage/updated":
            self.total = params["tokenUsage"]["total"]
        elif method == "item/agentMessage/delta":
            self.emit("text.delta", item=params["itemId"], text=params["delta"])
        elif method in {"item/started", "item/completed"}:
            self._item(params["item"], method == "item/completed")

    def _item(self, item: dict, completed: bool) -> None:
        kind, ident = item["type"], item["id"]
        if kind == "agentMessage" and completed:
            text = item["text"]
            self.emit("text.done", item=ident, text=text)
            self.last_text = text
            if item.get("phase") == "final_answer":
                self.final_text = text
        elif kind in {"commandExecution", "fileChange", "mcpToolCall"}:
            if completed:
                self._tool_end(item)
            else:
                if kind == "commandExecution":
                    name = kind
                    data = {key: item.get(key) for key in ("command", "cwd")}
                elif kind == "fileChange":
                    name = kind
                    data = {"changes": [{key: change[key] for key in ("path", "kind")} for change in item["changes"]]}
                else:
                    name = f"{item['server']}.{item['tool']}"
                    data = item.get("arguments")
                self.emit("tool.start", item=ident, name=name, input=bound_tool_value(data))

    def _tool_end(self, item: dict) -> None:
        ok = item.get("status") == "completed"
        output = None
        if item["type"] == "commandExecution":
            ok = ok and item.get("exitCode") == 0
            output = {key: item.get(key) for key in ("exitCode", "aggregatedOutput")}
        elif item["type"] == "mcpToolCall":
            output = item.get("result") if ok else item.get("error")
        self.emit("tool.end", item=item["id"], ok=ok, output=bound_tool_value(output))
        if ok and item["type"] == "fileChange":
            for change in item["changes"]:
                kind = change["kind"]
                if move := kind.get("move_path"):
                    self._file_change(change["path"], "delete")
                    self._file_change(move, "create")
                elif kind["type"] in FILE_KINDS:
                    self._file_change(change["path"], FILE_KINDS[kind["type"]])

    def _file_change(self, raw_path: str, kind: str) -> None:
        path = (self.workdir / raw_path).resolve()
        outside = not path.is_relative_to(self.workdir)
        display = str(path if outside else path.relative_to(self.workdir))
        self.emit("file.change", path=display, kind=kind, outside=outside)
        if outside:
            self.emit("notice", level="warn", text=f"Codex 改了工作目录之外的文件：{display}")

    def server_request(self, frame: dict) -> dict:
        method = frame["method"]
        params = frame.get("params") or {}
        if method in APPROVALS:
            self.denials.append({
                "item": params.get("itemId", ""), "name": APPROVALS[method],
                "input": bound_tool_value({key: value for key, value in params.items()
                                           if key not in {"itemId", "threadId", "turnId"}}),
            })
            self.emit("notice", level="warn", text=f"Codex 的审批请求已拒绝：{method}")
            return {"id": frame["id"], "result": {"decision": "decline"}}
        self.emit("notice", level="warn", text=f"Codex 发来了不支持的请求：{method}")
        return {"id": frame["id"], "error": {"code": -32601, "message": "Method not supported"}}


def _process_table() -> dict[int, tuple[int, str]]:
    result = subprocess.run(
        ["ps", "-ax", "-o", "pid=,ppid=,stat=,lstart="],
        env={**os.environ, "LC_ALL": "C"}, capture_output=True, text=True, check=True,
    )
    table = {}
    for line in result.stdout.splitlines():
        pid, parent, status, started = line.split(maxsplit=3)
        if not status.startswith("Z"):
            table[int(pid)] = (int(parent), started)
    return table


def _descendants(pid: int) -> dict[int, str]:
    table = _process_table()
    parents = {pid}
    matches = {}
    while children := {child: started for child, (parent, started) in table.items()
                       if parent in parents and child not in matches and child != pid}:
        matches.update(children)
        parents = children.keys()
    return matches


def _terminate_descendants(descendants: dict[int, str]) -> None:
    if not descendants:
        return
    deadline = time.monotonic() + 10
    for sig in (signal.SIGTERM, signal.SIGKILL):
        table = _process_table()
        for pid, started in reversed(tuple(descendants.items())):
            if pid not in table or table[pid][1] != started:
                continue
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        while time.monotonic() < deadline:
            table = _process_table()
            descendants = {pid: started for pid, started in descendants.items()
                           if pid in table and table[pid][1] == started}
            if not descendants:
                return
            time.sleep(0.05)
        deadline = time.monotonic() + 1


class AppServer:
    def __init__(self, process, raw, mapper, stop, timeout):
        self.process = process
        self.raw = raw
        self.events = mapper
        self.stop = stop
        self.deadline = time.monotonic() + timeout
        self.timeout = timeout
        self.buffer = bytearray()
        self.request_id = 0
        self.starting_turn = False
        self.interrupting = False
        self.descendants = {}
        os.set_blocking(process.stdin.fileno(), False)

    def _remaining(self) -> float:
        if not self.interrupting:
            self.stop.check()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"Codex 超时（{self.timeout} 秒）")
        return min(0.1, remaining)

    def _log(self, direction: str, payload: dict) -> None:
        self.raw.write(json.dumps({"direction": direction, **payload}, ensure_ascii=False) + "\n")
        self.raw.flush()

    def send(self, frame: dict) -> None:
        data = memoryview((json.dumps(frame, ensure_ascii=False) + "\n").encode())
        while data:
            if not select.select([], [self.process.stdin], [], self._remaining())[1]:
                continue
            try:
                data = data[os.write(self.process.stdin.fileno(), data):]
            except BlockingIOError:
                continue
            except BrokenPipeError as exc:
                raise EOFError from exc
        self._log("client_to_server", {"rpc": frame})

    def _line(self) -> bytes:
        while True:
            wait = self._remaining()
            end = self.buffer.find(b"\n")
            if end >= 0:
                line = bytes(self.buffer[:end])
                del self.buffer[:end + 1]
                return line
            if select.select([self.process.stdout], [], [], wait)[0]:
                data = os.read(self.process.stdout.fileno(), 65536)
                if data:
                    self.buffer.extend(data)
                    continue
            elif self.process.poll() is None:
                continue
            if self.buffer:
                line = bytes(self.buffer)
                self.buffer.clear()
                return line
            raise EOFError

    def receive(self) -> dict:
        while True:
            line = self._line()
            try:
                frame = json.loads(line)
            except ValueError:
                self._log("server_to_client", {"text": line.decode(errors="replace")})
                continue
            self._log("server_to_client", {"rpc": frame})
            if not isinstance(frame, dict):
                continue
            if "method" not in frame:
                return frame
            if "id" in frame:
                self.send(self.events.server_request(frame))
                continue
            method, params = frame["method"], frame.get("params") or {}
            if (self.starting_turn and method == "turn/started" and self.events.turn_id is None
                    and params.get("threadId") == self.events.thread_id):
                self.events.turn_id = params["turn"]["id"]
            if (method == "item/started" and params.get("threadId") == self.events.thread_id
                    and params.get("turnId") == self.events.turn_id
                    and params.get("item", {}).get("type") == "commandExecution"):
                # The leader can exit before an active tool produces a terminal frame.
                self.descendants.update(_descendants(self.process.pid))
            self.events.feed(method, params)
            return frame

    def call(self, method: str, params: dict) -> dict:
        self.request_id += 1
        ident = self.request_id
        self.send({"id": ident, "method": method, "params": params})
        while True:
            frame = self.receive()
            if "method" in frame or frame.get("id") != ident:
                continue
            if "error" in frame:
                raise ValueError(f"Codex {method}：{frame['error'].get('message', frame['error'])}")
            return frame["result"]

    def turn(self, agent, skill_dir, session, prompt, on_thread, on_turn):
        self.call("initialize", {
            "clientInfo": {"name": "sebland", "version": "0.1.0"},
            "capabilities": {"experimentalApi": True},
        })
        self.send({"method": "initialized"})
        self.call("skills/extraRoots/set", {"extraRoots": [str(skill_dir)] if skill_dir.is_dir() else []})
        sandbox = "workspace-write" if agent["access"] == "write" else "read-only"
        sandbox_type = "workspaceWrite" if agent["access"] == "write" else "readOnly"
        params = {"sandbox": sandbox, "approvalPolicy": "never"}
        if session is None:
            params.update(developerInstructions=agent["instructions"], ephemeral=False)
            if agent["model"]:
                params["model"] = agent["model"]
            result = self.call("thread/start", params)
        else:
            params.update(threadId=session, excludeTurns=True)
            result = self.call("thread/resume", params)
        cwd = result.get("cwd")
        if not isinstance(cwd, str) or not Path(cwd).is_absolute() or Path(cwd).resolve() != self.events.workdir:
            raise ValueError(f"Codex 工作目录不符，预期 {self.events.workdir}，实际 {cwd}")
        actual_sandbox = (result.get("sandbox") or {}).get("type")
        if actual_sandbox != sandbox_type:
            raise ValueError(f"Codex 沙箱不符，预期 {sandbox_type}，实际 {actual_sandbox}")
        self.events.thread_id = result["thread"]["id"]
        self.events.model = result["model"]
        on_thread(self.events.thread_id, self.events.model)
        self.starting_turn = True
        result = self.call("turn/start", {
            "threadId": self.events.thread_id,
            "input": [{"type": "text", "text": prompt, "text_elements": []}],
        })
        self.events.turn_id = result["turn"]["id"]
        on_turn()
        while self.events.result is None:
            self.receive()

    def interrupt(self) -> bool:
        if self.events.turn_id is None:
            return False
        if self.events.result is not None:
            return True
        # Interrupt can make an intermediate parent exit before stdin closes.
        self.descendants.update(_descendants(self.process.pid))
        self.interrupting = True
        self.deadline = time.monotonic() + 2
        try:
            self.send({"id": self.request_id + 1, "method": "turn/interrupt",
                       "params": {"threadId": self.events.thread_id, "turnId": self.events.turn_id}})
            while self.events.result is None:
                self.receive()
        except (EOFError, TimeoutError):
            return False
        return True

    def close(self, *, graceful: bool) -> None:
        self.descendants.update(_descendants(self.process.pid))
        try:
            if graceful:
                self.process.stdin.close()
                self._wait_for_exit()
            if self.process.poll() is None:
                if graceful:
                    self.descendants.update(_descendants(self.process.pid))
                terminate_process_group(self.process)
        finally:
            self.process.stdin.close()
            self.process.stdout.close()
            _terminate_descendants(self.descendants)

    def _wait_for_exit(self) -> None:
        # Drain late frames so the App Server can exit even if it is still writing to stdout.
        self.interrupting = True
        self.deadline = time.monotonic() + 5
        try:
            while True:
                self.receive()
        except (EOFError, TimeoutError, BrokenPipeError, ValueError):
            try:
                self.process.wait(timeout=max(0, self.deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                pass


def run_app_server(*, argv, env, path: Path, mapper: CodexEvents, stop, timeout,
                   agent, skill_dir, session, prompt, on_thread, on_turn) -> int:
    with (path / "raw.jsonl").open("w", encoding="utf-8") as raw, (path / "stderr.log").open("wb") as stderr:
        process = subprocess.Popen(argv, cwd=mapper.workdir, env=env, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=stderr, start_new_session=True)
        app = None
        graceful = False
        try:
            write_json(path / "child.json", {"pgid": process.pid, "started": _process_start_time(process.pid)})
            app = AppServer(process, raw, mapper, stop, timeout)
            app.turn(agent, skill_dir, session, prompt, on_thread, on_turn)
            graceful = True
        except EOFError:
            graceful = True
        except (StopRequested, TimeoutError):
            if app is not None:
                graceful = app.interrupt()
            raise
        finally:
            try:
                if app is None:
                    terminate_process_group(process)
                    process.stdin.close()
                    process.stdout.close()
                else:
                    app.close(graceful=graceful)
            finally:
                (path / "child.json").unlink(missing_ok=True)
        return process.returncode
