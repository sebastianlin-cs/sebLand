# sebLand 技术方案

版本 0.2 · 2026-12-09 · 状态：待实现

本文是 sebLand 代码实现的**唯一依据**，以仓库中的这份为准。需求、功能清单和迭代计划在 Obsidian 的 `Project/sebLand/` 中（见 `AGENTS.md`）。

给实现 agent 的说明：

- 开始前先读仓库根目录的 `AGENTS.md`，再读分配给你的任务卡（`docs/tasks/`）。
- 一次只做一张任务卡的范围。
- 第 5–9 节的数据格式、状态和命令是**接口契约**。需要改动时，先在任务卡的「待确认」中提出并等用户决定；获准后，在同一个分支里同时修改本文和代码。
- 标有 **〔实测〕** 的地方，是外部 CLI 的行为需要在本机实际运行确认。结论写进任务卡的交接记录；如果影响到设计，按上一条提出。

## 1. 目标与范围

sebland 是一个在 Mac 上运行的命令行工具。它把一次需求拆成三个阶段：**design**（Claude Code 出方案）→ **implement**（Codex CLI 改代码）→ **verify**（sebland 自己执行验收命令）。阶段之间只通过任务目录里的文件交接，状态可以随时从终端查看。

下一阶段在此基础上做一个本地桌面客户端：用对话的方式、通过 @ 指挥多个 agent 协作，并有一个中控 agent 负责分派。设计见 [`docs/client.md`](client.md)（v0.9；v0.9 的改动是草稿，待用户定稿 M7e 卡）。

**不做**：常驻服务、sebland 自动合并到主分支（要合并时由你操作，或者交给你指定的 agent，见 `docs/client.md` 第 7 节）、多用户、Windows/Linux 支持、第三方 Python 依赖（测试用的 pytest 除外；中控用的 DeepSeek 接口与 OpenAI 兼容，用标准库直接调）。图形界面原先不做，现在由桌面客户端提供（见 `docs/client.md`）；npm 依赖只放在 `desktop/` 目录下。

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
| 合并 | sebland 永远不自动合并。流水线任务由我手动合并；对话里可以由我交给指定的 agent 去合并（`docs/client.md` 第 7 节） | 已确认；对话部分用户已确认（2026-12-10） |
| CLI 提示词传入 | Claude `-p` 与 Codex `exec -` 均使用 stdin | 2026-12-09 已实测 |
| Codex Git 权限 | workspace-write 中可测试和读 Git 状态，Git 暂存被沙箱拒绝；提交由 sebland 执行 | 2026-12-09 已实测 |
| Codex 信任与审批参数 | 不使用 `--trust` 或 `--approve-for-me`，显式指定 workspace-write | 本机 help 与官方文档已核对 |
| 子进程被打断 | `run_cli()`、`run_verify()` 等待期间被任何异常打断时，先终止整个进程组再重新抛出 | 用户已确认（2026-12-09） |
| agent CLI 的环境变量 | 白名单：基本变量 + `SEBLAND_FAKE_*` + 配置 `env_passthrough`；不继承外层 agent 会话的变量 | 用户已确认（2026-12-09） |
| M1 前台入口 | `run ID` 必须带 `--fg`；缺少时提示后台将在 M3 提供并退出 2 | 用户已确认（2026-12-09） |
| M2 范围 | answer、approve、retry、stop、accept、reject、clean 都在 M2；answer/approve/retry 之后在前台继续运行，M3 再改为后台 | 用户已确认（2026-12-09） |
| 桌面客户端 | Electron 桌面壳 + React/Vite 界面（TypeScript）+ Python 本地服务 `sebland serve`；前端由 Codex 实现；手机接续延后。详见 `docs/client.md` | 用户已确认（2026-12-09） |
| 对话模式 | agent 默认直接在项目目录工作，会话可切换为独立 worktree；同一目录同一时间只有一个可写运行；中控启用前 @ 多个 agent 时并行，启用后交给中控安排；sebland 不自动提交，提交、合并由你操作或交给你指定的 agent | 用户已确认（2026-12-09；2026-12-10 补充） |
| 中控 | 用 DeepSeek 的 `deepseek-v4-pro`；M7 完成前不启用，没有 @ 的消息发给上一个回复的 agent。启用后的消息分配、信息传递、提交与合并、读文件规则见 `docs/client.md` 第 2 节 | 用户已确认（2026-12-10） |
| 中控的实现 | 不常驻：交给中控的消息、它分派的运行结束、你取消卡片或回答提问时，后台起 `sebland _orchestrate` 处理一轮后退出；工具为 `delegate`、`run_status`、`ask_user`；停止只停中控；花费按峰时价估算，每个会话默认上限 1 美元；DeepSeek 适配器只用标准库。详见 `docs/client.md` v0.8 第 8 节 | 用户已确认（2026-12-10） |
| 交给 agent 提交与合并 | 可写的 Claude agent 加上 git 规则才能提交、合并，Codex 不能；可写运行记下分支、前后 HEAD 和新增的提交（`Run.git`），以它判断成败；worktree 会话的合并由中控在项目目录里另起运行。详见 `docs/client.md` v0.8 第 7.1 节 | 用户已确认（2026-12-10） |
| 中控只协调和传递 | 中控看不到 agent 回复的正文，只看运行信息和 agent 在回复末尾写的「交接」；产物用 `attach`（运行编号）或文件路径交给下一个 agent，内容上的判断由 agent 自己做。详见 `docs/client.md` 第 8.3 节 | 用户决定（2026-12-10）；做法待用户定稿 M7e 卡 |
| agent 的个人设置 | 对话中的 agent 沿用本机 CLI 的个人设置（Claude 的设置、插件和 MCP；Codex 的 `config.toml`），agent 之间的差别只靠每次运行叠加的参数。详见 `docs/client.md` 第 5 节 | 用户已确认（2026-12-09） |
| Codex 的对话运行 | 对话中的 Codex agent 用 Codex App Server，以便按 agent 加载 skills；流水线任务仍用 `codex exec`。详见 `docs/client.md` 第 5.2 节 | 用户已确认（2026-12-09） |
| @ 调用 agent | 对话中从输入框弹出的 @ 列表里选中 agent 才算调用，直接打出来的 `@名字` 只是普通文字。详见 `docs/client.md` 第 6.1 节 | 用户已确认（2026-12-10） |
| Codex agent 的插件和 MCP | 对话中的 Codex agent 沿用个人设置里的全部插件和 MCP，不默认禁用；单个 agent 可以用 `extra_args` 关掉。详见 `docs/client.md` 第 5.2 节 | 用户已确认（2026-12-10） |
| Claude 的文件改动事件 | 对话中 Claude 写文件的工具成功后才发 `file.change`，被拒绝或出错的不发，与 Codex 一致。详见 `docs/client.md` 第 9.4 节 | 用户已确认（2026-12-10） |
| agent 的额外参数 | 对话 agent 的 `extra_args` 用黑名单：拦下危险的参数和 sebland 自己控制的参数，其余放行。详见 `docs/client.md` 第 5 节 | 用户已确认（2026-12-10） |
| Codex 代码模式的工具调用 | 对话中 Codex 在代码模式里嵌套的命令和文件改动，App Server 不一定发通知，界面可能看不到；暂时接受，改动统计照常按 git 计算。详见 `docs/client.md` 第 9.4 节 | 用户已确认（2026-12-10） |
| 中断后继续 | `run` 也接受「running 且锁空闲」（中断）的任务，从当前阶段继续 | 用户已确认（2026-12-09） |
| stop | runner 写 `runner.pid`；stop 向 runner 发 SIGTERM，由持锁的 runner 自己清理并写 failed/stopped | 用户已确认（2026-12-09） |
| 非终端的确认 | 需要输入 `y` 确认的操作（`retry --reset`）在非终端里直接拒绝，退出码 2 | 用户已确认（2026-12-09） |

