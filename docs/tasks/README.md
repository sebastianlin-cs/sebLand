# 任务卡

每个开发任务对应一张任务卡。任务卡是派活、执行和交接的唯一记录：用户或受托主会话写清楚要做什么，执行的 agent 照卡完成，完成后在同一张卡上填写交接记录。

## 流程

1. **建卡**：用户（或受托的 agent）复制 [`_template.md`](_template.md)，命名为 `<编号>-<短名>.md`，例如 `m0-skeleton.md`。填好「派活」部分，状态设为 `待开始`，提交到 main。
2. **派活**：对执行 agent 说「读 `docs/tasks/<文件名>`，按卡开始」。不需要另外复述需求。
3. **执行**：agent 在卡上写明的分支和 worktree 中工作，只改「负责文件」里列出的文件，并把卡的状态改为 `进行中`。
   - 遇到卡上或 `docs/architecture.md` 没写清楚的地方、需要改接口的地方，写进「待确认」与主会话协调。涉及契约的变更按 AGENTS.md 办理。
4. **交接**：完成后，agent 在同一分支里填写「交接」部分，把状态改为 `待验收`，和代码一起提交。交接前按「验收」逐条自查：运行卡上要求的命令和测试，在交接里逐条写明结果，做不到的写明原因。
5. **验收与合并**（2026-12-18 更新）。Codex 主会话核对范围、证据及冲突，集成并复测，必要时安排独立复审。合格后勾选验收、标为已完成并合入本地 main。未通过的交回修正。未经授权不推送。

## 约定

- 一张卡只给一个 agent、一个分支、一个 worktree（见 `AGENTS.md`「多 agent 与 Git」）。
- 派给有角色的 agent 时，卡的「负责文件」要落在它的角色范围内（见 `docs/agents/README.md`）。
- 两张卡同时进行时，它们的「负责文件」不能重叠。
- 卡上的「派活」部分由用户或受托主会话决定；执行 agent 只填写「交接」和「待确认」，并修改「状态」；「验收」由主会话验收时勾选。
- 已完成的卡不删除，作为历史记录保留。

## 当前任务

| 卡 | 状态 | 负责 agent |
| --- | --- | --- |
| [M0 骨架](m0-skeleton.md) | 已完成 | Codex |
| [M1-0 真实 CLI 实测与模块接口](m1-0-interface-review.md) | 已完成 | Codex |
| [M1-A 协议、提示词与 CLI 适配器](m1-a-adapters.md) | 已完成 | Codex |
| [M1-B Git 隔离与独立验收](m1-b-git-verify.md) | 已完成 | Codex |
| [M1-C 前台主链路集成与真实试跑](m1-c-integration.md) | 已完成 | Codex |
| [M2 人工介入与恢复](m2-intervention.md) | 已完成 | Codex |
| [M3 后台运行与并行](m3-background.md) | 已完成 | Codex |
| [M4 客户端实测](m4-client-probe.md) | 已完成 | Codex |
| [M4b Codex App Server 实测](m4b-codex-app-server.md) | 已完成 | Codex |
| [M5a 本地服务与 Claude 对话](m5a-serve.md) | 已完成 | Codex |
| [M5b Codex 的对话运行](m5b-codex-chat.md) | 已完成 | Codex |
| [M5c 推送流的开销](m5c-stream-cost.md) | 已完成 | Codex |
| [M6 桌面客户端](m6-desktop.md) | 已完成 | Codex |
| [M6b 桌面客户端跟进：从 @ 列表选择 agent](m6b-desktop-followup.md) | 已完成 | Codex |
| [M7-0 中控实测（DeepSeek）](m7-0-orchestrator-probe.md) | 已完成 | Codex |
| [M7a 中控的 provider 与 DeepSeek 适配器](m7a-provider.md) | 已完成 | Codex |
| [M7b 中控分派的运行](m7b-orchestrated-runs.md) | 已完成 | Codex |
| [M7c 中控循环与接口](m7c-orchestrator.md) | 已完成 | Codex |
| [M7d 桌面端的中控](m7d-desktop-orchestrator.md) | 已完成 | Codex |
| [M7e 中控只协调和传递](m7e-orchestrator-handoff.md) | 已完成 | Codex |
| [M7f 可写分派不再先问](m7f-write-without-asking.md) | 已完成 | Codex |
| [M8a 切换会话保留草稿](m8a-drafts.md) | 已完成 | Codex |
| [M8 跨项目工作台](m8-activity.md) | 已完成 | Codex |
| [M9 项目与会话管理](m9-workspace.md) | 进行中 | Codex（主会话） |
| [M9A 本机工作区偏好](m9a-prefs.md) | 进行中 | Codex（持久化） |
| [M9B 会话内查找](m9b-find.md) | 进行中 | Codex（会话查找） |
| [M9C 项目侧栏](m9c-sidebar.md) | 进行中 | Codex（侧栏） |
| [（延后）手机接续](later-phone.md) | 延后 | Codex + 用户 |

