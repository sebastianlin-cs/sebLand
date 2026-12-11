"""中控使用的模型接口和用量计算。"""

from dataclasses import asdict, dataclass
from typing import Protocol

from sebland.config import OrchestratorConfig


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    cache_read_tokens: int
    output_tokens: int
    reasoning_tokens: int
    cost_usd: float
    estimated: bool

    def event_data(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class Completion:
    message: dict
    tool_calls: list[ToolCall]
    finish_reason: str
    usage: Usage
    model: str
    request_id: str | None
    duration_s: float


class ProviderError(Exception):
    def __init__(
        self, kind: str, message: str, *, request_id: str | None = None,
        usage: Usage | None = None,
    ):
        if request_id:
            message = f"{message}（请求 ID：{request_id}）"
        super().__init__(message)
        self.kind = kind
        self.request_id = request_id
        self.usage = usage


class LLMProvider(Protocol):
    def complete(
        self, *, system: str, messages: list[dict], tools: list[dict],
    ) -> Completion: ...


def cost(hit: int, miss: int, output: int, config: OrchestratorConfig) -> float:
    return (
        hit * config.price_cache_hit
        + miss * config.price_cache_miss
        + output * config.price_output
    ) / 1_000_000


def estimate(request_bytes: int, config: OrchestratorConfig) -> Usage:
    miss = (request_bytes + 1) // 2
    return Usage(miss, 0, config.max_tokens, 0, cost(0, miss, config.max_tokens, config), True)
