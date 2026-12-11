# M7d 桌面端的中控

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7d-desktop-orchestrator` · `/Users/xinjielin/.codex/worktrees/m7d-desktop-orchestrator/sebLand`
- **依据**：`docs/client.md` v0.8 第 6.1、8.4、8.5、9.3–9.5、10 节，以它为准
- **前置**：本卡和 `docs/client.md` v0.8 已由用户定稿并合入 main（已满足）。只按第 9 节的契约和假服务开发，可以和 M7a、M7b 同时进行；接真实服务要等 M7c

## 派活

### 目标

桌面端接上中控：消息发给谁的提示、中控的回复和分派、确认卡片和提问卡片、停止、`Run.git` 的提交、中控的花费，以及 agent 的 `confirm_write`。先用假服务做完；M7c 合入后，接真实服务就能用。

### 要做的事

1. **类型**（`desktop/src/lib/contracts.ts`）：按第 9.3、9.4 节加 `Orchestrator`、`Request`、`Git`，以及 `Thread.orchestrator`、`Run.origin`、`Run.git`、`Agent.confirm_write`、新的事件类型、`GET /api/orchestrator` 和两个新接口的类型；发消息的返回加 `orchestrator`。
2. **接口客户端**：`getOrchestrator()`、`resolveRequest(tid, id, body)`、`stopOrchestrator(tid)`。
3. **消息发给谁**：抽一个纯函数，按中控是否启用和选中的 agent 数，算出这条消息发给谁、输入框上方显示什么（第 6.1、10 节）。启用了但没有 key（`ready` 为 false）时，显示 `problem`。没启用时与现在相同。
4. **时间线**（`desktop/src/lib/timeline.ts` 和对应组件）：
   - `message.orchestrator` 显示为中控的气泡；
   - `orchestrator.delegate` 显示为「中控 → @codex（可写）」，加上指令和附件，链接到对应的运行；
   - `orchestrator.request` 显示卡片；`orchestrator.resolve` 之后，卡片显示结果：已执行并链接到运行、已取消和原因、已回答；
   - `orchestrator.status` 决定是否显示「中控思考中」和出错的提示；
   - `orchestrator.usage` 不单独显示。
5. **卡片**：确认卡片有「执行」「修改」（展开可编辑的指令）「取消」（可以填原因）；提问卡片有选项按钮和输入框。接口返回 409 时，在卡片上显示原因。
6. **停止**：中控 thinking 时显示停止按钮。
7. **运行卡片**：标出中控分派的运行；`Run.git` 有提交时，列出分支、短 sha 和标题。
8. **右侧费用**：中控的 `cost_usd` 单独一行，注明「按峰时价估算」；agent 的用量合计不变。
9. **agent 设置**：`confirm_write` 复选框「以可写方式分派时要我确认」。
10. **假服务**（`desktop/mock/`）：
    - `GET /api/orchestrator`，可以用环境变量切换启用、没有 key 等情况；
    - 交给中控的消息，按一段固定的脚本产生事件：思考 → 回复 → 只读分派和运行 → 确认卡片 → 执行后的运行 → 汇总；
    - 处理卡片、停止中控两个接口；
    - 在 `desktop/README.md` 里写怎么切到这些场景。

### 负责文件

- `desktop/src/**`、`desktop/mock/**`、`desktop/tests/**`、`desktop/README.md`、本卡

### 不要动

- `desktop/` 以外的文件（本卡除外）；`desktop/package.json` 不加新的依赖，需要时写进「待确认」
- 接口契约以 `docs/client.md` v0.8 第 9 节为准；发现对不上时写进「待确认」，不要自己改契约

### 验收

- [x] 在 `desktop/` 下，`npm ci`、`npm run typecheck`、`npm test`、`npm run build` 都成功；测试结束后没有遗留的假服务进程
- [x] 单元测试：
  - 「发给谁」的函数覆盖：没启用时选 0、1、2 个；启用后选 0、1、2 个；启用了但没有 key；
  - 时间线正确放置 `message.orchestrator`、`orchestrator.status`、`orchestrator.delegate`、`orchestrator.request`、`orchestrator.resolve`；确认卡片在 `resolve` 前后的状态正确；`delegate` 和 `resolve` 链接到运行；
  - 运行的 `git` 显示短 sha
- [x] 假服务的接口测试：交给中控的消息返回 `"orchestrator": true`，并按脚本产生事件；卡片的「执行」「修改」「取消」「回答」和停止中控各一个用例；处理过的卡片再处理返回 409
- [x] 在 `npm run dev`（假服务）里走一遍：
  - 不选 agent 发消息，依次看到「交给中控」、思考中、中控的回复、只读分派和它的运行、确认卡片；
  - 点「修改」改了指令再执行，运行用的是改过的指令；再走一遍，点「取消」；
  - 中途点停止；
  - 运行卡片上有提交；右侧有中控的花费。

  交接里逐项写看到的结果，可以附截图的路径
- [x] 中控没启用时，界面与 M6b 相同，已有的测试照常通过
- [x] `npm audit --omit=dev` 为 0；`git diff --stat main...HEAD` 只涉及 `desktop/` 和本卡
- [ ] 人工核对（用户）：M7c 合入后，用真实服务走一遍上面的流程

## 待确认

1. **中控的文字首版不流式显示**（Claude 提出，同 M7a 卡「待确认」第 2 条）：中控思考期间只显示「中控思考中」，一次调用结束后显示完整的回复。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，前 6 条都有结果、都满足，已勾选；第 7 条要等 M7c 合入后由用户用真实服务核对，先不勾。M7a 先合入了 main，本分支不能快进。main 新增的改动都不在 `desktop/`，合并不冲突，用户同意这次由 Claude 直接合并，不再交回 Codex 重跑（2026-12-10）；合并后的 `desktop/` 与本分支逐字节相同。改动范围由 Claude 复核，只涉及 `desktop/` 和本卡；其余以交接为准。另：完整的 `npm audit` 报了开发依赖里的 11 个中危、1 个高危，不在本卡的要求内。

## 交接

- **分支与提交**：`codex/m7d-desktop-orchestrator`，worktree 为 `/Users/xinjielin/.codex/worktrees/m7d-desktop-orchestrator/sebLand`。代码与本交接在同一提交 `feat(desktop): integrate the orchestrator`。
- **改动**：桌面接入 v0.8 的消息路由、中控时间线、分派附件与运行链接、确认和提问卡片、思考与停止、提交信息、单列费用和 agent 写入确认设置。假服务增加启用、缺 key 和提问场景。模拟提交由可写的 Claude 示例 agent `@committer` 产生。关闭中控时保留 M6b 的输入和设置界面。

### 安装、类型检查、测试与构建

- 在 `desktop/` 用 Node `v24.21.0`、npm `11.19.0` 先后执行 `npm ci`、`npm run typecheck`、`npm test`、`npm run build`，均成功。Vitest 4 个测试文件、41 个用例全过。安装时 npm 全量审计报告 11 个 moderate 和 1 个 high，生产依赖的审计结果见下。
- `pgrep -fl 'sebland-mock|mock/server.ts|Electron.app/Contents/MacOS/Electron|node dev.mjs'` 在退出测试和开发窗口后无匹配。

### 单元测试

- `npm test` 中的 `tests/orchestrator.test.ts` 覆盖中控关闭及启用时各选 0、1、2 个 agent，另覆盖缺 key、重复选择和没有默认收件人的情况。
- 中控回复、思考状态、分派、请求和处理结果都由事件驱动。测试核对气泡、分派、请求的顺序，确认卡片处理后仍在原位，分派和执行结果都链接到运行，取消和回答文本正确，用量没有单独的时间线条目。
- 渲染测试核对运行卡片的中控分派标记、分支、标题、七位 SHA 和完整 SHA 的提示。

### 假服务接口

- `npm test` 中的 `tests/orchestrator-http.test.ts` 通过真实 HTTP 验证零选和多选返回 `orchestrator: true`、单选直发，历史中按顺序产生思考、回复、只读分派和确认卡片。
- 覆盖执行、修改指令后执行、取消并附原因、回答和停止。已处理的卡片重试得到 409，权限下降的 409 保留卡片并允许取消。停止保留已分派的运行，下一条发给中控的消息可以恢复中控。另覆盖关闭 agent 写入确认后直接分派和缺 key 时的路由。

### Electron 实测

用 `SEBLAND_MOCK_ORCHESTRATOR=on SEBLAND_MOCK_ORCHESTRATOR_MS=1500 npm run dev` 启动假服务和 Electron，使用独立用户数据目录，通过 DevTools 协议操作实际窗口。

1. 未选 agent 的输入框显示「交给中控」。发送后依次看到「中控思考中」、中控回复、`@claude` 只读分派和该运行、可写分派确认卡片。核对了分派到运行及附件的链接目标。[确认卡片截图](/private/tmp/sebland-m7d-ui.WqTZRh/01-waiting-confirmation.png)
2. 点「修改」，将指令换成「按 M7d 验收的新指令更新入口并提交」，再执行。确认卡片显示已执行并链接到运行。运行回复显示实际收到的新指令。
3. 再发送一轮，将示例 agent 临时降为只读。点「执行」后卡片显示 409 的权限原因。恢复示例 agent 配置后点「取消」，输入「暂缓这次改动」。卡片显示已取消及该原因。[取消截图](/private/tmp/sebland-m7d-ui.WqTZRh/03-cancelled.png)
4. 思考时点「停止中控」。思考提示消失，等待超过一个模拟思考周期后没有出现新回复。
5. 运行卡片有中控分派标记，提交显示 `main`、七位 SHA 和标题「更新示例项目入口」。右侧用量显示中控 `$0.00108` 并注明「按峰时价估算」，agent 用量仍为独立合计。[提交和费用截图](/private/tmp/sebland-m7d-ui.WqTZRh/02-run-commit-and-cost.png)
6. 在 Agent 管理取消「以可写方式分派时要我确认」并保存，读取假服务确认字段为 `false`。另以 `question` 模式确认预设选项与自填答案都可以提交，以 `no-key` 模式确认输入框先提示配置方法、发送后时间线显示错误。

### 中控关闭

- `SEBLAND_MOCK_ORCHESTRATOR=off npm run dev` 的 Electron 实测中，未选择收件人时提示输入 @，从列表选择 Codex 后直发，回复后输入框默认沿用 Codex。对话和用量面板均未出现中控条目。已有 M6b 测试随 `npm test` 全部通过。

### 审计与范围

- `npm audit --omit=dev` 返回 `found 0 vulnerabilities`。
- `git diff --check` 通过。提交后运行 `git diff --stat main...HEAD`，变更仅涉及 `desktop/` 和本卡。

### 未完成

- M7c 合入后，由用户使用真实服务重走上述流程。当前实测使用假服务。
