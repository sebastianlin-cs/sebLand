# M9C · 项目侧栏

- **状态**：进行中
- **负责 agent**：Codex（侧栏）
- **分支 / worktree**：`codex/m9c-sidebar` · `/Users/xinjielin/.codex/worktrees/m9c-sidebar/sebLand`
- **依据**：用户 2026-12-18 授权主会话按 dev-team 迭代，参考 docs/client.md §10
- **前置**：M8 已合入，基线 `c8b793c`，干净

## 派活

### 目标

可折叠项目、恢复上次会话，跨项目置顶、最近会话和独立 worktree 标识，项目排序、会话改名和归档菜单，适合大量会话。

### 负责文件

desktop/src/ProjectList.tsx、对应独立 CSS、新侧栏模块与测试。 包含本卡。

### 不要动

不改服务协议、运行权限、用户会话和依赖。不推送，不调用真实模型。

### 验收

- [ ] 菜单键盘可达，状态、草稿与置顶不重复，长列表可展开，空项目能创建会话。记录集成约定。
- [ ] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接
