# sebLand 客户端与多 agent 协作设计

版本 0.3 · 2026-12-09 · 状态：**接口已定稿**。第 9 节是 M5（本地服务）和 M6（桌面客户端）共同遵守的契约；Codex 对话运行的细节（标〔M4b〕）等 App Server 实测后补齐

本文设计 sebLand 的下一阶段：一个本地桌面客户端，用对话的方式指挥多个 agent 协作。命令行、任务流水线、状态文件等核心部分仍以 `docs/architecture.md` 为准，本文只描述在它之上新增的部分。

- M4 的实测记录见 `docs/tasks/m4-client-probe.md`，CLI 输出样本在 `docs/probes/m4/`。文中「A1」「B5」「C3」等编号指那张卡里的实测项。
- 已确认的决定同步写进 `docs/architecture.md` 第 2 节「已定决策」表；接口契约的修改规则与 `AGENTS.md` 相同。

## 1. 目标

1. **桌面客户端**：左侧选择项目和会话，中间是对话工作区，用 `@` 调用不同的 agent。
2. **agent 各有分工**：每个 agent 都是「一个 CLI（Claude Code、Codex，以后可以加 Gemini 等）+ 自己的角色说明和 skills + 权限设置」。被 @ 时，在当前项目目录里打开（或接着上次的）CLI 会话完成任务，过程实时显示在对话里。
3. **中控 agent**：通过 LLM API 理解你的需求，把任务拆开分给各个 agent，盯进度、汇总结果，需要你决定时停下来问你。使用哪家模型 API 暂不确定，先把接口留好。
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
| 提交 | 对话模式不自动提交，改动由你在界面上看过 diff 后决定（第 7 节） | 用户已确认（2026-12-09） |
| @ 多个 agent | 并行执行，可写的 agent 排队（第 6.1、7 节） | 用户已确认（2026-12-09） |
| 中控的模型 | 先留出 provider 接口，具体用哪家模型 API 由用户以后选定；选定前不启用中控，没有 @ 的消息发给上一个回复你的 agent（第 6.1、8 节） | 用户已确认（2026-12-09） |
| 手机接续 | 延后，先做本机协作 | 用户已确认（2026-12-09） |
| 里程碑顺序 | M2、M3 照原计划；M4 只做实测，与 M2 同时进行（第 12 节） | 用户已确认（2026-12-09） |
| agent 的个人设置 | 沿用你本机 CLI 的个人设置：Claude 的设置、插件和 MCP，Codex 的 `config.toml`；agent 之间的差别只靠每次运行叠加的参数（第 5 节） | 用户已确认（2026-12-09） |
| Codex 的对话运行 | 用 Codex App Server，以便按 agent 加载 skills；流水线任务仍用 `codex exec`（第 5.2 节） | 用户已确认（2026-12-09） |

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

**依赖**：Python 部分（核心和 `sebland serve`）仍只用标准库。npm 依赖只放在 `desktop/` 目录下。中控选定模型后，如果它的官方 SDK 是 Python 包，作为可选依赖加入，只在启用中控时需要。

## 4. 核心概念

| 概念 | 含义 |
| --- | --- |
| 项目 | 本机的一个文件夹，通常是 git 仓库。左栏列出所有项目 |
| 会话 | 项目下的一段对话，左栏在项目下面列出。一个项目可以有多个会话 |
| agent | 一份配置：用哪个 CLI、角色说明、skills、权限、模型。用 `@名字` 调用 |
| agent 会话 | agent 在某个会话里对应的 CLI 会话（Claude 的 session id、Codex 的 thread id）。同一个会话里再 @ 同一个 agent，接着上次的 CLI 会话继续 |
| 运行 | agent 的一次执行：从收到消息到给出回复，有状态、实时事件、最终回复、改动的文件和费用 |
| 任务 | 现有的流水线（design → implement → verify，独立 worktree，独立验收）。在会话里用 `/task` 发起，进度显示为任务卡片；在终端里建的任务按 `repo` 路径归到对应项目下 |
| 中控 | 一个特殊的 agent，背后是 LLM API。消息里没有 @ 时由它处理 |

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
  - Codex 个人设置里的插件和 MCP 在无人值守时是否可用，由 M4b 实测（第 13 节）。
