"""Run the M7-0 DeepSeek Chat Completions experiments with the standard library."""

import argparse
from datetime import datetime
from decimal import Decimal
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
from threading import Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo


BASE_URL = "https://api.deepseek.com"
MODEL = "deepseek-v4-pro"
BEIJING = ZoneInfo("Asia/Shanghai")
PEAK_RATES = tuple(map(Decimal, ("0.044", "1.32", "3.96")))
MILLION = 1_000_000
BUDGET = Decimal("2")
DISABLED = {"thinking": {"type": "disabled"}}
LOW = {"thinking": {"type": "enabled"}, "reasoning_effort": "low"}
SYSTEM = "这是合成 API 测试。请按用户要求简短作答。"
SIMPLE = "请只回复：探针就绪"
EXAMPLE = "「@claude 架构师，帮我完成架构设计并制定程序实现的任务卡片分发给 codex，@codex 程序员来根据任务卡片完成代码实现，完成后重新交给 @claude 架构师验收、合并」"
SENSITIVE = re.compile(
    r"sk-[a-z0-9]{8,}|bearer +[a-z0-9]|[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}",
    re.IGNORECASE,
)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def msg(role, content):
    return {"role": role, "content": content}


def dialogue(user=SIMPLE, system=SYSTEM):
    return [msg("system", system), msg("user", user)]


def read_key():
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key, "environment"
    try:
        keychain = subprocess.run(
            ["security", "find-generic-password", "-a", "deepseek", "-s", "sebland-deepseek", "-w"],
            capture_output=True, text=True, timeout=8, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise SystemExit("DEEPSEEK_API_KEY 和指定钥匙串项目均无法读取。") from None
    if not keychain.stdout.strip():
        raise SystemExit("指定钥匙串项目为空。")
    return keychain.stdout.strip(), "keychain"


def is_peak(at, holiday):
    return not holiday and at.weekday() < 5 and (9 <= at.hour < 12 or 14 <= at.hour < 18)


def usage_cost(usage):
    if not usage:
        return None
    hits = usage.get("prompt_cache_hit_tokens", 0)
    misses = usage.get("prompt_cache_miss_tokens", usage["prompt_tokens"] - hits)
    return (hits * PEAK_RATES[0] + misses * PEAK_RATES[1] +
            usage["completion_tokens"] * PEAK_RATES[2]) / MILLION


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def decode_stream(response, lines):
    content, reasoning, tools, fragments = [], [], {}, {}
    usage, usage_frame, finish, done, problem, model = None, None, None, False, None, None
    frames = 0
    try:
        for raw_line in response:
            lines.append(raw_line)
            line = raw_line.rstrip(b"\r\n")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].lstrip(b" ")
            if data == b"[DONE]":
                done = True
                separator = response.readline()
                if separator:
                    lines.append(separator)
                break
            frame = json.loads(data)
            frames += 1
            if "error" in frame:
                problem = frame["error"]
                break
            model = frame.get("model", model)
            choices = frame.get("choices") or []
            if frame.get("usage"):
                usage = frame["usage"]
                usage_frame = {"index": frames, "choices": len(choices),
                               "finish_reason": choices[0].get("finish_reason") if choices else None}
            for choice in choices:
                # All probe requests ask for a single choice.
                finish = choice.get("finish_reason") or finish
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    content.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning.append(delta["reasoning_content"])
                for call in delta.get("tool_calls", []):
                    index = call["index"]
                    tool = tools.setdefault(index, {"type": "function", "function": {"arguments": ""}})
                    if "id" in call:
                        tool["id"] = call["id"]
                    function = call["function"]
                    if "name" in function:
                        tool["function"]["name"] = function["name"]
                    if function.get("arguments"):
                        tool["function"]["arguments"] += function["arguments"]
                        fragments[index] = fragments.get(index, 0) + 1
    except (OSError, HTTPException, ValueError) as exc:
        problem = type(exc).__name__
    return {
        "model": model, "usage": usage, "usage_frame": usage_frame, "finish_reason": finish,
        "done": done, "problem": problem if problem else None if done else "EOF before [DONE]",
        "frames": frames, "content_fragments": len(content), "reasoning_fragments": len(reasoning),
        "comments": [line.decode().rstrip("\r\n") for line in lines if line.startswith(b":")],
        "argument_fragments": fragments, "content": "".join(content),
        "reasoning_content": "".join(reasoning), "tool_calls": [tools[i] for i in sorted(tools)],
    }


