"""中控能调用的工具，以及确认和提问卡片的持久化。"""

import json
import re
from contextlib import contextmanager
from pathlib import Path

from sebland.background import BackgroundStartError
from sebland.chat import runner
from sebland.chat.agents import Agents
from sebland.chat.context import extract_handoff, orchestrated_prompt, read_reply
from sebland.chat.store import ACTIVE, Problem, Store, append, event_size, events, locked, read_json, write_json
from sebland.orchestrator.prompt import omit_reply_from_error
from sebland.orchestrator.provider import ToolCall
from sebland.paths import Paths
from sebland.state import now_iso

MAX_INSTRUCTIONS = 8000
MAX_ATTACHMENTS = 5
MAX_QUESTION = 2000
MAX_OPTIONS = 6
MAX_OPTION = 100

TOOLS = [
    {
        "name": "delegate", "description": "分派一个 agent，使用 attach 按编号附上原文。",
        "parameters": {
            "type": "object", "required": ["agent", "instructions", "access"], "additionalProperties": False,
            "properties": {
                "agent": {"type": "string"},
                "instructions": {"type": "string", "maxLength": MAX_INSTRUCTIONS},
                "access": {
                    "type": "string", "enum": ["read", "write"],
                    "description": "使用 write 时，sebland 会按 agent 的设置自动出确认卡片，不用先问用户。",
                },
                "attach": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_ATTACHMENTS,
                           "uniqueItems": True},
                "workdir": {"type": "string", "enum": ["thread", "project"], "default": "thread"},
            },
        },
    },
    {
        "name": "run_status", "description": "读取本会话中的一个运行。运行结束时会有通知，无需轮询。",
        "parameters": {
            "type": "object", "required": ["run"], "additionalProperties": False,
            "properties": {"run": {"type": "string"}},
        },
    },
    {
        "name": "ask_user", "description": "需要用户决定时出一张提问卡片。",
        "parameters": {
            "type": "object", "required": ["question"], "additionalProperties": False,
            "properties": {
                "question": {"type": "string", "maxLength": MAX_QUESTION},
                "options": {"type": "array", "maxItems": MAX_OPTIONS,
                            "items": {"type": "string", "maxLength": MAX_OPTION}},
            },
        },
    },
]


def read_state(thread: Path) -> dict:
    try:
        return read_json(thread / "orchestrator" / "state.json")
    except FileNotFoundError:
        return {"status": "idle", "error": None, "pending": [], "cost_usd": 0, "next_request": 1}


def save_state(thread: Path, state: dict) -> None:
    directory = thread / "orchestrator"
    directory.mkdir(exist_ok=True)
    write_json(directory / "state.json", state)


