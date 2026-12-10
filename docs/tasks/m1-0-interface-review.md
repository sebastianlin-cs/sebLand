# M1-0 真实 CLI 实测与模块接口

- **状态**：待开始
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

- [ ] 交接中的〔实测〕记录逐项给出命令、版本、退出码、结论；第 7.2、7.3 节已按结论更新，不再有未确认的〔实测〕标记（确实无法确认的，写明原因和暂定做法）
- [ ] 第 7.8 节覆盖上面列出的全部内容；函数签名、数据类字段、异常名明确到可以直接照着写代码
- [ ] A 和 B 只依赖 7.8 节和 M0 已有代码，彼此不依赖；共享文件（`tests/conftest.py`、假 CLI）的归属与 A、B 卡一致
- [ ] 7.8 节与第 5、6、9 节以及 M0 的 `save_state`、`append_event`、`TaskLock` 没有冲突
- [ ] 「待确认」中的项目全部得到用户答复
- [ ] Claude 按设计角色审核通过后，由用户合并到 main；A、B 从合并后的 main 开始

## 待确认

- **`run` 不加 `--fg`**：M1 阶段报错并提示加 `--fg`，退出码 2；到 M3 再改为默认后台运行。这样以后加入后台运行时，不会改变已有命令的行为。——待用户确认
- 实测中发现需要修改第 5、6 节契约的，写在这里。

## 交接

- **分支与提交**：
- **〔实测〕记录**（命令 / 版本 / 退出码 / 结论）：
- **需要 A 调整假 CLI 的地方**：
- **架构改动摘要**：
- **未完成 / 下一步**：