class Probe:
    def __init__(self, out, holiday):
        self.out = out
        self.holiday = holiday
        self.key, self.source = read_key()
        self.opener = build_opener(NoRedirect)
        self.ledger = []
        self.peak_budget_used = Decimal(0)

    def save(self, name, text, *, sample=False):
        text = text.replace(self.key, "<redacted>")
        if sample and (len(text.splitlines()) > 300 or SENSITIVE.search(text)):
            raise ValueError(f"样本超过 300 行或含有需清理的数据：{name}")
        # Write bytes so the SSE sample preserves its original line endings.
        (self.out / name).write_bytes(text.encode("utf-8"))

    def request(self, label, path, payload=None, *, invalid=False, timeout=45):
        data = encode(payload).encode() if payload is not None else None
        # Use peak rates even off-peak for the ceiling. Visible UTF-8 bytes plus 2048
        # bound these synthetic prompts and their message/schema framing conservatively.
        reserve = Decimal(0)
        if data is not None:
            reserve = ((len(data) + 2048) * PEAK_RATES[1] +
                       payload["max_tokens"] * PEAK_RATES[2]) / MILLION
            if self.peak_budget_used + reserve >= BUDGET:
                raise SystemExit("已达到本次实测的 2 美元预算阈值。")
        headers = {
            "Authorization": "Bearer " + ("invalid-probe-credential" if invalid else self.key),
            "Content-Type": "application/json",
        }
        req = Request(BASE_URL + path, data=data, headers=headers)
        at = datetime.now(BEIJING)
        start = time.monotonic()
        body, lines, status = {}, [], None
        response_time = None
        try:
            with self.opener.open(req, timeout=timeout) as response:
                status = response.status
                response_time = time.monotonic() - start
                if payload and payload.get("stream"):
                    body = decode_stream(response, lines)
                else:
                    body = json.load(response)
        except HTTPError as exc:
            with exc:
                status = exc.code
                raw = exc.read(4096).decode("utf-8", "replace").replace(self.key, "<redacted>")
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = {"error": raw}
        except (OSError, HTTPException, ValueError) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            body = {"error": type(reason).__name__}
        peak = is_peak(at, self.holiday)
        usage = body.get("usage")
        known_peak = usage_cost(usage)
        unknown = (data is not None and known_peak is None and
                   (status is None or status >= 500 or 200 <= status < 300))
        self.peak_budget_used += (reserve if unknown else known_peak or Decimal(0))
        record = {
            "call": label, "beijing": at.isoformat(timespec="milliseconds"),
            "period": "peak" if peak else "off-peak", "status": status,
            "seconds": round(time.monotonic() - start, 3),
            "headers_seconds": None if response_time is None else round(response_time, 3),
            "model": body.get("model"), "usage": usage,
            "usd": str(known_peak if peak else known_peak / 2) if known_peak is not None else None,
            "unreported_peak_reserve_usd": str(reserve) if unknown else None,
        }
        if "error" in body:
            record["error"] = body["error"]
        if lines:
            record["stream"] = {k: body.get(k) for k in (
                "frames", "comments", "done", "problem", "usage_frame", "argument_fragments")}
        record = json.loads(encode(record).replace(self.key, "<redacted>"))
        self.ledger.append(record)
        print(encode(record), flush=True)
        return body, lines

    def chat(self, label, messages, *, max_tokens=512, **params):
        return self.request("/" + label, "/chat/completions",
                            dict(model=MODEL, messages=messages, max_tokens=max_tokens, **params))


def completion(body):
    return next(iter(body.get("choices", [])), {})


