import json
import sys
from dataclasses import replace
from textwrap import dedent

import pytest

from sebland.adapters.base import AGENT_ENV_ALLOWLIST, CLIExitError, CLITimeoutError, build_agent_env, run_cli
from sebland.adapters.claude import ClaudeAdapter
from sebland.adapters.codex import CodexAdapter
from sebland.schema import STAGE_RESULT_SCHEMA, BadOutputError


@pytest.fixture(params=[("claude", ClaudeAdapter()), ("codex", CodexAdapter())])
def adapter(request, tmp_path):
    name, instance = request.param
    cwd = tmp_path / "target with space"
    cwd.mkdir()
    run_dir = tmp_path / "tasks" / "261209-01" / "runs" / "stage-1"
    run_dir.mkdir(parents=True)
    return name, instance, cwd, run_dir


def test_cli_argv_stdin_schema_and_log_capture(fake_cli, adapter):
    name, instance, cwd, run_dir = adapter
    fake = fake_cli()
    config = replace(
        fake.config,
        claude=replace(fake.config.claude, model="design-model", max_budget_usd=0.5, extra_args=["--max-turns", "3"]),
        codex=replace(fake.config.codex, model="implement-model", extra_args=["--color", "never"]),
    )
    prompt = 'ask $X and use {"x": 3}\r\n原文'
    assert instance.run(cwd=cwd, prompt=prompt, run_dir=run_dir, config=config).status == "done"
    record = json.loads(fake.log.read_text())
    assert record["prompt"] == prompt and record["cwd"] == str(cwd.resolve())
    argv = record["argv"]
    if name == "claude":
        assert argv == [
            "-p", "--permission-mode", "plan", "--output-format", "json", "--json-schema", json.dumps(STAGE_RESULT_SCHEMA),
            "--add-dir", str(run_dir.parent.parent), "--model", "design-model", "--max-budget-usd", "0.5", "--max-turns", "3",
        ]
        assert json.loads((run_dir / "stdout.log").read_text())["subtype"] == "success"
    else:
        assert argv == [
            "exec", "-", "-C", str(cwd), "-s", "workspace-write", "--output-schema", str(run_dir / "schema.json"),
            "-o", str(run_dir / "last.json"), "--json", "--model", "implement-model", "--color", "never",
        ]
        assert json.loads((run_dir / "schema.json").read_text()) == STAGE_RESULT_SCHEMA
        assert len((run_dir / "stdout.log").read_text().splitlines()) > 1
    assert (run_dir / "stderr.log").is_file()


@pytest.mark.parametrize(("scenario", "status"), [("ask", "needs_input"), ("blocked", "blocked")])
def test_parses_agent_status(fake_cli, adapter, scenario, status):
    _, instance, cwd, run_dir = adapter
    fake = fake_cli(scenario)
    result = instance.run(cwd=cwd, prompt="", run_dir=run_dir, config=fake.config)
    assert result.status == status
    assert len(result.questions) == (2 if scenario == "ask" else 0)


@pytest.mark.parametrize("scenario", ["malformed", "bad_json", "missing_output"])
def test_rejects_bad_output_and_keeps_logs(fake_cli, adapter, scenario):
    _, instance, cwd, run_dir = adapter
    fake = fake_cli(scenario)
    with pytest.raises(BadOutputError):
        instance.run(cwd=cwd, prompt="", run_dir=run_dir, config=fake.config)
    assert (run_dir / "stdout.log").stat().st_size > 0


def test_nonzero_exit_precedes_json_parsing(fake_cli, adapter):
    _, instance, cwd, run_dir = adapter
    fake = fake_cli("fail")
    with pytest.raises(CLIExitError) as error:
        instance.run(cwd=cwd, prompt="", run_dir=run_dir, config=fake.config)
    assert error.value.returncode == 1
    assert "fake CLI failure" in (run_dir / "stderr.log").read_text()


def test_agent_timeout_preserves_logs(fake_cli, adapter):
    name, instance, cwd, run_dir = adapter
    fake = fake_cli("timeout")
    config = replace(fake.config, **{name: replace(getattr(fake.config, name), timeout_s=1)})
    with pytest.raises(CLITimeoutError):
        instance.run(cwd=cwd, prompt="", run_dir=run_dir, config=config)
    assert fake.log.is_file()
    assert (run_dir / "stdout.log").is_file() and (run_dir / "stderr.log").is_file()


