# M5b Codex 的对话运行（App Server）

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m5b-codex-chat` · `/Users/xinjielin/.codex/worktrees/m5b-codex-chat/sebLand`
- **依据**：`docs/client.md` v0.5，以第 5.2 节（App Server 的启动、续接、停止、结果）和第 9.4 节（Codex 的映射、用量）为准；另见第 5 节（agent 配置、`extra_args` 的校验）、第 6 节（对话与运行）、第 7 节（工作目录与并发）、第 9.6 节（数据目录）。M4b 卡的 D1–D10，样本 `docs/probes/m4b/codex-app-server-d4.jsonl`。`docs/architecture.md` 第 7.7 节（超时与取消）、第 7.8 节（环境变量白名单）、第 8 节（锁与后台运行）、第 14 节（安全边界）
- **前置**：M5a、M6b 已合入 main（已满足）；`docs/client.md` v0.5 合入 main。负责文件与 M5c 不重叠，可以同时进行

## 派活

### 目标

让 Codex 类型的 agent 在对话里真正跑起来：按第 5.2 节，每次运行启动一个 `codex app-server`，新开或续接线程，按第 9.4 节把通知转成事件；写锁、停止、用量和 agent 之间的上下文共享都与 Claude 一致。做完后，在桌面 app 里就能 @codex 写代码，和 @claude 一起用。

另外，M5a 审核时用户定了两条规则（`docs/client.md` v0.5），也在本卡里做：

- Claude 的 `file.change` 改为工具成功后才发；
- 两种 runtime 的 `extra_args` 按第 5 节的黑名单校验。

### 实现要点

**模块**

- 新建 `src/sebland/chat/codex.py`，放 App Server 的 JSON-RPC 读写、启动参数和事件映射，与 Claude 的 `chat/claude.py` 对应。
- `chat/runner.py` 去掉「还没有实现（M5b）」的分支，按 runtime 选 Claude 或 Codex。两边共用的步骤只保留一份：加锁、恢复前一个运行、拼上下文、`changed_files`、写终态。
- 最终的布局和依赖方向写进架构第 4 节。

**启动与握手**（第 5.2 节）

- 进程的 cwd 设为这次运行的工作目录。命令为 `<config.codex.bin> app-server --listen stdio:// -c 'approval_policy="never"' -c 'sandbox_mode="read-only"' [extra_args…]`，`-c` 的值作为单独的参数传，不经过 shell。
- 环境变量按架构第 7.8 节的白名单，加上 agent 的 `env_passthrough`，与 Claude 相同。超时用 `config.codex.timeout_s`。
- 进程组号和启动时间记进 `runs/<rid>/child.json`，格式同 M3、M5a。双向的 JSON-RPC 每行都写进 `raw.jsonl`，并标明方向；stderr 写 `stderr.log`，提示词写 `prompt.md`。
- 握手依次是：
  1. `initialize`，`capabilities.experimentalApi` 为 true；
  2. `initialized`；
  3. `skills/extraRoots/set`：传 `~/.sebland/agents/<名字>/skills`，agent 没有这个目录时传空数组，续接时也要设；
  4. `thread/start` 或 `thread/resume`：参数见第 5.2 节，两者都不传 `cwd`；
  5. 核对返回的 cwd 和沙箱；
  6. `turn/start`。
- 新开时，`thread/start` 返回之前还不知道会话编号。返回后，把 `thread.id` 记进 thread.json 的 `agents.<名字>.session`，`usage_base` 置 0，再出 `run.status`（running，带 `session`、`new_session`、`model`）。
- `turn/start` 成功返回后更新 `seen`（第 6.3 节，与 Claude 相同），并记下 `turn.id`，停止时要用。

**事件**：严格按第 9.4 节 Codex 的映射表。

- `message.agent` 取 phase 为 final_answer 的 agent 消息，没有时取最后一条。全文写 `reply.md`，超过 4000 字符时截断。
- `fileChange` 成功时按表出 `file.change`。路径不在工作目录的真实路径之下时，`outside` 为 true，同时出一条 `notice`。
- `tool.start` 的 input、`tool.end` 的 output 超过 4 KB 时截断，与 Claude 相同。

**用量**（第 9.4 节）

