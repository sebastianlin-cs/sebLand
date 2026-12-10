# sebLand 客户端与多 agent 协作设计

版本 0.7 · 2026-12-10 · 状态：**接口已定稿**。第 9 节是 M5（本地服务）和 M6（桌面客户端）共同遵守的契约。v0.4 按 M4b 实测补齐了 Codex 的对话运行（第 5.2、9.4 节），按用户决定改了 @ 的规则（第 6.1、9.3 节）。v0.5 按 M5a 的审核和用户决定，把 Claude 的 `file.change` 改为工具成功后才发（第 9.4 节），并定了 `extra_args` 的校验规则（第 5 节）。v0.6 按 M5b 的真实试跑，注明了 Codex 代码模式里有些工具调用没有通知（第 9.4 节）。v0.7 按用户决定，中控用 DeepSeek，并定了中控启用后的消息分配、信息传递、提交与合并和读文件的规则（第 2、6.1、6.3、7、8、9.3 节）

本文设计 sebLand 的下一阶段：一个本地桌面客户端，用对话的方式指挥多个 agent 协作。命令行、任务流水线、状态文件等核心部分仍以 `docs/architecture.md` 为准，本文只描述在它之上新增的部分。

- M4 的实测记录见 `docs/tasks/m4-client-probe.md`，CLI 输出样本在 `docs/probes/m4/`。文中「A1」「B5」「C3」等编号指那张卡里的实测项。
- 已确认的决定同步写进 `docs/architecture.md` 第 2 节「已定决策」表；接口契约的修改规则与 `AGENTS.md` 相同。

## 1. 目标

1. **桌面客户端**：左侧选择项目和会话，中间是对话工作区，用 `@` 调用不同的 agent。
2. **agent 各有分工**：每个 agent 都是「一个 CLI（Claude Code、Codex，以后可以加 Gemini 等）+ 自己的角色说明和 skills + 权限设置」。被 @ 时，在当前项目目录里打开（或接着上次的）CLI 会话完成任务，过程实时显示在对话里。
3. **中控 agent**：通过 LLM API 理解你的需求，把任务拆开分给各个 agent，盯进度、汇总结果，需要你决定时停下来问你。用 DeepSeek 的 API（第 8.3 节）。
4. **先做好本机协作**：手机接续延后（见第 11 节）。

**本阶段不做**：多用户和云端同步；自动合并或 push；Windows/Linux；应用签名和对外分发（只在本机构建、自己用）。

## 2. 已定决定

| 项 | 决定 | 状态 |
| --- | --- | --- |
| 客户端形态 | 桌面 app | 用户已确认（2026-12-09） |
| 桌面壳 | Electron（见第 3 节） | 用户已确认（2026-12-09） |
| 前端技术 | React + Vite，用 TypeScript | 用户已确认（2026-12-09） |
| 前端由谁实现 | Codex（与后端各开一个会话并行） | 用户已确认（2026-12-09） |
| 工作目录 | 默认直接在项目目录工作，会话可以切换成独立 worktree；同一目录同一时间只有一个可写运行（第 7 节） | 用户已确认（2026-12-09） |
| 提交 | 对话模式下 sebland 不自动提交：改动由你在界面上看过 diff 后提交，或者交给具体的 agent 去提交、合并；中控自己不做 git 操作（第 7 节） | 用户已确认（2026-12-09；交给 agent 2026-12-10） |
| @ 多个 agent | 中控启用前，并行执行，可写的 agent 排队；启用后，只选一个 agent 时直接发给它，选了两个及以上或者没选时交给中控（第 6.1、7、9.3 节） | 用户已确认（2026-12-09；启用后的规则 2026-12-10） |
| 中控的模型 | DeepSeek 的 `deepseek-v4-pro`，走 OpenAI 兼容的 Chat Completions 接口；M7 完成前不启用中控，没有 @ 的消息发给上一个回复你的 agent（第 6.1、8 节） | 用户已确认（2026-12-10） |
| 手机接续 | 延后，先做本机协作 | 用户已确认（2026-12-09） |
| 里程碑顺序 | M2、M3 照原计划；M4 只做实测，与 M2 同时进行（第 12 节） | 用户已确认（2026-12-09） |
| agent 的个人设置 | 沿用你本机 CLI 的个人设置：Claude 的设置、插件和 MCP，Codex 的 `config.toml`；agent 之间的差别只靠每次运行叠加的参数（第 5 节） | 用户已确认（2026-12-09） |
| Codex 的对话运行 | 用 Codex App Server，以便按 agent 加载 skills；流水线任务仍用 `codex exec`（第 5.2 节） | 用户已确认（2026-12-09） |
| @ 调用 agent | 输入 `@` 后从弹出的列表里选中 agent 才算调用；直接打出来的 `@名字` 只是普通文字（第 6.1、9.3 节） | 用户已确认（2026-12-10） |
| Codex agent 的插件和 MCP | 全部沿用个人设置，不默认禁用；单个 agent 不需要时用 `extra_args` 关掉（第 5、5.2 节） | 用户已确认（2026-12-10） |
| Claude 的文件改动事件 | 写文件的工具成功后才发 `file.change`，被拒绝或出错的不发，与 Codex 一致（第 9.4 节） | 用户已确认（2026-12-10） |
| agent 的额外参数 | `extra_args` 用黑名单：拦下危险的参数和 sebland 自己控制的参数，其余放行（第 5 节） | 用户已确认（2026-12-10） |
| Codex 代码模式的工具调用 | App Server 不一定为代码模式里嵌套的命令和文件改动发通知，界面可能看不到这些调用；暂时接受，改动统计照常按 git 计算（第 9.4 节） | 用户已确认（2026-12-10） |
| 中控与 agent 之间的信息 | agent 之间不直接传递信息，都经中控转发；中控分派的运行，agent 只收到中控发的内容（第 6.3、8.2 节） | 用户已确认（2026-12-10） |
| 中控读文件 | 中控不读项目文件，只做分派；需要看代码时交给 agent（第 8.2 节） | 用户已确认（2026-12-10） |

## 3. 总体结构

```mermaid
flowchart LR
  subgraph App[桌面 app（Electron）]
    UI[React 界面]
    Main[主进程]
  end
  Main -->|启动 / 关闭| S[sebland serve<br>Python 本地服务]
  UI -->|HTTP + SSE<br>127.0.0.1 + 令牌| S
  S --> F[(~/.sebland<br>项目、会话、任务)]
  S -->|后台启动| R[runner 进程]
  R --> F
  R --> C[claude -p]
  R --> X[codex app-server<br>流水线用 codex exec]
  S -->|中控| L[LLM provider API]
  T[终端里的 sebland 命令] --> F
```

- **核心逻辑留在 Python**：状态层、runner、适配器、git 操作都已有完整的测试，不在 Node 里重写。新增的会话和中控逻辑也写在 Python 里。
- **后端是普通的本地 HTTP 服务**（`sebland serve`）。开发时可以直接用浏览器 + Vite 调试界面；以后做手机接续，也可以直接复用它。
- **桌面壳只做壳该做的事**：开窗口、启动和关闭后端、系统通知。
- **文件仍是唯一的状态来源**：界面和终端里的 `sebland` 命令看到的是同一份数据，可以混着用。
- **agent 在后台 runner 进程里运行**（M3 提供）：关掉窗口不会打断正在干活的 agent，重新打开后从文件中恢复显示。

**桌面壳选 Electron**：本机有 Node v24，没有 Rust。Electron 只需要 npm 依赖；Tauri 更轻，但要先装 Rust 工具链，原生部分也更难排错。Electron 安装包较大（M4 实测约 260 MB），个人使用可以接受。

