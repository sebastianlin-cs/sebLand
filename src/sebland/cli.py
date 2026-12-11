"""任务管理和运行命令。"""

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import unicodedata
import warnings
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from sebland import taskops
from sebland.background import BackgroundStartError, runner_marker_is_active
from sebland.config import Config, load_config
from sebland.ids import resolve_id
from sebland.lock import TaskLockedError, task_lock
from sebland.paths import Paths, get_paths
from sebland.runner import run_task
from sebland.state import STAGES, State, load_state, now_iso, save_state
from sebland.taskfile import read_task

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


def _print_shell_command(argv: list[str]) -> None:
    command = shlex.join(argv)
    if sum(map(_char_width, command)) <= WIDTH:
        print(command)
        return
    # 续行出现在引号外。一个长参数可由相邻的 shell 词片段拼成。
    words = []
    for arg in argv:
        parts = []
        fragment = ""
        for char in arg:
            if sum(map(_char_width, shlex.quote(fragment + char))) > WIDTH - 2:
                parts.append(shlex.quote(fragment))
                fragment = ""
            fragment += char
        parts.append(shlex.quote(fragment))
        words.append("\\\n".join(parts))
    print(" \\\n".join(words))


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
    run = commands.add_parser("run", help="在后台运行任务", formatter_class=formatter)
    run.add_argument("id", help="任务编号或唯一缩写")
    run.add_argument("--fg", action="store_true", help="在前台执行")
    logs = commands.add_parser("logs", help="查看当前运行的输出", formatter_class=formatter)
    logs.add_argument("id", help="任务编号或唯一缩写")
    logs.add_argument("-f", dest="follow", action="store_true", help="跟随输出直到 runner 退出")
    manual = {}
    for name, help_text in (
        ("answer", "回答问题"), ("approve", "批准设计"), ("retry", "重试任务"),
        ("stop", "请求停止运行"), ("accept", "接受验收结果"),
        ("reject", "驳回验收结果"), ("clean", "清理任务 worktree"),
    ):
        command = commands.add_parser(name, help=help_text, formatter_class=formatter)
        command.add_argument("id", help="任务编号或唯一缩写")
        manual[name] = command
    manual["answer"].add_argument("qid", nargs="?", help="问题编号")
    manual["answer"].add_argument("text", nargs="?", help="回答内容")
    for name in ("answer", "approve", "retry"):
        manual[name].add_argument("--no-run", action="store_true", help="保存状态，稍后运行")
    manual["retry"].add_argument("--from", dest="stage", choices=STAGES, required=True, help="从哪个阶段重试")
    manual["retry"].add_argument("--reset", action="store_true", help="确认后重置任务 worktree")
    manual["clean"].add_argument("--force", action="store_true", help="删除含未提交改动的任务 worktree")
    for command in (new, listing, show, run, *manual.values()):
        command.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="输出 JSON")
    serve = commands.add_parser("serve", help="启动本地服务", formatter_class=formatter)
    serve.add_argument("--ui", type=Path, help="静态界面目录")
    serve.add_argument("--port", type=int, default=0, help="监听端口（默认随机）")
    commands.metavar = "{" + ",".join(commands.choices) + "}"
    internal = commands.add_parser("_runner")
    internal.add_argument("id")
    chat = commands.add_parser("_chat")
    chat.add_argument("id")
    orchestrate = commands.add_parser("_orchestrate")
    orchestrate.add_argument("id")
    return parser


def _new(args: argparse.Namespace, paths: Paths) -> int:
    state = taskops.create(paths, repo=args.repo, title=args.title, base=args.base, accept=args.accept)
    task_id = state.id
    directory = paths.task(task_id)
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


def _status_label(state: State, interrupted: bool = False) -> str:
    return "中断" if interrupted else STATUS_LABELS[state.status]


def _ls(args: argparse.Namespace, paths: Paths) -> int:
    states = taskops.list_states(paths, include_closed=args.all)
    if args.json:
        _print_json([{**state.to_dict(), "interrupted": interrupted} for state, interrupted in states])
    elif not states:
        _print_line("暂无任务")
    else:
        for state, interrupted in states:
            timestamp = datetime.fromisoformat(state.updated_at).astimezone().strftime("%m-%d %H:%M")
            count = f"?{len(state.pending_questions)}" if state.pending_questions else "-"
            _print_line(_truncate(
                f"{state.id} {_status_label(state, interrupted)} {state.stage} {count} {timestamp} {state.title}"
            ))
    return 0


