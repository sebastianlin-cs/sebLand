# sebLand 技术方案

版本 0.2 · 2026-12-09 · 状态：待实现

本文是 sebLand 代码实现的**唯一依据**，以仓库中的这份为准。需求、功能清单和迭代计划在 Obsidian 的 `Project/sebLand/` 中（见 `AGENTS.md`）。

给实现 agent 的说明：

- 开始前先读仓库根目录的 `AGENTS.md`，再读分配给你的任务卡（`docs/tasks/`）。
- 一次只做一张任务卡的范围。
- 第 5–9 节的数据格式、状态和命令是**接口契约**。需要改动时，先在任务卡的「待确认」中提出并等用户决定；获准后，在同一个分支里同时修改本文和代码。
- 标有 **〔实测〕** 的地方，是外部 CLI 的行为需要在本机实际运行确认。结论写进任务卡的交接记录；如果影响到设计，按上一条提出。

## 1. 目标与范围

sebland 是一个在 Mac 上运行的命令行工具。它把一次需求拆成三个阶段：**design**（Claude Code 出方案）→ **implement**（Codex CLI 改代码）→ **verify**（sebland 自己执行验收命令）。阶段之间只通过任务目录里的文件交接，状态可以随时从终端或手机 SSH 查看。

**不做**：图形界面、常驻服务、自动合并到主分支、多用户、Windows/Linux 支持、第三方 Python 依赖（测试用的 pytest 除外）。

## 2. 已定决策

| 项 | 决定 | 状态 |
| --- | --- | --- |
| 语言与工具 | Python ≥ 3.12，用 uv 管理；运行时只用标准库；测试用 pytest | 已确认 |
| 形态 | 单个命令 `sebland`，状态全存文件，无常驻服务 | 已确认 |
| 交接介质 | 任务目录中的文件 | 已确认 |
| 验收 | sebland 自己执行 `accept` 命令，不采信 agent 报告 | 已确认 |
| 隔离 | 实现阶段一律在任务专属的 worktree 和分支里进行 | 已确认 |
| 设计闸门 | 设计无问题时自动进入实现（`design_gate = "auto"`），可配置为 `"always"` | 默认值，待确认 |
| 自动提交 | 实现完成后，在任务分支上自动提交一次 | 默认值，待确认 |
| 合并 | 永远不自动合并，由我手动合并 | 已确认 |

本机环境（2026-12-09 核实）：Claude Code 2.1.341，Codex CLI 0.174.0-alpha，uv 0.12.23（含 Python 3.11–3.13），git；**没有 tmux 和 Homebrew**，不得依赖它们。

## 3. 总体结构

```mermaid
flowchart LR
  U[我：终端 / 手机 SSH] -->|new / run / answer / show| CLI[sebland CLI]
  CLI --> S[(~/.sebland/tasks/ID)]
  CLI -->|后台启动| R[runner 进程]
  R --> S
  R -->|design| C[claude -p]
  R -->|implement| X[codex exec]
  R -->|verify| V[sh -c accept]
  X --> W[(worktree<br>分支 sebland/ID)]
  V --> W
```

- **CLI 进程**：短命令，只读状态或做一次性修改，立即返回。
- **runner 进程**：每个任务最多一个，从当前阶段一直跑到需要人介入（`waiting_user`、`failed`、`review`）为止，然后退出。
- 多个任务并行 = 多个 runner 进程，各自持有自己任务目录的锁，各用各的 worktree。不需要调度器。

## 4. 仓库布局

```text
sebLand/
  pyproject.toml          # [project.scripts] sebland = "sebland.cli:main"
  .python-version         # 3.12
  src/sebland/
    __init__.py
    __main__.py           # python -m sebland
    cli.py                # argparse、命令分发、输出格式化
    paths.py              # SEBLAND_HOME 与各种路径
    config.py             # 读 config.toml（tomllib），带默认值
    ids.py                # 任务编号分配
    taskfile.py           # task.md 模板与解析
    state.py              # State 数据类、原子读写、状态转移校验
    events.py             # events.jsonl 追加
    lock.py               # 任务锁（fcntl.flock）
    schema.py             # StageResult 的 JSON Schema 与最小校验
    prompts.py            # 各阶段提示词模板
    adapters/
      base.py             # Adapter 协议、StageResult、run_cli()
      claude.py
      codex.py
    gitops.py             # worktree、提交、diffstat
    verify.py             # 执行验收命令
    runner.py             # 阶段循环
    background.py         # 后台启动、pid、stop
  tests/
    conftest.py           # 临时 SEBLAND_HOME、临时 git 仓库、假 CLI 注入
    fakes/fake_claude.py
    fakes/fake_codex.py
    test_*.py
```