def _text(value, field: str, limit: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise Problem(422, f"{field} 必须是非空字符串")
    if limit is not None and len(value) > limit:
        raise Problem(422, f"{field} 不能超过 {limit} 个字符")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise Problem(422, f"{field} 不是有效的 UTF-8 文本") from None
    return value


def _text_list(body: dict, field: str, length: int, item_limit: int | None = None) -> list[str]:
    items = body.get(field, [])
    if not isinstance(items, list) or len(items) > length:
        raise Problem(422, f"{field} 必须是数组，最多 {length} 项")
    return [_text(item, field, item_limit) for item in items]


class Tools:
    def __init__(self, paths: Paths, thread: Path):
        self.store = Store(paths)
        self.agents = Agents(paths)
        self.thread = thread
        self.intent_file = thread / "orchestrator" / "tool-intent.json"

    @contextmanager
    def _intent(self, call: str, **action):
        # Each side effect records its call before committing the run or pending request.
        write_json(self.intent_file, {"call": call, "cursor": event_size(self.thread), **action})
        try:
            yield
        finally:
            self.intent_file.unlink(missing_ok=True)

    def recover_intent(self, missing: set[str]) -> tuple[str, dict] | None:
        with locked(self.thread / "thread.lock"):
            try:
                intent = read_json(self.intent_file)
            except FileNotFoundError:
                return None
            call = intent["call"]
            if call not in missing:
                return None
            if "request" in intent:
                request = intent["request"]
                pending = any(item["id"] == request["id"] for item in read_state(self.thread)["pending"])
                if pending:
                    append(self.thread, "orchestrator.request", call=call, request=request)
                resolved = any(event["type"] == "orchestrator.resolve" and event["data"]["request"] == request["id"]
                               for event in events(self.thread, intent["cursor"]))
                if pending or resolved:
                    return call, self._request_result(request)
            else:
                for path in self.store.runs(self.thread):
                    if read_json(path / "input.json")["agent"].get("_orchestrator_call") != call:
                        continue
                    run = read_json(path / "run.json")
                    if not any(event["run"] == run["id"] and event["type"] == "run.status"
                               for event in events(self.thread, intent["cursor"])):
                        append(self.thread, "run.status", run=run, status="queued", origin="orchestrator")
                    append(self.thread, "orchestrator.delegate", run=run, call=call, **intent["delegate"])
                    if run["status"] == "queued":
                        self._launch(path)
                    return call, {"run": run["id"], "status": "queued"}
            return None

    def execute(self, call: ToolCall) -> dict:
        try:
            body = json.loads(call.arguments)
        except (ValueError, RecursionError):
            return {"error": "工具参数不是合法的 JSON"}
        specification = next((tool for tool in TOOLS if tool["name"] == call.name), None)
        if specification is None:
            return {"error": f"未知工具：{call.name}"}
        if not isinstance(body, dict) or body.keys() - specification["parameters"]["properties"].keys():
            return {"error": "工具参数必须是对象，并且只包含已定义的字段"}
        with locked(self.thread / "thread.lock"):
            state = read_state(self.thread)
            if state["status"] == "stopped":
                return {"error": "中控已停止"}
            try:
                if call.name == "delegate":
                    return self._delegate(call.id, body, state)
                if call.name == "ask_user":
                    return self._ask(call.id, body, state)
                return self._run_status(body)
            except Problem as exc:
                return {"error": str(exc)}

    def _validate_delegate(self, body: dict, info: dict) -> tuple[dict, dict, str]:
        name = _text(body.get("agent"), "agent", 32)
        agent = self.agents.read(name)
        instructions = _text(body.get("instructions"), "instructions", MAX_INSTRUCTIONS)
        access = body.get("access")
        if access not in ("read", "write") or (access == "write" and agent["access"] != "write"):
            raise Problem(422, f"access 无效或高于 @{name} 的配置权限")
        workdir = body.get("workdir", "thread")
        if workdir not in ("thread", "project"):
            raise Problem(422, "workdir 必须是 thread 或 project")
        if info["mode"] == "project":
            workdir = "thread"
        attach = _text_list(body, "attach", MAX_ATTACHMENTS)
        if len(set(attach)) != len(attach):
            raise Problem(422, "attach 里的编号不能重复")
        prompt = orchestrated_prompt(self.thread, instructions, attach)
        return agent, {"agent": name, "instructions": instructions, "access": access,
                       "workdir": workdir, "attach": attach}, prompt

    def _request(self, call: str, state: dict, kind: str, body: dict) -> dict:
        number = state["next_request"]
        ref = ("c" if kind == "confirm" else "q") + str(number)
        request = {"id": ref, "kind": kind, "created_at": now_iso(), **body}
        with self._intent(call, request=request):
            state["next_request"] += 1
            state["pending"].append(request)
            save_state(self.thread, state)
            append(self.thread, "orchestrator.request", call=call, request=request)
        return self._request_result(request)

    @staticmethod
    def _request_result(request: dict) -> dict:
        status = "waiting_confirmation" if request["kind"] == "confirm" else "waiting"
        return {"request": request["id"], "status": status}

    def _delegate(self, call: str, body: dict, state: dict) -> dict:
        info = read_json(self.thread / "thread.json")
        agent, details, prompt = self._validate_delegate(body, info)
        if details["access"] == "write" and (agent["confirm_write"] or details["workdir"] == "project"):
            return self._request(call, state, "confirm", details)
        with self._intent(call, delegate=details):
            path, run = self._create_run(info, {**agent, "_orchestrator_call": call}, details, prompt)
            append(self.thread, "orchestrator.delegate", run=run, call=call, **details)
            self._launch(path)
        return {"run": run["id"], "status": "queued"}

    def _ask(self, call: str, body: dict, state: dict) -> dict:
        question = _text(body.get("question"), "question", MAX_QUESTION)
        options = _text_list(body, "options", MAX_OPTIONS, MAX_OPTION)
        data = {"question": question}
        if "options" in body:
            data["options"] = options
        return self._request(call, state, "question", data)

    def _run_status(self, body: dict) -> dict:
        rid = _text(body.get("run"), "run")
        if not re.fullmatch("[0-9a-f]{12}", rid):
            raise Problem(422, f"运行编号无效：{rid}")
        path = self.thread / "runs" / rid
        try:
            run = runner.read_run(path, under_lock=True)
        except FileNotFoundError:
            raise Problem(422, f"这个会话中没有运行 {rid}") from None
        result = {"run": rid, **{field: run[field] for field in ("agent", "status", "changed_files", "git")}}
        reply = ""
        if run["status"] in ACTIVE:
            result["note"] = "运行结束时 sebland 会通知你，不用再查"
        else:
            if run["status"] != "stopped":
                reply = read_reply(path) or ""
            result["reply_chars"] = len(reply)
            result["handoff"] = extract_handoff(reply) if run["origin"] == "orchestrator" else None
        if run.get("error") is not None:
            result["error"] = omit_reply_from_error(run["error"], reply)
        return result

    def _create_run(self, info: dict, agent: dict, details: dict, prompt: str) -> tuple[Path, dict]:
        project = read_json(self.thread.parent.parent / "project.json")
        fresh = details["workdir"] == "project"
        if fresh:
            workdir = project["path"]
            if not Path(workdir).is_dir():
                raise Problem(422, "项目目录不存在")
            session = {}
        else:
            pending_workdir = info["workdir"] is None
            self.store.prepare_workdir(self.thread, info, project)
            workdir = info["workdir"]
            session = info["agents"].get(agent["name"], {})
            if pending_workdir:
                write_json(self.thread / "thread.json", info)
                append(self.thread, "thread.update", workdir=workdir)
        return self.store.create_run(
            self.thread, agent, workdir, "0", session,
            access=details["access"], origin="orchestrator", prompt=prompt, fresh=fresh,
        )

    @staticmethod
    def _launch(path: Path) -> None:
        try:
            runner.launch(path)
        except BackgroundStartError:
            # The published run is still the result. Runner recovery emits failed if it could not start.
            runner.read_run(path, under_lock=True)

    def resolve(self, ref: str, body: dict) -> tuple[dict, bool]:
        with locked(self.thread / "thread.lock"):
            state = read_state(self.thread)
            request = next((item for item in state["pending"] if item["id"] == ref), None)
            if request is None:
                if any(event["type"] == "orchestrator.request" and event["data"]["request"]["id"] == ref
                       for event in events(self.thread)):
                    raise Problem(409, f"卡片 {ref} 已处理")
                raise Problem(404, f"卡片 {ref} 不存在")
            data = {"request": ref}
            path = run = None
            action = body.get("action")
            if request["kind"] == "question":
                data.update(action="answer", answer=_text(body.get("answer"), "answer"))
            elif action == "cancel":
                data["action"] = action
                if "reason" in body:
                    reason = body["reason"]
                    if not isinstance(reason, str) or "\0" in reason:
                        raise Problem(422, "reason 必须是字符串")
                    data["reason"] = reason
            elif action in ("run", "edit"):
                data["action"] = action
                info = read_json(self.thread / "thread.json")
                try:
                    if action == "edit":
                        data["instructions"] = _text(body.get("instructions"), "instructions", MAX_INSTRUCTIONS)
                        request = {**request, "instructions": data["instructions"]}
                    agent, details, prompt = self._validate_delegate(request, info)
                    path, run = self._create_run(info, agent, details, prompt)
                except Problem as exc:
                    raise Problem(409, f"不能执行卡片 {ref}：{exc}") from exc
            else:
                raise Problem(422, "action 必须是 run、edit 或 cancel")
            state["pending"] = [item for item in state["pending"] if item["id"] != ref]
            save_state(self.thread, state)
            append(self.thread, "orchestrator.resolve", run=run, **data)
            result = {"request": request}
            if run is not None:
                result["run"] = run
                self._launch(path)
            return result, data["action"] in ("cancel", "answer")
