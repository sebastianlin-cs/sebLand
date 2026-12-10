import json
from dataclasses import asdict
from pathlib import Path

import pytest

from sebland.schema import STAGE_RESULT_SCHEMA, BadOutputError, Question, validate_stage_result


def test_schema_constant_matches_architecture_and_output_round_trips():
    architecture = (Path(__file__).resolve().parents[1] / "docs/architecture.md").read_text()
    example = architecture.split("### 5.6 StageResult", 1)[1].split("```json\n", 1)[1].split("```", 1)[0]
    assert STAGE_RESULT_SCHEMA == json.loads(example)
    payload = {
        "status": "needs_input", "summary": " 等待 ", "document": "原样\r\n",
        "questions": [
            {"id": "Q1", "question": "选哪个？", "options": ["A", "B"], "default": "A"},
            {"id": "Q2", "question": "补充？", "options": None, "default": None},
        ],
    }
    result = validate_stage_result(payload)
    assert isinstance(result.questions[0], Question)
    assert asdict(result) == payload


@pytest.mark.parametrize("payload", [
    None, {"status": "done"},
    {"status": "bad", "summary": "", "document": "", "questions": []},
    {"status": "done", "summary": 1, "document": "", "questions": []},
    {"status": "done", "summary": "", "document": "", "questions": [], "extra": None},
    {"status": "needs_input", "summary": "", "document": "", "questions": []},
    {"status": "done", "summary": "", "document": "", "questions": None},
    {"status": "done", "summary": "", "document": "", "questions": [
        {"id": "Q", "question": "?", "options": [1], "default": None},
    ]},
    {"status": "done", "summary": "", "document": "", "questions": [
        {"id": "Q", "question": "?", "options": [], "default": True},
    ]},
    {"status": "done", "summary": "", "document": "", "questions": [{"id": "Q"}]},
])
def test_invalid_stage_results(payload):
    with pytest.raises(BadOutputError):
        validate_stage_result(payload)
