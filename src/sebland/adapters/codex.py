"""Codex CLI 的 stdout 是事件流，最终结果单独读取。"""

import json
from collections.abc import Callable
from pathlib import Path

from sebland.adapters.base import CLIExitError, build_agent_env, reject_overrides, run_cli
from sebland.config import Config
from sebland.schema import STAGE_RESULT_SCHEMA, BadOutputError, StageResult, validate_stage_result


class CodexAdapter:
    def run(
        self, *, cwd: Path, prompt: str, run_dir: Path, config: Config,
        on_spawn: Callable[[int], None] | None = None,
    ) -> StageResult:
        settings = config.codex
        reject_overrides(settings.extra_args, {
            "-s", "--sandbox", "-C", "--cd", "--add-dir", "--worktree", "--trust",
            "--approve-for-me", "--not-so-yolo", "--dangerously-bypass-approvals-and-sandbox",
            "--yolo", "--full-auto", "--dangerously-bypass-hook-trust",
            "--remote", "-a", "--ask-for-approval", "-c", "--config",
            "--output-schema", "-o", "--output-last-message",
        })
        schema_path, last_path = run_dir / "schema.json", run_dir / "last.json"
        schema_path.write_text(json.dumps(STAGE_RESULT_SCHEMA), encoding="utf-8")
        last_path.unlink(missing_ok=True)
        argv = [
            settings.bin, "exec", "-", "-C", str(cwd), "-s", "workspace-write",
            "--output-schema", str(schema_path), "-o", str(last_path), "--json",
        ]
        if settings.model:
            argv.extend(("--model", settings.model))
        argv.extend(settings.extra_args)
        result = run_cli(
            argv, cwd=cwd, stdin_text=prompt, run_dir=run_dir, timeout_s=settings.timeout_s,
            env=build_agent_env(settings.env_passthrough), on_spawn=on_spawn,
        )
        if result.returncode:
            raise CLIExitError(
                f"Codex CLI 退出码 {result.returncode}，详见 {result.stderr_path}",
                returncode=result.returncode,
            )
        try:
            value = json.loads(last_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise BadOutputError(f"无法读取 Codex last.json：{exc}") from exc
        return validate_stage_result(value)
