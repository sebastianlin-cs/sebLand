# M1-C 前台主链路集成与真实试跑

- **状态**：待验收
- **负责 agent**：Codex（可以是 A 或 B 的会话，也可以新开；A、B 都已合入 main 后才开始）
- **分支 / worktree**：`codex/m1-integration` · `/Users/xinjielin/.codex/worktrees/m1-integration/sebLand`
- **依据**：`docs/architecture.md` 第 5–14 节中属于 M1 的部分，重点是第 7.1、7.8、9、13 节
- **前置**：M1-0、M1-A、M1-B 都已验收并合入 main

## 派活

### 目标

把 A、B 的模块接成 `sebland run ID --fg` 的完整前台流程：design → implement → verify → review。先用假 CLI 通过全部自动测试，再用一个真实的小仓库跑通一次，完成整个 M1。

### 负责文件

- `src/sebland/runner.py`（新建）、`src/sebland/cli.py`
- `src/sebland/proc.py`（新建）：把 A 的 `run_cli()` 和 B 的 verify 中重复的「超时后终止进程组」合并成一个公共函数，A、B 两处改为调用它。这是本卡唯一可以修改 A、B 代码的地方，而且不能改变它们的对外接口
- `tests/test_runner.py`、`tests/test_m1_integration.py`、`tests/test_cli.py`、`tests/conftest.py`（只加集成测试需要的 fixture）
- `README.md`：「安装与开发」中加入 M1 实际验证过的用法
- 本任务卡：状态、待确认、交接

### 实现要点

- 按第 7.1 节：`run ID --fg` 先校验 task.md，解析编号，拿到任务锁；整个运行期间持锁，用 M0 的 `save_state`、`append_event` 写状态和事件。
- runner 负责分配 `runs/<stage>-N`，保存 prompt、stdout/stderr、`output.json`，把 StageResult 的 `document` 写成 `design.md` 或 `result.md`。A、B 只接收路径参数。
- 按第 7.8 节，把 A、B 抛出的异常转换成 `state.error`（`exit`、`timeout`、`bad_output`、`git`）。
- design 在原仓库只读运行；第一次进入 implement 时才建 worktree；implement 成功后按配置自动提交；然后执行验收。验收无论成功、失败还是超时，都进入 review。
- 需要安全停下的情况（runner 必须能处理这些结果，但对应的恢复命令属于 M2）：
  - `needs_input` → `waiting_user`，写入 `pending_questions`；
  - `design_gate = "always"` → `waiting_user`，`gate = "design_review"`；
  - `blocked`、坏输出、CLI 失败、git 失败 → `failed`，记录 `error`。

  这几种情况都不能继续执行后续阶段，也不能提交。
- `run` 不加 `--fg` 的行为照第 7.8 节（M1-0 已确认的结论）。
- answer、approve、retry、stop 命令属于 M2；后台运行和 `logs -f` 属于 M3。本卡都不做。

### 不要动

- A、B 模块的对外接口（只允许上面说的 `proc.py` 合并）；M0 的状态、路径、配置、锁模块；依赖文件
- `docs/architecture.md`：需要修改时写进「待确认」
- `background.py`、M2/M3 的命令、push、自动合并到目标仓库的 base 分支
- Obsidian 笔记：试跑记录需要写进笔记时，在交接里提供草稿

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 30 秒；测试只用临时 `SEBLAND_HOME`、临时仓库和假 CLI
- [ ] 假 CLI 的 done 场景：`run ID --fg` 从 created 走到 review；先调用 claude，再调用 codex；任务分支上有一个实现提交；原仓库的 base 分支和工作区不变
- [ ] 每个阶段的 prompt、原始输出、`output.json`、运行编号都能在任务目录里找到，和 state、events 对得上
- [ ] 运行期间再执行一次 `run`，会立即失败（退出码 4），且不损坏状态
- [ ] 验收命令成功、非零退出、超时（124）三种情况都进入 review；`verify.log` 和 `show`（含 `--json`）能看到结果；没有代码改动时 `show` 标出「无代码改动」
- [ ] `needs_input`、设计闸门、`blocked`、坏输出、CLI 失败，都安全停下，有测试；停下后没有提交，也没有执行验收
- [ ] 超时处理已合并到 `proc.py`，A、B 原有的测试全部通过
- [ ] `uv tool install -e .` 后，在仓库外能运行 `sebland run ID --fg`；README 只写实际验证过的命令
- [ ] 用户选定的真实小仓库完整跑通一次：记录 task.md 内容、验收命令、退出码、任务分支、日志路径，以及途中需要人工介入的地方

## 待确认

