from datetime import date, datetime
from pathlib import Path

import pytest

from sebland.config import Config, load_config
from sebland.ids import allocate_id, list_task_ids, resolve_id
from sebland.paths import get_paths
from sebland.taskfile import parse_task, read_task, render_task, validate_repo, validation_errors


def test_paths_use_env_without_creating_directories(sebland_home, monkeypatch, tmp_path):
    paths = get_paths()
    assert paths.home == sebland_home
    assert paths.tasks == sebland_home / "tasks"
    assert paths.config == sebland_home / "config.toml"
    assert paths.worktrees == sebland_home / "worktrees"
    assert not sebland_home.exists()
    monkeypatch.delenv("SEBLAND_HOME")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert get_paths().home == tmp_path / ".sebland"


def test_config_defaults_and_partial_override(sebland_home):
    assert load_config() == Config()
    sebland_home.mkdir()
    sebland_home.joinpath("config.toml").write_text(
        '[codex]\nbin = "/tmp/fake-codex"\nextra_args = ["--test"]\n'
        '[claude]\nmax_budget_usd = 1.5\n[flow]\ndesign_gate = "always"\nauto_commit = false\n',
        encoding="utf-8",
    )
    config = load_config()
    assert config.codex.bin == "/tmp/fake-codex"
    assert config.codex.timeout_s == 3600
    assert config.codex.extra_args == ["--test"]
    assert config.claude.timeout_s == 1800 and config.claude.max_budget_usd == 1.5
    assert config.verify.timeout_s == 600
    assert config.flow.design_gate == "always" and not config.flow.auto_commit


def test_config_unknown_keys_warn(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("unknown = 1\n[codex]\nunknown = true\n", encoding="utf-8")
    with pytest.warns(UserWarning) as warnings:
        assert load_config(path) == Config()
    assert len(warnings) == 2
    assert "codex.unknown" in str(warnings[1].message)


@pytest.mark.parametrize("content", [
    "[codex", '[flow]\ndesign_gate = "sometimes"', '[flow]\nauto_commit = "true"',
    "[claude]\ntimeout_s = 0", '[codex]\nextra_args = [1]', "[codex]\ntimeout_s = true",
    "codex = 3", '[codex]\nbin = ""', "[claude]\nmax_budget_usd = -1",
])
def test_bad_config_is_actionable(tmp_path, content):
    path = tmp_path / "config.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="配置"):
        load_config(path)


def test_ids_are_local_date_sequential_and_list_only_task_dirs(tmp_path):
    tasks = tmp_path / "tasks"
    day = date(2026, 12, 9)
    assert list_task_ids(tasks) == []
    assert allocate_id(tasks, today=day) == "261209-01"
    assert allocate_id(tasks, today=day) == "261209-02"
    assert allocate_id(tasks, today=date(2026, 12, 10)) == "261210-01"
    (tasks / "not-a-task").mkdir()
    (tasks / "261210-02").touch()
    assert list_task_ids(tasks) == ["261209-01", "261209-02", "261210-01"]
    assert allocate_id(tmp_path / "today").startswith(datetime.now().strftime("%y%m%d"))


def test_two_digit_id_exhaustion_is_explicit(tmp_path):
    for _ in range(99):
        allocate_id(tmp_path, today=date(2026, 12, 9))
    with pytest.raises(ValueError, match="已用尽"):
        allocate_id(tmp_path, today=date(2026, 12, 9))


def test_full_id_and_unique_leading_prefix(tmp_path):
    for task_id in ("261209-01", "261209-02", "261210-01"):
        (tmp_path / task_id).mkdir()
    assert resolve_id(tmp_path, "261209-01") == "261209-01"
    assert resolve_id(tmp_path, "261210") == "261210-01"
    for query in ("261209", "missing", "", "../261209-01"):
        with pytest.raises(LookupError):
            resolve_id(tmp_path, query)


def test_suffix_aliases_and_ambiguity_across_both_match_types(tmp_path):
    for task_id in ("261209-01", "261210-02"):
        (tmp_path / task_id).mkdir()
    assert resolve_id(tmp_path, "09-01") == "261209-01"
    assert resolve_id(tmp_path, "10-02") == "261210-02"
    (tmp_path / "271209-01").mkdir()
    with pytest.raises(LookupError, match="歧义"):
        resolve_id(tmp_path, "09-01")
    (tmp_path / "251209-26").mkdir()
    with pytest.raises(LookupError, match="歧义"):
        resolve_id(tmp_path, "26")


def test_task_frontmatter_defaults_and_body_are_preserved(git_repo):
    body = "\n## 目标\n\n实现搜索\n第二行\n\n## 示例\n  原样保留：{}\n"
    text = f"---\nrepo:  '{git_repo}'  \naccept: \"true\"\n---\n{body}"
    task = parse_task(text)
    assert task.title == "实现搜索" and task.base == "main"
    assert task.repo == str(git_repo) and task.accept == "true"
    assert task.body == body
    assert validation_errors(task) == []


def test_render_and_parse_task_with_colons_and_shell_quotes(git_repo):
    accept = 'python -c "print(\'a:b\')"'
    spec = parse_task(render_task(repo=str(git_repo), title="中文: 任务", accept=accept))
    assert spec.title == "中文: 任务" and spec.accept == accept
    assert validation_errors(spec) == []


@pytest.mark.parametrize("value", ['"./checks/run suite.sh"', "'quoted text'", '  command  ', 'a "b" c'])
def test_frontmatter_round_trip_preserves_literal_quotes_and_spaces(git_repo, value):
    spec = parse_task(render_task(repo=str(git_repo), title=value, accept=value))
    assert spec.title == value and spec.accept == value


def test_read_task_preserves_crlf_body(tmp_path):
    path = tmp_path / "task.md"
    body = "\r\n## 目标\r\n保留换行\r\n"
    path.write_bytes(("---\r\naccept: true\r\n---\r\n" + body).encode())
    assert read_task(path).body == body


def test_missing_fields_and_invalid_repos_are_reported(tmp_path):
    errors = validation_errors(parse_task("---\n---\n## 目标\n草稿\n"))
    assert errors == ["task.md 缺少必填字段：repo", "task.md 缺少必填字段：accept"]
    with pytest.raises(ValueError, match="绝对路径"):
        validate_repo("relative")
    with pytest.raises(ValueError, match="不是 Git 仓库"):
        validate_repo(str(tmp_path))


@pytest.mark.parametrize("text", ["no header", "---\nrepo: x", "---\nbroken\n---\n", "---\na: 1\na: 2\n---\n"])
def test_bad_frontmatter_is_rejected(text):
    with pytest.raises(ValueError, match="task.md"):
        parse_task(text)


def test_task_header_rejects_multiline_values(git_repo):
    with pytest.raises(ValueError, match="单行"):
        render_task(repo=str(git_repo), title="hello\nrepo: /elsewhere")