@pytest.mark.parametrize(("scenario", "error_type"), [
    ("result_only", None), ("logical_error", CLIExitError), ("bad_envelope", BadOutputError),
])
def test_claude_envelope_fallback_and_error(fake_cli, tmp_path, scenario, error_type):
    fake = fake_cli(scenario)
    run_dir = tmp_path / "runs" / "design-1"
    run_dir.mkdir(parents=True)
    kwargs = dict(cwd=tmp_path, prompt="probe", run_dir=run_dir, config=fake.config)
    if error_type is None:
        assert ClaudeAdapter().run(**kwargs).status == "done"
    else:
        with pytest.raises(error_type) as error:
            ClaudeAdapter().run(**kwargs)
        if error_type is CLIExitError:
            assert error.value.returncode == 0


def test_launch_failure_leaves_run_logs(tmp_path):
    with pytest.raises(CLIExitError) as error:
        run_cli([str(tmp_path / "missing")], cwd=tmp_path, stdin_text="", run_dir=tmp_path, timeout_s=1, env={})
    assert error.value.returncode is None
    assert (tmp_path / "stdout.log").is_file() and (tmp_path / "stderr.log").is_file()


def test_agent_env_selects_allowlisted_prefixes_and_explicit_names():
    expected = dict.fromkeys((
        "HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "SHELL", "LANG", "TERM", "CODEX_HOME",
        "CLAUDE_CONFIG_DIR",
    ), "default")
    assert set(AGENT_ENV_ALLOWLIST) == set(expected)
    expected.update(LC_MESSAGES="C", SEBLAND_FAKE_LOG="test-log", EXTRA_SETTING="custom")
    source = dict(expected, CLAUDECODE="caller", ANTHROPIC_BASE_URL="local-proxy", CODEX_THREAD_ID="parent", LC_OTHER="")
    assert build_agent_env(["EXTRA_SETTING", "ABSENT"], source=source) == dict(expected, LC_OTHER="")
    assert build_agent_env([], source={}) == {}


def test_run_cli_uses_only_the_supplied_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SEBLAND_FAKE_INHERITED", "caller")
    result = run_cli(
        ["/usr/bin/env"], cwd=tmp_path, stdin_text="", run_dir=tmp_path, timeout_s=2,
        env={"EXPLICIT_ENV": "value"},
    )
    env = dict(line.split("=", 1) for line in result.stdout_path.read_text().splitlines() if "=" in line)
    assert result.returncode == 0
    assert env == {"EXPLICIT_ENV": "value"}


def test_adapter_env_filters_outer_session_and_adds_configured_names(fake_cli, adapter, monkeypatch):
    name, instance, cwd, run_dir = adapter
    fake = fake_cli()
    excluded = ("CLAUDECODE", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_CHILD_SESSION", "CODEX_THREAD_ID")
    for key in excluded:
        monkeypatch.setenv(key, "outer")
    expected = {"CODEX_HOME": "codex-config", "CLAUDE_CONFIG_DIR": "claude-config",
                "LC_MESSAGES": "C", "SEBLAND_TEST_PASSTHROUGH": "chosen"}
    for key, value in expected.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("SEBLAND_FAKE_ENV_KEYS", " ".join((*excluded, *expected)))
    settings = replace(getattr(fake.config, name), env_passthrough=["SEBLAND_TEST_PASSTHROUGH"])
    config = replace(fake.config, **{name: settings})
    assert instance.run(cwd=cwd, prompt="probe", run_dir=run_dir, config=config).status == "done"
    assert json.loads(fake.log.read_text())["env"] == expected


def test_run_cli_cleans_up_descendants_before_reraising_interrupt(tmp_path, interruptible_tree):
    driver = dedent("""\
        import sys
        from pathlib import Path
        from sebland.adapters.base import run_cli

        try:
            run_cli([sys.executable, *sys.argv[1:]], cwd=Path.cwd(), stdin_text="",
                    run_dir=Path.cwd(), timeout_s=20, env={})
        except KeyboardInterrupt:
            print("KeyboardInterrupt")
            sys.exit(130)
        """)
    result = interruptible_tree.interrupt(
        [sys.executable, "-c", driver, str(interruptible_tree.script), str(interruptible_tree.ready)],
        cwd=tmp_path,
    )
    assert result.returncode == 130 and result.stdout.strip() == "KeyboardInterrupt", result.stderr
    assert (tmp_path / "stdout.log").is_file() and (tmp_path / "stderr.log").is_file()
