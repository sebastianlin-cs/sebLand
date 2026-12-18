# M9C · 项目侧栏

- **状态**：已完成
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

- [x] 菜单键盘可达，状态、草稿与置顶不重复，长列表可展开，空项目能创建会话。记录集成约定。
- [x] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接

- **分支与提交**：`codex/m9c-sidebar`，`/Users/xinjielin/.codex/worktrees/m9c-sidebar/sebLand`，从干净的任务卡基线 `d822a38` 开始，功能提交 `a2fc8ed`。
- **行为**：置顶会话按本机顺序单列并显示项目名。其余会话按真实更新时间排序，先显示最近 6 条和更早的当前会话、运行、待处理、出错或有草稿会话，可以展开其余。项目名恢复上次会话，左侧箭头独立控制折叠，右侧加号在空项目和折叠项目中仍可用。项目菜单提供设置、排序和关闭，会话菜单提供置顶、重命名和归档。支持右键、Shift+F10、菜单按钮、方向键、Home、End 和 Esc。
- **集成**：在 `App.tsx` 用 `ProjectList` 替换整个 `nav.project-list`，组件自带样式。保留全局 `.project-list`、`.dot` 系列和 `.draft-mark`。父组件传入已排序的打开项目及未归档会话，接管持久化、关闭和归档保护。`pick(project, null)` 恢复最近会话，`toggle` 只切换折叠，`move` 第二参数为 -1 或 1。
- **验证**：
  1. 在 `desktop/` 运行 `npm test -- tests/projectList.test.ts`，5 项通过。覆盖置顶、项目顺序与失效 ID、跨时区排序、长列表例外、折叠后的待办和草稿、空项目入口及可聚焦菜单按钮的静态结构。静态渲染直接读取草稿存储，没有模拟键盘事件。
  2. 在 `desktop/` 运行 `npm ci --prefer-offline --no-audit --no-fund`（现有依赖弃用与脚本提示）。首次 `npm run typecheck` 报查询元素的类型缺少 focus 方法，补上按钮类型后复跑通过。`npm test` 7 个文件 59 项通过。`npm run build` 通过。在仓库执行 `git diff --check` 和按文件暂存后的 `git diff --cached --check`，均通过。
- **待集成验证**：本卡未接入共享入口，构建只覆盖已有入口。请主会话在集成版实测菜单定位、键盘焦点、滚动和会话操作。未访问用户会话，未合并、未推送。

2026-12-18 主会话验收通过，已集成到 `desktop-v0.3.0`，合入本地 main。合并后的复审修正、回归和实机证据见 [M9 交接](m9-workspace.md#交接)。
