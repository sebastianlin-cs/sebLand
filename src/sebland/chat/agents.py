"""与界面共用的 agent 配置和 Claude 插件目录。"""

import hashlib
import json
import re
import tomllib
from pathlib import Path
from uuid import uuid4

from sebland.chat.store import Problem, atomic_write, write_json
from sebland.paths import Paths
from sebland.state import now_iso

NAME = re.compile(r"[a-z][a-z0-9-]{0,31}")
DEFAULT_FIELDS = {"model": "", "allowed_tools": [], "extra_args": [], "env_passthrough": [], "confirm_write": True}
REQUIRED = ("title", "runtime", "access", "instructions")


CLAUDE_CONTROLLED_ARGS = {
    "--session-id", "--resume", "-r", "--continue", "-c", "--fork-session",
    "--no-session-persistence", "--output-format", "--input-format", "--json-schema",
    "--permission-mode", "--allowedTools", "--allowed-tools", "--plugin-dir",
    "--append-system-prompt", "--append-system-prompt-file", "--setting-sources",
    "--strict-mcp-config", "--ignore-user-config",
}
CODEX_CONTROLLED_ARGS = {"--listen", "--stdio", "--print-startup-config"}
CODEX_CONTROLLED_KEYS = {"approval_policy", "sandbox_mode"}


def validate_extra_args(agent: dict) -> None:
    args = agent["extra_args"]
    for index, arg in enumerate(args):
        flag, _, value = arg.partition("=")
        if arg.startswith(("--dangerously-", "--allow-dangerously-")) or "danger-full-access" in arg:
            raise Problem(422, f"extra_args 不允许参数：{arg}")
        if agent["runtime"] == "claude":
            if flag in CLAUDE_CONTROLLED_ARGS or flag.startswith(("-r", "-c")):
                raise Problem(422, f"extra_args 不允许参数：{arg}")
            continue
        if flag in CODEX_CONTROLLED_ARGS or flag.startswith(("--ws-", "--startup-")):
            raise Problem(422, f"extra_args 不允许参数：{arg}")
        if arg in {"-c", "--config"}:
            value = args[index + 1] if index + 1 < len(args) else ""
        elif arg.startswith("-c"):
            value = arg[2:].removeprefix("=")
        elif flag != "--config":
            continue
        key = value.partition("=")[0].strip().strip("'\"").strip()
        if key in CODEX_CONTROLLED_KEYS:
            parameter = f"{arg} {value}" if arg in {"-c", "--config"} else arg
            raise Problem(422, f"extra_args 不允许参数：{parameter}")


def _check(value: dict, *, from_disk: bool = False) -> dict:
    fields = {**DEFAULT_FIELDS, **value}
    for field in ("name", *REQUIRED):
        if field not in value:
            raise Problem(400, f"缺少字段 {field}")
    if not isinstance(fields["name"], str) or not NAME.fullmatch(fields["name"]):
        raise Problem(422, "agent 名字须以小写字母开头，只含小写字母、数字和连字符，最多 32 个字符")
    for key in ("title", "runtime", "access", "model", "instructions"):
        if not isinstance(fields[key], str) or "\0" in fields[key]:
            raise Problem(422, f"{key} 必须是字符串")
    if not fields["title"].strip() or fields["runtime"] not in ("claude", "codex") or fields["access"] not in ("read", "write"):
        raise Problem(422, "agent 的显示名不能为空，runtime 或 access 无效")
    for key in ("allowed_tools", "extra_args", "env_passthrough"):
        if not isinstance(fields[key], list) or any(not isinstance(x, str) or "\0" in x for x in fields[key]):
            raise Problem(422, f"{key} 必须是字符串数组")
    if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) for name in fields["env_passthrough"]):
        raise Problem(422, "env_passthrough 必须包含有效的环境变量名")
    if not isinstance(fields["confirm_write"], bool):
        raise Problem(422, "confirm_write 必须是布尔值")
    # The runner validates the queued snapshot so a bad disk config gets a failed run.
    if not from_disk:
        validate_extra_args(fields)
    return {key: fields[key] for key in ("name", *REQUIRED, *DEFAULT_FIELDS)}