**依赖**：Python 部分（核心和 `sebland serve`）仍只用标准库。npm 依赖只放在 `desktop/` 目录下。中控用的 DeepSeek 接口与 OpenAI 兼容，用标准库直接调，不加依赖（第 8.3 节）。

## 4. 核心概念

| 概念 | 含义 |
| --- | --- |
| 项目 | 本机的一个文件夹，通常是 git 仓库。左栏列出所有项目 |
| 会话 | 项目下的一段对话，左栏在项目下面列出。一个项目可以有多个会话 |
| agent | 一份配置：用哪个 CLI、角色说明、skills、权限、模型。用 `@名字` 调用 |
| agent 会话 | agent 在某个会话里对应的 CLI 会话（Claude 的 session id、Codex 的 thread id）。同一个会话里再 @ 同一个 agent，接着上次的 CLI 会话继续 |
| 运行 | agent 的一次执行：从收到消息到给出回复，有状态、实时事件、最终回复、改动的文件和费用 |
| 任务 | 现有的流水线（design → implement → verify，独立 worktree，独立验收）。在会话里用 `/task` 发起，进度显示为任务卡片；在终端里建的任务按 `repo` 路径归到对应项目下 |
| 中控 | 一个特殊的 agent，背后是 LLM API（DeepSeek）。启用后，消息里没有选 agent、或者选了两个及以上时，由它处理 |

## 5. agent 配置

```text
~/.sebland/agents/<名字>/           # 目录名就是 @ 用的名字：小写字母开头，只含小写字母、数字和 -，最长 32 个字符
  agent.toml                         # 用哪个 CLI、权限、模型
  instructions.md                    # 角色说明：这个 agent 是谁、负责什么、怎么交付
  skills/<skill>/SKILL.md            # 这个 agent 专属的 skills
  .claude-plugin/plugin.json         # sebland 生成，内容为 {"name": "<名字>"}，让这个目录能直接作为 Claude 插件加载
```

```toml
# ~/.sebland/agents/codex/agent.toml
title = "Codex 程序员"     # 显示名
runtime = "codex"          # claude | codex（以后加 gemini 等）
access = "write"           # read：只读；write：可以改工作目录里的文件
model = ""                 # 空 = 用 CLI 自己的默认值（也就是你个人设置里的模型）
allowed_tools = []         # 只对 Claude 的可写 agent 有效：预先允许的工具规则，例如 "Bash(uv run pytest:*)"
extra_args = []            # 追加的命令行参数：Claude 加在 claude 后面，Codex 加在 codex app-server 后面（例如 -c 覆盖）
env_passthrough = []       # 与架构第 7.8 节的白名单规则相同
```

- 首次运行时生成两个默认 agent：`@claude`（Claude，只读，架构师）和 `@codex`（Codex，可写，程序员）。你可以再加，例如 `@reviewer`（Claude、只读、带代码审查 skills）。
- 在界面上可以编辑这些配置；文件和界面是同一份数据。
- **配置哈希**：`agent.toml`、`instructions.md` 和 `skills/` 下所有文件（按路径排序）的 sha256。每个 agent 会话记下开始时的哈希，配置变了就新开会话（第 6.2 节）。
- **沿用个人设置**（用户决定）：sebland 不加任何隔离个人设置的参数（不用 `--setting-sources`、`--strict-mcp-config`、`--ignore-user-config`），agent 带着你本机 CLI 的设置、插件和 MCP 运行，agent 之间的差别只靠下面这些每次运行叠加的参数。由此带来两点：
  - Claude 个人设置里的额外目录（`additionalDirectories`）对 agent 同样开放（M4 A6）。第 7 节会在对话里标出写到工作目录之外的改动。
  - Codex 个人设置里的插件和 MCP 对 agent 同样可用（M4b D8：浏览器、Chrome、Computer Use 插件，node_repl、cua_repl、codex_apps 等 MCP）。审批策略是 never，agent 可以不经确认直接调用它们；用户知道这一点，决定全部沿用（2026-12-10）。单个 agent 不需要时，用 `extra_args` 关掉（第 5.2 节）。
  - sebland 建的 Codex 线程也会出现在 Codex 桌面版的历史列表里（M4b D9）。
- 项目自己的说明文件（`CLAUDE.md`、`AGENTS.md`）照常加载；sebland 的角色说明加在它们后面，不替换。
- 不改全局配置：`~/.claude`、`~/.codex` 里的文件都不写，也不让 CLI 替 sebland 写（Codex App Server 会自动写入项目信任，第 5.2 节的启动方式避开了它）。
- 架构第 14 节的安全边界照旧：永远不使用跳过权限或关闭沙箱的参数。
- **`extra_args` 的校验**（黑名单，用户决定 2026-12-10）：保存配置时检查，不合格返回 422，并指出是哪个参数；磁盘上的配置不合格时，运行直接记为 failed，不启动 CLI。下面这些参数不允许，其余原样传给 CLI。`--x=y` 的写法按 `--x` 判断。
  - 两种 runtime 都不允许：以 `--dangerously-` 或 `--allow-dangerously-` 开头的参数，以及任何含 `danger-full-access` 的参数。
  - Claude：由 sebland 控制的参数，包括会话（`--session-id`、`--resume`、`-r`、`--continue`、`-c`、`--fork-session`、`--no-session-persistence`）、输入输出格式（`--output-format`、`--input-format`、`--json-schema`）、权限（`--permission-mode`、`--allowedTools`、`--allowed-tools`）、插件目录（`--plugin-dir`）和角色说明（`--append-system-prompt`、`--append-system-prompt-file`）；以及隔离个人设置的 `--setting-sources`、`--strict-mcp-config`、`--ignore-user-config`。
  - Codex：`--listen`、`--stdio`，以 `--ws-` 或 `--startup-` 开头的参数（例如 `--startup-sign-out` 会退出 Codex 登录），`--print-startup-config`，以及键为 `approval_policy` 或 `sandbox_mode` 的配置覆盖（`-c K=V`、`-cK=V`、`--config K=V`、`--config=K=V` 都算）。

### 5.1 Claude Code（M4 实测，2.1.341）

```text
claude -p --output-format stream-json --verbose --include-partial-messages
  --plugin-dir ~/.sebland/agents/<名字>
  --permission-mode plan                                                    # access = read
  --permission-mode acceptEdits [--allowedTools <allowed_tools 用逗号连接>]   # access = write
  [--model <model>] [extra_args…]
  新开会话：--session-id <sebland 生成的 UUID> --append-system-prompt-file ~/.sebland/agents/<名字>/instructions.md
  接着上次：--resume <session id>
提示词从 stdin 传入。
```

| 实测结论 | 设计上的处理 |
| --- | --- |
| 不加 `--verbose` 时 stream-json 直接报错，退出 1（A1） | 固定加 `--verbose` |
| 会话编号在 init 事件里就有，续接后不变（A1、A2） | 新开时由 sebland 生成 UUID，开始前就知道编号 |
| 续接时沿用会话开始时保存的系统提示词，不传角色说明也还在（A4） | 角色说明只在新开时传；配置变了就新开会话，不用 `--system-prompt-snapshot off` |
| 插件目录每次都要传，续接也一样，否则 skill 不可用（A5） | 每次都传 `--plugin-dir`；skill 的调用名是 `<名字>:<skill>` |
| plan 模式下实际用的模型可能与 `--model` 不同（A1 中指定 haiku，实际是 sonnet） | 界面按事件里的实际模型显示（第 9.4 节） |
| acceptEdits 加允许清单，可以无人值守地改文件、跑测试；清单外需要审批的命令被直接拒绝，运行照常结束，拒绝记在 `result.permission_denials`（A6） | 运行结束时列出被拒绝的操作，界面标在对应的工具调用上；需要的话把规则加进 `allowed_tools` |
| SIGTERM 后退出 143，没有 result 事件；之后可以续接，CLI 记得被中断的那一轮（A7） | 停止后的下一次 @ 仍接着同一个会话 |
| 能在别的目录续接，工具在新目录执行，上下文保留（A3） | 仍按第 7 节固定工作目录 |