本机环境（2026-12-09 核实）：Claude Code 2.1.341，Codex CLI 0.174.0-alpha.17，uv 0.12.23（含 Python 3.11–3.13），git；**没有 tmux 和 Homebrew**，不得依赖它们。

## 3. 总体结构

```mermaid
flowchart LR
  U[我：终端] -->|new / run / answer / show| CLI[sebland CLI]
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
    serve.py              # 回环 HTTP、令牌校验、静态界面与 SSE
    taskops.py            # 命令行和 HTTP 共用的流水线任务操作
    chat/
      service.py          # 项目、会话、对话、Git 与任务的 API 操作
      store.py            # 项目、会话、运行、事件的原子读写与锁
      agents.py           # agent 配置、哈希、默认项和插件目录
      context.py          # 事件游标与本轮上下文
      git.py              # 会话的改动统计、diff 与显式提交
      runner.py           # 后台对话运行、停止与进程恢复
      claude.py           # Claude 对话命令与 stream-json 映射
      codex.py            # Codex App Server 握手、事件映射、取消和后代清理
      watch.py            # 推送流对事件、运行和关联任务的增量检查
    orchestrator/         # 中控（M7，docs/client.md 第 8 节）
      provider.py         # LLMProvider 协议、Completion、用量与金额、ProviderError
      deepseek.py         # DeepSeek 适配器：标准库 HTTP、SSE 解析、重试、读 key
      wake.py             # 唤醒：后台启动 sebland _orchestrate，只依赖 background
      loop.py             # 中控进程的一轮：锁、新内容、调用模型、历史、状态、修复
      tools.py            # delegate、run_status、ask_user 的定义、校验和执行
      prompt.py           # 系统提示和每轮的输入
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
    answers.py            # answers.md 的追加与读取（M2）
    proc.py               # M1-C 提取的进程组终止 helper（只依赖标准库）
    runner.py             # 阶段循环
    background.py         # 后台启动、pid、stop
  tests/
    conftest.py           # 临时 SEBLAND_HOME、临时 git 仓库、假 CLI 注入
    fakes/fake_claude.py
    fakes/fake_codex.py
    test_*.py
```

流水线依赖方向为 `cli / serve → taskops → runner → adapters / gitops / verify → state / taskfile / events / lock → paths / config`。`state.py` 不依赖 adapters。

HTTP 通过 `serve → chat.service` 操作会话，`cli` 的后台子命令进入 `chat.runner`。这两个对话模块共用 `chat.store`、`chat.agents`、`chat.git`，`chat.runner` 用 `chat.context` 组装输入，按 runtime 调用 `chat.claude` 或 `chat.codex`，统一保存会话游标、结果和终态。两种运行时共用 `chat.context` 的工具数据长度限制。对话和流水线共用 `gitops`、`background`、进程清理和环境变量白名单。`serve` 的两条推送流用 `chat.watch` 只读新增的事件、还没结束的运行和关联任务的状态，不重读全部历史。