模块依赖只能单向：`cli → runner → adapters/gitops/verify → state/taskfile/events/lock → paths/config`。`state.py` 不得依赖 adapters。

## 5. 数据与文件

### 5.1 根目录

`SEBLAND_HOME` 环境变量优先，默认 `~/.sebland`。

```text
$SEBLAND_HOME/
  config.toml
  tasks/<ID>/
    task.md         # 需求（我写；sebland 只读）
    state.json      # 唯一状态来源
    events.jsonl    # 追加式事件日志
    design.md       # design 阶段产物
    answers.md      # 我的回答（追加）
    result.md       # implement 阶段产物
    verify.log      # 验收输出
    runner.log      # runner 进程的 stdout/stderr
    runner.pid
    .lock
    runs/<stage>-<n>/
      prompt.md     # 实际发给 CLI 的提示词
      stdout.log
      stderr.log
      output.json   # 解析后的 StageResult
  worktrees/<ID>/   # git worktree
```

### 5.2 任务编号

格式 `YYMMDD-NN`（本地日期 + 当日两位序号，例如 `261209-01`）。分配方法：从 01 起尝试 `os.mkdir(tasks/<ID>)`，遇到 `FileExistsError` 就加一，用目录创建的原子性避免并发冲突。所有接收任务编号的命令都接受完整编号或唯一缩写：既支持从开头截取的前缀（如 `261209`），也支持从结尾截取的尾部缩写（如 `09-01`）。两种匹配的结果合并后必须唯一；无匹配或有歧义时退出码为 3。

### 5.3 task.md

```markdown
---
title: 按状态筛选任务
repo: /Users/xinjielin/Developer/some-repo
base: main
accept: uv run pytest tests/test_filter.py
---
## 目标
……
## 现在的行为 / 期望的行为
……
## 验收示例
……
```

- frontmatter 只支持单行的 `key: value`，不引入 YAML 库。值去掉首尾空白；可选地去掉一层成对引号。
- 必填：`repo`（绝对路径，且必须是 git 仓库）和 `accept`。`base` 默认 `main`，`title` 默认取「目标」下的第一行。
- 正文原样交给 agent，sebland 不解析。
- `run` 之前校验；不合格时报出具体缺哪一项，退出码 4。

### 5.4 state.json

```json
{
  "schema": 1,
  "id": "261209-01",
  "title": "按状态筛选任务",
  "repo": "/Users/xinjielin/Developer/some-repo",
  "base": "main",
  "base_sha": null,
  "branch": "sebland/261209-01",
  "worktree": null,
  "stage": "design",
  "status": "created",
  "gate": null,
  "pending_questions": [],
  "error": null,
  "verify": {"exit_code": null, "duration_s": null},
  "runs": [
    {"stage": "design", "n": 1, "started_at": "2026-12-09T14:00:00+08:00",
     "ended_at": null, "exit_code": null, "outcome": null}
  ],
  "created_at": "2026-12-09T13:58:00+08:00",
  "updated_at": "2026-12-09T14:00:00+08:00"
}
```

- 时间一律用带时区的 ISO 8601。
- 写入方式：先写 `state.json.tmp`，`fsync` 后再 `os.replace`。读者不加锁。
- 只有持锁的进程能写（见第 8 节）。
- `error`：`{"stage": "implement", "kind": "exit|timeout|bad_output|stopped|git", "message": "…", "run": "implement-2"}`。

### 5.5 events.jsonl

每行一个 JSON：`{"ts": …, "type": …, "data": {…}}`。类型有：`created`、`run_started`、`stage_started`、`stage_finished`、`question_asked`、`answered`、`approved`、`failed`、`retried`、`stopped`、`committed`、`verified`、`accepted`、`rejected`、`cleaned`。只追加，不修改；仅用于排查问题和以后的统计（例如人工介入次数）。

