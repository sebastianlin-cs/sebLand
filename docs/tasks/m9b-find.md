# M9B · 会话内查找

- **状态**：已完成
- **负责 agent**：Codex（会话查找）
- **分支 / worktree**：`codex/m9b-find` · `/Users/xinjielin/.codex/worktrees/m9b-find/sebLand`
- **依据**：用户 2026-12-18 授权主会话按 dev-team 迭代，参考 docs/client.md §10
- **前置**：M8 已合入，基线 `c8b793c`，干净

## 派活

### 目标

查找当前会话已有内容，键盘上一个、下一个，精准高亮和滚动定位，关闭不破坏原文、复制和 Markdown。

### 负责文件

desktop/src/TranscriptFind.tsx、对应独立 CSS、新查找模块与测试。 包含本卡。

### 不要动

不改服务协议、运行权限、用户会话和依赖。不推送，不调用真实模型。

### 验收

- [x] 覆盖中文、特殊字符、多处匹配及流式更新。记录键盘、定位和清理的集成约定。
- [x] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接

- **分支与提交**　`codex/m9b-find`，`/Users/xinjielin/.codex/worktrees/m9b-find/sebLand`，从含卡片的 `d822a38` 开始，功能提交 `5976ef6`。
- **改动**　新增 `TranscriptFind`、独立样式、匹配与测试模块。查找当前会话已渲染的正文、请求、工具输出、文件和部分任务信息，不读其他会话，也不保存查找词。匹配可跨行内格式，忽略大小写，不跨段落。定位到工具内容会展开相应折叠项。CSS 高亮不改原 DOM 或选区。
- **集成约定**　在 `.workbench-actions` 内加入 `<TranscriptFind viewport={scroll} revision={feed.events} />`。在 `.conversation` 下有 `.transcript-find` 时暂停自动跟随到底部。按 ⌘ F 或 Ctrl F 聚焦输入，Enter / Shift Enter 循环切换。Esc 关闭并还原焦点，关闭或切换会话后释放高亮、监听和查询。展开过的工具项仍保持打开。
- **验证 1**　在 `desktop/` 运行 `npm test -- tests/transcriptFind.test.ts`，5/5 通过。覆盖入口初始状态、中文跨节点和段落边界、代码符号、大小写与 emoji 偏移、流式增删和循环定位。
- **验证 2**　在 `desktop/` 运行 `npm ci --prefer-offline --no-audit --no-fund` 成功，沿用现有弃用和安装脚本提示。`npm run typecheck`、`npm test`（7 个文件，59/59）、`npm run build` 均通过。在根目录运行 `git diff --check`、`git diff --cached --check`、`git diff --check d822a38` 均通过。
- **剩余与下一步**　按分工本分支未接入 App，构建只验证原入口。由主会话集成后实测键盘、定位、折叠工具和切换会话的清理，复验最终构建。未操作桌面 UI、未合并或推送。

2026-12-18 主会话验收通过，已集成到 `desktop-v0.3.0`，合入本地 main。合并后的复审修正、回归和实机证据见 [M9 交接](m9-workspace.md#交接)。