def _show(directory: Path, *, json_output: bool) -> int:
    detail = taskops.detail(directory)
    errors = detail["validation_errors"]
    if json_output:
        _print_json(detail)
    else:
        state = State(**{name: detail[name] for name in State.__dataclass_fields__})
        interrupted = detail["interrupted"]
        artifacts = detail["artifacts"]
        recent_runs = detail["recent_runs"]
        changes = {name: detail[name] for name in ("diffstat", "diffstat_error") if name in detail}
        worktree_label = state.worktree or (
            "worktree 已清理" if state.base_sha and state.status in ("accepted", "rejected") else "尚未创建"
        )
        for label, value in (
            ("编号", state.id), ("标题", state.title), ("仓库", state.repo), ("基础分支", state.base),
            ("任务分支", state.branch), ("worktree", worktree_label),
            ("状态", _status_label(state, interrupted)), ("阶段", state.stage), ("更新时间", state.updated_at),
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


def _launch_task(directory: Path, json_output: bool) -> int:
    task_id = directory.name
    try:
        state, ready = taskops.start(directory)
    except BackgroundStartError as exc:
        _print_line(exc, file=sys.stderr)
        for line in exc.tail.splitlines():
            _print_line(line, file=sys.stderr)
        return exc.exit_code
    if not ready:
        return _report_run(state, json_output)
    if json_output:
        _print_json(state.to_dict())
    else:
        _print_line(f"{task_id} 已在后台运行")
        _print_line(f"可用 sebland logs {task_id} -f 查看输出")
    return 0


def _run(args: argparse.Namespace, paths: Paths, config: Config) -> int:
    task_id = resolve_id(paths.tasks, args.id)
    if not args.fg:
        return _launch_task(paths.task(task_id), args.json)
    return _report_run(run_task(task_id, paths, config), args.json)


def _run_internal(task_id: str, paths: Paths, config: Config) -> int:
    deadline = time.monotonic() + 1.0
    while True:
        try:
            state = run_task(task_id, paths, config)
        except TaskLockedError:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(remaining, 0.05))
        else:
            # 如果父进程错过了短暂的就绪标记，从最终状态报告运行结果。
            _report_run(state, False)
            return 0


def _stream_run_log(directory: Path, run: dict, *, latest: bool, offset: int = 0) -> int:
    stage = run["stage"]
    archived = directory / "runs" / f"{stage}-{run['n']}"
    path = archived / ("verify.log" if stage == "verify" else "stdout.log")
    try:
        if stage == "verify" and latest and (run["ended_at"] is None or not path.is_file()):
            path = directory / "verify.log"
            # 重新开始 verify 后，旧文件可能在新命令打开日志之前仍可见。
            if path.stat().st_mtime < datetime.fromisoformat(run["started_at"]).timestamp():
                return offset
        with path.open("rb") as log:
            log.seek(offset)
            shutil.copyfileobj(log, sys.stdout.buffer)
            sys.stdout.buffer.flush()
            return log.tell()
    except FileNotFoundError:
        return offset


def _logs(directory: Path, *, follow: bool) -> int:
    if not follow:
        runs = load_state(directory).runs
        if runs:
            _stream_run_log(directory, runs[-1], latest=True)
        return 0

    pid_path = directory / "runner.pid"
    try:
        marker = pid_path.open(encoding="utf-8")
    except FileNotFoundError:
        marker = nullcontext()
    try:
        with marker as current:
            index, offset = None, 0
            while True:
                active = current is not None and runner_marker_is_active(current, pid_path)
                state = load_state(directory)
                if index is None:
                    index = max(0, len(state.runs) - 1)
                while index < len(state.runs):
                    latest = index == len(state.runs) - 1
                    offset = _stream_run_log(directory, state.runs[index], latest=latest, offset=offset)
                    if latest:
                        break
                    index, offset = index + 1, 0
                if not active:
                    state, interrupted = taskops.state_for_display(directory)
                    if offset:
                        print()
                    _print_line(f"{state.id} {_status_label(state, interrupted)}")
                    return 0
                time.sleep(0.05)
    except KeyboardInterrupt:
        return 0


def _report_run(state: State, json_output: bool) -> int:
    if json_output:
        _print_json(state.to_dict())
    else:
        _print_line(f"{state.id} {STATUS_LABELS[state.status]}")
        if state.error:
            _print_line(state.error["message"], file=sys.stderr)
        if state.verify["exit_code"] is not None:
            _print_line(f"验收退出码：{state.verify['exit_code']}")
    if state.status == "failed":
        return getattr(state, "_foreground_exit_code", 130) if state.error["kind"] == "stopped" else 1
    return 0


