# M3 后台运行与并行

- **状态**：草稿（用户确认「派活」和「待确认」后改为「待开始」）
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m3-background` · `/Users/xinjielin/.codex/worktrees/m3-background/sebLand`
- **依据**：`docs/architecture.md` 第 3、5.1、7.7、8、9、13 节；M2 合入后的第 6、7.5 节
- **前置**：M2 已验收并合入 main（M2 和 M3 都会改 runner，必须串行）；本卡「待确认」已有答复

## 派活

### 目标

`sebland run ID` 立即返回，任务在后台一直跑到需要人介入为止；关掉终端或断开 SSH 也不受影响。多个任务可以同时跑、互不干扰；runner 意外退出后能看出来，也能恢复。

### 负责文件

- `src/sebland/background.py`（新建）：后台启动、等待 runner 就绪
- `src/sebland/cli.py`：`run` 默认改为后台（`--fg` 保留）；answer、approve、retry 之后默认在后台继续；新增 `logs`；隐藏的 `_runner` 子命令；`ls`、`show` 显示「中断」
- `src/sebland/runner.py`：只改与后台启动、中断恢复相关的部分
- `tests/test_m3_*.py`（新建）；`tests/fakes/` 只允许新增场景（例如 `slow`：睡眠几秒后输出 done，用来制造运行时间重叠）
- `docs/architecture.md`：只改下方「待确认」中已获同意的部分，与代码放在同一分支
- `README.md`：后台运行与 `logs` 的实际用法；本任务卡：状态、待确认、交接

### 实现要点

- **后台启动**（第 8 节）：按第 8 节的 `Popen` 方式启动 `caffeinate -i python -m sebland _runner ID`，输出写入 `runner.log`。
  - 父进程启动前先检查状态，并试一下锁：锁被占用就返回退出码 4，不启动。
  - 启动后最多等 3 秒，直到 runner 写出 `runner.pid` 或者已经退出，再输出结果（编号、「已在后台运行」、`logs` 命令提示）。runner 启动失败时，输出 `runner.log` 的末尾几行，返回非零退出码。
  - 找不到 `caffeinate`（例如测试环境）时不加它直接运行，并在 `runner.log` 里记一行警告。
- **`_runner`**：内部子命令，不出现在 `--help` 里。拿锁失败就写日志并退出，不碰状态。
- **logs ID [-f]**：输出当前运行（最新的 `runs/<stage>-N/stdout.log`）。`-f` 持续跟随；阶段切换产生新的运行目录时，自动切到新文件；runner 退出（锁释放）后输出最后的状态，然后退出。Ctrl-C 退出时不报错。
- **中断识别**（第 8 节）：`status = running` 但锁空闲，就是「中断」。`ls` 和 `show` 显示为「中断」，`--json` 中的表示方式见「待确认」第 1 条。中断后用 `run` 继续（M2 已实现，第 6、8 节）；M3 只需确认后台启动时同样适用。
- **stop**：沿用 M2 的实现（向 runner 发 `SIGTERM`），确认它在后台运行时同样有效。
- **断线不受影响**：runner 在独立的会话里运行，和启动它的终端没有关系。关掉终端、发 `SIGHUP` 给原来的终端进程组，runner 都要继续运行。

### 不要动

- 第 5 节文件格式、第 5.6 节 StageResult、第 7.8 节模块接口
- M0 的 `state`、`lock`、`events`、`paths`、`config` 模块；`gitops.py`、`verify.py`、`adapters/`；依赖文件
- 不引入 tmux、launchd、常驻服务

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 45 秒；测试结束后没有遗留的 runner 或假 CLI 进程
- [ ] `run ID`（不加 `--fg`）在 3 秒内返回，任务随后在后台走到 review；`runner.log`、`runner.pid` 在运行期间存在，结束后 `runner.pid` 已删除
- [ ] 对正在运行的任务再执行 `run` 返回退出码 4，不会启动第二个 runner
- [ ] 两个任务用 `slow` 场景同时运行：运行时间有重叠（用事件时间戳断言），各自有独立的 worktree、分支和产物，最终都到达 review
- [ ] 两个任务同时运行时，对 A 执行 `stop`：A 进入 failed（`kind = "stopped"`），B 不受影响，照常到达 review
- [ ] 对 runner 发 `kill -9` 后，`ls` 和 `show` 都显示「中断」（含 `--json`）；用 `run ID` 在后台继续后能到达 review；恢复前残留的假 CLI 进程已被终止（「待确认」第 3 条）
- [ ] 启动后台任务后，模拟终端断开（结束启动它的进程，或对其进程组发 `SIGHUP`），runner 继续运行并完成
- [ ] `logs ID` 输出当前运行的内容；`logs -f` 在阶段切换时跟到新文件，runner 结束后自动退出
- [ ] `answer`、`approve`、`retry` 不加 `--no-run` 时在后台继续，命令立即返回
- [ ] `sebland --help` 中看不到 `_runner`
- [ ] 已获同意的「待确认」项写进 `docs/architecture.md`；README 只写实际验证过的命令
- [ ] 人工核对：在本机终端启动一个任务后关掉终端窗口，重新打开后用 `ls` 和 `logs` 能看到它仍在运行或已经完成

## 待确认

1. **「中断」在 `--json` 中怎么表示**：建议不新增状态值（第 6 节的状态机不变），在 `ls --json` 和 `show --json` 的每个任务中增加一个派生字段 `"interrupted": true/false`，只在输出时计算，不写进 `state.json`。——待用户确认
2. **中断后怎么恢复**：已在 M2 设计中决定（2026-12-09，第 6、7.6、8 节）——用 `run` 从当前阶段继续；`retry` 仍只接受 failed 和 review。
3. **runner 被 kill -9 后残留的子进程**：runner 被强制结束时来不及清理，CLI 子进程在自己的会话里，可能还在运行，并继续修改 worktree。要清理就得知道子进程的进程组号，但它只在 `run_cli()` / `run_verify()` 内部。建议：
   - 给 `run_cli()`、`run_verify()` 和 `Adapter.run()` 各加一个可选关键字参数 `on_spawn: Callable[[int], None] | None = None`，子进程启动后用它的进程组号调用一次。默认 `None`，已有调用方不受影响；
   - runner 用它把 `child_pgid` 写进 `runner.pid`（M2 写的 JSON 里加一个字段）；`runner.pid` 在中断时不会被删除，正好留作这个用途；
   - 恢复中断任务前，如果这个进程组还活着，先把它终止，再开始运行。

   这会给第 7.8 节的 A、B 接口加一个向后兼容的参数，因此本卡负责文件要加上 `adapters/base.py`、`adapters/claude.py`、`adapters/codex.py`、`verify.py`（只限这一处改动），并修改第 5.1、7.8 节。——待用户确认

4. **停止原因怎么传给 CLI**（技术问题，Claude 定稿时写进技术方案，不需要你决定）：M2 的 runner 把前台退出码（130 或 143）挂在 `State` 的动态属性 `_foreground_exit_code` 上，不存盘，也不在类型定义里（见 M2 卡审核的建议 1）。M3 改为后台运行后，定稿时统一成一种做法。

## 交接

- **分支与提交**：
- **改动**：
- **验证**：
- **架构改动摘要**：
- **未完成 / 下一步**：
