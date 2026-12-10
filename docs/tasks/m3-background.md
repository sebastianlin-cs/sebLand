# M3 后台运行与并行

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m3-background` · `/Users/xinjielin/.codex/worktrees/m3-background/sebLand`
- **依据**：`docs/architecture.md` 第 3、5.1、6、7.5–7.8、8、9、13 节；`docs/client.md` 第 9.6 节（M5 的对话运行会复用本卡的后台启动）
- **前置**：M2 已验收并合入 main（2026-12-09，已满足）；本卡「待确认」已有答复

## 派活

### 目标

`sebland run ID` 立即返回，任务在后台一直跑到需要人介入为止；关掉终端或断开 SSH 也不受影响。多个任务可以同时跑、互不干扰；runner 意外退出后能看出来，也能恢复。

### 负责文件

- `src/sebland/background.py`（新建）：后台启动、等待 runner 就绪
- `src/sebland/cli.py`：`run` 默认改为后台（`--fg` 保留）；answer、approve、retry 之后默认在后台继续；新增 `logs`；隐藏的 `_runner` 子命令；`ls`、`show` 显示「中断」
- `src/sebland/runner.py`：只改与后台启动、中断恢复相关的部分
- `tests/test_m3_*.py`（新建）；`tests/fakes/` 只允许新增场景。已有的 `timeout` 场景睡 `SEBLAND_FAKE_TIMEOUT_S` 秒后照常输出 done，可以直接用来制造运行时间重叠（用 `SEBLAND_FAKE_CODEX_SCENARIO` 可以只让 implement 变慢）
- 已有的测试只改两处，都是因为 M3 改了默认行为：
  - `tests/test_m1_integration.py`：「`run` 不带 `--fg` 退出 2」的断言，改成检查后台启动；
  - `tests/test_m2_commands.py`：`retry --from verify` 之后立即检查 review 的那一处，改成先 `--no-run` 再 `run --fg`。
- （「待确认」第 3 条）`src/sebland/adapters/base.py`、`adapters/claude.py`、`adapters/codex.py`、`src/sebland/verify.py`：只加 `on_spawn` 参数；`src/sebland/proc.py`：新增按进程组号终止的函数
- `docs/architecture.md`：只改下方「待确认」中已获同意的部分，与代码放在同一分支
- `README.md`：后台运行与 `logs` 的实际用法；本任务卡：状态、待确认、交接

### 实现要点

- **后台启动**（第 8 节）：按第 8 节的 `Popen` 方式启动 `caffeinate -i python -m sebland _runner ID`，输出写入 `runner.log`。
  - 父进程启动前先检查状态，并试一下锁：锁被占用就返回退出码 4，不启动。
  - 启动后最多等 3 秒，直到 runner 就绪或者已经退出，再输出结果（编号、「已在后台运行」、`logs` 命令提示）。runner 启动失败时，输出 `runner.log` 的末尾几行，返回非零退出码。
  - **就绪**是指 `runner.pid` 存在而且有效（M2 的 `_runner_marker_is_active`：文件上的锁被持有）。只看文件在不在不够：被 kill -9 的 runner 会留下旧的 `runner.pid`。另外，`Popen` 拿到的是 `caffeinate` 的进程号，`runner.pid` 里是 Python runner 的，两者不同。
  - 找不到 `caffeinate`（例如测试环境）时不加它直接运行，并在 `runner.log` 里记一行警告。
  - 启动函数写成通用的：参数是要运行的命令、日志文件和 pid 文件，不绑定流水线任务。M5 的对话运行会复用它。
- **`_runner`**：内部子命令，不出现在 `--help` 里。拿锁时最多重试 1 秒（每 0.05 秒一次），避免和 `stop`、`ls` 这类短暂试锁的命令撞上；仍拿不到就写日志并退出，不碰状态。
- **answer、approve、retry 的后台继续**：改完状态、保存并释放锁之后，再启动 `_runner`，等它就绪后返回（与 `run` 相同）。`_runner` 直接走 `run_task()`：running 且锁空闲时从当前阶段继续，不需要新的入口。`--no-run` 照旧只改状态。
- **logs ID [-f]**：输出当前运行的内容，即最新的 `runs/<stage>-N/stdout.log`。verify 阶段的输出在 `tasks/<ID>/verify.log`（阶段结束后才复制进 `runs/verify-N/`），这时读它。
  - `-f` 持续跟随；阶段切换产生新的运行目录时，自动切到新文件。runner 退出后输出最后的状态，然后退出：用开始跟随时读到的 `runner.pid` 是否仍然有效来判断，不要反复试拿任务锁。Ctrl-C 退出时不报错。
  - design 阶段的 Claude 用 `--output-format json`，stdout 要到阶段结束才有内容，期间为空是预期的；M3 不改适配器。
- **中断识别**（第 8 节）：`status = running` 但锁空闲，就是「中断」。`ls` 和 `show` 显示为「中断」，`--json` 中的表示方式见「待确认」第 1 条。中断后用 `run` 继续（M2 已实现，第 6、8 节）；M3 只需确认后台启动时同样适用。
- **stop**：沿用 M2 的实现（向 `runner.pid` 里的进程发 `SIGTERM`），确认它在后台运行时同样有效。
- **断线不受影响**：runner 在独立的会话里运行，和启动它的终端没有关系。关掉终端、发 `SIGHUP` 给原来的终端进程组，runner 都要继续运行。
- **前台退出码**：沿用 M2 的做法，不改（「待确认」第 4 条）。

### 不要动

- 第 5 节文件格式、第 5.6 节 StageResult、第 7.8 节模块接口（「待确认」第 3 条的 `child.json` 和 `on_spawn` 参数除外）
- M0 的 `state`、`lock`、`events`、`paths`、`config` 模块；`gitops.py`；依赖文件。`verify.py`、`adapters/`、`proc.py` 只做第 3 条的改动
- 除上面两处以外的已有测试
- 不引入 tmux、launchd、常驻服务

### 验收

- [x] `uv run pytest` 全部通过，耗时少于 45 秒；测试结束后没有遗留的 runner 或假 CLI 进程
- [x] `run ID`（不加 `--fg`）在 3 秒内返回，任务随后在后台走到 review；`runner.log`、`runner.pid` 在运行期间存在，结束后 `runner.pid` 已删除
- [x] 留着旧的 `runner.pid`（上一个 runner 被 kill -9）时，`run ID` 照样等新的 runner 就绪才返回；新的 runner 启动失败时报告失败，不误报「已在后台运行」
- [x] 对正在运行的任务再执行 `run` 返回退出码 4，不会启动第二个 runner
- [x] 两个任务用 `timeout` 场景（睡 1–2 秒）同时运行：运行时间有重叠（用事件时间戳断言），各自有独立的 worktree、分支和产物，最终都到达 review
- [x] 两个任务同时运行时，对 A 执行 `stop`：A 进入 failed（`kind = "stopped"`），B 不受影响，照常到达 review
- [x] 对 runner 发 `kill -9` 后，`ls` 和 `show` 都显示「中断」（含 `--json`）；用 `run ID` 在后台继续后能到达 review；恢复前残留的假 CLI 进程已被终止（「待确认」第 3 条）
- [x] `child.json` 记录的启动时间与实际进程对不上时，恢复时不终止任何进程，只提示可能有残留
- [x] 启动后台任务后，模拟终端断开（结束启动它的进程，或对其进程组发 `SIGHUP`），runner 继续运行并完成
- [x] `logs ID` 输出当前运行的内容（verify 阶段输出 `verify.log`）；`logs -f` 在阶段切换时跟到新文件，runner 结束后自动退出
- [x] `answer`、`approve`、`retry` 不加 `--no-run` 时在后台继续，命令在 runner 就绪后返回
- [x] `sebland --help` 中看不到 `_runner`
- [x] `git diff main...HEAD -- tests/test_m1_integration.py tests/test_m2_commands.py` 只有「负责文件」里说的两处修改
- [x] 已获同意的「待确认」项写进 `docs/architecture.md`；README 只写实际验证过的命令
- [ ] 人工核对：在本机终端启动一个任务后关掉终端窗口，重新打开后用 `ls` 和 `logs` 能看到它仍在运行或已经完成

## 待确认

1. **「中断」在 `--json` 中怎么表示**：建议不新增状态值（第 6 节的状态机不变），在 `ls --json` 和 `show --json` 的每个任务中增加一个派生字段 `"interrupted": true/false`，只在输出时计算，不写进 `state.json`。
   - **答复**（2026-12-09）：用户同意，按建议加派生字段 `interrupted`。
2. **中断后怎么恢复**：已在 M2 设计中决定（2026-12-09，第 6、7.6、8 节）——用 `run` 从当前阶段继续；`retry` 仍只接受 failed 和 review。
3. **runner 被 kill -9 后残留的子进程**：runner 被强制结束时来不及清理，CLI 子进程在自己的会话里，可能还在运行，并继续修改 worktree。要清理就得知道子进程的进程组号，但它只在 `run_cli()`、`run_verify()` 内部。建议：
   - 给 `run_cli()`、`run_verify()` 和 `Adapter.run()` 各加一个可选关键字参数 `on_spawn: Callable[[int], None] | None = None`，子进程启动后用它的进程组号调用一次。默认 `None`，已有调用方不受影响；
   - runner 收到进程组号后，查出组长进程的启动时间（用 `LC_ALL=C ps -o lstart= -p <进程组号>`，保证两次查到的格式一致），把 `{"pgid", "started"}` 原子写进 `tasks/<ID>/child.json`，子进程结束后删除；runner 被 kill -9 时这个文件会留下来。不写进 `runner.pid`：那个文件的格式保持 M2 的样子，M5 的对话运行也沿用它；
   - 用 `run` 恢复中断的任务时，在拿到锁之后、写新的 `runner.pid` 之前处理 `child.json`：组长进程还在、启动时间也一致，就按第 7.7 节终止整个进程组；组长已经不在，或者启动时间对不上（进程号可能已被别的程序重用），就不终止，只提示「可能有残留进程（进程组 N）」。处理完删除这个文件。

   这会给第 7.8 节的 A、B 接口加一个向后兼容的参数、在第 5.1 节加一个文件，因此本卡负责文件要加上 `adapters/base.py`、`adapters/claude.py`、`adapters/codex.py`、`verify.py`、`proc.py`（只限这一处改动），并修改第 5.1、7.7、7.8 节。
   - **答复**（2026-12-09）：用户同意按建议做：核对组长进程后自动终止，对不上只提示。

4. **停止原因怎么传给 CLI**（技术问题，Claude 定稿，不需要你决定）：M2 的 runner 把前台退出码（130 或 143）挂在 `State` 的动态属性 `_foreground_exit_code` 上，不存盘，也不在类型定义里（见 M2 卡审核的建议 1）。
   - **答复**（2026-12-09，Claude 定稿）：M3 不改这部分。改成后台运行后，命令启动 runner 就返回，只有前台（`--fg`）还用到 130、143；第 7.8 节也写明了方式由实现决定、不写进 `state.json`。M2 的做法已有测试覆盖（`test_m2_process.py` 检查 143，`test_m1_integration.py` 检查 130），M3 保证它们照常通过即可。

（2026-12-09 Claude 对照合入 main 的 M2 代码复核了本卡：补充了 runner 就绪的判断、`_runner` 拿锁重试、answer 等命令后台继续的顺序、verify 阶段的 `logs`、允许修改的两处旧测试；第 3 条改为把进程组号记在单独的 `child.json` 里，并加了进程号被重用时的检查。）

### Claude 审核 `codex/m3-background`（2026-12-10，审核时 HEAD 为 `8b10cf7`）

`codex/m3-background` 从 `657cb09` 开始，用一个提交 `8b10cf7` 完成。审核时在 worktree 里运行 `uv run pytest -q`：171 项全部通过，耗时 41.3 秒，结束后没有遗留的 runner 或假 CLI 进程；合入后在 main 上复跑，171 项通过，42.1 秒。15 条验收逐条对过：前 14 条都有测试覆盖，两个旧测试文件只有卡上允许的两处修改，`sebland --help` 里看不到 `_runner`，`caffeinate -i` 会原样传回退出码（审核时用 `caffeinate -i sh -c 'exit 4'` 核对过）；最后一条人工核对留给用户。

后台就绪的判断比卡上写的更严：除了 `runner.pid` 有效，还要求 runner 的进程组号等于刚启动的进程，旧 runner 留下的文件不会被误认。恢复时按 `child.json` 核对组长的启动时间，对不上只提示，符合「待确认」第 3 条的答复。

**必须改**：无。

**建议**（不阻塞合入，以后有相关的卡时顺手做）：

1. **残留进程的提示只写进了 `runner.log`**（验收第 8 条；架构第 7.7 节）：后台模式下，`_recover_child()` 的「可能有残留进程（进程组 N）」写在 stderr，也就是 `runner.log` 里，`run` 的输出和 `show` 都看不到。建议同时记一条任务事件，或者 `run` 返回前把 `runner.log` 里新增的警告打印出来。
2. **清理残留进程时 `run` 会报超时**（验收第 3 条）：恢复时终止残留的进程组最多要等 10 秒，`run` 只等 3 秒，于是返回「等待后台 runner 就绪超时」、退出 1，而 runner 其实还在继续（交接里也写了）。建议这种情况换一句提示，说明正在清理上次的残留进程、runner 随后会启动。
3. **测试耗时接近上限**（验收第 1 条）：全套 41–42 秒，上限 45 秒。M5 会加不少起进程的测试，M5a 卡把上限放宽到 75 秒，并要求新测试尽量不用真实的等待。

**人工核对**（验收最后一条，留给用户）：在 Terminal 里对一个任务执行 `sebland run ID`，关掉这个窗口，再开一个窗口用 `sebland ls`、`sebland logs ID` 确认它仍在运行或已经完成。Codex 用伪终端模拟过，真实的窗口还没试。

**结论**：通过。用户 2026-12-10 决定合入，Claude 已把 main 快进到 `8b10cf7`，没有推送。

## 交接

- **分支与提交**：`codex/m3-background`，worktree `/Users/xinjielin/.codex/worktrees/m3-background/sebLand`，基线 `657cb09`。本卡与实现位于同一提交，可用 `git log -1 --format=%H -- docs/tasks/m3-background.md` 查看。
- **改动**：`run`、答完问题、批准和重试默认启动后台 runner。`run --fg` 仍可等待整个流程，`--no-run` 仍可只保存状态。新增 `logs` 和可跨阶段的 `logs -f`。后台启动最多等 3 秒，未就绪时提示查看任务状态。若 runner 仍在清理残留进程，它可以继续完成清理和启动。
- **验证**：
  - 2026-12-10 在 macOS 上运行 `uv run pytest`，171 项通过，耗时 41.90 秒。测试结束后核对进程表，无遗留的 runner 或假 CLI。
  - 覆盖后台就绪、旧 PID 和启动失败、并行事件时间重叠、重复启动、定向停止、SIGKILL 恢复及进程组核对、SIGHUP 隔离、日志跟随、三种后台继续命令和隐藏的 `_runner`。两个旧测试文件各只有任务卡指定的一处修改。
  - 用临时仓库和假 CLI 在本机伪终端中执行实际的 `sebland` 命令。关闭原伪终端后，启动 shell 收到 SIGHUP。新的伪终端用 `ls` 看到任务仍在运行，`logs -f` 跟到验收输出并退出，`show --json` 确认为 `review`。
- **架构改动摘要**：在第 5.1、7.7、7.8 节记录 `child.json`、`on_spawn` 和恢复时的进程组核对，在第 8 节补充 `ls --json` 和 `show --json` 的派生字段 `interrupted`。
- **未完成 / 下一步**：本机自动化工具无法操作 Terminal 窗口，实际关闭和重开窗口的人工核对留待验收。分支等待用户验收与合并。
