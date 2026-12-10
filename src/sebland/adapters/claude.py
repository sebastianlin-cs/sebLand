"""Claude Code 的 stdin 和 JSON 结果封装。"""

import json
from collections.abc import Callable
from pathlib import Path

from sebland.adapters.base import CLIExitError, build_agent_env, reject_overrides, run_cli
from sebland.config import Config
from sebland.schema import STAGE_RESULT_SCHEMA, BadOutputError, StageResult, validate_stage_result


class ClaudeAdapter:
    def run(
        self, *, cwd: Path, prompt: str, run_dir: Path, config: Config,
        on_spawn: Callable[[int], None] | None = None,
    ) -> StageResult:
        settings = config.claude
        reject_overrides(settings.extra_args, {
            "--permission-mode", "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions",
            "--add-dir", "--output-format", "--json-schema", "--input-format",
        })
        argv = [
            settings.bin, "-p", "--permission-mode", "plan", "--output-format", "json",
            "--json-schema", json.dumps(STAGE_RESULT_SCHEMA), "--add-dir", str(run_dir.parent.parent),
        ]
        if settings.model:
            argv.extend(("--model", settings.model))
        if settings.max_budget_usd:
            argv.extend(("--max-budget-usd", str(settings.max_budget_usd)))
        argv.extend(settings.extra_args)
        result = run_cli(
            argv, cwd=cwd, stdin_text=prompt, run_dir=run_dir, timeout_s=settings.timeout_s,
            env=build_agent_env(settings.env_passthrough), on_spawn=on_spawn,
        )
        if result.returncode:
            raise CLIExitError(
                f"Claude CLI 退出码 {result.returncode}，详见 {result.stderr_path}",
                returncode=result.returncode,
            )
        try:
            outer = json.loads(result.stdout_path.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            raise BadOutputError(f"无法解析 Claude stdout.log：{exc}") from exc
        if not isinstance(outer, dict):
            raise BadOutputError("Claude JSON 外层必须是对象")
        is_error, subtype = outer.get("is_error", False), outer.get("subtype", "success")
        if type(is_error) is not bool or not isinstance(subtype, str):
            raise BadOutputError("Claude is_error 或 subtype 类型错误")
        if is_error or subtype.startswith("error"):
            raise CLIExitError(f"Claude 报告调用失败（{subtype}），详见 {result.stdout_path}", returncode=0)
        if subtype != "success":
            raise BadOutputError(f"未知的 Claude subtype：{subtype}")
        value = outer.get("structured_output")
        if value is None:
            fallback = outer.get("result")
            if not isinstance(fallback, str):
                raise BadOutputError("Claude 缺少 structured_output 或字符串 result")
            try:
                value = json.loads(fallback)
            except ValueError as exc:
                raise BadOutputError(f"无法解析 Claude result：{exc}") from exc
        return validate_stage_result(value)
