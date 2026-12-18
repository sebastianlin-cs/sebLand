# M9B · 会话内查找

- **状态**：进行中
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

- [ ] 覆盖中文、特殊字符、多处匹配及流式更新。记录键盘、定位和清理的集成约定。
- [ ] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接