- 项目自己的说明文件（`CLAUDE.md`、`AGENTS.md`）照常加载；sebland 的角色说明加在它们后面，不替换。
- 不改全局配置：`~/.claude`、`~/.codex` 里的文件都不写。
- 架构第 14 节的安全边界照旧：永远不使用跳过权限或关闭沙箱的参数。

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

### 5.2 Codex：对话用 App Server（细节待 M4b）

每次运行由 runner 启动一个 App Server 进程，本轮结束就退出，不常驻：

```text
codex app-server --listen stdio:// [extra_args…]
  → initialize（打开 capabilities.experimentalApi）
  → skills/extraRoots/set：~/.sebland/agents/<名字>/skills            # 只对这个进程生效（M4 B5）
  → 新开会话：thread/start（工作目录、沙箱、审批策略 never、模型、开发者说明 = instructions.md）
    接着上次：thread/resume（thread id）〔M4b〕
  → turn/start（提示词）→ 读通知，直到本轮结束
  → 关闭 stdin，等进程退出
```

- 沙箱：access = read 用 read-only，write 用 workspace-write；审批策略 never。永远不用 danger-full-access。
- thread id 从 thread/start 的返回里取，记进 thread.json。
- 停止：先发 `turn/interrupt`〔M4b〕，2 秒内本轮没有结束，就给进程组发 SIGTERM。
- 选 App Server 是为了按 agent 加载 skills：`codex exec` 没有只对一次运行生效的 skills 参数（M4 B5）。代价是要用实验性接口，事件流也是另一套。
- **M4b 要确认**（`docs/tasks/m4b-codex-app-server.md`）：
  - 各方法的参数名，通知的种类和字段，用量字段；
  - 跨进程续接，两种停止方式，会不会出现审批请求；
  - 启动耗时，个人设置里的插件和 MCP 是否可用，与 Codex 应用同时运行有没有冲突。
- **后备**：如果 M4b 发现 App Server 不可行，就退回 `codex exec`，skills 怎么加载由用户另行决定。exec 的参数顺序见 M4 B2：`-C`、`-s` 放在 `exec` 和 `resume` 之间，`--json`、`-m` 放在 `resume` 之后；角色说明用 `-c developer_instructions=…`（B4）。
- 流水线任务（架构第 7.3 节）照旧用 `codex exec`，不受影响。

## 6. 对话与运行

### 6.1 发消息

- **有 @**：每个被 @ 的 agent 各起一个运行，并行执行。
- **没有 @**：交给中控。中控还没启用时，界面默认发给本会话里上一个回复你的 agent，输入框上方显示这条消息会发给谁，可以改；会话里还没有 agent 回复过时，提示用 @ 指定。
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

这样你可以直接说「@codex 按 @claude 上面的方案实现」，不需要复制粘贴。单条回复超过 4000 字符时截断，附上全文的文件路径（`runs/<rid>/reply.md`），agent 需要时可以自己去读。总长度上限先按 2 万字符设计，超出时从最早的内容开始省略，用起来再调。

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
- **不自动提交**：对话模式下，agent 的改动留在工作区。界面显示 diff，由你点「提交」，sebland 才提交（M1 已经证实 Codex 在沙箱里无法 `git add`）。合并仍由你决定。
- 流水线任务照旧，总是使用自己的 worktree。

## 8. 中控 agent

### 8.1 做什么

理解你的需求 → 决定交给哪些 agent → 写清楚给每个 agent 的指令 → 分派 → 等结果 → 汇总；需要你拍板时停下来问你。

### 8.2 怎么实现

