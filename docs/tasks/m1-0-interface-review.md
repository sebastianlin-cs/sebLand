# M1-0 真实 CLI 实测与模块接口

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m1-interface` · `/Users/xinjielin/.codex/worktrees/m1-interface/sebLand`
- **依据**：`docs/architecture.md` 第 4、5.6、7、9、12、13 节；M0 代码（`src/sebland/`）
- **前置**：M0 已合入 main。**Claude CLI 需已登录**：用户先在终端运行一次 `claude` 完成登录（2026-12-09 探测时返回 `Not logged in`）

## 派活

### 目标

在 A、B 并行开始之前，消除两类不确定：

1. **外部 CLI 的真实行为**：把架构中标为〔实测〕的项全部实际跑一遍，结论写进架构。
2. **模块之间的 Python 接口**：在架构中新增一节「模块接口」，写清楚 A、B 交给 C 的函数、数据类和异常，让 A、B 可以各自开发，C 集成时直接对上。

本卡只产出文档和探测记录，不写 `src/`、`tests/` 代码。

### 步骤

**第一步：〔实测〕**（先做；结论可能改变第二步的设计）

在 `$TMPDIR` 下新建一个一次性的 git 仓库（含一个小 Python 文件和一个测试）。不要用 sebLand 本身或用户的其他仓库。用干净的环境运行（不继承其他 agent 会话的环境变量，例如 `env -i HOME=… PATH=…`），逐项记录命令、CLI 版本、退出码和关键输出：

1. Claude：`claude -p --permission-mode plan --output-format json --json-schema <第 5.6 节 schema>`，**提示词从 stdin 传入**。
   - 外层 JSON 中，结构化结果放在哪个字段（`structured_output`，还是 `result` 里的 JSON 字符串，或者两者都有）。
   - `plan` 模式在 `-p` 下能否读取仓库并直接结束输出。如果会停下来等待批准，就按第 7.2 节改用 `dontAsk` 加只读工具，再测一次。
   - 是否支持 stdin 传入提示词（预期支持；若不支持，记录原因，适配器改用位置参数）。
   - 记录外层 JSON 中可用于失败判断的字段（例如 `is_error`、`subtype`）和费用字段。
2. Codex：在一次性仓库的 worktree 中运行 `codex exec - -C <worktree> -s workspace-write --output-schema … -o last.json --json`。
   - 第 5.6 节的 schema（含 `["array","null"]` 写法）是否被严格模式接受。
   - 沙箱中能否运行测试、`git status`、`git diff`；`git add` 是否被挡住（提交由 sebland 来做，这一项只是记录）。
   - `last.json` 的内容是否就是 StageResult。
3. 阅读 `codex exec --help` 和官方文档，弄清 `--trust`、`--approve-for-me` 的含义。未确认之前，结论一律写「不使用」。

每项只跑必要的次数，控制额度。探测日志放在本机的 `$TMPDIR`，不提交。

**第二步：模块接口**

在 `docs/architecture.md` 第 7 节末尾新增 **7.8「模块接口」**，至少写清楚：

- **A 提供**：`StageResult` 数据类；schema 校验函数及其异常；两个提示词的渲染函数（参数和返回值）；Adapter 协议（输入：工作目录、提示词、运行目录、配置；输出：StageResult 或异常）；底层的 `run_cli()`（超时、stdout/stderr 落盘的位置）。
- **B 提供**：建立或复用 worktree（返回 base_sha、路径、分支）；自动提交（返回提交 SHA、无改动标记、diffstat）；执行验收（返回退出码、耗时、日志路径）。
- **异常与 `error.kind` 的对应**：CLI 非零退出 → `exit`，超时 → `timeout`，输出不合 schema → `bad_output`，git 失败 → `git`，StageResult 为 `blocked` → 按第 5.6 节处理。各模块抛出什么异常、由谁转换成 `error`。
- **职责**：只有 runner（C）持锁写 state/events、分配 `runs/<stage>-N`、落盘 `design.md`/`result.md`；A、B 只接收明确的路径参数，不写全局状态。
- **进程超时**：A 的 `run_cli()` 和 B 的 verify 都要做「超时后终止整个进程组」。M1 允许两份各自实现，由 C 在集成时合并到新模块 `src/sebland/proc.py`（同时把它加进第 4 节的仓库布局）。
- **M1 中 `run` 不加 `--fg` 的行为**：建议报错「后台运行将在 M3 提供，请加 --fg」，退出码 2（见下方「待确认」）。

同时按第一步结论更新第 7.2、7.3 节，去掉已经确认的〔实测〕标记；第 2 节「已定决策」表记录有变化的决定。

### 负责文件

- `docs/architecture.md`：第 2 节、第 4 节（加入 `proc.py`）、第 7 节（含新增 7.8）、第 9 节中 `run` 一行
- 本任务卡：状态、待确认、交接

### 不要动

- `src/`、`tests/`、`pyproject.toml`、`uv.lock`：本卡不写代码。假 CLI 需要按实测结果调整的，写进交接，由 A 卡执行
- 架构第 5、6 节的数据格式和状态机：如实测发现必须改，先写进「待确认」
- `AGENTS.md`、角色文件、工具入口、其他任务卡

### 验收

- [x] 交接中的〔实测〕记录逐项给出命令、版本、退出码、结论；第 7.2、7.3 节已按结论更新，不再有未确认的〔实测〕标记（确实无法确认的，写明原因和暂定做法）
- [x] 第 7.8 节覆盖上面列出的全部内容；函数签名、数据类字段、异常名明确到可以直接照着写代码
- [x] A 和 B 只依赖 7.8 节和 M0 已有代码，彼此不依赖；共享文件（`tests/conftest.py`、假 CLI）的归属与 A、B 卡一致
- [x] 7.8 节与第 5、6、9 节以及 M0 的 `save_state`、`append_event`、`TaskLock` 没有冲突
- [x] 「待确认」中的项目全部得到用户答复
- [x] Claude 按设计角色审核通过后，由用户合并到 main；A、B 从合并后的 main 开始

## 待确认

- **`run` 不加 `--fg`**：M1 阶段报错并提示加 `--fg`，退出码 2；到 M3 再改为默认后台运行。这样以后加入后台运行时，不会改变已有命令的行为。——用户已确认（2026-12-09）：M1 必须显式加 `--fg`
- 实测中发现需要修改第 5、6 节契约的，写在这里。

### Claude 设计审核（合入后补审，2026-12-09）

本卡合入 main 时没有经过 Claude 会话审核（交接里的「Claude 设计审核」是 Codex 调用的一次无头 `claude -p`）。补审结论：实测记录扎实，第 7.2、7.3 节结论可信；第 7.8 节总体可以照着写，但有两处必须在 A、B 开工前修改。以下两条需要用户答复；同意后由 Claude 修改第 7.8 节，再派 A、B。

**必须改**

1. **被中断时子进程不会被清理**（第 7.7、7.8 节）：`run_cli()` 和 `run_verify()` 都用 `start_new_session=True` 启动子进程，子进程不在终端的前台进程组里。7.8 节只规定了「超时后终止进程组」，没有规定「等待期间被异常中断」怎么办。后果：
   - M1 中在 `run --fg` 时按 Ctrl-C，sebland 退出了，但 codex 或验收命令收不到信号，会继续在 worktree 里改文件；
   - M2 的 stop 也要靠这一点（runner 收到 SIGTERM 后要能终止当前子进程，但 Popen 对象在 A、B 内部，runner 拿不到）。

   建议在 7.8 节的 A、B 两处各加一句：**等待子进程期间如果被任何异常中断（包括 `KeyboardInterrupt`），先按第 7.7 节终止整个进程组，再把原异常重新抛出。** 这不改变函数签名，只是补充行为，并要求 A、B 各加一个测试。——用户已确认（2026-12-09），已写入第 7.7、7.8 节和第 2 节

2. **「避免携带外层会话标记」无法照着实现**（第 7.8 节「进程调用与适配器」最后一条）：没写清楚去掉哪些环境变量，A 只能猜，验收也没法检查。实际情况比想象的严重：在 Claude 桌面 app 的终端里，环境中有三十多个 `CLAUDE_CODE_*` 变量，还有 `ANTHROPIC_BASE_URL`（指向 app 内部的代理）。真实 CLI 继承这些变量后，可能会连到错误的地址，或者被当成嵌套会话。两个选项：
   - A. **白名单（建议）**：只传 M1-0 实测时用的那组变量（`HOME PATH TMPDIR USER LOGNAME SHELL LANG LC_ALL TERM`），加上 `SEBLAND_FAKE_*`，再加配置里每个 CLI 的 `env_passthrough = []`（用户自己需要的变量，例如代理或 API key）。需要在第 11 节配置里加一个键。
   - B. **原样继承**：去掉这句话，在 README 里写明「请在普通终端里运行 sebland，不要在 agent 会话里运行」。实现最简单，但在 app 的终端面板里运行时会出问题。

   ——用户已确认选 A（2026-12-09）：第 7.8 节新增 `AGENT_ENV_ALLOWLIST`、`build_agent_env()`，`run_cli()` 增加必填参数 `env`；第 11 节新增 `env_passthrough`；第 2 节已记录

**建议**（不阻塞，可在对应卡里处理）

- **Ctrl-C 应当记为 stopped**：上面第 1 条修好后，建议 M1-C 的 runner 捕获 `KeyboardInterrupt`，按第 6 节「stop → failed」写 `error.kind = "stopped"` 后再退出。否则状态会停在 running，看起来像「中断」，要到 M3 才能识别。已写进 M1-C 卡的「待确认」。
- **验收命令正常结束后的残留进程**：例如验收命令用 `&` 启动了一个服务，`sh` 退出后服务还在。进程组是 sebland 独占的，建议 `run_verify()` 在正常结束后也对进程组补发一次 SIGTERM（`ProcessLookupError` 视为已结束）。可以在 C 合并 `proc.py` 时一起做。
- **费用**：一次最小的 Claude 探测花了约 $0.21，一次审核约 $0.41。`max_budget_usd` 的默认值是 0（不限额）。建议在真实试跑前，用户在 `config.toml` 里设一个上限。这与第 15 节第 4 条有关。
- **措辞**：7.8 节开头的「本卡不创建这些 Python 模块」是任务卡的说法，留在架构里会让人误解。——已随第 1、2 条一并改掉
- `blocked` 记为 `error.kind = "exit"`，用 `outcome = "blocked"` 区分，没有新增 kind，可以接受。

## 交接

- **分支与提交**：执行分支 `codex/m1-interface`，worktree `/Users/xinjielin/.codex/worktrees/m1-interface/sebLand`，基线 `980574f`。本卡与架构的交付提交 `d5fbea8` 已快进合入 `main`。
- **〔实测〕记录**（命令 / 版本 / 退出码 / 结论）：
  - 本轮版本：Claude Code `2.1.341`、Codex CLI `0.174.0-alpha.17`。初始干净环境 auth status 为未登录；用户完成登录后重查为 `loggedIn=true`、退出码 0，再执行模型探测。未读取或记录令牌。
  - 本机探测根目录（下称 P）：`/private/var/folders/_l/dnc6llsd56v33cq84dww29cr0000gn/T/sebland-m1-0-3fajzjeq`。一次性 repo 为 `P/repo`，开发客户端规定下的探测 worktree 为 `/Users/xinjielin/.codex/worktrees/m1-cli-probe-3fajzjeq/probe`；主分支初始提交为 `7219d1d9ee213bf991d77970e7d5f92cd78aa99a`。源文件和 unittest 都只在该一次性仓库。
  - 环境只继承已有 HOME、PATH、TMPDIR、USER、LOGNAME、SHELL、LANG、LC_ALL、TERM（有值时），保持其原值；不携带外层 CODEX/CLAUDE 会话变量。schema 是第 5.6 节原 JSON，未改第 5、6 节契约。
  - **Claude 命令**：`claude -p --permission-mode plan --output-format json --json-schema <P/schema.json 的 JSON 内容> --max-budget-usd 0.50 --max-turns 5`，cwd=`P/repo`，stdin=`P/claude-plan/prompt.md`；实际参数列表在 `P/claude-plan/command.json`。退出 **0**，耗时 **7.324s**。读取了两个文件并正确指出减法错误，直接结束，无权限拒绝，仓库保持干净。
  - **Claude 输出**：外层 `structured_output` 为 StageResult 对象，`result` 是相同对象的 JSON 字符串；`is_error=false`、`subtype=success`、`num_turns=4`。费用字段 `total_cost_usd=0.2146628`，另有 usage/modelUsage。原始 stdout/stderr 和 summary 在 `P/claude-plan/`。本机 plan 可用，无需 dontAsk 回退或额外模型调用验证。
  - **Codex 命令**：`codex exec - -C <探测worktree> -s workspace-write --output-schema P/schema.json -o P/codex-workspace/last.json --json`，stdin=`P/codex-workspace/prompt.md`；实际参数列表在同目录 `command.json`。退出 **0**，耗时 **33.195s**。原 schema（包括 array/null 联合类型）被接受，last.json 只有 status/summary/document/questions，与 JSONL 最终 agent 消息一致。
  - **Codex 执行证据**：真实工具记录中测试（`/Users/xinjielin/Developer/sebLand/.venv/bin/python -m unittest -v`）1 项通过，Git status/diff 均退出 0；git add 返回 **128**，错误为主仓库 `.git/worktrees/probe/index.lock` 的 `Operation not permitted`。JSONL 未展开该组合工具调用，已从本次 probe 对应的 rollout 精确提取调用/结果到 `P/codex-workspace/git-add-evidence.json`，没有只采用 agent 自述。
  - **独立复核**：父进程重新运行 unittest，退出 0；原 repo 工作区干净；repo 和 worktree HEAD 都仍是初始 SHA，Codex 没有 commit/push/切分支。结果在 `P/verification.json`。首次验证脚本假设所有组合工具都会出现在 JSONL command_execution 中，断言失败；改为核对本次调用的实际工具记录后通过，没有再次运行模型。
  - **参数资料**：`codex --help`、`codex exec --help` 均退出 0，确认 trust 持久保存项目信任，approve-for-me 使用 workspace-write 和自动审批。官方非交互模式、Auto-review 与 CLI 参考链接已写在架构第 7.3 节；两个参数均不使用。本轮没有更改项目 trust、审批策略或使用绕过沙箱的参数。
  - 一次辅助命令误用了旧形式 `codex sandbox macos --help`，返回 71（把 macos 当成待执行程序）；未用于任何实测结论，也未再次执行沙箱写入探测。
- **需要 A 调整假 CLI 的地方**：
  - fake_claude：`-p` 后没有位置提示词时应从 stdin 读取，不能把下一个 `--permission-mode` 当作 prompt。生产路径采用 stdin；stdout 模拟 result 封装，含 structured_output 对象、result JSON 字符串、is_error/subtype。另测仅 result、坏封装和退出 0 但逻辑错误的情况；原有六种场景保留。
  - fake_codex：带 `--json` 时 stdout 模拟 JSONL 事件流，`-o` 指定文件保持原始 StageResult；不能让适配器从 stdout 单个 JSON 取最终结果。原有不带 --json 的单元测试便利用法可保留，补测真实生产参数路径。
  - 两种假 CLI 日志加 cwd，并继续记录 argv/prompt；schema 文件、last.json、stdout/stderr 位置遵守 7.8。使用假费用与临时路径，不复制真实 session_id、账号或探测日志内容。
- **架构改动摘要**：
  - 第 2 节记录已实测调用方式、Git 权限边界、两参数不使用与用户确认的 M1 --fg 行为；保留设计闸门/自动提交默认值待确认。
  - 第 4 节加入由 C 实现的 proc.py；第 7.2、7.3 节写入真实结论；新增 7.8，固定 schema/提示词/适配器/Git/verify 的函数、类型、异常及 C 的持锁归档责任；第 9 节明确 M1 缺 --fg 退出 2。
  - 没有修改 src、tests、依赖、角色、共同规则或其他任务卡，也没有修改第 5、6 节的数据格式与状态机。探测记录只存本机临时目录。
- **验证**：
  - 文档节范围检查通过：架构只变更第 2、4、7、9 节；第 5、6 节（含原 StageResult schema）与基线逐字一致，其他章节保持一致。
  - 7.8 的六段 Python 接口片段通过 AST 语法解析，必需函数/类型/异常名称齐全；只变更本卡与 architecture.md，`git diff --check` 通过。本轮未重跑仓库 pytest（只改文档），真实探测的一项 unittest 已由子进程和父进程分别验证通过。
  - 内部只读复核指出的进程组清理、verify 与 agent 归档边界已明确；M0 的锁/状态/事件签名已逐项对照。
- **Claude 设计审核**：
  - 在任务 worktree 调用真实 Claude Code，按其自动加载的系统设计角色，只读检查当前两份文档 diff，并交叉核对 M0 与 A/B/C 卡；未写文件或操作 Git。命令为同上 stdin/plan/JSON schema 形式，限额 `--max-budget-usd 1.00 --max-turns 10`，实际参数和原始输出在 `P/claude-design-review/`。
  - 退出 **0**，耗时 **39.518s**，外层 subtype=success、is_error=false；结构化审核结果 status=done、questions=[]，结论为「审核通过，没有阻塞问题」。本次审核费用字段为 $0.4077192。
  - 非阻塞建议中，已在架构明确只读 diffstat 的 optional-locks 和非 created 的 run 返回 4。其余关于 outcome 取值说明、目录布局耦合、正常退出后残留子进程的建议留作后续实现关注；本卡不扩充第 5、6 节、不擅自增加正常结束后的强杀策略。审核完整意见保留在本机日志中。
- **验收与合并（2026-12-09）**：用户确认 M1-0 验收通过并授权合并。`main` 由 `980574f` 快进至 `d5fbea8`，合并前差异检查通过。验收状态与任务索引随后同步更新。
- **未完成 / 下一步**：M1-0 已完成。M1-A 和 M1-B 等待分别派活，从包含本次验收记录的同一个 `main` 提交并行开始。C 的默认策略和真实试跑目标由 C 卡跟踪。
