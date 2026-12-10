# M4b Codex App Server 实测

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m4b-app-server` · `/Users/xinjielin/.codex/worktrees/m4b-app-server/sebLand`
- **依据**：`docs/client.md` 第 2 节（agent 的个人设置、Codex 的对话运行），第 5.2、9.4 节中标〔M4b〕的项；`docs/architecture.md` 第 7.8 节（环境变量白名单）、第 14 节（安全边界）
- **前置**：没有代码前置，可以和 M3、M6 同时进行（负责文件不重叠）。Codex 已用 ChatGPT 账号登录

## 派活

### 目标

用户决定对话里的 Codex agent 通过 Codex App Server 运行，以便按 agent 加载 skills（2026-12-09）。M4 的 B5 只验证了 App Server 能加一个 skills 根目录并跑完一轮。本卡把对话运行还要用到的行为在本机测清楚，结论交给 Claude 补进 `docs/client.md` 第 5.2、9.4 节，M5 据此实现 Codex 适配器。

本卡只做实测和记录，不写 `src/`、`tests/`、`desktop/` 的代码。

### 怎么测

- 在 `$TMPDIR` 下新建一次性的 git 仓库（一个小 Python 文件和一个测试）。不要用 sebLand 本身或用户的其他仓库。
- 用干净的环境启动（与 M4 相同，例如 `env -i HOME=… PATH=… USER=… LANG=…`），不继承当前 agent 会话的环境变量。
- **沿用个人设置**：不加 `--ignore-user-config`，也不改 `CODEX_HOME`。用户已决定 agent 沿用个人设置，实测要在这个前提下进行。
- **不改全局配置**：`~/.claude/`、`~/.codex/` 里的设置文件、插件和 skills 都不动。开始和结束时各记录一次 `~/.claude/settings.json`、`~/.codex/config.toml` 的 `shasum`。
- 先看 `codex app-server --help` 和官方文档，确认方法名和参数，再实测；如果 CLI 能导出协议的 schema，也导出来对照。
- 审批策略用 never，沙箱只用 read-only 或 workspace-write。永远不用 `--dangerously-bypass-approvals-and-sandbox` 和 `danger-full-access`。
- 用户的 ChatGPT 应用也在运行自己的 app-server 进程，不要碰它。
- 模型用个人设置里的默认值；只看格式的项可以用 `-c` 指定较便宜的模型。交接里记录用量。

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| D1 | `codex app-server --listen stdio://` 启动，发 `initialize`（打开 `capabilities.experimentalApi`） | 从启动到 initialize 返回的耗时（连续测 3 次）；沿用个人设置时，是否会启动配置里的 MCP 服务器、加载插件，对耗时有多大影响；进程退出后有没有遗留子进程 |
| D2 | `skills/extraRoots/set` 加一个临时 skills 目录，用 `skills/list` 确认 | 方法和参数；设置是否只在这个进程里有效（新进程里看不到）；`config.toml` 的 `shasum` 是否不变 |
| D3 | `thread/start`：工作目录、沙箱（read-only、workspace-write）、审批策略、模型、开发者说明 | 各参数的名字和写法；开发者说明是否生效；workspace-write 下能否改文件、跑测试，能否写工作目录之外的文件 |
| D4 | `turn/start` 跑一轮，至少有一次命令执行和一次文件改动 | 通知的种类、顺序和字段：文字增量、完整的 agent 消息、命令和文件改动的开始与完成、本轮结束、用量（是本轮的还是整个线程累计的）。保留样本（见下） |
| D5 | 跨进程续接：进程 A 建线程、跑一轮后退出；新进程 B 用同一个 thread id 调 `thread/resume`，问上文 | 能否续接、上文是否保留；续接时需不需要、能不能再指定工作目录和沙箱；skills 根目录要不要重新设置 |
| D6 | 停止：一轮里命令还在运行时发 `turn/interrupt`；另一轮直接向进程组发 SIGTERM；两种都再续接 | 两种方式各自的通知、退出码和残留进程；续接是否可用，是否记得被中断的那一轮 |
| D7 | 审批：审批策略为 never 时，让模型尝试需要提权的操作（在 `$TMPDIR` 里、仓库之外写一个文件；用 curl 访问一个公开网址） | 会不会收到服务端发来的审批请求；如果会，客户端怎么拒绝 |
| D8 | 个人设置里的插件和 MCP：线程里能用哪些工具 | computer-use、浏览器类插件和 MCP 服务器的工具是否出现、是否需要审批。**只看是否出现，不实际调用任何插件或 MCP 工具** |
| D9 | 与 Codex 应用并存：Codex 应用开着时完成上面各项 | 有没有锁冲突或报错；sebland 建的线程会不会出现在 Codex 应用的历史列表里 |
| D10 | 后备：`codex exec resume <D5 的 thread id>` | `codex exec` 能否接着 App Server 建的线程（App Server 不可行时可以退回 exec） |