### 5.2 Codex：对话用 App Server（M4b 实测，0.174.0-alpha.17）

每次运行由 runner 启动一个 App Server 进程，本轮结束就退出，不常驻。方法和字段的写法以 M4b 的样本（`docs/probes/m4b/`）和 `codex app-server generate-json-schema --experimental` 导出的协议为准；下文的 D1–D10 指 M4b 卡里的实测项。

```text
进程的工作目录（cwd）设为这次运行的工作目录：
codex app-server --listen stdio:// -c 'approval_policy="never"' -c 'sandbox_mode="read-only"' [extra_args…]
  → initialize {clientInfo, capabilities: {experimentalApi: true}}，成功后发 initialized
  → skills/extraRoots/set {extraRoots: ["~/.sebland/agents/<名字>/skills"]}   # 只对这个进程有效，续接也要重设（D2、D5）
  → 新开会话：thread/start {sandbox, approvalPolicy: "never", developerInstructions: instructions.md 的内容, ephemeral: false, model?}
    接着上次：thread/resume {threadId, excludeTurns: true, sandbox, approvalPolicy: "never"}
    两者都不传 cwd
  → 核对返回的 cwd 和沙箱，与预期不符就结束这次运行，记为 failed
  → turn/start {threadId, input: [{type: "text", text: 提示词, text_elements: []}]}
  → 读通知，直到 turn/completed（第 9.4 节）
  → 关闭 stdin，等进程退出
```

- **不传 cwd**：thread/start 带上 `cwd`、又有写权限时，App Server 会把这个仓库的信任（`trust_level = "trusted"`）写进 `~/.codex/config.toml`（M4b 实测写进了两条，同版本的源码也是这样）。把进程的 cwd 设为工作目录、请求里不传 `cwd`，实测能正常改文件、跑测试，配置不变。续接也不传：工作目录确定后不再变（第 7 节），进程的 cwd 就是原来的目录。
- **沙箱**：access = read 用 `read-only`，write 用 `workspace-write`，新开和续接都要显式传（续接时不传会退回进程级的 read-only，D5）。进程级的两个 `-c` 是兜底：请求漏传时，不会落到个人设置里更宽的值。永远不用 `danger-full-access`。
- **可写范围沿用个人设置**：`workspace-write` 除了工作目录，还能写 `$TMPDIR` 和个人设置里额外的可写目录（D3）。和 Claude 的额外目录一样，写到工作目录之外的改动在对话里标出（第 7 节）。
- 返回里的 `thread.id` 记进 thread.json，`model` 用作 `run.status` running 的 `model`。
- **角色说明**：只在新开时传，续接时不传（与 Claude 相同，第 5.1 节）。M5 用真实 CLI 确认续接后角色说明仍然生效；不生效时改为续接也传 `developerInstructions`，并在交接里写明。
- **停止**：先发 `turn/interrupt {threadId, turnId}`，实测约 20 毫秒后收到 `turn/completed`（status 为 interrupted），然后关闭 stdin，等进程退出。2 秒内没有收到 `turn/completed`，就给进程组发 SIGTERM，之后同架构第 7.7 节。
- **残留进程**：App Server 的部分后代进程不在它的进程组里（D6），正常退出后也可能短暂存活（D1）。所以关闭 stdin 或发 SIGTERM 之前，先用 `ps` 记下它的全部后代；App Server 退出后，对还在的后代逐个终止，终止前核对启动时间（同 M3 的 `child.json`），以免误杀进程号被重用的进程。
- **结果**：收到过停止请求的记为 stopped；`turn/completed` 的 status 是 completed 时记为 done；其他情况都记为 failed，包括进程在 `turn/completed` 之前就退出了，即使退出码是 0（D6：SIGTERM 后退出码也是 0）。
- **审批请求**：审批策略为 never 时，实测没有收到审批请求（D7）。万一收到服务端发来的请求：命令和文件改动的审批，用原来的 `id` 回复 `{"decision": "decline"}`，记进 denials；其他请求回 JSON-RPC 错误。两种都出一条 `notice`。
- **插件和 MCP**：个人设置里的插件和 MCP 在线程里都可见，按用户决定全部沿用（第 2、5 节）。单个 agent 不需要时，在 `extra_args` 里加 `-c features.plugins=false`、`-c mcp_servers.<名字>.enabled=false`（D1 实测有效）。MCP 在建线程之后异步启动，启动失败不影响线程（D1），sebland 不等它们。
- **启动开销**：initialize 约 40–75 毫秒，thread/start 约 90 毫秒（D1）。
- **后备**：以后 App Server 不能用时，`codex exec … resume <thread id>` 能接着 App Server 建的线程（D10），但 `codex exec` 没有只对一次运行生效的 skills 参数（M4 B5），到时由用户决定。exec 的参数顺序见 M4 B2。
- 流水线任务（架构第 7.3 节）照旧用 `codex exec`，不受影响。

## 6. 对话与运行

### 6.1 发消息

- **用 @ 选 agent**：在输入框里打 `@`，输入框上方弹出 agent 列表，从列表里选中才算调用；直接打出来或粘贴进来的 `@名字` 只是普通文字（用户决定，2026-12-10）。这样消息里提到别的 agent 时不会误发给它，例如只选 @codex，再写「按 @claude 上面的方案实现」。中控启用前，选中的每个 agent 各起一个运行，并行执行。中控启用后，只选一个 agent 时照旧直接发给它；选了两个及以上时交给中控，由它按你的文字安排先后，选中的 agent 作为提示一起交给它（用户决定，2026-12-10）。输入框上方照常显示这条消息会发给谁。
- **没有选**：交给中控。中控还没启用时，界面默认发给本会话里上一个回复你的 agent，输入框上方显示这条消息会发给谁，可以改；会话里还没有 agent 回复过时，提示用 @ 选择。
- **`/task`**：把这条消息变成一个流水线任务（现有的 design → implement → verify），用项目的默认 base 和验收命令，在对话里显示为任务卡片；卡片上的按钮对应 answer、approve、retry、stop、accept、reject、clean。项目还没设验收命令时，提示先设置。

### 6.2 接着上次的会话

同一个会话里，同一个 agent 第一次被 @ 时新开 CLI 会话，之后都接着这个 CLI 会话（续接），所以它记得之前聊过什么。下面几种情况，下一次 @ 会新开 CLI 会话：

- 你点了这个 agent 的「新开会话」；
- 这个 agent 的配置哈希和会话开始时不同（你改了它的说明、skills 或设置）。这样新配置一定生效，对话里会提示一句；
- 会话切换了工作模式（第 7 节）。

新开时，按第 6.3 节把它没看过的对话内容补给它。运行被停止后，下一次 @ 仍接着同一个 CLI 会话（M4 A7、B6）。

流水线任务仍按架构第 7.5 节，每次完整重跑、不续接，以保证可以复现。两种方式各用在各自的场景里。

### 6.3 agent 之间共享上下文

每次运行时，sebland 拼给 agent 的输入是：

1. 本会话里它还没看过的内容：你的消息和其他 agent 的最终回复。新开会话时是之前的全部内容，之后是它上次运行以来的新内容（thread.json 里为每个 agent 记一个事件游标）。
2. 你这条消息。

```text
（这个对话里你还没看过的内容，按时间顺序）
[你] ……
[@claude] ……（过长时截断，并注明全文路径）

（这次的消息）
……
```

