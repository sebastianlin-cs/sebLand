"""根据会话事件和各 agent 的游标拼接本轮输入。"""

import json
from pathlib import Path

from sebland.chat.store import events


REPLY_LIMIT = 4000
PROMPT_LIMIT = 20_000
HISTORY = "（这个对话里你还没看过的内容，按时间顺序）\n"
CURRENT = "（这次的消息）\n"


def bound_tool_value(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= 4096:
        return value
    return encoded[:4093].decode("utf-8", errors="ignore") + "…"


def compose(thread: Path, agent: str, seen: int, cursor: int) -> str:
    history = []
    current = ""
    for event in events(thread, seen if seen < cursor else 0):
        position = int(event["cursor"])
        if position == cursor:
            current = event["data"]["text"]
            break
        if position > cursor:
            break
        if position <= seen:
            continue
        if event["type"] == "message.user":
            history.append(f"[你] {event['data']['text']}")
        elif event["type"] == "message.agent" and event["agent"] != agent:
            text = event["data"]["text"]
            if event["data"]["truncated"]:
                path = thread / "runs" / event["run"] / "reply.md"
                text += f"\n（已截断，全文见 {path}）"
            history.append(f"[@{event['agent']}] {text}")

    if len(current) > PROMPT_LIMIT:
        return current[:PROMPT_LIMIT - 1] + "…"
    if not history:
        return current
    last = CURRENT + current
    remaining = PROMPT_LIMIT - len(HISTORY) - len(last) - 1
    included = []
    for line in reversed(history):
        if len(line) > remaining:
            break
        included.append(line)
        remaining -= len(line) + 1
    if not included:
        return current
    return HISTORY + "\n".join(reversed(included)) + "\n" + last
