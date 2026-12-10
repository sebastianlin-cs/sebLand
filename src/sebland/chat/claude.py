"""Claude Code 的对话命令和 stream-json 映射。"""

from collections import defaultdict, deque
from collections.abc import Callable
from pathlib import Path

from sebland.chat.context import bound_tool_value

WRITE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}


def build_argv(
    agent: dict, plugin_dir: Path, session: str, instructions: Path, executable: str,
    *, new_session: bool,
) -> list[str]:
    writable = agent["access"] == "write"
    argv = [
        executable, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--plugin-dir", str(plugin_dir), "--permission-mode", "acceptEdits" if writable else "plan",
    ]
    if writable and agent["allowed_tools"]:
        argv.extend(("--allowedTools", ",".join(agent["allowed_tools"])))
    if agent["model"]:
        argv.extend(("--model", agent["model"]))
    argv.extend(agent["extra_args"])
    if new_session:
        argv.extend(("--session-id", session, "--append-system-prompt-file", str(instructions)))
    else:
        argv.extend(("--resume", session))
    return argv


def _usage(result: dict) -> dict | None:
    models = result.get("model_usage_since_last_result")
    if not isinstance(models, dict) or not models:
        return None
    usage = {"models": list(models), "input_tokens": 0, "output_tokens": 0}
    fields = {
        "inputTokens": "input_tokens", "outputTokens": "output_tokens",
        "cacheReadInputTokens": "cache_read_tokens", "cacheCreationInputTokens": "cache_write_tokens",
        "thinkingTokens": "reasoning_tokens", "costUSD": "cost_usd",
    }
    for model in models.values():
        for source, target in fields.items():
            amount = model.get(source)
            if type(amount) in (int, float):
                usage[target] = usage.get(target, 0) + amount
    return usage


class ClaudeEvents:
    def __init__(self, workdir: Path, emit: Callable):
        self.workdir = workdir.resolve()
        self.emit = emit
        self.session: str | None = None
        self.model: str | None = None
        self.reply: str | None = None
        self.usage: dict | None = None
        self.denials: list[dict] = []
        self.result: dict | None = None
        self.error: str | None = None
        self._initialized = False
        self._message_ids: dict[str | None, str] = {}
        self._text_blocks: dict[str, deque[int]] = defaultdict(deque)
        self._tools: dict[str, dict] = {}
        self._file_changes: dict[str, dict] = {}

    def feed(self, record: dict) -> bool:
        kind = record.get("type")
        if kind == "system" and record.get("subtype") == "init" and not self._initialized:
            self._initialized = True
            self.session = record.get("session_id")
            self.model = record.get("model")
            return True
        if kind == "stream_event":
            self._stream(record)
        elif kind == "assistant":
            self._assistant(record)
        elif kind == "user":
            for block in record.get("message", {}).get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    item, ok = block["tool_use_id"], not block.get("is_error")
                    self.emit("tool.end", item=item, ok=ok, output=bound_tool_value(block.get("content")))
                    change = self._file_changes.pop(item, None)
                    if ok and change is not None:
                        self.emit("file.change", **change)
                        if change["outside"]:
                            self.emit("notice", level="warn", text=f"Claude 改了工作目录之外的文件：{change['path']}")
        elif kind == "result":
            self._finish(record)
        return False

    def _stream(self, record: dict) -> None:
        event = record["event"]
        parent = record.get("parent_tool_use_id")
        kind = event.get("type")
        if kind == "message_start":
            self._message_ids[parent] = event["message"]["id"]
            return
        message_id = record.get("api_message_id") or self._message_ids.get(parent)
        if not message_id:
            return
        if kind == "content_block_start" and event.get("content_block", {}).get("type") == "text":
            self._text_blocks[message_id].append(event["index"])
        if kind == "content_block_delta" and event.get("delta", {}).get("type") == "text_delta":
            self.emit("text.delta", item=f"{message_id}#{event['index']}", text=event["delta"]["text"])

    def _assistant(self, record: dict) -> None:
        message = record["message"]
        message_id = message.get("id") or self._message_ids.get(record.get("parent_tool_use_id"))
        for index, block in enumerate(message.get("content", [])):
            if block.get("type") == "text" and message_id:
                pending = self._text_blocks[message_id]
                index = pending.popleft() if pending else index
                self.emit("text.done", item=f"{message_id}#{index}", text=block["text"])
            elif block.get("type") == "tool_use":
                item, name, tool_input = block["id"], block["name"], block.get("input")
                if item in self._tools:
                    continue
                self._tools[item] = {"item": item, "name": name, "input": bound_tool_value(tool_input)}
                self.emit("tool.start", **self._tools[item])
                if name in WRITE_TOOLS and isinstance(tool_input, dict):
                    change = self._file_change(name, tool_input.get("file_path") or tool_input.get("notebook_path"))
                    if change is not None:
                        self._file_changes[item] = change

    def _file_change(self, name: str, raw_path: object) -> dict | None:
        if not isinstance(raw_path, str) or not raw_path:
            return None
        path = (self.workdir / raw_path).resolve()
        outside = not path.is_relative_to(self.workdir)
        display = str(path if outside else path.relative_to(self.workdir))
        kind = "create" if name == "Write" and not path.exists() else "edit"
        return {"path": display, "kind": kind, "outside": outside}

    def _finish(self, record: dict) -> None:
        self.result = record
        reply = record.get("result")
        self.reply = reply if isinstance(reply, str) else None
        self.usage = _usage(record)
        if record.get("is_error") or record.get("subtype") != "success":
            detail = "；".join(map(str, record.get("errors", []))) or self.reply or record.get("subtype")
            self.error = f"Claude 报告运行失败（{detail}）"
        for denial in record.get("permission_denials", []):
            item = denial.get("tool_use_id", "")
            tool = self._tools.get(item, {})
            self.denials.append({
                "item": item, "name": denial.get("tool_name", tool.get("name", "")),
                "input": denial.get("tool_input", tool.get("input")),
            })
