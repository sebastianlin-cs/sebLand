# M1-C 前台主链路集成与真实试跑

- **状态**：待开始
- **负责 agent**：Codex A（A 卡结束后转入本卡；不与 A/B 同时写入）
- **分支 / worktree**：`codex/m1-integration` · `/Users/xinjielin/.codex/worktrees/m1-integration/sebLand`
- **依据**：`docs/architecture.md` 第 4–14 节中 M1 的范围；M1-0、A、B 的已验收交接
- **前置**：M1-0 结论纳入 main；A、B 已分别验收、记录交付 SHA 并停止写入；具体合入顺序见下方

## 派活

### 目标

把两条已验收的组件支线接成 `sebland run ID --fg` 的完整前台流程：design → implement → verify → review。先用假 CLI 完成独立验收，再完成用户选定小仓库的真实试跑，交付整个 M1。

### 集成顺序

1. 从包含本组任务卡和 M1-0 已验收结论的最新 main 建立本卡分支/worktree。
2. 核对 A/B 的共同起点与已验收 SHA，在本卡分支依次合入 **A 的已验收提交 → B 的已验收提交**，保留提交历史，在交接中记录两个 SHA；不直接把未验收的新分支头带入。
3. 先运行组件和 M0 回归测试，再接 runner、CLI 与端到端测试。若组件接口与审查结论不符，协调原负责人修复并重新验收，不在集成中擅自重写组件。
4. 完成假 CLI 主链路、最小安全停止行为与全套回归，再核对 A 的全部〔实测〕结论，执行本卡真实试跑。
5. M1 整体验收后，依用户届时授权将本集成分支合入 main；此时再把 A/B/C 和任务索引标为已完成。A/B 在整体合入前保持待验收，交接可注明「组件验收通过，等待 C 集成」。

### 负责文件

- `src/sebland/runner.py`、`src/sebland/cli.py`
- `tests/test_runner.py`、`tests/test_m1_integration.py`、`tests/test_cli.py`
- `tests/conftest.py`：A/B 停止写入后，仅补集成 fixture，保留临时目录与假 CLI 隔离
- `README.md`：「安装与开发」中的 M1 实际用法及已验证命令
- 本任务卡：状态、待确认、交接
- `docs/tasks/README.md`、A/B 卡：仅在整体验收和合并时更新状态、验收/集成记录；不更改派活范围

合入 A/B 已验收提交所引入的文件属于组件交付；上述清单限制的是本卡自行编辑的文件。组件、M0 公共层或接口确需改动时，先协调并在「待确认」记录，按共同规则处理。

### 实现边界

- `run --fg` 先校验 task.md、解析唯一任务编号并拿任务锁。runner 整段持锁，沿用 M0 的原子状态写入、状态转移和追加事件入口，避免再次获取同一任务锁。
- C 负责 `runs/<stage>-N` 编号及目录、prompt、stdout/stderr 的归档协调、output.json、design.md/result.md、state/events；A/B 根据明确路径执行各自模块职责。
- design 在目标原仓库只读执行；首次 implement 才建立任务 worktree，成功后按显式配置提交，由 sebland 独立运行 accept。verify 无论成功、失败或超时都进入 review，并保留退出码与耗时。
- M1 主链路测试显式设置 `design_gate=auto`、`auto_commit=true`。`needs_input` 必须停在 waiting_user；`design_gate=always` 必须停在设计闸门；`blocked`、坏输出和调用失败必须停止并记录既有错误信息，不推进后续阶段。
- 本卡只接前台运行和上述必要停止边界。answer/approve/retry/stop 的命令与完整恢复属于 M2，默认后台与 logs 跟随属于 M3；未支持模式的行为遵循 M1-0 的已确认结论。

### 不要动

- A/B 负责的生产组件和假 CLI；M0 状态/路径/配置/锁模块；依赖文件和未获同意的架构契约
- `background.py`、M2/M3 命令、图形界面、自动合并到目标 base 分支、push
- Obsidian 笔记；真实试跑记录需要写入笔记时，在本卡交接提供草稿

### 验收

- [ ] A/B 已验收 SHA 和合入顺序记录完整，组件与 M0 回归先通过
- [ ] `uv run pytest` 全部通过且少于 30 秒；自动测试只用临时 SEBLAND_HOME、临时仓库和假 CLI
- [ ] 假 CLI done 场景通过真正的 `run ID --fg` 从 created 到 review；两个 agent 阶段按顺序调用，目录和文档齐全，任务分支有实现提交，原仓库基础分支和工作区保持原样
- [ ] 每阶段的 prompt、原始输出、output.json、运行编号与状态/事件可追溯；整个运行持有任务锁，第二个 run 立即失败且不损坏状态
- [ ] accept 由 sebland 在 worktree 独立执行；成功、非零退出、超时 124 均进入 review，verify.log 和 show/JSON 中可查看结果
- [ ] needs_input、设计闸门、blocked 与调用失败均安全停止，没有误提交或继续验收；M0 的 new/ls/show 回归通过，show 可标出无代码改动
- [ ] README 只记录实际验证过的 M1 命令；`uv tool install -e .` 后从仓库外能运行相关命令
- [ ] A 卡的全部〔实测〕已核对并汇总；用户选定的真实小仓库完整跑通一次，实际验收命令、退出码、任务分支和日志路径记录齐全

### 合并收尾（功能验收通过后执行）

- [ ] 整个 M1 经用户授权合入 main 后，A/B/C 状态与索引同步完成；没有用假 CLI 通过替代真实试跑完成

## 待确认

- **默认策略**：架构第 2、15 节仍把设计闸门默认值和自动提交列为待确认；当前配置中的 `auto` + `true` 不等于用户已确认策略。按届时用户答复处理；答复前可通过显式测试配置验证主链路，不自行改配置契约或把默认策略标为已定。
- **真实试跑**：执行前由用户指定/确认目标小仓库绝对路径、base、任务目标及 accept 命令，并据此编写用户 task.md。未确定前不选用 sebLand 主工程或其他真实项目充当试跑目标；真实调用依届时派活授权执行。

## 交接

- **分支、基线、A/B 已验收 SHA 与集成提交**：
- **改动**：
- **自动测试与独立验收**：
- **〔实测〕结论汇总与真实试跑记录**：
- **Obsidian 试跑记录草稿（如需）**：
- **用户授权、main 合入提交与状态更新**：
- **未完成 / 下一步**：
