"""在指定任务 worktree 中操作 Git。"""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal


class GitError(RuntimeError):
    pass


@dataclass(frozen=True)
class WorktreeInfo:
    base_sha: str
    path: Path
    branch: str


@dataclass(frozen=True)
class CommitResult:
    status: Literal["committed", "no_changes", "disabled"]
    commit_sha: str | None
    diffstat: str | None


_GIT_REPO_ENV = {
    "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_NAMESPACE", "GIT_QUARANTINE_PATH",
}


def _git(path: Path, *args: str, allowed: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in _GIT_REPO_ENV}
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(path), *args],
            capture_output=True, check=False, env=env,
        )
    except OSError as exc:
        raise GitError(f"无法启动 Git（{args[0]}）：{exc}") from exc
    if result.returncode not in allowed:
        stderr = result.stderr.decode(errors="replace").strip()
        raise GitError(f"git {args[0]} 退出码 {result.returncode}：{stderr or '无错误输出'}")
    return result


def _worktrees(repo: Path) -> dict[Path, str | None]:
    output = _git(repo, "worktree", "list", "--porcelain", "-z").stdout
    entries = {}
    for entry in output.split(b"\0\0"):
        fields = dict(field.split(b" ", 1) for field in entry.split(b"\0") if b" " in field)
        if b"worktree" in fields:
            branch = fields.get(b"branch")
            entries[Path(os.fsdecode(fields[b"worktree"])).resolve()] = os.fsdecode(branch) if branch else None
    return entries


def ensure_worktree(
    *, repo: Path, base: str, task_id: str, path: Path, base_sha: str | None = None,
) -> WorktreeInfo:
    branch = f"sebland/{task_id}"
    ref = f"refs/heads/{branch}"
    if path.is_symlink() and not path.exists():
        raise GitError(f"worktree 路径是失效的符号链接：{path}")
    if base_sha is not None:
        _require_sha(base_sha)
    path = path.resolve()
    entries = _worktrees(repo)
    if path in entries:
        if entries[path] != ref or not base_sha or not path.is_dir():
            raise GitError(f"worktree 与任务分支或记录的基线不匹配：{path}")
        if _git(path, "merge-base", "--is-ancestor", base_sha, "HEAD", allowed=(0, 1)).returncode:
            raise GitError(f"worktree 未基于记录的提交 {base_sha}：{path}")
        return WorktreeInfo(base_sha, path, branch)

    if path.exists() or ref in entries.values():
        raise GitError(f"worktree 路径或分支已被占用：{path} / {branch}")
    if not _git(repo, "show-ref", "--verify", "--quiet", ref, allowed=(0, 1)).returncode:
        raise GitError(f"任务分支已存在，找不到匹配的 worktree：{branch}")
    if base_sha is not None:
        raise GitError(f"找不到已记录的任务 worktree：{path}")
    resolved = _git(repo, "rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
    base_sha = resolved.stdout.decode().strip()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise GitError(f"无法创建 worktree 的上级目录：{exc}") from exc
    _git(repo, "worktree", "add", "-b", branch, "--", str(path), base_sha)
    return WorktreeInfo(base_sha, path, branch)


def _require_task_worktree(worktree: Path) -> None:
    branch = _git(worktree, "symbolic-ref", "--quiet", "HEAD").stdout.decode().strip()
    checkout = Path(os.fsdecode(_git(worktree, "rev-parse", "--show-toplevel").stdout.rstrip(b"\n")))
    git_dir = _git(worktree, "rev-parse", "--absolute-git-dir").stdout.rstrip(b"\n")
    common_dir = _git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.rstrip(b"\n")
    if not branch.startswith("refs/heads/sebland/") or checkout.resolve() != worktree.resolve() or git_dir == common_dir:
        raise GitError(f"只允许操作任务专属 worktree：{worktree}")


def commit_changes(*, worktree: Path, message: str, enabled: bool) -> CommitResult:
    if not enabled:
        return CommitResult("disabled", None, None)
    _require_task_worktree(worktree)
    _git(worktree, "add", "-A")
    changes = _git(worktree, "diff", "--cached", "--quiet", "--", allowed=(0, 1))
    if changes.returncode == 0:
        return CommitResult("no_changes", None, "")
    _git(worktree, "commit", "-m", message)
    sha = _git(worktree, "rev-parse", "HEAD").stdout.decode().strip()
    stats = _git(worktree, "show", "--format=", "--stat", sha).stdout.decode(errors="replace").strip()
    return CommitResult("committed", sha, stats)


def diffstat(*, worktree: Path, base_sha: str) -> str:
    _require_sha(base_sha)
    stats = _git(worktree, "diff", "--stat", base_sha, "--").stdout.decode(errors="replace").strip()
    untracked = _git(worktree, "ls-files", "--others", "--exclude-standard", "-z").stdout.split(b"\0")
    lines = [stats] if stats else []
    lines.extend(f"未跟踪：{os.fsdecode(path)!r}" for path in untracked if path)
    return "\n".join(lines)


def _require_sha(value: str) -> None:
    if re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", value) is None:
        raise GitError(f"无效的基线提交 SHA：{value}")


def reset_worktree(*, worktree: Path, base_sha: str) -> None:
    _require_task_worktree(worktree)
    _require_sha(base_sha)
    _git(worktree, "reset", "--hard", base_sha)
    _git(worktree, "clean", "-fd")


def remove_worktree(*, repo: Path, path: Path, force: bool = False) -> None:
    args = ["worktree", "remove"]
    if force:
        args.append("--force")
    _git(repo, *args, "--", str(path))