- 记下本轮最后一次 `thread/tokenUsage/updated` 里的 `tokenUsage.total`。本次用量 = total − `usage_base`，按字段相减，字段的对应见第 9.4 节。ChatGPT 登录不给金额，所以没有 `cost_usd`。
- done 和 failed 的运行收到过用量时，出 `usage`，并把 total 存为新的 `usage_base`。
- stopped 不出用量，也不更新基线。

**停止、结果和残留进程**（第 5.2 节、架构第 7.7 节）

- runner 收到停止请求时：
  - 已经 `turn/start` 的，发 `turn/interrupt {threadId, turnId}`。2 秒内收到 `turn/completed`，就关闭 stdin，等进程退出；收不到，就给进程组发 SIGTERM，之后按第 7.7 节处理。
  - 还在握手的，直接按第 7.7 节结束进程组。
- 正常结束时，关闭 stdin 后最多等 5 秒；进程还没退出，就按第 7.7 节结束进程组。
- 超时按停止的方式结束进程，但记为 failed，error 写「Codex 超时（N 秒）」。
- 关闭 stdin 或发 SIGTERM 之前，先用 `ps` 记下 App Server 的全部后代（pid 和启动时间）。App Server 退出后，对还在运行的后代逐个核对启动时间，再终止（D1、D6）。
- 结果：
  - 收到过停止请求的记为 stopped；
  - `turn/completed` 的 status 为 completed 时记为 done；
  - 其他情况都记为 failed，包括进程在 `turn/completed` 之前退出，即使退出码是 0。failed 的 error 取 turn 里的错误信息；没有时，写退出码和 stderr 的最后几行。
- 返回的 cwd 与工作目录的真实路径不同，或者沙箱与请求的不同：结束这次运行，记为 failed，error 写明预期的值和实际的值。

**服务端发来的请求**（第 5.2 节）

- 命令和文件改动的审批请求：用原来的 `id` 回复 `{"decision": "decline"}`，记进 denials，出一条 `notice`。
- 其他请求：回 JSON-RPC 错误，也出一条 `notice`。
- 方法名以 `codex app-server generate-json-schema --experimental` 导出的协议为准，在交接里列出处理了哪些。

**会话**

- 新开还是续接，规则与 Claude 相同（第 6.2 节）：第一次、reset 之后、配置哈希变了、换了工作模式时新开；后两种出 `notice`。
- 角色说明只在新开时作为 `developerInstructions` 传。
- 真实试跑要确认续接后角色说明仍然生效。不生效时，按第 5.2 节改为续接时也传，并在交接里写明。

**`extra_args` 的校验**（第 5 节 v0.5，用户 2026-12-10 决定用黑名单）

- 在 `chat/agents.py` 里按第 5 节的清单校验，Claude 和 Codex 各用各的清单。两边都拦以 `--dangerously-`、`--allow-dangerously-` 开头的参数，以及含 `danger-full-access` 的参数。
- `--x=y` 的写法按 `--x` 判断。Codex 的 `-c` 要看键，四种写法都要认出来。
- 保存时不合格的，返回 422 并指出是哪个参数。磁盘上的配置不合格时，运行直接记为 failed，不启动 CLI。

**Claude 的 `file.change`**（第 9.4 节 v0.5，用户 2026-12-10 决定）

- `tool_use` 时只记下路径、kind 和是否在工作目录之外。kind 必须在这时判断，因为工具执行后文件就已经存在了。
- 等到同一个 id 的 `tool_result` 出现、且 `is_error` 为假时，才出 `file.change`；在工作目录之外时，再出一条 `notice`。
- 出错、被拒绝、一直没有结果的，都不出。

**测试**

- 在 `tests/fakes/` 下新加一个假 App Server：
  - 用 stdio 收发 JSON-RPC，回放 D4 样本里服务端发出的通知和返回（编号可以改写）；
  - 把收到的每条消息，以及自己的 argv 和 cwd 记到文件里，供测试断言；
  - 用环境变量选场景，至少包括：正常完成；命令执行中被停止（收到 `turn/interrupt` 后，发 status 为 interrupted 的 `turn/completed`）；收到 `turn/interrupt` 后不回应；在 `turn/completed` 之前以退出码 0 退出；发审批请求和未知的请求；返回的 cwd 或沙箱不对；起一个不在自己进程组里、比自己活得久的后代进程；多轮之间 `tokenUsage.total` 累加，续接时先重放历史累计值。
