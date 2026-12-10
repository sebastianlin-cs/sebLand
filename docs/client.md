# sebLand 客户端与多 agent 协作设计

版本 0.2 · 2026-12-09 · 状态：**草案**。产品决定已确认（第 2 节）；接口契约等 M4 实测后定稿

本文设计 sebLand 的下一阶段：一个本地桌面客户端，用对话的方式指挥多个 agent 协作。命令行、任务流水线、状态文件等核心部分仍以 `docs/architecture.md` 为准，本文只描述在它之上新增的部分。

- 标 **〔实测〕** 的地方要等 M4 在本机实际验证；M4 完成后由 Claude 复核定稿。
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
| 前端技术 | React + Vite | 用户已确认（2026-12-09） |
| 前端由谁实现 | Codex（与后端各开一个会话并行） | 用户已确认（2026-12-09） |
| 工作目录 | 默认直接在项目目录工作，会话可以切换成独立 worktree；同一目录同一时间只有一个可写运行（第 7 节） | 用户已确认（2026-12-09） |
| 提交 | 对话模式不自动提交，改动由你在界面上看过 diff 后决定（第 7 节） | 用户已确认（2026-12-09） |
| @ 多个 agent | 并行执行，可写的 agent 排队（第 6.1、7 节） | 用户已确认（2026-12-09） |
| 中控的模型 | 先留出 provider 接口，具体用哪家模型 API 由用户以后选定；选定前不启用中控，没有 @ 的消息发给上一个回复你的 agent（第 6.1、8 节） | 用户已确认（2026-12-09） |
| 手机接续 | 延后，先做本机协作 | 用户已确认（2026-12-09） |
| 里程碑顺序 | M2、M3 照原计划；M4 只做实测，与 M2 同时进行（第 12 节） | 用户已确认（2026-12-09） |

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
  R --> X[codex exec]
  S -->|中控| L[LLM provider API]
  T[终端里的 sebland 命令] --> F
```

- **核心逻辑留在 Python**：状态层、runner、适配器、git 操作都已有完整的测试，不在 Node 里重写。新增的会话和中控逻辑也写在 Python 里。
- **后端是普通的本地 HTTP 服务**（`sebland serve`）。开发时可以直接用浏览器 + Vite 调试界面；以后做手机接续，也可以直接复用它。
- **桌面壳只做壳该做的事**：开窗口、启动和关闭后端、系统通知。
- **文件仍是唯一的状态来源**：界面和终端里的 `sebland` 命令看到的是同一份数据，可以混着用。
- **agent 在后台 runner 进程里运行**（M3 提供）：关掉窗口不会打断正在干活的 agent，重新打开后从文件中恢复显示。

**桌面壳选 Electron**：本机有 Node v24，没有 Rust。Electron 只需要 npm 依赖；Tauri 更轻，但要先装 Rust 工具链，原生部分也更难排错。Electron 安装包较大（约 200 MB），个人使用可以接受。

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
~/.sebland/agents/<名字>/
  agent.toml          # 用哪个 CLI、权限、模型
  instructions.md     # 角色说明：这个 agent 是谁、负责什么、怎么交付
  skills/<skill>/SKILL.md   # 这个 agent 专属的 skills
```

```toml
# ~/.sebland/agents/codex/agent.toml
name = "Codex 程序员"
runtime = "codex"        # claude | codex（以后加 gemini 等）
access = "write"         # read：只读；write：可以改项目文件
model = ""               # 空 = 用 CLI 默认模型
extra_args = []
env_passthrough = []     # 与架构第 7.8 节的白名单规则相同
```

- 首次运行时生成两个默认 agent：`@claude`（架构师，只读）和 `@codex`（程序员，可写）。你可以再加，例如 `@reviewer`（Claude、只读、带代码审查 skills）。
- 在界面上可以编辑这些配置；文件和界面是同一份数据。
- 架构第 14 节的安全边界照旧：永远不使用跳过权限或关闭沙箱的参数。

