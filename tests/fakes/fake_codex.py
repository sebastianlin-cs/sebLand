#!/usr/bin/env python3
"""确定性的测试 CLI，不联网、不启动真实 agent。"""

import json
import os
import sys
import time
from pathlib import Path


def main(agent="codex"):
    argv = sys.argv[1:]
    if agent == "claude" and "-p" in argv and argv.index("-p") + 1 < len(argv):
        prompt = argv[argv.index("-p") + 1]
    else:
        prompt = sys.stdin.read()
    log = os.environ.get("SEBLAND_FAKE_LOG")
    if log:
        with Path(log).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"agent": agent, "argv": argv, "prompt": prompt}, ensure_ascii=False) + "\n")
    scenario = os.environ.get("SEBLAND_FAKE_SCENARIO", "done")
    if scenario == "fail":
        print("fake CLI failure", file=sys.stderr)
        return 1
    if scenario == "timeout":
        time.sleep(float(os.environ.get("SEBLAND_FAKE_TIMEOUT_S", "60")))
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
    elif not needs_input and agent == "codex":
        Path("fake_codex_change.txt").write_text("由假 CLI 生成的测试改动\n", encoding="utf-8")
    payload = json.dumps(result, ensure_ascii=False)
    if agent == "codex" and "-o" in argv:
        Path(argv[argv.index("-o") + 1]).write_text(payload, encoding="utf-8")
    if agent == "claude":
        print(json.dumps({"structured_output": result, "result": payload}, ensure_ascii=False))
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
