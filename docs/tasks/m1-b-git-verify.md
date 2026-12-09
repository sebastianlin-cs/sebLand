# M1-B Git 隔离与独立验收

- **状态**：待开始
- **负责 agent**：Codex B（与 A 不同的独立开发会话）
- **分支 / worktree**：`codex/m1-git-verify` · `/Users/xinjielin/.codex/worktrees/m1-git-verify/sebLand`
- **依据**：`docs/architecture.md` 第 4、5.4、7.3–7.4、7.7、11–14 节；M1-0 已验收的衔接结论
- **前置**：M1-0 验收结论已纳入 main；与 A 从同一个 main 提交创建分支，并在交接记录共同基线 SHA

## 派活

### 目标

交付任务专属 worktree/分支、自动提交、diffstat 和独立验收模块。B 不依赖 A 的实现，不调用任何 agent CLI；验收命令来自用户的 task.md，由 sebland 执行。

### 负责文件

- `src/sebland/gitops.py`、`src/sebland/verify.py`
- `tests/test_gitops.py`、`tests/test_verify.py`（本卡新增 fixture 放在这些文件中）
- 本任务卡：状态、待确认、交接

### 实现边界

- 按指定 repo/base 解析并返回 base_sha，在指定路径建立 `sebland/<ID>` 分支和 worktree；已有匹配 worktree 可复用，路径或分支不一致时明确报错，不覆盖已有工作。
- 提交仅针对任务 worktree，沿用用户 Git 身份；按配置控制自动提交，返回提交和无改动信息及 diffstat。Git 失败能由 C 写入既有 error 格式。
- 在指定 worktree 执行 `/bin/sh -c <accept>`；将命令、开始时间、合并的 stdout/stderr、退出码和耗时写入指定 verify.log。正常失败保留原退出码，超时记 124；进程组清理遵循第 7.7 节。
- 返回供 C 使用的 worktree/commit/verify 结果；不持有或写入全局 state/events，不决定阶段和运行次数，不依赖 A 的未完成模块。
- 测试只在临时 Git 仓库中设置局部测试身份。M0 的 git_repo fixture 只为初始提交传了临时 `-c` 身份，后续提交测试不能依赖用户全局配置或修改它。

### 不要动

- A 的 schema/prompts/adapters、假 CLI、`tests/conftest.py` 和测试
- `runner.py`、`cli.py`、README、M0 公共层、依赖和架构契约；需变更先写「待确认」
- 本项目或目标仓库的主分支、已有未提交工作、其他任务的分支/worktree；不 push、不自动合并、不自动回滚
- M2 的 reset/retry 命令和 M3 的后台运行能力

### 验收

- [ ] `uv run pytest` 全部通过且少于 30 秒，M0 测试保持通过，不需要 A 的代码
- [ ] 临时仓库中 worktree 的目录、分支、base_sha 正确，目标 repo 的基础分支和工作区保持原样
- [ ] 匹配 worktree 复用、错误 base、分支/路径冲突均有测试；复用不清理或回滚已有改动
- [ ] 有改动时只在任务分支产生提交；自动提交关闭和无改动时不提交，返回的信息可供 C/show 使用
- [ ] verify 确实在 worktree 中运行，stdout/stderr 均入日志，日志含命令、时间、退出码和耗时
- [ ] 验收成功、非零退出与超时 124 均有测试，超时不会留下被测子进程
- [ ] Git 参数和带空格路径按参数列表处理；模块不写 state/events，不调用真实 agent
- [ ] 交接记录 C 的调用入口、结果/异常和本机身份要求，以及已验收提交 SHA

## 待确认

记录模块衔接或既有 Git/verify 契约的实际缺口；需要新增共享入口或改变数据格式时先确认，不侵入 A 的负责文件。

## 交接

- **分支、共同基线与已验收提交**：
- **改动**：
- **供 C 使用的接口 / 异常 / 路径约定**：
- **验证**：
- **〔实测〕结论**：不承担真实 agent CLI 探测；本卡 Git 与 shell 行为由临时仓库测试验证
- **未完成 / 下一步**：
