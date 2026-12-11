"""SSE 连接内对会话事件、运行和关联任务的增量观察。"""

from collections.abc import Iterator
from pathlib import Path

from sebland import taskops
from sebland.chat import runner
from sebland.chat.store import ACTIVE, Problem, events
from sebland.ids import TASK_ID
from sebland.lock import TaskLockedError, task_lock
from sebland.orchestrator.loop import view_state
from sebland.paths import Paths
from sebland.state import load_state


class _TaskWatch:
    def __init__(self, directory: Path):
        self.directory = directory
        self.state_file = directory / "state.json"
        self.fingerprint: tuple[int, int, int, int] | None = None
        self.cached: dict | None = None

    def _read_summary(self) -> dict | None:
        try:
            info = self.state_file.stat()
            fingerprint = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
            if fingerprint != self.fingerprint:
                self.cached = taskops.summary(load_state(self.directory), interrupted=False)
                self.fingerprint = fingerprint
        except FileNotFoundError:
            self.fingerprint = self.cached = None
        return self.cached

    def summary(self) -> dict | None:
        summary = self._read_summary()
        if summary is not None and summary["status"] == "running":
            try:
                with task_lock(self.directory):
                    # The runner may have saved its final state before releasing the lock.
                    summary = self._read_summary()
                    if summary is not None and summary["status"] == "running":
                        return {**summary, "interrupted": True}
            except TaskLockedError:
                pass
            except FileNotFoundError:
                return None
        return summary


class ThreadWatch:
    def __init__(self, thread: Path, paths: Paths):
        self.thread = thread
        self.paths = paths
        self.event_file = thread / "events.jsonl"
        self.log: tuple[int, int, int] | None = None
        self.cursor = 0
        self.revision = 0
        self.active_runs: set[str] = set()
        self.observed_finishes: set[str] = set()
        self.tasks: dict[str, _TaskWatch] = {}
        self.orchestrator_thinking = False
        self.orchestrator_text = ""
        self.orchestrator_notices: list[dict] = []

    def _reset(self) -> None:
        self.cursor = 0
        self.revision += 1
        self.active_runs.clear()
        self.observed_finishes.clear()
        self.tasks.clear()
        self.orchestrator_thinking = False
        self.orchestrator_text = ""
        self.orchestrator_notices.clear()

    def _read_events(self) -> Iterator[dict]:
        for event in events(self.thread, self.cursor):
            self.cursor = int(event["cursor"])
            if event["type"] == "run.status":
                if event["data"]["status"] in ACTIVE:
                    self.active_runs.add(event["run"])
                else:
                    self.active_runs.discard(event["run"])
            elif event["type"] == "task.created":
                task = event["data"]["task"]
                if task not in self.tasks and task.isascii() and TASK_ID.fullmatch(task):
                    self.tasks[task] = _TaskWatch(self.paths.task(task))
            yield event

    def new_events(self) -> Iterator[dict]:
        try:
            info = self.event_file.stat()
            current_log = (info.st_dev, info.st_ino, info.st_size)
        except FileNotFoundError:
            current_log = None
        previous_log, self.log = self.log, current_log
        if previous_log is not None and (
            current_log is None or current_log[:2] != previous_log[:2]
            or current_log[2] < max(previous_log[2], self.cursor)
        ):
            self._reset()
            previous_log = None
        # An incomplete final line leaves the observed size ahead of the cursor.
        if current_log is None or current_log == previous_log or current_log[2] <= self.cursor:
            return
        try:
            yield from self._read_events()
        except Problem:
            # The log shrank between stat and opening it at the previous cursor.
            self._reset()
            yield from self._read_events()

    def check_runs(self) -> tuple[bool, list[dict]]:
        running = False
        finished = []
        for run in self.active_runs:
            path = self.thread / "runs" / run
            try:
                state = runner.read_run(path)
            except FileNotFoundError:
                if (path / "run.json").is_file():
                    raise
                continue
            if state["status"] in ACTIVE:
                running = True
            else:
                finished.append(state)
        return running, finished

    def poll_runs(self, *, notify: bool) -> tuple[bool, list[dict]]:
        revision = self.revision
        completed = []
        self.orchestrator_notices.clear()
        for event in self.new_events():
            self._orchestrator_event(event, notify=notify)
            if event["type"] != "run.status" or event["data"]["status"] in ACTIVE:
                continue
            if notify and event["run"] not in self.observed_finishes:
                completed.append({"agent": event["agent"], "status": event["data"]["status"],
                                  "error": event["data"].get("error")})
            self.observed_finishes.discard(event["run"])
        if self.revision != revision:
            completed.clear()
            self.orchestrator_notices.clear()

        running, finished = self.check_runs()
        for run in finished:
            if run["id"] not in self.observed_finishes:
                if notify:
                    completed.append(run)
                # run.json is written before the terminal event, including during repair.
                self.observed_finishes.add(run["id"])
        return running, completed

    def _orchestrator_event(self, event: dict, *, notify: bool) -> None:
        kind, data = event["type"], event["data"]
        if kind == "message.orchestrator":
            self.orchestrator_text = data["text"][:200]
        elif kind == "orchestrator.status":
            status = data["status"]
            if notify and self.orchestrator_thinking and status == "idle":
                self.orchestrator_notices.append({
                    "title": "中控处理完毕",
                    "body": data.get("error") or self.orchestrator_text or "中控处理完毕",
                })
            self.orchestrator_thinking = status == "thinking"
            self.orchestrator_text = ""
        elif notify and kind == "orchestrator.request":
            request = data["request"]
            title = "中控等待确认" if request["kind"] == "confirm" else "中控有问题"
            self.orchestrator_notices.append({
                "title": title, "body": (request.get("instructions") or request["question"])[:200],
            })

    def orchestrator(self) -> dict:
        return view_state(self.thread)

    def task_summaries(self) -> dict[str, dict]:
        return {task: value for task, watch in self.tasks.items() if (value := watch.summary()) is not None}
