import json
import subprocess

import pytest


def invoke(fake, agent, prompt="测试提示词", *, cwd, extra=None, timeout=5):
    binary = getattr(fake.config, agent).bin
    args = [binary]
    if agent == "claude":
        args += ["-p", prompt, "--output-format", "json"]
    args += extra or []
    result = subprocess.run(args, input=prompt, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if not result.returncode:
        payload = json.loads(result.stdout)
        return result, payload["structured_output"] if agent == "claude" else payload
    return result, None


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_config_bin_invokes_fake_done_and_logs_inputs(fake_cli, tmp_path, agent):
    fake = fake_cli("done")
    output = tmp_path / "last.json"
    extra = ["-o", str(output)] if agent == "codex" else []
    result, payload = invoke(fake, agent, cwd=tmp_path, extra=extra)
    assert result.returncode == 0
    assert set(payload) == {"status", "summary", "document", "questions"}
    assert payload["status"] == "done" and payload["questions"] == []
    record = json.loads(fake.log.read_text().strip())
    assert record["agent"] == agent and record["prompt"] == "测试提示词"
    assert record["argv"] == (["-p", "测试提示词", "--output-format", "json"] if agent == "claude" else extra)
    if agent == "codex":
        assert (tmp_path / "fake_codex_change.txt").is_file()
        assert json.loads(output.read_text()) == payload
    else:
        assert not (tmp_path / "fake_codex_change.txt").exists()


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_fake_ask_has_two_structured_questions(fake_cli, tmp_path, agent):
    fake = fake_cli("ask")
    _, payload = invoke(fake, agent, cwd=tmp_path)
    assert payload["status"] == "needs_input"
    assert len(payload["questions"]) == 2
    for question in payload["questions"]:
        assert set(question) == {"id", "question", "options", "default"}
    assert not (tmp_path / "fake_codex_change.txt").exists()


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_fake_ask_once_uses_answers_in_full_prompt(fake_cli, tmp_path, agent):
    fake = fake_cli("ask_once")
    assert invoke(fake, agent, cwd=tmp_path)[1]["status"] == "needs_input"
    prompt = "原任务\n我对之前问题的回答：\nQ1: A\nQ2: 已补充\n"
    assert invoke(fake, agent, prompt, cwd=tmp_path)[1]["status"] == "done"
    assert len(fake.log.read_text().splitlines()) == 2


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_fake_fail(fake_cli, tmp_path, agent):
    result, _ = invoke(fake_cli("fail"), agent, cwd=tmp_path)
    assert result.returncode == 1 and "failure" in result.stderr


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_fake_timeout_can_be_terminated(fake_cli, tmp_path, agent):
    fake = fake_cli("timeout")
    with pytest.raises(subprocess.TimeoutExpired):
        invoke(fake, agent, cwd=tmp_path, timeout=1)
    assert fake.log.is_file()


@pytest.mark.parametrize("agent", ["claude", "codex"])
def test_fake_bad_json_does_not_meet_stage_contract(fake_cli, tmp_path, agent):
    _, payload = invoke(fake_cli("bad_json"), agent, cwd=tmp_path)
    assert payload == {"status": "invalid"}
    assert not (tmp_path / "fake_codex_change.txt").exists()