- 测试里的 `codex` 指向这个假 App Server（例如用测试的 sebland 配置），不碰真实的 `codex` 和 `~/.codex`。
- `tests/test_m5a_serve.py` 只允许改两处，并在交接里列出：
  - 断言 Codex 运行失败的那两行（第 296–297 行），改为断言它正常完成；
  - Claude 的 `file.change` 时机改了之后，受影响的断言（如果有）相应调整。
- `tests/fakes/fake_claude_chat.py` 只能加新场景（例如被拒绝的 Write），已有场景的输出不变。
- `uv run pytest` 全套少于 75 秒。要等 2 秒的停止场景尽量少，可以合并到一条测试里。

**真实试跑**

- 用临时 Git 仓库（Codex 从没信任过的路径）、临时 `SEBLAND_HOME`、真实的 `codex`（用户当前的登录，ChatGPT 订阅）。
- 线程会出现在 Codex 的会话历史里（第 5 节，M4b D9，用户已经知道），但 `~/.codex/config.toml` 不能变。
- 具体步骤见验收的最后两条。

### 负责文件

- `src/sebland/chat/codex.py`（新建）、`src/sebland/chat/runner.py`、`src/sebland/chat/claude.py`、`src/sebland/chat/agents.py`；`src/sebland/chat/store.py`、`src/sebland/chat/context.py` 确实需要时可以改
- 测试：
  - `tests/test_m5b_*.py`（新建）；
  - `tests/fakes/` 下新加的假 App Server；
  - `tests/fakes/fake_claude_chat.py`：只加新场景；
  - `tests/test_m5a_serve.py`：只改「测试」一节允许的两处；
  - `tests/conftest.py`：只加新的 fixture。
- `README.md`：补充对话里 Codex agent 的说明，只写实际跑过的命令
- `docs/architecture.md` 第 4 节：加 `chat/codex.py` 和依赖方向
- 本卡：状态、待确认、交接

### 不要动

- `src/sebland/serve.py`、`src/sebland/chat/service.py`（M5c 在改）：需要改时，先写进「待确认」
- 流水线的 runner、适配器、验收和 git 操作（`runner.py`、`adapters/`、`verify.py`、`gitops.py`），以及 `taskops.py`：只调用，不改
- `desktop/`；`docs/client.md`（契约说不通时写进「待确认」，由 Claude 修改）
- `pyproject.toml`：不加依赖
- `~/.sebland`、`~/.claude`、`~/.codex` 里的任何文件（真实试跑时 Codex 自己写的会话历史除外）
- 永远不用跳过权限、关闭沙箱或跳过 hook 信任的参数（架构第 14 节）

### 验收

- [x] `uv run pytest` 全部通过，耗时少于 75 秒；结束后没有遗留的 serve、runner、假 CLI、假 App Server 进程，也没有假 App Server 起的后代进程。`git diff main...HEAD -- tests/` 只有新增的文件、`conftest.py` 里新加的 fixture、`fake_claude_chat.py` 里新加的场景，以及「测试」一节允许的 `test_m5a_serve.py` 的两处
- [x] 用假 App Server 回放 D4 样本：
  - argv 和进程的 cwd 符合第 5.2 节；
  - 收到的请求依次为 initialize（带 experimentalApi）、initialized、skills/extraRoots/set、thread/start、turn/start；
  - thread/start 和 thread/resume 都不带 `cwd`；
  - 事件、`reply.md`、run.json、`usage` 与第 9.4 节一致。
- [x] 续接与新开：
  - 第二次 @ 用 thread/resume，`threadId` 相同，不带 `developerInstructions`（除非试跑证明需要带），并重新设了 skills；
  - reset、配置哈希变化、切换成 worktree 之后，改用 thread/start，并出 `notice`；
  - 新开时 `usage_base` 为 0。
