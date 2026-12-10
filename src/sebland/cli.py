"""任务管理和前台运行命令。"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import unicodedata
import warnings
from datetime import datetime
from pathlib import Path

from sebland.config import Config, load_config
from sebland.events import append_event
from sebland.gitops import GitError, diffstat
from sebland.ids import allocate_id, list_task_ids, resolve_id
from sebland.lock import task_lock
from sebland.paths import Paths, get_paths
from sebland.runner import run_task
from sebland.state import State, load_state, now_iso, save_state
from sebland.taskfile import read_task, render_task, validate_repo, validation_errors

STATUS_LABELS = {
    "created": "待开始", "running": "运行中", "waiting_user": "等你", "failed": "失败",
    "review": "待验收", "accepted": "已接受", "rejected": "已拒绝",
}
WIDTH = 60


def _char_width(char: str) -> int:
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def _clean(text: object) -> str:
    return "".join(" " if unicodedata.category(char).startswith("C") else char for char in str(text))


def _truncate(text: str) -> str:
    text = _clean(text)
    if sum(map(_char_width, text)) <= WIDTH:
        return text
    result, width = "", 0
    for char in text:
        if width + _char_width(char) > WIDTH - 1:
            break
        result += char
        width += _char_width(char)
    return result + "…"


def _print_line(text: object, *, file=None) -> None:
    """按终端显示宽度折行，长路径也不会超出窄屏。"""
    line, width = "", 0
    for char in _clean(text):
        char_width = _char_width(char)
        if width + char_width > WIDTH:
            print(line, file=file)
            line, width = "", 0
        line += char
        width += char_width
    print(line, file=file)


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))


def _parser() -> argparse.ArgumentParser:
    def formatter(prog):
        return argparse.HelpFormatter(prog, width=WIDTH, max_help_position=22)
    parser = argparse.ArgumentParser(prog="sebland", description="本地 agent 协作工具", formatter_class=formatter)
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    commands = parser.add_subparsers(dest="command", required=True, title="命令")
    new = commands.add_parser("new", help="新建任务", formatter_class=formatter)
    new.add_argument("--repo", required=True, help="Git 仓库绝对路径")
    new.add_argument("--title", default="", help="任务标题")
    new.add_argument("--accept", default="", help="验收命令")
    new.add_argument("--base", default="main", help="基础分支（默认 main）")
    new.add_argument("--no-edit", action="store_true", help="不打开编辑器")
    listing = commands.add_parser("ls", help="列出任务", formatter_class=formatter)
    listing.add_argument("--all", action="store_true", help="包括已结束任务")
    show = commands.add_parser("show", help="查看任务", formatter_class=formatter)
    show.add_argument("id", help="任务编号或唯一缩写")
    run = commands.add_parser("run", help="在前台运行任务", formatter_class=formatter)
    run.add_argument("id", help="任务编号或唯一缩写")
    run.add_argument("--fg", action="store_true", help="在前台执行")
    for command in (new, listing, show, run):
        command.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="输出 JSON")
    return parser


def _new(args: argparse.Namespace, paths: Paths) -> int:
    repo = validate_repo(args.repo)
    base = args.base or "main"
    text = render_task(repo=repo, title=args.title, accept=args.accept, base=base)
    task_id = allocate_id(paths.tasks)
    directory = paths.task(task_id)
    state = State.new(task_id, title=args.title, repo=repo, base=base)
    with task_lock(directory) as lock:
        (directory / "task.md").write_text(text, encoding="utf-8")
        save_state(directory, state, lock)
        append_event(directory, "created", {"id": task_id}, lock)
    editor = os.environ.get("EDITOR", "").strip()
    if not args.no_edit and editor and sys.stdin.isatty() and sys.stdout.isatty():
        result = subprocess.run(shlex.split(editor) + [str(directory / "task.md")], check=False)
        if result.returncode:
            raise ValueError(f"编辑器退出码 {result.returncode}；草稿已保留：{task_id}")
        try:
            spec = read_task(directory / "task.md")
        except ValueError as exc:
            _print_line(f"草稿已保留：{exc}", file=sys.stderr)
        else:
            with task_lock(directory) as lock:
                state.title, state.repo, state.base = spec.title, spec.repo, spec.base
                state.updated_at = now_iso()
                save_state(directory, state, lock)
    if args.json:
        _print_json({"id": task_id})
    else:
        print(task_id)
    return 0


def _ls(args: argparse.Namespace, paths: Paths) -> int:
    states = []
    for task_id in list_task_ids(paths.tasks):
        directory = paths.task(task_id)
        # new 在原子 mkdir 后才写 state；尚未发布状态的目录不是可见任务。
        if not (directory / "state.json").exists():
            continue
        state = load_state(directory)
        if args.all or state.status not in ("accepted", "rejected"):
            states.append(state)
    states.sort(key=lambda state: (datetime.fromisoformat(state.updated_at), state.id), reverse=True)
    if args.json:
        _print_json([state.to_dict() for state in states])
    elif not states:
        _print_line("暂无任务")
    else:
        for state in states:
            timestamp = datetime.fromisoformat(state.updated_at).astimezone().strftime("%m-%d %H:%M")
            count = f"?{len(state.pending_questions)}" if state.pending_questions else "-"
            _print_line(_truncate(
                f"{state.id} {STATUS_LABELS[state.status]} {state.stage} {count} {timestamp} {state.title}"
            ))
    return 0


def _show(directory: Path, *, json_output: bool) -> int:
    try:
        state = load_state(directory)
        try:
            errors = validation_errors(read_task(directory / "task.md"))
        except ValueError as exc:
            errors = [str(exc)]
    except FileNotFoundError as exc:
        raise ValueError(f"任务文件不存在：{exc.filename}") from exc
    artifacts = {name: str(directory / name) for name in (
        "task.md", "design.md", "answers.md", "result.md", "verify.log", "runner.log",
    )}
    recent_runs = state.runs[-3:]
    changes = {}
    if state.worktree and state.base_sha:
        try:
            changes["diffstat"] = diffstat(worktree=Path(state.worktree), base_sha=state.base_sha)
        except GitError as exc:
            changes["diffstat_error"] = str(exc)
    if json_output:
        _print_json({
            **state.to_dict(), "validation_errors": errors, "artifacts": artifacts,
            "recent_runs": recent_runs, **changes,
        })
    else:
        for label, value in (
            ("编号", state.id), ("标题", state.title), ("仓库", state.repo), ("基础分支", state.base),
            ("任务分支", state.branch), ("worktree", state.worktree or "尚未创建"),
            ("状态", STATUS_LABELS[state.status]), ("阶段", state.stage), ("更新时间", state.updated_at),
        ):
            _print_line(f"{label}：{value}")
        _print_line(f"错误：{json.dumps(state.error, ensure_ascii=False) if state.error else '无'}")
        _print_line("待答问题：")
        if not state.pending_questions:
            _print_line("无")
        for question in state.pending_questions:
            _print_line(f"{question.get('id', '')} {question.get('question', '')}")
            if question.get("options"):
                _print_line(f"选项：{' / '.join(question['options'])}")
            if question.get("default") is not None:
                _print_line(f"默认：{question['default']}")
        _print_line(f"验收退出码：{state.verify['exit_code'] if state.verify['exit_code'] is not None else '尚未验收'}")
        _print_line(f"验收耗时：{state.verify['duration_s'] if state.verify['duration_s'] is not None else '—'}")
        if "diffstat" in changes:
            _print_line("代码改动：")
            for line in changes["diffstat"].splitlines() or ["无代码改动"]:
                _print_line(line)
        elif "diffstat_error" in changes:
            _print_line(f"代码差异暂不可用：{changes['diffstat_error']}")
        _print_line("产物路径：")
        for path in artifacts.values():
            _print_line(path)
        _print_line("最近三次运行：")
        if not recent_runs:
            _print_line("无")
        for run in recent_runs:
            _print_line(json.dumps(run, ensure_ascii=False))
        for error in errors:
            _print_line(f"校验失败：{error}")
    return 4 if errors else 0


def _run(args: argparse.Namespace, paths: Paths, config: Config) -> int:
    state = run_task(resolve_id(paths.tasks, args.id), paths, config)
    if args.json:
        _print_json(state.to_dict())
    else:
        _print_line(f"{state.id} {STATUS_LABELS[state.status]}")
        if state.error:
            _print_line(state.error["message"], file=sys.stderr)
        if state.verify["exit_code"] is not None:
            _print_line(f"验收退出码：{state.verify['exit_code']}")
    if state.status == "failed":
        return 130 if state.error["kind"] == "stopped" else 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "run" and not args.fg:
        _print_line("后台运行将在 M3 提供，请加 --fg", file=sys.stderr)
        return 2
    try:
        with warnings.catch_warnings(record=True) as notices:
            warnings.simplefilter("always")
            config = load_config()
        for notice in notices:
            _print_line(f"警告：{notice.message}", file=sys.stderr)
        paths = get_paths()
        if args.command == "new":
            return _new(args, paths)
        if args.command == "ls":
            return _ls(args, paths)
        if args.command == "run":
            return _run(args, paths, config)
        return _show(paths.task(resolve_id(paths.tasks, args.id)), json_output=args.json)
    except LookupError as exc:
        _print_line(str(exc), file=sys.stderr)
        return 3
    except ValueError as exc:
        _print_line(str(exc), file=sys.stderr)
        return 4
    except (OSError, RuntimeError) as exc:
        _print_line(f"发生错误：{exc}", file=sys.stderr)
        return 1