这样你可以直接说「@codex 按 @claude 上面的方案实现」（只从列表里选 @codex），不需要复制粘贴。单条回复超过 4000 字符时截断，附上全文的文件路径（`runs/<rid>/reply.md`），agent 需要时可以自己去读。总长度上限先按 2 万字符设计，超出时从最早的内容开始省略，用起来再调。

**中控分派的运行**不按上面的方式补内容（用户决定，2026-12-10）：agent 只收到中控写的指令，以及中控用 `attach` 指定、由 sebland 原样附上的消息和回复（第 8.2 节）。它的 CLI 会话照常续接（第 6.2 节），游标不前移：你下次直接 @ 它时，仍按上面的方式补上它还没看过的内容，中控的回复记作「[中控]」。

### 6.4 一次运行

- **状态**：queued（排队，等写锁）→ running → done、failed 或 stopped。
- **实时事件**：各 CLI 的输出统一转成第 9.4 节的事件，写进会话的 `events.jsonl`，推送到界面。
- **结果**：agent 的最终回复；改动了哪些文件（只统计可写运行：运行前后对比工作目录的 `git status`）；被拒绝的操作；用量（第 9.4 节 `usage`）。
- **停止**：界面上的停止按钮，与 M2 的 stop 机制相同：通知 runner，由 runner 清理整个子进程组。被停止的运行没有最终回复和用量，已经收到的事件保留；它的用量会算进下一次运行（CLI 的累计值里包含它）。
- **agent 提问**：对话模式下不需要第 5.6 节的结构化输出。agent 有问题就直接在回复里问，你再 @ 它回答即可。流水线任务仍使用 StageResult。

## 7. 工作目录与并发

- **默认直接在项目目录里工作**，和 Claude、Codex 桌面版一样。
- **写锁**：同一个目录，同一时间只允许一个可写的运行；只读运行不受限制。第二个可写运行进入排队，界面显示「等待 @codex 完成」。锁是 `~/.sebland/locks/<工作目录真实路径的 sha256 前 16 位>.lock` 上的 flock，由可写运行的 runner 持有，进程退出时自动释放。
- **独立 worktree（可选）**：会话可以从「项目目录」切换成「独立 worktree」模式。切换后第一次运行（不论读写）前，以项目目录当前的 HEAD 为起点，建立分支 `sebland/t-<会话编号>` 和 worktree `$SEBLAND_HOME/worktrees/t-<会话编号>`（复用 `gitops.ensure_worktree` 的做法），会话里所有 agent 都在那里工作。项目目录里未提交的改动不会带过去。这样多个会话可以同时改同一个仓库，各自的改动分开审阅。首版不支持从 worktree 切回项目目录，要回去就新开一个会话。
- **工作目录确定后不再变**：会话切换模式时，各 agent 都新开 CLI 会话。两个 CLI 其实都能换目录续接（M4 A3、B3），但 agent 记得的文件路径还指向旧目录，Codex 续接时不指定目录还会在原目录里执行命令（B3），容易改错地方，所以仍然新开。
- **工作目录之外的改动**：agent 沿用了你的个人设置，Claude 个人设置里的额外目录对它同样开放。改动统计和 diff 只覆盖工作目录；sebland 从工具调用里识别出写到工作目录之外的文件时，在对话里标出警告（第 9.4 节 `file.change` 的 `outside`）。
- **sebland 不自动提交**：对话模式下，agent 的改动留在工作区。界面显示 diff，你可以点「提交」，由 sebland 提交；也可以交给具体的 agent 去提交、合并（用户决定，2026-12-10）。做这件事的 agent 要是可写的 Claude agent，并在 `allowed_tools` 里允许需要的 git 命令；Codex 在沙箱里不能 `git add`（M1），做不了。中控自己不做 git 操作，它要让 agent 以可写方式运行时，先经你确认（第 8.2 节）。需要哪些规则、worktree 模式下怎么合并进 main，以 M7-0 的实测为准。
- 流水线任务照旧，总是使用自己的 worktree。

## 8. 中控 agent

### 8.1 做什么

理解你的需求 → 决定交给哪些 agent、按什么顺序 → 写清楚给每个 agent 的指令 → 分派 → 等结果 → 把需要的内容转给下一个 agent → 汇总；需要你拍板时停下来问你。agent 之间不直接传递信息，都经中控转发（用户决定，2026-12-10）。

例：你在消息里选了 @claude 和 @codex，写「@claude 架构师出方案和任务卡交给 codex，@codex 程序员按任务卡实现，完成后交给 @claude 验收、合并」。选了两个 agent，所以这条消息交给中控（第 6.1 节）。中控依次：

1. 让 @claude 以只读方式出方案和任务卡；
2. 把任务卡原样附给 @codex，让它以可写方式实现，先经你确认；
3. 把 @codex 的回复和改动的文件附给 @claude，让它以可写方式验收、合并，先经你确认。@claude 默认是只读的，要做这一步，得把它改成可写，并允许需要的 git 命令（第 7 节）；
4. 向你汇总。

### 8.2 怎么实现

- **循环由 sebland 自己托管**：工具都在本机执行（启动 CLI、查运行状态、向你提问），而且以可写方式分派前要你确认，所以用「调用模型 → 执行工具 → 再调用模型」的手写循环，不依赖任何托管平台。
- **不阻塞**：`delegate` 立刻返回运行编号。运行结束时，sebland 把结果作为新消息交给中控，中控再继续。agent 跑十几分钟，中控也不会一直挂着请求。
- **分派前确认**：中控要以可写方式运行一个 agent 时，对话里出现卡片「中控准备让 @codex 做：……　[执行] [修改] [取消]」；以只读方式运行不需要确认。每个 agent 可以单独设置成免确认。
- **花费上限**：每个会话有 token 或费用上限，每次调用记录用量。
- **发给 DeepSeek 的内容**：你交给中控的消息、中控写的指令、agent 的最终回复和运行状态。中控不读项目文件（用户决定，2026-12-10）；不过 agent 的回复里有代码时，这些代码也会发过去。

**给中控的工具**：

| 工具 | 作用 |
| --- | --- |
| `list_agents` | 列出可用的 agent：名字、显示名、只读还是可写、角色说明摘要 |
| `delegate(agent, instructions, attach, access)` | 起一个运行，立刻返回运行编号。`attach` 是要原样附在指令后面的消息或运行编号（例如 @claude 写的任务卡），由 sebland 附上原文，免得中控转述走样；`access` 是 `read` 或 `write`，默认按 agent 的配置，不能高于配置 |
| `run_status(run_id)` | 查运行状态和最终回复 |
| `start_task(title, goal, accept)` | 发起流水线任务 |
| `ask_user(question, options)` | 在对话里向你提问，等你回答 |

原设计里的 `read_file`、`list_files` 去掉了：中控不读项目文件（用户决定，2026-12-10）。`delegate` 的 `attach`、`access` 两个参数由 Claude 提出，用户同意（2026-12-10，见 M7-0 卡「待确认」第 6 条）。

### 8.3 provider 接口与 DeepSeek

```python
class LLMProvider(Protocol):
    def complete(
        self, *, system: str, messages: list[dict], tools: list[ToolSpec],
        on_text: Callable[[str], None] | None = None,
    ) -> Completion: ...
```

- sebland 内部用统一的格式：消息角色分为 user、assistant、tool；工具定义为名字、说明和 JSON Schema；返回文本、工具调用列表、结束原因和用量。
- 每家模型 API 写一个适配器，负责转换格式；中控逻辑本身与模型无关。
- 优先使用各家官方的 SDK（作为可选依赖）；没有 Python SDK 的直接调 HTTP。DeepSeek 的接口与 OpenAI 兼容，用标准库直接调 Chat Completions，不加依赖。
- 用户 2026-12-10 选定 DeepSeek 的 `deepseek-v4-pro`。实测卡 M7-0（`docs/tasks/m7-0-orchestrator-probe.md`）确认工具调用、思考模式、流式输出、用量和费用，以及标准库实现是否可行，结论再补进本节。

