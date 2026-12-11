"""M7a 的离线配置、协议、花费及错误验收。"""

import json
import socket
import sys
from dataclasses import asdict
from pathlib import Path
from textwrap import dedent
from time import monotonic

import pytest

from fakes.fake_deepseek import (
    Error,
    Redirect,
    Stream,
    comment_frame,
    data_frame,
    done_frame,
    fake_deepseek,
    finish_frame,
    reasoning_frame,
    replay,
    text_frame,
    token_usage,
    tool_frames,
)
from sebland import __version__
from sebland.config import OrchestratorConfig, load_config
from sebland.orchestrator import deepseek
from sebland.orchestrator.deepseek import DeepSeek, read_key
from sebland.orchestrator.provider import ProviderError, Usage, cost, estimate

FAKE_KEY = "fake-deepseek-fixture-token"
KEY_ENV = "M7A_TEST_DEEPSEEK_KEY"
PROBES = Path(__file__).resolve().parents[1] / "docs" / "probes" / "m7"


@pytest.fixture
def request_key(monkeypatch):
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    return FAKE_KEY


@pytest.fixture
def sleeps(monkeypatch):
    delays = []
    monkeypatch.setattr(deepseek, "sleep", delays.append)
    return delays


@pytest.fixture
def blank_path(monkeypatch, tmp_path):
    monkeypatch.delenv(KEY_ENV, raising=False)
    fixture_bin = tmp_path / "bin"
    fixture_bin.mkdir()
    monkeypatch.setenv("PATH", str(fixture_bin))
    return fixture_bin


def _config(base_url, **options):
    return OrchestratorConfig(
        provider="deepseek", api_key_env=KEY_ENV, base_url=base_url, **options,
    )


def _complete(config, *, tools=()):
    return DeepSeek(config).complete(
        system="你是测试中控。",
        messages=[{"role": "user", "content": "回复测试。"}],
        tools=list(tools),
    )


def _success():
    return Stream([text_frame("完成"), finish_frame(usage=token_usage()), done_frame()])


def _check_error(error, kind):
    assert error.kind == kind
    assert all(FAKE_KEY not in text for text in (str(error), repr(error), repr(error.args)))
    assert error.__context__ is None
    assert error.__cause__ is None


def test_config_defaults(tmp_path):
    config = load_config(tmp_path / "absent.toml").orchestrator
    assert asdict(config) == {
        "provider": "", "model": "deepseek-v4-pro", "api_key_env": "DEEPSEEK_API_KEY",
        "base_url": "https://api.deepseek.com", "reasoning_effort": "low", "max_tokens": 8192,
        "timeout_s": 300, "io_timeout_s": 45, "max_cost_usd_per_thread": 1,
        "price_cache_hit": 0.044, "price_cache_miss": 1.32, "price_output": 3.96,
    }