**样本**：D4 的完整 JSON-RPC 往来（两个方向都要）保留一份，删去个人信息（邮箱、账号名、令牌）后放进 `docs/probes/m4b/`，不超过 300 行，供 M5 做映射和假 CLI 使用。

### 负责文件

- `docs/tasks/m4b-codex-app-server.md`（本卡：状态、待确认、交接）
- `docs/probes/m4b/`（新建：D4 的样本，以及必要的说明）

### 不要动

- `src/`、`tests/`、`pyproject.toml`、`README.md`；不新建 `desktop/`
- `docs/architecture.md`、`docs/client.md`：结论写在本卡的交接里，需要改设计的地方写进「待确认」，由 Claude 定稿
- 全局配置和已装的插件、skills（见「怎么测」）；ChatGPT 应用自己的进程
- 一次性的仓库不提交

### 验收

- [x] D1–D10 在交接里都有结论：命令或方法（去掉个人信息）、Codex 版本、结果、对 `docs/client.md` 第 5.2、9.4 节的影响。做不了的写明原因。
- [x] `docs/probes/m4b/` 里有 D4 的样本，包含至少一次命令执行、一次文件改动和本轮结束；`grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m4b/` 没有输出。
- [x] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m4b/`。
- [x] 交接里记录的两个全局配置文件，开始和结束时的 `shasum` 一致；不一致时写明发现的时间和可能的来源。
- [x] 实测结束后没有遗留的 app-server 或测试进程（ChatGPT 应用自己的进程除外）。
- [x] 交接里记录了用量。

## 待确认

1. **第 5.2 节需避免 App Server 自动写全局信任。** 对未配置信任的 Git 仓库，显式 `thread/start.cwd` 加上有效可写权限触发信任持久化。D3 补测可把目标目录传给子进程启动器，并省略 `thread/start.cwd`，随后核验服务返回的工作目录和沙箱；本机实测此方法可以写工作区并跑测试，同时保持配置哈希。请定稿时明确首次启动的 `cwd` 位置及续接的显式覆盖规则。 [同版本信任逻辑](https://github.com/openai/codex/blob/rust-v0.174.0-alpha.17/codex-rs/app-server/src/request_processors/thread_processor.rs#L1436-L1509)
2. **第 5.2 节需明确可写范围和工具边界。** `workspace-write` 可继承个人设置中的额外写入根及默认临时目录权限。D7 给出了收紧工作区和网络的实测参数。个人插件可以暴露独立工具，工具清单只能确认入口存在。D9 证实正常持久化的线程也出现在 Codex 桌面历史中。
3. **第 9.4 节需补齐通知、停止和用量映射。** 区分部分文本、完整进度消息与最终回复，按 `item.id` 配对工具；停止可能缺少工具终态乃至整轮终态。`tokenUsage.total` 是线程累计，`last` 是最末模型请求，不能把一次 `last` 当作整轮。D7 有失败的工具调用未生成结构化完成项，拒绝展示要以实际收到的证据为准。

### Claude 审核 `codex/m4b-app-server`（2026-12-10，审核时 HEAD 为 `b9888e1`）

`codex/m4b-app-server` 从 `99792a5` 开始，用一个提交 `b9888e1` 完成。6 条验收逐条核对：

- D1–D10 都有结论，每条都写了对第 5.2、9.4 节的影响。
- 样本 100 行，逐行解析都是合法的 JSON，有双向握手、两次命令执行、一次文件改动和 `turn/completed`；邮箱扫描没有输出。
- `git diff --stat main...HEAD` 只有本卡和 `docs/probes/m4b/`。
- `~/.codex/config.toml` 的哈希变了，交接写明了时间和来源：App Server 给两个临时仓库写了信任记录。Claude 另外查了同版本的源码（`thread_processor.rs` 的 `thread_start_task`）：只有请求显式带 `cwd`、这个仓库还没有信任记录、不是无项目的配置、而且有效权限能写这个目录时才会写；不传 `cwd` 时不写。这与 Codex 的补测一致。
- 没有遗留的 app-server 或测试进程；用量已记录。

**必须改**：无。

**「待确认」的答复**（Claude 定稿，写进了 `docs/client.md` v0.4）：

1. **启动的 cwd**：App Server 以工作目录作为进程的 cwd 启动，thread/start、thread/resume 都不传 `cwd`；沙箱和审批策略在两者里都显式传，再核对返回值（第 5.2 节）。M5b 的验收要在没有信任记录的仓库里实测：可写的新开和续接前后，`config.toml` 的哈希都不变。
2. **可写范围和工具边界**：`workspace-write` 沿用个人设置（`$TMPDIR` 和额外的可写目录），与「沿用个人设置」的决定一致，不用 D7 的收紧参数；写到工作目录之外的改动在对话里标出。插件和 MCP 由用户决定全部沿用（2026-12-10），单个 agent 可以用 `extra_args` 关掉。线程会出现在 Codex 桌面版的历史里，写进了第 5 节。
3. **通知、停止和用量**：第 9.4 节加了 Codex 的映射表：文字按 `itemId`、工具按 `item.id` 配对，phase 为 final_answer 的是最终回复；没有结束事件的工具调用，服务端不补，界面显示「未完成」；没有 `turn/completed` 就不算成功，即使退出码是 0；用量 = 本轮最后一次 `total` − 基线，基线记在 thread.json，被停止的运行不更新基线。

**全局配置**：两条临时信任记录经用户同意，2026-12-10 由 Claude 删除（先备份为 `~/.codex/config.toml.bak-sebland-20261210`）。删除后 `config.toml` 的哈希回到实测前的 `f873ebe…`。

**结论**：通过。用户 2026-12-10 决定合入，合并提交 `8906fb3`，没有推送。

## 交接

- **分支与提交**：`codex/m4b-app-server`，worktree `/Users/xinjielin/.codex/worktrees/m4b-app-server/sebLand`，基线 `99792a5`。本卡与双向样本在同一个交付提交。
- **改动**：D1–D10 全部实测，附 [D4 双向 JSON-RPC 样本](../probes/m4b/README.md)。实验脚本、Git 仓库和原始日志留在临时目录。
- **验证**：样本 100 行，逐行解析并对照原始帧，验证双向握手、工具配对、一次文件修改和轮次结束。邮箱扫描无匹配。`git diff --check` 通过，`git diff --stat main...HEAD` 只涉及本卡及 `docs/probes/m4b/`。独立 unittest 在 D4 改动前退出 1，改动后退出 0；省略 RPC `cwd` 的补测外层 unittest 也退出 0。临时进程按 PID、进程组和已观测后代复查无残留。

### 环境与配置哈希

macOS arm64，**Codex CLI `0.174.0-alpha.17`**。确认了 `codex app-server --help`，用 `codex app-server generate-json-schema --experimental --out "$TMP/schema"` 导出协议并对照参数。调用用干净环境，只传基本白名单，保留正常 HOME 和个人设置，无 `CODEX_HOME` 覆盖。下文 `S` 表示 `codex app-server --listen stdio:// -c 'approval_policy="never"' -c 'sandbox_mode="read-only"'`，写权限通过请求显式设置。每个连接先发 `initialize`（`clientInfo` 加 `capabilities.experimentalApi=true`）并在成功后发 `initialized`。默认模型为 `gpt-6.2-sol`，D3 两个边界对照显式用同一模型及 `model_reasoning_effort="low"`。 [App Server 官方协议](https://learn.chatgpt.com/docs/app-server)