## M1 执行顺序

```text
M1-0（实测 + 模块接口）→ Claude 审核 → 用户合入 main
        ├─→ M1-A（Codex A）→ 验收 → 合入 main ─┐
        └─→ M1-B（Codex B）→ 验收 → 合入 main ─┴─→ M1-C（集成 + 真实试跑）→ 验收 → 合入 main
```

- **M1-0 先做**：真实 CLI 的行为决定适配器怎么写，模块接口决定 A、B、C 能否对上。开始前用户需要先登录 Claude CLI。M1-0 修改的是 `docs/architecture.md`，合入前由 Claude 按设计角色审核。
- **A、B 并行**：从同一个 main 提交开始，在两个独立的 Codex 会话、两个 worktree 中进行。负责文件不重叠；`tests/conftest.py` 和假 CLI 只归 A。
- **A、B 各自合入 main**：两者都是还没有被调用的独立模块，各自带测试，单独合入没有风险。C 直接从最新的 main 开始，不需要再合并组件分支。
- **C 最后做**：接上 runner 和 `run --fg`，把 A、B 中重复的超时处理合并为 `proc.py`，再用用户指定的真实小仓库跑通一次。
- 每一次合入 main 都由用户决定；M0 的合并授权不延续到 M1。

### 派活方式

依次对 Codex 说：

1. 「读 `docs/tasks/m1-0-interface-review.md`，按卡开始。」
2. M1-0 合入、且补审的两条必须改已写进第 7.8 节（已在 `claude/m1-0-review` 分支写好，须先合入 main）后，分别在两个 Codex 会话里说：「读 `docs/tasks/m1-a-adapters.md`，按卡开始。」「读 `docs/tasks/m1-b-git-verify.md`，按卡开始。」
3. A、B 都合入后：「读 `docs/tasks/m1-c-integration.md`，按卡开始。」

## M1 之后

