# M8 · 跨项目工作台

- **状态**：已完成
- **负责 agent**：Codex（集成、验收自查）
- **分支 / worktree**：`codex/m8-activity` · `/Users/xinjielin/.codex/worktrees/m8-activity/sebLand`
- **依据**：用户 2026-12-18 授权调研 Orca、自由迭代、做好版本管理、完成后更新 Obsidian。沿用 `docs/client.md` §7、8.4、9、10。
- **前置**：M7f（`9ca5711`，主目录干净），合入 [M8a](m8a-drafts.md) 后整体验证。

## 派活

### 目标

从任意会话看清哪些事在等自己、哪些还在运行。能搜索并回到具体卡片，能处理终端发起的任务，也能在创建会话时选独立 worktree。

### 负责文件

- `desktop/src/` 的 App、Dialogs、OrchestratorCards、useThreadFeed、样式、工作台组件与列表和刷新逻辑，相关 `desktop/tests/`。草稿由 M8a 单独负责。
- 桌面候选版号（`desktop/package.json`、`desktop/package-lock.json`），`desktop/README.md`、本卡和任务索引。完成后按用户要求在 Obsidian 项目笔记中记录调研、试跑与版本位置。

### 不要动

不改 Python、接口契约、默认权限、依赖和自动提交策略。不读真实会话、不调用付费模型、不推送。

### 验收

- [x] 跨项目按优先级列出确认、提问、待处理流水线和运行。仅用已有摘要和全局推送，任务等候不重复计数，异常和过期响应可恢复。
- [x] 键盘打开、搜索、跳转到指定卡片，原地处理流水线，返回后能继续写草稿。确认时看得出写入目标，创建会话能选择隔离且保留原默认值。
- [x] 在 desktop 执行 `npm run typecheck`、`npm test`、`npm run build`、`npm run package`，在仓库根目录执行 `uv run pytest`、`git diff --check`。用假数据做界面试跑、以隔离目录核对真实服务，独立只读复审。
- [x] 保留版本、使用说明、调研来源和实际试跑记录。

## 待确认

无接口改动。

## 交接

