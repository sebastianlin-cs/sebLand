"""以单次模板替换保留任务与阶段产物的原文。"""

from pathlib import Path
from string import Template

_DESIGN = Template("""你是 sebLand 的设计阶段 agent。只阅读、不修改任何文件。

任务说明（task.md）：
$task
$answers_section
请阅读仓库 $repo，产出一份能直接交给另一个 agent 实现的方案，写在 document 字段（Markdown）：
1. 现状：相关入口、文件和现有行为
2. 改动：要改哪些文件、函数，各自改成什么样
3. 测试：新增或修改哪些测试用例，各自的预期
4. 风险与不做的事
需求有歧义、或者存在会影响方案的选择时，不要自己猜：status 设为 needs_input，
把问题写进 questions（尽量给出 options 和 default）。
""")

_IMPLEMENT = Template("""你是 sebLand 的实现阶段 agent，工作目录是专为本任务建立的 git worktree。

任务说明：
$task
设计方案（必须遵循）：
$design
$answers_section
要求：
- 只修改当前工作目录内的文件；不要执行 git commit、push 或切换分支。
- 按方案补充或修改测试，并在本地运行。
- 方案无法执行，或需要偏离方案时，status 设为 needs_input 并说明原因，不要自行改变方案。
- document 字段写实现报告（Markdown）：改动的文件、运行过的命令及其结果、遗留问题。
验收命令（sebland 稍后会独立执行）：$accept
""")


def _answers_section(answers_text: str) -> str:
    return "我对之前问题的回答：\n" + answers_text if answers_text else ""


def render_design_prompt(*, task_text: str, repo: Path, answers_text: str = "") -> str:
    return _DESIGN.substitute(task=task_text, repo=repo, answers_section=_answers_section(answers_text))


def render_implement_prompt(
    *, task_text: str, design_text: str, accept: str, answers_text: str = ""
) -> str:
    return _IMPLEMENT.substitute(
        task=task_text, design=design_text, accept=accept, answers_section=_answers_section(answers_text),
    )
