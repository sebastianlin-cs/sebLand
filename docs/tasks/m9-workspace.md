# M9 · 项目与会话管理

- **状态**：进行中
- **负责 agent**：Codex（主会话）
- **分支 / worktree**：`codex/m9-workspace` · `/Users/xinjielin/.codex/worktrees/m9-workspace/sebLand`
- **依据**：用户 2026-12-18 授权主会话按 dev-team 迭代，参考 docs/client.md §10
- **前置**：M8 已合入，基线 `c8b793c`，干净

## 派活

### 目标

组织项目与会话，恢复最近位置，管理已关闭项目和已归档会话。主会话负责集成 M9a/b/c、验收与本地合并。沿用已有服务协议，不向偏好写入会话正文或草稿。

### 负责文件

desktop 的 App.tsx、useActivity.ts、Dialogs.tsx、styles.css、工作区管理组件、逻辑及测试、版本号、README。集成后可修正子任务并更新各卡状态、索引和项目说明，包含本卡及任务卡模板中已失效的验收说明。

### 不要动

不改服务协议、运行权限、用户会话和依赖。不推送，不调用真实模型。

### 验收

- [ ] 重启恢复，置顶、排序、改名、归档、关闭、搜索及恢复。保留待处理项目和草稿，拒绝误删。
- [ ] 独立复审、隔离服务试跑、桌面打包及启动、根目录 uv run pytest，更新 Obsidian、合并与版本标记。
- [ ] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接