### 5.6 StageResult（agent 的结构化输出）

两个阶段共用一份 schema。为了兼容 Codex 的严格模式，所有字段都列为必填、禁止额外字段，可选值用 `null` 表示。

```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["status", "summary", "document", "questions"],
  "properties": {
    "status":   {"type": "string", "enum": ["done", "needs_input", "blocked"]},
    "summary":  {"type": "string"},
    "document": {"type": "string"},
    "questions": {
      "type": "array",
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": ["id", "question", "options", "default"],
        "properties": {
          "id":       {"type": "string"},
          "question": {"type": "string"},
          "options":  {"type": ["array", "null"], "items": {"type": "string"}},
          "default":  {"type": ["string", "null"]}
        }
      }
    }
  }
}
```

- `document`：design 阶段是 `design.md` 的全文，implement 阶段是 `result.md` 的全文。由 sebland 落盘，agent 不需要自己写这些文件。
- `status = needs_input` 时 `questions` 必须非空；`blocked` 表示 agent 无法继续（例如仓库跑不起来），按失败处理，并把 `summary` 写进 `error.message`。
- `schema.py` 手写最小校验（必填键、类型、枚举），不引入 jsonschema。

## 6. 状态机

`stage ∈ {design, implement, verify}`，`status ∈ {created, running, waiting_user, failed, review, accepted, rejected}`。

```mermaid
stateDiagram-v2
  [*] --> created
  created --> running: run
  running --> running: 阶段完成，进入下一阶段
  running --> waiting_user: 有问题 / 设计闸门
  waiting_user --> running: answer / approve
  running --> failed: 退出码≠0 / 超时 / 输出不合格 / stop
  failed --> running: retry --from STAGE
  running --> review: verify 结束（无论通过与否）
  review --> accepted: accept
  review --> rejected: reject
  review --> running: retry --from STAGE
  accepted --> [*]
  rejected --> [*]
```

| 当前 | 触发 | 结果 |
| --- | --- | --- |
| created | `run` | running / design |
| running / design | 输出 `done` | gate=auto：running / implement；gate=always：waiting_user，`gate="design_review"` |
| running / design 或 implement | 输出 `needs_input` | waiting_user，写入 `pending_questions` |
| waiting_user | `answer` 答完全部问题 | running / 同一阶段，重新运行 |
| waiting_user（`gate=design_review`） | `approve` | running / implement |
| running / implement | 输出 `done` | 自动提交 → running / verify |
| running / verify | 验收命令结束 | review，记录 `verify.exit_code` |
| 任意 running | 失败或 stop | failed，记录 `error` |
| failed 或 review | `retry --from S` | running / S；S 之后阶段的旧产物改名为 `*.prev.md` |
| review | `accept` / `reject` | accepted / rejected |

非法转移一律退出码 4，并提示当前状态允许哪些操作。

## 7. 阶段执行

### 7.1 runner 主循环（伪代码）

```python
def run_task(task_id):
    with task_lock(task_id):             # 拿不到锁 → 退出码 4「任务正在运行」
        st = load_state(task_id)
        while st.status == "running":
            result = STAGES[st.stage].execute(st)   # 内部记录 runs/<stage>-<n>
            st = transition(st, result)             # 第 6 节的表
            save_state(st)
```

每个阶段的 execute：建 `runs/<stage>-<n>/`，生成 prompt 并保存为 `prompt.md`，调用 CLI（带超时），保存 stdout/stderr，解析出 StageResult 存为 `output.json`，然后把 `document` 写成 `design.md` 或 `result.md`。

### 7.2 design（Claude）

- 工作目录：`task.repo`（设计阶段读你的原仓库，不建 worktree）。
- 命令：

```sh
claude -p "$(cat runs/design-N/prompt.md)" \
  --permission-mode plan \
  --output-format json \
  --json-schema "$(cat stage_result.schema.json)" \
  --add-dir "$SEBLAND_HOME/tasks/<ID>"
```

- 〔实测〕`--output-format json` 返回的外层 JSON 中，结构化结果放在哪个字段（预期是 `structured_output`，否则在 `result` 里是字符串）。适配器两种都要兼容，并把实测结论写进交接记录。
- 〔实测〕`plan` 模式在 `-p` 下能否正常读取仓库并直接结束输出。如果它停下来等待批准，就改用 `--permission-mode dontAsk` 加上 `--allowedTools "Read Grep Glob"`。
- 可选配置：`model`、`max_budget_usd`（对应 `--max-budget-usd`）。