中控（M7）：`chat.service` 把交给中控的消息、卡片的处理交给 `orchestrator.wake`；`chat.runner` 在中控分派的运行写完终态后也调用它。`orchestrator.wake` 只依赖 `background` 和 `paths`，不引入循环依赖。`cli` 的后台子命令 `_orchestrate` 进入 `orchestrator.loop`，它用 `orchestrator.deepseek` 调模型，用 `orchestrator.tools` 经 `chat.store`、`chat.context`、`chat.runner` 建运行和卡片。`orchestrator` 不依赖 `serve`。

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
    runner.pid      # runner 持锁期间存在：{"pid": 进程号}
    child.json      # 阶段子进程运行期间存在：{"pgid": 进程组号, "started": 组长的启动时间}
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
| running 且锁空闲（中断） | `run` | 保持 running / 当前阶段，从头重跑该阶段 |
| running / design | 输出 `done` | gate=auto：running / implement；gate=always：waiting_user，`gate="design_review"` |
| running / design 或 implement | 输出 `needs_input` | waiting_user，写入 `pending_questions` |
| waiting_user | `answer` 答完全部问题 | running / 同一阶段，重新运行 |
| waiting_user（`gate=design_review`） | `approve` | running / implement |
| running / implement | 输出 `done` | 自动提交 → running / verify |
| running / verify | 验收命令结束 | review，记录 `verify.exit_code` |
| 任意 running | 失败、stop 或 Ctrl-C | failed，记录 `error`（stop 和 Ctrl-C 为 `kind = stopped`） |
| failed 或 review | `retry --from S` | running / S；清空 `error`；S 及之后阶段的旧产物改名为 `*.prev.*`，重置 `verify` |
| review | `accept` / `reject` | accepted / rejected |

非法转移一律退出码 4，并提示当前状态允许哪些操作。

## 7. 阶段执行

### 7.1 runner 主循环（伪代码）

```python
def run_task(task_id):
    task_dir = get_paths().task(task_id)
    with task_lock(task_dir) as lock:    # 拿不到锁 → 退出码 4「任务正在运行」
        st = load_state(task_dir)
        if st.status == "created":
            st = transition(st, "running", stage="design")
        elif st.status != "running":   # running 且拿到了锁 = 中断，从当前阶段继续（M2）
            raise ValueError("当前状态不允许 run")  # CLI 返回 4，不改变状态
        save_state(task_dir, st, lock)
        while st.status == "running":
            result = STAGES[st.stage].execute(st)   # 内部记录 runs/<stage>-<n>
            st = handle_result(st, result)          # runner 内部按第 6、7.8 节调用 transition
            save_state(task_dir, st, lock)
```

以上为流程伪代码，`STAGES` / `handle_result` 是 runner 内部组织方式，不新增跨模块公共接口。design/implement 建 `runs/<stage>-<n>/`，保存 prompt.md，调用 CLI 并保存 stdout/stderr，解析 StageResult 为 output.json，再把 document 写成 design.md/result.md。verify 调用第 7.8 节的 run_verify，记录验收运行元信息、verify.log 和 state.verify，不伪造 agent prompt 或 StageResult。

### 7.2 design（Claude）

- 工作目录：`task.repo`（设计阶段读你的原仓库，不建 worktree）。
- 命令：

```sh
claude -p \
  --permission-mode plan \
  --output-format json \
  --json-schema "$(cat stage_result.schema.json)" \
  --add-dir "$SEBLAND_HOME/tasks/<ID>" \
  < runs/design-N/prompt.md
```

- **已实测（2.1.341）**：stdin 可以传入提示词；`plan` + `-p` 读取了探测仓库的两个文件并直接结束，退出码 0，无权限拒绝，无仓库改动。本机采用 plan，无需回退。后续版本若实测确需回退，使用 `dontAsk` 加 `--allowedTools "Read Grep Glob"` 的只读方案并记录原因。
- **已实测**：外层同时有对象 `structured_output` 和字符串 `result`，后者能解析为相同的 StageResult。优先读取 `structured_output`；其缺失或为 null 时才 JSON 解码 `result`。封装或字段类型不符按坏输出处理。
- 外层本次为 `is_error=false`、`subtype="success"`；非零进程退出、`is_error=true` 或 `subtype` 以 `error` 开头时按调用失败处理，不把业务成功仅等同于退出码 0。未知非 success subtype 按坏输出处理。
- 可用费用字段为 `total_cost_usd`，另有 `usage` 和 `modelUsage`；只保存在原始日志中，本轮不扩充 state.json。一次最小探测用量为 $0.2146628，不能外推为每次任务的固定费用。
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

