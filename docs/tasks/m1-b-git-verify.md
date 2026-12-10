# M1-B Git 隔离与独立验收

- **状态**：待验收
- **负责 agent**：Codex B（与 A 不同的独立开发会话）
- **分支 / worktree**：`codex/m1-git-verify` · `/Users/xinjielin/.codex/worktrees/m1-git-verify/sebLand`
- **依据**：`docs/architecture.md` 第 5.4、7.3、7.4、7.7、**7.8（模块接口）**、11、14 节
- **前置**：M1-0 已合入 main。与 A 从同一个 main 提交开始，并在交接中记录这个基线 SHA

## 派活

### 目标

按第 7.8 节交付三项能力：建立或复用任务专属的 worktree 和分支、在任务分支上自动提交、在 worktree 中执行验收命令。本卡不依赖 A 的代码，不调用任何 agent CLI。

### 负责文件

- `src/sebland/gitops.py`、`src/sebland/verify.py`
- `tests/test_gitops.py`、`tests/test_verify.py`（本卡需要的 fixture 写在这两个文件里，不改 `tests/conftest.py`）
- 本任务卡：状态、待确认、交接

### 实现要点

- 函数签名、返回值、异常一律照第 7.8 节写。觉得不合适时写进「待确认」，不要自行改动接口。
- worktree：解析 `base` 得到 base_sha，在给定路径建立 `sebland/<ID>` 分支和 worktree。已经存在且匹配的直接复用，不清理、不回滚其中的改动；路径或分支对不上时报错，不覆盖。
- 提交：只在任务 worktree 中 `add -A` 并提交，沿用用户的 git 身份；没有改动时不提交，返回「无改动」；返回提交 SHA 和 diffstat。
- 验收：在 worktree 中执行 `/bin/sh -c <accept>`，按第 7.4 节写 `verify.log`（命令、开始时间、合并后的 stdout/stderr、退出码、耗时）。失败保留原退出码；超时记为 124，并按第 7.7 节终止整个进程组；等待期间被任何异常打断（包括 `KeyboardInterrupt`）时，同样先终止进程组，再原样抛出。验收命令继承完整环境，不用 A 的白名单。M1 允许和 A 的 `run_cli()` 各写一份，由 C 合并。
- 所有 git 命令用参数列表调用，路径里有空格也不出错。
- 不读写全局 state/events，不决定阶段和运行编号。
- 测试只在临时 git 仓库中设置测试身份（`-c` 或环境变量），不依赖、也不修改用户的全局 git 配置。

### 不要动

- A 的 schema、prompts、adapters、假 CLI，以及 `tests/conftest.py`
- `runner.py`、`cli.py`、README、M0 公共模块、依赖文件、`docs/architecture.md`
- 目标仓库的 base 分支和已有工作；不 push、不合并、不回滚（`--reset` 属于 M2）

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 30 秒，M0 测试保持通过，不需要 A 的代码
- [ ] 对外接口与第 7.8 节逐一对应
- [ ] 临时仓库中，worktree 的路径、分支、base_sha 正确；目标仓库的 base 分支和工作区不受影响
- [ ] 匹配时复用、base 不存在、分支或路径冲突，都有测试；复用时不清理已有改动
- [ ] 有改动时只在任务分支上产生一个提交；没有改动或关闭自动提交时不提交，返回值能区分这两种情况
- [ ] 验收命令确实在 worktree 中运行；成功、非零退出、超时（124）都有测试；超时后没有残留子进程
- [ ] 带空格的路径有测试
- [ ] 被打断时清理：`run_verify()` 等待期间抛出 `KeyboardInterrupt`（在另一个线程或用信号触发），异常原样传出，验收命令及其派生的子进程已不存在
- [ ] 交接记录基线 SHA、交付提交 SHA，以及与 7.8 节不一致的地方（应当没有）

## 待确认

- **开工前需要先确定**：M1-0 卡「Claude 设计审核」中的必须改第 1 条（`run_verify()` 被异常中断时也要清理进程组）。——用户已确认（2026-12-09），第 7.7、7.8 节已更新，本卡的实现要点和验收已同步，可以开始

## 交接

- **分支、基线 SHA 与交付提交**：按本轮指令在 `codex/m1` 和 `/Users/xinjielin/.codex/worktrees/m1/sebLand` 中接续 A（`6acde4b`），共同主线基线为 `b61826a`。B 交付 SHA 可用 `git log -1 --format=%h -- docs/tasks/m1-b-git-verify.md` 查看。
- **改动**：实现 worktree 创建及基线校验复用、限定任务 Worktree 的提交、只读 diffstat 与验收日志。分开返回提交成功、无改动、关闭提交。verify 的成功、非零以及超时 124 都以 VerifyResult 返回。模块独立于 A，接口与 7.8 一致。
- **验证**：B 专项 7 项通过。全套复验 111 项通过，耗时 11.05 秒。首次全套测试观察到 A 的进程组存活探测在 macOS 偶发 EPERM，B 的实现已容忍这一瞬态，A 的对应处理由 C 提取公共函数时统一修正。临时仓库测试验证了空格路径、基线移动后的复用、冲突、Git 索引保护和超时信号传播。
- **未完成 / 下一步**：B 已交付，待验收。C 从本提交接续并统一进程组清理。
