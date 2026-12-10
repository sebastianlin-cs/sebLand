# M1-C 前台主链路集成与真实试跑

- **状态**：待开始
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

- **默认策略**：第 2 节把设计闸门的默认值（`auto`）和自动提交（`true`）列为待确认。在用户答复之前，测试里显式设置这两项，不要当作已定的默认值。——待用户确认
- **真实试跑目标**：开始真实试跑前，由用户指定仓库的绝对路径、base 分支、任务目标和验收命令。未指定前，不要拿 sebLand 本身或用户的其他项目来试跑。——待用户确认
- **前台运行时按 Ctrl-C**（来自 M1-0 补审的建议）：runner 捕获 `KeyboardInterrupt`，此时 A、B 已经清理了子进程组；runner 仍持有锁，按第 6 节「stop → failed」写入 `error.kind = "stopped"` 和 `stopped` 事件，然后以退出码 130 退出。需要加一个验收：用子进程运行慢场景的 `run --fg`，发 `SIGINT` 后任务进入 failed/stopped，假 CLI 进程已不存在。——待用户确认

## 交接

- **分支与提交**：
- **改动**：
- **验证**：
- **真实试跑记录**：
- **Obsidian 试跑记录草稿**：
- **未完成 / 下一步**：
