# M7d 桌面端的中控

- **状态**：待开始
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

- [ ] 在 `desktop/` 下，`npm ci`、`npm run typecheck`、`npm test`、`npm run build` 都成功；测试结束后没有遗留的假服务进程
- [ ] 单元测试：
  - 「发给谁」的函数覆盖：没启用时选 0、1、2 个；启用后选 0、1、2 个；启用了但没有 key；
  - 时间线正确放置 `message.orchestrator`、`orchestrator.status`、`orchestrator.delegate`、`orchestrator.request`、`orchestrator.resolve`；确认卡片在 `resolve` 前后的状态正确；`delegate` 和 `resolve` 链接到运行；
  - 运行的 `git` 显示短 sha
- [ ] 假服务的接口测试：交给中控的消息返回 `"orchestrator": true`，并按脚本产生事件；卡片的「执行」「修改」「取消」「回答」和停止中控各一个用例；处理过的卡片再处理返回 409
- [ ] 在 `npm run dev`（假服务）里走一遍：
  - 不选 agent 发消息，依次看到「交给中控」、思考中、中控的回复、只读分派和它的运行、确认卡片；
  - 点「修改」改了指令再执行，运行用的是改过的指令；再走一遍，点「取消」；
  - 中途点停止；
  - 运行卡片上有提交；右侧有中控的花费。

  交接里逐项写看到的结果，可以附截图的路径
- [ ] 中控没启用时，界面与 M6b 相同，已有的测试照常通过
- [ ] `npm audit --omit=dev` 为 0；`git diff --stat main...HEAD` 只涉及 `desktop/` 和本卡
- [ ] 人工核对（用户）：M7c 合入后，用真实服务走一遍上面的流程

## 待确认

1. **中控的文字首版不流式显示**（Claude 提出，同 M7a 卡「待确认」第 2 条）：中控思考期间只显示「中控思考中」，一次调用结束后显示完整的回复。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

## 交接

<!-- 完成时由 agent 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **实测结论**：
- **未完成 / 下一步**：