**映射到 CLI 参数**（〔实测〕项由 M4 确认）：

| | Claude Code | Codex |
| --- | --- | --- |
| 角色说明 | `--append-system-prompt-file instructions.md`；〔实测〕也可以用 `--agents` + `--agent` 定义主 agent | 〔实测〕用 `-c` 配置覆盖传入开发者说明，或者拼在提示词开头 |
| skills | 〔实测〕把 `skills/` 包装成插件目录，用 `--plugin-dir` 加载，只对这个 agent 生效 | 〔实测〕Codex 已支持 skills 和插件；如何只对某一个 agent 生效待查。不能给每个 agent 单独设 `CODEX_HOME`，否则登录信息也会分开 |
| 只读 | `--permission-mode plan` | `-s read-only` |
| 可写 | 〔实测〕非交互模式下没人回答权限询问：`acceptEdits` 加上允许的工具清单，能否完成改代码和跑测试 | `-s workspace-write` |
| 新开会话 | `--session-id <sebland 生成的 UUID>`，开始前就知道会话编号 | 〔实测〕从 `--json` 事件里读出 thread id |
| 接着上次 | `--resume <session id>`；〔实测〕角色说明等参数是否每次都要再传 | `codex exec resume <thread id>`；〔实测〕续接时还能传哪些参数（`-C`、`-s`、`--json`） |
| 实时输出 | 〔实测〕`--output-format stream-json`（可能还要 `--verbose`），加 `--include-partial-messages` | `--json`（JSONL 事件，M1 已在用） |

- 项目自己的说明文件（`CLAUDE.md`、`AGENTS.md`）照常加载；sebland 的角色说明加在它们后面，不替换。
- 不改全局配置：`~/.claude`、`~/.codex` 里的设置和已装的插件都不动，agent 之间的差别全部通过每次运行的参数实现。

## 6. 对话与运行

### 6.1 发消息

- **有 @**：每个被 @ 的 agent 各起一个运行，并行执行。
- **没有 @**：交给中控。中控还没启用时，发给本会话里上一个回复你的 agent，输入框上方显示这条消息会发给谁，可以改；会话里还没有 agent 回复过时，提示用 @ 指定。
- **`/task`**：把这条消息变成一个流水线任务（现有的 design → implement → verify），在对话里显示为任务卡片；卡片上的按钮对应 answer、approve、retry、stop、accept、reject、clean。

### 6.2 接着上次的会话

同一个会话里，同一个 agent 第一次被 @ 时新开 CLI 会话，之后都接着这个 CLI 会话（resume），所以它记得之前聊过什么。界面上有「新开会话」按钮，可以让它从头开始。

流水线任务仍按架构第 7.5 节，每次完整重跑、不续接，以保证可以复现。两种方式各用在各自的场景里。

### 6.3 agent 之间共享上下文

每次运行时，sebland 拼给 agent 的输入是：

1. 你这条消息；
2. 本会话里它还没看过的内容：你的消息和其他 agent 的最终回复。第一次被 @（或新开会话）时是之前的全部内容，之后是它上次运行以来的新内容。

这样你可以直接说「@codex 按 @claude 上面的方案实现」，不需要复制粘贴。过长的回复会截断，并附上全文的文件路径，agent 需要时可以自己去读。总长度上限先按 2 万字符设计，用起来再调。

### 6.4 一次运行

- **状态**：排队、运行中、完成、失败、已停止。
- **实时事件**：各 CLI 的输出统一转成同一种事件格式（第 9 节），推送到界面。
- **结果**：agent 的最终回复、改动了哪些文件（只统计可写运行：运行前后对比 `git status` 和 diffstat）、CLI 报告的费用或 token 用量。
- **停止**：界面上的停止按钮，与 M2 的 stop 机制相同：通知 runner，由 runner 清理整个子进程组。
- **agent 提问**：对话模式下不需要第 5.6 节的结构化输出。agent 有问题就直接在回复里问，你再 @ 它回答即可。流水线任务仍使用 StageResult。