- [x] 用量：本次用量 = 本轮最后一次 total − 基线；done、failed 更新基线；stopped 不出用量、不更新基线，它的用量算进下一次运行
- [x] 停止：
  - 运行中的：停止后发了带 turnId 的 `turn/interrupt`，记为 stopped，进程组和后代都已清理；
  - App Server 不回应时，2 秒后发 SIGTERM；
  - 排队中的：停止后直接记为 stopped，没有 running；
  - 停止已结束的运行返回 409。
- [x] 失败：
  - 进程在 `turn/completed` 之前退出（退出码 0），记为 failed，error 带退出码和 stderr 的最后几行；
  - 返回的 cwd 或沙箱不对，记为 failed，进程已结束；
  - 超时记为 failed。
- [x] 服务端的请求：审批请求回 decline（`id` 相同），记进 denials 并出 `notice`；未知请求回 JSON-RPC 错误，并出 `notice`
- [x] 写锁跨 runtime：同一个工作目录里，Codex 和 Claude 的两个可写运行不重叠（用事件时间戳断言）；同时进行的只读运行不受影响
- [x] `extra_args`：
  - 第 5 节清单里的每一种写法，保存时都返回 422 并指出参数；
  - `-c features.plugins=false`、`--disable <FEATURE>` 这类允许的参数能保存，并传给 App Server；
  - 磁盘上不合格的配置，让运行记为 failed，CLI 没有启动。
- [x] Claude 的 `file.change`：被拒绝或出错的 Write 不出 `file.change`，也不出「工作目录之外」的 `notice`；成功写入的新文件，kind 为 create
- [x] 真实试跑（临时仓库、临时 `SEBLAND_HOME`、真实的 codex）：
  - **新开**：可写的 @codex 新开会话，改文件并跑测试，`changed_files` 正确，有 `file.change` 和 `usage`；
  - **续接**：第二次 @ 续接同一个线程，角色说明和 agent 的 skill 都仍然生效（在 `instructions.md` 和 `skills/` 里各放一条容易检查的要求，交接里写明怎么查的）；
  - **只读**：一个只读的 Codex agent 写不了文件；
  - **上下文**：先 @claude 再 @codex，Codex 的输入里有 Claude 的回复；
  - **停止**：在一条长命令执行时停止，3 秒内变成 stopped，`ps` 查不到残留；下一次 @ 仍接着同一个线程；
  - **全局配置**：试跑前后 `~/.codex/config.toml` 和 `~/.claude/settings.json` 的哈希都不变，特别是在可写的新开和续接之后；
  - **用量**：交接里列出每次运行的用量。
- [x] 用 `npm run dev` 接上本分支的服务（`SEBLAND_DESKTOP_BACKEND`）：从 @ 列表选 Codex agent 发消息，能看到实时的文字、命令和文件改动的卡片，并且能停止
- [x] README 只写实际跑过的命令；`git diff --stat main...HEAD` 只涉及负责文件

## 待确认

1. **Claude 的 `file.change` 时机**（契约修改）：M5a 审核发现，被拒绝的写入也会出「改了工作目录之外的文件」的提示。
   - **答复**（2026-12-10）：用户决定改成工具成功后才发，已写进 `docs/client.md` v0.5 第 9.4 节。
2. **`extra_args` 的校验**（契约修改）：`codex app-server` 接受 `--startup-sign-out` 等参数，M5a 只拦了关闭沙箱的参数。
   - **答复**（2026-12-10）：用户决定用黑名单，拦下危险的参数和 sebland 自己控制的参数，其余放行。已写进 `docs/client.md` v0.5 第 5 节。

### Claude 审核 `codex/m5b-codex-chat`（2026-12-10，审核时 HEAD 为 `f8db506`）

`codex/m5b-codex-chat` 从 `384cb13` 开始，用一个提交 `f8db506` 完成，只涉及负责文件。`tests/` 下除了新文件，只有 `conftest.py` 新加的两个 fixture、`fake_claude_chat.py` 新加的场景，以及 `test_m5a_serve.py` 里 Codex 的那一行断言。

