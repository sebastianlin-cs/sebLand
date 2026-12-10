import pytest

from sebland.config import load_config


def test_agent_env_passthrough_is_empty_by_default_and_set_per_agent(tmp_path):
    path = tmp_path / "config.toml"
    cfg = load_config(path)
    assert cfg.claude.env_passthrough == cfg.codex.env_passthrough == []
    path.write_text('[claude]\nenv_passthrough = ["HTTPS_PROXY"]\n[codex]\nenv_passthrough = ["EXTRA"]\n')
    cfg = load_config(path)
    assert cfg.claude.env_passthrough == ["HTTPS_PROXY"]
    assert cfg.codex.env_passthrough == ["EXTRA"]


@pytest.mark.parametrize("section", ["claude", "codex"])
@pytest.mark.parametrize("value", ['"HTTPS_PROXY"', '["EXTRA", 1]'])
def test_agent_env_passthrough_rejects_non_string_lists(tmp_path, section, value):
    path = tmp_path / "config.toml"
    path.write_text(f"[{section}]\nenv_passthrough = {value}\n")
    with pytest.raises(ValueError, match=rf"{section}\.env_passthrough"):
        load_config(path)