## 7. 工作目录与并发

- **默认直接在项目目录里工作**，和 Claude、Codex 桌面版一样。
- **写锁**：同一个目录，同一时间只允许一个可写的运行；只读运行不受限制。第二个可写运行进入排队，界面显示「等待 @codex 完成」。
- **独立 worktree（可选）**：会话可以切换成「独立 worktree」模式。这个会话第一次有可写运行时，建立分支 `sebland/t-<会话编号>` 和对应的 worktree（复用 `gitops.ensure_worktree`），会话里所有 agent 都在那里工作。这样多个会话可以同时改同一个仓库，各自的改动分开审阅。
- **工作目录确定后不再变**：会话切换模式时，各 agent 都要新开 CLI 会话（Claude 的会话按目录保存，换了目录就接不上〔实测〕）。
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

## 9. 本地服务（`sebland serve`）

- 用 Python 标准库 `ThreadingHTTPServer`，**只监听 127.0.0.1**，端口随机。启动后在 stdout 输出一行 JSON：`{"port": …, "token": …}`，供桌面壳读取。
- **安全**：所有 `/api` 请求都要带 `Authorization: Bearer <token>`；`Host` 必须是 `127.0.0.1:<port>`（防 DNS rebinding）；带 `Origin` 头时必须与服务同源，否则拒绝。浏览器里任何网页都能向 localhost 发请求，而这个服务能让 agent 改代码，所以这几条缺一不可。
- **界面由同一个服务提供**：`sebland serve --ui <目录>` 同时提供构建好的界面文件（不需要令牌），界面和接口同源，不用放开跨源访问。桌面壳通过 preload 把令牌交给界面；开发时用 Vite 的代理转发 `/api`，由代理带上令牌。
- **实时推送用 `fetch` 读取流**：浏览器自带的 `EventSource` 不能加 `Authorization` 头。
- **接口草图**（M4 定稿成完整契约）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET/POST /api/projects` | 列出、添加项目 |
| `GET/POST /api/projects/{pid}/threads` | 列出、新建会话 |
| `GET /api/threads/{tid}/messages?after=` | 读消息 |
| `POST /api/threads/{tid}/messages` | 发消息：解析 @，起运行 |
| `POST /api/runs/{rid}/stop` | 停止运行 |
| `GET/PUT /api/agents[/{name}]` | 查看、修改 agent 配置 |
| `POST /api/tasks/...` | 流水线任务的各项操作，对应 M2 的命令 |
| `GET /api/events?thread=` | SSE：消息、运行状态、实时输出、任务变化 |

- **事件格式**（〔实测〕各 CLI 的原始事件后定稿）：每个运行写 `runs/<rid>/events.jsonl`，每行 `{"ts", "type", "data"}`。`type` 取 `text.delta`、`text.done`、`tool.start`、`tool.end`、`file.change`、`run.status`、`cost` 之一。原始输出另存，方便排查。服务读取这些文件，推给界面。

**数据目录**（在架构第 5.1 节的基础上新增）：

```text
~/.sebland/
  agents/<名字>/...                 # 第 5 节
  projects/<pid>/project.json       # 名称、路径、默认 base、默认验收命令
  projects/<pid>/threads/<tid>/
    thread.json                     # 标题、模式（项目目录 / worktree）、各 agent 的 CLI 会话编号
    messages.jsonl                  # 你、agent、中控的消息，以及任务卡片
    runs/<rid>/                     # prompt.md、events.jsonl、原始输出、结果
  tasks/...  worktrees/...          # 已有
