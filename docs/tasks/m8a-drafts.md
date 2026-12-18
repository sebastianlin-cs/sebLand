# M8a · 切换会话保留草稿

- **状态**：进行中
- **负责 agent**：Codex（草稿）
- **分支 / worktree**：`codex/m8a-drafts` · `/Users/xinjielin/.codex/worktrees/m8a-drafts/sebLand`
- **依据**：用户 2026-12-18 自由迭代授权，`docs/client.md` §6.1、9.3、10
- **前置**：M7f（`9ca5711`，基线干净）。由 M8 集成。

## 派活

### 目标

并行工作时，切换会话能保留输入框内的文字、选中的 @ 和显式收件人。只留在窗口内存里。

### 负责文件

`desktop/src/Composer.tsx`、`desktop/src/lib/drafts.ts`、`desktop/tests/drafts.test.ts`、本卡。

### 不要动

不改组件外部 API、现有路由规则、服务端、依赖、存储或其他文件。

### 验收

- [ ] 切换时草稿分开保留，普通 @ 文本与选中的 @ 仍有区别。发送中切换不会重复发送，返回后成功清空、失败保留。
- [ ] 在 desktop 运行 `npm run typecheck`、`npm test` 和 `npm run build`，检查 `git diff --check`。

## 待确认

无。

## 交接
