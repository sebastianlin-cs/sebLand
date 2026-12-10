"""任务管理和运行命令。"""

import argparse
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
import warnings
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from sebland.answers import append_answer
from sebland.background import BackgroundStartError, runner_marker_is_active, start_background
from sebland.config import Config, load_config
from sebland.events import append_event
from sebland.gitops import GitError, diffstat, remove_worktree, reset_worktree
from sebland.ids import allocate_id, list_task_ids, resolve_id
from sebland.lock import TaskLock, TaskLockedError, task_lock
from sebland.paths import Paths, get_paths
from sebland.runner import run_task, validate_run
from sebland.state import STAGES, State, load_state, now_iso, save_state, transition
from sebland.taskfile import read_task, render_task, validate_repo, validation_errors

STATUS_LABELS = {
    "created": "待开始", "running": "运行中", "waiting_user": "等你", "failed": "失败",
    "review": "待验收", "accepted": "已接受", "rejected": "已拒绝",
}
WIDTH = 60


class _UsageError(ValueError):
    pass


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
    commands.metavar = "{" + ",".join(commands.choices) + "}"
    internal = commands.add_parser("_runner")
    internal.add_argument("id")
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


def _state_for_display(directory: Path) -> tuple[State, bool]:
    state = load_state(directory)
    if state.status == "running":
        idle = _idle_task(directory)
        if idle is not None:
            # 锁可能在初次读取状态后刚刚释放。
            return idle, idle.status == "running"
    return state, False


def _status_label(state: State, interrupted: bool = False) -> str:
    return "中断" if interrupted else STATUS_LABELS[state.status]


def _ls(args: argparse.Namespace, paths: Paths) -> int:
    states = []
    for task_id in list_task_ids(paths.tasks):
        directory = paths.task(task_id)
        # new 在原子 mkdir 后才写 state；尚未发布状态的目录不是可见任务。
        if not (directory / "state.json").exists():
            continue
        state, interrupted = _state_for_display(directory)
        if args.all or state.status not in ("accepted", "rejected"):
            states.append((state, interrupted))
    states.sort(key=lambda item: (datetime.fromisoformat(item[0].updated_at), item[0].id), reverse=True)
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
    try:
        state, interrupted = _state_for_display(directory)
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
            **state.to_dict(), "interrupted": interrupted, "validation_errors": errors, "artifacts": artifacts,
            "recent_runs": recent_runs, **changes,
        })
    else:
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
    with task_lock(directory):
        validate_run(directory, load_state(directory))
    task_id = directory.name
    try:
        ready = start_background(
            [sys.executable, "-m", "sebland", "_runner", task_id],
            log_path=directory / "runner.log", pid_path=directory / "runner.pid",
        )
    except BackgroundStartError as exc:
        _print_line(exc, file=sys.stderr)
        for line in exc.tail.splitlines():
            _print_line(line, file=sys.stderr)
        return exc.exit_code
    if not ready:
        return _report_run(load_state(directory), json_output)
    if json_output:
        _print_json(load_state(directory).to_dict())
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
                    state, interrupted = _state_for_display(directory)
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


def _save_answer(directory: Path, state: State, lock: TaskLock, question: dict, text: str) -> State:
    append_answer(directory, task_id=state.id, stage=state.stage, question=question, answer=text, lock=lock)
    state.pending_questions.remove(question)
    if not state.pending_questions:
        state = transition(state, "running")
    append_event(directory, "answered", {"stage": state.stage, "qid": question["id"]}, lock)
    state.updated_at = now_iso()
    save_state(directory, state, lock)
    return state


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


def _answer(args: argparse.Namespace, directory: Path, state: State, lock: TaskLock) -> State:
    if state.status != "waiting_user" or state.gate or not state.pending_questions:
        raise ValueError(f"当前状态 {state.status} 没有待答问题")
    if (args.qid is None) != (args.text is None):
        raise _UsageError("用法：sebland answer ID [QID TEXT] [--no-run]")
    if args.qid is None and not sys.stdin.isatty():
        raise _UsageError("非终端请使用 sebland answer ID QID TEXT")
    if args.qid is not None:
        question = next((item for item in state.pending_questions if item["id"] == args.qid), None)
        if question is None:
            ids = "、".join(item["id"] for item in state.pending_questions)
            raise _UsageError(f"未知问题编号 {args.qid}。待答问题：{ids}")
        state = _save_answer(directory, state, lock, question, args.text)
    else:
        while state.pending_questions:
            question = state.pending_questions[0]
            state = _save_answer(directory, state, lock, question, _ask_question(question))
    return state


def _approve(directory: Path, state: State, lock: TaskLock) -> State:
    if state.status != "waiting_user" or state.gate != "design_review":
        raise ValueError(f"当前状态 {state.status} 未在等待设计批准")
    state = transition(state, "running", stage="implement")
    append_event(directory, "approved", {"stage": "design"}, lock)
    save_state(directory, state, lock)
    return state


