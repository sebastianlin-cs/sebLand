#!/usr/bin/env python3
"""用 A1 的 stream-json 做对话回放，并提供可中断的场景。"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path


def emit(record):
    print(json.dumps(record, ensure_ascii=False), flush=True)


def make_commits(count):
    for number in range(1, count + 1):
        path = Path(f"m7b-{number}.txt")
        path.write_text(f"change {number}\n")
        subprocess.run(["git", "add", "--", str(path)], check=True)
        subprocess.run(
            ["git", "-c", "user.name=M7b Fixture", "-c", "user.email=fixture@example.invalid",
             "-c", "commit.gpgsign=false", "commit", "-qm", f"改动 {number}"],
            check=True,
        )


def main():
    argv = sys.argv[1:]
    prompt = sys.stdin.buffer.read().decode("utf-8")
    session_option = "--session-id" if "--session-id" in argv else "--resume"
    session = argv[argv.index(session_option) + 1]
    logs = Path(os.environ["SEBLAND_FAKE_CHAT_LOG"])
    record = {"argv": argv, "stdin": prompt, "cwd": str(Path.cwd()), "pid": os.getpid()}
    (logs / f"{session}-{os.getpid()}.json").write_text(json.dumps(record))
    current = prompt.split("（这次的消息）\n")[-1]
    if current.startswith("m7b commits "):
        _, _, count, outcome = current.split()
        make_commits(int(count))
        if outcome == "fail":
            print("M7b fixture failed after committing", file=sys.stderr)
            return 1
        if outcome == "hold":
            current = "hold"
    sample = Path(os.environ["SEBLAND_FAKE_CHAT_SAMPLE"])
    for line in sample.read_text().splitlines():
        event = json.loads(line)
        if "session_id" in event:
            event["session_id"] = session
        if event["type"] == "result" and current.startswith("long"):
            event["result"] = "甲" * 4500
            event["permission_denials"] = [{"tool_use_id": "denied", "tool_name": "Bash", "tool_input": {"command": "false"}}]
        emit(event)
        if event["type"] == "system" and event.get("subtype") == "init":
            if current.startswith("hold"):
                child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"])
                def stop(*_):
                    child.wait(timeout=3)
                    raise SystemExit(143)

                signal.signal(signal.SIGTERM, stop)
                (logs / f"{session}.child").write_text(str(child.pid))
                try:
                    until = time.monotonic() + 20
                    while not (logs / f"{session}.release").exists() and time.monotonic() < until:
                        time.sleep(0.02)
                finally:
                    if child.poll() is None:
                        child.terminate()
                        child.wait()
            if current.startswith("rejected write"):
                emit({"type": "assistant", "message": {"id": "rejected", "content": [
                    {"type": "tool_use", "id": item, "name": "Write", "input": {"file_path": file}}
                    for item, file in (("denied", "../denied.txt"), ("pending", "../pending.txt"),
                                       ("created", "success.txt"))
                ]}})
                time.sleep(0.15)
                Path("success.txt").write_text("created")
                emit({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": "denied", "is_error": True, "content": "denied"},
                    {"type": "tool_result", "tool_use_id": "created", "is_error": False, "content": "ok"},
                ]}})
            if current.startswith("edit"):
                message = {
                    "id": "edit-msg", "content": [
                        {"type": "tool_use", "id": item, "name": "Write", "input": {"file_path": path}}
                        for item, path in (("write-1", "created.txt"), ("write-2", "../outside.txt"))
                    ],
                }
                emit({"type": "assistant", "message": message})
                # The fake tool starts after publishing its tool_use.
                time.sleep(0.15)
                Path("created.txt").write_text("created")
                Path("tracked.txt").write_text("changed again")
                emit({"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": item, "content": "ok"}
                    for item in ("write-1", "write-2")
                ]}})


if __name__ == "__main__":
    sys.exit(main())
