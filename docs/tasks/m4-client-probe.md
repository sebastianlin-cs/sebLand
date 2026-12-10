# M4 客户端实测

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m4-probe` · `/Users/xinjielin/.codex/worktrees/m4-probe/sebLand`
- **依据**：`docs/client.md` 第 5、7、9、10 节中标〔实测〕的项；`docs/architecture.md` 第 7.8 节（环境变量白名单）、第 14 节（安全边界）
- **前置**：没有代码前置，可以和 M2 同时进行（负责文件不重叠）。Claude、Codex 两个 CLI 都已登录

## 派活

### 目标

做桌面客户端之前，先在本机确认 Claude Code、Codex 和 Electron 的真实行为：会话能否续接、实时输出是什么格式、每个 agent 的角色说明和 skills 能否单独加载、打包好的 app 能否找到命令。结论交给 Claude，用来把 `docs/client.md` 第 5、9 节定稿成接口契约。

本卡只做实测和记录，不写 `src/`、`tests/`、`desktop/` 的代码。

### 怎么测

- 在 `$TMPDIR` 下新建一次性的 git 仓库（一个小 Python 文件和一个测试）和一次性的 Electron 项目。不要用 sebLand 本身或用户的其他仓库。
- 用干净的环境运行 CLI（与 M1-0 相同，例如 `env -i HOME=… PATH=… USER=… LANG=…`），不继承当前 agent 会话的环境变量。
- **不改全局配置**：`~/.claude/`、`~/.codex/` 里的设置文件和已装的插件、skills 都不动，需要的东西一律通过每次运行的参数传入。开始和结束时各记录一次 `~/.claude/settings.json`、`~/.codex/config.toml` 的 `shasum`（文件不存在就写「不存在」）。
- **控制花费**：Claude 每次调用加 `--max-budget-usd 0.5`；只看格式的项用较便宜的模型（Claude 的 `--model sonnet` 或 `haiku`，Codex 的 `-m`）。交接里记录总花费。
- 永远不用 `--dangerously-skip-permissions`、`--dangerously-bypass-approvals-and-sandbox`、`danger-full-access` 和 `bypassPermissions` 模式。
- `npm install` 需要联网；如果沙箱挡住了网络，停下来请用户放行，不要绕过。

**A. Claude Code**

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| A1 | `claude -p --output-format stream-json --include-partial-messages`，提示词从 stdin 传入，任务里至少有一次工具调用 | 是否必须加 `--verbose`；事件类型和顺序；会话编号、最终回复、`is_error`、费用分别在哪个事件的哪个字段 |
| A2 | 第一次用 `--session-id <uuidgen 生成>`，第二次用 `--resume <同一编号>` 问「我上一句说了什么」 | 是否记得上文；续接后会话编号是否不变 |
| A3 | 在另一个目录（例如同一仓库的另一个 worktree）里 `--resume` | 能否续接；不能时的报错 |
| A4 | 用 `--append-system-prompt-file` 传入一段角色说明 | `-p` 下是否生效；`--resume` 时不再传，角色是否还在 |
| A5 | 做一个只含一个 skill 的插件目录，用 `--plugin-dir` 加载；再试 `--agents` + `--agent` 定义主 agent | 插件目录的最小结构（以官方文档为准）；skill 是否只在带参数的那次运行里出现（看 init 事件，或者直接问 agent）；两种方式哪种更适合「每个 agent 有自己的角色和 skills」 |
| A6 | `--permission-mode acceptEdits` 加 `--allowedTools`（读写文件、运行测试命令），让它修好一个失败的测试 | 无人值守时能否改文件并跑测试；调用清单之外的工具时会怎样（是否卡住，结果里怎么记录） |
| A7 | 运行中向它的进程组发 SIGTERM，再 `--resume` | 被停止的会话能否续接；已经产生的输出是否保留 |

**B. Codex**

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| B1 | `codex exec - --json -C <仓库> -s read-only`，任务里至少运行一条命令 | 事件类型和顺序；thread id、最终回复、token 用量分别在哪里 |
| B2 | `codex exec resume <thread id> -`，问「我上一句说了什么」 | 是否记得上文；`-C`、`-s`、`--json`、`-m`、`--output-schema` 哪些在续接时可用（先看 `codex exec resume --help` 再实测）；thread id 是否不变 |
| B3 | 在另一个目录里续接 | 能否续接；不能时的报错 |
| B4 | 不改全局配置和仓库，给单次运行加一段角色说明（从 `codex --help` 和官方文档里找 `-c` 能覆盖的配置项） | 用的是哪个配置项、是否生效；都不行时退回「拼在提示词开头」 |
| B5 | 给单次运行加载一个额外的 skill | Codex 从哪些位置加载 skills；能否只对一次运行生效，而不改全局配置和仓库；都不行时列出可选办法和各自的代价 |
| B6 | 运行中向它的进程组发 SIGTERM，再续接 | 被停止的会话能否续接 |

**C. 桌面壳**

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| C1 | 一次性的 Electron + Vite + React 项目：`npm run dev` 能打开窗口；打包出未签名的 .app，在本机打开 | 用了哪个打包工具（electron-forge 或 electron-builder，选一个并说明理由）；构建时间和 .app 大小；Gatekeeper 是否拦截、怎么放行 |
| C2 | 用 `open <路径>.app` 启动打包好的 app（经 LaunchServices，与从 Finder 打开相同），让主进程把 `PATH` 写进 `$TMPDIR` 里的文件；再试用 `$SHELL -ilc env` 读取登录 shell 的环境 | 这样启动时的 `PATH`；能否找到 `~/.local/bin` 里的 `claude`、`codex`、`sebland`；读取登录环境的耗时和注意事项 |
| C3 | 用 Python 标准库 `ThreadingHTTPServer` 写一个最小的流式推送服务（只放在 `$TMPDIR`），界面用 `fetch` 带 `Authorization` 头读取 | 能否逐条实时收到事件；关掉窗口后，服务端在下一次写入时能否发现连接已断；服务进程退出后界面上的表现 |

**样本**：A1、B1 的完整输出各保留一份，删去个人信息（邮箱、账号名、令牌）后放进 `docs/probes/m4/`，每份不超过 300 行，供定稿事件格式和以后做假 CLI 使用。

### 负责文件

- `docs/tasks/m4-client-probe.md`（本卡：状态、待确认、交接）
- `docs/probes/m4/`（新建：A1、B1 的输出样本，以及必要的说明）

### 不要动

- `src/`、`tests/`、`pyproject.toml`、`README.md`；不新建 `desktop/`（M6 再建）
- `docs/architecture.md`、`docs/client.md`：结论写在本卡的交接里，需要改设计的地方写进「待确认」，由 Claude 定稿
- 全局配置和已装的插件、skills（见「怎么测」）
- 一次性的仓库和 Electron 项目不提交

### 验收

- [x] A1–A7、B1–B6、C1–C3 在交接里都有结论：命令（去掉个人信息）、CLI 版本、结果、对 `docs/client.md` 的影响（照原设计 / 需要改哪里）。做不了的写明原因。
- [x] `docs/probes/m4/` 里有 A1、B1 的样本，各自至少包含一次工具调用和最后的结果事件；`grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m4/` 没有输出。
- [x] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m4/`。
- [x] 交接里记录的两个全局配置文件，开始和结束时的 `shasum` 一致。最终复核发现 Codex 配置哈希变化，详见交接；Claude 审核时再次复核，两个文件都已与开始时一致（见「待确认」中的审核结论）。
- [x] 交接里记录了总花费。

