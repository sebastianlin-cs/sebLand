"""task.md 的单行 frontmatter；正文保留原文。"""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TaskSpec:
    title: str
    repo: str
    base: str
    accept: str
    body: str


def validate_repo(repo: str) -> str:
    path = Path(repo)
    if not repo or not path.is_absolute():
        raise ValueError("repo 必须是绝对路径")
    result = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
        capture_output=True, text=True, check=False,
    )
    if result.returncode or result.stdout.strip() != "true":
        raise ValueError(f"repo 不是 Git 仓库：{repo}")
    return str(path.resolve())


def _goal_title(body: str) -> str:
    in_goal = False
    for line in body.splitlines():
        if re.fullmatch(r"##\s+目标\s*", line):
            in_goal = True
        elif in_goal:
            if line.startswith("#"):
                break
            if line.strip():
                return line.strip()
    return ""


def parse_task(text: str) -> TaskSpec:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("task.md 缺少 frontmatter 起始 ---")
    metadata: dict[str, str] = {}
    end = None
    for index, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            end = index
            break
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not separator or not key:
            raise ValueError("task.md frontmatter 只支持单行 key: value")
        if key in metadata:
            raise ValueError(f"task.md 字段重复：{key}")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        metadata[key] = value
    if end is None:
        raise ValueError("task.md 缺少 frontmatter 结束 ---")
    body = "".join(lines[end + 1:])
    return TaskSpec(
        title=metadata.get("title") or _goal_title(body),
        repo=metadata.get("repo", ""),
        base=metadata.get("base") or "main",
        accept=metadata.get("accept", ""),
        body=body,
    )


def read_task(path: Path) -> TaskSpec:
    with path.open(encoding="utf-8", newline="") as stream:
        return parse_task(stream.read())


def validation_errors(spec: TaskSpec) -> list[str]:
    errors = []
    if not spec.repo.strip():
        errors.append("task.md 缺少必填字段：repo")
    else:
        try:
            validate_repo(spec.repo)
        except ValueError as exc:
            errors.append(str(exc))
    if not spec.accept.strip():
        errors.append("task.md 缺少必填字段：accept")
    return errors


def render_task(*, repo: str, title: str = "", base: str = "main", accept: str = "") -> str:
    values = {"title": title, "repo": repo, "base": base, "accept": accept}
    if any("\n" in value or "\r" in value for value in values.values()):
        raise ValueError("task.md frontmatter 的值必须是单行文本")
    header = "\n".join(f'{key}: "{value}"' for key, value in values.items())
    return f"---\n{header}\n---\n## 目标\n{title}\n\n## 现在的行为 / 期望的行为\n\n## 验收示例\n"