- **循环由 sebland 自己托管**：工具都是本机进程（启动 CLI、读项目文件），而且分派给可写 agent 前要你确认，所以用「调用模型 → 执行工具 → 再调用模型」的手写循环，不依赖任何托管平台。
- **不阻塞**：`delegate` 立刻返回运行编号。运行结束时，sebland 把结果作为新消息交给中控，中控再继续。agent 跑十几分钟，中控也不会一直挂着请求。
- **分派前确认**：中控要让可写 agent 干活时，对话里出现卡片「中控准备让 @codex 做：……　[执行] [修改] [取消]」。每个 agent 可以单独设置成免确认。
- **花费上限**：每个会话有 token 或费用上限，每次调用记录用量。

**给中控的工具**：

| 工具 | 作用 |
| --- | --- |
| `list_agents` | 列出可用的 agent 及其角色说明摘要 |
| `delegate(agent, instructions)` | 起一个运行，立刻返回运行编号 |
| `run_status(run_id)` | 查运行状态和最终回复 |
| `start_task(title, goal, accept)` | 发起流水线任务 |
| `ask_user(question, options)` | 在对话里向你提问，等你回答 |
| `read_file(path)`、`list_files(path)` | 只读查看当前项目的文件，限定在项目目录内 |

### 8.3 provider 接口（模型 API 留空）

```python
class LLMProvider(Protocol):
    def complete(
        self, *, system: str, messages: list[dict], tools: list[ToolSpec],
        on_text: Callable[[str], None] | None = None,
    ) -> Completion: ...
```

- sebland 内部用统一的格式：消息角色分为 user、assistant、tool；工具定义为名字、说明和 JSON Schema；返回文本、工具调用列表、结束原因和用量。
- 每家模型 API 写一个适配器，负责转换格式；中控逻辑本身与模型无关。
- 优先使用各家官方的 SDK（作为可选依赖）；没有 Python SDK 的再直接调 HTTP。
- 选定模型 API 之后，再出一张实测卡，确认工具调用、流式输出、费用字段。

```toml
[orchestrator]
provider = ""          # 空 = 不启用中控；以后填入选定的 provider
model = ""
api_key_env = ""       # 从哪个环境变量读 key；key 本身不写进任何文件
base_url = ""          # 只用这里的显式配置，不从环境变量继承
max_cost_usd_per_thread = 0   # 0 = 不限
```

`base_url` 不从环境继承，是因为在 Claude 桌面 app 的终端里启动时，环境中会带着指向 app 内部代理的 `ANTHROPIC_BASE_URL`（见 M1 审核）。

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
TaskSummary  {id, title, status, stage, updated_at}  # 与 sebland ls --json 的一项相同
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
| `POST /api/tasks/{id}/{action}` | 见下 | 与对应命令加 `--json` 的输出相同 |
| `GET /api/stream` | — | SSE：左栏状态和系统通知（第 9.5 节） |

**发消息的规则**：

- 文本里的 `@名字`（前面不是字母、数字或 `@`）就是收件人。名字必须是已有的 agent，否则 422，并列出可用的名字。
- 没有 @ 时用 `to`。`to` 也没有时，中控启用就交给中控（M7），否则 422（「请用 @ 指定 agent」）。默认收件人（上一个回复你的 agent）由界面算出来放进 `to`，服务端不猜。
- 每个收件人起一个运行。服务端先写 `message.user` 事件和各个运行的 `run.status`（queued），再启动 runner，然后返回 202。
- `/task` 开头的消息：第一行 `/task` 后面是标题，其余各行是目标。用项目的 `base` 和 `accept` 新建流水线任务，在后台运行（M3）；项目没有设置 `accept` 时 422。

**流水线任务的操作**：`{action}` 对应 M2 的命令。服务端不需要 `--no-run`，需要继续运行时都在后台继续。

