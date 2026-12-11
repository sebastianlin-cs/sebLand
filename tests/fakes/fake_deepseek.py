"""供 provider 与中控进程共用的本机 DeepSeek 假服务。"""

import json
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from time import sleep


@dataclass(frozen=True)
class Stream:
    frames: list[bytes]
    disconnect_after: int | None = None
    pause_after: dict[int, float] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    wait_after: dict[int, Event] = field(default_factory=dict)


@dataclass(frozen=True)
class Error:
    status: int
    message: str = "假服务错误"
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Redirect:
    location: str
    status: int = 302


@dataclass(frozen=True)
class Request:
    path: str
    headers: dict[str, str]
    body: dict


@dataclass
class FakeDeepSeek:
    base_url: str
    requests: list[Request]


@contextmanager
def fake_deepseek(*responses: Stream | Error | Redirect | Callable[[Request], Stream | Error | Redirect]):
    script = deque(responses)
    requests = []
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def do_POST(self):
            length = int(self.headers["Content-Length"])
            request = Request(
                self.path, {name.lower(): value for name, value in self.headers.items()},
                json.loads(self.rfile.read(length)),
            )
            with lock:
                requests.append(request)
                reply = script.popleft() if script else Error(500, "假服务已用完安排的响应")
            if callable(reply):
                reply = reply(request)
            self.close_connection = True
            with suppress(OSError):
                if isinstance(reply, Stream):
                    self._stream(reply)
                elif isinstance(reply, Redirect):
                    self._response(reply.status, b"", {"Location": reply.location})
                else:
                    data = json.dumps({"error": {"message": reply.message}}).encode("utf-8")
                    self._response(reply.status, data, reply.headers)

        def _response(self, status, data, headers):
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def _stream(self, reply):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            for name, value in reply.headers.items():
                self.send_header(name, value)
            self.end_headers()
            for number, frame in enumerate(reply.frames, start=1):
                if frame:
                    self.wfile.write(f"{len(frame):X}\r\n".encode() + frame + b"\r\n")
                    self.wfile.flush()
                if reply.disconnect_after == number:
                    return
                if number in reply.pause_after:
                    sleep(reply.pause_after[number])
                if number in reply.wait_after:
                    reply.wait_after[number].wait(timeout=5)
            self.wfile.write(b"0\r\n\r\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield FakeDeepSeek(f"http://127.0.0.1:{server.server_port}", requests)
        finally:
            server.shutdown()
            thread.join()


def data_frame(*, choices: list[dict], usage: dict | None = None) -> bytes:
    data = {"choices": choices, "usage": usage}
    return b"data: " + json.dumps(data, ensure_ascii=False).encode("utf-8") + b"\n\n"


def delta_frame(**delta) -> bytes:
    return data_frame(choices=[{"index": 0, "delta": delta, "finish_reason": None}])


def text_frame(text: str) -> bytes:
    return delta_frame(content=text)


def reasoning_frame(text: str) -> bytes:
    return delta_frame(reasoning_content=text)


def tool_frames(index: int, call_id: str, name: str, *arguments: str) -> list[bytes]:
    first = {"index": index, "id": call_id, "type": "function", "function": {"name": name}}
    return [delta_frame(tool_calls=[first])] + [
        delta_frame(tool_calls=[{"index": index, "function": {"arguments": part}}])
        for part in arguments
    ]


def token_usage(*, hit: int = 0, miss: int = 25, output: int = 4, reasoning: int = 0) -> dict:
    return {
        "prompt_cache_hit_tokens": hit,
        "prompt_cache_miss_tokens": miss,
        "completion_tokens": output,
        "completion_tokens_details": {"reasoning_tokens": reasoning},
    }


def finish_frame(reason: str = "stop", *, usage: dict | None = None) -> bytes:
    return data_frame(choices=[{"index": 0, "delta": {}, "finish_reason": reason}], usage=usage)


def comment_frame(text: str = "keep-alive") -> bytes:
    return f": {text}\n\n".encode("utf-8")


def done_frame() -> bytes:
    return b"data: [DONE]\n\n"


def replay(path: Path) -> Stream:
    return Stream(path.read_bytes().splitlines(keepends=True))