- 在 worktree 里 `uv run pytest` 189 项通过（58.3 秒），没有遗留进程。与 M5c 一起合入 main 后重跑：195 项通过（64.5 秒）。重跑时在 PATH 最前面放了一个会记录调用的假 `codex`，整套测试都没有调用它，说明测试没有用到本机真实的 Codex。
- 合入后，用 M6b 的 `desktop/tests/http.test.ts` 接 main 上的真实服务：3 项通过，另外 4 项只适用于假服务，按设计跳过。
- 对照第 5、5.2、9.4 节看了代码：
  - 启动参数、握手顺序、thread/start 和 thread/resume 的参数都符合第 5.2 节：两者都不传 `cwd`，续接不传角色说明；返回的 cwd 或沙箱不符时结束运行。回放测试逐字段断言了这些请求。
  - `turn/started` 比 `turn/start` 的返回先到时，也能认出本轮；续接时重放的历史用量在本轮开始之前到达，不会算进来。
  - 停止：先发 `turn/interrupt`，2 秒内没有 `turn/completed` 就结束进程组；停止不会被误记为失败。命令开始时、停止前、关闭前都记下 App Server 的后代，退出后按启动时间核对，再终止。
  - 用量按 total − 基线计算；只有 done、failed 更新基线，新开会话的基线为 0。
  - `extra_args` 的黑名单符合 v0.5 第 5 节，`-c` 的四种写法都能认出；磁盘上不合格的配置会让运行失败，不启动 CLI。
  - Claude 的 `file.change` 等到成功的 `tool_result` 才发，kind 在 `tool_use` 时就判断好。
- 真实试跑：Claude 看了留在本机临时目录的 `raw.jsonl` 和对应的 Codex 会话记录，用来核实下面第 1 条。其余结论以交接为准：续接后角色说明和 skill 都生效，试跑前后两份全局设置的哈希不变。

**必须改**：无。

**发现与建议**：

1. **代码模式里的工具调用可能看不到**（第 9.4 节）：Codex 现在常用代码模式，先调用一个执行 JavaScript 的 `exec` 工具，再在代码里调用 `exec_command`、`apply_patch`。这些嵌套的调用，App Server 有时转成 `commandExecution`、`fileChange` 通知，有时完全不发。试跑中只读那一轮的 `touch` 和一次 `sleep` 都没有任何 item 通知，Codex 的会话记录里却有。协议里 thread/start 的 `experimentalRawEvents` 能发原始的 Responses 条目，但注明只供内部使用；单个进程加 `--disable code_mode_host` 也许能退回普通的命令工具。两者都没有实测。用户 2026-12-10 决定暂时接受，写进了 `docs/client.md` v0.6 第 9.4 节。改动统计和 diff 照常按 git 计算，不受影响。
2. **真实试跑在 `~/.claude/projects/` 留下了会话日志**：卡上「不要动」只给 Codex 的会话历史开了例外，却又要求先 @claude 再 @codex。这是卡写漏了，不是实现的问题。用户在 M5a 时同意过 Claude 写正常的会话历史；日志留在原处，用户需要时可以删掉。
3. **按测试名自动启用假 Codex 的 fixture**（低优先级）：卡只允许改 `test_m5a_serve.py` 的断言，所以 `conftest.py` 里加了一个 autouse 的 fixture，按测试名给那一条测试接上假 App Server。能用，但不容易发现。以后改到 `test_m5a_serve.py` 时，把它直接写进那条测试的参数，去掉 autouse。
4. **测试耗时**：合入后全套 64.5 秒，离 75 秒的上限不远了。以后的卡要么调高上限，要么先给慢的测试提速。

**结论**：通过。用户 2026-12-10 决定合入，main 快进到 `f8db506`，没有推送。

## 交接