```

## 10. 桌面客户端

- **目录**：仓库里新建 `desktop/`，包含 Electron 主进程、preload 和 React + Vite 界面。preload 只暴露最少的接口；开启 `contextIsolation`，关闭 `nodeIntegration`，设置 CSP。
- **主进程**：找到 `sebland` 命令并启动 `sebland serve`，读取端口和令牌后加载界面。退出时关闭后端，但后台 runner 继续运行。同一时间只开一个 app 实例；界面里的外部链接用系统浏览器打开。
- **环境变量**：从 Finder 或 Dock 打开的 app 拿到的 `PATH` 很短，找不到 `~/.local/bin` 里的 `sebland`、`claude`、`codex`。启动后端前先读取登录 shell 的环境（类似 VS Code 的做法）〔实测〕。
- **系统通知**：运行结束，或者有 agent、中控在等你时，弹出 macOS 通知。
- **界面**：
  - **左栏**：项目列表（「添加项目」用来选文件夹）→ 展开后是会话列表；每个会话旁有状态点：运行中、等你、完成。
  - **中间**：消息流，包括你、各个 agent、中控和任务卡片。agent 的输出实时流式显示；工具调用和改动的文件可以折叠。输入框支持 `@` 补全（列出 agent 和它的说明）和 `/task`。
  - **右侧（可折叠）**：当前会话的改动 diff、运行列表、费用。
- **构建**：`npm run dev` 用于开发；`npm run package` 在本机打出未签名的 .app，自己使用。〔实测〕本机构建、打包和首次打开（Gatekeeper）是否顺利。

## 11. 与现有设计的关系

- **架构第 1 节「不做」**：去掉「图形界面」；`sebland serve` 只在 app 打开时运行，后台 runner 只在有任务时运行，仍然没有常驻服务。
- **M2、M3 照旧**：M2 的 stop 和继续运行机制、M3 的后台 runner，都是客户端的基础。
- **手机接续延后**：原 M4 卡改为 `docs/tasks/later-phone.md`，状态「延后」。到时候大概率不再走 SSH，而是让手机直接打开本地服务的网页（需要把访问限制在可信网络里，例如 Tailscale），具体到时再设计。
- **环境变量白名单**（架构第 7.8 节）同样适用于对话中启动的 CLI。
- **`AGENTS.md` 的技术栈**：M6 开始前要补上 `desktop/` 的 Node 技术栈。这是共同规则，由用户确认后修改。

## 12. 里程碑

| 里程碑 | 内容 | 依赖 |
| --- | --- | --- |
| M2 人工介入与恢复 | 照旧，已可派活 | — |
| M3 后台运行与并行 | 照旧（草稿，待答复） | M2 |
| **M4 客户端实测与接口** | Codex 实测第 5、7、9、10 节标〔实测〕的项（`docs/tasks/m4-client-probe.md`）；Claude 据此把第 5、9 节定稿成接口契约（HTTP 接口、事件格式、数据文件）。不写代码，可以与 M2 同时进行 | — |
| **M5 本地服务** | 项目、会话、agent 配置、对话运行（续接、上下文共享、写锁、停止）、`sebland serve`、SSE | M3、M4 |
| **M6 桌面客户端** | Electron + React：左栏、对话区、@ 补全、实时输出、任务卡片、通知。先用假数据对接第 9 节的契约，与 M5 并行 | M4 |
| **M7 中控** | provider 接口、托管循环、分派工具、确认卡片、花费上限。provider 由你选定后，先出一张实测卡 | M5、M6 |
| 以后 | 手机接续、接入 Gemini 等第三个 CLI、独立 worktree 之外的更多隔离方式 | — |

**M5 + M6 完成时就可以开始用**：打开 app，选项目，@claude 讨论方案、@codex 写代码，实时看到过程，随时停止，改动由你决定是否提交。M7 之后，不 @ 也能让中控来安排。

## 13. 待确认

第一轮的 6 条建议已在 2026-12-09 由用户全部确认，写进了第 2 节。M4 实测和定稿接口时发现的新问题记在这里。

（暂无）

## 附录：Obsidian 需求笔记

2026-12-09 已按用户要求更新 Obsidian `Project/sebLand/` 中的项目主页、功能清单、迭代计划和技术方案摘要：第三轮改为桌面客户端，第四轮为中控，手机接续改为「以后」。
