#!/usr/bin/env python3
"""Replay the D4 App Server frames, with controllable lifecycle scenarios."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

LOG = Path(os.environ["SEBLAND_FAKE_CODEX_LOG"])
SAMPLE = Path(os.environ["SEBLAND_FAKE_CODEX_SAMPLE"])
SAMPLE_ROOT = "/tmp/sebland-m4b-example/repo"
SAMPLE_THREAD = "00000000-0000-4000-8000-000000000002"
SAMPLE_TURN = "00000000-0000-4000-8000-000000000003"
CWD = str(Path.cwd())
PID = os.getpid()


def write_log(**data):
    with (LOG / f"{PID}.jsonl").open("a") as stream:
        stream.write(json.dumps(data, ensure_ascii=False) + "\n")


def read():
    line = sys.stdin.readline()
    if not line:
        return None
    frame = json.loads(line)
    write_log(frame=frame)
    return frame


def send(frame):
    print(json.dumps(frame, ensure_ascii=False), flush=True)


def respond(request, result):
    send({"id": request["id"], "result": result})


def notify(method, **params):
    send({"method": method, "params": params})


def usage_frame(thread, turn, total):
    notify("thread/tokenUsage/updated", threadId=thread, turnId=turn,
           tokenUsage={"total": total, "last": total, "modelContextWindow": None})


def replay(thread, turn):
    for line in SAMPLE.read_text().splitlines():
        envelope = json.loads(line.replace(SAMPLE_ROOT, CWD).replace(SAMPLE_THREAD, thread).replace(SAMPLE_TURN, turn))
        if envelope["direction"] == "server_to_client":
            yield envelope["rpc"]


def fixture_turn(frames, thread, turn, state, workspace, scenario):
    for rpc in frames:
        method = rpc.get("method")
        params = rpc.get("params", {})
        if not method or params.get("turnId", params.get("turn", {}).get("id")) != turn:
            continue
        if method == "item/completed" and params["item"]["type"] == "fileChange" and workspace:
            Path("arithmetic.py").write_text("def add(a, b):\n    return a+b\n")
        if method == "thread/tokenUsage/updated":
            cumulative = params["tokenUsage"]["total"]
            cumulative.update({key: value + state.get(key, 0) for key, value in cumulative.items()})
            (LOG / f"{thread}.usage").write_text(json.dumps({"turn": turn, "total": cumulative}))
        if method == "turn/completed" and scenario.startswith("codex failed"):
            params["turn"].update(status="failed", error={"message": "fixture turn error"})
        if method == "item/completed" and params["item"]["type"] == "fileChange" and not workspace:
            params["item"]["status"] = "failed"
        if method == "turn/completed" and scenario.startswith("desktop gate"):
            gate = LOG / "desktop.release"
            until = time.monotonic() + 12
            while not gate.exists() and time.monotonic() < until:
                time.sleep(0.02)
        send(rpc)


def main():
    scenario = os.environ.get("SEBLAND_FAKE_CODEX_SCENARIO", "")
    write_log(argv=sys.argv[1:], cwd=CWD, pid=PID, passed=os.environ.get("M5B_PASSTHROUGH"))
    reference = {frame["id"]: frame["result"] for frame in replay(SAMPLE_THREAD, SAMPLE_TURN) if "id" in frame}
    request = read()
    respond(request, reference[1])
    read()  # initialized
    request = read()
    notify("skills/changed")
    respond(request, reference[2])
    request = read()
    if request is None:
        return
    params = request["params"]
    thread = params.get("threadId") or str(uuid4())
    workspace = params["sandbox"] == "workspace-write"
    sandbox = "workspaceWrite" if workspace else "readOnly"
    respond(request, {
        **reference[4], "thread": {**reference[4]["thread"], "id": thread, "sessionId": thread},
        "model": params.get("model") or "gpt-6.2-sol",
        "cwd": "/different-cwd" if scenario == "bad-cwd" else CWD,
        "sandbox": {"type": "dangerFullAccess" if scenario == "bad-sandbox" else sandbox},
    })
    state_path = LOG / f"{thread}.usage"
    state = json.loads(state_path.read_text()) if state_path.exists() else {"total": {}}
    if state["total"]:
        usage_frame(thread, state["turn"], state["total"])
    request = read()
    if request is None:
        return
    turn = str(uuid4())
    respond(request, {"turn": {**reference[6]["turn"], "id": turn, "rootTurnId": turn}})
    notify("turn/started", threadId=thread, turn={"id": turn, "status": "inProgress"})
    current = request["params"]["input"][0]["text"].split("（这次的消息）\n")[-1]
    if scenario == "early-eof":
        print("fixture diagnostic from stderr", file=sys.stderr)
        return
    if scenario == "requests":
        for ident, method in enumerate(("item/commandExecution/requestApproval",
                                        "item/fileChange/requestApproval", "example/unknown"), 1):
            send({"id": f"server-{ident}" if ident == 2 else ident, "method": method, "params": {
                "threadId": thread, "turnId": turn, "itemId": f"approval-{ident}", "reason": "fixture",
            }})
            read()
    if current.startswith(("codex hold", "desktop stop")) or scenario == "orphan-eof":
        child = subprocess.Popen(["/bin/sleep", "35"], start_new_session=True)
        write_log(descendant=child.pid)
        notify("item/started", threadId=thread, turnId=turn, item={
            "type": "commandExecution", "id": "hold-command", "command": "/bin/sleep 35", "cwd": CWD,
            "status": "inProgress",
        })
        if scenario == "orphan-eof":
            until = time.monotonic() + 8
            while not (LOG / "crash.release").exists() and time.monotonic() < until:
                time.sleep(0.02)
            return
        total = dict(state["total"])
        total["inputTokens"] = total.get("inputTokens", 0) + 17
        (LOG / f"{thread}.usage").write_text(json.dumps({"turn": turn, "total": total}))
        usage_frame(thread, turn, total)
        if current.startswith("codex hold release"):
            gate = LOG / "hold.release"
            until = time.monotonic() + 10
            while not gate.exists() and time.monotonic() < until:
                time.sleep(0.02)
        else:
            def on_term(*_):
                write_log(sigterm_at=time.monotonic())
                raise SystemExit(0)

            signal.signal(signal.SIGTERM, on_term)
            request = read()
            if request is None:
                return
            write_log(interrupt_at=time.monotonic())
            if current.startswith("codex hold unresponsive"):
                while True:
                    signal.pause()
            respond(request, {})
            notify("turn/completed", threadId=thread, turn={"id": turn, "status": "interrupted"})
            read()
            return
        # This separate process group is deliberately left for sebland to clean up.
    fixture_turn(replay(thread, turn), thread, turn, state["total"], workspace, current)
    read()  # Wait for stdin close.


if __name__ == "__main__":
    main()