## 待确认

1. （Claude 起草时补充）`docs/client.md` 第 13 节第 1 条（桌面壳用 Electron）确认之前，C1–C3 先不做。如果改用 Tauri，C1 改为测 Tauri，并且要先安装 Rust。
   - **答复**（2026-12-09）：用户已确认用 Electron，C1–C3 照做。

2. 第 5、7 节需要更新会话契约。Claude 默认保留系统提示词，但续接时需要重新传入本次插件。Claude 和 Codex 都能按 ID 跨目录续接，工具目录切换行为见 A3、B3。请定稿时确定切换工作模式是否仍统一开新会话，以及 Codex 技能首版是否采用显式读取文件。
   - **答复**（2026-12-09，Claude）：切换工作模式仍统一开新会话（`docs/client.md` 第 7 节：两个 CLI 都能换目录续接，但 agent 记得的路径和 Codex 续接时默认的目录都指向旧目录，容易改错地方）。Codex 的 skills 由用户决定接入 App Server（第 5.2 节），细节交给 M4b 实测。

3. 第 9 节需要定稿 CLI 事件映射、权限拒绝、被停止运行的缺失终态、人为停止后的续接、累计费用字段和 SSE 断连处理，依据 A1、A6–A7、B1、B6 和 C3。第 10 节建议记下 C1 的本机启动及 Gatekeeper 评估差异，以及 C2 的 PATH 查找策略。
   - **答复**（2026-12-09，Claude）：已写进 `docs/client.md` v0.3。事件映射、权限拒绝和用量在第 9.4 节（Claude 的用量取 `model_usage_since_last_result`），被停止的运行和停止后续接在第 6.2、6.4 节，SSE 断连在第 9.5 节，C1、C2 在第 10 节。

