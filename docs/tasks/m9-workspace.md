# M9 · 项目与会话管理

- **状态**：已完成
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

- [x] 重启恢复，置顶、排序、改名、归档、关闭、搜索及恢复。保留待处理项目和草稿，拒绝误删。
- [x] 独立复审、隔离服务试跑、桌面打包及启动、根目录 uv run pytest，更新 Obsidian、合并与版本标记。
- [x] desktop 中 `npm run typecheck`、`npm test`、`npm run build`，仓库 `git diff --check`。

## 待确认

无。

## 交接

### 分支与版本

- 2026-12-18 主会话负责 PM、架构、集成和本地合并。M8 在 `df433ae` 快进合入。协作分工更新于 `c8b793c`，从任务卡提交 `d822a38` 分出四个 worktree。
- [M9a 本机偏好](m9a-prefs.md) `c2a3816`、[M9b 会话内查找](m9b-find.md) `5976ef6`、[M9c 项目侧栏](m9c-sidebar.md) `a2fc8ed` 由三个 Codex 子代理并行完成。主会话集成 `e732d10`，修复 `27c052b`，说明 `319979b`。
- 集成分支 `codex/m9-workspace` 已快进合入 `/Users/xinjielin/Developer/sebLand` 的本地 main。`git rev-parse --short 'desktop-v0.3.0^{}'` 返回 `319979b`，标签之后仅补交接记录。没有推送。

### 逐项验收

1. **工作区流程。** 用本 worktree 下的临时目录 `QA="$PWD/.local/codex/m9"`，在 `uv sync` 后执行 `.venv/bin/python "$QA/seed.py"`，用项目的 LocalService 和 append 在隔离目录建立 3 个临时 Git 项目、13 条会话和模拟消息。用 `SEBLAND_HOME="$QA/state" SEBLAND_DESKTOP_BACKEND="$QA/serve-fixture" ./desktop/release/mac-arm64/sebLand.app/Contents/MacOS/sebLand --user-data-dir="$QA/profile"` 拉起真实本地服务，包装脚本仅固定临时目录并运行本 worktree 的 CLI。未使用用户数据或真实模型。
   - 实机右键置顶、⌘ K 搜「灯塔 导出」从两条同名会话中选中正确项目。⌘ [ / ] 后退和前进，⌘ F 查「原始数据」高亮，Shift Enter 从第 1 处回到第 4 处。首次试跑发现重命名焦点落在关闭按钮，已修正。
   - 重新打包启动，端口从 55490 换为 58266，置顶和上次的项目、会话正确恢复。⌘ N、⌘ ⌥ R 可直接输入标题。项目菜单用方向键上移，关闭后会话库只剩 13 条可见会话，重开后顺序和原会话恢复。归档「迭代计划」后返回另一处未发送的草稿，恢复后原消息仍在。输入可见草稿再确认归档，界面明确拦截并保留原文。两次桌面工具超时后重新连接核对了界面。放大至窄屏布局后项目抽屉和 ⌘ K 均可用。测试实例已退出。
2. **独立复审、后端和交付。** 没有参与实现的第四个子代理只读复审 `d822a38..e732d10`。主会话补测试，先在 `desktop` 运行 `npm test -- tests/{workspace,preferences,transcriptFind}.test.ts` 复现空项目后退、加载失败后恢复、超长查找、软链上级目录隔离 4 项失败，再修正。增加历史去重测试后同命令 34/34 通过。另修正新项目顺序，隐藏前重读状态，读失败不执行。保留后台任务和待处理卡的行为由工作区测试覆盖。
   - 根目录 `uv run pytest -q` 296/296 通过。桌面 `SEBLAND_TEST_BACKEND="$PWD/../.venv/bin/sebland" npm test -- tests/http.test.ts` 真实后端 3 项通过，4 项依赖假服务按设计跳过，假服务全量已覆盖。
   - 集成目录与 main 的 `desktop` 都执行了 `npm run package`。各自 `diff -rq dist release/mac-arm64/sebLand.app/Contents/Resources/ui` 无差异，两处 `dist`、`dist-electron` 以 `diff -rq` 对比相同。`plutil -extract CFBundleShortVersionString raw release/mac-arm64/sebLand.app/Contents/Info.plist` 为 `0.3.0`。主目录产物 `desktop/release/mac-arm64/sebLand.app`，Apple Silicon 本机版，默认 Electron 图标，未签名、公证。
   - Obsidian 的 `Project/sebLand` 新增「sebLand M9 项目与会话管理」，更新目录内 6 篇关联笔记，保留历史与用户人工待办。`obsidian vault="Seb's" backlinks path="Project/sebLand/sebLand M9 项目与会话管理.md" counts` 读到 6 个来源、7 处链接，阅读视图核对新说明、功能清单及试跑记录表分别为 2、5、5 列，所检查视图未发现未解析链接。
3. **桌面回归与差异。** 在集成 worktree 的 `desktop` 执行 `npm ci --prefer-offline --no-audit --no-fund`（已有依赖弃用及安装脚本提示）。首次类型检查时另两项组件尚未合入，另有弹窗类型收窄问题，集成时已修正。最终 `npm run typecheck`、`npm test`（10 个文件，93/93）、`npm run build` 全通过。main 再跑类型检查、93 项测试及打包通过。对改动的界面组件和 CSS 运行 `impeccable detect --json` 结果为空。`git diff --check`、`git diff --cached --check`、`git diff --check main..codex/m9-workspace` 和合入后 `git diff --check origin/main HEAD` 通过。主分支及三个子任务分支的祖先关系均核验通过。

### 使用边界

见 [桌面说明](../../desktop/README.md#项目与会话管理)。桌面偏好限本机，草稿、前进后退和阅读位置限本窗口。跨项目按会话摘要搜索，正文查找限当前已加载会话。关闭项目和归档只改变显示，不回收磁盘空间。可用 M8 标签或原候选版做对照，旧版本不会应用 M9 的隐藏状态。未做真实模型试跑或远程发布。
