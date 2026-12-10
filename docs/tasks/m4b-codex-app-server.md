# M4b Codex App Server 实测

- **状态**：待开始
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

- [ ] D1–D10 在交接里都有结论：命令或方法（去掉个人信息）、Codex 版本、结果、对 `docs/client.md` 第 5.2、9.4 节的影响。做不了的写明原因。
- [ ] `docs/probes/m4b/` 里有 D4 的样本，包含至少一次命令执行、一次文件改动和本轮结束；`grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m4b/` 没有输出。
- [ ] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m4b/`。
- [ ] 交接里记录的两个全局配置文件，开始和结束时的 `shasum` 一致；不一致时写明发现的时间和可能的来源。
- [ ] 实测结束后没有遗留的 app-server 或测试进程（ChatGPT 应用自己的进程除外）。
- [ ] 交接里记录了用量。

## 待确认

<!-- 执行中发现需要改设计的地方写在这里。 -->

## 交接

- **分支与提交**：
- **改动**：
- **验证**：
- **未完成 / 下一步**：