### Claude 审核（2026-12-09，审核时 HEAD 为 `9d0326e`）

审核通过，5 条验收逐条复核：

- A1–A7、B1–B6、C1–C3 都写了命令、版本、结果和对 `docs/client.md` 的影响。两份样本逐行都是合法 JSON（32 行、7 行），都包含工具调用和最终结果；邮箱扫描没有输出，样本里的本机路径已换成 `/Users/example`。
- `git diff --stat main...codex/m4-probe` 只涉及本卡和 `docs/probes/m4/`。
- **全局配置**：审核时再次复核，`~/.claude/settings.json` 和 `~/.codex/config.toml` 的 `shasum` 都与开始时一致（`2c638ce…`、`f873ebe…`）。`config.toml` 中途那次变化发生在实测结束之后，22:12:28 又被写回原内容。来源仍未确认，但文件已与开始时完全一致，实测没有留下改动，这一条按满足处理。
- 实测结束后没有遗留的探测进程（只有 ChatGPT 应用自己的 app-server）。

第 2、3 条由 Claude 定稿 `docs/client.md` 时答复。用户授权由 Claude 合并：`codex/m4-probe` 已合入 main（`3e21ad5`）。

## 交接

- **分支与提交**：`codex/m4-probe`，worktree `/Users/xinjielin/.codex/worktrees/m4-probe/sebLand`，基线 `f458699`。本卡与脱敏样本在同一交付提交。
- **改动**：完成 A1–A7、B1–B6、C1–C3，保留 [两份脱敏 JSONL](../probes/m4/README.md)。CLI 使用临时 Git 仓库，桌面壳使用临时 Electron 项目。CLI 子进程只传基本环境白名单和本机登录所需的 HOME，各项调用和退出码见下表。
- **验证**：逐行解析 32 行 Claude 样本和 7 行 Codex 样本，核对工具调用、工具返回及最终结果，验收邮箱扫描无输出。`git diff --check` 通过，`git diff --stat main...HEAD` 只含本卡及 `docs/probes/m4/`。本轮交付为实测记录，行为检查使用一次性夹具和真实 CLI / Electron。

两份全局配置的 `shasum` 实测如下。

| 配置 | 开始 | 实测结束后首次检查 | 最终复核 |
| --- | --- | --- | --- |
| `~/.claude/settings.json` | `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e` | `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e` | `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e` |
| `~/.codex/config.toml` | `f873ebe6856c682d020ea4d743e59157447bb4da` | `f873ebe6856c682d020ea4d743e59157447bb4da` | `3bbf61226adf5c6652726906108cd966098b20a5` |

最后一个 Codex 探测在 21:59:58 结束。`config.toml` 的修改时间为 22:02:42（2026-12-09，纽约时间），晚于首次检查。新文件中未找到本任务 worktree 或探测目录的名称。实测脚本没有写入这两个设置文件的步骤，后续修改的来源未验证。保留现有配置和观测值，配置哈希验收项留空。

### A. Claude Code 2.1.341