def _manifest(path: Path) -> None:
    target = path / ".claude-plugin" / "plugin.json"
    target.parent.mkdir(exist_ok=True)
    try:
        existing = json.loads(target.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        existing = None
    if existing != {"name": path.name}:
        write_json(target, {"name": path.name})


def _quote(text: str) -> str:
    return json.dumps(text, ensure_ascii=False).replace("\x7f", r"\u007f")


def _toml(value: str | list[str] | bool) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(map(_quote, value)) + "]"
    if isinstance(value, bool):
        return "true" if value else "false"
    return _quote(value)


class Agents:
    def __init__(self, paths: Paths):
        self.root = paths.agents

    def names(self) -> list[str]:
        return sorted(
            p.name for p in self.root.glob("*")
            if NAME.fullmatch(p.name) and (p / "agent.toml").is_file()
        )

    def ensure_defaults(self) -> None:
        if not self.names() and not any((self.root / ".trash").glob("*")):
            self.save({
                "name": "claude", "title": "Claude 架构师", "runtime": "claude", "access": "read",
                "instructions": "你是架构师。理解项目和用户目标，给出可执行的设计建议。\n",
            })
            self.save({
                "name": "codex", "title": "Codex 程序员", "runtime": "codex", "access": "write",
                "instructions": "你是程序员。按用户要求实现并验证改动，说明结果。\n",
            })

    def path(self, name: str) -> Path:
        if not NAME.fullmatch(name) or not (self.root / name / "agent.toml").is_file():
            raise Problem(404, f"agent 不存在：{name}")
        return self.root / name

    def read(self, name: str) -> dict:
        path = self.path(name)
        config = (path / "agent.toml").read_bytes()
        instructions_path = path / "instructions.md"
        instructions = instructions_path.read_bytes() if instructions_path.exists() else b""
        value = _check({
            **tomllib.loads(config.decode()), "name": name, "instructions": instructions.decode(),
        }, from_disk=True)
        skills = path / "skills"
        files = sorted(file for file in skills.rglob("*") if file.is_file())
        digest = hashlib.sha256(config + instructions)
        for file in files:
            relative = file.relative_to(skills).as_posix().encode("utf-8")
            content = file.read_bytes()
            digest.update(f"{len(relative)}:{len(content)}:".encode("ascii"))
            digest.update(relative)
            digest.update(content)
        value["skills"] = sorted(p.parent.name for p in skills.glob("*/SKILL.md") if p.is_file())
        value["config_hash"] = digest.hexdigest()
        return value

    def save(self, value: dict, name: str | None = None) -> dict:
        info = _check(value)
        if name is not None:
            path = self.path(name)
            if info["name"] != name:
                raise Problem(422, "不能修改 agent 名字")
        else:
            path = self.root / info["name"]
            try:
                path.mkdir(parents=True)
            except FileExistsError as exc:
                raise Problem(409, f"agent 已存在：{info['name']}") from exc
        config = {key: value for key, value in info.items() if key not in {"name", "instructions"}}
        if "confirm_write" not in value:
            config.pop("confirm_write")
            if name is not None:
                # Older clients omit the new field when updating other settings.
                try:
                    previous = tomllib.loads((path / "agent.toml").read_text(encoding="utf-8"))
                except (FileNotFoundError, ValueError):
                    previous = {}
                if isinstance(previous.get("confirm_write"), bool):
                    config["confirm_write"] = previous["confirm_write"]
        atomic_write(path / "instructions.md", info["instructions"])
        _manifest(path)
        atomic_write(path / "agent.toml", "".join(f"{key} = {_toml(value)}\n" for key, value in config.items()))
        return self.read(info["name"])

    def delete(self, name: str) -> None:
        path = self.path(name)
        trash = self.root / ".trash"
        trash.mkdir(exist_ok=True)
        path.rename(trash / f"{name}-{now_iso()}-{uuid4().hex[:6]}")

    def plugin(self, name: str) -> Path:
        path = self.path(name)
        _manifest(path)
        return path
