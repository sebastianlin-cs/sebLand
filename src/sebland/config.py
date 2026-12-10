"""通过 tomllib 读取配置，运行时不需要第三方依赖。"""

import tomllib
import warnings
from dataclasses import dataclass, field, fields
from pathlib import Path

from sebland.paths import get_paths


@dataclass(frozen=True)
class AgentConfig:
    bin: str
    model: str = ""
    timeout_s: int = 3600
    extra_args: list[str] = field(default_factory=list)
    env_passthrough: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ClaudeConfig(AgentConfig):
    bin: str = "claude"
    timeout_s: int = 1800
    max_budget_usd: int | float = 0


@dataclass(frozen=True)
class VerifyConfig:
    timeout_s: int = 600


@dataclass(frozen=True)
class FlowConfig:
    design_gate: str = "auto"
    auto_commit: bool = True


@dataclass(frozen=True)
class Config:
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    codex: AgentConfig = field(default_factory=lambda: AgentConfig(bin="codex"))
    verify: VerifyConfig = field(default_factory=VerifyConfig)
    flow: FlowConfig = field(default_factory=FlowConfig)


def _section(name: str, raw: object, default: object) -> object:
    if not isinstance(raw, dict):
        raise ValueError(f"配置 {name} 必须是一个表")
    known = {item.name for item in fields(default)}
    values = {}
    for key, value in raw.items():
        if key not in known:
            warnings.warn(f"未知配置项：{name}.{key}", stacklevel=2)
            continue
        expected = getattr(default, key)
        if key in ("extra_args", "env_passthrough"):
            valid = isinstance(value, list) and all(isinstance(x, str) for x in value)
        elif key == "max_budget_usd":
            valid = type(value) in (int, float) and value >= 0
        else:
            valid = type(value) is type(expected)
        if not valid:
            raise ValueError(f"配置 {name}.{key} 类型或值不合法")
        if key == "timeout_s" and value <= 0:
            raise ValueError(f"配置 {name}.timeout_s 必须大于 0")
        if key == "bin" and not value.strip():
            raise ValueError(f"配置 {name}.bin 不能为空")
        if key == "design_gate" and value not in ("auto", "always"):
            raise ValueError("配置 flow.design_gate 必须是 auto 或 always")
        values[key] = value
    return type(default)(**{key: values.get(key, getattr(default, key)) for key in known})


def load_config(path: Path | None = None) -> Config:
    path = path if path is not None else get_paths().config
    if not path.exists():
        return Config()
    try:
        with path.open("rb") as stream:
            raw = tomllib.load(stream)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"配置文件格式错误：{exc}") from exc
    defaults = Config()
    values = {}
    for name, value in raw.items():
        if name not in {item.name for item in fields(defaults)}:
            warnings.warn(f"未知配置项：{name}", stacklevel=2)
            continue
        values[name] = _section(name, value, getattr(defaults, name))
    return Config(**values)