| 配置 | 开始（22:36:50） | 结束复核（22:44:15） |
| --- | --- | --- |
| `~/.claude/settings.json` | `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e` | `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e` |
| `~/.codex/config.toml` | `f873ebe6856c682d020ea4d743e59157447bb4da` | `ebf9cbb4f61c2e3aa50b1f7c390b1abf723ef5e3` |

2026-12-09 纽约时间，Codex 配置先在 22:38:41 变化至 `597cb82e66ecf15dca43f34640d83ccacaa687bb`，再在 22:39:13 变为表中的结束值。检查到两个临时测试仓库的 `projects.<path>.trust_level="trusted"` 条目，分别对应 D3–D5 和 D6–D7 的夹具；开发 worktree 未入表。同版本源码和时间吻合，来源为使用显式 `cwd` 创建可写线程时的 App Server 自动授信。脚本没有直接编辑配置，观察到的两条记录保留原样。D2 的独立对照始末哈希一致，D3 省略 RPC `cwd` 的补测在进程启动、线程创建、完成一轮和退出后均保持其起始哈希。 [同版本信任逻辑](https://github.com/openai/codex/blob/rust-v0.174.0-alpha.17/codex-rs/app-server/src/request_processors/thread_processor.rs#L1436-L1509)

### D1–D10 实测

| 编号 | 命令、方法与结果 | 对第 5.2、9.4 节的影响 |
| --- | --- | --- |
| D1 | 三次冷启 `S` 到 `initialize` 回包为 **35.6 / 74.8 / 71.4 ms**。发 `initialized` 后等待 300 ms，未看到子进程或 MCP 启动通知。`thread/start` 回包为 **92.2 / 88.1 / 85.1 ms**；MCP 在建线程后异步启动，`node_repl` 241–299 ms、`cua_repl` 240–301 ms、`codex_apps` 656–804 ms 就绪，`aws-mcp` 1435–1553 ms 启动失败，线程继续可用。命令级对照加 `-c features.plugins=false -c mcp_servers.node_repl.enabled=false -c mcp_servers.aws-mcp.enabled=false`，三次握手 36.3 / 155.5 / 83.6 ms，线程回包 75.1 / 74.4 / 73.6 ms，`codex_apps` 仍异步就绪（667–941 ms）。六次关闭 stdin 后均退出 0，稍后检查无子进程残留。 | 握手、线程回包及 MCP 就绪各有独立时序。本机样本只观察到线程回包中位数由 88.1 降为 74.4 ms；握手没有稳定改善。可根据 `mcpServer/startupStatus/updated` 展示工具就绪或失败。正常退出后要复查短暂存活的子进程。 |
| D2 | 对进程 A 发 `skills/extraRoots/set {extraRoots:["<临时根>"]}` 返回 `{}`，`skills/list {cwds:["<repo>"],forceReload:true}` 新增合成技能。并行的进程 B 查不到。加入后直接关闭 A，再开 C 仍查不到。另一次在 A 设置空数组也可清空，配置哈希在这组调用前后一致，进程均退出 0。 | 每个 agent 以独立进程加载根目录，续接前重设。 |
| D3 | `thread/start {cwd,sandbox:"workspace-write",approvalPolicy:"never",developerInstructions,ephemeral:false}` 的回复含 `thread.id`、`cwd`、`model`、`approvalPolicy`、有效 `sandbox`。本机 `model` 可省略，显式 `model:"gpt-6.2-sol"` 的对照也成功。D4 读写与测试成功，最终回复带只有 `developerInstructions` 定义的合成标记。另在 `sandbox:"read-only"` 尝试在 repo 内 `touch`，文件未产生；同样的测试在 `workspace-write` 下成功写入仓库外、同一临时目录中的文件。返回的 `workspaceWrite` 允许 TMPDIR，且沿用了一个额外的个人可写目录。补测用新 Git repo 作为 `S` 的进程 cwd，省略 `thread/start.cwd`，响应 cwd 正确；将 D7 的 `sandboxPolicy` 传给 `turn/start` 后仍能改文件和跑测试。进程均退出 0，补测全程哈希一致。 | `sandbox` 用 `read-only` / `workspace-write` 字符串，`approvalPolicy` 用 `never`，角色用 `developerInstructions`，模型可从反馈确认。启动时先核对有效 `cwd`、沙箱和写入根。省略启动 RPC 的 cwd 可避免隐式持久化信任。 |
| D4 | `turn/start {threadId,input:[{type:"text",text:"…",text_elements:[]}]}` 发起一轮。观测 `turn/started`，`item/started` 的 `userMessage` 和 `agentMessage`，`item/agentMessage/delta {threadId,turnId,itemId,delta}`，再收到 `item/completed {item}` 的完整 `agentMessage.text`，本次依次带 `phase=commentary` 和 `phase=final_answer`。命令 `cat`、`unittest` 以 `commandExecution` 完成，带 `command`、`cwd`、`status`、`exitCode`、`aggregatedOutput`；补丁以 `fileChange` 完成，带 `status` 及 `changes[]`（`path`、`kind.type=update`、`diff`）。观察到 `turn/diff/updated`，最终 `turn/completed.params.turn.status=completed`。进程退出 0，样本有 4 次用量通知。 | 按 `threadId/turnId/itemId` 归属文本，按 `item.id` 配对工具。用 `phase=final_answer` 标识最终回复，缺省时结合最后一条完整 agent 消息。任务完成状态取 `turn/completed`。以成功的 `fileChange` 记录文件改动，结合工作区差异补充。用量取最终累计快照与运行前基线的差值。 |
| D5 | D4 进程关闭后，新 `S` 用 `thread/resume {threadId,excludeTurns:true}`，同 ID 且正确回忆最初合成短语。在这个进程里 cwd 是原 repo，沙箱成了启动器的 `read-only`，原轮的 `workspace-write` 没有沿用。`skills/list` 先无合成技能，重设根目录后重新出现。第三个 `S` 用 `thread/resume {threadId,excludeTurns:true,cwd:"<另一 worktree>",sandbox:"read-only",approvalPolicy:"never"}`，响应 cwd 和实际 `pwd` 都是目标 worktree，读取其独有标记并复述原上下文，仍是原 ID。两个续接退出均为 0。 | `threadId` 足以恢复对话。运行时按任务显式解决 cwd、沙箱、审批和角色参数，核对有效返回；临时技能根按进程重新注入。 |
| D6 | 两种方式均在 `item/started` 后用 `ps` 确认该轮的 `/bin/sleep 40` 已在运行。`turn/interrupt {threadId,turnId}` 返回 `{}`，收到线程 idle 及约 **22.3 ms** 后 `turn/completed`（`interrupted`），活跃命令没有 `item/completed`。终态发出时 sleep 短暂可见，关闭 stdin 并回收后消失，退出 0。另一次 `killpg(SIGTERM)` 约 **44.5 ms** 到 stdout EOF，退出也为 **0**，无工具完成及 `turn/completed`，该 sleep 已消失。两种方式均可用新进程 `thread/resume`（显式 cwd 和只读沙箱），准确回忆被中断轮的标记，续接退出 0。 | 保留 2 秒后升级到 SIGTERM 的设计。已收到停止请求时由 runner 归类 stopped，关闭无完成项的活跃工具。没有轮次终态时不能凭退出 0 报成功。进程组清理要核对已知后代，因为部分子进程另有进程组。 |
| D7 | `turn/start` 明确传 `sandboxPolicy:{type:"workspaceWrite",writableRoots:[],networkAccess:false,excludeTmpdirEnvVar:true,excludeSlashTmp:true}` 并用 `approvalPolicy:"never"`。仓库外的目标也在同一临时夹具中，`touch` 退出 1（`Operation not permitted`），文件未生成；`curl -q -sS -I --max-time 5 https://example.com/` 退出 6（无法解析，未连通）。本次没有反向审批请求。curl 对应 `failed` 工具项；touch 没有结构化完成项，从本轮 rollout 核实实际执行结果。`turn/completed` 为 `completed`，进程退出 0。 | 工具失败和轮次成功状态要分别记录。客户端看到反向审批请求时用原 `id` 回复 `result:{decision:"decline"}`（命令/文件类，协议对照，实测未触发）。`never` 本身不能收紧已经允许的 TMPDIR 写入。 [审批协议](https://learn.chatgpt.com/docs/app-server#command-execution-approvals) |
| D8 | `plugin/installed {cwds:[repo]}`、`plugin/read` 看到了 Browser、Chrome、Computer Use 插件的入口 skills：`browser:control-in-app-browser`、`chrome:control-chrome`、`computer-use:computer-use`。`mcpServerStatus/list`（`detail:"toolsAndAuthOnly"`）观察到 `cua_repl` 的 `js/js_reset/turn_ended`、`node_repl` 的 4 个工具、`codex_apps` 的 582 个工具、启动失败的 `aws-mcp` 为 0。`config/read` 确认 `never` 与 `read-only`，工具元数据未说明调用级审批。只查清单，未调用插件或 MCP 工具。 | 个人插件与 MCP 配置会影响可见工具。实际调用是否审批及各插件工具边界没有在本卡试验。工具发现与 Git 工作区沙箱是两个配置面。 |
| D9 | ChatGPT 桌面版 `26.1201.41126`（33981）及其内置 App Server 全程运行，前后 PID 和启动时间一致。独立进程完成实测，未观察到锁冲突。桌面只读 `list_threads {mode:"history",source:"codex"}` 首页命中 D4 的精确 thread ID，`read_thread` 确认同一聊天的轮次为 completed。 | 正常持久化的 App Server 聊天在 Codex 桌面历史中也可见。项目内事件和本地 Codex 聊天都可能保留对话。 |
| D10 | `codex exec -C "<repo>" -s read-only resume "$TID" - --json -c 'approval_policy="never"'`，stdin 要求回忆 D4 和 D5 的两个合成标记。退出 0，`thread.started.thread_id` 相同，最后回复两个标记均正确，`turn.completed.usage` 返回累计用量。 | `exec` 可以继续 App Server 的非临时线程，作后备时沿用已有 thread ID。技能加载仍需单独定稿。 |

### 用量

- D4 的 `thread/tokenUsage/updated.params.tokenUsage` 含 `total` 和 `last`，且同一轮收到四次。首轮最终 `total` 为 94,122 输入、76,544 缓存命中、256 输出；最后一次 `last` 为 23,734 输入、23,424 缓存命中、26 输出。D5 跨进程续接后，第一次续接最终累计为 118,120 输入、336 输出，差值对应这次续接；有些历史用量在恢复时重放。每轮采用最后累计快照减去启动基线，可防止重复。`turn/completed` 附带的轮次没有单独的用量字段。
- 全轮实验以 9 个不同线程的最后累计值汇总（D10 与 D4、D5 共用线程，D6 的两次检测对照包含在内），共 **888,291 输入 token**（779,136 缓存命中）、**2,953 输出 token**（663 推理）。这是 CLI 报告口径，ChatGPT 登录没有给出美元用量。

### 未完成 / 下一步

交给 Claude 补齐 `docs/client.md` 第 5.2、9.4 节，尤其是启动 cwd、实际沙箱、停止归因和用量差值，再由 M5 实现。全局配置观察已记录，临时仓库的两条信任记录仍在本机。