def _ask_question(question: dict) -> str:
    _print_line(f"{question['id']} {question['question']}")
    options = question.get("options") or []
    for index, option in enumerate(options, 1):
        _print_line(f"{index}. {option}")
    default = question.get("default")
    if default is not None:
        _print_line(f"默认：{default}")
    while True:
        response = input("回答：")
        choice = response.strip()
        if not choice:
            if default is not None:
                return default
            _print_line("请填写回答")
        elif choice.isascii() and choice.isdecimal() and options:
            # 超长数字和超出范围的编号不属于选项。
            if len(choice) <= len(str(len(options))) and 1 <= int(choice) <= len(options):
                return options[int(choice) - 1]
            _print_line("请选择有效编号，或输入回答文字")
        else:
            return response


def _stop(directory: Path, *, timeout_s: float = 15.0, poll_s: float = 0.2) -> int:
    try:
        state = taskops.stop(directory, timeout_s=timeout_s, poll_s=poll_s)
    except taskops.StopError as exc:
        _print_line(exc, file=sys.stderr)
        return 1
    _print_line(f"{state.id} {STATUS_LABELS[state.status]}")
    return 0


def _confirm_reset(worktree: Path, base_sha: str) -> bool:
    _print_shell_command(["git", "-C", str(worktree), "reset", "--hard", base_sha])
    _print_shell_command(["git", "-C", str(worktree), "clean", "-fd"])
    if input("输入 y 确认重置：").strip() == "y":
        return True
    _print_line("已取消重置及重试")
    return False


def _manual(args: argparse.Namespace, paths: Paths) -> int:
    directory = paths.task(resolve_id(paths.tasks, args.id))
    if args.command == "stop":
        return _stop(directory)
    with task_lock(directory) as lock:
        state = load_state(directory)
        if args.command == "clean":
            taskops.clean(directory, state, lock, paths, force=args.force)
            _print_line("worktree 已清理")
            return 0
        if args.command in ("accept", "reject"):
            status = "accepted" if args.command == "accept" else "rejected"
            state = taskops.decide(directory, state, lock, status=status)
            _print_line(STATUS_LABELS[status])
            if status == "accepted":
                _print_line("可在目标基础分支上执行：")
                _print_shell_command(["git", "-C", state.repo, "merge", state.branch])
            _print_line(f"可用 sebland clean {state.id} 清理 worktree")
            return 0
        if args.command == "answer":
            state = taskops.answer(
                directory, state, lock, qid=args.qid, text=args.text,
                ask=_ask_question if sys.stdin.isatty() else None,
            )
        elif args.command == "approve":
            state = taskops.approve(directory, state, lock)
        else:
            state = taskops.retry(
                directory, state, lock, paths, stage=args.stage, reset=args.reset,
                no_run=args.no_run, reset_available=sys.stdin.isatty(), confirm_reset=_confirm_reset,
            )
        if state is None:
            return 0
    if state.status == "running":
        if not args.no_run:
            return _launch_task(directory, args.json)
        if not args.json:
            _print_line(f"已保存，可用 sebland run {state.id} 继续")
            return 0
    return _report_run(state, args.json)


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        paths = get_paths()
        if args.command == "serve":
            from sebland.serve import serve
            return serve(paths, ui=args.ui, port=args.port)
        if args.command == "_orchestrate":
            from sebland.orchestrator.loop import run_orchestrator
            run_orchestrator(args.id, paths)
            return 0
        with warnings.catch_warnings(record=True) as notices:
            warnings.simplefilter("always")
            config = load_config()
        for notice in notices:
            _print_line(f"警告：{notice.message}", file=sys.stderr)
        if args.command == "_chat":
            from sebland.chat.runner import run_chat
            run_chat(args.id, paths, config)
            return 0
        if args.command == "new":
            return _new(args, paths)
        if args.command == "ls":
            return _ls(args, paths)
        if args.command == "run":
            return _run(args, paths, config)
        if args.command == "_runner":
            return _run_internal(resolve_id(paths.tasks, args.id), paths, config)
        if args.command == "logs":
            return _logs(paths.task(resolve_id(paths.tasks, args.id)), follow=args.follow)
        if args.command == "show":
            return _show(paths.task(resolve_id(paths.tasks, args.id)), json_output=args.json)
        return _manual(args, paths)
    except (taskops.ActionInvalid, EOFError) as exc:
        _print_line(str(exc) or "输入已结束", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        _print_line("用户中断了前台操作", file=sys.stderr)
        return 130
    except LookupError as exc:
        _print_line(str(exc), file=sys.stderr)
        return 3
    except ValueError as exc:
        _print_line(str(exc), file=sys.stderr)
        return 4
    except (OSError, RuntimeError) as exc:
        _print_line(f"发生错误：{exc}", file=sys.stderr)
        return 1