### 7.3 implement（Codex）

1. 第一次进入 implement 时建 worktree：

```sh
git -C <repo> rev-parse <base>                 # 记入 base_sha
git -C <repo> worktree add -b sebland/<ID> $SEBLAND_HOME/worktrees/<ID> <base_sha>
```

   如果分支已存在（例如 retry），直接复用 worktree，不重建。

2. 命令：

```sh
codex exec - \
  -C $SEBLAND_HOME/worktrees/<ID> \
  -s workspace-write \
  --output-schema $SEBLAND_HOME/tasks/<ID>/runs/implement-N/schema.json \
  -o $SEBLAND_HOME/tasks/<ID>/runs/implement-N/last.json \
  --json  < runs/implement-N/prompt.md  > runs/implement-N/stdout.log
```

   提示词从 stdin 传入，避免过长的命令行参数。`last.json` 就是 StageResult。

3. 〔实测〕在 workspace-write 沙箱里，Codex 能否在 worktree 中正常运行测试命令。worktree 的 `.git` 是指向主仓库的文件，沙箱可能挡住对主仓库 `.git` 的写入。所以**提交由 sebland 来做**，提示词里明确要求 Codex 不要执行 `git commit`。如果连 `git status` 都被挡住，再评估是否需要 `--add-dir <repo>/.git`。
4. 〔实测〕`--trust` 和 `--approve-for-me` 的含义；没确认之前不要使用。
5. 完成后自动提交（`auto_commit = true` 时）：

```sh
git -C <worktree> add -A
git -C <worktree> diff --cached --quiet || git -C <worktree> commit -m "sebland: <ID> implement (run N)"
```

   提交身份沿用我的全局 git 配置。没有改动也不算失败，但要在 `show` 里标出「无代码改动」。

### 7.4 verify

- 在 worktree 中执行 `/bin/sh -c "<accept>"`，超时为 `verify.timeout_s`；stdout 和 stderr 合并写入 `verify.log`，开头记命令和开始时间，结尾记退出码和耗时。
- 不论通过与否，都进入 review；`verify.exit_code` 是我验收时看的核心指标。
- 超时按退出码 124 记录，同样进入 review。

### 7.5 问题与回答

- 阶段输出 `needs_input` 后，`pending_questions` 记录这些问题，runner 退出。
- `sebland answer ID` 交互式地逐题提问（有 `options` 就编号列出，回车取 `default`）。也支持非交互：`sebland answer ID Q1 "文本"`，方便手机上操作。
- 回答按下面的格式追加到 `answers.md`；全部答完后清空 `pending_questions`，状态改为 running，并自动在后台运行（`--no-run` 可以跳过）。

```markdown
### 261209-01 · design · Q1（2026-12-09 14:20）
**问**：空结果时显示什么？
**答**：显示「暂无任务」。
```

- 同一阶段**重新完整运行**，提示词里附上 `answers.md`。不使用会话续接（`--resume`），以保证每次运行的输入完整、可复现。

### 7.6 重试

`retry --from S`：要求状态为 failed 或 review。S 之后各阶段的产物改名为 `*.prev.md`，不删除。runs 编号继续递增。从 implement 重试时复用已有的 worktree，不回滚上一次的代码改动；需要回滚的话，由我在 worktree 里手动操作，或加 `--reset`（执行 `git reset --hard <base_sha>`，并且要求先确认）。

### 7.7 超时与取消

- 子进程用 `subprocess.Popen(..., start_new_session=True)` 启动。超时或 stop 时先对进程组发 `SIGTERM`，10 秒后仍未退出再发 `SIGKILL`。
- 默认超时：claude 1800 秒，codex 3600 秒，verify 600 秒，都可在配置中修改。

## 8. 并发、锁与后台运行

