# M5a 本地服务与 Claude 对话

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m5a-serve` · `/Users/xinjielin/.codex/worktrees/m5a-serve/sebLand`
- **依据**：`docs/client.md` v0.4，其中第 9 节是接口契约，以它为准；另见第 4–7 节（概念、agent 配置、对话与运行、工作目录与并发）和第 5.1、9.4 节里 Claude 的部分。`docs/architecture.md` 第 4 节（仓库布局）、第 7.7 节（超时与取消）、第 7.8 节（环境变量白名单）、第 8 节（锁与后台运行）、第 14 节（安全边界）
- **前置**：M3、M4b 已合入 main（已满足）；`docs/client.md` v0.4 合入 main。负责文件与 M6b（只改 `desktop/`）不重叠，可以同时进行

## 派活

### 目标

实现 `sebland serve`：按第 9 节提供项目、会话、agent 配置、事件与实时推送、diff 与提交、流水线任务的全部接口，并让 Claude 类型的 agent 在对话里真正跑起来，包括新开和续接、agent 之间共享上下文、写锁、停止和用量。做完后，桌面 app（M6）接上真的服务，就能和 @claude 对话。

Codex 类型的 agent 留给 M5b（App Server，第 5.2 节；本卡合入后起草）。本卡里，发给 Codex agent 的运行由 runner 直接记为 failed，error 写「Codex 的对话运行还没有实现（M5b）」。

### 实现要点

**模块**（建议的划分，可以调整；最终的布局和依赖方向写进架构第 4 节）

```text
src/sebland/
  serve.py          # HTTP 服务：路由、鉴权、静态界面、SSE
  taskops.py        # 从 cli.py 提出来的流水线任务操作，命令行和服务共用
  chat/
    store.py        # 项目、会话、运行的文件读写；events.jsonl 的追加和按游标读取
    agents.py       # agent 配置：读写、默认 agent、配置哈希、plugin.json、删除
    context.py      # 第 6.3 节的上下文拼接
    runner.py       # 对话运行：写锁、启动 CLI、转事件、停止、结果
    claude.py       # Claude 的 stream-json 映射（第 5.1、9.4 节）
