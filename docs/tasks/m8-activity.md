# M8 · 跨项目工作台

- **状态**：进行中
- **负责 agent**：Codex（集成、验收自查）
- **分支 / worktree**：`codex/m8-activity` · `/Users/xinjielin/.codex/worktrees/m8-activity/sebLand`
- **依据**：用户 2026-12-18 授权调研 Orca、自由迭代、做好版本管理、完成后更新 Obsidian。沿用 `docs/client.md` §7、8.4、9、10。
- **前置**：M7f（`9ca5711`，主目录干净），合入 [M8a](m8a-drafts.md) 后整体验证。

## 派活

### 目标

从任意会话看清哪些事在等自己、哪些还在运行。能搜索并回到具体卡片，能处理终端发起的任务，也能在创建会话时选独立 worktree。

### 负责文件

- `desktop/src/` 的 App、Dialogs、OrchestratorCards、useThreadFeed、样式、工作台组件与列表和刷新逻辑，相关 `desktop/tests/`。草稿由 M8a 单独负责。
- `desktop/README.md`、本卡和任务索引。完成后按用户要求在 Obsidian 项目笔记中记录调研、试跑与版本位置。

### 不要动

不改 Python、接口契约、默认权限、依赖和自动提交策略。不读真实会话、不调用付费模型、不推送。沿用 Claude 验收合入 main 的约定。

### 验收

- [ ] 跨项目按优先级列出确认、提问、待处理流水线和运行。仅用已有摘要和全局推送，任务等候不重复计数，异常和过期响应可恢复。
- [ ] 键盘打开、搜索、跳转到指定卡片，原地处理流水线，返回后能继续写草稿。确认时看得出写入目标，创建会话能选择隔离且保留原默认值。
- [ ] 在 desktop 执行 `npm run typecheck`、`npm test`、`npm run build`、`npm run package`，在仓库根目录执行 `uv run pytest`、`git diff --check`。用假数据做界面试跑、以隔离目录核对真实服务，独立只读复审。
- [ ] 保留版本、使用说明、调研来源和实际试跑记录。

## 待确认

无接口改动。按项目惯例交给 Claude 做最终验收与主分支合并。

## 交接

- 方案选取 Orca 的 [Agents feed](https://orca.dev/docs/activity) 与 [Jump Palette](https://orca.dev/docs/model/quick-open) 中的跨项目定位。sebLand 的待处理数按未解决的卡片和任务计算，打开列表不清除。
- 只读契约核对已完成。M8a 独立实现草稿，M8 接入工作台并统一验收。