启用中控时的配置：

```toml
[orchestrator]
provider = "deepseek"                  # 空 = 不启用中控
model = "deepseek-v4-pro"
api_key_env = "DEEPSEEK_API_KEY"       # 先读这个环境变量，没有时读钥匙串（见下）；key 本身不写进任何文件
base_url = "https://api.deepseek.com"  # 只用这里的显式配置，不从环境变量继承
max_cost_usd_per_thread = 0            # 0 = 不限
```

`base_url` 不从环境继承，是因为在 Claude 桌面 app 的终端里启动时，环境中会带着指向 app 内部代理的 `ANTHROPIC_BASE_URL`（见 M1 审核）。

**key**：先读 `api_key_env` 指定的环境变量，没有时用 `security find-generic-password -a deepseek -s sebland-deepseek -w` 从钥匙串读。桌面 app 从登录 shell 只取 `PATH` 和 `SEBLAND_HOME`，从访达打开时读不到你在 shell 里设的 key，所以要有钥匙串这条路（Claude 提出，用户同意，2026-12-10，见 M7-0 卡「待确认」第 7 条）。key 只给中控用，不传给 agent 的 CLI（环境变量白名单，架构第 7.8 节）。

## 9. 本地服务（`sebland serve`）：接口契约

M5 实现服务端，M6 实现界面，双方都以本节为准。修改本节按 `AGENTS.md` 中接口契约的规则处理。

### 9.1 启动与安全

- `sebland serve [--ui DIR] [--port N]`：只监听 127.0.0.1，`--port` 默认 0（随机）。启动后在 stdout 输出一行 JSON `{"port": 52731, "token": "<64 位十六进制>"}`，之后 stdout 不再输出，日志写 stderr。令牌每次启动用 `secrets.token_hex(32)` 重新生成，不写进任何文件。收到 SIGTERM 或 SIGINT 时停止监听并退出，后台 runner 不受影响。
- **安全**：所有 `/api` 请求都要带 `Authorization: Bearer <token>`；`Host` 必须是 `127.0.0.1:<port>`（防 DNS rebinding）；带 `Origin` 头时必须与服务同源，否则拒绝。浏览器里任何网页都能向 localhost 发请求，而这个服务能让 agent 改代码，所以这几条缺一不可。
- **界面由同一个服务提供**：`sebland serve --ui <目录>` 同时提供构建好的界面文件（不需要令牌），界面和接口同源，不用放开跨源访问。桌面壳通过 preload 把令牌交给界面；开发时用 Vite 的代理转发 `/api`，由代理带上令牌。
- **实时推送用 `fetch` 读取流**：浏览器自带的 `EventSource` 不能加 `Authorization` 头（M4 C3 已验证 `fetch` 可行）。

### 9.2 通用约定

- 请求和响应都是 UTF-8 JSON。时间是带时区的 ISO 8601，与 `state.now_iso()` 相同。
- 编号由服务端生成：项目 8 位、会话 8 位、运行 12 位小写十六进制。agent 用目录名。流水线任务沿用 `YYMMDD-NN`。
- **游标**：会话事件的游标是这条事件在 `events.jsonl` 中结束处的字节位置，用字符串表示；`"0"` 表示从头开始。
- **错误**：HTTP 状态码加 `{"error": {"code": "…", "message": "…"}}`，message 是给人看的中文说明。

| 状态码 | code | 什么时候 |
| --- | --- | --- |
| 400 | `bad_request` | JSON 格式错误、缺少必填字段 |
| 401 | `unauthorized` | 没带令牌或令牌不对 |
| 403 | `forbidden` | `Host` 或 `Origin` 不合规 |
| 404 | `not_found` | 项目、会话、运行、agent、任务不存在 |
| 409 | `conflict` | 当前状态不允许，例如有运行时切换模式、停止已结束的运行 |
| 422 | `invalid` | 字段值不合法，例如路径不存在、@ 了不存在的 agent、没有指定发给谁 |
| 500 | `internal` | 其他错误；详细信息写进服务日志 |

### 9.3 接口

对象：

```text
Project  {id, name, path, base, accept, created_at}
Thread   {id, project, title, mode: "project"|"worktree", workdir, branch,
          status: "idle"|"running"|"waiting", created_at, updated_at,
          agents: {<名字>: {session, config_hash, stale}}}
Run      {id, thread, agent, runtime, access, status, session, new_session, workdir,
          created_at, started_at, ended_at, error, changed_files, denials, usage}
Agent    {name, title, runtime, access, model, allowed_tools, extra_args, env_passthrough,
          instructions, skills: [名字], config_hash}
Event    {cursor, ts, type, run, agent, data}        # 第 9.4 节
TaskSummary  {id, title, status, stage, interrupted, updated_at}  # 与 sebland ls --json 的一项相同；interrupted 见架构第 8 节（M3）
```

- `Thread.workdir`：第一次运行之前是 null；项目目录模式是项目路径，worktree 模式是 `$SEBLAND_HOME/worktrees/t-<会话编号>`，此时 `branch` 是 `sebland/t-<会话编号>`。
- `Thread.status`：有排队或运行中的运行时是 running；会话关联的流水线任务在等你（waiting_user）时是 waiting；其他是 idle。
- `Thread.agents.<名字>.stale`：配置哈希已变，下一次 @ 会新开会话。

| 方法与路径 | 请求 | 成功时返回 |
| --- | --- | --- |
| `GET /api/projects` | — | `{"projects": [Project]}` |
| `POST /api/projects` | `{"path", "name"?}` | 201 Project。路径不存在或不是目录 422，已添加过 409 |
| `PATCH /api/projects/{pid}` | `{"name"?, "base"?, "accept"?}` | Project |
| `DELETE /api/projects/{pid}` | — | 204。只删 sebland 的记录，不动项目文件；有未结束的运行时 409 |
| `GET /api/projects/{pid}/threads` | — | `{"threads": [Thread]}`，按更新时间倒序 |
| `POST /api/projects/{pid}/threads` | `{"title"?, "mode"?}` | 201 Thread |
| `GET /api/projects/{pid}/tasks` | — | `{"tasks": [TaskSummary]}`：`repo` 是这个项目的流水线任务（包括终端里建的），按更新时间倒序 |
| `GET /api/threads/{tid}` | — | Thread |
| `PATCH /api/threads/{tid}` | `{"title"?, "mode"?}` | Thread。只能从 project 改成 worktree，改后清空各 agent 的会话；有未结束的运行，或要从 worktree 改回去时 409 |
| `POST /api/threads/{tid}/agents/{name}/reset` | — | Thread：这个 agent 下一次被 @ 时新开会话 |
| `GET /api/threads/{tid}/events?after=&limit=` | — | `{"events": [Event], "next": 游标}`。默认从头，`limit` 默认 1000、最多 5000；已结束运行的 `text.delta` 不返回 |
| `GET /api/threads/{tid}/stream?after=` | — | SSE（第 9.5 节） |
| `POST /api/threads/{tid}/messages` | `{"text", "to"?: [名字]}` | 202 `{"cursor", "runs": [Run]}`；以 `/task` 开头时 202 `{"cursor", "task": TaskSummary}` |
| `GET /api/runs/{rid}` | — | Run |
| `POST /api/runs/{rid}/stop` | — | 202 Run；运行已结束时 409 |
| `GET /api/threads/{tid}/diff` | — | `{"workdir", "files": [{"path", "status", "additions", "deletions"}], "patch", "truncated"}`：工作目录相对 HEAD 的改动。未跟踪的文件只列出，不给 patch；patch 超过 1 MB 时截断 |
| `POST /api/threads/{tid}/commit` | `{"message", "paths"?}` | 201 `{"sha"}`。`paths` 省略时提交全部改动（包括未跟踪的文件）；有可写运行或没有改动时 409 |
| `GET /api/agents` | — | `{"agents": [Agent]}` |
| `POST /api/agents` | Agent 去掉 `skills`、`config_hash` | 201 Agent；名字已存在 409 |
| `PUT /api/agents/{name}` | 同上，`name` 不能改 | Agent |
| `DELETE /api/agents/{name}` | — | 204；目录移到 `~/.sebland/agents/.trash/` |
| `GET /api/tasks/{id}` | — | 与 `sebland show ID --json` 相同 |
| `POST /api/tasks/{id}/{action}` | 见下 | 200，操作之后的任务详情（与 `GET /api/tasks/{id}` 相同） |
| `GET /api/stream` | — | SSE：左栏状态和系统通知（第 9.5 节） |