- **锁**：`tasks/<ID>/.lock`，用 `fcntl.flock(LOCK_EX | LOCK_NB)`。runner 在整个运行期间持锁；`answer`、`approve`、`retry`、`accept`、`reject`、`clean` 修改状态前也要拿锁，拿不到就返回退出码 4「任务正在运行」。进程崩溃时 flock 会随之自动释放，不会留下死锁。
- **崩溃恢复**：如果读到 `status = running` 但锁是空闲的，说明 runner 已经意外退出。`show` 和 `ls` 显示为「中断」，`retry` 可以从当前阶段继续。
- **后台启动**（M3）：`sebland run ID` 默认在后台运行：

```python
subprocess.Popen(
    ["caffeinate", "-i", sys.executable, "-m", "sebland", "_runner", task_id],
    start_new_session=True, stdin=DEVNULL,
    stdout=runner_log, stderr=STDOUT,
)
```

  写入 `runner.pid` 后立即返回。`caffeinate -i` 防止 Mac 在任务运行时进入空闲睡眠（合盖仍会睡眠，这一点在 M4 处理）。`--fg` 在前台运行，便于调试；M1 阶段先只实现前台运行。
- `_runner` 是内部子命令，不出现在 `--help` 中。

## 9. 命令规格

| 命令 | 参数 | 行为 |
| --- | --- | --- |
| `new` | `--repo PATH` `[--title T] [--accept CMD] [--base B] [--no-edit]` | 分配编号、生成 task.md 和 state.json；若设置了 `$EDITOR` 且在终端中，就打开编辑器；输出编号 |
| `ls` | `[--all]` | 默认隐藏 accepted 和 rejected。按更新时间倒序，每行：编号、状态、阶段、问题数、更新时间、标题 |
| `show` | `ID` | 标题、仓库、分支、状态和阶段、错误、待答问题、验收结果、产物路径、最近三次运行 |
| `run` | `ID [--fg]` | 校验 task.md → 启动 runner |
| `logs` | `ID [-f]` | 输出当前运行的 stdout；`-f` 持续跟随 |
| `answer` | `ID [QID TEXT] [--no-run]` | 见 7.5 |
| `approve` | `ID [--no-run]` | 仅用于设计闸门 |
| `retry` | `ID --from STAGE [--reset] [--no-run]` | 见 7.6 |
| `stop` | `ID` | 终止 runner 的进程组 → failed（`kind = stopped`） |
| `accept` / `reject` | `ID` | 只标记状态，不合并；输出合并命令提示 |
| `clean` | `ID` | 仅限 accepted 或 rejected：`git worktree remove`，保留分支 |

**输出约定**：默认输出中文、单列、宽度不超过 60 个字符（方便手机查看）；`--json` 输出机器可读的 JSON（`ls` 和 `show` 必须支持）。

**退出码**：0 成功；1 未预期的错误；2 用法错误；3 任务不存在或前缀有歧义；4 当前状态不允许该操作，或校验失败。

`ls` 示例：

```text
261209-02  运行中  implement        14:05  分析失败日志
261209-01  等你    design     ?2    14:02  按状态筛选任务
261208-03  待验收  verify     ✗     昨天   修复登录超时
```

## 10. 提示词模板（`prompts.py`）

两份模板都用 `string.Template` 渲染，不用 f-string，避免和正文里的花括号冲突。

**design**

```text
你是 sebLand 的设计阶段 agent。只阅读、不修改任何文件。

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
```

**implement**

```text
你是 sebLand 的实现阶段 agent，工作目录是专为本任务建立的 git worktree。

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
```

`$answers_section` 在没有回答时为空；有回答时是「我对之前问题的回答：」加上 `answers.md` 的全文。

## 11. 配置（`config.toml`）

```toml
[claude]
bin = "claude"
model = ""              # 空字符串 = 使用 CLI 默认模型
timeout_s = 1800
max_budget_usd = 0      # 0 = 不传该参数
extra_args = []

[codex]
bin = "codex"
model = ""
timeout_s = 3600
extra_args = []

[verify]
timeout_s = 600

[flow]
design_gate = "auto"    # auto | always
auto_commit = true
```

文件不存在时全部使用默认值；未知的键给出警告，但不报错。测试通过把 `bin` 指向假 CLI 来注入。

## 12. 测试策略