以下调用均在临时目录，从 stdin 传入提示词。`C` 表示 `claude -p --model haiku --effort low --max-budget-usd 0.5 --strict-mcp-config --mcp-config '{"mcpServers":{}}' --no-chrome --output-format stream-json --include-partial-messages --verbose`。A1 另做一次省略 `--verbose` 的对照。`$SID` 等 UUID 由 `uuidgen` 生成。`init.model` 在这些调用中是 `claude-haiku-5-5`，本机 `plan` 实际由 `assistant.message.model` 和 `result.modelUsage` 显示为 `claude-sonnet-5-5`，`acceptEdits` 实际用 Haiku。界面报告用量时宜读取实际模型字段。

| 编号 | 命令和实测结果 | 对 `docs/client.md` 的影响 |
| --- | --- | --- |
| A1 | `C --permission-mode plan --tools Read --session-id "$SID"`。省略 `--verbose` 退出 **1**，stderr 为 `Error: When using --print, --output-format=stream-json requires --verbose`，stdout 空。有 `--verbose` 退出 **0**，`Read` 读取 `arithmetic.py`，返回 `M4_READ_VIOLET_128`。顺序见样本，主要是 `system/init` → `stream_event`（工具输入分片）及 `assistant.message.content[]` 的 `tool_use` → `user.message.content[]` 的 `tool_result` → `stream_event.event.delta` 的 `text_delta` 及完整 `assistant` 文本 → `result`（`subtype=success`）。另有 `system/status`、`rate_limit_event`。 | 第 5 节固定 `--verbose`。第 9 节从顶层 `session_id`（init 即有）取会话编号，从 `result.result` 取最终回复，从 `result.is_error`、`result.subtype` 和进程退出来确定最终状态。部分文本与完整文本应去重。工具调用与返回通过 `tool_use.id` / `tool_result.tool_use_id` 关联。费用在 `result.total_cost_usd`，还提供 `modelUsage` 和 `model_usage_since_last_result`。 |
| A2 | `C --permission-mode plan --tools '' --resume "$SID"` 续接 A1。退出 **0**，`system/init` 和 `result` 的 `session_id` 都相同，正确回忆第一条用户消息里的 `M4_CONTEXT_ORBIT_721`（A1 的最终回复没有此值）。 | 第 5 节沿用预分配 UUID 和 `--resume`。 |
| A3 | 用 A2 命令在同一临时 Git 仓库的第二个 worktree 运行，退出 **0**，会话编号与回忆均一致。再分别从第二个 worktree 及独立的临时非 Git 目录运行 `C --permission-mode plan --tools Read --resume "$SID"`，两次均退出 **0**、编号相同。`init.cwd` 指向各自启动目录，从各自的 `./where.txt` 读到不同的标记，同时记得原会话内容。 | 第 7 节修正「换目录就接不上」的假设。仍可由 sebland 固定会话目录，作为产品的工作区边界。CLI 已证明可能在新目录执行工具并保留原上下文。 |
| A4 | `C --permission-mode plan --tools '' --session-id "$ROLE_SID" --append-system-prompt-file "$PROBE/role.md"` 返回角色文件里的首个隐藏标记。`C --permission-mode plan --tools '' --resume "$ROLE_SID"` 省略角色文件后，第二个触发词仍返回从未出现在对话里的第二个隐藏标记。再次续接并加 `--system-prompt-snapshot off`，第三个触发词得不到对应的隐藏标记。三次退出均 **0**。 | 第 5 节沿用 `--append-system-prompt-file`。默认保存系统提示词，省略参数的续接仍沿用旧角色。要确定性地应用已编辑的角色，可以新开会话。官方也提供 `--system-prompt-snapshot off` 刷新提示词。 [Claude CLI 续接行为](https://code.claude.com/docs/en/cli-reference#system-prompt-flags-in-resumed-conversations) |
| A5 | `C --permission-mode plan --tools Skill --session-id "$PLUGIN_SID" --plugin-dir "$PROBE/plugin"`，在 `init.skills[]` 看到 `m4-probe:stamp`，真实 `Skill` 调用返回插件里的隐藏标记。插件根目录放 `skills/stamp/SKILL.md` 和 `.claude-plugin/plugin.json`（实测用了声明名称的 manifest，官方支持省略 manifest 并使用目录名）。同编号续接 `C --permission-mode plan --tools Skill --resume "$PLUGIN_SID"` 和新开 `C --permission-mode plan --tools Skill` 均省略插件参数，`init.skills[]` 均无该项，真实调用报 `Unknown skill: m4-probe:stamp`。续接仍记得插件曾返回的内容。`C --permission-mode plan --tools '' --agents "$PROBE/agents.json" --agent m4-role` 在 `init.agents[]` 列出自定义 agent 并执行其角色规则。四次均退出 **0**。 | 第 5 节可用追加提示词配置角色、用 `--plugin-dir` 配置技能。每次运行（含续接）都传插件目录。`--agents` 加 `--agent` 适合要指定主 agent 定义的场景。已执行技能的内容可能保留在会话历史中。 [Claude 插件目录结构](https://code.claude.com/docs/en/plugins/create#plugin-layout) |
| A6 | `C --permission-mode acceptEdits --tools Read,Edit,Bash --allowedTools 'Read,Edit,Bash(/usr/bin/python3 -B -m unittest -v)'`。`Read`、`Edit` 和精确测试命令均成功。外层独立跑 unittest 从 **1** 变为 **0**（1 项），只改了算术文件。额外的 `Bash` Python 打印命令直接返回 `This command requires approval`，对应 `tool_result.is_error=true` 和 `result.permission_denials[]`；CLI 约 5.8 秒结束，退出 **0**，`result.is_error=false`。对照用同一参数加 `--setting-sources project,local`，未列出的 `pwd` 仍执行，需要审批的 Python 命令仍被拒。 | 第 5 节可用 `acceptEdits` 和明确的测试规则实现无人值守。`--allowedTools` 预批准调用，CLI 仍可自动接受已有权限的操作。界面从工具结果和 `permission_denials` 单独呈现拒绝。观察到用户设置可给会话加额外目录，做严格目录约束时需另行审视设置来源和沙箱。 [Claude 权限规则](https://code.claude.com/docs/en/permissions) |
| A7 | `C --permission-mode plan --tools '' --session-id "$STOP_SID"` 写入已完成一轮。以 `C --permission-mode acceptEdits --tools Bash --allowedTools 'Bash(/bin/sleep 30)' --resume "$STOP_SID"` 开第二轮。父进程用 `start_new_session=True` 启动，收到助手文字及 `Bash` 调用后向独立进程组发 `SIGTERM`。CLI 退出 **143**，已读取的部分文字和工具事件保留，工具结果记下 `Exit code 137`，未收到终态 `result`。`C --permission-mode plan --tools '' --resume "$STOP_SID"` 退出 **0**，同一编号，正确回忆已完成和中断两轮的标记。 | 第 6、9 节由 sebland 记录「已停止」、持续落盘已收到的事件，并允许停后续接。已停止的进程可能没有最终结果或当轮费用事件。 |

### B. Codex CLI 0.174.0-alpha.17

CLI 调用用 stdin 输入，并传 `--ignore-user-config -m gpt-6.2-sol -c 'model_reasoning_effort="low"' -c 'approval_policy="never"'`（下表省略）。最先尝试的 `gpt-5.4-mini` 在本机 ChatGPT 登录方式下被拒，退出 **1**，没有用量事件。随后改用 GPT-6.2 Sol。`$P` 是 Codex 实测临时目录，`$TID` 来自 B1 的事件。

| 编号 | 命令和实测结果 | 对 `docs/client.md` 的影响 |
| --- | --- | --- |
| B1 | `codex exec - --json -C "$P/repo" -s read-only`，退出 **0**。`thread.started.thread_id` → `turn.started` → 一条进度 `item.completed`（`item.type=agent_message`）→ 同 `item.id` 的 `item.started` 和 `item.completed`（`command_execution`，完成项有 `aggregated_output`、`exit_code=0`，执行 `/bin/cat arithmetic.py`）→ 最后一个 `item.completed.item.text` → `turn.completed.usage`。该样本没有正文 delta，进度和最终文本都以完整消息发出。 | 第 5、9 节从 `thread.started` 抽取 ID、用 item ID 关联工具事件、把最后一个 `agent_message` 作为成功终态的最终回复，同时保留其它进度消息。直接读取 `usage`，处理 input/output、缓存和推理 token。续接时以线程累计值计算本轮差值。 |
| B2 | 先查 `codex exec resume --help`。`codex exec resume "$TID" - -C "$P/repo" --json` 或在 `resume` 后传 `-s read-only`，各退出 **2**（`unexpected argument`）。`codex exec -C "$P/repo" -s read-only resume "$TID" - --json -m gpt-6.2-sol --output-schema "$P/schema.json"` 退出 **0**。`pwd` 证实目录正确，ID 不变，记得 `CEDAR-CLOCK-482`，最终 `item.text` 是符合 schema 的 JSON 字符串。 | 第 5 节固定参数位置。`-C/-s` 放在 `exec` 和 `resume` 之间，`--json/-m/--output-schema` 可放在 `resume` 后。 [Codex CLI 命令参考](https://learn.chatgpt.com/docs/developer-commands?surface=cli) |
| B3 | 从第二个 worktree 直接 `codex exec resume "$TID" - --json -c 'sandbox_mode="read-only"'`，退出 **0**，ID 和上文保留，实际工具 `pwd` 仍是原 repo。改用 `codex exec -C "$P/other" -s read-only resume "$TID" - --json`，退出 **0**，同 ID，`pwd` 和临时标记文件证实工具切到明确指定的 worktree。 | 第 7 节区分调用进程目录和续接后工具目录。可保留切换模式时开新会话的产品规则，显式传入目标 `-C`。 |
| B4 | `codex exec - --json -s read-only -c 'developer_instructions="When the user says assess the probe, reply exactly ROLE-AMBER-COMET-713."'`，退出 **0** 并返回说明里的合成标记。无覆盖的新线程也退出 **0**，回复不含标记。`codex debug prompt-input` 检查到 CLI 开发者说明和临时仓库 `AGENTS.md` 同时生效。 | 第 5 节可通过每次运行的 `developer_instructions` 注入角色说明，按 TOML 规则编码字符串。 [Codex 配置参考](https://learn.chatgpt.com/docs/config-file/config-reference) |
| B5 | `codex debug prompt-input -c 'skills.config=[{path="/…/SKILL.md", enabled=true}]'` 退出 **0**，该设置未让外部路径进入发现列表；一次性 worktree 的 `.agents/skills` 对照可发现。`codex exec - --json -s read-only -c 'developer_instructions="…read and follow this … SKILL.md"'` 退出 **0**，工具真实读取外部文件并答出隐藏标记，省略该配置的新线程返回 `UNAVAILABLE`。另运行 `codex app-server --listen stdio:// -c 'approval_policy="never"' -c 'sandbox_mode="read-only"' -c 'sqlite_home="<temp>"'`。在 `initialize` 开启 `capabilities.experimentalApi` 后，`skills/extraRoots/set` 添加临时根目录，`skills/list` 从不可见变可见，临时 `thread/start` 和 `turn/start` 真正读取并执行技能，清空根目录后再查变为不可见。进程退出 **0**。 | 第 5 节列出官方发现来源（从当前目录到 repo 根的 `.agents/skills`、`~/.agents/skills`、`/etc/codex/skills`、内置和启用的插件）。CLI 可逐次显式读取受信任的绝对路径，代价是缺少原生发现和调用。把 skill 放进仓库会写用户项目且该作用域内可见。App Server 可以沿用同一登录并按进程隔离发现根，代价是接入实验性 RPC、管理进程和用另一套事件流。 [技能发现位置](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) [Codex App Server](https://learn.chatgpt.com/docs/app-server) |
| B6 | `codex exec - --json -s read-only`，已看到一个命令完成和 `/bin/sleep 25` 的 `item.started` 后，给独立进程组发送 `SIGTERM`。Python 观测返回码 **−15**，保留 6 行已输出事件，没有终态和用量。`codex exec resume "$STOP_TID" - --json -c 'sandbox_mode="read-only"'` 退出 **0**，ID 相同，答出中断轮的 `SILVER-HARBOR-655`。 | 第 6、9 节由 runner 记录「已停止」并持久化前缀事件。续接不依赖上一轮已经产生成功事件，续接后的用量可包含中断前已记录的消耗。 |

### C. Electron 桌面壳

macOS 26.7.3（25G342）arm64，Node 24.21.0、npm 11.19.0、Electron 45.7.0、Vite 8.4.2、React 19.3.1、electron-builder 26.18.0、Python 3.12.15。项目和证据均在临时目录，`$APP` 为试验打包的 `.app` 路径。

| 编号 | 命令和实测结果 | 对 `docs/client.md` 的影响 |
| --- | --- | --- |
| C1 | `npm install` 成功，`npm run dev` 退出 **0**，Vite 在 502 ms ready，窗口可见，React 加载。选 electron-builder，因为 `--mac dir --arm64 --publish never` 可直接生成 `.app`。`npm run package`（Vite build 加 builder，`mac.identity=null`、`notarize=false`）退出 **0**，2.41 秒，应用逻辑大小 258.2 MiB，磁盘占用 258.8 MiB。主可执行文件是链接器生成的 ad-hoc 签名，应用没有 Developer ID、资源签名或公证。无 quarantine 属性的本机构建产物通过 `open "$APP"` 打开，退出 **0**，无需放行。Gatekeeper 开启，显式 `spctl --assess --type execute --verbose=4 "$APP"` 退出 **1**。可信应用若遭拦截，Apple 提供「系统设置 → 隐私与安全性 → 仍要打开」的单应用入口（本次没有触发该流程）。 | 第 10 节保留本机构建和启动方案。分发时另测首次启动和签名公证。 [Apple Gatekeeper 指南](https://support.apple.com/en-us/102445) |
| C2 | `open "$APP"` 经 LaunchServices 启动，主进程记录的 `PATH` 是 `/usr/bin:/bin:/usr/sbin:/sbin`，三个命令均找不到。从该主进程执行 `/bin/zsh -ilc env`，退出 **0**，用时 21 ms，读取到以 `$HOME/.local/bin` 开头的 PATH，`claude`、`codex`、`sebland` 均解析到该目录。 | 第 10 节保留登录 shell 发现命令的步骤，设置超时并只提取 PATH。CLI 的启动环境继续按架构第 7.8 节白名单构建。 |
| C3 | `python3.12 verify_stream.py "$APP"` 退出 **0**。脚本分别启动临时 `ThreadingHTTPServer` 和 `open -n -W "$APP" --args --probe-stream-close`、`--probe-stream-exit`。带 `Authorization: Bearer <临时令牌>` 的同源 `fetch` 两轮各收到 3 条 SSE（其中一条跨两个 HTTP chunk），间隔 252–256 ms，发送到解析 0–1 ms。无令牌对照两轮均 HTTP **401**。仅关闭窗口且 Electron 仍在时，服务端下一次写入仍成功，第二次写入获 `BrokenPipeError`，距关窗 312 ms。另一轮服务端收到 SIGTERM 后返回 **−15**，Chromium 读取抛出 `TypeError: network error`，约 5 ms 后 React 显示 `disconnected`，窗口仍开着。 | 第 9 节保留授权 `fetch`。解析需跨 chunk 缓冲直到完整 SSE 帧，后端在后续写入或心跳时处理断连，前端从 EOF/读取异常得知断连并保留已收到的事件。 |

### 花费

- Claude 的 CLI 报告 **$0.22674078**。`total_cost_usd` 在续接时按同一 session 累计，汇总按 8 个 session 各取最后的累计值。A7 被停止的进程没有结果事件，续接的 `modelUsage` 补记了该轮 Haiku 的 **$0.00114404**，已包含在上述总值。
- Codex 本次使用 ChatGPT 登录，CLI 和 App Server 只报告用量，美元金额不可由输出核定。按 6 个 CLI 线程和 1 个 App Server 线程分别取末次累计用量，合计 **525,732 输入 token**（408,320 缓存命中）、**1,272 输出 token**（17 推理）。被停止的一轮没有终态用量事件，其已写入线程记录的用量包含在续接后的累计值中。Electron 测试没有模型费用。

### 未完成 / 下一步

由 Claude 据此定稿 `docs/client.md` 第 5、9 节，并同步第 7、10 节涉及的观测结论。用户确认后再起草 M5、M6 的卡。
