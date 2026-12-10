# M4 客户端实测

- **状态**：待开始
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

- [ ] A1–A7、B1–B6、C1–C3 在交接里都有结论：命令（去掉个人信息）、CLI 版本、结果、对 `docs/client.md` 的影响（照原设计 / 需要改哪里）。做不了的写明原因。
- [ ] `docs/probes/m4/` 里有 A1、B1 的样本，各自至少包含一次工具调用和最后的结果事件；`grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m4/` 没有输出。
- [ ] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m4/`。
- [ ] 交接里记录的两个全局配置文件，开始和结束时的 `shasum` 一致。
- [ ] 交接里记录了总花费。

## 待确认

1. （Claude 起草时补充）`docs/client.md` 第 13 节第 1 条（桌面壳用 Electron）确认之前，C1–C3 先不做。如果改用 Tauri，C1 改为测 Tauri，并且要先安装 Rust。
   - **答复**（2026-12-09）：用户已确认用 Electron，C1–C3 照做。

## 交接

<!-- 完成时由 agent 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 实际运行过的命令和结果；没运行的写明原因 -->
- **〔实测〕结论**：
- **花费**：
- **未完成 / 下一步**：交接后由 Claude 根据结论定稿 `docs/client.md` 第 5、9 节，用户确认后再起草 M5、M6 的卡。