- `conftest.py` 提供三个 fixture：`sebland_home`（临时目录，设置 `SEBLAND_HOME`）、`git_repo`（含一次初始提交的临时仓库）、`fake_cli(scenario)`（写好 config.toml，把 bin 指向假 CLI，并设置场景环境变量）。
- 假 CLI 是 Python 脚本，按环境变量 `SEBLAND_FAKE_SCENARIO` 决定行为：
  - `done`：输出合法的 StageResult。fake_codex 还要在工作目录里写一个文件，让提交步骤有内容可提交。
  - `ask`：输出 `needs_input` 和两个问题。
  - `ask_once`：第一次调用提问，提示词里包含回答后就输出 done。
  - `fail`：退出码 1。`timeout`：sleep 一段超过测试超时的时间。`bad_json`：输出不合 schema 的内容。
  - 两个假 CLI 都要把收到的 argv 和 prompt 写到 `$SEBLAND_FAKE_LOG`，供测试断言参数是否正确。
- 测试中**绝不调用真实的 claude 或 codex**。真实 CLI 只在〔实测〕步骤里手动运行一次。
- 每个里程碑的必测用例见第 13 节。整个测试套件应在 30 秒内跑完。

## 13. 里程碑与验收

| 里程碑 | 范围（模块） | 验收（自动测试 + 人工核对） |
| --- | --- | --- |
| **M0 骨架** | pyproject、paths、config、ids、taskfile、state、events、lock、cli 中的 `new`/`ls`/`show`；conftest 与假 CLI | `uv run pytest` 通过；同一天连续 `new` 编号递增，并发 `new` 编号不重复；task.md 缺字段时 `show` 给出提示；state 原子写入；`uv tool install -e .` 后可直接运行 `sebland` |
| **M1 跑通一次** | schema、prompts、adapters（claude/codex）、gitops、verify、runner（前台）、`run --fg` | 假 CLI 下，done 场景能从 created 走到 review，任务分支上有提交、verify.log 中有退出码；〔实测〕项全部完成并记录；用一个真实的小仓库跑通一次 |
| **M2 人工介入与恢复** | answer、approve、retry、stop（前台）、设计闸门、失败分类 | ask_once → answer → review；fail、timeout、bad_json 都进入 failed 且 `error.kind` 正确；`retry --from implement` 不重跑 design（通过假 CLI 日志断言） |
| **M3 后台与并行** | background、`run` 默认后台、`logs -f`、stop 终止进程组、「中断」识别 | 两个任务的运行时间重叠，各自有独立的 worktree 和产物；对 A 执行 stop 不影响 B；kill -9 掉 runner 后 `ls` 显示中断，retry 能恢复 |
| **M4 手机接续** | 文档和脚本为主：开启远程登录、防睡眠设置、外网访问方案、`ls` 窄屏核对 | 我在手机上实际完成一次：查看状态 → 回答问题 → 断开 → 重连后看到最新结果 |

**并行拆分**（M0 完成、接口固定之后）：M1 可以分给两个 agent，各用自己的 worktree：

- A：`schema.py`、`prompts.py`、`adapters/`、假 CLI 的扩充
- B：`gitops.py`、`verify.py`

两人都完成后，由一人接上 `runner.py` 做集成。M2 和 M3 都会改 runner，必须串行进行。

**M1 之后自举**：从 M2 开始，可以用 sebland 自己来跑 sebLand 的开发任务（repo 指向本仓库）。这本身就是对第一轮的真实试跑，结果记进 Obsidian `sebLand 迭代计划.md` 的试跑记录。

## 14. 安全边界

- 禁止使用 `--dangerously-skip-permissions`、`--dangerously-bypass-approvals-and-sandbox` 和 `danger-full-access`。
- design 阶段对仓库只读；implement 阶段只写自己的 worktree；sebland 不执行 push，不合并到 base 分支。
- 日志可能包含仓库内容，只存放在本机 `~/.sebland`，不上传。
- `accept` 命令来自我自己写的 task.md，sebland 原样执行，不做额外过滤；也正因如此，task.md 只能由我来写。

## 15. 待定问题

1. 设计闸门的默认值（auto 还是 always）、自动提交——本文按 auto + 自动提交来写，可以随时改配置。
2. 第一轮用哪个真实仓库试跑。
3. M4 外网访问：只在局域网使用，还是用 Tailscale 等方案。
4. 是否需要统计每次运行的成本和 token（Claude 的 JSON 输出带有费用信息，〔实测〕后决定）。