- 方案选取 Orca 的 [Agents feed](https://orca.dev/docs/activity) 与 [Jump Palette](https://orca.dev/docs/model/quick-open) 中的跨项目定位。sebLand 的待处理数按未解决的卡片、异常和任务计算，打开列表不清除。
- 只读契约核对已完成。M8a 已快进集成（`3dc5cd3`、`4170b36`）。独立只读复审核对了草稿路由、过期响应和多层弹窗，补验见下。

### 版本与范围

- 2026-12-18。本地 `codex/m8-activity`，worktree 为 `/Users/xinjielin/.codex/worktrees/m8-activity/sebLand`。基线 `main@9ca5711`，任务卡 `2c5c28d`。M8a 的工作目录和检查见 [草稿交接](m8a-drafts.md)。
- 桌面代码、测试、使用说明和版号提交为 `7915924`。本地标签 `desktop-v0.2.0-rc.1` 指向该提交。后续提交只收尾交接。未改 Python、HTTP 契约、依赖版本或个人配置。
- 工作台优先展示需要处理的事项。选中确认或提问时只做定位，仍在原卡片操作。流水线按项目读摘要、选中后才加载详情，包含 CLI 单独创建的任务。后台不为每个会话打开事件流。新会话可选独立 worktree，默认不变。

### 验收自查

1. **聚合与刷新。** 在 `desktop/` 运行 `npm test -- tests/activity.test.ts`，6/6 通过。覆盖跨项目同号卡片、运行中仍有待办、任务去重与中断、已关闭任务、时区排序、组合搜索、工作目录和旧请求晚到。列表与单条刷新在发起时排序，不依赖 `updated_at` 必须变化。用假服务模拟列表 503 后重试，旧列表保留、明确提示未同步、刷新成功后提示消失。模拟断线重连后角标和未处理卡片正确。
2. **交互与兼容。** 在 `desktop/` 用 `SEBLAND_MOCK_ORCHESTRATOR=on npm run dev -- --browser` 和 `SEBLAND_MOCK_ORCHESTRATOR=question SEBLAND_MOCK_TASK_MS=3200 npm run dev -- --browser` 分别试跑。用独立 Chromium 测试窗口（1320×850、620×550）运行本机临时脚本 `node harness.mjs seed`、`node harness.mjs interact`、`node harness.mjs question` 和 `node harness.mjs delay`（目录 `.local/codex/m8/`，`SEB_URL` 指向本轮 Vite 端口，脚本未提交）。
   - 两个会话各有 `c1`。通过 ⌘ J、方向键、搜索、Enter 跳转到对应会话并聚焦具体卡片，重复跳转也有效。只取消其中一张，另一张保留。提问可选答案。独立会话和默认会话创建正确，写入卡能读到实际路径。切回后消息内容及所选 @ 保留，连续按住 Enter 未误发。
   - 流水线依次完成两次回答、批准设计、验收和接受，退出列表。另测中断后继续。首次发现 Esc 同时关掉两层，修复后一次只关一层，保留搜索词及焦点。延迟响应脚本初次误点背景同名按钮，限定在详情弹窗后复测，答复 POST 晚 5.2 秒返回也不覆盖新审批。模拟 503 恢复通过。
   - 临时仓库使用独立 `SEBLAND_HOME`、真实 `sebland serve` 和仓库里的假 CLI。用 `.venv/bin/sebland new --repo "$QA/repo" --title 'CLI 独立验收' --accept 'test -f fake_codex_change.txt' --no-edit` 和 `.venv/bin/sebland run 261218-01 --fg`（`QA` 为本轮临时目录）得到验收退出码 0。在 `desktop/` 以 `SEBLAND_DESKTOP_BACKEND="$QA/serve-fixture" npm run dev -- --browser` 启动，`node harness.mjs real` 验证未绑定会话的任务能看到 diffstat 并接受，API 回读 `accepted`。独立会话首次运行实际建立 `sebland/t-49ae5dcf`，临时原目录的未提交内容没带入，原文件保持不变。
3. **回归与构建。** 仓库根目录 `uv sync`、`uv run pytest -q`（296/296）通过。在 `desktop/` 运行 `npm ci --prefer-offline --no-audit --no-fund`（已有依赖弃用和安装脚本提示）、`npm run typecheck`、`npm test`（6 个文件，54/54）、`npm run build`、`npm run package` 均通过。另跑 `SEBLAND_TEST_BACKEND="$PWD/../.venv/bin/sebland" npm test -- tests/http.test.ts`，真实后端通用测试 3 项通过，4 项假服务场景按设计跳过，假服务全量测试包含这 4 项。
   - `diff -rq dist release/mac-arm64/sebLand.app/Contents/Resources/ui` 无差异，`plutil -extract CFBundleShortVersionString raw release/mac-arm64/sebLand.app/Contents/Info.plist` 为 `0.2.0-rc.1`。本地打包沿用 Electron 默认图标，无签名或公证。运行 `SEBLAND_DESKTOP_BACKEND="$QA/serve-fixture" ./desktop/release/mac-arm64/sebLand.app/Contents/MacOS/sebLand --user-data-dir="$QA/profile"` 实测独立会话恢复、⌘ J、按编号找任务、Esc 返回。首次发现草稿缺字段时提示顺序不清，改成先列缺字段和任务文件路径，重跑检查、打包并在最终 app 复验。试跑进程已关闭。
   - `git diff --check`、`git diff --cached --check`、`git diff --check 9ca5711` 均通过。`git merge-base --is-ancestor main HEAD` 和 `git merge-base --is-ancestor codex/m8a-drafts HEAD` 退出 0。
4. **文档和版本。** 见 [桌面说明](../../desktop/README.md#同时跟进多个项目)。`git rev-parse --short 'desktop-v0.2.0-rc.1^{}'` 为 `7915924`。按用户本次授权，已在 Obsidian 的 `Project/sebLand/` 写入「sebLand M8 工作台与 Orca 调研」，更新主页、功能清单与迭代计划，保留历史记录和原有人工待办。`obsidian vault="Seb's" backlinks path="Project/sebLand/sebLand M8 工作台与 Orca 调研.md" counts` 读到三个来源、四个链接。阅读视图核对调研、功能与试跑表的列数分别为 3、5、5。

### 剩余与下一步

- 未调用付费模型，未在用户真实会话中试跑。消息草稿限本窗口，退出或刷新会清空。终端任务可能要等摘要刷新，工作台有手动刷新。
- 本地应用在本 worktree 的 `desktop/release/mac-arm64/sebLand.app`。退出候选版后可从原目录启动旧界面，不需要数据迁移。

2026-12-18 用户授权主会话验收合并。核对交接及范围，`git diff --check main..codex/m8-activity` 和祖先检查通过，已随 `df433ae` 快进合入本地 main，未推送。
