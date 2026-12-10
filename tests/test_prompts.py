from pathlib import Path

from sebland.prompts import render_design_prompt, render_implement_prompt


def test_templates_keep_embedded_text_and_requirements():
    task = 'task {x} $$ $repo "\r\n'
    design = "design $accept {'x'}\r\n"
    answers = "answers \"$design\"\r\n"
    rendered = render_design_prompt(task_text=task, repo=Path("/tmp/with space"), answers_text=answers)
    assert task in rendered and answers in rendered and "/tmp/with space" in rendered
    for fragment in ("只阅读", "现状", "改动", "测试", "风险", "needs_input", "questions"):
        assert fragment in rendered
    rendered = render_implement_prompt(task_text=task, design_text=design, accept='test "$X"')
    assert task in rendered and design in rendered and 'test "$X"' in rendered
    for fragment in ("git commit", "push", "切换分支", "needs_input", "实现报告"):
        assert fragment in rendered
    assert "我对之前问题的回答：" not in rendered
    assert answers in render_implement_prompt(task_text=task, design_text=design, accept="true", answers_text=answers)
