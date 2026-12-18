# sebLand

[English](README.md) · **简体中文**

**在 Mac 上管理多个代码项目、会话和后台任务。** 你可以让 Codex 在独立的 Git worktree 里改代码，切到另一个项目继续讨论，再从工作台直接回到等你确认的请求。sebLand 提供桌面客户端和命令行工具，两者共用本地服务的数据。

[桌面版 0.3.0](https://github.com/sebastianlin-cs/sebLand/tree/desktop-v0.3.0) · [桌面使用指南](desktop/README.md) · [架构设计](docs/architecture.md) · [服务接口](docs/client.md)

## 先试一下

使用 macOS、Node.js 24 和 npm。从仓库根目录执行以下命令。

```sh
cd desktop
npm ci
npm run dev
```

默认启动内存模拟服务，无需 Python、模型账号或 API 密钥。打开「示例项目 → 项目讨论」，输入 `@`，从弹出的列表选择 Codex，再发一句「检查项目入口」。你可以看到模拟回复、工具调用和文件改动。重启模拟服务会清空消息和任务。

## 项目与会话

| 想做什么 | 快捷键 |
| --- | --- |
| 按项目、标题、分支或编号查找会话，恢复归档或重开项目 | `⌘ K` |
| 看哪些任务正在运行，哪些确认、问题或验收在等你 | `⌘ J` |
| 在当前会话正文和工具输出中查找 | `⌘ F` |
| 在当前项目新建会话 | `⌘ N` |
| 回到前一个会话或前进 | `⌘ [`、`⌘ ]` |
| 置顶、重命名或归档当前会话 | `⌘ ⌥ P`、`⌘ ⌥ R`、`⌘ ⇧ A` |

点项目名回到上次会话，点旁边的箭头折叠列表。右键会话即可置顶、改名或归档。关闭项目和归档会话只改变本机列表，保留记录、文件、分支和 worktree。要恢复时，打开会话库的「已归档」或「已关闭项目」。

桌面版会记住项目顺序、折叠状态、置顶和上次选择。未发送的消息草稿、阅读位置和前进后退记录只在当前窗口保留。退出或刷新前，请先保存需要的草稿。

## 接入真实仓库

先退出模拟版。需要 Git、Python 3.12 或更高版本、uv，以及已安装并登录的目标 agent CLI。从仓库根目录运行，若之前已装好桌面依赖可跳过 `npm ci`。

```sh
uv sync
cd desktop
npm ci
SEBLAND_DESKTOP_BACKEND="$PWD/../.venv/bin/sebland" npm run dev
```

开发服务器会自行启动后端。选择「添加项目」并选中本地 Git 仓库，再点项目名旁的加号创建会话。默认在项目目录中工作；勾选「使用独立 worktree」后，首次运行会从当前 HEAD 创建独立分支，不带入未提交的修改。

直接对话只需登录你选择的 CLI。默认 Codex 有写权限，Claude 只读。真实运行会使用对应账号，可能产生费用。完整的任务流水线会依次调用 Claude 和 Codex，最后运行你指定的验收命令。DeepSeek 中控可按需另行启用。

## 命令行安装与开发

需要 Python ≥ 3.12、uv 和 Git；运行时只使用 Python 标准库，开发依赖为 pytest。

在当前 checkout 的仓库根目录执行：

```sh
uv sync
uv run pytest
uv tool install -e .
```

上述命令已在 Python 3.12 上验证，测试使用临时 `SEBLAND_HOME`、临时 Git 仓库和假 CLI，不访问真实的 `~/.sebland`，不调用真实 agent。`uv tool install -e .` 是可编辑安装，命令指向安装时的 checkout；保留该目录供命令使用。

安装后，在仓库外也可以执行：

```sh
sebland --help
```

下面以使用 pytest 的项目为例。把仓库路径和验收命令换成目标项目的实际值。默认基础分支是 `main`，可用 `--base` 指定其他分支。

```sh
sebland new --repo /绝对路径/Git仓库 --title "补充空列表的测试" --accept "uv run pytest" --no-edit
sebland ls
sebland ls --json
sebland show 任务编号
sebland show 任务编号 --json
```

默认数据目录为 `~/.sebland`，可通过 `SEBLAND_HOME` 覆盖；读取空列表不会创建数据目录。任务编号使用本地日期，完整编号、唯一的从头前缀和尾部缩写均可用于 `show`；匹配不存在或不唯一时退出码为 3。

`new` 可省略 `--accept` 先创建草稿，`show` 会提示缺少必填字段并返回 4。交互式终端设置了 `$EDITOR` 时，`new` 会打开它；`--no-edit` 可跳过。`ls` 默认隐藏已接受、已拒绝的任务，`--all` 显示全部。普通输出使用中文和 60 列窄屏布局，`ls`、`show` 支持 `--json`。

### 运行任务与查看日志

登录 Claude CLI 和 Codex CLI。创建任务时指定目标仓库和验收命令，在 `task.md` 里补充目标和预期结果。把下面的 `ID` 换成任务编号或唯一缩写。

```sh
sebland run ID
sebland logs ID
sebland logs ID -f
sebland show ID --json
```

任务默认在后台运行，关掉终端或断开 SSH 后会继续。加 `--fg` 可在当前终端等待结果。Claude 在原仓库读代码并写设计，再由 Codex 在任务 worktree 中实现，sebland 最后在该 worktree 执行验收。任务进入 `review` 后，可从 `show` 读取验收退出码和日志路径。若 Claude 或 Codex 提问，或配置要求审阅设计，流程停在 `waiting_user`。

`logs` 显示最新一轮阶段输出，验收期间读取 `verify.log`。加 `-f` 会跟随阶段切换，runner 结束后显示任务状态并退出。Claude 的设计输出使用 JSON，可能在阶段结束时才出现。后台 runner 自身的诊断写入 `runner.log`，路径可通过 `show` 查看。

Claude 和 Codex 默认接收基本系统变量和各自的配置目录。若需要额外的代理或认证环境变量，在 `config.toml` 的 `[claude]` 或 `[codex]` 中用 `env_passthrough` 列出变量名，值仍从当前终端读取。验收命令继承当前环境。

### 启动本地服务

在当前 checkout 的仓库根目录启动：

```sh
uv run sebland serve
```

服务只监听 `127.0.0.1`。启动时在 stdout 输出一行 JSON，包含本次监听端口和访问令牌。HTTP API 请求使用 `Authorization: Bearer <token>`，接口见 [客户端契约第 9 节](docs/client.md#9-本地服务sebland-serve接口契约)。可用 `--port` 指定端口，或用 `--ui` 提供构建后的静态界面目录。退出服务后，后台对话和流水线继续运行。

对话里的 Claude 和 Codex agent 沿用本机 CLI 的登录和设置。在桌面输入框键入 `@`，从列表选择 Codex 后发送消息。默认 Codex agent 可在工作目录里改文件和跑测试，界面会实时显示输出和工具调用。再次选择同一 agent 会接着上次的 Codex 线程，也可从会话设置里重开。Codex 的对话会出现在 Codex 客户端的历史中。

桌面开发联调使用 `SEBLAND_DESKTOP_BACKEND` 指向当前 checkout 的 `.venv/bin/sebland`，再从桌面目录运行 `npm run dev`。

### 可选的 DeepSeek 中控

在 `~/.sebland/config.toml` 的 `[orchestrator]` 中将 `provider` 设为 `"deepseek"` 即可启用中控。以下为仓库内置默认值，计费参数仅用于估算。

```toml
[orchestrator]
provider = ""  # 改为 "deepseek" 启用中控
model = "deepseek-v4-pro"
api_key_env = "DEEPSEEK_API_KEY"
base_url = "https://api.deepseek.com"
reasoning_effort = "low"  # "none" 关闭思考
max_tokens = 8192        # 输出上限，含思考
timeout_s = 300          # 整次模型请求
io_timeout_s = 45        # 单次读写
max_cost_usd_per_thread = 1  # 每个会话的美元上限，0 表示不限
price_cache_hit = 0.044  # 每百万 token 的美元单价
price_cache_miss = 1.32
price_output = 3.96
```

可以把 key 设为环境变量 `DEEPSEEK_API_KEY`，或设为 `api_key_env` 指定的变量。变量未设置时，sebland 会读取 macOS 钥匙串。从访达启动桌面 app 时，可用下列命令把 key 存进钥匙串，在命令提示时输入。

```sh
security add-generic-password -a deepseek -s sebland-deepseek -w
```

启动本地服务后，可用 `GET /api/orchestrator` 查看中控是否就绪。中控启用时，发送消息只选一个 agent 会直接发给它，没选或选了两个及以上会交给中控。中控可以按顺序分派 agent、附上前一轮的回复，并用卡片等待你确认可写运行或回答问题。

中控分派的运行中，agent 会在回复末尾写一段「【交接】」。中控根据这段交接和运行状态安排下一步，通过运行编号或文件路径把产物交给下一个 agent。已有会话的历史可能含有旧格式的输入，建议新开会话。

点「停止中控」会停止模型调用并取消待处理卡片，已分派的 agent 运行会继续。再发一条交给中控的消息即可恢复处理。中控按配置的单价估算费用，超时、流中断和手动停止时也会估算用量。每次调用前检查会话费用，达到 `max_cost_usd_per_thread` 后等待你提高上限并再次发消息。设为 `0` 表示不限，实际费用最多可能超出上限一次调用的金额。

### 人工介入与恢复

根据任务当前状态选用命令。这里的 `ID` 可以是完整任务编号或唯一缩写。

```sh
sebland answer ID Q1 "回答内容"
sebland approve ID
sebland retry ID --from implement
sebland stop ID
sebland accept ID
sebland reject ID
sebland clean ID
```

答完全部问题、批准设计或重试时，任务会在后台继续。加 `--no-run` 可先保存状态，再执行 `sebland run ID`。终端里运行 `sebland answer ID` 可以逐题回答，已保存的回答在中断后仍保留。

`stop` 请求正在运行的 runner 停下。状态仍是 `running` 且任务锁空闲时，`ls` 和 `show` 显示「中断」，JSON 输出中的 `interrupted` 为 `true`。用 `sebland run ID` 从当前阶段重新开始。重试会保留 `*.prev.*` 产物。`retry --reset` 需要在终端输入 `y`，会恢复任务 worktree 到初始提交并删除未忽略的未跟踪文件。

验收后可接受或驳回结果，再清理 worktree。`accept` 会给出可复制的 Git 合并命令，目标分支由你合并。`clean` 保留任务分支，worktree 有未提交改动时需显式加 `--force`。

## 打包与验证

在仓库根目录执行 `uv tool install -e .`，确保登录 shell 的 PATH 能找到 `sebland`，再在已安装依赖的 `desktop/` 中执行以下命令。

```sh
npm run typecheck
npm test
npm run build
npm run package
```

Apple Silicon 产物为 `desktop/release/mac-arm64/sebLand.app`，未签名、公证。后端单独安装。更多场景见[桌面使用指南](desktop/README.md)。

## 仓库协作

开发 sebLand 本身时，Codex 主会话负责产品规划、架构、验收和本地合并。并行开发使用独立 worktree 和分支，任务在同一张卡上派发和交接。产品可调用的 CLI 与维护仓库的分工彼此独立。

- [开发约定](AGENTS.md) · [角色分工](docs/agents/README.md) · [任务卡与版本记录](docs/tasks/README.md)
- [核心架构](docs/architecture.md) · [桌面设计与服务接口](docs/client.md)