@pytest.mark.parametrize(("item", "value"), [
    ("provider", '"other"'),
    ("model", '""'),
    ("reasoning_effort", '"   "'),
    ("api_key_env", "1"),
    ("base_url", '"http://example.com"'),
    ("base_url", '"ftp://127.0.0.1"'),
    ("base_url", '"http://127.0.0.1:abc"'),
    ("base_url", '"http://example.com@127.0.0.1"'),
    ("base_url", '"https:///"'),
    ("max_tokens", "0"),
    ("max_tokens", "1.5"),
    ("max_tokens", "true"),
    ("timeout_s", "0"),
    ("io_timeout_s", "-0.25"),
    ("io_timeout_s", "inf"),
    ("max_cost_usd_per_thread", "-1"),
    ("price_cache_hit", "-0.1"),
    ("price_cache_miss", "-1"),
    ("price_output", "-1.5"),
    ("price_output", "nan"),
])
def test_config_rejects_each_invalid_field(tmp_path, item, value):
    config_file = tmp_path / "config.toml"
    config_file.write_text(f"[orchestrator]\n{item} = {value}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=rf"orchestrator\.{item}"):
        load_config(config_file)


@pytest.mark.parametrize("url", ["http://127.0.0.1:8765", "http://localhost:8765/v1", "https://example.com/v1"])
def test_config_accepts_urls_and_numeric_types(tmp_path, url):
    config_file = tmp_path / "config.toml"
    config_file.write_text(dedent(f"""\
        [orchestrator]
        provider = "deepseek"
        base_url = "{url}///"
        max_tokens = 16.0
        timeout_s = 2.5
        io_timeout_s = 1
        max_cost_usd_per_thread = 0
        price_cache_hit = 0
        price_cache_miss = 2.5
        price_output = 4
        """), encoding="utf-8")
    config = load_config(config_file).orchestrator
    assert config.base_url == url
    assert config.max_tokens == 16
    assert type(config.max_tokens) is int
    assert config.timeout_s == 2.5
    assert config.io_timeout_s == 1
    assert config.max_cost_usd_per_thread == 0
    assert (config.price_cache_hit, config.price_cache_miss, config.price_output) == (0, 2.5, 4)


def test_request_headers_tools_and_thinking(request_key):
    tool = {"name": "delegate", "description": "分派任务", "parameters": {"type": "object"}}
    with fake_deepseek(_success(), _success()) as server:
        _complete(_config(f"{server.base_url}/v1/", reasoning_effort="low", max_tokens=42), tools=[tool])
        _complete(_config(server.base_url, reasoning_effort="none"))

    first, second = server.requests
    assert first.path == "/v1/chat/completions"
    assert first.headers["authorization"] == f"Bearer {request_key}"
    assert first.headers["user-agent"] == f"sebland/{__version__}"
    assert first.headers["content-type"] == "application/json"
    assert first.body == {
        "model": "deepseek-v4-pro",
        "messages": [{"role": "system", "content": "你是测试中控。"},
                     {"role": "user", "content": "回复测试。"}],
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 42,
        "thinking": {"type": "enabled"},
        "reasoning_effort": "low",
        "tools": [{"type": "function", "function": tool}],
        "tool_choice": "auto",
    }
    assert second.path == "/chat/completions"
    assert second.body["thinking"] == {"type": "disabled"}
    assert {"tools", "tool_choice", "reasoning_effort"}.isdisjoint(second.body)


def test_replay_text_sample(request_key):
    with fake_deepseek(replay(PROBES / "e5-text.sse")) as server:
        result = _complete(_config(server.base_url))

    assert result.message == {"role": "assistant", "content": "探针就绪"}
    assert result.tool_calls == []
    assert result.finish_reason == "stop"
    assert result.model == "deepseek-v4-pro"
    assert result.request_id == "a3c7e08c-a1e0-42c7-af30-c84ea52186fb"
    assert result.duration_s >= 0
    assert result.usage == Usage(25, 0, 4, 0, cost(0, 25, 4, OrchestratorConfig()), False)


def test_replay_tool_sample(request_key):
    with fake_deepseek(replay(PROBES / "e5-tool.sse")) as server:
        result = _complete(_config(server.base_url))

    call, = result.tool_calls
    assert result.finish_reason == "tool_calls"
    assert call.id == "call_00_LA1BCXtto14KG0bZM1t23482"
    assert call.name == "delegate"
    assert json.loads(call.arguments) == {
        "agent": "claude", "access": "read", "attach": ["msg-17"],
        "instructions": "逐条核对三枚蓝色标签，返回结果与编号。",
    }
    assert result.message == {
        "role": "assistant", "content": "",
        "tool_calls": [{"id": call.id, "type": "function",
                        "function": {"name": call.name, "arguments": call.arguments}}],
    }
    assert (result.usage.input_tokens, result.usage.cache_read_tokens, result.usage.output_tokens) == (30, 384, 100)


def test_sse_comments_extra_blank_lines_reasoning_and_separate_usage(request_key):
    frames = [
        comment_frame(), b"\r\n\n", reasoning_frame("先"), text_frame("答"),
        comment_frame(), reasoning_frame("想"), text_frame("案"), finish_frame(),
        data_frame(choices=[], usage=token_usage(hit=100, miss=5, output=6, reasoning=4)),
        done_frame(),
    ]
    with fake_deepseek(Stream(frames, headers={"x-request-id": "response-id"})) as server:
        result = _complete(_config(server.base_url))

    assert result.request_id == "response-id"
    assert result.finish_reason == "stop"
    assert result.message == {"role": "assistant", "content": "答案", "reasoning_content": "先想"}
    assert result.usage.event_data() == {
        "input_tokens": 5, "cache_read_tokens": 100, "output_tokens": 6,
        "reasoning_tokens": 4, "estimated": False,
        "cost_usd": cost(100, 5, 6, OrchestratorConfig()),
    }


def test_sse_interleaves_tools_by_index_and_keeps_arguments_raw(request_key):
    one = tool_frames(0, "id-1", "first", '{"key":', " true}")
    two = tool_frames(1, "id-2", "second", "incomplete JSON")
    frames = [two[0], one[0], one[1], two[1], one[2],
              finish_frame("tool_calls", usage=token_usage()), done_frame()]
    with fake_deepseek(Stream(frames)) as server:
        result = _complete(_config(server.base_url))

    assert [call.id for call in result.tool_calls] == ["id-1", "id-2"]
    assert [call.arguments for call in result.tool_calls] == ['{"key": true}', "incomplete JSON"]


def test_cost_and_estimate():
    config = OrchestratorConfig(max_tokens=16)
    assert abs(cost(2944, 128, 4, config) - 0.000314336) < 1e-12
    usage = estimate(403, config)
    assert usage == Usage(202, 0, 16, 0, cost(0, 202, 16, config), True)


@pytest.mark.parametrize(("status", "kind"), [(401, "auth"), (402, "balance")])
def test_http_auth_and_balance_do_not_use_error_body(request_key, sleeps, status, kind):
    with fake_deepseek(Error(status, f"拒绝这个凭证 {request_key}", {"x-request-id": "err-1"})) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url))

    _check_error(info.value, kind)
    assert info.value.request_id == "err-1"
    assert "err-1" in str(info.value)
    assert "拒绝这个凭证" not in str(info.value)
    assert len(server.requests) == 1
    assert sleeps == []


