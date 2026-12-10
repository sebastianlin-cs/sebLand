import subprocess

import pytest

from sebland.gitops import CommitResult, GitError, commit_changes, diffstat, ensure_worktree


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


@pytest.fixture
def repo(git_repo, tmp_path):
    path = git_repo.rename(tmp_path / "repository with spaces")
    git(path, "config", "--local", "user.name", "Git Fixture")
    git(path, "config", "--local", "user.email", "git-fixture@example.invalid")
    git(path, "config", "--local", "commit.gpgsign", "false")
    return path


def test_create_reuse_and_preserve_original_base(repo, tmp_path):
    original = git(repo, "rev-parse", "main")
    path = tmp_path / "worktree with spaces"
    info = ensure_worktree(repo=repo, base="main", task_id="261209-01", path=path)
    assert info.base_sha == original and info.path == path.resolve()
    assert info.branch == git(path, "branch", "--show-current") == "sebland/261209-01"
    assert git(path, "rev-parse", "HEAD") == original
    assert git(repo, "status", "--porcelain") == ""

    (path / "draft.txt").write_text("draft")
    git(repo, "commit", "--allow-empty", "-m", "base moved")
    assert git(repo, "rev-parse", "main") != original
    reused = ensure_worktree(repo=repo, base="main", task_id="261209-01", path=path, base_sha=original)
    assert reused == info and (path / "draft.txt").read_text() == "draft"
    with pytest.raises(GitError, match="基线"):
        ensure_worktree(repo=repo, base="main", task_id="261209-01", path=path)
    with pytest.raises(GitError, match="未基于"):
        ensure_worktree(
            repo=repo, base="main", task_id="261209-01", path=path, base_sha=git(repo, "rev-parse", "main"),
        )


def test_worktree_conflicts_and_invalid_base_leave_existing_files_intact(repo, tmp_path):
    path = tmp_path / "occupied"
    path.mkdir()
    (path / "keep").write_text("existing")
    with pytest.raises(GitError, match="已被占用"):
        ensure_worktree(repo=repo, base="main", task_id="261209-01", path=path)
    assert (path / "keep").read_text() == "existing"

    with pytest.raises(GitError, match="rev-parse.*退出码"):
        ensure_worktree(repo=repo, base="nonexistent", task_id="261209-01", path=tmp_path / "missing-base")
    assert not (tmp_path / "missing-base").exists()

    first = ensure_worktree(repo=repo, base="main", task_id="261209-01", path=tmp_path / "first")
    with pytest.raises(GitError, match="已被占用"):
        ensure_worktree(repo=repo, base="main", task_id="261209-01", path=tmp_path / "second")
    with pytest.raises(GitError, match="不匹配"):
        ensure_worktree(repo=repo, base="main", task_id="261209-02", path=first.path, base_sha=first.base_sha)
    git(repo, "branch", "sebland/261209-03", "main")
    with pytest.raises(GitError, match="任务分支已存在"):
        ensure_worktree(repo=repo, base="main", task_id="261209-03", path=tmp_path / "orphan")


def test_commit_and_diffstat_distinguish_disabled_clean_and_changes(repo, tmp_path, monkeypatch):
    info = ensure_worktree(repo=repo, base="main", task_id="261209-01", path=tmp_path / "tree")
    path = info.path
    monkeypatch.setenv("GIT_DIR", str(repo / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(repo))
    assert commit_changes(worktree=path, message="work", enabled=True) == CommitResult("no_changes", None, "")
    assert diffstat(worktree=path, base_sha=info.base_sha) == ""
    (path / "new with space.txt").write_text("new\n")
    assert commit_changes(worktree=path, message="work", enabled=False) == CommitResult("disabled", None, None)
    assert "new with space.txt" in diffstat(worktree=path, base_sha=info.base_sha)
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_WORK_TREE")
    assert git(path, "status", "--porcelain").startswith("??")
    result = commit_changes(worktree=path, message="work", enabled=True)
    assert result.status == "committed" and result.commit_sha == git(path, "rev-parse", "HEAD")
    assert git(path, "rev-parse", "HEAD^") == git(repo, "rev-parse", "main") == info.base_sha
    assert "new with space.txt" in result.diffstat
    assert "new with space.txt" in diffstat(worktree=path, base_sha=info.base_sha)
    assert git(repo, "status", "--porcelain") == ""

    (path / "new with space.txt").write_text("new\nsecond line\n")
    assert "2 +" in diffstat(worktree=path, base_sha=info.base_sha)
    assert git(path, "status", "--porcelain").startswith("M ")


def test_commit_will_not_stage_original_repository(repo):
    (repo / "keep").write_text("untracked")
    git(repo, "switch", "-c", "sebland/261209-01")
    with pytest.raises(GitError, match="专属 worktree"):
        commit_changes(worktree=repo, message="must not stage", enabled=True)
    assert git(repo, "status", "--porcelain") == "?? keep"
