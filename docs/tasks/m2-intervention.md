# M2 人工介入与恢复

- **状态**：草稿（用户确认「派活」和「待确认」后改为「待开始」）
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m2-intervention` · `/Users/xinjielin/.codex/worktrees/m2-intervention/sebLand`
- **依据**：`docs/architecture.md` 第 5.1、5.4、5.5、6、7.5–7.8、8、9、13 节
- **前置**：M1-C 已验收并合入 main；M1-C 卡上「默认策略」已有答复；本卡「待确认」已有答复

## 派活

### 目标

任务停下来之后，能在终端里把它一直推进到结束：回答问题、批准设计、从指定阶段重试、中途终止、验收或驳回、清理 worktree。全部在前台运行，后台运行属于 M3。

### 负责文件

- `src/sebland/cli.py`：新增 `answer`、`approve`、`retry`、`stop`、`accept`、`reject`、`clean`
- `src/sebland/runner.py`：从指定阶段继续运行；把 `answers.md` 传给提示词渲染；处理 `SIGTERM`；写入和删除 `runner.pid`
- `src/sebland/answers.py`（新建）：`answers.md` 的追加格式（第 7.5 节）和读取
- `src/sebland/gitops.py`：只**新增** `git worktree remove` 和 `reset --hard <base_sha>` 两个函数，不改已有函数的签名和行为
- `tests/test_m2_*.py`（新建）；`tests/conftest.py` 和 `tests/fakes/` 只允许新增 fixture 或场景（例如按 agent 分别指定场景，让 claude 成功、codex 失败）
- `docs/architecture.md`：只改下方「待确认」中已获同意的部分（第 4、6、7.5–7.7、8、9、13 节），与代码放在同一分支
- `README.md`：加入本卡实际验证过的命令；本任务卡：状态、待确认、交接

### 实现要点

- **锁**：所有改状态的命令先拿任务锁，拿不到返回退出码 4「任务正在运行」。命令改完状态后要接着运行时，在同一进程里继续持有这把锁进入 runner，不先释放再重新获取。
- **answer**（第 7.5 节）：
  - 交互模式逐题提问，有 `options` 就编号列出，直接回车取 `default`；`answer ID QID TEXT` 只回答一题。
  - 每答一题就追加到 `answers.md`，从 `pending_questions` 中移除，并记录 `answered` 事件。
  - 还有未答的问题时，状态保持 `waiting_user`。全部答完后，状态改为 running（同一阶段），再按「待确认」第 2 条继续运行。
  - 重新运行时，按第 7.8 节的提示词接口传入 `answers.md` 全文。
- **approve**：只在 `waiting_user` 且 `gate = "design_review"` 时可用。清除 gate，阶段改为 implement，然后继续运行。
- **retry --from S**（第 7.6 节）：只在 failed 或 review 时可用。S 之后各阶段的旧产物改名：`design.md` → `design.prev.md`，`result.md` → `result.prev.md`，`verify.log` → `verify.prev.log`；已有的 `*.prev.*` 直接覆盖（`runs/` 下的完整记录不受影响）。`runs` 编号继续递增。还没有 worktree 时，`--from implement` 和 `--from verify` 返回退出码 4。
- **--reset**：执行 `git reset --hard <base_sha>` 前要求输入 `y` 确认；非终端环境的处理见「待确认」。
- **stop**：方式见「待确认」第 4 条。stop 命令本身不写 state，由持锁的 runner 写入 `failed`（`kind = "stopped"`）和 `stopped` 事件后退出。
- **accept / reject**：只在 review 时可用，只改状态，然后输出一条合并提示（例如 `git -C <repo> merge sebland/<ID>`），不执行合并。
- **clean**：只在 accepted 或 rejected 时可用。删除 worktree，保留分支，把 `state.worktree` 置为 `null`，记录 `cleaned` 事件。清理之后，`show` 不能再调用第 7.8 节的 `diffstat()`（worktree 已经不在了，会抛 `GitError`），改为显示「worktree 已清理」。
- **失败分类**：M1-C 已经把异常转换成 `error.kind`，本卡补全测试，覆盖 claude 和 codex 两个阶段各自的 fail、timeout、bad_json。
- 「中断」识别、后台运行、`logs` 属于 M3，本卡不做。

### 不要动

- 第 5 节的文件格式（`answers.md` 格式已经由第 7.5 节规定）、第 5.6 节 StageResult、第 7.8 节中 A、B 已有的接口
- M0 的 `state`、`lock`、`events`、`paths`、`config` 模块；依赖文件
- `background.py`、`logs`、push、自动合并
- 「待确认」没有获得同意的架构改动

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 30 秒；只用临时 `SEBLAND_HOME`、临时仓库和假 CLI
- [ ] `ask_once`：`run --fg` 停在 `waiting_user`，有两个问题；用非交互方式答完 Q1 后仍是 `waiting_user`，只剩一题；答完 Q2 后自动重跑同一阶段，假 CLI 日志显示提示词里带有回答，最终到达 review
- [ ] 交互式 `answer`（测试中用 stdin 模拟）：编号选项和回车取默认值都可用；`answers.md` 符合第 7.5 节格式
- [ ] `design_gate = "always"`：`run --fg` 停在 `gate = "design_review"`；`approve` 后走到 review；没有闸门时 `approve` 返回退出码 4
- [ ] claude 和 codex 各自的 fail、timeout、bad_json 都进入 failed，`error.kind` 分别为 `exit`、`timeout`、`bad_output`，`error.run` 指向对应运行；`blocked` 进入 failed，`summary` 写进 `error.message`
- [ ] implement 失败后 `retry --from implement`：假 CLI 日志显示没有再调用 claude；复用原 worktree；`runs` 编号递增；`result.md` 已改名为 `result.prev.md`
- [ ] `retry --from design` 会把 `design.md`、`result.md`、`verify.log` 改名；在不允许的状态下 retry 返回退出码 4，并提示当前允许的操作
- [ ] `--reset` 不确认就不执行；确认后 worktree 的 HEAD 等于 `base_sha`
- [ ] stop：测试中用子进程运行一个慢场景的 `run --fg`，执行 `stop` 后任务进入 failed（`kind = "stopped"`），假 CLI 子进程已不存在，锁已释放，有 `stopped` 事件；对没有在运行的任务执行 stop 返回退出码 4
- [ ] accept / reject 只在 review 时可用，输出合并提示，目标仓库的 base 分支不变
- [ ] clean 只在 accepted / rejected 时可用：worktree 目录已删除，分支仍在
- [ ] runner 运行期间，对同一任务执行 answer、approve、retry、accept、reject、clean 都返回退出码 4，状态不被破坏
- [ ] 已获同意的「待确认」项已写进 `docs/architecture.md`（含第 2 节「已定决策」表），和代码在同一分支；README 只写实际验证过的命令

## 待确认

以下是起草时发现的设计空缺，每条附建议。用户答复后，由执行 agent 在本分支里同步修改架构。

1. **accept / reject / clean 归属**：第 9 节定义了这三个命令，但第 13 节的里程碑表没有把它们列进任何里程碑。建议归入 M2，因为没有它们，任务停在 review 就无法结束。——待用户确认
2. **M2 中 answer / approve / retry 之后怎么继续运行**：第 7.5 节写的是「自动在后台运行」，但后台运行要到 M3 才有。建议 M2 先在前台接着运行（效果等同 `run --fg`），到 M3 再改为默认后台。`--no-run` 的含义不变。——待用户确认
3. **`--no-run` 之后怎么启动**：这时状态已经是 running，但没有 runner 在运行；按现在的状态机（以及第 7.1 节 M1 的写法），`run` 只接受 created。建议让 `run` 同时接受「running 且锁空闲」的任务，从当前阶段继续。这也正好是 M3「中断」恢复的入口。需要修改第 6 节转移表和第 9 节 `run` 一行。——待用户确认
4. **stop 的实现方式**：第 7.7 节只写了「对进程组发信号」。但 stop 命令拿不到锁，也不知道当前子进程是谁，子进程的 Popen 对象在 A、B 的 `run_cli()` / `run_verify()` 内部，runner 也拿不到。建议：
   - runner 启动后（前台、后台都一样）写入 `runner.pid`（JSON：`{"pid": runner 进程号}`），正常退出时删除；
   - `stop` 向 runner 发 `SIGTERM`；
   - runner 的 SIGTERM 处理函数抛出一个停止异常。这个异常会打断正在等待的 `run_cli()` / `run_verify()`，由它们按第 7.8 节「被异常中断时先终止进程组」清理子进程（这条行为依赖 M1-0 补审必须改第 1 条，应在 M1 中已经实现）。runner 捕获后写 `failed / stopped` 并退出，处理方式与 M1-C 的 Ctrl-C 相同；
   - `stop` 最多等 15 秒。runner 仍未退出时，对 runner 发 `SIGKILL`，并提示「子进程可能残留」。这时状态停在 running、锁已空闲，显示为「中断」，残留进程由 M3 处理。

   需要修改第 5.1、7.7、8 节。——待用户确认
5. **非终端环境下的 `retry --reset`**：没法交互确认，建议直接拒绝，退出码 2，提示到终端里执行。这样不需要新增 `--yes` 参数。——待用户确认

## 交接

- **分支与提交**：
- **改动**：
- **验证**：
- **架构改动摘要**：
- **未完成 / 下一步**：