@pytest.mark.parametrize("status", [400, 422])
def test_http_invalid_uses_first_300_characters(request_key, sleeps, status):
    detail = "一" * 299 + "二三四"
    with fake_deepseek(Error(status, detail)) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url))

    _check_error(info.value, "invalid")
    assert str(info.value).endswith(detail[:300])
    assert detail[300:] not in str(info.value)
    assert len(server.requests) == 1
    assert sleeps == []


def test_invalid_redacts_secret_before_truncation_and_in_request_id(request_key):
    detail = "一" * 295 + request_key
    with fake_deepseek(Error(400, detail, {"x-request-id": f"req-{request_key}"})) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url))

    _check_error(info.value, "invalid")
    assert request_key[:5] not in str(info.value)
    assert info.value.request_id == "req-[已隐藏]"


@pytest.mark.parametrize(("retry_after", "delay"), [("2", 2), ("300", 30)])
def test_rate_limit_retries_with_retry_after(request_key, sleeps, retry_after, delay):
    with fake_deepseek(Error(429, headers={"Retry-After": retry_after}), _success()) as server:
        result = _complete(_config(server.base_url))

    assert result.finish_reason == "stop"
    assert len(server.requests) == 2
    assert sleeps == [delay]


def test_exhausts_four_server_attempts(request_key, sleeps):
    with fake_deepseek(*[Error(500)] * 4) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url))

    _check_error(info.value, "server")
    assert len(server.requests) == 4
    assert len(sleeps) == 3
    assert all(base <= wait <= base + 0.5 for base, wait in zip((1, 2, 4), sleeps))


@pytest.mark.parametrize(("status", "kind"), [(429, "rate_limit"), (501, "server")])
def test_other_retry_boundaries(request_key, sleeps, status, kind):
    with fake_deepseek(*[Error(status)] * 4) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url))

    _check_error(info.value, kind)
    assert len(server.requests) == (4 if status == 429 else 1)


def test_connection_refused_retries_three_times(request_key, sleeps):
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = unused.getsockname()[1]
    with pytest.raises(ProviderError) as info:
        _complete(_config(f"http://127.0.0.1:{port}"))

    _check_error(info.value, "network")
    assert info.value.usage is None
    assert len(sleeps) == 3


@pytest.mark.parametrize("broken_transport", [True, False])
def test_stream_disconnect_after_tool_and_usage_is_incomplete(request_key, sleeps, broken_transport):
    frames = [
        b'data: {"id": "stream-id", "choices": []}\n\n',
        *tool_frames(0, "id-1", "delegate", "{}"),
        finish_frame("tool_calls", usage=token_usage()),
    ]
    stream = Stream(frames, disconnect_after=len(frames) if broken_transport else None)
    with fake_deepseek(stream, _success()) as server:
        config = _config(server.base_url, max_tokens=16)
        with pytest.raises(ProviderError) as info:
            _complete(config)

    _check_error(info.value, "incomplete")
    assert info.value.request_id == "stream-id"
    assert info.value.usage is not None and info.value.usage.estimated
    assert info.value.usage.output_tokens == 16
    assert len(server.requests) == 1
    assert sleeps == []