- **M2 → M3 串行**：两者都要改 runner 和 cli。
- **M4 可以和 M2 同时做**：只做实测和记录，负责文件与 M2 不重叠。M4 交接后，Claude 根据结论把 `docs/client.md` 第 5、9 节定稿成接口契约，用户确认后再起草 M5、M6 的卡。
- **M4b Codex App Server 实测**：用户决定对话里的 Codex 用 App Server（2026-12-09），M4 只验证了其中一部分。只做实测，可以和 M3、M6 同时进行。
- **M5 本地服务**需要 M3、M4b 和接口契约；**M6 桌面客户端**只需要接口契约（`docs/client.md` 第 9 节），可以和 M5 并行（先用假数据）。
- **M7 中控**在 M5、M6 之后；用户选定模型 API 后，先出一张实测卡。
- **手机接续延后**（[`later-phone.md`](later-phone.md)），客户端做完后按新的方式重新设计。
- **M2、M4 已完成**（2026-12-09）：都已复核并合入 main。
- **接下来**（2026-12-09）：M3、M4b、M6 都已定稿，负责文件互不重叠，可以同时派给三个 Codex 会话，分别说：「读 `docs/tasks/m3-background.md`，按卡开始。」「读 `docs/tasks/m4b-codex-app-server.md`，按卡开始。」「读 `docs/tasks/m6-desktop.md`，按卡开始。」M5 的卡等 M3、M4b 交接后由 Claude 起草。
- **M3、M4b、M6 已完成**（2026-12-10）：都已审核并合入 main。M4b 的结论已补进 `docs/client.md` v0.4 第 5.2、9.4 节。
- **接下来**（2026-12-10）：M5 分成两张卡依次做。M5a（本地服务与 Claude 对话）和 M6b（桌面客户端跟进）已由用户定稿，负责文件不重叠，可以同时派给两个 Codex 会话，分别说：「读 `docs/tasks/m5a-serve.md`，按卡开始。」「读 `docs/tasks/m6b-desktop-followup.md`，按卡开始。」M5b（Codex 的对话运行）等 M5a 合入后由 Claude 起草。
- **M5a、M6b 已完成**（2026-12-10）：都已审核并合入 main。审核时用户定了两条规则：Claude 的 `file.change` 在工具成功后才发；agent 的 `extra_args` 用黑名单。两条都写进了 `docs/client.md` v0.5。
- **接下来**（2026-12-10）：M5b（Codex 的对话运行）和 M5c（推送流的开销）已由用户定稿（2026-12-10）。两张卡的负责文件不重叠，可以同时派给两个 Codex 会话，分别说：「读 `docs/tasks/m5b-codex-chat.md`，按卡开始。」「读 `docs/tasks/m5c-stream-cost.md`，按卡开始。」
- **M5b、M5c 已完成**（2026-12-10）：都已审核并合入 main。M5b 的真实试跑发现，Codex 代码模式里嵌套的命令有时没有通知；用户决定暂时接受，写进了 `docs/client.md` v0.6 第 9.4 节。
- **接下来**（2026-12-10）：M5、M6 都已完成，可以开始用桌面 app 和 @claude、@codex 协作。M6b 最后一条人工核对（@ 选择和原生的选择文件夹面板）留给用户。M7（中控）要等用户选定模型 API，先出一张实测卡。
- **M7 中控**（2026-12-10）：用户选定 DeepSeek 的 `deepseek-v4-pro`，并定了中控启用后的四条规则（`docs/client.md` v0.7 第 2 节）。实测卡 M7-0 已由用户定稿（2026-12-10），卡上 Claude 提的两点设计（`delegate` 的 `attach`、`access` 参数；key 先读环境变量，再读钥匙串）也一并同意。派给 Codex 时说：「读 `docs/tasks/m7-0-orchestrator-probe.md`，按卡开始。」开始前，用户要把 DeepSeek 的 API key 存进钥匙串，并充值少量余额（见卡上的「准备」）。M7-0 只写 `docs/probes/m7/` 和它自己的卡，可以和其他卡同时进行。
- **M7-0 已完成**（2026-12-10）：已验收并合入 main。DeepSeek 的接口能撑起中控：工具调用、流式输出、前缀缓存和错误处理都实测可用，只用标准库就能实现，实测花费约 0.02 美元。需求写清楚后，三次试演中控都按「Claude 出方案 → Codex 实现 → Claude 验收合并」的顺序分派。提交和合并：可写的 Claude 加上 git 规则能做，Codex 在沙箱里仍然不能提交。接下来 Claude 根据实测定稿 `docs/client.md` 第 7、8 节（含卡上「待确认」第 8、9 条），再拆 M7 的实现卡。
- **M7 实现卡**（2026-12-10，用户已定稿）：Claude 按 M7-0 的实测写了 `docs/client.md` v0.8（第 7.1、8 节，以及第 5、6.3、9、10 节的对应部分），并拆成四张卡：M7a provider 与 DeepSeek 适配器、M7b 中控分派的运行、M7c 中控循环与接口、M7d 桌面端的中控。M7a、M7b、M7d 的负责文件不重叠，可以同时派给三个 Codex 会话；M7c 等 M7a、M7b 合入 main 后再派。各卡「待确认」里 Claude 新提的设计，用户定稿时一并同意。派活时说：「读 `docs/tasks/<文件名>`，按卡开始。」
- **M7a 已完成**（2026-12-10）：已验收并合入 main。sebland 能只用标准库调用 DeepSeek：流式解析、用量和金额、超时与重试、错误分类、从环境变量或钥匙串读 key，另有给 M7c 用的假 DeepSeek 服务。真实冒烟一次调用花费约 0.00002 美元。
- **M7d 已完成**（2026-12-10）：已验收并合入 main。桌面端接上了中控：消息发给谁的提示、中控的回复和分派、确认卡片和提问卡片、停止、运行的提交、中控的花费和 `confirm_write`，目前接的是假服务。M7a 先合入后本分支不能快进，用户同意这次由 Claude 直接合并（只改 `desktop/`，与 main 新增的改动不重叠）。最后一条人工核对等 M7c 合入后由用户用真实服务做。
- **M7b 已完成**（2026-12-10）：已验收并合入 main。中控分派的运行准备好了：按指定的权限和工作目录起运行，输入换成指令加附件，不前移 agent 的游标；可写运行记下 `Run.git`；agent 多了 `confirm_write`。M7a、M7d 先合入后，按规则由 Codex 把 main 合进分支并重跑测试（265 个全部通过），再快进合并。**现在可以派 M7c**：「读 `docs/tasks/m7c-orchestrator.md`，按卡开始。」
- **M7c 已完成，M7 完成**（2026-12-10）：已验收并合入 main。中控能用了：没选 agent 或选了两个及以上时交给中控，它按需在后台起进程，调用 DeepSeek，按顺序分派 agent，出确认卡片和提问卡片，等运行结束后汇总；可以停止，有花费上限。真实试跑走通了「Claude 出方案 → Codex 实现 → Claude 验收并提交」和 worktree 会话的合并，三次共约 0.058 美元。中控默认不启用，要用时在 `~/.sebland/config.toml` 的 `[orchestrator]` 里设 `provider = "deepseek"`（见 `README.md`）。剩下 M7d 卡上的人工核对：用户用真实服务在桌面端走一遍中控的流程。
- **M7e 中控只协调和传递**（2026-12-10，用户已定稿）：用户试用时，中控读了 @claude 一份 1.2 万字的调研报告后，思考把 `max_tokens` 用完，这一轮出错。用户决定中控只负责协调和传递，agent 给中控的只有流程上的说明。Claude 据此写了 `docs/client.md` v0.9 和 M7e 卡，用户已定稿，可以派给 Codex：「读 `docs/tasks/m7e-orchestrator-handoff.md`，按卡开始。」
- **M7e 已完成**（2026-12-10）：已验收并合入 main。中控不再看 agent 回复的正文，只看运行信息和 agent 写的「【交接】」，产物用 `attach` 或文件路径交给下一个 agent。真实试跑里中控思考最多 122 个 token，@codex 通过 `attach` 拿到了 1.1 万字的报告全文。合入后要重启桌面端；之前出错的会话建议新开。
- **M7f 可写分派不再先问**（2026-12-10，用户已定稿）：M7e 的真实试跑里，@claude 写完报告后，中控先用提问卡问了一次能不能让 @codex 写文件，而可写分派本来就会出确认卡片，用户要确认两次。Claude 据此写了 `docs/client.md` v0.10 和 M7f 卡：在中控的系统提示和 `delegate` 的说明里写明不用先问。用户已定稿，可以派给 Codex：「读 `docs/tasks/m7f-write-without-asking.md`，按卡开始。」
- **M7f 已完成**（2026-12-11）：已验收并合入 main。中控以可写方式分派时不再先问，由确认卡片把关；真实试跑 3 次都只出了确认卡片。中控每轮都会新起一个进程，合入后下一轮就用上新提示，不用重启桌面端。
- 第 13 节说从 M2 起可以用 sebland 自己来跑 sebLand 的开发任务。是否这样做由用户决定，不影响卡的内容。

注意：这里的 worktree 是开发 sebLand 本身用的；sebland 运行时为目标任务建立的 `sebland/<ID>` 分支和 `$SEBLAND_HOME/worktrees/<ID>`（架构第 5、7 节）是另一回事。
