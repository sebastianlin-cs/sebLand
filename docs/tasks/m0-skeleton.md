# M0 骨架

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m0-skeleton` · `/Users/xinjielin/.codex/worktrees/m0-skeleton/sebLand`
- **依据**：`docs/architecture.md` 第 4、5、6、8（仅锁）、9（仅 `new`/`ls`/`show`）、11、12、13 节
- **前置**：无

## 派活

### 目标

搭好 Python + uv 项目和 sebland 的状态层，让 `sebland new`、`ls`、`show` 能在真实的 `~/.sebland` 上使用，并建好后续里程碑要用的测试框架（含假 CLI）。本卡不调用任何 agent CLI，也不实现运行阶段。

### 负责文件

- `pyproject.toml`、`.python-version`、`uv.lock`
- `src/sebland/__init__.py`、`__main__.py`、`cli.py`、`paths.py`、`config.py`、`ids.py`、`taskfile.py`、`state.py`、`events.py`、`lock.py`
- `tests/conftest.py`、`tests/fakes/fake_claude.py`、`tests/fakes/fake_codex.py`、`tests/test_*.py`
- `README.md`：只加「安装与开发」一节，写实际验证过的命令
- 本任务卡：状态、待确认、交接

### 不要动

- `docs/architecture.md`：需要修改时，在「待确认」中提出
- `AGENTS.md`、`CLAUDE.md`、`GEMINI.md`、`.github/`
- 第 4 节中属于 M1 及以后的模块（schema、prompts、adapters、gitops、verify、runner、background），不要提前创建
- 不引入任何运行时依赖；开发依赖只有 pytest

### 验收

- [x] `uv sync` 后 `uv run pytest` 全部通过，耗时少于 30 秒
- [x] `uv tool install -e .` 后，在任意目录都能直接运行 `sebland --help`
- [x] `sebland new --repo <某个 git 仓库> --title 测试 --accept "true" --no-edit` 生成符合第 5.3、5.4 节格式的 `task.md` 和 `state.json`，并输出编号
- [x] 同一天连续执行 `new`，编号依次递增；测试中并发执行 `new`（多进程）不会得到重复编号
- [x] `--repo` 不是 git 仓库时报错，退出码 4
- [x] `ls` 与 `show` 的默认输出符合第 9 节（单列、宽度不超过 60）；两者都支持 `--json`
- [x] task.md 缺少 `accept` 时，`show` 明确提示缺什么
- [x] 编号支持唯一前缀；前缀有歧义或不存在时退出码 3
- [x] state.json 采用原子写入（有测试覆盖：写入中途失败不会留下损坏的文件）
- [x] `lock.py` 有测试：同一任务第二次加锁立即失败，持锁进程退出后锁自动释放
- [x] `SEBLAND_HOME` 生效，所有测试都不碰真实的 `~/.sebland`
- [x] 假 CLI 实现第 12 节列出的全部场景，并有一个冒烟测试证明可以通过 config 的 `bin` 调用到它们
- [x] `events.jsonl` 在 `new` 时写入一条 `created`

## 待确认

- **编号缩写匹配**：架构第 5.2 节写「唯一前缀，例如 `09-01`」，但 `09-01` 是 `261209-01` 的尾部缩写，不是从开头截取的前缀。建议同时支持从开头的唯一前缀（如 `261209`）和示例中的日期尾部缩写（如 `09-01`），所有多匹配或无匹配统一退出码 3。请确认是否采用，并允许同步澄清第 5.2 节这一句话；其余编号格式不变。
  - **用户已确认（2026-12-09）**：同时支持两种，并澄清架构文字。已按此修改 `docs/architecture.md` 第 5.2 节；两种匹配合并后必须唯一。

## 交接

- **分支与提交**：用户将 M0 指派给 Codex；执行分支 `codex/m0-skeleton`，worktree `/Users/xinjielin/.codex/worktrees/m0-skeleton/sebLand`，基于 `22bff19`。实现提交为 `7082718`（`feat: implement M0 skeleton and task state layer`），已合并到 main；验收记录见下方。
- **改动**：
  - 建立 Python ≥ 3.12 / uv / src 布局及 `sebland`、`python -m sebland` 入口；运行时依赖为空，开发依赖为 pytest，构建使用 uv_build。
  - 实现路径、带默认值及未知键警告的 TOML 配置、原子 mkdir 编号分配、task.md 生成/解析/校验、完整初始 State、原子状态写入、状态转移校验、追加事件与非阻塞任务锁。写状态和事件时显式要求持有对应任务锁。
  - 实现 `new`、`ls`、`show`，包括中文 60 列输出、JSON、终态过滤、按时间点排序、任务校验提示、编辑器条件、错误退出码。保留 task.md 的引号和正文换行。
  - 经「待确认」中的用户批准，澄清架构第 5.2 节并实现从头前缀与尾部缩写的联合唯一匹配。
  - 建立三个 fixture 和两个假 CLI，覆盖全部六种场景及 argv/prompt 日志。README 仅新增「安装与开发」一节。
- **验证**：
  - `uv sync`、`uv sync --locked`：通过；使用 Python 3.12.15。
  - `uv run pytest`：**71 passed in 4.53s**，满足 30 秒限制。包含 12 个并发 `python -m sebland new` 子进程，逐个检查编号唯一、初始状态、task.md 和单条 created 事件。
  - 原子写入回归：注入部分 JSON 写入失败、fsync 失败、os.replace 失败，旧 state.json 完整且临时文件清理；无锁或错误任务锁禁止写入。
  - 锁回归：第二把锁立即失败，子进程不执行清理而直接退出后可以重新拿锁。前缀、尾部缩写及两类匹配交叉歧义均有测试。
  - CLI 测试覆盖缺 accept、无效仓库、退出码 2/3/4、JSON、默认隐藏终态、最近三次运行、中文显示宽度和编辑器行为；假 CLI 覆盖 done、ask、ask_once、fail、timeout、bad_json，并实际从 config.bin 调用。
  - `uv tool install -e .`：通过；`/private/tmp` 中直接运行 `sebland --help`：通过，全局命令为 `/Users/xinjielin/.local/bin/sebland`。
  - 使用该全局命令在临时目录实际执行连续两次 new、ls --json、尾部缩写 show --json、歧义查询和无效仓库校验：通过。数据均位于临时 SEBLAND_HOME，未写真实 `~/.sebland`。
  - `git diff --check`：通过。只读审查 agent 已复核基础模块和 CLI，并独立运行过当时的 69 项测试；随后补全并发 new 验收和配置输出用例，形成上述 71 项最终测试。
- **〔实测〕结论**：本卡不涉及
- **未完成 / 下一步**：M0 验收通过并已合并 main，无 M0 遗留项。全局命令现指向主工程 `/Users/xinjielin/Developer/sebLand`；任务分支和 worktree 保留。M1 模块和真实 agent CLI 实测由后续任务卡安排。

### 验收与合并（2026-12-09）

- 用户本轮授权「按任务卡验收，没问题就合并 main」；Codex 对照上方 13 条逐项核验并全部勾选通过，独立只读审查 agent 未发现阻止合并的功能、范围或接口问题。
- 在实现 worktree 重新运行 `uv sync --locked && uv run pytest`：**71 passed in 4.70s**。原子写入失败保护、锁随进程退出释放、全部假 CLI 场景均通过；所有测试使用临时数据目录。
- 重新执行 `uv tool install -e .`，并在仓库外通过全局命令独立验收：含空格仓库路径、完整初始状态字段和时间、连续编号、单条 created 事件、完整编号和尾部缩写、歧义/不存在及退出码 2/3/4、JSON、60 列中文输出、缺 accept 提示、终态过滤和 12 个并发 new 的完整产物，全部通过。
- 首次端到端脚本比较路径时未处理 macOS `/var` 与 `/private/var` 的别名；规范化验收脚本中的路径后复验通过，项目代码无需修复。
- `git diff --check main...HEAD` 及改动范围检查通过。执行 `git merge --ff-only codex/m0-skeleton`，main 从 `22bff19` 快进至 `7082718`，无冲突。
- 在主工程执行 `uv sync --locked`、`uv tool install -e .`：通过；安装输出确认来源已切换到 `/Users/xinjielin/Developer/sebLand`。在 `/private/tmp` 运行全局 `sebland --help` 和主工程 Python 的 `python -m sebland --help`：通过。主工程与任务分支的代码、测试及依赖文件一致。