| action | 请求 |
| --- | --- |
| `answer` | `{"qid", "text"}`，一次答一题 |
| `approve` | `{}` |
| `retry` | `{"from": "design"\|"implement"\|"verify", "reset"?: true}`。带 `reset` 前，界面先弹窗列出将要执行的 git 命令，你确认后才发送 |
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
| `file.change` | `{"path", "kind": "edit"\|"create"\|"delete", "outside"}` | 从工具调用识别出的文件改动；`outside` 为 true 表示在工作目录之外 |
| `usage` | `{"models": [名字], "input_tokens", "output_tokens", "cache_read_tokens"?, "cache_write_tokens"?, "reasoning_tokens"?, "cost_usd"?}` | 本次运行的用量。`cost_usd` 是 CLI 按 API 价格折算的金额，订阅登录时不实际扣费 |
| `message.agent` | `{"text", "truncated"}` | 运行的最终回复，全文另存 `runs/<rid>/reply.md`；第 6.3 节共享的就是它 |
| `task.created` | `{"task", "title"}` | 用 `/task` 建了流水线任务 |
| `thread.update` | `{"title"?, "mode"?, "workdir"?, "reset_agents"?: [名字]}` | 会话本身的变化 |
| `notice` | `{"level": "info"\|"warn", "text"}` | 提示，例如「@codex 的配置变了，这次新开会话」「@claude 改了工作目录之外的文件」 |

**Claude 的映射**（依据 A1 样本 `docs/probes/m4/claude-a1.jsonl`，M5 用它做测试数据）：

| CLI 输出 | 转成 |
| --- | --- |
| `system` / `init` | 记下 `session_id`、`model`；`run.status`（running） |
| `stream_event` 中 `content_block_delta` 的 `text_delta` | `text.delta`；item 为「`message_start` 里的消息 id + `#` + 块的 index」 |
| `assistant` 消息里的 `text` 块 | `text.done`，对应同一消息里最近开始的文字块 |
| `assistant` 消息里的 `tool_use` 块 | `tool.start`（item 为 tool_use 的 id）；写文件类工具（Edit、Write、NotebookEdit 等）另出 `file.change` |
| `user` 消息里的 `tool_result` 块 | `tool.end`（item 为 `tool_use_id`，ok 为 `not is_error`） |
| `result` | `message.agent`（`result.result`）、`usage`（见下）、`run.status`：`is_error` 为真或 `subtype` 不是 success 时为 failed；`permission_denials` 放进 denials |
| 其他（`system` / `status`、`rate_limit_event`、`input_json_delta`） | 不转，只留在原始输出里 |
| 进程结束了，但没有 `result` | 停止请求引起的记为 stopped，否则记为 failed，error 写退出码和 stderr 的最后几行 |

**Codex（App Server）的映射**〔M4b〕：

- agent 消息的增量转 `text.delta`，完整的 agent 消息转 `text.done`；
- 命令执行、文件改动、MCP 工具调用的开始和完成，转 `tool.start`、`tool.end`，文件改动另出 `file.change`；
- 本轮用量转 `usage`；本轮结束时，最后一条 agent 消息转 `message.agent`，再出 `run.status`。

具体的通知名和字段由 M4b 补进这里。

**用量**：

- Claude：把 `result.model_usage_since_last_result` 中各模型的数据相加，`costUSD` 相加得到 `cost_usd`。这个字段包括上一次被停止的那一轮的用量。
- Codex：用量按线程累计〔M4b 确认〕，本次用量 = 本次的累计值 − 上次记下的累计值。

### 9.5 实时推送（SSE）

- `GET /api/threads/{tid}/stream?after=<游标>`：先补发游标之后的事件（与 9.3 节的读取接口一样，省略已结束运行的 `text.delta`），再实时推送新事件。响应头为 `Content-Type: text/event-stream` 和 `Cache-Control: no-store`。每条事件一帧：

  ```text
  id: <游标>
  event: <type>
  data: <Event 的 JSON，写在一行里>

  ```

