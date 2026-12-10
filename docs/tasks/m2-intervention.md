# M2 人工介入与恢复

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m2` · `/Users/xinjielin/.codex/worktrees/m2/sebLand`
- **依据**：`docs/architecture.md` 第 2、5.1、5.5、6、7.5–7.8（含「M2 新增接口」）、8、9、13 节
- **前置**：M1 已合入 main（`26ccf32` 之后）；M2 的设计已写进技术方案（`claude/m2-design` 合入 main 之后开始）

## 派活

### 目标

任务停下来之后，能在终端里把它一直推进到结束：回答问题、批准设计、从指定阶段重试、中途停止、中断后继续、验收或驳回、清理 worktree。M2 全部在前台运行；后台运行、「中断」的显示和 `logs` 属于 M3。

### 负责文件

- `src/sebland/cli.py`：新增 `answer`、`approve`、`retry`、`stop`、`accept`、`reject`、`clean`；`run` 接受中断的任务；`show` 在 worktree 清理后的显示；退出码 130、143
- `src/sebland/runner.py`：按第 7.8 节「M2 新增接口」拆出 `continue_task()`；`StopRequested`；`runner.pid`；SIGTERM 处理；中断后继续
- `src/sebland/answers.py`（新建）
- `src/sebland/gitops.py`：只新增 `reset_worktree()`、`remove_worktree()`
- `src/sebland/verify.py`、`src/sebland/proc.py`：只加第 7.7 节「验收命令的残留进程」这一处
- `tests/test_m2_*.py`（新建）；`tests/conftest.py`、`tests/fakes/` 只允许新增 fixture 或场景，现有测试保持通过
- `README.md`：加入本卡实际验证过的命令；本任务卡：状态、待确认、交接

### 实现要点

设计细节以技术方案为准，这里只列容易漏的地方：

- **锁**：所有改状态的命令先拿锁，拿不到退出 4。answer、approve、retry 改完状态后不释放锁，直接调用 `continue_task()`（第 9 节「接着运行」）。
- **answer**（第 7.5 节）：每答一题立即追加 `answers.md`、从 `pending_questions` 移除、记 `answered` 事件并保存；中途 Ctrl-C 时，已答的题保留。交互模式只在 stdin 是终端时可用；QID 不存在退出 2；不在等问题时退出 4。
- **approve**：只在 `gate = design_review` 时可用，记 `approved` 事件。
- **retry**（第 7.6 节）：注意前提检查（`--from implement` 要 `design.md`，`--from verify` 要 worktree）、改名规则、重置 `error`/`verify`/`gate`/`pending_questions`、`retried` 事件。`--reset` 要输入 `y` 确认，非终端退出 2。
- **stop**（第 7.7 节）：stop 命令不写 state；runner 写 `failed/stopped`。SIGTERM 到达时不在阶段中，就只记下请求，在下一阶段开始前停下。`runner.pid` 在 `finally` 中删除。
- **中断后继续**（第 6、8 节）：`run` 遇到「running 且锁空闲」的任务时，先把 `ended_at` 为 null 的旧 runs 条目补上结束时间、`outcome = "interrupted"`，再从当前阶段重跑；implement 阶段复用 worktree。
- **accept / reject / clean**（第 9 节）：只改状态和记事件，不合并、不删除分支。`clean` 默认不加 `--force`，worktree 有未提交改动时报 `GitError`，退出 4，并提示可以加 `--force`。
- **验收命令的残留进程**（第 7.7 节）：`run_verify()` 在 `sh` 正常结束后，对进程组补发一次 SIGTERM。
- **失败分类**：M1 已经实现，本卡补全测试：claude 和 codex 各自的 fail、timeout、bad_json。假 CLI 已支持 `SEBLAND_FAKE_CLAUDE_SCENARIO` / `SEBLAND_FAKE_CODEX_SCENARIO` 分别指定场景。

### 不要动

- 第 5 节文件格式（`runner.pid` 已在第 5.1 节定义）、第 5.6 节 StageResult、第 7.8 节 A、B、C 已有函数的签名
- M0 的 `state`、`lock`、`events`、`paths`、`config` 模块；依赖文件
- `docs/architecture.md`：实现中发现技术方案写得不对或不够，写进「待确认」，不要自行修改
- 后台运行、`logs`、「中断」在 `ls`/`show` 中的显示（M3）；push、自动合并

### 验收

- [x] `uv run pytest` 全部通过，耗时少于 30 秒；只用临时 `SEBLAND_HOME`、临时仓库和假 CLI；测试结束后没有遗留进程
- [x] `ask_once`：`run --fg` 停在 `waiting_user`，有两个问题；`answer ID Q1 文本` 后仍是 `waiting_user`、只剩一题；`answer ID Q2 文本` 后在前台重跑同一阶段，假 CLI 日志显示提示词带有回答，最终到达 review
- [x] 交互式 `answer`（用伪终端或可注入的输入模拟）：编号选项、自由输入、回车取默认值都可用；没有默认值时回车会重新提问；`answers.md` 符合第 7.5 节格式
- [x] answer 的错误情况：QID 不存在退出 2；stdin 不是终端且没给 QID 退出 2；任务不在等问题（含设计闸门）退出 4
- [x] `--no-run`：answer 答完、approve、retry 加 `--no-run` 后，任务是 running 且锁空闲，没有调用 CLI；之后 `run ID --fg` 从该阶段继续并到达 review
- [x] `design_gate = "always"`：`run --fg` 停在 `gate = design_review`；`approve` 后走到 review；没有闸门时 `approve` 退出 4
- [x] claude 和 codex 各自的 fail、timeout、bad_json 都进入 failed，`error.kind` 分别为 `exit`、`timeout`、`bad_output`，`error.run` 指向对应运行；`blocked` 进入 failed，`summary` 写进 `error.message`
- [x] implement 失败后 `retry --from implement`：假 CLI 日志显示没有再调用 claude；复用原 worktree；`runs` 编号递增；`result.md` 改名为 `result.prev.md`；`error` 已清空
- [x] `retry --from design` 把 `design.md`、`result.md`、`verify.log` 改名，`verify` 重置为 null；前提不满足、状态不允许时退出 4，并提示当前允许的操作
- [x] `--reset`：输入 `y` 后 worktree 的 HEAD 等于 `base_sha`，已跟踪的改动和未跟踪文件都已清除，被忽略的文件保留；输入其他内容时什么都不做；非终端退出 2
- [x] stop：子进程中运行慢场景的 `run --fg`，`stop ID` 退出 0；任务进入 failed（`kind = stopped`）；有 `stopped` 事件；假 CLI 及其子进程已结束；锁已释放；`runner.pid` 已删除；前台进程退出码 143。对没有在运行的任务 stop 退出 4
- [x] stop 超时：用一个忽略 SIGTERM 的测试 runner（或可注入的等待时间）验证 15 秒后发 SIGKILL、stop 退出 1；测试本身要在 30 秒总时限内（等待时间可通过参数缩短）
- [x] 中断后继续：用 SIGKILL 结束一个前台 runner，`run ID --fg` 能继续并到达 review；旧 runs 条目的 `outcome` 为 `interrupted`
- [x] accept / reject 只在 review 时可用，有对应事件；accept 输出合并命令；目标仓库 base 分支不变
- [x] clean 只在 accepted / rejected 时可用：worktree 目录已删除，分支仍在，`state.worktree` 为 null，`show` 显示「worktree 已清理」；有未提交改动时不加 `--force` 退出 4，加了就成功
- [x] runner 运行期间，对同一任务执行 answer、approve、retry、accept、reject、clean 都退出 4，状态不被破坏
- [x] 验收命令用 `&` 启动的后台进程，在 `run_verify()` 返回后已不存在
- [x] README 只写实际验证过的命令；交接记录基线 SHA 和交付 SHA

## 待确认

<!-- 设计问题已由用户在 2026-12-09 授权 Claude 按建议定稿，写入技术方案第 2 节。执行中有新问题写在这里。 -->

### Claude 审核 `codex/m2`（2026-12-09，审核时 HEAD 为 `937dff2`）

`codex/m2` 从 `c456fb0` 开始，用一个提交 `937dff2` 完成。审核时在 worktree 里实际运行了两次 `uv run pytest -q`：158 项全部通过，耗时 31.8 秒和 32.3 秒，结束后没有遗留进程。18 条验收逐条对过：除第 1 条的耗时略超（见建议 3）以外都满足，行为类的验收都有对应的测试。第 7.8 节「M2 新增接口」的签名一致，没有改动「不要动」里的内容。`gitops.py` 把 worktree 检查抽成了 `_require_task_worktree()`，行为不变，可以接受。

整体质量好。stop 比设计更稳：`runner.pid` 用文件锁确认属于仍在运行的 runner，不会向被复用的 PID 发信号。

**必须改**（合入 main 之前）

1. **补发 SIGTERM 不能改变验收结果**（第 7.4 节：`verify.exit_code` 是验收看的核心指标；第 7.7 节「验收命令的残留进程」）：`proc.signal_residual_processes()` 的第一次 `os.killpg(..., SIGTERM)` 只处理了 `ProcessLookupError`。macOS 上，进程组里只剩僵尸进程时 `killpg` 返回 EPERM（函数里的注释也提到了）。这时 `PermissionError` 会从 `run_verify()` 抛到 runner，被 `except OSError` 记成 verify 阶段失败（`kind = exit`），验收命令原本的退出码就丢了。
   - 审核时在本机复现了：验收命令里的后台进程先派生一个子进程，再用 `setsid` 离开进程组，子进程退出后成了留在组里的僵尸。命令以 `exit 7` 结束，`run_verify()` 却抛出了 `PermissionError`。
   - 第 7.7 节原来只写了 `ProcessLookupError`，是方案的遗漏，已经补上。
   - 修改：第一次 `killpg` 也忽略 `PermissionError`。补一条测试：monkeypatch `os.killpg`，让第一次调用抛出 `PermissionError`，断言 `run_verify()` 仍然返回命令原本的退出码。

**建议**（不阻塞合入）

1. **前台退出码挂在 `State` 的动态属性上**：runner 给 `State` 加了 `_foreground_exit_code`，cli 用 `getattr` 读取；这个属性不存盘，也不在类型定义里。第 7.8 节只说「按停止原因」返回 130 或 143，没写原因从哪里来，是方案没写清楚。M2 先这样，不用改；Claude 定稿 M3 时一起定（已记在 M3 卡「待确认」第 4 条）。
2. **M1 的 `terminate_process_group()` 有同样的问题**：第一次 `killpg` 遇到 EPERM 也会抛出（例如 leader 恰好在超时那一刻退出、成了僵尸），超时或停止就会被记成 `exit`。可以和必须改第 1 条一起修，`proc.py` 多改的这一处算在本卡范围内。
3. **测试耗时**：审核时全套约 32 秒，略超「少于 30 秒」（Codex 测得 29.07 秒）。建议 M2 不因此返工；M3 卡的上限已放宽到 45 秒。

**下一步**：Codex 先把最新的 main 合并进 `codex/m2`，按「必须改」修改并补测试，更新交接（改了什么、怎么验证的），状态保持「待验收」。Claude 复验通过后，由用户决定合入 main。

**复审结论（2026-12-09）**：必须改已完成（`09a8d5f`），建议 2 也一起改了。

- `signal_residual_processes()` 第一次 `killpg` 遇到 EPERM 时结束清理，保留验收结果。
- `terminate_process_group()` 第一次 SIGTERM 遇到 EPERM 时，先看 leader 是否已经退出；SIGKILL 遇到 EPERM 时直接结束 leader。
- 3 条新测试用注入的 EPERM 覆盖这两条路径。审核时在本机复现的那条验收命令，现在 `run_verify()` 正确返回 7。

Claude 复跑 `uv run pytest -q`：161 项通过，耗时 28.5 秒，没有遗留进程；18 条验收全部满足。审核通过，用户授权由 Claude 合并：`main` 已快进到 `09a8d5f`；合入 M4 之后在 main（`3e21ad5`）上复跑，仍是 161 项通过。

## 交接

- **分支与提交**：`codex/m2` 从 `c456fb0` 建立，worktree 为 `/Users/xinjielin/.codex/worktrees/m2/sebLand`，初次交付提交为 `937dff2`。本轮通过 `086ecae` 合入 `main` 的 `f458699`。审核修复与交接在同一提交，可用 `git log -1 --format=%H -- docs/tasks/m2-intervention.md` 查看。
- **改动**：
  - 实现 `answer`、`approve`、`retry`、`stop`、`accept`、`reject`、`clean`。回答逐题保存，批准和重试可持同一把锁继续跑，也可用 `--no-run` 延后。
  - `run ID --fg` 支持从中断时的阶段继续。runner 持锁发布 `runner.pid`，再用同一文件的锁核对 PID 是否属于活跃 runner。`stop` 等任务锁释放后才报告成功。SIGINT 和 SIGTERM 都会清理当前进程组并记录停止事件，分别退出 130 和 143。
  - 重试按阶段轮转产物，已完成的验收日志同时保存在各自的运行目录。`--reset` 需要在终端确认，`clean` 保留任务分支。
  - 验收命令正常退出时对剩余进程组补发一次 SIGTERM，保留命令原有退出码。按架构，主动忽略 SIGTERM 或脱离进程组的后台进程不走强杀路径。
- **验证**：
  - `uv sync --locked`、`uv run pytest` 和 `git diff --check` 通过。全套 **158 项通过，耗时 29.07 秒**。保留真实子进程的 stop、SIGKILL 恢复和后台子进程退出测试，分类测试另覆盖两种适配器异常到 runner 状态的映射。
  - 用临时仓库、临时 `SEBLAND_HOME` 和假 CLI 验证命令入口。答完最后一题与批准设计均自动继续到 review，accept/reject/clean 正常。未启动真实 agent。
  - stop 测试确认停止后释放锁、删除 PID 文件、两个进程均退出。超时测试用缩短的等待时间验证 SIGKILL 和退出 1，同时保留任务状态供 `run` 恢复。
- **未完成 / 下一步**：M2 及本轮审核修复在 `codex/m2` 待验收。后台运行、日志跟随和「中断」状态显示留给 M3。

### Claude 审核修复（2026-12-09）

- **必改第 1 条**：正常验收结束后，残留进程组首次收到 SIGTERM 时若系统返回 `EPERM`，清理结束并保留验收原结果。回归测试注入该错误，确认验收命令 `exit 7` 的结果和日志均为 7。
- **建议第 2 条**：超时或停止清理首次发送 SIGTERM 遇到 `EPERM` 时，先核对组长是否已退出。若仍存活，继续有界等待，必要时尝试 SIGKILL。如果进程组拒绝 SIGKILL 且直属子进程仍在，就单独停止该子进程。回归测试覆盖组长已退出和仍存活两种情况。
- **处理范围**：按用户本轮指令处理上述两条，建议第 1、3 条维持原状。
- **复验**：3 个新增回归用例先在修复前复现失败。修复后 13 个进程相关测试通过；全套 `uv run pytest -q` 为 **161 项通过，耗时 29.25 秒**。`git diff --check` 通过。