- **默认策略**：保留现有配置行为。按本轮授权，自动测试和试跑都显式设置 `auto` 与 `true`。额外覆盖设计闸门和关闭自动提交。
- **真实试跑目标**：按本轮授权选择新建的一次性 Python Git 仓库，使用真实 Claude 和 Codex。目标为修复加法实现，独立验收使用 unittest，仓库与验收命令见交接。
- **前台退出码**：按 7.8，缺 `--fg` 返回 2。校验失败、锁忙或状态不合法返回 4。到达 review 或 waiting_user 返回 0，独立验收命令的退出码记录在 state 和 verify.log。阶段失败返回 1，前台中断返回 130。

## 交接

- **分支与提交**：按本轮授权在 `codex/m1` 和 `/Users/xinjielin/.codex/worktrees/m1/sebLand` 串行完成。主线基线为 `b61826a`，A 为 `6acde4b`，B 为 `332bcae`。C 的交付 SHA 可用 `git log -1 --format=%h -- docs/tasks/m1-c-integration.md` 查看。
- **改动**：新增持锁前台 runner、`run ID --fg` 和 show 的差异摘要。统一记录三阶段运行元信息，归档两种 agent 的产物和独立验收日志。A/B 共用 proc.py 清理进程组，容忍 macOS 存活探测的瞬态 EPERM，leader 退出后仍检查组内子进程。保留 A/B 公共接口和 M0 状态格式。
- **验证**：`uv run pytest -q` 最终 126 项通过，耗时 23.03 秒。覆盖三种验收结果（0、非零、124）、重复运行与互斥锁、两阶段提问、设计闸门、blocked/坏输出/CLI 失败、前台参数、日志不可写和无代码改动。首次 125 项通过后启动真实试跑，随后补了日志不可写时保留 created 的处理和回归测试，未重复调用模型。差异检查通过。
- **真实试跑记录**：
  - 2026-12-09，以新建的 `/private/var/folders/_l/dnc6llsd56v33cq84dww29cr0000gn/T/sebland-m1-trial-un5k8bq9/calculator` 为目标仓库，base 为 `main`（`8095938809d45a699cdd845ef4a59f811bfac073`）。任务 `261209-01` 的 task.md 要求只修复 `calc.py` 的减法错误，保留函数签名和现有测试。验收覆盖 `add(2, 3) == 5` 和 `add(-4, 1) == -3`。
  - 先在 base 执行 `/Users/xinjielin/.local/share/uv/python/cpython-3.12.15-macos-aarch64-none/bin/python3.12 -m unittest -v`，确认退出 **1**。用临时 `UV_TOOL_DIR`/ `UV_TOOL_BIN_DIR` 执行 `uv tool install -e .`，从仓库外用该安装运行 `sebland run 261209-01 --fg` 和 `sebland show 261209-01 --json`。明确设置 `design_gate = "auto"` 和 `auto_commit = true`。
  - Claude Code 2.1.341 和 Codex CLI 0.174.0-alpha.17 各运行一次，均返回 done。前台命令返回 **0**，耗时 **39.629 秒**。任务进入 `review`，独立验收命令退出 **0**（1 项 unittest，0.042 秒），过程中没有人工介入。
  - 任务分支 `sebland/261209-01` 上生成一个提交 `7a755638809efcef854fa10be3802215a1503ac2`，只修改 `calc.py`。独立核对了原仓库 base SHA、两工作区状态和实际改动，原仓库保持干净。
  - task.md、state.json、events.jsonl、design.md、result.md、verify.log 与各阶段的日志保留在 `/private/var/folders/_l/dnc6llsd56v33cq84dww29cr0000gn/T/sebland-m1-trial-un5k8bq9/data/tasks/261209-01/`。独立核对结果在 `/private/var/folders/_l/dnc6llsd56v33cq84dww29cr0000gn/T/sebland-m1-trial-un5k8bq9/verification.json`，目标 worktree 为 `/private/var/folders/_l/dnc6llsd56v33cq84dww29cr0000gn/T/sebland-m1-trial-un5k8bq9/data/worktrees/261209-01`。
- **Obsidian 试跑记录草稿**：2026-12-09，M1 在新建的 calculator 仓库完成一次真实前台跑通。Claude 产出设计，Codex 修复加法，sebland 在任务 worktree 独立运行 unittest。任务 261209-01 进入 review，验收退出 0，任务分支新增一个提交，原 base 未变，全程无需人工介入。
- **未完成 / 下一步**：A/B/C 已依次交付。C 的真实任务停在 review，项目分支 `codex/m1` 停在待验收，等待用户决定是否合并。