def _retry(args: argparse.Namespace, directory: Path, state: State, lock: TaskLock, paths: Paths) -> State | None:
    stage = args.stage
    if state.status not in ("failed", "review"):
        raise ValueError(f"当前状态 {state.status} 不允许重试。仅 failed 或 review 可用 retry")
    if args.reset and stage == "verify":
        raise _UsageError("--reset 只支持 --from design 或 --from implement")
    if args.reset and not sys.stdin.isatty():
        raise _UsageError("retry --reset 需要在终端中确认")
    state = transition(state, "running", stage=stage)
    if stage == "implement" and not (directory / "design.md").is_file():
        raise ValueError("缺少 design.md，可从 design 重试")
    worktree = Path(state.worktree) if state.worktree else None
    if stage == "verify" and (not worktree or not worktree.is_dir()):
        raise ValueError("从 verify 重试需要现有 worktree，可从 implement 或 design 重试")
    if not args.no_run or args.reset:
        try:
            errors = validation_errors(read_task(directory / "task.md"))
        except FileNotFoundError as exc:
            raise ValueError("缺少任务文件 task.md") from exc
        if errors:
            raise ValueError("；".join(errors))
    if args.reset:
        if not worktree or not worktree.is_dir() or not state.base_sha:
            raise ValueError("--reset 需要现有的任务 worktree 及基线提交")
        if worktree.resolve() != (paths.worktrees / state.id).resolve():
            raise ValueError("记录的 worktree 与当前任务不匹配")
        _print_shell_command(["git", "-C", str(worktree), "reset", "--hard", state.base_sha])
        _print_shell_command(["git", "-C", str(worktree), "clean", "-fd"])
        if input("输入 y 确认重置：").strip() != "y":
            _print_line("已取消重置及重试")
            return None
        reset_worktree(worktree=worktree, base_sha=state.base_sha)
    names = ("design.md", "result.md", "verify.log")
    for name in names[STAGES.index(stage):]:
        artifact = directory / name
        if artifact.exists():
            artifact.replace(artifact.with_suffix(f".prev{artifact.suffix}"))
    state.error, state.pending_questions, state.gate = None, [], None
    state.verify = {"exit_code": None, "duration_s": None}
    event = {"from": stage}
    if args.reset:
        event["reset"] = True
    append_event(directory, "retried", event, lock)
    save_state(directory, state, lock)
    return state


def _decide(args: argparse.Namespace, directory: Path, state: State, lock: TaskLock) -> int:
    status = "accepted" if args.command == "accept" else "rejected"
    state = transition(state, status)
    append_event(directory, status, {}, lock)
    save_state(directory, state, lock)
    _print_line(STATUS_LABELS[status])
    if status == "accepted":
        _print_line("可在目标基础分支上执行：")
        _print_shell_command(["git", "-C", state.repo, "merge", state.branch])
    _print_line(f"可用 sebland clean {state.id} 清理 worktree")
    return 0


def _clean_task(args: argparse.Namespace, directory: Path, state: State, lock: TaskLock, paths: Paths) -> int:
    if state.status not in ("accepted", "rejected"):
        raise ValueError("仅已接受或已拒绝的任务可以 clean")
    if not state.worktree:
        raise ValueError("worktree 已清理")
    worktree = Path(state.worktree)
    if worktree.resolve() != (paths.worktrees / state.id).resolve():
        raise ValueError("记录的 worktree 与当前任务不匹配")
    try:
        remove_worktree(repo=Path(state.repo), path=worktree, force=args.force)
    except GitError as exc:
        hint = "。如确认丢弃未提交改动，可以加 --force" if not args.force else ""
        raise ValueError(f"{exc}{hint}") from exc
    append_event(directory, "cleaned", {"worktree": state.worktree}, lock)
    state.worktree = None
    state.updated_at = now_iso()
    save_state(directory, state, lock)
    _print_line("worktree 已清理")
    return 0


def _idle_task(directory: Path) -> State | None:
    try:
        with task_lock(directory):
            return load_state(directory)
    except TaskLockedError:
        return None


def _stop(directory: Path, *, timeout_s: float = 15.0, poll_s: float = 0.2) -> int:
    idle = _idle_task(directory)
    if idle:
        if idle.status == "running":
            raise ValueError("任务已中断，可用 run 继续")
        raise ValueError(f"任务未在运行（{idle.status}）")

    path = directory / "runner.pid"
    try:
        marker = path.open(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ValueError("任务锁已占用，但没有正在运行的 runner") from exc
    with marker:
        if not runner_marker_is_active(marker, path):
            raise ValueError("runner.pid 已失效")
        entry = json.load(marker)
        pid = entry.get("pid") if isinstance(entry, dict) else None
        if type(pid) is not int or not 1 < pid < 2**31:
            raise ValueError("runner.pid 无效")
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + timeout_s
        while True:
            idle = _idle_task(directory)
            if idle:
                _print_line(f"{idle.id} {STATUS_LABELS[idle.status]}")
                return 0
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if not runner_marker_is_active(marker, path):
                    _print_line("原 runner 已退出，任务锁仍被占用", file=sys.stderr)
                    return 1
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                _print_line("runner 未响应，已强制结束，子进程可能残留", file=sys.stderr)
                return 1
            time.sleep(min(remaining, poll_s))


def _manual(args: argparse.Namespace, paths: Paths) -> int:
    directory = paths.task(resolve_id(paths.tasks, args.id))
    if args.command == "stop":
        return _stop(directory)
    with task_lock(directory) as lock:
        state = load_state(directory)
        if args.command == "clean":
            return _clean_task(args, directory, state, lock, paths)
        if args.command in ("accept", "reject"):
            return _decide(args, directory, state, lock)
        if args.command == "answer":
            state = _answer(args, directory, state, lock)
        elif args.command == "approve":
            state = _approve(directory, state, lock)
        else:
            state = _retry(args, directory, state, lock, paths)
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
        if args.command == "_runner":
            return _run_internal(resolve_id(paths.tasks, args.id), paths, config)
        if args.command == "logs":
            return _logs(paths.task(resolve_id(paths.tasks, args.id)), follow=args.follow)
        if args.command == "show":
            return _show(paths.task(resolve_id(paths.tasks, args.id)), json_output=args.json)
        return _manual(args, paths)
    except (_UsageError, EOFError) as exc:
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