def test_stream_timeout_between_frames(request_key, sleeps):
    stream = Stream([text_frame("一"), text_frame("二")], pause_after={1: 0.4})
    with fake_deepseek(stream) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url, io_timeout_s=0.08))

    _check_error(info.value, "timeout")
    assert info.value.usage is not None and info.value.usage.estimated
    assert len(server.requests) == 1
    assert sleeps == []


def test_total_timeout_while_one_line_arrives_in_small_pieces(request_key, sleeps):
    stream = Stream([b"data: ", *([b"x"] * 30)], pause_after=dict.fromkeys(range(1, 31), 0.04))
    with fake_deepseek(stream) as server:
        started = monotonic()
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url, io_timeout_s=2, timeout_s=0.22))
        elapsed = monotonic() - started

    _check_error(info.value, "timeout")
    assert info.value.usage is not None and info.value.usage.estimated
    assert 0.18 <= elapsed < 0.95
    assert len(server.requests) == 1
    assert sleeps == []


def test_total_timeout_truncates_retry_wait(request_key, sleeps):
    with fake_deepseek(Error(429, headers={"Retry-After": "4"}), _success()) as server:
        with pytest.raises(ProviderError) as info:
            _complete(_config(server.base_url, timeout_s=0.5))

    _check_error(info.value, "timeout")
    assert len(server.requests) == 1
    assert len(sleeps) == 1 and 0 < sleeps[0] < 0.5


def test_redirect_does_not_contact_other_server(request_key, sleeps):
    with fake_deepseek(_success()) as other:
        with fake_deepseek(Redirect(f"{other.base_url}/redirected")) as origin:
            with pytest.raises(ProviderError) as info:
                _complete(_config(origin.base_url))

    _check_error(info.value, "invalid")
    assert len(origin.requests) == 1
    assert other.requests == []
    assert sleeps == []


def _security_script(blank_path, code):
    path = blank_path / "security"
    path.write_text(f"#!{sys.executable}\n" + dedent(code), encoding="utf-8")
    path.chmod(0o755)


def test_key_from_environment(blank_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, FAKE_KEY)
    assert read_key(OrchestratorConfig(api_key_env=KEY_ENV)) == FAKE_KEY


def test_key_from_security_on_path(blank_path, monkeypatch, tmp_path):
    _security_script(blank_path, """\
        import json, os, sys
        from pathlib import Path
        Path(os.environ["M7A_KEYCHAIN_ARGUMENTS"]).write_text(json.dumps(sys.argv[1:]))
        print(os.environ["M7A_KEYCHAIN_RESULT"])
        """)
    log = tmp_path / "keychain-arguments.json"
    monkeypatch.setenv("M7A_KEYCHAIN_ARGUMENTS", str(log))
    monkeypatch.setenv("M7A_KEYCHAIN_RESULT", FAKE_KEY)
    assert read_key(OrchestratorConfig(api_key_env=KEY_ENV)) == FAKE_KEY
    assert json.loads(log.read_text()) == [
        "find-generic-password", "-a", "deepseek", "-s", "sebland-deepseek", "-w",
    ]


def test_key_missing_provides_setup_instructions(blank_path):
    with pytest.raises(ProviderError) as info:
        read_key(OrchestratorConfig(api_key_env=KEY_ENV))

    _check_error(info.value, "config")
    assert KEY_ENV in str(info.value)
    assert "security add-generic-password -a deepseek -s sebland-deepseek -w" in str(info.value)


def test_keychain_timeout_is_config_even_if_process_printed_key(blank_path, monkeypatch):
    _security_script(blank_path, """\
        import os, time
        print(os.environ["M7A_KEYCHAIN_RESULT"], flush=True)
        time.sleep(5)
        """)
    monkeypatch.setenv("M7A_KEYCHAIN_RESULT", FAKE_KEY)
    monkeypatch.setattr(deepseek, "_KEYCHAIN_TIMEOUT_S", 0.15)
    with pytest.raises(ProviderError) as info:
        read_key(OrchestratorConfig(api_key_env=KEY_ENV))

    _check_error(info.value, "config")


def test_key_with_header_line_break_is_config(blank_path, monkeypatch):
    monkeypatch.setenv(KEY_ENV, f"{FAKE_KEY}\r\nInjected: yes")
    with pytest.raises(ProviderError) as info:
        read_key(OrchestratorConfig(api_key_env=KEY_ENV))

    _check_error(info.value, "config")