3. **已实测（0.174.0-alpha.17）**：第 5.6 节 schema（含 `["array", "null"]`）被接受；`last.json` 是原始 StageResult 四字段对象，与最终 agent 消息相同。`--json` 的 stdout 是 JSONL 事件流，不整体解码为 StageResult。
4. **已实测**：在专属 worktree 中修复了一个 Python 函数并运行 unittest（1 项通过），`git status`、`git diff` 均成功；`git add -- calc.py` 返回 128，因主仓库 `.git/worktrees/.../index.lock` 的创建被沙箱拒绝。该结果已核对实际工具调用记录，不仅采用 agent 自述。**提交由 sebland 来做**；不额外授予 `.git` 写权限，提示词继续禁止 Codex commit/push/切分支。
5. 本机 `exec --help` 与官方资料确认：`--trust` 会持久保存项目信任（含项目 MCP，`--ephemeral` 也不撤销）；`--approve-for-me` 将审批交自动 reviewer 并使用 workspace-write。两者本项目都不使用。官方滚动版参考还标明后者与显式 `--sandbox` 冲突；未通过实际启用这些参数验证冲突，不改变信任或审批配置。来源：[非交互模式](https://learn.chatgpt.com/docs/non-interactive-mode)、[Auto-review](https://learn.chatgpt.com/docs/sandboxing/auto-review)、[CLI 参考](https://learn.chatgpt.com/docs/developer-commands?surface=cli)（2026-12-09 查阅）。
6. 完成后自动提交（`auto_commit = true` 时）：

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
- 回答按下面的格式追加到 `answers.md`；每答一题就从 `pending_questions` 中移除并记录 `answered` 事件。全部答完后状态改为 running（同一阶段），并接着运行（`--no-run` 可以跳过）：M2 在当前终端前台运行，M3 起改为后台。

```markdown
### 261209-01 · design · Q1（2026-12-09 14:20）
**问**：空结果时显示什么？
**答**：显示「暂无任务」。
```

- 交互模式只在 stdin 是终端时可用：逐题显示问题；有 `options` 时编号列出，输入编号取对应选项，也可以直接输入文字；直接回车取 `default`，没有 `default` 时重新提问。stdin 不是终端且没有给出 `QID TEXT` 时，提示用法并退出 2。
- `QID` 不在 `pending_questions` 中时退出 2，并列出待答的 QID。任务不在 `waiting_user`，或在等设计闸门（`gate = design_review`，没有问题）时退出 4。
- 标题中的时间为本地时间，精确到分钟。
- 同一阶段**重新完整运行**，提示词里附上 `answers.md`。不使用会话续接（`--resume`），以保证每次运行的输入完整、可复现。

### 7.6 重试

`retry --from S`：要求状态为 failed 或 review（中断的任务用 `run` 继续）。

- **前提**：`--from implement` 要求 `design.md` 存在；`--from verify` 要求 worktree 目录存在。不满足时退出 4。
- **旧产物**：S 及之后各阶段的产物改名，不删除，已有的 `*.prev.*` 直接覆盖（完整历史在 `runs/` 中）：从 design 重试改 `design.md`、`result.md`、`verify.log`；从 implement 改 `result.md`、`verify.log`；从 verify 改 `verify.log`。改名规则：`design.md` → `design.prev.md`，`verify.log` → `verify.prev.log`。
- **状态**：清空 `error`、`pending_questions`、`gate`，`verify` 重置为两个 null；记录 `retried` 事件（`{"from": S}`）。runs 编号继续递增。`answers.md` 保留。
- **worktree**：从 implement 或 verify 重试时复用已有的 worktree，不回滚上一次的代码改动。
- **`--reset`**：只能和 `--from design` 或 `--from implement` 一起用，且 worktree 存在。先显示将要执行的操作，要求输入 `y` 确认，然后执行 `git reset --hard <base_sha>` 和 `git clean -fd`（不带 `-x`，被忽略的文件保留），记录在 `retried` 事件里。stdin 不是终端时直接拒绝，退出码 2。

### 7.7 超时与取消

- 子进程用 `subprocess.Popen(..., start_new_session=True)` 启动。超时或 stop 时先对进程组发 `SIGTERM`，10 秒后仍未退出再发 `SIGKILL`。
- 子进程在独立会话里，收不到终端的 Ctrl-C。所以等待子进程期间如果被任何异常打断（包括 `KeyboardInterrupt` 和 M2 stop 使用的停止异常），都要先按上一条终止整个进程组，再把原异常重新抛出（`try/except BaseException: 清理; raise`）。
- 默认超时：claude 1800 秒，codex 3600 秒，verify 600 秒，都可在配置中修改。
- **stop**（M2）：
  1. runner 拿到锁后写 `runner.pid`（`{"pid": 进程号}`），退出时在 `finally` 中删除；被 SIGKILL 时留下的旧文件无害，因为只有在锁被占用时才会用到它。
  2. runner 运行期间为 SIGTERM 安装处理函数（退出时恢复原处理函数）：正在执行阶段时抛出 `StopRequested`（继承 `BaseException`），由第 7.8 节的 `run_cli()`/`run_verify()` 清理子进程组；不在阶段中时只记下请求，runner 在开始下一个阶段前检查到后直接停下。
  3. runner 把 `StopRequested` 和 `KeyboardInterrupt` 同样处理：`failed`，`error.kind = "stopped"`，记录 `stopped` 和 `failed` 事件，不提交、不验收。前台进程的退出码：Ctrl-C 为 130，stop 为 143。
  4. `stop ID`：先试着拿锁。拿到了说明没有 runner 在运行，释放后退出 4（状态为 running 时提示「任务已中断，可用 run 继续」）。拿不到就读 `runner.pid`，发 SIGTERM，每 0.2 秒检查一次锁，最多等 15 秒；锁释放后输出最终状态，退出 0。超时则对 runner 发 SIGKILL，提示「runner 未响应，已强制结束，子进程可能残留」，退出 1；此时任务显示为中断，残留进程在 M3 处理。
- **验收命令的残留进程**（M2）：`run_verify()` 在 `sh` 正常结束后，对它的进程组补发一次 SIGTERM，清理验收命令用 `&` 留下的进程。`ProcessLookupError` 视为已结束；`PermissionError` 同样忽略（macOS 上组里只剩僵尸进程时 `killpg` 返回 EPERM）。这一步不能改变验收结果。
- **中断后的残留进程**（M3）：阶段子进程启动后，runner 用 `LC_ALL=C ps -o lstart= -p <pgid>` 查询组长的启动时间，原子写入 `child.json`，子进程结束后删除。恢复中断时，runner 先拿任务锁，再检查这份记录，完成处理后才发布新的 `runner.pid`。组长仍在且启动时间一致时，按本节退出流程终止整个进程组。组长已离开或启动时间不一致时，只提示「可能有残留进程（进程组 N）」。处理后删除旧记录。

### 7.8 模块接口

本节供 M1-A、B 独立实现、M1-C 集成。参数名、返回字段和异常名以本节为准；路径参数均为绝对 `pathlib.Path`。A/B 使用 M0 的配置数据类，不修改 M0 的 State 或锁；配置格式只增加下文的 `env_passthrough` 一项（由 A 实现）。

#### A：schema 与提示词

类型放在 `schema.py`，避免 schema 与 adapters 互相导入；`adapters/base.py` 导入并重导出同一 `StageResult`，不另定义副本。

```python
# schema.py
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

STAGE_RESULT_SCHEMA: dict  # 与第 5.6 节完全相同的 JSON Schema

def validate_stage_result(value: object) -> StageResult: ...
```

`validate_stage_result()` 接收已 JSON 解码的值，严格检查第 5.6 节规定的字段、类型、枚举、额外字段、问题结构及 needs_input 非空问题约束；错误抛 `BadOutputError`，不隐式转换类型。字符串原样保留。两个适配器的 JSON 解码/封装错误、缺少或无法读取 last.json 也统一转换为 `BadOutputError`，消息保留具体原因。

```python
# prompts.py
from pathlib import Path

def render_design_prompt(
    *, task_text: str, repo: Path, answers_text: str = ""
) -> str: ...

def render_implement_prompt(
    *, task_text: str, design_text: str,
    accept: str, answers_text: str = ""
) -> str: ...
```

`task_text` 是完整 task.md 文本，`design_text`、`answers_text` 是对应文件全文。按第 10 节使用 `string.Template`，一次替换，不对输入正文作二次模板解释或换行规范化；无回答时不输出回答段。

#### A：进程调用与适配器

```python
# adapters/base.py
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from sebland.config import Config
from sebland.schema import StageResult

@dataclass(frozen=True)
class CLIResult:
    returncode: int
    duration_s: float
    stdout_path: Path
    stderr_path: Path

class CLIExitError(RuntimeError):
    def __init__(self, message: str, *, returncode: int | None): ...

class CLITimeoutError(TimeoutError):
    pass

AGENT_ENV_ALLOWLIST: tuple[str, ...] = (
    "HOME", "PATH", "TMPDIR", "USER", "LOGNAME", "SHELL", "LANG", "TERM",
    "CODEX_HOME", "CLAUDE_CONFIG_DIR",   # CLI 自己的配置目录，不是会话标记
)  # 另外放行所有 LC_* 和 SEBLAND_FAKE_* 开头的变量

def build_agent_env(
    passthrough: Sequence[str], *, source: Mapping[str, str] | None = None
) -> dict[str, str]: ...

def run_cli(
    argv: Sequence[str], *, cwd: Path, stdin_text: str,
    run_dir: Path, timeout_s: float, env: Mapping[str, str],
    on_spawn: Callable[[int], None] | None = None,
) -> CLIResult: ...

class Adapter(Protocol):
    def run(
        self, *, cwd: Path, prompt: str,
        run_dir: Path, config: Config, on_spawn: Callable[[int], None] | None = None,
    ) -> StageResult: ...
```

- `run_dir` 由 C 先创建。`run_cli()` 以参数列表启动进程、`start_new_session=True`，从 stdin 传文本，写 `run_dir/stdout.log` 和 `stderr.log`，用单调时钟计算耗时；不分配运行编号、不写 output.json 或全局状态。
- 两个适配器都把可选的 `on_spawn` 传给 `run_cli()`。子进程启动后、等待退出前，用进程组号调用一次。runner 通过这个回调记录第 7.7 节的 `child.json`。
- 正常结束（包括非零退出）返回 `CLIResult`；启动失败抛 `CLIExitError(returncode=None)`，超时完成第 7.7 节的进程组终止后抛 `CLITimeoutError`。等待期间被其他任何异常打断（包括 `KeyboardInterrupt`）时，按第 7.7 节终止进程组后原样重新抛出，不转换成上面两种异常。适配器把非零退出或 Claude 明确的逻辑错误封装转换为 `CLIExitError`，该异常公开 `.returncode`，保留真实退出码（逻辑错误可能为 0），`str(exc)` 为可读原因。所有错误保留已产生的日志；C 自行测量整个阶段耗时。
- `claude.py` 导出无构造参数的 `ClaudeAdapter`，`codex.py` 导出无构造参数的 `CodexAdapter`，均实现上述 `run()`。接收完整 M0 `Config`，各自取 `.claude` / `.codex`；不把协议参数收窄成不同的配置子类。
- 适配器按「非零进程退出 → Claude 明确的逻辑错误封装 → 提取结构化结果 → schema 校验」顺序处理，避免失败输出缺少结果字段时误报 bad_output。
- Claude 按第 7.2 节用 stdin、plan、JSON schema 和任务目录访问参数调用；任务目录是 C 传入 `run_dir` 的两级父目录（`tasks/ID/runs/design-N` → `tasks/ID`）。Codex 按第 7.3 节用 cwd 作为 `-C`，把 schema 写到 `run_dir/schema.json`，最终结果从 `run_dir/last.json` 读取。两者返回经过校验的 StageResult。
- 可选 model、Claude 预算、extra_args、timeout 取现有配置。不得把本机探测 Python 路径、日志目录或账号信息写死到实现中。
- **环境变量（白名单）**：`run_cli()` 只用调用方传入的 `env` 启动子进程，不再合并 `os.environ`。两个适配器一律传 `build_agent_env(config.<agent>.env_passthrough)`。`build_agent_env()` 从 `source`（默认 `os.environ`）中只取：`AGENT_ENV_ALLOWLIST` 中的变量、所有 `LC_*`、所有 `SEBLAND_FAKE_*`，以及 `passthrough` 中列出的变量名；`source` 里没有的就跳过。这与 M1-0 实测用的环境一致。外层 agent 会话的变量（例如 `CLAUDECODE`、`CLAUDE_CODE_*`、`ANTHROPIC_BASE_URL`、`CODEX_*`）因此不会被继承；`CODEX_HOME`、`CLAUDE_CONFIG_DIR` 是两个 CLI 自己的配置目录，默认放行。用户确实需要的其他变量（例如代理、`ANTHROPIC_API_KEY`）写进配置的 `env_passthrough`。

#### B：worktree、提交与 diffstat

```python
# gitops.py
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

def ensure_worktree(
    *, repo: Path, base: str, task_id: str,
    path: Path, base_sha: str | None = None
) -> WorktreeInfo: ...

@dataclass(frozen=True)
class CommitResult:
    status: Literal["committed", "no_changes", "disabled"]
    commit_sha: str | None
    diffstat: str | None

def commit_changes(
    *, worktree: Path, message: str, enabled: bool
) -> CommitResult: ...

def diffstat(*, worktree: Path, base_sha: str) -> str: ...
```

- 首次调用 `ensure_worktree()` 时 base_sha 为 None，只解析一次 base 到提交 SHA，按第 7.3 节建分支/worktree 并返回；C 保存返回的 base_sha、path、branch。复用时 C 必须传已保存的 base_sha，验证注册仓库、规范化路径、分支及基线祖先关系，仍返回原始基线；不因 base 分支移动重新取值。存在的 worktree 若缺少可确认的原始 base_sha，或分支/路径不匹配，抛 `GitError`，不猜测、不清理或回滚。
- `commit_changes(enabled=False)` 不暂存、不提交，返回 `disabled/None/None`。启用且无改动返回 `no_changes/None/""`；有改动则在任务 worktree 内暂存并提交一次，返回 `committed/新SHA/本轮提交diffstat`。只沿用用户身份，失败抛 `GitError`；测试身份只用于临时测试仓库。
- `diffstat()` 是只读查询，比较当前 worktree 与原始 base_sha，包含已提交、未提交的跟踪文件变化，并列出未跟踪文件；只有两者都无变化才返回空字符串。查询使用 Git 的 `--no-optional-locks`，不借查询刷新 index；未跟踪文件可通过 `git ls-files --others --exclude-standard -z` 获取。C 的 show 可据此显示「无代码改动」，不能把 `disabled` 误当没有改动，也不需要给 state.json 新增字段。
- Git 异常的可读消息含操作、实际退出码与 stderr；B 不读写 state/events，不依赖 A 的代码。

#### B：验收

```python
# verify.py
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class VerifyResult:
    exit_code: int
    duration_s: float
    log_path: Path

def run_verify(
    *, worktree: Path, accept: str,
    log_path: Path, timeout_s: float, on_spawn: Callable[[int], None] | None = None,
) -> VerifyResult: ...
```

调用 `/bin/sh -c <accept>`，在 worktree 中写指定日志，内容遵循第 7.4 节。成功、非零退出和超时都返回 VerifyResult；超时完成进程组清理后返回 124，不抛 A 的超时异常。等待期间被其他任何异常打断（包括 `KeyboardInterrupt`）时，按第 7.7 节终止进程组后原样重新抛出。验收命令继承 sebland 的完整环境（不用白名单），因为它是用户自己的测试命令。无法启动进程或写验收日志的系统错误保留为 `OSError`，由 C 记录执行失败；B 不依赖 A 的异常类型。

可选的 `on_spawn` 在验收 shell 启动后、等待退出前以进程组号调用一次，用于记录 `child.json`。

#### C：归档、异常映射与公共超时 helper

只有 C 分配 `runs/<stage>-N`；design/implement 先写 prompt.md，再调用 A，A 在指定运行目录写原始输出，C 不重复复制日志。C 将校验后的 StageResult 用 `dataclasses.asdict()` 写为 output.json，把 document 原文写为 design.md/result.md，把 Question 转为字典列表后赋给 `pending_questions`。verify 使用 B 的 VerifyResult、verify.log 和 state.verify，归档边界见第 7.1 节。

C 全程持有同一把 `TaskLock`，调用 M0 的 `save_state(task_dir, state, lock)`、`append_event(task_dir, event_type, data, lock)`，不重复取锁。异常对应如下；这里不改变第 5、6 节的数据格式或状态机：

| 结果 / 异常 | C 的处理 |
| --- | --- |
| CLIExitError | failed，error.kind=`exit`，runs.exit_code 保留 `.returncode` |
| CLITimeoutError | failed，error.kind=`timeout`；无可用正常退出码时 runs.exit_code 为 null |
| BadOutputError | failed，error.kind=`bad_output` |
| GitError | failed，error.kind=`git` |
| A/B 的进程启动或日志 I/O 系统错误 | failed，error.kind=`exit`，message 说明实际操作与原因 |
| 合法 StageResult 为 blocked | failed，error.kind=`exit`（逻辑执行失败），message 原样取 summary；真实进程可为 0，outcome=`blocked`，不能误标 bad_output |
| VerifyResult 为非零或 124 | review，写 verify.exit_code/duration_s，不因此标 failed |

所有 failed 分支补齐已有 error.stage、message、run；不新增 error.kind。needs_input 与设计闸门按第 6 节停止，不自动提交或继续 verify；交互/恢复命令仍留 M2。

A 的 run_cli 与 B 的 run_verify 在并行阶段各自实现第 7.7 节的清理（超时和被异常打断两种情况）。M1-C 集成时提取到只依赖标准库的 `proc.py`，A/B 对外接口不变：

```python
# proc.py（M1-C 新建）
from subprocess import Popen

def terminate_process_group(process: Popen, *, grace_s: float = 10.0) -> None: ...
def terminate_process_group_by_id(group: int, *, grace_s: float = 10.0) -> None: ...
```

helper 使用 `pgid=process.pid`（调用方以 start_new_session 启动），对组发送 SIGTERM，宽限期后对仍存活的组发送 SIGKILL，最终回收父进程；父进程先退出也不能跳过仍存活子进程的清理，ProcessLookupError 视为组已消失。不反向导入 A/B、runner 或状态层。

M3 恢复中断时，runner 核对残留进程组的身份后调用 `terminate_process_group_by_id()`，使用同样的信号与宽限期。原进程组由系统回收。

**M1 前台行为（用户已确认）**：`run ID` 未带 `--fg` 时输出「后台运行将在 M3 提供，请加 --fg」，退出码 2，不改状态、不启动进程；M3 再提供默认后台。设计闸门和自动提交的默认策略仍按第 2、15 节保留待确认，测试显式设置，不将本条确认扩展为默认策略确认。

#### M2 新增接口

M2 只新增下面这些函数，不修改上文 A、B、C 已有的签名和行为。

```python
# answers.py
from datetime import datetime
from pathlib import Path
from sebland.lock import TaskLock

def append_answer(
    task_dir: Path, *, task_id: str, stage: str, question: dict,
    answer: str, lock: TaskLock, now: datetime | None = None
) -> None: ...          # 按第 7.5 节格式追加一段；写之前 lock.require(task_dir)

def read_answers(task_dir: Path) -> str: ...   # answers.md 全文；文件不存在时返回 ""

# gitops.py
def reset_worktree(*, worktree: Path, base_sha: str) -> None: ...
    # git reset --hard <base_sha> 和 git clean -fd；只允许任务专属 worktree（与 commit_changes 同样的检查），失败抛 GitError

def remove_worktree(*, repo: Path, path: Path, force: bool = False) -> None: ...
    # git worktree remove [--force] -- <path>；保留分支；失败抛 GitError

# runner.py
class StopRequested(BaseException): ...

def run_task(task_id: str, paths: Paths, config: Config) -> State: ...
    # 拿锁；接受 created（→ running/design）和中断的 running（补齐旧 runs 条目）；其他状态 ValueError → 退出 4

def continue_task(
    task_dir: Path, lock: TaskLock, state: State, *, paths: Paths, config: Config
) -> State: ...
    # 调用方已持锁并已把 state 存为 running；写 runner.pid、安装 SIGTERM 处理，跑到停下为止，返回最终状态
```

- `run_task()` 内部在完成状态准备后调用 `continue_task()`；answer、approve、retry 在同一把锁下改完状态、`save_state()` 之后，也调用 `continue_task()`。
- 退出码由 CLI 根据返回的状态决定：failed 且 `kind = stopped` 时，按停止原因返回 130（Ctrl-C）或 143（stop）；其他 failed 返回 1；其余返回 0。runner 需要让 CLI 能区分这两种停止，方式由实现决定（例如在返回前记录停止原因），不写进 state.json。

## 8. 并发、锁与后台运行

- **锁**：`tasks/<ID>/.lock`，用 `fcntl.flock(LOCK_EX | LOCK_NB)`。runner 在整个运行期间持锁；`answer`、`approve`、`retry`、`accept`、`reject`、`clean` 修改状态前也要拿锁，拿不到就返回退出码 4「任务正在运行」。进程崩溃时 flock 会随之自动释放，不会留下死锁。
- **崩溃恢复**：如果读到 `status = running` 但锁是空闲的，说明 runner 已经意外退出。`show` 和 `ls` 显示为「中断」（M3），`run` 可以从当前阶段继续（M2）。继续前，把 `runs` 中 `ended_at` 为 null 的旧条目补上结束时间，`outcome` 记为 `interrupted`。
  `ls --json` 和 `show --json` 的每个任务都包含派生布尔字段 `interrupted`，按读取时的状态和锁计算。这个字段只出现在输出里，`state.json` 仍保存 `status = running`。
- **后台启动**（M3）：`sebland run ID` 默认在后台运行：

```python
subprocess.Popen(
    ["caffeinate", "-i", sys.executable, "-m", "sebland", "_runner", task_id],
    start_new_session=True, stdin=DEVNULL,
    stdout=runner_log, stderr=STDOUT,
)
```

  写入 `runner.pid` 后立即返回。`caffeinate -i` 防止 Mac 在任务运行时进入空闲睡眠（合盖仍会睡眠，这一点随手机接续一起延后）。`--fg` 在前台运行，便于调试；M1 阶段先只实现前台运行。
- `_runner` 是内部子命令，不出现在 `--help` 中。

## 9. 命令规格

| 命令 | 参数 | 行为 |
| --- | --- | --- |
| `new` | `--repo PATH` `[--title T] [--accept CMD] [--base B] [--no-edit]` | 分配编号、生成 task.md 和 state.json；若设置了 `$EDITOR` 且在终端中，就打开编辑器；输出编号 |
| `ls` | `[--all]` | 默认隐藏 accepted 和 rejected。按更新时间倒序，每行：编号、状态、阶段、问题数、更新时间、标题 |
| `show` | `ID` | 标题、仓库、分支、状态和阶段、错误、待答问题、验收结果、产物路径、最近三次运行 |
| `run` | `ID [--fg]` | 校验 task.md → 启动 runner。接受 created，以及中断的 running（从当前阶段继续）。M1、M2 必须显式带 `--fg`，否则提示后台将在 M3 提供并退出 2；M3 才默认后台 |
| `logs` | `ID [-f]` | 输出当前运行的 stdout；`-f` 持续跟随 |
| `answer` | `ID [QID TEXT] [--no-run]` | 见 7.5；答完后接着运行（M2 前台） |
| `approve` | `ID [--no-run]` | 仅用于设计闸门：waiting_user 且 `gate = design_review` → running / implement，记录 `approved`，接着运行 |
| `retry` | `ID --from STAGE [--reset] [--no-run]` | 见 7.6；接着运行 |
| `stop` | `ID` | 见 7.7：请 runner 停下 → failed（`kind = stopped`） |
| `accept` / `reject` | `ID` | 仅限 review：只标记状态并记录事件，不合并。accept 输出 `git -C <repo> merge sebland/<ID>`；两者都提示可以用 `clean` 删除 worktree |
| `clean` | `ID [--force]` | 仅限 accepted 或 rejected：`git worktree remove`（`--force` 时加 `--force`，用于有未提交改动的 worktree），保留分支；`worktree` 置为 null，记录 `cleaned`。之后 `show` 显示「worktree 已清理」，不再查询差异 |

**接着运行**：answer、approve、retry 改完状态后，不加 `--no-run` 时在同一进程中继续持有锁，进入 runner（M2 前台，退出码同 `run --fg`；M3 起改为后台）。加 `--no-run` 时只改状态，任务保持 running 且没有 runner，之后用 `run` 继续。

**输出约定**：默认输出中文、单列、宽度不超过 60 个字符（方便手机查看）；`--json` 输出机器可读的 JSON（`ls` 和 `show` 必须支持）。

**退出码**：0 成功；1 未预期的错误，或前台运行的任务进入 failed；2 用法错误；3 任务不存在或前缀有歧义；4 当前状态不允许该操作，或校验失败；130 前台运行被 Ctrl-C 停止；143 前台运行被 stop 停止。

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
env_passthrough = []    # 除白名单外还要传给 CLI 的环境变量名（第 7.8 节）

[codex]
bin = "codex"
model = ""
timeout_s = 3600
extra_args = []
env_passthrough = []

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
| **M2 人工介入与恢复** | answer、approve、retry、stop（前台）、accept、reject、clean、中断后用 `run` 继续、设计闸门、失败分类 | ask_once → answer → review；fail、timeout、bad_json 都进入 failed 且 `error.kind` 正确；`retry --from implement` 不重跑 design（通过假 CLI 日志断言） |
| **M3 后台与并行** | background、`run` 默认后台、`logs -f`、stop 终止进程组、「中断」识别 | 两个任务的运行时间重叠，各自有独立的 worktree 和产物；对 A 执行 stop 不影响 B；kill -9 掉 runner 后 `ls` 显示中断，`run` 能继续 |
| **M4–M7 桌面客户端与中控** | 见 `docs/client.md` 第 12 节：M4 实测与接口、M4b Codex App Server 实测、M5 本地服务、M6 桌面客户端、M7 中控 | 见 `docs/client.md` 和各自的任务卡 |
| （延后）手机接续 | 原 M4。到时大概率改为让手机打开本地服务的网页，而不是 SSH | 延后，到时重新设计 |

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
3. 手机接续的外网访问方式：随手机接续一起延后。
4. 是否需要统计每次运行的成本和 token（Claude 的 JSON 输出带有费用信息，〔实测〕后决定）。
5. 中控用哪家的模型 API：已定（2026-12-10），DeepSeek 的 `deepseek-v4-pro`，见 `docs/client.md` 第 8.6 节。
