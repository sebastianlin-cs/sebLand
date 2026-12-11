"""通过 tomllib 读取配置，运行时不需要第三方依赖。"""

import math
import tomllib
import warnings
from dataclasses import dataclass, field, fields
from pathlib import Path
from urllib.parse import urlsplit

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
class OrchestratorConfig:
    provider: str = ""
    model: str = "deepseek-v4-pro"
    api_key_env: str = "DEEPSEEK_API_KEY"
    base_url: str = "https://api.deepseek.com"
    reasoning_effort: str = "low"
    max_tokens: int = 8192
    timeout_s: int | float = 300
    io_timeout_s: int | float = 45
    max_cost_usd_per_thread: int | float = 1
    price_cache_hit: int | float = 0.044
    price_cache_miss: int | float = 1.32
    price_output: int | float = 3.96

    def __post_init__(self) -> None:
        if self.provider not in ("", "deepseek"):
            raise ValueError('配置 orchestrator.provider 必须是 "" 或 deepseek')
        for key in ("model", "reasoning_effort"):
            value = getattr(self, key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"配置 orchestrator.{key} 必须是非空字符串")
        if not isinstance(self.api_key_env, str):
            raise ValueError("配置 orchestrator.api_key_env 必须是字符串")
        object.__setattr__(self, "base_url", _orchestrator_url(self.base_url))

        for key in (
            "max_tokens", "timeout_s", "io_timeout_s", "max_cost_usd_per_thread",
            "price_cache_hit", "price_cache_miss", "price_output",
        ):
            value = getattr(self, key)
            if type(value) not in (int, float) or (isinstance(value, float) and not math.isfinite(value)):
                raise ValueError(f"配置 orchestrator.{key} 必须是有限数字")
            if key in ("max_tokens", "timeout_s", "io_timeout_s"):
                if value <= 0:
                    raise ValueError(f"配置 orchestrator.{key} 必须大于 0")
            elif value < 0:
                raise ValueError(f"配置 orchestrator.{key} 不能小于 0")
        if self.max_tokens != int(self.max_tokens):
            raise ValueError("配置 orchestrator.max_tokens 必须是正整数")
        object.__setattr__(self, "max_tokens", int(self.max_tokens))


def _orchestrator_url(value: str) -> str:
    if isinstance(value, str) and not any(
        char.isspace() or ord(char) < 32 or char == "\x7f" for char in value
    ):
        try:
            parts = urlsplit(value)
            # Accessing port validates the authority even when only the URL is stored.
            _ = parts.port
        except ValueError:
            pass
        else:
            allowed_host = parts.scheme == "https" or (
                parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")
            )
            if (
                allowed_host and parts.hostname and parts.username is None
                and "?" not in value and "#" not in value
            ):
                return value.rstrip("/")
    raise ValueError("配置 orchestrator.base_url 必须是 HTTPS 或本机的 HTTP 地址")


@dataclass(frozen=True)
class Config:
    claude: ClaudeConfig = field(default_factory=ClaudeConfig)
    codex: AgentConfig = field(default_factory=lambda: AgentConfig(bin="codex"))
    verify: VerifyConfig = field(default_factory=VerifyConfig)
    flow: FlowConfig = field(default_factory=FlowConfig)
    orchestrator: OrchestratorConfig = field(default_factory=OrchestratorConfig)


def _section(name: str, raw: object, default: object) -> object:
    if not isinstance(raw, dict):
        raise ValueError(f"配置 {name} 必须是一个表")
    known = {item.name for item in fields(default)}
    values = {}
    for key, value in raw.items():
        if key not in known:
            warnings.warn(f"未知配置项：{name}.{key}", stacklevel=2)
            continue
        if isinstance(default, OrchestratorConfig):
            values[key] = value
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
