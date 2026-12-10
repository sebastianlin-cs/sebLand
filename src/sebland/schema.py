"""第 5.6 节规定的结构化输出。"""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    options: list[str] | None
    default: str | None


@dataclass(frozen=True)
class StageResult:
    status: Literal["done", "needs_input", "blocked"]
    summary: str
    document: str
    questions: list[Question]


class BadOutputError(ValueError):
    pass


STAGE_RESULT_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "summary", "document", "questions"],
    "properties": {
        "status": {"type": "string", "enum": ["done", "needs_input", "blocked"]},
        "summary": {"type": "string"},
        "document": {"type": "string"},
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "question", "options", "default"],
                "properties": {
                    "id": {"type": "string"},
                    "question": {"type": "string"},
                    "options": {"type": ["array", "null"], "items": {"type": "string"}},
                    "default": {"type": ["string", "null"]},
                },
            },
        },
    },
}


def _object(value: object, keys: set[str], label: str) -> dict:
    if not isinstance(value, dict) or value.keys() != keys:
        raise BadOutputError(f"{label} 必须且只能包含 {'、'.join(sorted(keys))}")
    return value


def _string(value: object, label: str) -> str:
    if not isinstance(value, str):
        raise BadOutputError(f"{label} 必须是字符串")
    return value


def _question(value: object, index: int) -> Question:
    label = f"questions[{index}]"
    data = _object(value, {"id", "question", "options", "default"}, label)
    options, default = data["options"], data["default"]
    if options is not None and (
        not isinstance(options, list) or not all(isinstance(option, str) for option in options)
    ):
        raise BadOutputError(f"{label}.options 必须是字符串列表或 null")
    if default is not None:
        _string(default, f"{label}.default")
    return Question(
        _string(data["id"], f"{label}.id"),
        _string(data["question"], f"{label}.question"),
        None if options is None else list(options),
        default,
    )


def validate_stage_result(value: object) -> StageResult:
    data = _object(value, {"status", "summary", "document", "questions"}, "StageResult")
    status = data["status"]
    if status not in ("done", "needs_input", "blocked"):
        raise BadOutputError("status 必须是 done、needs_input 或 blocked")
    questions = data["questions"]
    if not isinstance(questions, list) or (status == "needs_input" and not questions):
        raise BadOutputError("questions 必须是列表，needs_input 时不能为空")
    return StageResult(
        status,
        _string(data["summary"], "summary"),
        _string(data["document"], "document"),
        [_question(question, index) for index, question in enumerate(questions)],
    )
