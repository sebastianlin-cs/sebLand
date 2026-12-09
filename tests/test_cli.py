import json
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from sebland.cli import _show, main
from sebland.lock import task_lock
from sebland.state import load_state, save_state
from sebland.taskfile import read_task


def create_task(capsys, repo, **options):
    args = ["new", "--repo", str(repo), "--accept", "true", "--no-edit"]
    for name, value in options.items():
        args += [f"--{name}", value]
    assert main(args) == 0
    return capsys.readouterr().out.strip()


def terminal_width(line):
    return sum(0 if unicodedata.combining(char) else 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1 for char in line)


def test_new_creates_contract_state_task_and_event(git_repo, sebland_home, capsys):
    task_id = create_task(capsys, git_repo, title="测试")
    directory = sebland_home / "tasks" / task_id
    spec, state = read_task(directory / "task.md"), load_state(directory)
    assert spec.title == state.title == "测试"
    assert spec.repo == state.repo == str(git_repo)
    assert spec.accept == "true" and state.base == "main"
    assert state.status == "created" and state.stage == "design" and state.runs == []
    event = json.loads((directory / "events.jsonl").read_text())
    assert event["type"] == "created" and event["data"]["id"] == task_id
    assert main(["show", task_id, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == task_id
    assert main(["--json", "show", task_id[:-1]]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == task_id
    assert main(["show", task_id[4:], "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == task_id


def test_show_missing_and_ambiguous_prefixes_exit_three(git_repo, capsys):
    first = create_task(capsys, git_repo)
    create_task(capsys, git_repo)
    assert main(["show", first[:6]]) == 3
    assert "歧义" in capsys.readouterr().err
    assert main(["show", "000000-00"]) == 3
    assert "不存在" in capsys.readouterr().err


def test_concurrent_new_processes_publish_unique_complete_tasks(git_repo, sebland_home, tmp_path):
    def run_new(_):
        return subprocess.run(
            [sys.executable, "-m", "sebland", "new", "--repo", str(git_repo),
             "--title", "并发任务", "--accept", "true", "--no-edit"],
            cwd=tmp_path, capture_output=True, text=True, timeout=10,
        )
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(run_new, range(12)))
    assert all(result.returncode == 0 for result in results), [result.stderr for result in results]
    ids = [result.stdout.strip() for result in results]
    assert len(set(ids)) == 12
    for task_id in ids:
        directory = sebland_home / "tasks" / task_id
        state, spec = load_state(directory), read_task(directory / "task.md")
        assert state.id == task_id and state.status == "created"
        assert state.title == spec.title == "并发任务"
        events = [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines()]
        assert len(events) == 1 and events[0]["type"] == "created"


def test_empty_base_uses_taskfile_default(git_repo, sebland_home, capsys):
    task_id = create_task(capsys, git_repo, base="")
    directory = sebland_home / "tasks" / task_id
    assert load_state(directory).base == read_task(directory / "task.md").base == "main"


def test_new_rejects_bad_repository_before_allocating(tmp_path, sebland_home, capsys):
    assert main(["new", "--repo", str(tmp_path), "--no-edit"]) == 4
    assert "不是 Git 仓库" in capsys.readouterr().err
    assert not sebland_home.exists()


def test_new_requires_absolute_repo(capsys):
    assert main(["new", "--repo", ".", "--no-edit"]) == 4
    assert "绝对路径" in capsys.readouterr().err


def test_new_draft_can_omit_accept_and_show_reports_it(git_repo, sebland_home, capsys):
    assert main(["new", "--repo", str(git_repo), "--no-edit"]) == 0
    task_id = capsys.readouterr().out.strip()
    directory = sebland_home / "tasks" / task_id
    assert _show(directory, json_output=False) == 4
    assert "缺少必填字段：accept" in capsys.readouterr().out
    assert _show(directory, json_output=True) == 4
    data = json.loads(capsys.readouterr().out)
    assert data["validation_errors"] == ["task.md 缺少必填字段：accept"]


def test_ls_hides_finished_and_sorts_by_timestamp_instant(git_repo, sebland_home, capsys):
    first = create_task(capsys, git_repo, title="较新")
    second = create_task(capsys, git_repo, title="较旧")
    third = create_task(capsys, git_repo, title="已结束")
    changes = [
        (first, {"updated_at": "2026-12-09T10:00:00-05:00"}),
        (second, {"updated_at": "2026-12-09T15:30:00+01:00"}),
        (third, {"status": "accepted", "stage": "verify"}),
    ]
    for task_id, values in changes:
        directory = sebland_home / "tasks" / task_id
        with task_lock(directory) as lock:
            save_state(directory, replace(load_state(directory), **values), lock)
    assert main(["ls", "--json"]) == 0
    assert [row["id"] for row in json.loads(capsys.readouterr().out)] == [first, second]
    assert main(["--json", "ls", "--all"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 3


def test_empty_listing_does_not_create_home(sebland_home, capsys):
    assert main(["ls"]) == 0
    assert capsys.readouterr().out.strip() == "暂无任务"
    assert main(["ls", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert not sebland_home.exists()


def test_ls_ignores_new_directory_until_state_is_published(sebland_home, capsys):
    (sebland_home / "tasks" / "261209-01").mkdir(parents=True)
    assert main(["ls", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_narrow_output_and_show_details(git_repo, sebland_home, capsys):
    task_id = create_task(capsys, git_repo, title="宽屏标题中文" * 30)
    directory = sebland_home / "tasks" / task_id
    with task_lock(directory) as lock:
        state = replace(
            load_state(directory), status="waiting_user",
            pending_questions=[{"id": "Q1", "question": "问题" * 50, "options": ["A", "B"], "default": "A"}],
            runs=[{"stage": "design", "n": number} for number in range(1, 5)],
        )
        save_state(directory, state, lock)
    assert main(["ls"]) == 0
    listing = capsys.readouterr().out
    assert len(listing.splitlines()) == 1 and "?1" in listing
    assert _show(directory, json_output=False) == 0
    show = capsys.readouterr().out
    assert all(terminal_width(line) <= 60 for line in (listing + show).splitlines())
    assert "任务分支" in show and "验收退出码" in show and "产物路径" in show
    assert _show(directory, json_output=True) == 0
    data = json.loads(capsys.readouterr().out)
    assert [run["n"] for run in data["recent_runs"]] == [2, 3, 4]
    assert data["artifacts"]["task.md"] == str(directory / "task.md")
    assert data["validation_errors"] == []


def test_editor_is_only_called_for_tty_and_can_change_metadata(git_repo, sebland_home, monkeypatch, capsys):
    monkeypatch.setenv("EDITOR", "test-editor --wait")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    original_run = subprocess.run
    calls = []
    def run(command, **kwargs):
        if command[0] != "test-editor":
            return original_run(command, **kwargs)
        calls.append(command)
        path = Path(command[-1])
        path.write_text(path.read_text().replace('title: ""', 'title: "编辑器标题"'), encoding="utf-8")
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(subprocess, "run", run)
    assert main(["new", "--repo", str(git_repo), "--accept", "true"]) == 0
    task_id = capsys.readouterr().out.strip()
    assert calls[0][:-1] == ["test-editor", "--wait"]
    assert load_state(sebland_home / "tasks" / task_id).title == "编辑器标题"
    assert main(["new", "--repo", str(git_repo), "--no-edit"]) == 0
    capsys.readouterr()
    assert len(calls) == 1
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["new", "--repo", str(git_repo)]) == 0
    assert len(calls) == 1


def test_module_and_entrypoint_help_from_outside_project(tmp_path):
    for command in ([sys.executable, "-m", "sebland"], [str(Path(sys.executable).parent / "sebland")]):
        result = subprocess.run([*command, "--help"], cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0 and "new" in result.stdout and "show" in result.stdout
    result = subprocess.run([sys.executable, "-m", "sebland", "not-a-command"], cwd=tmp_path, capture_output=True)
    assert result.returncode == 2


def test_bad_config_exits_four(sebland_home, capsys):
    sebland_home.mkdir()
    (sebland_home / "config.toml").write_text("[broken", encoding="utf-8")
    assert main(["ls"]) == 4
    assert "配置文件格式错误" in capsys.readouterr().err


def test_config_warnings_are_readable_and_keep_stdout_json(sebland_home, capsys):
    sebland_home.mkdir()
    (sebland_home / "config.toml").write_text('unknown = 1\n', encoding="utf-8")
    assert main(["ls", "--json"]) == 0
    result = capsys.readouterr()
    assert json.loads(result.out) == [] and "警告：未知配置项：unknown" in result.err
