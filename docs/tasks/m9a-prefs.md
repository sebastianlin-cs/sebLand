# M9A · 本机工作区偏好

- **状态**：已完成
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

- [x] 覆盖非法数据、重启、顺序与存储隔离，记录 I/O 错误行为。
- [x] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接

- **分支与提交**　`codex/m9a-prefs`，`/Users/xinjielin/.codex/worktrees/m9a-prefs/sebLand`。从派卡提交 `d822a38` 开始，代码与测试见 `c2a3816`。
- **改动**　`desktop/src/lib/preferences.ts` 导出 `WorkspacePrefs`、`emptyPrefs()`、`loadWorkspacePrefs()` 和 `saveWorkspacePrefs(value)`。Electron 通过已有窗口、主框架和来源检查，使用主进程固定的 `userData/workspace-v1-<来源>-<目录摘要>.json`。数据目录取实际启动环境中的 `SEBLAND_HOME`，默认 `~/.sebland`。对已解析的绝对路径取摘要，区分开发、打包与仓库假服务。浏览器开发模式用同源 localStorage。
- **验证 1**　在 desktop 执行 `npm test -- tests/preferences.test.ts`，17/17 通过。用临时目录重建存储实例，端口变化和换用同一目录的符号链接仍能读取。切换数据目录或后端模式互不影响。校验拒绝额外字段和非 8 位小写十六进制编号。连续 16 次保存后等待队列结束，重新打开读到最后一次选择。文件权限 0600，替换失败后无临时文件且可再次保存。损坏文件读取失败，保留原文。
- **验证 2**　在 desktop 执行 `npm ci --prefer-offline --no-audit --no-fund`（已有依赖弃用及安装脚本提示）、`npm run typecheck`、`npm test`（7 个文件，71/71）、`npm run build` 均通过。根目录 `git diff --check`、`git diff --cached --check` 和 `git diff --check d822a38` 均通过。
- **异常处理与集成**　没有文件时读取默认值。损坏、禁用存储、权限异常会拒绝对应 Promise，报错不含底层路径。读取失败时建议本窗口仅在内存保留变化，避免覆盖故障文件。某次写入失败后仍可再次保存。每个列表和映射最多 2 万项，磁盘文件上限 2 MiB。只保存项目和会话 ID。
- **待集成验证**　此卡未运行桌面 UI。由主会话在 M9 验证打包 app 正常退出、重启及视图恢复。自定义后端脚本如在内部改写 `SEBLAND_HOME`，应在启动应用时传入相同目录。未合并，未推送。

2026-12-18 主会话验收通过，已集成到 `desktop-v0.3.0`，合入本地 main。合并后的复审修正、回归和实机证据见 [M9 交接](m9-workspace.md#交接)。
