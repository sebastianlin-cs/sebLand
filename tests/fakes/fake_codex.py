#!/usr/bin/env python3
"""确定性的测试 CLI，不联网、不启动真实 agent。"""

import json
import os
import sys
import time
from pathlib import Path


def main(agent="codex"):
    argv = sys.argv[1:]
    after_print = argv[argv.index("-p") + 1:] if agent == "claude" and "-p" in argv else []
    prompt = after_print[0] if after_print and not after_print[0].startswith("-") else sys.stdin.buffer.read().decode("utf-8")
    log = os.environ.get("SEBLAND_FAKE_LOG")
    if log:
        with Path(log).open("a", encoding="utf-8") as stream:
            record = {"agent": agent, "argv": argv, "prompt": prompt, "cwd": str(Path.cwd())}
            env_keys = os.environ.get("SEBLAND_FAKE_ENV_KEYS", "").split()
            if env_keys:
                record["env"] = {key: os.environ[key] for key in env_keys if key in os.environ}
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    scenario = os.environ.get(f"SEBLAND_FAKE_{agent.upper()}_SCENARIO") or os.environ.get("SEBLAND_FAKE_SCENARIO", "done")
    if scenario == "fail":
        print("fake CLI failure", file=sys.stderr)
        return 1
    if scenario == "timeout":
        time.sleep(float(os.environ.get("SEBLAND_FAKE_TIMEOUT_S", "60")))
    if scenario == "interrupt":
        if agent == "codex":
            Path("fake_codex_change.txt").write_text("应当保留为未提交改动\n", encoding="utf-8")
        os.execv(sys.executable, [
            sys.executable, os.environ["SEBLAND_FAKE_TREE_SCRIPT"], os.environ["SEBLAND_FAKE_TREE_READY"],
        ])
    if scenario == "malformed":
        print("{")
        if agent == "codex" and "-o" in argv:
            Path(argv[argv.index("-o") + 1]).write_text("{", encoding="utf-8")
        return 0
    if scenario == "missing_output":
        print("{}")
        return 0
    needs_input = scenario == "ask" or (
        scenario == "ask_once" and "我对之前问题的回答：" not in prompt
    )
    result = {
        "status": "needs_input" if needs_input else "done",
        "summary": "请回答问题" if needs_input else "假 CLI 已完成",
        "document": f"# {agent} 测试产物\n",
        "questions": [
            {"id": "Q1", "question": "第一个选择？", "options": ["A", "B"], "default": "A"},
            {"id": "Q2", "question": "补充说明？", "options": None, "default": None},
        ] if needs_input else [],
    }
    if scenario == "bad_json":
        result = {"status": "invalid"}
    elif scenario == "blocked":
        result.update(status="blocked", summary="假 CLI 无法继续", questions=[])
    elif not needs_input and agent == "codex" and scenario != "no_changes":
        Path("fake_codex_change.txt").write_text("由假 CLI 生成的测试改动\n", encoding="utf-8")
    payload = json.dumps(result, ensure_ascii=False)
    if agent == "codex" and "-o" in argv:
        Path(argv[argv.index("-o") + 1]).write_text(payload, encoding="utf-8")
    if agent == "claude":
        outer = {"type": "result", "is_error": False, "subtype": "success", "total_cost_usd": 0}
        if scenario == "logical_error":
            outer.update(is_error=True, subtype="error_during_execution")
        else:
            outer["result"] = payload
            if scenario != "result_only":
                outer["structured_output"] = [] if scenario == "bad_envelope" else result
        print(json.dumps(outer, ensure_ascii=False))
    elif "--json" in argv:
        for event in (
            {"type": "thread.started", "thread_id": "fixture"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": payload}},
            {"type": "turn.completed", "usage": {"input_tokens": 1, "output_tokens": 1}},
        ):
            print(json.dumps(event, ensure_ascii=False))
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