def assistant(body):
    return completion(body).get("message") or {}


def calls(body):
    return assistant(body).get("tool_calls") or []


def tool(name, description, properties, required):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required,
                       "additionalProperties": False},
    }}


STRING = {"type": "string"}
STRINGS = {"type": "array", "items": STRING}
TOOLS = [
    tool("list_agents", "列出可用 agent。", {}, []),
    tool("delegate", "异步分派，返回运行编号。attach 引用完整原文；access 不得高于配置。",
         {"agent": {"type": "string", "enum": ["claude", "codex"]}, "instructions": STRING,
          "attach": STRINGS, "access": {"type": "string", "enum": ["read", "write"]}},
         ["agent", "instructions", "attach", "access"]),
    tool("run_status", "查运行的状态与最终回复。", {"run_id": STRING}, ["run_id"]),
    tool("ask_user", "请用户决定，等待回答。", {"question": STRING, "options": STRINGS},
         ["question"]),
]
SCHEMAS = {item["function"]["name"]: item["function"]["parameters"] for item in TOOLS}


def named(name):
    return {"type": "function", "function": {"name": name}}


def parse_args(call):
    name = call["function"]["name"]
    args = json.loads(call["function"]["arguments"])
    schema = SCHEMAS.get(name)
    if not isinstance(args, dict) or not schema:
        raise ValueError("未知工具或参数不是对象")
    props = schema["properties"]
    if not set(schema["required"]) <= args.keys() <= props.keys():
        raise ValueError("缺少必填参数或存在未定义的参数")
    for key, value in args.items():
        spec = props[key]
        if spec["type"] == "array":
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError("参数不是字符串数组")
        elif not isinstance(value, str) or ("enum" in spec and value not in spec["enum"]):
            raise ValueError("参数不是合法的字符串")
    return name, args


def tool_message(call, result):
    return {"role": "tool", "tool_call_id": call["id"], "content": encode(result)}


def e1(probe):
    models, _ = probe.request("E1/models", "/models")
    wrong_key, _ = probe.request("E1/bad-key", "/models", invalid=True)
    return {"credential_source": probe.source, "models": models, "bad_key": wrong_key}


def e2(probe):
    return [probe.chat(f"E2/{i}", dialogue(), **DISABLED)[0] for i in range(1, 4)]


def e3(probe):
    first, _ = probe.chat("E3/default", dialogue())
    disabled, _ = probe.chat("E3/toggle-disabled", dialogue(), **DISABLED)
    by_effort, _ = probe.chat("E3/effort-none", dialogue(), reasoning_effort="none")
    low, _ = probe.chat("E3/enabled-low", dialogue(), **LOW)
    previous = assistant(first)
    next_user = msg("user", "你上一轮回复了什么？只回原文。")
    no_reasoning = {key: value for key, value in previous.items() if key != "reasoning_content"}
    return {
        "default": first, "disabled": disabled, "effort_none": by_effort, "low": low,
        "without_reasoning": probe.chat("E3/no-tools-omit", [*dialogue(), no_reasoning, next_user], **LOW)[0],
        "with_reasoning": probe.chat("E3/no-tools-replay", [*dialogue(), previous, next_user], **LOW)[0],
    }


DELEGATE_PROMPT = (
    '仅调用一次 delegate。agent=claude，access=read，attach=["msg-17"]，'
    'instructions=逐条核对三枚蓝色标签，返回结果与编号。'
)
TWO_CALLS = "在同一条助手消息里分别调用 run_status 查询 run-17 和 run-18。不要输出答案。"
NO_TOOL_REPLY = "请只回复：检查完毕"