- 开发分支为 `codex/m5b-codex-chat`，worktree 为 `/Users/xinjielin/.codex/worktrees/m5b-codex-chat/sebLand`，基线为 `384cb13`。本卡与代码位于同一个交付提交，等待验收合并。
- Codex 通过 App Server 启动或续接对话，写入双向 RPC 日志，转译文本、工具、文件和用量事件，支持中断及后代进程清理。收到命令开始事件时也登记已知后代，以便处理 App Server 提前退出的情况。App Server 在记录后代之前退出时，操作系统已重新托管的进程可能无法通过原父进程的 PID 识别。两种 runtime 共用对话锁、上下文、工作区改动统计和终态。保存时校验额外参数，磁盘配置违反黑名单时生成失败的运行记录。Claude 在成功的工具结果到达后发布文件改动。
- 按本机 `codex app-server generate-json-schema --experimental` 对照请求。实现了 `item/commandExecution/requestApproval` 和 `item/fileChange/requestApproval` 的 `decline`，其他服务端请求返回 JSON-RPC `-32601` 并发提示。
- `tests/test_m5a_serve.py` 只把末尾的 Codex 失败断言改成完成且无错误。原有 Claude 写入断言在新时机下仍通过。新测试覆盖 D4 回放、续接、基线、停止、失败、审批、跨 runtime 锁、非法参数和 Claude 写入结果。`uv run pytest` 共 189 个测试通过，用时 59.44 秒。结束后按进程命令扫描 serve、runner 和假 CLI，并检查本轮记录的 23 个假 App Server 与后代 PID，均未发现残留。暂存差异的空白检查通过，文件均在本卡范围内。
- 原生 Electron 使用 `SEBLAND_DESKTOP_BACKEND` 指向本分支的 `.venv/bin/sebland` 运行 `npm run dev`。临时 Git 仓库、临时数据目录和假 App Server 下，两次都从 @ 列表选中 Codex。第一轮在完成前看到流式文字，展开了命令和 `arithmetic.py` 的改动卡片。第二轮点「停止」，最终复测在 330 毫秒内显示「已停止」，正在执行的命令标记为「未完成」。复查本次启动的 Electron、serve、runner、假 App Server 和脱组后代均已退出。

### 真实试跑

macOS arm64，Codex CLI `0.174.0-alpha.17`，Claude Code `2.1.341`，使用真实登录、临时 Git 仓库和临时 `SEBLAND_HOME`。可写首轮修改了 `arithmetic.py`，单元测试通过，`changed_files` 与 `file.change` 均指出该文件。先让 Claude 回复独立标记，再次选择 Codex 后，Codex 沿用同一线程，并从本轮 prompt 收到 Claude 的标记。角色标记首次在续接时触发，专属 skill 也在续接时首次读取，回复包含两种标记。RPC 记录确认续接仍省略 `developerInstructions`，并重设了 skill 根目录。

只读轮次尝试在仓库内执行 `touch`，退出码为 1，返回 `Operation not permitted`，文件未生成。本次 CLI 用内置的 exec 桥执行，命令细节可在 Codex 本地会话记录里按调用 ID 查到。这次调用没有对应的 App Server `commandExecution` 通知。停止测试确认 `/bin/sleep 47` 正在运行后发出 `turn/interrupt`，三次均在 0.2 秒内进入 `stopped`。一次停止后续接确认线程编号相同。最终复查时，`ps` 找不到本次 App Server、命令及已记录的其他后代。

在试跑前、可写新开后、续接后、只读和停止测试后的检查点，两份全局配置的 SHA-256 均一致，Codex 为 `32f794a2…`，Claude 为 `9a28e775…`。这次真实 Claude 沿用了默认配置目录，并在 `~/.claude/projects/` 自动生成了试跑会话日志，超出了本卡只允许 Codex 自动写会话历史的例外。日志保留原处。真实试跑的逐轮记录在本机临时目录 `sebland-m5b-real.JY8bi3m6/trial-6f5526/result.json`。

| 运行 | 状态 | 输入（不含缓存读） | 缓存读 | 缓存写 | 输出 | 推理 | 折算美元 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Codex 可写首轮 | done | 17,630 | 77,056 | — | 292 | 0 | — |
| Claude 上下文 | done | 2 | 9,709 | 12,545 | 82 | 58 | 0.10395 |
| Codex 续接、角色与 skill | done | 1,396 | 47,104 | — | 257 | 34 | — |
| Codex 只读 | done | 8,257 | 37,888 | — | 148 | 0 | — |
| Codex 停止（第一次） | stopped | — | — | — | — | — | — |
| Codex 停止（第二次） | stopped | — | — | — | — | — | — |
| Codex 停止后续接 | done | 1,414 | 73,344 | — | 351 | 0 | — |
| Codex 停止（最终复验） | stopped | — | — | — | — | — | — |

Codex 的完成轮次使用 `gpt-6.2-sol`。表中停止后的续接用量包含前两次停止的轮次，由下一次同线程完成时的累计差值计算。