**发消息的规则**：

- 收件人只看 `to`：界面把从 `@` 列表里选中的 agent 按顺序放进 `to`；一个都没选时，中控未启用就放默认收件人（上一个回复你的 agent，由界面算出来，服务端不猜），启用后 `to` 留空。服务端不从文本里解析 `@`，文本原样保存、原样转给 agent（第 6.1 节，用户决定，2026-12-10）。
- `to` 里的名字必须是已有的 agent，否则 422，并列出可用的名字；重复的名字只算一次。`to` 为空或省略时，中控启用就交给中控（M7），否则 422（「请用 @ 选择 agent」）。中控启用后，`to` 里有两个及以上名字时也交给中控，名字作为提示一起交给它（M7，用户决定，2026-12-10）。
- 直接发给 agent 时，每个收件人起一个运行。服务端先写 `message.user` 事件和各个运行的 `run.status`（queued），再启动 runner，然后返回 202。
- `/task` 开头的消息：第一行 `/task` 后面是标题，其余各行是目标。用项目的 `base` 和 `accept` 新建流水线任务，在后台运行（M3）；项目没有设置 `accept` 时 422。

**流水线任务的操作**：`{action}` 对应 M2、M3 的命令。服务端不需要 `--no-run`，需要继续运行时都在后台继续，与 M3 的命令一样等 runner 就绪后才返回。成功时都返回 200 和操作之后的任务详情（用户确认，2026-12-10，见 M6 卡「待确认」第 2 条）。

| action | 请求 |
| --- | --- |
| `answer` | `{"qid", "text"}`，一次答一题 |
| `approve` | `{}` |
| `retry` | `{"from": "design"\|"implement"\|"verify", "reset"?: true}`。带 `reset` 前，界面先弹窗列出将要执行的 git 命令，你确认后才发送 |
| `run` | `{}`。只用于中断的任务（`interrupted` 为 true）：在后台从当前阶段继续，与命令行的 `sebland run ID` 相同（M3；用户确认，2026-12-10，见 M5a 卡「待确认」第 1 条） |
| `stop`、`accept`、`reject` | `{}` |
| `clean` | `{"force"?: true}` |

当前状态不允许时返回 409，message 里写明允许的操作；这与命令行的退出码 4 对应。

### 9.4 事件

每个会话一个 `events.jsonl`，只追加。它是界面显示和第 6.3 节共享上下文的唯一来源。每行一条：

```json
{"ts": "2026-12-09T21:30:00-05:00", "type": "text.delta", "run": "8f3a2c41d09e", "agent": "codex", "data": {"item": "…", "text": "…"}}
```

`run`、`agent` 不适用时为 null。写入时对文件加排他锁，一次写一整行。接口返回的 Event 另带 `cursor`（第 9.2 节）。

| type | data | 说明 |
| --- | --- | --- |
| `message.user` | `{"text", "targets": [名字]}`，或 `{"text", "task": 任务编号}` | 你发的消息 |
| `run.status` | `{"status", …}` | 运行状态变化。每个运行依次有 queued、running 和一个终态（done、failed、stopped）；排队时就被停止的运行没有 running。running 带 `session`、`new_session`、`model`；终态带 `changed_files`、`denials`（`[{"item", "name", "input"}]`）、`duration_s`；failed 另带 `error` |
| `text.delta` | `{"item", "text"}` | 正在生成的文字片段 |
| `text.done` | `{"item", "text"}` | 一段完整的文字，界面用它替换同一 item 的片段 |
| `tool.start` | `{"item", "name", "input"}` | 工具调用开始，input 超过 4 KB 时截断 |
| `tool.end` | `{"item", "ok", "output"}` | 工具调用结束，output 超过 4 KB 时截断 |
| `file.change` | `{"path", "kind": "edit"\|"create"\|"delete", "outside"}` | 从工具调用识别出的文件改动，写文件的工具成功后才发，被拒绝或出错的不发（v0.5）；`outside` 为 true 表示在工作目录之外 |
| `usage` | `{"models": [名字], "input_tokens", "output_tokens", "cache_read_tokens"?, "cache_write_tokens"?, "reasoning_tokens"?, "cost_usd"?}` | 本次运行的用量。`cost_usd` 是 CLI 按 API 价格折算的金额，订阅登录时不实际扣费 |
| `message.agent` | `{"text", "truncated"}` | 运行的最终回复，全文另存 `runs/<rid>/reply.md`；第 6.3 节共享的就是它 |
| `task.created` | `{"task", "title"}` | 用 `/task` 建了流水线任务 |
| `thread.update` | `{"title"?, "mode"?, "workdir"?, "reset_agents"?: [名字]}` | 会话本身的变化 |
| `notice` | `{"level": "info"\|"warn", "text"}` | 提示，例如「@codex 的配置变了，这次新开会话」「@claude 改了工作目录之外的文件」 |

运行被停止或出错时，可能有 `tool.start` 没有对应的 `tool.end`（Claude 被停止时；Codex 见 M4b D6、D7）。服务端只记实际收到的事件，不补；界面在运行进入终态后，把这些工具调用显示为「未完成」。

**Claude 的映射**（依据 A1 样本 `docs/probes/m4/claude-a1.jsonl`，M5 用它做测试数据）：

| CLI 输出 | 转成 |
| --- | --- |
| `system` / `init` | 记下 `session_id`、`model`；`run.status`（running） |
| `stream_event` 中 `content_block_delta` 的 `text_delta` | `text.delta`；item 为「`message_start` 里的消息 id + `#` + 块的 index」 |
| `assistant` 消息里的 `text` 块 | `text.done`，对应同一消息里最近开始的文字块 |
| `assistant` 消息里的 `tool_use` 块 | `tool.start`（item 为 tool_use 的 id）。写文件类工具（Edit、Write、NotebookEdit 等）在这时记下路径、kind（Write 在文件原本不存在时为 create，其余为 edit）和是否在工作目录之外，等结果出来再决定是否出 `file.change` |
| `user` 消息里的 `tool_result` 块 | `tool.end`（item 为 `tool_use_id`，ok 为 `not is_error`）。对应的是写文件类工具、且 ok 为真时，另出 `file.change`，在工作目录之外时再出一条 `notice`；ok 为假、被拒绝或一直没有结果的不出（v0.5） |
| `result` | `message.agent`（`result.result`）、`usage`（见下）、`run.status`：`is_error` 为真或 `subtype` 不是 success 时为 failed；`permission_denials` 放进 denials |
| 其他（`system` / `status`、`rate_limit_event`、`input_json_delta`） | 不转，只留在原始输出里 |
| 进程结束了，但没有 `result` | 停止请求引起的记为 stopped，否则记为 failed，error 写退出码和 stderr 的最后几行 |

