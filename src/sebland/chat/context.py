"""根据会话事件和各 agent 的游标拼接本轮输入。"""

import json
import re
from pathlib import Path

from sebland.chat.store import ACTIVE, Problem, Store, events, read_json
from sebland.paths import Paths


REPLY_LIMIT = 4000
PROMPT_LIMIT = 20_000
HISTORY = "（这个对话里你还没看过的内容，按时间顺序）\n"
CURRENT = "（这次的消息）\n"
HANDOFF_REQUIREMENT = """（交接要求）
回复的最后单独写一段交接：第一行写「【交接】」，后面用一两句话告诉中控这一步的产物是什么、在哪里（写进了文件的给出路径，只在回复里的写「见本次回复」），以及下一步需要谁做什么。只写流程，不写内容细节。中控只看得到这一段，你的回复全文会由 sebland 原样附给下一个 agent。"""
HANDOFF_LIMIT = 500
_HANDOFF_MARKER = re.compile(r"^[#*>\s]*【交接】[*\s]*")
_HANDOFF_TRUNCATED = "\n（交接过长，已截断）"


def extract_handoff(reply: str) -> str | None:
    lines = reply.splitlines(keepends=True)
    for index in range(len(lines) - 1, -1, -1):
        marker = _HANDOFF_MARKER.match(lines[index])
        if marker is None:
            continue
        handoff = (lines[index][marker.end():] + "".join(lines[index + 1:])).strip()
        if len(handoff) > HANDOFF_LIMIT:
            return handoff[:HANDOFF_LIMIT - len(_HANDOFF_TRUNCATED)] + _HANDOFF_TRUNCATED
        return handoff or None
    return None


def read_reply(run: Path) -> str | None:
    try:
        return (run / "reply.md").read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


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
        elif event["type"] == "message.orchestrator":
            text = event["data"]["text"]
            if event["data"].get("truncated") or len(text) > REPLY_LIMIT:
                text = text[:REPLY_LIMIT] + f"\n（已截断，全文见 {thread / 'orchestrator/history.jsonl'}）"
            history.append(f"[中控] {text}")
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


def resolve_attachment(thread: Path, ref: str) -> dict:
    if isinstance(ref, str) and re.fullmatch(r"m[1-9][0-9]*", ref):
        for event in events(thread):
            if event["cursor"] == ref[1:]:
                if event["type"] != "message.user":
                    raise Problem(422, f"附件 {ref} 指向的不是你发的消息")
                return {"kind": "message", "ref": ref, "text": event["data"]["text"]}
        raise Problem(422, f"附件 {ref} 指向的消息不存在")
    if not isinstance(ref, str) or not re.fullmatch(r"[0-9a-f]{12}", ref):
        raise Problem(422, f"附件编号无效：{ref}")

    path = thread / "runs" / ref
    try:
        run = read_json(path / "run.json")
    except FileNotFoundError:
        store = Store(Paths(thread.parent.parent.parent.parent))
        try:
            store.run(ref)
        except Problem:
            raise Problem(422, f"附件 {ref} 指向的运行不存在") from None
        raise Problem(422, f"附件 {ref} 指向的运行不属于这个会话") from None
    if run["status"] in ACTIVE:
        raise Problem(422, f"附件 {ref} 指向的运行还没结束")
    return {"kind": "run", "ref": ref, "text": read_reply(path), "run": run}


def _attachment_text(number: int, attachment: dict) -> tuple[str, str]:
    ref, text = attachment["ref"], attachment["text"]
    if attachment["kind"] == "message":
        return f"\n\n（附件 {number}：你的消息 {ref}）\n{text}", f"events.jsonl 中的消息 {ref}"

    run = attachment["run"]
    if text is None:
        reason = f"；原因：{run['error']}" if run.get("error") else ""
        text = f"（没有回复，运行状态：{run['status']}{reason}）"
    files = "、".join(run["changed_files"]) or "无"
    commits = "、".join(
        f"{commit['sha']} {commit['subject']}" for commit in (run.get("git") or {}).get("commits", [])
    ) or "无"
    return (
        f"\n\n（附件 {number}：@{run['agent']} 的回复，运行 {ref}）\n"
        f"{text}\n（这个运行改动的文件：{files}；提交：{commits}）",
        f"runs/{ref}/reply.md" if attachment["text"] is not None else f"runs/{ref}/run.json",
    )


def _truncation(attachments: list[tuple[str, str]]) -> str:
    if not attachments:
        return ""
    locations = "、".join(location for _, location in attachments)
    return f"\n（附件已截断，全文见 {locations}）"


def orchestrated_prompt(thread: Path, instructions: str, attach: list[str]) -> str:
    prompt = f"（中控的指令）\n{instructions}"
    attachments = [
        _attachment_text(number, resolve_attachment(thread, ref))
        for number, ref in enumerate(attach, 1)
    ]
    suffix = "\n\n" + HANDOFF_REQUIREMENT
    limit = PROMPT_LIMIT - len(suffix)
    if len(prompt) + sum(len(text) for text, _ in attachments) <= limit:
        return prompt + "".join(text for text, _ in attachments) + suffix
    for index, (text, _) in enumerate(attachments):
        remaining = limit - len(prompt)
        if len(text) + len(_truncation(attachments[index + 1:])) <= remaining:
            prompt += text
            continue
        note = _truncation(attachments[index:])
        if len(note) <= remaining:
            prompt += text[:remaining - len(note)] + note
        break
    return prompt + suffix
