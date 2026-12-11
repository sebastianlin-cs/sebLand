# sebLand

工程代码的主目录为 `/Users/xinjielin/Developer/sebLand/`。项目的需求、功能清单和迭代计划记录在 Obsidian 的 `Project/sebLand/` 文件夹（`/Users/xinjielin/Documents/Seb's/Project/sebLand/`）。Obsidian 笔记继续独立保存，本仓库不会自动迁移或同步它们。

技术栈已定为 Python ≥ 3.12 + uv（运行时只用标准库，测试用 pytest）。代码尚未开始实现，目前没有安装或运行命令。

| 文档 | 用途 |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | 技术方案与接口契约，实现以此为准 |
| [docs/tasks/](docs/tasks/README.md) | 任务卡：派活、执行、交接；当前任务见其中的列表 |
| [docs/agents/](docs/agents/README.md) | 各 agent 的角色与接入方法 |
| Obsidian `Project/sebLand/` | 需求、功能清单、迭代计划、试跑记录 |

## Agent 入口

| 工具 | 仓库中的入口 | 角色 |
| --- | --- | --- |
| Claude Code | `CLAUDE.md` 导入 `AGENTS.md` 和 `docs/agents/claude.role.md` | 系统设计与技术方案 |
| Gemini CLI | `GEMINI.md` 导入 `AGENTS.md` 和 `docs/agents/gemini.role.md` | 预留 |
| Codex 及支持 AGENTS.md 的工具 | `AGENTS.md` | 通用，按任务卡工作 |
| GitHub Copilot | `.github/copilot-instructions.md` 要求读取 `AGENTS.md` | 通用 |
| 其他工具 | 按 `docs/agents/README.md` 接入 | — |

共同规则只维护在 `AGENTS.md` 中，各 agent 的分工在 `docs/agents/`。这些文件提供项目上下文，不会安装 agent、配置账号或修改各工具的全局设置。首次使用时检查工具是否实际加载了规则；不支持自动加载的工具，请显式要求它读取该文件。

参考：[Claude 项目记忆](https://code.claude.com/docs/en/memory)、[Gemini 上下文文件](https://geminicli.com/docs/cli/gemini-md/)、[Copilot 仓库指令](https://docs.github.com/en/copilot/how-tos/copilot-on-github/customize-copilot/add-custom-instructions/add-repository-instructions)。

## 从工程目录开始

```sh
cd /Users/xinjielin/Developer/sebLand
git status --short --branch
```

在终端启动 agent 时，先进入该目录；在桌面工具中，将该目录设置为项目工作目录。创建这些仓库文件不会自动更改 Codex 桌面项目的工作目录。

2026-12-09 已通过桌面项目接口验证：现有 sebLand 项目的主目录为 `/Users/xinjielin/Developer/sebLand`，且已识别为 Git 仓库。历史聊天可能仍保留原工作目录；在新开发聊天中检查 `pwd` 和仓库根目录。

## 首次提交

Git 已初始化为 `main`。如本机没有 Git 提交身份，先将下面示例替换为本人希望记录在提交中的姓名和邮箱，再执行；不要直接使用占位值。

```sh
git config --local user.name "你的姓名"
git config --local user.email "你的邮箱"
git add AGENTS.md CLAUDE.md GEMINI.md README.md .gitignore .github/copilot-instructions.md
git diff --cached --check
git diff --cached
git commit -m "chore: initialize shared agent conventions"
```

尚未添加远程仓库。需要时再指定 GitHub 或其他 Git 托管地址。

## 并行开发

轮流工作可共用主目录；同时工作必须各用独立分支和 worktree。worktree 需要先完成首次提交，它共享同一仓库历史，但有独立的文件与暂存区。

例如，在首次提交后，为 Claude 的独立任务创建工作目录：

```sh
git worktree add -b claude/first-task ../sebLand-worktrees/claude-first-task main
```

随后让 Claude 在新 worktree 目录中启动，其他 agent 使用各自目录和分支。通过 `git worktree list` 检查分配，避免两个 agent 同时修改同一工作目录。Codex 创建 worktree 时遵循桌面客户端的目录与关联要求。

派活和交接都通过任务卡进行：对 agent 说「读 `docs/tasks/<文件名>`，按卡开始」，agent 完成后在同一张卡上填写交接记录。流程见 [docs/tasks/README.md](docs/tasks/README.md)。

## 本地聊天记录副本

`.local/codex/session-exports/` 保存按时间区分的 Codex 本地聊天快照，包含可阅读的 Markdown、完整导出接口返回的 JSON 和原始 rollout 副本；`manifest.json` 记录导出时间、数量及校验值。导出时仍在进行的回复可能尚未结束，这些文件不会自动追加后续聊天。

`.local/codex/migrations/` 保存此次目录设置检查的备份。上述本地文件由 `.gitignore` 排除，不随代码提交。Codex 原始 session 保持在其管理目录中，未移动、删除或重写；副本供查阅，不会自动成为其他 agent 的 memory。

## 安装与开发

M0 已实现 `new`、`ls`、`show`、状态层和测试框架。前文「代码尚未开始实现」是初始化时的记录，当前安装与开发方式以本节为准。需要 Python ≥ 3.12、uv 和 Git；运行时只使用 Python 标准库，开发依赖为 pytest。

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

将下面的 `/绝对路径/Git仓库` 换成实际仓库路径，即可创建和查看任务（这些用法已用临时仓库验证）：

```sh
sebland new --repo /绝对路径/Git仓库 --title 测试 --accept "true" --no-edit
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

### 中控（M7）

在 `~/.sebland/config.toml` 的 `[orchestrator]` 中将 `provider` 设为 `"deepseek"` 即可启用中控。以下为默认值。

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

### M2 人工介入与恢复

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

## 桌面客户端

安装、开发与打包命令见 [桌面客户端 README](desktop/README.md)。