**Codex（App Server）的映射**（依据 M4b 的 D4 样本 `docs/probes/m4b/codex-app-server-d4.jsonl`，M5 用它做测试数据）：

| App Server | 转成 |
| --- | --- |
| thread/start、thread/resume 的返回 | 记下 `thread.id`、`model`；`run.status`（running） |
| `item/agentMessage/delta`（`itemId`、`delta`） | `text.delta`，item 为 `itemId` |
| `item/completed`，item 的 type 为 `agentMessage` | `text.done`，item 为 item 的 `id`。`phase` 为 commentary 的是过程中的说明，final_answer 的是最终回复，都照常显示 |
| `item/started`，type 为 `commandExecution`、`fileChange` 或 `mcpToolCall` | `tool.start`，item 为 item 的 `id`；name 分别为 `commandExecution`、`fileChange`、`<MCP 服务器>.<工具>`；input 分别为 `{command, cwd}`、`{changes: [{path, kind}]}`、工具参数 |
| `item/completed`，同上三种 | `tool.end`：ok 为 status 是 completed（命令还要求 `exitCode` 为 0）；output 为命令的 `exitCode` 和 `aggregatedOutput`、MCP 的结果或错误。fileChange 成功时，每个改动另出一条 `file.change`：kind 的 add、update、delete 分别对应 create、edit、delete，带 `move_path` 的改名记为旧路径 delete 加新路径 create |
| `thread/tokenUsage/updated` | 不直接转，记下最后一次的 `tokenUsage.total`（见下面的用量） |
| `turn/completed` | 有完整的 agent 消息时出 `message.agent`：取 phase 为 final_answer 的那条，没有时取最后一条；然后出 `usage` 和终态 `run.status`（结果归类见第 5.2 节；failed 的 error 取 turn 里的错误信息） |
| 其他通知（`turn/started`、`turn/diff/updated`、`thread/status/changed`、`account/rateLimits/updated`、`mcpServer/startupStatus/updated` 等），以及 userMessage、reasoning 等 item | 不转，只留在 `raw.jsonl` |
| 进程结束了，但没有 `turn/completed` | 停止请求引起的记为 stopped，否则记为 failed，error 写退出码和 stderr 的最后几行 |

M4b 没有实际触发过 MCP 工具调用和审批请求，这两类的字段以导出的协议为准。

**代码模式**（M5b 真实试跑，0.174.0-alpha.17）：Codex 常用代码模式，先调用一个执行 JavaScript 的 `exec` 工具，再在代码里调用 `exec_command`、`apply_patch`。这些嵌套的调用，App Server 有时转成上表的 `commandExecution`、`fileChange` 通知，有时完全不发；试跑中只读的一轮和一次停止都是这样。不发时，界面上看不到这次调用，也不会有对应的 `file.change`。用户 2026-12-10 决定暂时接受：改动统计和 diff 照常按 git 计算，Codex 自己的会话记录里有完整的调用。以后要补，可以实测两种做法：单个进程加 `--disable code_mode_host`；或者在 thread/start 里打开 `experimentalRawEvents`（协议注明只供内部使用）。

**用量**：

- Claude：把 `result.model_usage_since_last_result` 中各模型的数据相加，`costUSD` 相加得到 `cost_usd`。这个字段包括上一次被停止的那一轮的用量。
- Codex：`tokenUsage.total` 是整个线程的累计值；`last` 只是最后一次模型请求的，一轮会收到好几次（D4 一轮 4 次），续接时还会先重放历史累计值（D5）。所以本次用量 = 本轮最后一次的 `total` − 基线。基线是这个 agent 会话上次记下的 `total`（thread.json 的 `agents.<名字>.usage_base`），新开会话时为 0。收到过用量的 done 和 failed 运行出 `usage` 并更新基线；stopped 不出用量、不更新基线，它的用量算进下一次运行（与 Claude 相同）。
  - 字段：`input_tokens` = inputTokens − cachedInputTokens（与 Claude 一样不含缓存读取），`cache_read_tokens` = cachedInputTokens，`cache_write_tokens` = cacheWriteInputTokens（为 0 时省略），`output_tokens` = outputTokens，`reasoning_tokens` = reasoningOutputTokens（是 output_tokens 的一部分）。ChatGPT 登录不给金额，没有 `cost_usd`；`models` 是线程返回的模型。

### 9.5 实时推送（SSE）

- `GET /api/threads/{tid}/stream?after=<游标>`：先补发游标之后的事件（与 9.3 节的读取接口一样，省略已结束运行的 `text.delta`），再实时推送新事件。响应头为 `Content-Type: text/event-stream` 和 `Cache-Control: no-store`。每条事件一帧：

  ```text
  id: <游标>
  event: <type>
  data: <Event 的 JSON，写在一行里>

  ```

- **心跳**：服务端每 15 秒发一行注释 `: ping`。M4 C3 实测，窗口关闭后，服务端要到下一次写入才发现连接已断；有心跳，断开的连接最迟 15 秒内就能清理掉。写入失败（BrokenPipe、ConnectionReset）时结束这条连接。
- **发现新事件**：服务端每 0.2 秒检查一次 `events.jsonl` 的长度，只用标准库，不依赖文件系统通知。每次检查的开销不能随历史变长：运行和关联任务的状态，都从新增的事件和还在进行的运行、任务里得出，不重读全部历史（M5c）。
- **不持久化的推送**：会话关联的流水线任务状态变化时，推送 `event: task.update`，data 是 `GET /api/tasks/{id}` 的结果。这类帧没有 `id`，不改变游标；断线重连后，界面自己重新读取任务状态。
- **界面**：
  - 用 `fetch` 读取，按空行切分帧。一帧可能跨多个数据块（C3），要缓冲到完整再解析。
  - 读取出错或流结束时，显示「已断开」，保留已收到的事件，然后用最后一个游标重连：先等 1 秒，再等 2 秒，之后每 5 秒一次。
- **`GET /api/stream`**：连上时先给出每个会话的当前状态，之后推送变化。这条流不带游标，帧有两种：
  - `event: thread.status`：data 为 `{"thread", "project", "status"}`；
  - `event: notify`：data 为 `{"thread", "title", "body"}`。运行结束、或者有东西在等你时发出，桌面壳据此弹系统通知。

### 9.6 数据目录

在架构第 5.1 节的基础上新增：

```text
~/.sebland/
  agents/<名字>/...                       # 第 5 节
  locks/<哈希>.lock                       # 第 7 节的写锁
  projects/<pid>/project.json             # {"id", "name", "path", "base", "accept", "created_at"}
  projects/<pid>/threads/<tid>/
    thread.json                           # 第 9.3 节 Thread 的字段，另加 agents.<名字>.seen（事件游标）和 usage_base（只用于 Codex，第 9.4 节）
    thread.lock                           # 改 thread.json 时加锁
    events.jsonl                          # 第 9.4 节
    runs/<rid>/
      run.json                            # 第 9.3 节 Run 的字段
      prompt.md                           # 发给 CLI 的完整输入
      raw.jsonl                           # CLI 的原始输出（Codex 为 JSON-RPC 往来），排查用
      stderr.log
      reply.md                            # 最终回复全文
      runner.pid                          # 运行期间存在，格式和用法与 M2 相同
      child.json                          # CLI 子进程的进程组号和启动时间，格式和用法与 M3 相同
  tasks/...  worktrees/...                # 已有；会话的 worktree 是 worktrees/t-<tid>
```

