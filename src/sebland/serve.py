"""仅监听回环地址的本地 JSON、SSE 和静态文件服务。"""

import hmac
import json
import mimetypes
import re
import secrets
import shutil
import signal
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import chain
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from sebland import taskops
from sebland.chat import git, runner
from sebland.chat.service import LocalService
from sebland.chat.store import Problem, read_json
from sebland.chat.watch import ThreadWatch
from sebland.paths import Paths

ERROR_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    409: "conflict", 422: "invalid", 500: "internal",
}

CLOSED = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError)


def _encode(body) -> bytes:
    return json.dumps(body, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def _number(query: dict, key: str, default: int, *, minimum: int = 0, maximum: int = 2**63 - 1) -> int:
    values = query.get(key)
    if values is None:
        return default
    value = values[0]
    if len(values) != 1 or not re.fullmatch(r"[0-9]{1,19}", value):
        raise Problem(422, f"{key} 必须是整数")
    number = int(value)
    if not minimum <= number <= maximum:
        raise Problem(422, f"{key} 超出允许范围")
    return number


def _frame(kind: str, data: dict, cursor: str | None = None) -> bytes:
    prefix = f"id: {cursor}\n" if cursor is not None else ""
    return f"{prefix}event: {kind}\ndata: ".encode() + _encode(data) + b"\n\n"


class Server(ThreadingHTTPServer):
    request_queue_size = 32

    def __init__(self, paths: Paths, *, ui: Path | None = None, port: int = 0,
                 poll_interval: float = 0.2, ping_interval: float = 15):
        self.local = LocalService(paths)
        self.ui = ui
        self.token = secrets.token_hex(32)
        self.poll_interval = poll_interval
        self.ping_interval = ping_interval
        self.stopping = threading.Event()
        super().__init__(("127.0.0.1", port), Handler)
        self.host_header = f"127.0.0.1:{self.server_port}"
        self.timeout = 0.2

    def tick(self) -> Iterator[bool]:
        heartbeat = time.monotonic() + self.ping_interval
        while not self.stopping.wait(self.poll_interval):
            now = time.monotonic()
            due = now >= heartbeat
            if due:
                heartbeat = now + self.ping_interval
            yield due

    def thread_stream(self, thread: Path, initial: dict) -> Iterator[bytes]:
        cursor = int(initial["next"])
        watch = ThreadWatch(thread, self.local.paths)
        # Events appended during replay setup still belong in the live stream.
        pending = [event for event in watch.new_events() if int(event["cursor"]) > cursor]
        previous = watch.task_summaries()
        for event in initial["events"]:
            yield _frame(event["type"], event, event["cursor"])
        for ping in self.tick():
            if not (thread / "thread.json").is_file():
                break
            for event in chain(pending, watch.new_events()):
                event_cursor = int(event["cursor"])
                if event_cursor <= cursor:
                    continue
                cursor = event_cursor
                yield _frame(event["type"], event, event["cursor"])
            pending.clear()
            watch.check_runs()
            current = watch.task_summaries()
            for task, summary in current.items():
                if summary != previous.get(task):
                    detail = taskops.detail(self.local.task_path(task))
                    current[task] = {key: detail[key] for key in summary}
                    if current[task] != previous.get(task):
                        yield _frame("task.update", detail)
            previous = current
            if ping:
                yield b": ping\n\n"

    def _stream_state(
        self, watches: dict[Path, ThreadWatch], *, notify: bool,
    ) -> tuple[dict, list[tuple[str, dict]], dict, list[dict]]:
        threads, completed, tasks, notices = {}, [], {}, []
        orchestrator_enabled = self.local.orchestrator_enabled()
        seen = set()
        for path in self.local.store.threads():
            if path not in watches:
                watches[path] = ThreadWatch(path, self.local.paths)
            watch = watches[path]
            try:
                running, finished_runs = watch.poll_runs(notify=notify)
                thread_tasks = watch.task_summaries()
                orchestrator = watch.orchestrator() if orchestrator_enabled else None
            except FileNotFoundError:
                if not (path / "thread.json").is_file():
                    continue
                raise
            seen.add(path)
            status = "idle"
            if running or (orchestrator and orchestrator["status"] == "thinking"):
                status = "running"
            elif (orchestrator and orchestrator["pending"]) or any(
                task["status"] == "waiting_user" for task in thread_tasks.values()
            ):
                status = "waiting"
            threads[path.name] = {"thread": path.name, "project": path.parent.parent.name, "status": status}
            completed.extend((path.name, run) for run in finished_runs)
            notices.extend({"thread": path.name, **notice} for notice in watch.orchestrator_notices)
            tasks.update(((path.name, tid), task) for tid, task in thread_tasks.items())
        for path in watches.keys() - seen:
            del watches[path]
        return threads, completed, tasks, notices

    def global_stream(self) -> Iterator[bytes]:
        watches: dict[Path, ThreadWatch] = {}
        threads, _, tasks, _ = self._stream_state(watches, notify=False)
        for value in threads.values():
            yield _frame("thread.status", value)
        for ping in self.tick():
            next_threads, completed, next_tasks, notices = self._stream_state(watches, notify=True)
            for thread, value in next_threads.items():
                if value != threads.get(thread):
                    yield _frame("thread.status", value)
            for thread, run in completed:
                result = {"done": "运行完成", "failed": "运行失败", "stopped": "运行已停止"}[run["status"]]
                yield _frame("notify", {"thread": thread, "title": f"@{run['agent']} {result}",
                                        "body": run["error"] or result})
            for key, task in next_tasks.items():
                old = tasks.get(key)
                if task["status"] == "waiting_user" and (old is None or old["status"] != "waiting_user"):
                    yield _frame("notify", {"thread": key[0], "title": task["title"], "body": "任务在等你"})
            for notice in notices:
                yield _frame("notify", notice)
            threads, tasks = next_threads, next_tasks
            if ping:
                yield b": ping\n\n"


class Handler(BaseHTTPRequestHandler):
    server: Server

    def log_message(self, fmt, *args) -> None:
        if fmt != '"%s" %s %s' or not str(args[1]).startswith(("2", "3")):
            super().log_message(fmt, *args)

    def _json(self, status: int, body) -> None:
        content = b"" if status == 204 else _encode(body)
        self.send_response(status)
        if status != 204:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def send_error(self, code, message=None, explain=None):
        code = code if code in ERROR_CODES else 400
        self._json(code, {"error": {"code": ERROR_CODES[code], "message": "HTTP 请求无效"}})

    def _guard(self, api: bool) -> None:
        if self.headers.get_all("Host") != [self.server.host_header]:
            raise Problem(403, "Host 必须与本地服务一致")
        if api:
            origins = self.headers.get_all("Origin")
            if origins is not None and origins != [f"http://{self.server.host_header}"]:
                raise Problem(403, "Origin 必须与本地服务同源")
            auth = self.headers.get_all("Authorization") or []
            expected = f"Bearer {self.server.token}".encode()
            if len(auth) != 1 or not hmac.compare_digest(auth[0].encode("latin-1"), expected):
                raise Problem(401, "本地服务令牌缺失或无效")

    def _body(self) -> dict:
        lengths = self.headers.get_all("Content-Length") or ["0"]
        if self.headers.get_all("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,19}", lengths[0]):
            raise Problem(400, "请求长度无效")
        size = int(lengths[0])
        if not size:
            return {}
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError()
            value = json.loads(raw.decode("utf-8"))
            # Reject invalid Unicode scalar values, including escaped lone surrogates.
            json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            if not isinstance(value, dict):
                raise ValueError()
        except (ValueError, OverflowError, RecursionError) as exc:
            raise Problem(400, "请求必须是有效的 UTF-8 JSON 对象") from exc
        return value

    def _static(self, path: str) -> None:
        if self.command not in ("GET", "HEAD") or self.server.ui is None:
            raise Problem(404, "路径不存在")
        try:
            target = (self.server.ui / (path.lstrip("/") or "index.html")).resolve()
        except (OSError, RuntimeError, ValueError) as exc:
            raise Problem(404, "文件不存在") from exc
        if not target.is_relative_to(self.server.ui):
            raise Problem(403, "路径超出了界面目录")
        if not target.is_file():
            raise Problem(404, "文件不存在")
        with target.open("rb") as content:
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(target)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(target.stat().st_size))
            self.end_headers()
            if self.command == "GET":
                shutil.copyfileobj(content, self.wfile)

    def _send_stream(self, stream: Iterator[bytes]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            for frame in stream:
                self.wfile.write(frame)
                self.wfile.flush()
        except CLOSED:
            pass
        except Exception:
            traceback.print_exc()

    def _api(self, parts: list[str], query: dict) -> tuple[int, object]:
        local = self.server.local
        method = self.command
        body = self._body() if method in ("POST", "PUT", "PATCH") else {}
        mutates_chat = method in ("POST", "PUT", "PATCH", "DELETE") and parts[:1] != ["tasks"]
        lock = local.mutation_lock() if mutates_chat else nullcontext()
        with lock:
            match method, parts:
                case "GET", ["projects"]:
                    return 200, {"projects": local.list_projects()}
                case "POST", ["projects"]:
                    return 201, local.add_project(body)
                case "PATCH", ["projects", pid]:
                    return 200, local.patch_project(local.store.project(pid), body)
                case "DELETE", ["projects", pid]:
                    local.delete_project(local.store.project(pid))
                    return 204, None
                case "GET", ["projects", pid, "threads"]:
                    return 200, {"threads": local.list_threads(local.store.project(pid))}
                case "POST", ["projects", pid, "threads"]:
                    return 201, local.create_thread(local.store.project(pid), body)
                case "GET", ["projects", pid, "tasks"]:
                    return 200, {"tasks": local.project_tasks(local.store.project(pid))}
                case "GET", ["threads", tid]:
                    return 200, local.thread(local.store.thread(tid))
                case "PATCH", ["threads", tid]:
                    return 200, local.patch_thread(local.store.thread(tid), body)
                case "POST", ["threads", tid, "agents", name, "reset"]:
                    return 200, local.reset(local.store.thread(tid), name)
                case "GET", ["threads", tid, "events"]:
                    after = _number(query, "after", 0)
                    limit = _number(query, "limit", 1000, minimum=1, maximum=5000)
                    return 200, local.history(local.store.thread(tid), after, limit)
                case "POST", ["threads", tid, "messages"]:
                    return 202, local.message(local.store.thread(tid), body)
                case "GET", ["orchestrator"]:
                    return 200, local.orchestrator_info()
                case "POST", ["threads", tid, "orchestrator", "requests", ref]:
                    return 200, local.resolve_orchestrator_request(local.store.thread(tid), ref, body)
                case "POST", ["threads", tid, "orchestrator", "stop"]:
                    return 200, local.stop_orchestrator(local.store.thread(tid))
                case "GET", ["runs", rid]:
                    return 200, runner.read_run(local.store.run(rid))
                case "POST", ["runs", rid, "stop"]:
                    return 202, runner.stop(local.store.run(rid))
                case "GET", ["threads", tid, "diff"]:
                    path = local.store.thread(tid)
                    return 200, git.diff(read_json(path / "thread.json")["workdir"])
                case "POST", ["threads", tid, "commit"]:
                    return 201, local.commit(local.store.thread(tid), body)
                case "GET", ["agents"]:
                    with local.mutation_lock():
                        local.agents.ensure_defaults()
                        names = local.agents.names()
                        for name in names:
                            local.agents.plugin(name)
                        return 200, {"agents": [local.agents.read(name) for name in names]}
                case "POST", ["agents"]:
                    return 201, local.agents.save(body)
                case "PUT", ["agents", name]:
                    return 200, local.agents.save(body, name)
                case "DELETE", ["agents", name]:
                    local.agents.delete(name)
                    return 204, None
                case "GET", ["tasks", task]:
                    return 200, taskops.detail(local.task_path(task))
                case "POST", ["tasks", task, action]:
                    return 200, local.task_action(task, action, body)
        raise Problem(404, "接口不存在")

    def _handle(self) -> None:
        self.close_connection = True
        try:
            self._guard(False)
            try:
                url = urlsplit(self.path)
                path = unquote(url.path, errors="strict")
            except ValueError as exc:
                raise Problem(400, "请求路径无效") from exc
            if url.netloc or not path.startswith("/") or "\0" in path:
                raise Problem(400, "请求路径无效")
            api = path == "/api" or path.startswith("/api/")
            self._guard(api)
            if not api:
                self._static(path)
                return
            parts = path.split("/")[2:]
            query = parse_qs(url.query, keep_blank_values=True)
            if self.command == "GET" and parts == ["stream"]:
                self._send_stream(self.server.global_stream())
            elif self.command == "GET" and len(parts) == 3 and parts[0] == "threads" and parts[2] == "stream":
                thread = self.server.local.store.thread(parts[1])
                after = _number(query, "after", 0)
                initial = self.server.local.history(thread, after)
                self._send_stream(self.server.thread_stream(thread, initial))
            else:
                status, response = self._api(parts, query)
                self._json(status, response)
        except CLOSED:
            pass
        except Problem as exc:
            self._json(exc.status, {"error": {"code": ERROR_CODES[exc.status], "message": str(exc)}})
        except FileNotFoundError as exc:
            # Project deletion may race an independent GET.
            missing = Path(exc.filename) if exc.filename else None
            if missing and missing.is_relative_to(self.server.local.paths.projects) and not missing.parent.exists():
                self._json(404, {"error": {"code": "not_found", "message": "记录已删除"}})
            else:
                traceback.print_exc()
                self._json(500, {"error": {"code": "internal", "message": "本地服务发生错误"}})
        except Exception:
            traceback.print_exc()
            self._json(500, {"error": {"code": "internal", "message": "本地服务发生错误"}})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = _handle


def serve(paths: Paths, *, ui: Path | None, port: int) -> int:
    if not 0 <= port <= 65535:
        raise ValueError("端口必须在 0 到 65535 之间")
    if ui is not None:
        ui = ui.resolve()
        if not ui.is_dir():
            raise ValueError("界面目录不存在")
    with Server(paths, ui=ui, port=port) as server:
        def stop(_signum, _frame):
            server.stopping.set()

        old_handlers = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
        try:
            print(json.dumps({"port": server.server_port, "token": server.token}), flush=True)
            while not server.stopping.is_set():
                server.handle_request()
        finally:
            for sig, handler in old_handlers.items():
                signal.signal(sig, handler)
    return 0