```

- 只用标准库。HTTP 用 `http.server.ThreadingHTTPServer`，每条 SSE 连接占一个线程。
- 数据目录按第 9.6 节。JSON 文件先写临时文件再 `os.replace`；`thread.json` 读改写时对 `thread.lock` 加锁；`events.jsonl` 每次加排他锁追加一整行；游标是字节位置（第 9.2 节）。新的路径放进 `paths.py`。

**服务**（第 9.1、9.2 节）

- `sebland serve [--ui DIR] [--port N]`：握手的一行 JSON 写 stdout，之后日志只写 stderr。令牌用 `secrets.token_hex(32)`，不落盘。收到 SIGTERM、SIGINT 时停止监听并退出，不影响后台 runner。
- 所有请求都核对 `Host`；`/api` 另外核对令牌（用 `hmac.compare_digest` 比较）和 `Origin`。`--ui` 目录里的文件不需要令牌，`/` 返回 `index.html`，请求的路径不能越出这个目录。
- 错误一律按第 9.2 节的格式和状态码。没有预料到的异常返回 500 `internal`，详细信息写 stderr。

**项目、会话和 agent**

- 添加项目时取真实路径：不存在或不是目录 422，已添加过 409。`name` 默认取目录名；`base` 默认取这个仓库当前的分支（不是 git 仓库时为空）；`accept` 默认为空。
- 第一次用到 agent 时（读 `/api/agents` 或发消息），如果 `agents/` 下一个都没有，就生成第 5 节的两个默认 agent：`@claude`（Claude，只读，架构师）和 `@codex`（Codex，可写，程序员），各带一份简短的 `instructions.md`。
- 配置哈希按第 5 节计算；每个 agent 目录里生成 `.claude-plugin/plugin.json`。`DELETE` 把目录移到 `agents/.trash/<名字>-<时间>`。名字的格式按第 5 节，不合格时 422。
- 会话切换成 worktree 模式（第 7 节）后，第一次运行前，以项目目录当前的 HEAD 建分支 `sebland/t-<会话编号>` 和 `worktrees/t-<会话编号>`，复用 `gitops` 的做法。

**发消息和运行**（第 6、7、9.3、9.4 节）

- 收件人只看 `to`，不解析文本里的 `@`（v0.4）。
- 服务端依次写 `message.user`，为每个收件人建 `runs/<rid>/`、写 run.json 和 `run.status`（queued），再用 M3 的 `start_background` 启动隐藏命令（例如 `sebland _chat <rid>`），等 runner 就绪后返回 202。`runner.pid` 的格式和停止方式与 M2、M3 相同。
- runner 依次做：
  1. 可写运行先拿写锁（第 7 节：`locks/<工作目录真实路径 sha256 的前 16 位>.lock` 上的 flock），等锁期间也能被停止；只读运行不拿锁。
  2. 决定新开还是续接（第 6.2 节：第一次、reset 之后、配置哈希变了、换了工作模式时新开，后两种出 `notice`），按第 6.3 节拼输入，写进 `prompt.md`。
  3. 按第 5.1 节的参数启动 CLI，环境按架构第 7.8 节的白名单加上 `env_passthrough`。子进程的进程组号和启动时间记进 `runs/<rid>/child.json`（格式同 M3）。原始输出写 `raw.jsonl`，stderr 写 `stderr.log`。
  4. 按第 9.4 节的 Claude 映射写事件。最终回复全文写 `reply.md`；`message.agent` 的 text 超过 4000 字符时截断，`truncated` 为 true。
  5. 可写运行在开始前、结束后各取一次 `git status --porcelain=v1 -z`；两次都在列表里的文件再比较内容的哈希，这样原来就改过、这次又改了的文件也能算进 `changed_files`。
  6. 写终态：run.json、`run.status`、thread.json（`session`、`config_hash`、`seen`），然后释放写锁。
- `seen`（第 6.3 节）：提示词交给 CLI 之后，更新为这条 `message.user` 之后的游标。
- **停止**（第 6.4 节）：`POST /api/runs/{rid}/stop` 按 M2 的方式通知 runner。运行中的，由 runner 清理 CLI 的进程组，记为 stopped；还在排队的直接记为 stopped，没有 running。
- **runner 意外退出**：run.json 还是 queued 或 running，但 `runner.pid` 的锁已经释放时，服务在下一次读到这个运行时把它记为 failed，error 写「runner 意外退出」，补写终态 `run.status`；`child.json` 里的进程组按 M3 的办法核对启动时间后终止。写锁随 runner 退出自动释放。
- `Thread.status` 按第 9.3 节计算。会话关联的流水线任务，就是这个会话的 `events.jsonl` 里 `task.created` 的那些任务。

**Claude 的映射**：严格按第 9.4 节的表。测试数据用 `docs/probes/m4/claude-a1.jsonl`：在 `tests/fakes/` 下新加一个输出 stream-json 的假 Claude，回放这份样本，并记下收到的参数和 stdin，供测试断言。写文件类工具的 `file.change`：Write 在文件原本不存在时为 create，其余为 edit；路径不在工作目录的真实路径之下时，`outside` 为 true，同时出一条 `notice`。

**SSE**（第 9.5 节）

- 会话流：先补发游标之后的事件（省略已结束运行的 `text.delta`），再每 0.2 秒检查一次 `events.jsonl` 的长度，推送新事件；每 15 秒发一行 `: ping`；写入失败就结束这条连接。关联任务的状态变了，推 `task.update`（不带 id）。
- `/api/stream`：连上时给出每个会话的 `thread.status`，之后推送变化；运行结束、或者任务在等你时推 `notify`。
- 测试里可以缩短心跳和检查的间隔，但开关不能出现在 `/api` 下。

**流水线任务**（第 9.3 节）

- 把 `cli.py` 里任务操作的逻辑提到 `taskops.py`，命令行和服务都调用它。命令行的行为、输出和退出码不变：已有测试一律不改，照常通过。
- `retry` 带 `reset` 时，确认已经在界面上做过（第 9.3 节），服务直接执行，不需要终端。
- 成功时返回 200 和操作之后的任务详情；当前状态不允许时 409，message 写明允许的操作（对应命令行的退出码 4）。需要继续运行的，等 runner 就绪后再返回（M3）。
- `/task` 消息：第一行 `/task` 后面是标题，其余各行是目标。用项目的 `base` 和 `accept` 新建任务，目标写进 task.md 的「目标」一节，在后台运行，写 `task.created`。项目没设 `accept` 时 422。
- `run` 操作（「待确认」第 1 条，用户已同意）：只用于 `interrupted` 为 true 的任务，效果与 `sebland run ID` 相同。

**diff 与提交**（第 9.3 节）：`additions`、`deletions` 用 `git diff --numstat HEAD`；未跟踪的文件只列出；patch 超过 1 MB 时截断，`truncated` 为 true。提交只在会话的工作目录里做，`paths` 省略时用 `git add -A`；有排队或运行中的可写运行、或者没有改动时 409。

**测试**

- `uv run pytest` 全套少于 75 秒（M3 审核的建议 3）。新测试尽量用假 CLI 和缩短的间隔，少用真实的等待。
- 接口测试发真实的 HTTP 请求（服务可以在测试进程里起在随机端口上）；另外至少有一条测试启动 `sebland serve` 子进程，检查握手和 SIGTERM。
- 所有测试都用临时的 `SEBLAND_HOME`，不碰 `~/.sebland`、`~/.claude`、`~/.codex`。

### 负责文件

- `src/sebland/serve.py`、`src/sebland/taskops.py`、`src/sebland/chat/`（新建；划分可以调整）
- `src/sebland/cli.py`：加 `serve` 和隐藏的 `_chat`；任务命令改为调用 `taskops`
- `src/sebland/paths.py`：加新的路径
- `tests/test_m5a_*.py`（新建）；`tests/fakes/` 下新加的假 CLI；`tests/conftest.py` 只能加新的 fixture
- `README.md`：加 `sebland serve` 的用法，只写实际跑过的命令
- `docs/architecture.md` 第 4 节：加新模块和依赖方向
- 本卡：状态、待确认、交接

### 不要动

- 已有的测试文件和 `tests/fakes/` 里已有的假 CLI（`tests/conftest.py` 只加不改）
- 流水线的 runner、适配器、验收和 git 操作（`runner.py`、`adapters/`、`verify.py`、`gitops.py`）：只调用，不改；确实要改时先写进「待确认」
- `desktop/`（M6b 在改）；`docs/client.md`（契约说不通时写进「待确认」，由 Claude 修改）
- `pyproject.toml`：不加依赖
- `~/.sebland`、`~/.claude`、`~/.codex` 里的任何文件；永远不用跳过权限或关闭沙箱的参数（架构第 14 节）

### 验收

- [x] `uv run pytest` 全部通过，耗时少于 75 秒；结束后没有遗留的 serve、runner 或假 CLI 进程。`git diff main...HEAD -- tests/` 只有新增的文件和 `conftest.py` 里新加的 fixture
- [x] `sebland serve` 的 stdout 只有一行握手 JSON；令牌是 64 位十六进制，每次不同，不出现在任何文件里；收到 SIGTERM 后退出，正在跑的 runner 不受影响
- [x] 缺令牌 401；错误的 `Host`、跨源的 `Origin` 403；`--ui` 的文件不需要令牌，越出目录的路径被拒绝
- [x] 第 9.3 节表里的每个接口，都用 HTTP 测过至少一次成功、一次出错，状态码和 `error.code` 与第 9.2 节一致
- [x] 发消息只看 `to`：文本里有 `@codex`、`to` 为 `["claude"]` 时，只给 claude 起运行；不存在的名字 422，并列出可用的名字；`to` 为空 422；返回 202 时，`message.user` 和各运行的 queued 已经写好
- [x] 用假 Claude 回放 A1 样本：事件、`reply.md`、run.json、`usage`、`denials` 与第 9.4 节一致；读历史时省略已结束运行的 `text.delta`
- [x] 续接与新开：第二次 @ 用 `--resume`；reset、配置哈希变化、切换成 worktree 之后新开，并出 `notice`；新开时按第 6.3 节补上下文（单条超过 4000 字符时截断并注明全文路径，总长不超过 2 万字符）。用假 CLI 记下的参数和 stdin 断言
- [x] 写锁：同一工作目录的两个可写运行，第二个先 queued，第一个结束后才 running（用事件时间戳断言不重叠）；同时进行的只读运行不受影响
- [x] 停止：运行中的停止后为 stopped，CLI 的进程组已经清理；排队中的停止后直接 stopped，没有 running；停止已结束的运行返回 409
- [x] 对 runner 发 `kill -9` 后，服务把运行记为 failed（error 为 runner 意外退出）并补写终态事件，写锁已释放，残留的假 CLI 进程被终止
- [x] 发给 Codex agent 的运行记为 failed，error 写明要等 M5b
- [x] SSE：补发、实时推送、心跳，断开后用最后的游标续接，不重复、不缺；`task.update`；`/api/stream` 的 `thread.status` 和 `notify`
- [x] 流水线任务：`/task` 建任务并在后台运行；各 action 成功时返回 200 和任务详情，不允许时 409 并写明允许的操作；带 `reset` 的 `retry` 不需要终端；`run` 能继续中断的任务，对没有中断的任务返回 409
- [x] diff 与提交：未跟踪的文件只列出；patch 超过 1 MB 时截断；有可写运行或没有改动时，提交返回 409
- [x] 真实试跑（临时仓库、临时 `SEBLAND_HOME`、真实的 claude）：@claude 问答两轮，第二轮记得第一轮；建一个可写的 Claude agent 改文件并跑测试，`changed_files` 正确；停止一个运行后再 @，仍接着同一个会话。再用 M6 的 `npm run dev` 接上真的服务（`SEBLAND_DESKTOP_BACKEND` 指向本 worktree 的 `sebland`）走一遍对话和停止。试跑前后 `~/.claude/settings.json`、`~/.codex/config.toml` 的 `shasum` 一致；交接里记下用量
- [x] README 只写实际跑过的命令；`git diff --stat main...HEAD` 只涉及负责文件

## 待确认

1. **流水线任务的 `run` 操作**（接口新增，需要用户确认）：M3 之后，runner 意外退出的任务会显示「中断」，命令行用 `sebland run ID` 继续；第 9.3 节原来的操作里没有 `run`，界面上只能提示你回终端。建议加一个 `run` 操作，只用于中断的任务。已经先写进 `docs/client.md` v0.4 第 9.3 节。
   - **答复**（2026-12-10）：用户同意加 `run` 操作。

2. **真实 Claude 试跑的会话历史**：隔离配置目录没有登录。用户于 2026-12-10 同意使用当前登录，允许 Claude 写入正常会话历史，由试跑核对两份全局设置的哈希。

### Claude 审核 `codex/m5a-serve`（2026-12-10，审核时 HEAD 为 `648883e`）

`codex/m5a-serve` 从 `039bf0b` 开始，用一个提交 `648883e` 完成，`git diff --stat` 只涉及负责文件；`tests/` 下只多了两个新文件，已有测试和 `conftest.py` 都没改。

- 在 worktree 里 `uv run pytest` 177 项通过（47.7 秒）；合入 main 后重跑，177 项通过（48.6 秒）。两次结束后都没有遗留的 serve、runner 或假 CLI 进程。
- 合入后，用 M6b 的 `desktop/tests/http.test.ts` 接 main 上的真实服务（`SEBLAND_TEST_BACKEND=.venv/bin/sebland`）：3 项通过，另外 4 项只适用于假服务，按设计跳过。
- 逐个模块对照第 9 节和本卡的要点看了代码：
  - 每个请求都核对 `Host`，`/api` 另外核对令牌（`hmac.compare_digest`）和 `Origin`；静态文件取真实路径后不能越出 `--ui` 目录。
  - JSON 先写临时文件再替换；`events.jsonl` 加排他锁追加，读取时核对游标落在行首。
  - runner 按 agent 和工作目录分别加锁；runner 意外退出时，先按 `child.json` 核对启动时间，再清理进程组。
  - Claude 的参数符合第 5.1 节，从不使用跳过权限的参数；`extra_args` 不能覆盖 sebland 自己控制的参数。
  - 上下文按第 6.3 节拼接：单条回复超过 4000 字符截断，总长不超过 2 万字符，不含 agent 自己的回复。
  - 提交用 `--literal-pathspecs`，并核对路径不越出工作目录。

**必须改**：无。

**建议**：

1. **推送流的开销随历史增长**（第 9.5 节）：每 0.2 秒检查一次，每次检查里，`task_summaries` 都把整个 `events.jsonl` 从头解析一遍，只为找出 `task.created`；`active` 把这个会话每个运行的 run.json 都读一遍；`/api/stream` 对每个会话都这样做。Claude 在本分支实测（临时 `SEBLAND_HOME`，每个会话 2 万条 `text.delta`，约 7.6 MB）：一个会话时，会话流每次检查 35 毫秒；10 个会话时，`/api/stream` 每次检查 357 毫秒，比检查间隔还长，桌面端开着就会一直占满一个 CPU 核。不影响结果，但用得越久越慢。→ 单开 [M5c 卡](m5c-stream-cost.md)。
2. **被拒绝的写入也会出 `file.change`**（第 9.4 节，Claude 的映射）：实现符合当时的契约，`tool_use` 一出现就发 `file.change`。所以 Claude 往工作目录之外写、被拒绝时，界面也会提示「改了工作目录之外的文件」。要改的是契约：用户 2026-12-10 决定改成工具成功后才发（与 Codex 一致），已写进 `docs/client.md` v0.5，在 M5b 里做。
3. **Codex agent 的 `extra_args` 只拦了关闭沙箱的参数**（第 5 节、架构第 14 节）：`codex app-server` 还接受 `--startup-sign-out`（会退出 Codex 登录）、`--listen` 和 `--ws-*`（改监听方式）、`--dangerously-bypass-hook-trust` 等参数。用户 2026-12-10 决定用黑名单：拦下危险的参数和 sebland 自己控制的参数，其余放行。已写进 `docs/client.md` v0.5 第 5 节，在 M5b 里做。
4. **发消息时持锁等 runner 就绪**（低优先级）：`message()` 一直持有全局的改动锁和 `thread.lock`，逐个等每个收件人的 runner 就绪（每个最多 3 秒）。这期间，停止运行和其他会话的发送都要排队。平时就绪只要零点几秒，暂不开卡；界面感觉卡顿时再处理。
5. **删除项目后 worktree 留在仓库里**（低优先级，第 9.3 节 `DELETE /api/projects`）：worktree 模式的会话建的 `worktrees/t-*` 和 `sebland/t-*` 分支，删除项目后仍登记在原仓库里，界面上却再也找不到。这符合「只删 sebland 的记录，不动项目文件」，但会留下孤立的 worktree。等以后做删除会话、清理 worktree 时一起处理，暂不开卡。

**「待确认」第 2 条**：真实试跑用了当前的 Claude 登录，会话历史写进了 `~/.claude`，这是用户同意过的。交接核对了 `~/.claude/settings.json` 和 `~/.codex/config.toml` 在试跑前后的哈希，都没变。

**结论**：通过。用户 2026-12-10 决定合入，main 快进到 `648883e`，没有推送。

## 交接

- **分支与提交**：`codex/m5a-serve` · `/Users/xinjielin/.codex/worktrees/m5a-serve/sebLand`。基于 `main` 的 `039bf0b`。实现与交接在同一提交，可用 `git log -1 --format=%H -- docs/tasks/m5a-serve.md` 查看。
- **改动**：新增回环 HTTP 和 SSE、项目与会话持久化、agent 配置、Claude 对话 runner、工作目录 diff 与提交。对话 runner 会续接会话、补上下文、串行同目录写入，并在停止或意外退出后清理进程。HTTP 和 CLI 共用流水线任务操作。
- **自动化验证**：macOS、Python 3.12.15 上 `uv run pytest` 177 项通过，48.33 秒。新增用例使用真实 HTTP、临时目录和假 CLI，覆盖本卡的路由、A1 回放、并发与停止、SSE、流水线和 Git 验收。测试结束后核对进程，无遗留 M5a 服务、runner 或假 CLI。已有测试无修改。README 启动命令已执行，M6 的共有 HTTP 测试接真实服务通过 3 项，3 项假服务专用用例按测试设置跳过。
- **真实 Claude 试跑**：在临时 Git 仓库和临时 `SEBLAND_HOME` 中，两轮问答沿用同一 UUID。可写 agent 修改 `sample.py` 与 `test_sample.py`，`changed_files` 与实际改动一致，运行的 1 个 unittest 通过。停止 `/bin/sleep 30` 后，同一会话能说出被中断的命令。分别核对了 `~/.claude/settings.json` 与 `~/.codex/config.toml` 的试跑前后哈希，两份都一致。
- **桌面联调**：从 M6b 提交 `7975eb8` 的临时副本运行 `npm run dev`，用 `SEBLAND_DESKTOP_BACKEND` 指向本 worktree 的真实后端。从 @ 列表选 Claude 并发送，界面显示真实回复和用量，然后在界面停止另一个 Claude 运行。原 M6 的收件人发送规则需要 M6b 才与 v0.4 一致。桌面试跑前后两份全局设置的哈希一致。
- **真实试跑用量**：模型均为 `claude-opus-5-5`。下表记录有结果的各轮，金额是 CLI 给出的 API 价格估算。中途停止的轮次不单独报告用量。

  | 运行 | 输入 | 输出 | 缓存读取 | 缓存写入 | 估算 USD |
  | --- | ---: | ---: | ---: | ---: | ---: |
  | 首轮问答 | 2 | 57 | 9709 | 12229 | 0.1009218 |
  | 续接问答 | 4 | 10 | 21938 | 87 | 0.0052996 |
  | 改文件并跑测试 | 8 | 786 | 76351 | 13823 | 0.1416062 |
  | 停止后续接 | 2 | 11 | 24053 | 2386 | 0.0241266 |
  | Electron 问答 | 2 | 67 | 9709 | 12203 | 0.1009138 |

- **下一步**：等用户验收和合并。M5b 接入 Codex App Server；当前发给 Codex 的对话运行会返回卡上约定的失败提示。