- JSON 文件都先写临时文件再 `os.replace`，与 `state.json` 相同。`thread.json` 由服务和 runner 共同修改，读改写时对 `thread.lock` 加锁。
- 每个运行由一个后台 runner 进程执行，沿用 M3 的后台启动方式。服务只负责建运行、启动 runner、停止和读取文件。app 关闭后 runner 继续运行，事件照常写进文件。
- runner 意外退出时（run.json 还是 queued 或 running，`runner.pid` 的锁已经释放），服务在下一次读到这个运行时把它记为 failed，补写终态 `run.status`，并按 `child.json` 清理残留的 CLI 进程（同 M3）。

## 10. 桌面客户端

- **目录**：仓库里新建 `desktop/`，包含 Electron 主进程、preload 和 React + Vite 界面。preload 只暴露最少的接口；开启 `contextIsolation`，关闭 `nodeIntegration`，设置 CSP。
- **主进程**：找到 `sebland` 命令并启动 `sebland serve`，读取端口和令牌后加载界面。退出时关闭后端，但后台 runner 继续运行。同一时间只开一个 app 实例；界面里的外部链接用系统浏览器打开。
- **环境变量**：从 Finder 或 Dock 打开时，PATH 只有 `/usr/bin:/bin:/usr/sbin:/sbin`，找不到 `~/.local/bin` 里的命令（C2）。
  - 主进程启动后端前，先运行 `$SHELL -ilc env`（实测 21 毫秒），设 3 秒超时，只取其中的 `PATH` 和 `SEBLAND_HOME`（如果设置了，保证 app 和终端里的 `sebland` 用同一个数据目录），用它们查找并启动 `sebland serve`。
  - 超时或失败时，退回在 PATH 前加上 `~/.local/bin`。
  - agent 运行时的环境仍按架构第 7.8 节的白名单构建。
- **系统通知**：收到 `/api/stream` 的 `notify` 时，如果窗口不在前台，弹出 macOS 通知。
- **界面**：
  - **左栏**：项目列表（「添加项目」用来选文件夹）→ 展开后是会话列表；每个会话旁有状态点：运行中、等你、空闲。
  - **中间**：消息流，包括你、各个 agent、中控和任务卡片。agent 的输出实时流式显示；工具调用和改动的文件可以折叠。被拒绝的操作和工作目录之外的改动，标在对应的工具调用上。输入框里打 `@` 时弹出 agent 列表（名字、显示名、CLI 和模型），选中才算调用（第 6.1 节）；也支持 `/task`。
  - **右侧（可折叠）**：当前会话的改动 diff、运行列表、费用。
- **构建**（C1 实测：Electron 45、Vite 8、React 19、electron-builder 26、Node 24）：
  - `npm run dev` 用于开发。
  - `npm run package` 用 electron-builder（`--mac dir --arm64`，不签名、不公证）在本机打出 .app，约 260 MB。
  - 本机构建的 .app 没有隔离属性，用 `open` 或双击就能直接打开。`spctl --assess` 不通过是预期的，本阶段不分发。

## 11. 与现有设计的关系

- **架构第 1 节「不做」**：去掉「图形界面」；`sebland serve` 只在 app 打开时运行，后台 runner 只在有任务时运行，仍然没有常驻服务。
- **M2、M3**：M2 的 stop 和继续运行机制、M3 的后台 runner，都是客户端的基础。
- **手机接续延后**：原 M4 卡改为 `docs/tasks/later-phone.md`，状态「延后」。到时候大概率不再走 SSH，而是让手机直接打开本地服务的网页（需要把访问限制在可信网络里，例如 Tailscale），具体到时再设计。
- **环境变量白名单**（架构第 7.8 节）同样适用于对话中启动的 CLI。
- **`AGENTS.md` 的技术栈**：已按用户确认补上 `desktop/`（TypeScript、Electron、React + Vite，2026-12-09；版本见第 10 节）。

## 12. 里程碑

| 里程碑 | 内容 | 依赖 |
| --- | --- | --- |
| M2 人工介入与恢复 | 已完成 | — |
| M3 后台运行与并行 | 已完成（2026-12-10） | M2 |
| M4 客户端实测与接口 | 已完成：Codex 实测，Claude 据此定稿第 5、9 节（本文 v0.3） | — |
| M4b Codex App Server 实测 | 已完成（2026-12-10）：结论已补进第 5.2、9.4 节（本文 v0.4） | — |
| M5 本地服务 | 已完成（2026-12-10），分三张卡：M5a 本地服务与 Claude 对话（`docs/tasks/m5a-serve.md`）、M5b Codex 的对话运行（`docs/tasks/m5b-codex-chat.md`）、M5c 推送流的开销（`docs/tasks/m5c-stream-cost.md`） | M3、M4b |
| M6 桌面客户端 | 第一版已完成（2026-12-10），先接的是假服务；M5a 之后可以接真实的服务（`docs/tasks/m6-desktop.md`） | 第 9 节契约 |
| M6b 桌面客户端跟进 | 已完成（2026-12-10）：从 @ 列表选择 agent、未完成的工具调用、继续中断的任务（`docs/tasks/m6b-desktop-followup.md`） | 第 9 节契约 |
| **M7 中控** | 用 DeepSeek（2026-12-10 选定）。先做实测卡 M7-0（`docs/tasks/m7-0-orchestrator-probe.md`），再拆实现卡：provider 适配器、托管循环、分派工具、确认卡片、花费上限 | M5、M6 |
| 以后 | 手机接续、接入 Gemini 等第三个 CLI、独立 worktree 之外的更多隔离方式 | — |

**M5 + M6 完成时就可以开始用**：打开 app，选项目，@claude 讨论方案、@codex 写代码，实时看到过程，随时停止，改动由你决定是否提交。M7 之后，不选 agent、或者一次选几个，都能让中控按你的话安排先后。

## 13. 待确认

第一轮的 6 条建议已在 2026-12-09 由用户全部确认，写进了第 2 节。M4 之后新发现的问题：

1. **Codex 个人设置里的插件和 MCP**（已决定）：M4b 确认它们在线程里都可见（D8），调用时是否还要审批没有实测。2026-12-10 用户决定全部沿用、不默认禁用，写进了第 2 节和第 5.2 节。
2. **Claude 的文件改动事件**（已决定）：M5a 审核发现，Claude 往工作目录之外写、被拒绝时，界面也会提示「改了工作目录之外的文件」。2026-12-10 用户决定改为工具成功后才发 `file.change`，写进了第 2 节和第 9.4 节。
3. **agent 的额外参数**（已决定）：`codex app-server` 接受 `--startup-sign-out` 等参数，M5a 只拦了关闭沙箱的参数。2026-12-10 用户决定用黑名单，写进了第 2 节和第 5 节。
4. **Codex 代码模式的工具调用**（已决定）：M5b 的真实试跑发现，代码模式里嵌套的命令有时没有通知。2026-12-10 用户决定暂时接受，写进了第 2 节和第 9.4 节。
5. **中控**（已决定）：2026-12-10 用户选定 DeepSeek 的 `deepseek-v4-pro`，并定了中控启用后的四条规则：只选一个 agent 时才直接发、agent 之间的信息经中控转发、提交与合并交给 agent、中控不读项目文件。写进了第 2、6.1、6.3、7、8、9.3 节。`delegate` 的 `attach`、`access` 两个参数和读 key 的方式由 Claude 提出，用户定稿 M7-0 的卡时同意。

目前没有其他待确认的问题。

## 附录：Obsidian 需求笔记

2026-12-09 已按用户要求更新 Obsidian `Project/sebLand/` 中的项目主页、功能清单、迭代计划和技术方案摘要：第三轮改为桌面客户端，第四轮为中控，手机接续改为「以后」。