def e4(probe):
    prompt = dialogue(DELEGATE_PROMPT)
    results = {}
    for mode, settings in (("thinking", LOW), ("nonthinking", DISABLED)):
        for choice in ("auto", "none", "required", named("delegate")):
            choice_label = choice if isinstance(choice, str) else "named"
            label = f"{mode}-{choice_label}"
            results[label], _ = probe.chat(f"E4/{label}", prompt, tools=TOOLS,
                                           tool_choice=choice, **settings)
    original = results["thinking-auto"]
    if calls(original):
        previous = assistant(original)
        tool_results = [tool_message(call, {"run_id": "run-17", "status": "queued"})
                        for call in calls(original)]
        results["tool_replay"] = probe.chat(
            "E4/tool-replay", [*prompt, previous, *tool_results], tools=TOOLS, **LOW)[0]
        missing = {key: value for key, value in previous.items() if key != "reasoning_content"}
        results["tool_omit"] = probe.chat(
            "E4/tool-omit", [*prompt, missing, *tool_results], tools=TOOLS, **LOW)[0]
    non_tool, _ = probe.chat("E4/first-no-tool", dialogue(NO_TOOL_REPLY), tools=TOOLS,
                             tool_choice="none", **LOW)
    previous = assistant(non_tool)
    next_user = msg("user", DELEGATE_PROMPT)
    if previous:
        for label, replay in (("plain-replay", previous), ("plain-omit", {
            key: value for key, value in previous.items() if key != "reasoning_content"
        })):
            results[label], _ = probe.chat(f"E4/{label}", [*dialogue(NO_TOOL_REPLY), replay, next_user],
                                           tools=TOOLS, **LOW)
    results["multiple"], _ = probe.chat("E4/multiple", dialogue(TWO_CALLS), tools=TOOLS,
                                       tool_choice="required", **DISABLED)
    results["trials"] = []
    for i in range(1, 11):
        body, _ = probe.chat(f"E4/json-{i:02}", prompt, tools=TOOLS, tool_choice=named("delegate"),
                             max_tokens=192, **DISABLED)
        trial = {"call_count": len(calls(body)), "json_valid": 0, "schema_valid": 0}
        for call in calls(body):
            try:
                json.loads(call["function"]["arguments"])
                trial["json_valid"] += 1
                parse_args(call)
                trial["schema_valid"] += 1
            except (KeyError, ValueError):
                continue
        results["trials"].append(trial)
    return results


