# M9A · 本机工作区偏好

- **状态**：进行中
- **负责 agent**：Codex（持久化）
- **分支 / worktree**：`codex/m9a-prefs` · `/Users/xinjielin/.codex/worktrees/m9a-prefs/sebLand`
- **依据**：用户 2026-12-18 授权主会话按 dev-team 迭代，参考 docs/client.md §10
- **前置**：M8 已合入，基线 `c8b793c`，干净

## 派活

### 目标

提供偏好读取和保存模块。Electron 端跨随机端口持久化，按后端数据目录、假服务隔离。浏览器开发模式退回同源存储。固定字段，仅存 ID，校验来源和内容，原子写入。

### 负责文件

desktop/electron/、desktop/src/lib/api.ts、desktop/src/lib/preferences.ts、必要的新偏好模块与测试。 包含本卡。

### 不要动

不改服务协议、运行权限、用户会话和依赖。不推送，不调用真实模型。

### 验收

- [ ] 覆盖非法数据、重启、顺序与存储隔离，记录 I/O 错误行为。
- [ ] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接
