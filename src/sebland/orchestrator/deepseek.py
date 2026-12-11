"""DeepSeek Chat Completions 流式适配器。"""

import http.client
import json
import os
import random
import socket
import subprocess
from collections.abc import Iterator
from contextlib import suppress
from email.utils import parsedate_to_datetime
from threading import Event, Lock, Thread, Timer
from time import monotonic, sleep, time
from urllib.parse import quote, urlsplit

from sebland import __version__
from sebland.config import OrchestratorConfig
from sebland.orchestrator.provider import Completion, ProviderError, ToolCall, Usage, cost, estimate

_KEYCHAIN_TIMEOUT_S = 5
_RETRY_DELAYS = (1, 2, 4)
_RETRYABLE_SERVER_STATUSES = (500, 502, 503, 504)


def read_key(config: OrchestratorConfig) -> str:
    key = os.environ.get(config.api_key_env, "").strip()
    if not key:
        try:
            result = subprocess.run(
                ["security", "find-generic-password", "-a", "deepseek", "-s", "sebland-deepseek", "-w"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=_KEYCHAIN_TIMEOUT_S,
            )
            if result.returncode == 0:
                key = result.stdout.decode("ascii").strip()
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            pass
    # Bearer credentials must be safe to put in an HTTP header.
    if key and all(33 <= ord(char) <= 126 for char in key):
        return key
    raise ProviderError(
        "config",
        f"无法读取有效的 DeepSeek API key。请设置环境变量 {config.api_key_env}，"
        "或运行 security add-generic-password -a deepseek -s sebland-deepseek -w 写入钥匙串。",
    )


def _redact(value: str, key: str) -> str:
    return value.replace(key, "[已隐藏]")


def _retry_after(value: str | None) -> float | None:
    if value:
        with suppress(ValueError, OverflowError):
            if value.isascii() and value.isdecimal():
                return float(min(30, int(value)))
            seconds = parsedate_to_datetime(value).timestamp() - time()
            return min(30, max(0, seconds))
    return None


def _http_error(response: http.client.HTTPResponse, request_id: str | None, key: str) -> ProviderError:
    status = response.status
    if status in (400, 422):
        message = f"DeepSeek 拒绝了请求参数（HTTP {status}）。"
        try:
            # Error bodies are untrusted and can echo the Authorization header.
            detail = json.loads(response.read(65_536)).get("error", {}).get("message")
            if isinstance(detail, str) and detail:
                message += f" {_redact(detail, key)[:300]}"
        except TimeoutError:
            raise
        except (ValueError, AttributeError, http.client.HTTPException, OSError):
            pass
        return ProviderError("invalid", message, request_id=request_id)
    if status == 401:
        return ProviderError("auth", "DeepSeek 认证失败，请检查 API key。", request_id=request_id)
    if status == 402:
        return ProviderError("balance", "DeepSeek 账户余额不足。", request_id=request_id)
    if status == 429:
        return ProviderError("rate_limit", "DeepSeek 请求过于频繁。", request_id=request_id)
    if status >= 500:
        return ProviderError("server", f"DeepSeek 服务出错（HTTP {status}）。", request_id=request_id)
    if 300 <= status < 400:
        return ProviderError("invalid", f"DeepSeek 返回重定向（HTTP {status}）。", request_id=request_id)
    return ProviderError("invalid", f"DeepSeek 请求失败（HTTP {status}）。", request_id=request_id)


def _sse_data(response: http.client.HTTPResponse) -> Iterator[bytes]:
    data = []
    for line in response:
        line = line.rstrip(b"\r\n")
        if not line:
            if data:
                yield b"\n".join(data)
                data.clear()
        elif line.startswith(b"data:"):
            data.append(line[5:].removeprefix(b" "))


def _usage(raw: dict, config: OrchestratorConfig) -> Usage:
    hit = raw.get("prompt_cache_hit_tokens", 0)
    miss = raw.get("prompt_cache_miss_tokens")
    if miss is None:
        miss = raw["prompt_tokens"] - hit
    output = raw["completion_tokens"]
    reasoning = (raw.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
    if any(type(value) is not int or value < 0 for value in (hit, miss, output, reasoning)):
        raise ValueError("用量必须是非负整数")
    return Usage(miss, hit, output, reasoning, cost(hit, miss, output, config), False)


class _CompletionStream:
    def __init__(self, model: str, request_id: str | None):
        self.model = model
        self.request_id = request_id
        self.content: list[str] = []
        self.reasoning: list[str] = []
        self.calls: dict[int, dict] = {}
        self.finish_reason = ""
        self.usage = None

    def read(self, response: http.client.HTTPResponse, key: str) -> None:
        for data in _sse_data(response):
            if data == b"[DONE]":
                return
            self._add_chunk(json.loads(data), key)
        raise ValueError("缺少流结束标记")

    def _add_chunk(self, chunk: dict, key: str) -> None:
        self.model = chunk.get("model") or self.model
        if self.request_id is None and isinstance(chunk.get("id"), str):
            self.request_id = _redact(chunk["id"], key)
        if chunk.get("usage") is not None:
            self.usage = chunk["usage"]
        for choice in chunk.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            delta = choice.get("delta") or {}
            self.finish_reason = choice.get("finish_reason") or self.finish_reason
            if delta.get("content") is not None:
                self.content.append(delta["content"])
            if delta.get("reasoning_content") is not None:
                self.reasoning.append(delta["reasoning_content"])
            for part in delta.get("tool_calls") or []:
                self._add_tool_part(part)

    def _add_tool_part(self, part: dict) -> None:
        call = self.calls.setdefault(part["index"], {"type": "function", "function": {"arguments": ""}})
        if "id" in part:
            call["id"] = part["id"]
        if "type" in part:
            call["type"] = part["type"]
        function = part.get("function") or {}
        if "name" in function:
            call["function"]["name"] = function["name"]
        call["function"]["arguments"] += function.get("arguments") or ""

    def completion(self, config: OrchestratorConfig, started: float) -> Completion:
        if not isinstance(self.finish_reason, str) or not self.finish_reason or self.usage is None:
            raise ValueError("缺少结束原因或用量")
        message = {"role": "assistant", "content": "".join(self.content) if self.content else None}
        if self.reasoning:
            message["reasoning_content"] = "".join(self.reasoning)
        tool_calls = []
        if self.calls:
            message["tool_calls"] = [self.calls[index] for index in sorted(self.calls)]
            for call in message["tool_calls"]:
                function = call["function"]
                if call["type"] != "function" or not all(
                    isinstance(value, str) and value for value in (call["id"], function["name"])
                ):
                    raise ValueError("工具调用缺少有效的类型、ID 或函数名")
                tool_calls.append(ToolCall(call["id"], function["name"], function["arguments"]))
        return Completion(
            message, tool_calls, self.finish_reason, _usage(self.usage, config),
            self.model, self.request_id, monotonic() - started,
        )


def _connect(connection: http.client.HTTPConnection, timeout: float) -> None:
    # DNS lookup is outside the socket timeout. Hold off sending headers until
    # a connection is available within the deadline.
    done = Event()
    lock = Lock()
    canceled = False
    failure = None

    def connect() -> None:
        nonlocal failure
        try:
            connection.connect()
        except (OSError, ValueError, http.client.HTTPException) as exc:
            failure = exc
        finally:
            with lock:
                if canceled or failure is not None:
                    connection.close()
                done.set()

    Thread(target=connect, daemon=True).start()
    if not done.wait(timeout):
        with lock:
            canceled = True
            if done.is_set():
                connection.close()
        raise TimeoutError
    if failure is not None:
        raise failure


def _shutdown(sock: socket.socket) -> None:
    with suppress(OSError):
        socket.socket.shutdown(sock, socket.SHUT_RDWR)


class DeepSeek:
    def __init__(self, config: OrchestratorConfig):
        self.config = config

    def complete(self, *, system: str, messages: list[dict], tools: list[dict]) -> Completion:
        key = read_key(self.config)
        started = monotonic()
        deadline = started + self.config.timeout_s
        payload = {
            "model": self.config.model,
            "messages": [{"role": "system", "content": system}, *messages],
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": self.config.max_tokens,
            "thinking": {"type": "enabled"},
        }
        if self.config.reasoning_effort == "none":
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["reasoning_effort"] = self.config.reasoning_effort
        if tools:
            payload["tools"] = [{"type": "function", "function": tool} for tool in tools]
            payload["tool_choice"] = "auto"
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        estimated = estimate(len(body), self.config)

        backoffs = iter(_RETRY_DELAYS)
        while True:
            result, retryable, retry_after = self._attempt(body, key, estimated, started, deadline)
            if isinstance(result, Completion):
                return result
            backoff = next(backoffs, None)
            if not retryable or backoff is None:
                raise result
            delay = retry_after if retry_after is not None else backoff + random.uniform(0, 0.5)
            remaining = max(0, deadline - monotonic())
            sleep(min(delay, remaining))
            if delay >= remaining:
                raise self._timeout(estimated, result.request_id)

    def _attempt(
        self, body: bytes, key: str, estimated: Usage, started: float, deadline: float,
    ) -> tuple[Completion | ProviderError, bool, float | None]:
        endpoint = urlsplit(self.config.base_url)
        connection_type = (
            http.client.HTTPSConnection if endpoint.scheme == "https" else http.client.HTTPConnection
        )
        remaining = deadline - monotonic()
        if remaining <= 0:
            return self._timeout(estimated, None), False, None
        timeout = min(self.config.io_timeout_s, remaining)
        port = connection_type.default_port if endpoint.port is None else endpoint.port
        timer = None
        connected = False
        request_id = None
        stream = None
        try:
            connection = connection_type(endpoint.hostname, port, timeout=timeout)
            _connect(connection, timeout)
            connected = True
            sock = connection.sock
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            sock.settimeout(min(self.config.io_timeout_s, remaining))
            # A peer can keep a buffered read alive by sending partial data.
            # The timer also bounds TLS reads and writes and HTTP header parsing.
            timer = Timer(remaining, _shutdown, (sock,))
            timer.daemon = True
            timer.start()
            connection.request(
                "POST", quote(f"{endpoint.path}/chat/completions", safe="/%:@!$&'()*+,;="), body=body,
                headers={
                    "Authorization": f"Bearer {key}",
                    "User-Agent": f"sebland/{__version__}",
                    "Content-Type": "application/json",
                    "Accept": "text/event-stream",
                },
            )
            with connection.getresponse() as response:
                header_id = (
                    response.getheader("x-request-id") or response.getheader("x-ds-trace-id")
                    or response.getheader("request-id")
                )
                if header_id:
                    request_id = _redact(header_id, key)
                if response.status == 200:
                    stream = _CompletionStream(self.config.model, request_id)
                    stream.read(response, key)
                    result = stream.completion(self.config, started)
                    if monotonic() >= deadline:
                        raise TimeoutError
                    return result, False, None
                error = _http_error(response, request_id, key)
                if monotonic() >= deadline:
                    raise TimeoutError
                retryable = response.status in (429, *_RETRYABLE_SERVER_STATUSES)
                return error, retryable, _retry_after(response.getheader("Retry-After"))
        except (OSError, http.client.HTTPException, ValueError, TypeError, KeyError, AttributeError) as exc:
            if stream is not None:
                request_id = stream.request_id
            if isinstance(exc, TimeoutError) or monotonic() >= deadline:
                return self._timeout(estimated, request_id), False, None
            if stream is not None:
                error = ProviderError(
                    "incomplete", "DeepSeek 响应流中断或不完整。", request_id=request_id, usage=estimated,
                )
                return error, False, None
            return ProviderError("network", "无法连接 DeepSeek。"), True, None
        finally:
            if timer is not None:
                timer.cancel()
            if connected:
                connection.close()

    @staticmethod
    def _timeout(estimated: Usage, request_id: str | None) -> ProviderError:
        return ProviderError("timeout", "DeepSeek 请求超时。", request_id=request_id, usage=estimated)
