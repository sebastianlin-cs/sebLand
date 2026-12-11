"""会话工作目录的改动统计、diff 和显式提交。"""

import hashlib
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory

from sebland.gitops import GitError, _git
from sebland.chat.store import Problem

PATCH_LIMIT = 1024 * 1024


def is_repo(cwd: Path) -> bool:
    result = _git(cwd, "rev-parse", "--is-inside-work-tree", allowed=(0, 128))
    return result.returncode == 0 and result.stdout.rstrip() == b"true"


def branch(cwd: Path) -> str:
    if not is_repo(cwd):
        return ""
    return _git(cwd, "branch", "--show-current").stdout.decode(errors="replace").strip()


def status(cwd: Path) -> dict[str, str]:
    if not cwd.is_dir() or not is_repo(cwd):
        return {}
    result = _git(cwd, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--", ".")
    paths = {}
    root = Path(os.fsdecode(_git(cwd, "rev-parse", "--show-toplevel").stdout.rstrip(b"\n")))
    for entry in result.stdout.split(b"\0"):
        if entry:
            path = (root / os.fsdecode(entry[3:])).relative_to(cwd)
            paths[str(path)] = entry[:2].decode()
    return paths


def _hash(path: Path) -> str | None:
    try:
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            return hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
        if stat.S_ISREG(mode):
            with path.open("rb") as stream:
                return f"{mode}:{hashlib.file_digest(stream, 'sha256').hexdigest()}"
        return str(mode)
    except FileNotFoundError:
        return None


def snapshot(cwd: Path) -> dict[str, tuple[str, str | None]]:
    return {path: (code, _hash(cwd / path)) for path, code in status(cwd).items()}


def _run_head(cwd: Path) -> str | None:
    result = _git(cwd, "rev-parse", "--verify", "--quiet", "HEAD^{commit}", allowed=(0, 1))
    return result.stdout.decode().strip() or None


def run_start(cwd: Path) -> dict | None:
    repo = _git(cwd, "rev-parse", "--is-inside-work-tree", allowed=(0, 128))
    if repo.returncode and b"not a git repository" not in repo.stderr:
        raise GitError(repo.stderr.decode(errors="replace").strip() or "无法检查工作目录是否属于 Git 仓库")
    if repo.stdout.strip() != b"true":
        return None
    ref = _git(cwd, "symbolic-ref", "--quiet", "HEAD", allowed=(0, 1))
    branch = os.fsdecode(ref.stdout.rstrip(b"\n")).removeprefix("refs/heads/")
    return {"branch": branch or None, "head_before": _run_head(cwd)}


def _empty_tree(cwd: Path) -> str:
    return _git(cwd, "hash-object", "-t", "tree", os.devnull).stdout.decode().strip()


def run_end(cwd: Path, start: dict) -> tuple[dict | None, set[str]]:
    before = start["head_before"]
    after = _run_head(cwd)
    if after is None:
        if before is not None:
            raise GitError("运行结束时 HEAD 不再指向提交")
        return None, set()
    changed = set()
    commits = []
    if before != after:
        raw = _git(cwd, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "--no-renames", "-z", "--relative",
                   before or _empty_tree(cwd), after, "--", ".").stdout
        changed = {os.fsdecode(path) for path in raw.split(b"\0") if path}
        if before is not None:
            raw = _git(cwd, "log", "-20", "-z", "--no-show-signature", "--encoding=UTF-8",
                       "--format=%H%x00%s", f"{before}..{after}").stdout
            fields = raw.decode("utf-8", errors="replace").split("\0")
            commits = [{"sha": sha, "subject": subject} for sha, subject in zip(fields[::2], fields[1::2])]
    if before is None:
        return None, changed
    return {**start, "head_after": after, "commits": commits}, changed


def _head_diff(cwd: Path, changes: dict[str, str]) -> tuple[list[dict], tuple[str, ...]]:
    prefix = _git(cwd, "rev-parse", "--show-prefix").stdout.rstrip(b"\n")
    base = "HEAD"
    if _git(cwd, "rev-parse", "--verify", "HEAD", allowed=(0, 128)).returncode:
        base = _empty_tree(cwd)
    args = ("diff", "--no-ext-diff", "--no-textconv")
    raw = _git(cwd, *args, "--numstat", "-z", base, "--", ".").stdout
    entries = iter(raw.split(b"\0"))
    files = []
    for entry in entries:
        if not entry:
            continue
        additions, deletions, raw_path = entry.split(b"\t", 2)
        if raw_path:
            path = os.fsdecode(raw_path.removeprefix(prefix))
            code = changes.get(path, "M").strip()
        else:
            next(entries)  # 旧路径
            path = os.fsdecode(next(entries).removeprefix(prefix))
            code = "R"
        files.append({
            "path": path, "status": code,
            "additions": int(additions) if additions.isdigit() else 0,
            "deletions": int(deletions) if deletions.isdigit() else 0,
        })
    files.extend(
        {"path": path, "status": "??", "additions": 0, "deletions": 0}
        for path, code in changes.items() if code == "??"
    )
    return files, (*args, base, "--", ".")


def diff(workdir: str | None) -> dict:
    result = {"workdir": workdir, "files": [], "patch": "", "truncated": False}
    if workdir is None:
        return result
    cwd = Path(workdir)
    changes = status(cwd)
    if not changes:
        return result
    result["files"], args = _head_diff(cwd, changes)
    with TemporaryDirectory(prefix="sebland-diff-") as tmp:
        output = Path(tmp) / "patch"
        _git(cwd, args[0], f"--output={output}", *args[1:])
        with output.open("rb") as stream:
            patch = stream.read(PATCH_LIMIT + 1)
    result["patch"] = patch[:PATCH_LIMIT].decode(errors="replace")
    if len(result["patch"].encode()) > PATCH_LIMIT:
        result["patch"] = result["patch"].encode()[:PATCH_LIMIT].decode(errors="ignore")
    result["truncated"] = len(patch) > PATCH_LIMIT
    return result


def commit(cwd: Path, message: str, paths: list[str] | None) -> str:
    changes = status(cwd)
    if not changes:
        raise Problem(409, "没有可提交的改动")
    files, _ = _head_diff(cwd, changes)
    if not files:
        raise Problem(409, "没有可提交的改动")
    if paths is not None:
        if not paths:
            raise Problem(409, "没有选中可提交的改动")
        for path in paths:
            candidate = Path(path)
            # A symlink itself can be tracked; only its containing directories
            # must resolve under the checkout.
            if (candidate.is_absolute() or ".." in candidate.parts
                    or (candidate != Path(".") and not (cwd / candidate).parent.resolve().is_relative_to(cwd))):
                raise Problem(422, f"提交路径超出工作目录：{path}")
    try:
        if paths is None:
            root = _git(cwd, "rev-parse", "--show-prefix").stdout.strip() == b""
            if root:
                _git(cwd, "add", "-A")
                if not _git(cwd, "diff", "--cached", "--quiet", "--", allowed=(0, 1)).returncode:
                    raise Problem(409, "没有可提交的改动")
                _git(cwd, "commit", "-m", message)
            else:
                _commit_paths(cwd, message, ["."], files)
        else:
            _commit_paths(cwd, message, paths, files)
    except GitError as exc:
        raise Problem(422, f"Git 提交失败：{exc}") from exc
    return _git(cwd, "rev-parse", "HEAD").stdout.decode().strip()


def _commit_paths(cwd: Path, message: str, paths: list[str], changes: list[dict]) -> None:
    requested = [Path(path) for path in paths]
    if not any(Path(change["path"]).is_relative_to(path) for change in changes for path in requested):
        raise Problem(409, "没有可提交的改动")
    _git(cwd, "--literal-pathspecs", "add", "-N", "--", *paths)
    _git(cwd, "--literal-pathspecs", "commit", "--only", "-m", message, "--", *paths)