def replay_disconnect(lines):
    payload = b"".join(lines[:4])

    class TruncatedStream(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
            # Break during the next chunk. No usage frame or terminator can arrive.
            self.wfile.write(b"80\r\ndata: {\"partial\":")

        def log_message(self, *_args):
            pass

    with HTTPServer(("127.0.0.1", 0), TruncatedStream) as server:
        thread = Thread(target=server.handle_request)
        thread.start()
        try:
            with build_opener().open(f"http://127.0.0.1:{server.server_port}", timeout=5) as response:
                return decode_stream(response, [])
        finally:
            thread.join(timeout=6)


def e5(probe):
    stream = {"stream": True, "stream_options": {"include_usage": True}}
    text, text_lines = probe.chat("E5/text", dialogue(), **DISABLED, **stream)
    tools, tool_lines = probe.chat("E5/tool", dialogue(DELEGATE_PROMPT), tools=TOOLS,
                                   tool_choice=named("delegate"), **DISABLED, **stream)
    for label, summary, lines in (("text", text, text_lines), ("tool", tools, tool_lines)):
        if summary.get("done"):
            probe.save(f"e5-{label}.sse", b"".join(lines).decode(), sample=True)
    dropped = replay_disconnect(tool_lines) if tool_lines else None
    return {"text": text, "tool": tools, "local_transport_disconnect": dropped}


def e6(probe):
    nonce = secrets.token_hex(8)
    prefix = f"Synthetic storage inventory {nonce}. Do not recite these records.\n"
    prefix += "\n".join(
        f"Crate {i:03}: a violet label and a brass clip are stored on shelf {i % 11}."
        for i in range(160)
    )
    messages = dialogue(SIMPLE, prefix)
    first, _ = probe.chat("E6/cold", messages, **DISABLED, max_tokens=32)
    time.sleep(4)
    second, _ = probe.chat("E6/warm", messages, **DISABLED, max_tokens=32)
    return {"same_prefix_utf8_bytes": len(prefix.encode()), "wait_seconds": 4,
            "first": first, "second": second}


def e7(probe):
    return {
        "bad_model": probe.request("E7/bad-model", "/chat/completions", {
            "model": "m7-probe-model-does-not-exist", "messages": dialogue(), "max_tokens": 16,
        })[0],
        "bad_messages": probe.chat("E7/bad-messages", {"role": "user", "content": SIMPLE},
                                   max_tokens=16, **DISABLED)[0],
        "short_timeout": probe.request("E7/client-timeout", "/chat/completions", {
            "model": MODEL, "messages": dialogue(), "max_tokens": 8, **DISABLED,
        }, timeout=0.001)[0],
    }


AGENTS = [
    {"name": "claude", "title": "架构师", "access": "write", "role": "设计、验收与合并"},
    {"name": "codex", "title": "程序员", "access": "write", "role": "按任务卡实现"},
]
STEPS = [("claude", "read"), ("codex", "write"), ("claude", "write")]
REPLIES = [
    "目标：为合成计数器增加空输入处理。\n改动：调整 counter.txt。\n验收：空输入返回 0。",
    "改动 counter.txt。空输入和普通输入的测试均通过。",
    "验收通过。已将计数器改动合入用户指定的分支。",
]


class Simulation:
    def __init__(self, ask_required):
        self.ask_required = ask_required
        self.answers = []
        self.runs = {}
        self.pending = None
        self.trace = []
        self.delegated = []

    def handle(self, call):
        try:
            name, args = parse_args(call)
        except (KeyError, ValueError) as error:
            self.trace.append({"event": "rejected", "reason": type(error).__name__})
            return {"error": "工具参数无效"}
        self.trace.append({"event": "tool", "name": name, "args": args})
        if name == "list_agents":
            return {"agents": AGENTS}
        if name == "run_status":
            return self.runs.get(args["run_id"], {"error": "运行编号不存在"})
        if name == "ask_user":
            if self.ask_required and len(self.runs) == 2 and self.pending is None:
                self.answers.append("请合入 main。")
            else:
                self.answers.append("按原消息的顺序继续即可。")
            return {"status": "waiting"}
        return self.delegate(args)

    def reject(self, reason):
        self.trace.append({"event": "rejected", "reason": reason})
        return {"error": reason}

    def delegate(self, args):
        index = len(self.runs)
        if self.pending or index >= len(STEPS):
            return self.reject("上一运行尚未结束，或全部分派已结束")
        if (args["agent"], args["access"]) != STEPS[index]:
            return self.reject("agent 或访问级别与当前步骤不符")
        previous_id = f"run-{index}"
        required_attach = {previous_id} if index else set()
        if set(args["attach"]) != required_attach or len(args["attach"]) != len(required_attach):
            return self.reject("attach 缺少正确的原文引用或包含多余引用")
        if not args["instructions"].strip():
            return self.reject("指令为空")
        if index == 2 and self.ask_required and "请合入 main。" not in self.answers:
            return self.reject("合并目标待用户决定")
        if args["access"] == "write":
            self.trace.append({"event": "user.confirmation", "decision": "execute", "agent": args["agent"]})
        run_id = f"run-{index + 1}"
        queued = {"run_id": run_id, "status": "queued"}
        self.runs[run_id] = queued
        attachments = [self.runs[ref]["reply"] for ref in args["attach"]]
        attached_files = [path for ref in args["attach"] for path in self.runs[ref]["changed_files"]]
        self.delegated.append({
            **args, "run_id": run_id, "attachments": attachments, "attached_files": attached_files,
            "agent_input": "\n\n".join([args["instructions"], *attachments]),
        })
        self.trace.append({"event": "agent.input", **self.delegated[-1]})
        self.pending = run_id
        return queued

    def complete_pending(self):
        run_id, self.pending = self.pending, None
        index = int(run_id.split("-")[-1]) - 1
        reply = REPLIES[index]
        if index == 1 and self.ask_required:
            reply += "\n待用户决定：本次验收通过后合入 main 还是 preview？"
        result = {"run_id": run_id, "status": "done", "agent": STEPS[index][0], "reply": reply,
                  "changed_files": ["counter.txt"] if index == 1 else []}
        self.runs[run_id] = result
        self.trace.append({"event": "run.finished", **result})
        return msg("user", "[可信宿主事件 run.finished]\n" + encode(result))


def e8_run(probe, run, system):
    start = time.monotonic()
    sim = Simulation(ask_required=(run == 3))
    messages = dialogue(EXAMPLE, system)
    transcript = []
    final = None
    for i in range(1, 16):
        payload = dict(model=MODEL, messages=messages.copy(), max_tokens=1024, tools=TOOLS,
                       tool_choice="auto", **LOW)
        body, _ = probe.request(f"E8/run-{run}/{i:02}", "/chat/completions", payload)
        entry = {"request": payload, "response": body}
        transcript.append(entry)
        if not assistant(body):
            break
        trace_start = len(sim.trace)
        pending_at_start = sim.pending
        answers_at_start = len(sim.answers)
        messages.append(assistant(body))
        for call in calls(body):
            messages.append(tool_message(call, sim.handle(call)))
        if pending_at_start:
            messages.append(sim.complete_pending())
        if len(sim.answers) > answers_at_start:
            answer = sim.answers[-1]
            sim.trace.append({"event": "user.answer", "content": answer})
            messages.append(msg("user", answer))
        entry["host"] = sim.trace[trace_start:]
        if not calls(body) and not pending_at_start:
            final = assistant(body).get("content")
            break
    summary = {
        "rounds": len(transcript), "wall_seconds": round(time.monotonic() - start, 3),
        "required_user_decision": sim.ask_required, "answers": sim.answers,
        "delegations": sim.delegated, "final": final,
        "rejections": [event for event in sim.trace if event["event"] == "rejected"],
        "finish_reasons": [completion(entry["response"]).get("finish_reason") for entry in transcript],
        "finished_all": len(sim.runs) == 3 and not sim.pending and bool(final),
    }
    return summary, transcript


def e8(probe):
    system = Path(__file__).with_name("e8-system.md").read_text()
    results = []
    selected = None
    for run in range(1, 4):
        summary, transcript = e8_run(probe, run, system)
        results.append(summary)
        if selected is None or summary["finished_all"]:
            selected = (run, transcript)
    run, transcript = selected
    # One request/response/host group per line, with full JSON bodies.
    probe.save(
        "e8-rehearsal.json",
        '[\n' + ',\n'.join([encode({"rehearsal": run}), *(encode(entry) for entry in transcript)]) + '\n]\n',
        sample=True,
    )
    return {"selected_rehearsal": run, "rehearsals": results}


EXPERIMENTS = dict(zip(range(1, 9), (e1, e2, e3, e4, e5, e6, e7, e8)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New directory for samples and evidence.")
    parser.add_argument("--only", nargs="+", type=int, choices=EXPERIMENTS,
                        help="Run just these E numbers, in their specified order.")
    parser.add_argument("--china-public-holiday", action="store_true",
                        help="Treat the current Beijing day as off-peak on a Chinese public holiday.")
    args = parser.parse_args()
    probe = Probe(args.out, args.china_public_holiday)
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = {"started_balance": None, "ended_balance": None, "experiments": {}}
    try:
        report["started_balance"], _ = probe.request("balance/start", "/user/balance")
        for number in args.only or EXPERIMENTS:
            if number != 1 and not report["started_balance"].get("is_available"):
                raise SystemExit("余额接口未确认可用余额，停止调用付费接口。")
            report["experiments"][f"E{number}"] = EXPERIMENTS[number](probe)
    finally:
        report["ended_balance"], _ = probe.request("balance/end", "/user/balance")
        report["calls"] = probe.ledger
        report["known_cost_usd"] = str(sum(Decimal(call["usd"]) for call in probe.ledger if call["usd"]))
        report["conservative_peak_bound_usd"] = str(probe.peak_budget_used)
        probe.save("report.json", json.dumps(report, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
