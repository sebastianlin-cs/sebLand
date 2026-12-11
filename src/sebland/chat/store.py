"""持久化项目、会话、运行和字节游标事件。"""

import fcntl
import hashlib
import json
import os
import re
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from sebland import gitops
from sebland.paths import Paths
from sebland.state import now_iso

ACTIVE = {"queued", "running"}


class Problem(Exception):
    """可以直接返回给本地客户端的领域错误。"""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@contextmanager
def locked(path: Path, *, blocking: bool = True) -> Iterator[None]:
    with path.open("a+b") as stream:
        operation = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
        fcntl.flock(stream, operation)
        yield


def write_lock(paths: Paths, cwd: Path) -> Path:
    paths.locks.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(os.fsencode(cwd.resolve())).hexdigest()[:16]
    return paths.locks / f"{key}.lock"


def atomic_write(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict) -> None:
    atomic_write(path, json.dumps(value, ensure_ascii=True, indent=2) + "\n")


def directories(parent: Path, digits: int) -> Iterator[Path]:
    for path in parent.glob("[0-9a-f]*"):
        if re.fullmatch(f"[0-9a-f]{{{digits}}}", path.name) and path.is_dir():
            yield path


def new_directory(parent: Path, digits: int) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        path = parent / secrets.token_hex(digits // 2)
        try:
            path.mkdir()
            return path
        except FileExistsError:
            continue


class Store:
    def __init__(self, paths: Paths):
        self.paths = paths

    def projects(self) -> Iterator[Path]:
        return (path for path in directories(self.paths.projects, 8) if (path / "project.json").is_file())

    def project(self, pid: str) -> Path:
        if re.fullmatch("[0-9a-f]{8}", pid):
            path = self.paths.projects / pid
            if (path / "project.json").is_file():
                return path
        raise Problem(404, "项目不存在")

    def threads(self, project: Path | None = None) -> Iterator[Path]:
        projects = [project] if project is not None else self.projects()
        for parent in projects:
            yield from (path for path in directories(parent / "threads", 8) if (path / "thread.json").is_file())

    def thread(self, tid: str) -> Path:
        if re.fullmatch("[0-9a-f]{8}", tid):
            for project in self.projects():
                path = project / "threads" / tid
                if (path / "thread.json").is_file():
                    return path
        raise Problem(404, "会话不存在")

    def runs(self, thread: Path) -> Iterator[Path]:
        return (path for path in directories(thread / "runs", 12) if (path / "run.json").is_file())

    def run(self, rid: str) -> Path:
        if re.fullmatch("[0-9a-f]{12}", rid):
            for thread in self.threads():
                path = thread / "runs" / rid
                if (path / "run.json").is_file():
                    return path
        raise Problem(404, "运行不存在")

    def create_thread(self, project: Path, title: str, mode: str) -> Path:
        # 会话编号也用于顶层路由和 worktree，因此在所有项目间唯一。
        while True:
            path = new_directory(project / "threads", 8)
            others = (p for p in self.projects() if p != project)
            if not any((p / "threads" / path.name).exists() for p in others):
                break
            path.rmdir()
        now = now_iso()
        write_json(path / "thread.json", {
            "id": path.name, "project": project.name, "title": title, "mode": mode,
            "workdir": None, "branch": None, "status": "idle", "created_at": now,
            "updated_at": now, "agents": {},
        })
        return path

    def create_run(
        self, thread: Path, agent: dict, workdir: str, cursor: str, session: dict, *,
        access: str | None = None, origin: str = "user", prompt: str | None = None,
        fresh: bool = False,
    ) -> tuple[Path, dict]:
        if access is None:
            access = agent["access"]
        if access not in ("read", "write") or (access == "write" and agent["access"] != "write"):
            raise Problem(422, f"运行权限 {access} 无效或高于 @{agent['name']} 的配置 {agent['access']}")
        if origin not in ("user", "orchestrator"):
            raise Problem(422, f"运行来源无效：{origin}")
        while True:
            path = new_directory(thread / "runs", 12)
            if not any((t / "runs" / path.name).exists() for t in self.threads() if t != thread):
                break
            path.rmdir()
        run = {
            "id": path.name, "thread": thread.name, "agent": agent["name"],
            "runtime": agent["runtime"], "access": access, "status": "queued",
            "session": None, "new_session": None, "workdir": workdir, "created_at": now_iso(),
            "started_at": None, "ended_at": None, "error": None,
            "changed_files": [], "denials": [], "usage": None, "origin": origin, "git": None,
        }
        run_input = {"cursor": cursor, "agent": agent, "session": {} if fresh else session}
        if prompt is not None:
            run_input["prompt"] = prompt
        if fresh:
            run_input["fresh"] = True
        write_json(path / "input.json", run_input)
        write_json(path / "run.json", run)
        append(thread, "run.status", run=run, status="queued", origin=origin)
        return path, run

    def prepare_workdir(self, path: Path, thread: dict, project: dict) -> None:
        if thread["workdir"] is not None:
            return
        if thread["mode"] == "project":
            if not Path(project["path"]).is_dir():
                raise Problem(422, "项目目录不存在")
            thread["workdir"] = project["path"]
            return
        checkout = self.paths.thread_worktree(thread["id"])
        repo = Path(project["path"])
        try:
            baseline = thread.get("worktree_base")
            if not baseline:
                baseline = gitops._git(repo, "rev-parse", "--verify", "HEAD^{commit}").stdout.decode().strip()
                thread["worktree_base"] = baseline
                write_json(path / "thread.json", thread)
            info = gitops.ensure_worktree(
                repo=repo, base=baseline, task_id=f"t-{thread['id']}", path=checkout,
                base_sha=baseline if checkout.exists() else None,
            )
        except gitops.GitError as exc:
            raise Problem(422, f"无法建立会话 worktree：{exc}") from exc
        thread.update(workdir=str(info.path), branch=info.branch)


def append(thread: Path, event_type: str, *, run: dict | None = None, **data) -> str:
    event = {
        "ts": now_iso(), "type": event_type, "run": run["id"] if run else None,
        "agent": run["agent"] if run else None, "data": data,
    }
    line = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode()
    with (thread / "events.jsonl").open("ab") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        stream.write(line)
        stream.flush()
        return str(stream.tell())


def event_size(thread: Path) -> int:
    try:
        return (thread / "events.jsonl").stat().st_size
    except FileNotFoundError:
        return 0


def events(thread: Path, after: int = 0) -> Iterator[dict]:
    try:
        stream = (thread / "events.jsonl").open("rb")
    except FileNotFoundError:
        if after:
            raise Problem(422, "事件游标超出历史范围") from None
        return
    # Capture an append boundary without keeping the lock during reads or yields.
    with stream:
        fcntl.flock(stream, fcntl.LOCK_SH)
        end = stream.seek(0, os.SEEK_END)
        fcntl.flock(stream, fcntl.LOCK_UN)
        if after > end:
            raise Problem(422, "事件游标超出历史范围")
        if after:
            stream.seek(after - 1)
            if stream.read(1) != b"\n":
                raise Problem(422, "事件游标不在事件边界")
        stream.seek(after)
        while stream.tell() < end:
            line = stream.readline()
            if not line.endswith(b"\n"):
                break
            event = json.loads(line)
            event["cursor"] = str(stream.tell())
            yield event