- **心跳**：服务端每 15 秒发一行注释 `: ping`。M4 C3 实测，窗口关闭后，服务端要到下一次写入才发现连接已断；有心跳，断开的连接最迟 15 秒内就能清理掉。写入失败（BrokenPipe、ConnectionReset）时结束这条连接。
- **发现新事件**：服务端每 0.2 秒检查一次 `events.jsonl` 的长度，只用标准库，不依赖文件系统通知。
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
    thread.json                           # 第 9.3 节 Thread 的字段，另加 agents.<名字>.seen（事件游标）
    thread.lock                           # 改 thread.json 时加锁
    events.jsonl                          # 第 9.4 节
    runs/<rid>/
      run.json                            # 第 9.3 节 Run 的字段
      prompt.md                           # 发给 CLI 的完整输入
      raw.jsonl                           # CLI 的原始输出（Codex 为 JSON-RPC 往来），排查用
      stderr.log
      reply.md                            # 最终回复全文
      runner.pid                          # 运行期间存在，格式和用法与 M2 相同
  tasks/...  worktrees/...                # 已有；会话的 worktree 是 worktrees/t-<tid>
```

- JSON 文件都先写临时文件再 `os.replace`，与 `state.json` 相同。`thread.json` 由服务和 runner 共同修改，读改写时对 `thread.lock` 加锁。
- 每个运行由一个后台 runner 进程执行，沿用 M3 的后台启动方式。服务只负责建运行、启动 runner、停止和读取文件。app 关闭后 runner 继续运行，事件照常写进文件。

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
  - **中间**：消息流，包括你、各个 agent、中控和任务卡片。agent 的输出实时流式显示；工具调用和改动的文件可以折叠。被拒绝的操作和工作目录之外的改动，标在对应的工具调用上。输入框支持 `@` 补全（列出 agent 和它的说明）和 `/task`。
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
| M3 后台运行与并行 | 草稿，待答复 | M2 |
| M4 客户端实测与接口 | 已完成：Codex 实测，Claude 据此定稿第 5、9 节（本文 v0.3） | — |
| **M4b Codex App Server 实测** | 用户决定对话里的 Codex 用 App Server 之后补测（`docs/tasks/m4b-codex-app-server.md`），结论补进第 5.2、9.4 节。只做实测，可以和 M3、M6 同时进行 | — |
| **M5 本地服务** | 项目、会话、agent 配置、对话运行（续接、上下文共享、写锁、停止）、`sebland serve`、SSE | M3、M4b |
| **M6 桌面客户端** | Electron + React：左栏、对话区、@ 补全、实时输出、任务卡片、通知。先用假服务对接第 9 节的契约，与 M5 并行（`docs/tasks/m6-desktop.md`） | 第 9 节契约 |
| **M7 中控** | provider 接口、托管循环、分派工具、确认卡片、花费上限。provider 由你选定后，先出一张实测卡 | M5、M6 |
| 以后 | 手机接续、接入 Gemini 等第三个 CLI、独立 worktree 之外的更多隔离方式 | — |

**M5 + M6 完成时就可以开始用**：打开 app，选项目，@claude 讨论方案、@codex 写代码，实时看到过程，随时停止，改动由你决定是否提交。M7 之后，不 @ 也能让中控来安排。

## 13. 待确认

第一轮的 6 条建议已在 2026-12-09 由用户全部确认，写进了第 2 节。M4 之后新发现的问题：

1. **Codex 个人设置里的插件和 MCP**：你的 Codex 设置里有 computer-use、浏览器类插件和 aws-mcp 等 MCP 服务器。对话里的 Codex agent 沿用这些设置，审批策略又是 never；如果这些工具在无人值守时可以直接调用，agent 就可能操作桌面、浏览器或 AWS。M4b 会确认它们是否可用（只看是否出现，不实际调用）。如果可用，建议给 agent 配置加一个可选的禁用清单，默认禁用 computer-use 和浏览器类插件。到时再请你决定。

## 附录：Obsidian 需求笔记

2026-12-09 已按用户要求更新 Obsidian `Project/sebLand/` 中的项目主页、功能清单、迭代计划和技术方案摘要：第三轮改为桌面客户端，第四轮为中控，手机接续改为「以后」。
