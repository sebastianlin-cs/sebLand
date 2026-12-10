# M6b 桌面客户端跟进：从 @ 列表选择 agent

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m6b-desktop` · `/Users/xinjielin/.codex/worktrees/m6b-desktop/sebLand`
- **依据**：`docs/client.md` v0.4 第 6.1 节（发消息）、第 9.3 节（发消息的规则、流水线任务的操作）、第 9.4 节（未完成的工具调用）；M6 卡里 Claude 的审核和「待确认」第 3 条（`docs/tasks/m6-desktop.md`）
- **前置**：M6 已合入 main（已满足）；`docs/client.md` v0.4 合入 main。只改 `desktop/` 和根目录 `README.md` 的一小节，可以和 M5a 同时进行

## 派活

### 目标

按 M6 审核后的决定和 v0.4 的契约修改桌面客户端：@ 改成从列表里选中才算调用；运行结束后，没有结束的工具调用如实显示；任务卡片能继续中断的任务。假服务同步修改。

### 实现要点

**从 @ 列表选择 agent**（第 6.1 节，用户决定）

- 在输入框里打 `@` 时，输入框上方弹出 agent 列表。继续输入时按名字和显示名过滤；↑↓ 移动，Enter 或 Tab 选中，Esc 关闭，也可以用鼠标点。
- 每一项显示名字、显示名、CLI（Claude Code 或 Codex）和模型。模型：agent 配置了 `model` 就显示它；没配置时，显示本会话里这个 agent 最近一次运行的实际模型（`run.status` running 的 `model`）；都没有时显示「默认模型」。
- 选中后，输入框里出现一个高亮的 `@名字`，作为一个整体：光标在它后面按退格时整个删掉；在它中间改动时，它变回普通文字，不再算收件人。
- 直接打出来或粘贴进来的 `@名字` 只是普通文字，不高亮，不算收件人。
- 输入框上方的「收件人」：选了 agent 时，按在文本里出现的顺序列出选中的；没选时照旧显示默认收件人（上一个回复你的 agent），可以改。
- 发送：`to` 为选中的 agent（去重，按出现顺序）；一个都没选时为默认收件人。文本原样发送，选中的 agent 在文本里就是 `@名字`。不再按文本解析收件人。
- `/task` 消息不需要收件人，照旧。
- 历史里的用户消息照旧显示原文，另外按 `message.user` 的 `targets` 显示发给了谁（例如「发给 @codex」）。

**未完成的工具调用**（第 9.4 节）：运行进入终态（done、failed、stopped）后，没有 `tool.end` 的工具调用显示「未完成」，不再显示「运行中」。被拒绝的照旧显示「被拒绝」。

**任务卡片**（第 9.3 节）

- 任务的 `interrupted` 为 true 时（`TaskSummary` 和任务详情里都有），卡片显示「中断」，并提供「继续」按钮，发送 `run` 操作（用户已同意加这个操作，见 M5a 卡「待确认」第 1 条）。
- 任务操作成功后，用返回的任务详情更新卡片（成功时都返回 200 和任务详情）。

**假服务**

- `POST /api/threads/{tid}/messages` 只按 `to` 定收件人，不解析文本里的 `@`；`to` 为空时 422（第 9.3 节）。
- 任务详情和任务列表的每一项加上 `interrupted`；支持 `run` 操作（只对中断的任务成功，其他 409）。在 `/__mock/` 下加一个开关，把某个任务设成中断，方便测试和试用。
- 事件脚本里加一个场景：运行被停止时，有一个工具调用还没有结束。

**其他**

- 根目录 `README.md` 加一小节「桌面客户端」，指向 `desktop/README.md`。
- 开发依赖的安全提示：M6 交付时，完整的 `npm audit` 有 12 项，其中 `tar` 有 1 项高危，都在开发依赖里。在不升大版本、不加新依赖的前提下能消掉就消掉；消不掉的，在交接里写明原因。`npm audit --omit=dev` 保持为 0。

### 负责文件

- `desktop/`
- 根目录 `README.md`：只加指向 `desktop/README.md` 的一小节
- 本卡：状态、待确认、交接

### 不要动

- `src/`、`tests/`、`pyproject.toml`（M5a 在改）
- `docs/architecture.md`、`docs/client.md`、`AGENTS.md`：契约说不通或缺字段时写进「待确认」，由 Claude 修改；不要在假服务里自行扩展 `/api`
- 全局的 npm 配置，不全局安装任何包；`~/.sebland/`

### 验收

- [x] 在 `desktop/` 下，`npm ci`、`npm run typecheck`、`npm test`、`npm run build` 都成功；测试结束后没有遗留的假服务进程
- [x] 单元测试覆盖：从列表选中的 agent 成为收件人；手打和粘贴的 `@名字` 不是收件人；退格整个删掉选中的 `@名字`；在选中的 `@名字` 中间改动后，它不再是收件人；选中多个时去重、按出现顺序；运行进入终态后，没有结束的工具调用显示「未完成」
- [x] 假服务的接口测试：文本里有 `@codex`、`to` 为 `["claude"]` 时，只给 claude 起运行；`to` 为空时 422；`run` 只对中断的任务成功，其他 409
- [x] `npm run dev` 里：打 `@` 弹出列表，显示名字、显示名、CLI 和模型；选中后高亮，并出现在收件人里；手打的 `@codex` 不高亮，消息发给默认收件人
- [x] 停止一个有工具调用正在执行的运行后，那个工具调用显示「未完成」
- [x] 中断的任务卡片显示「中断」和「继续」，点「继续」后任务回到运行中
- [x] `npm audit --omit=dev` 为 0；完整 `npm audit` 的结果写进交接
- [x] `desktop/README.md` 只写实际跑过的命令；`git diff --stat main...HEAD` 只涉及 `desktop/`、根目录 `README.md` 和本卡
- [ ] 人工核对（用户）：用 `npm run dev` 试一遍 @ 选择；顺便完成 M6 留下的原生选择文件夹核对

## 待确认

### Claude 审核 `codex/m6b-desktop`（2026-12-10，审核时 HEAD 为 `7975eb8`）

`codex/m6b-desktop` 从 `039bf0b` 开始，用一个提交 `7975eb8` 完成，只涉及 `desktop/`、根目录 `README.md` 和本卡。

- 在 worktree 的 `desktop/` 里（Node 24.21.0，用已装好的 `node_modules`，没有重跑 `npm ci`）：`npm run typecheck` 通过，`npm test` 22 项通过（6.0 秒），`npm run build` 通过，测试没有留下假服务进程。`npm audit --omit=dev` 为 0；完整的 `npm audit` 为 12 项（11 中危、1 高危），与交接一致。
- 合入后，main 的 `desktop/` 与本分支完全相同。用 `tests/http.test.ts` 接 main 上的真实服务：3 项通过，另外 4 项只适用于假服务，按设计跳过。
- 对照第 6.1、9.3、9.4 节和本卡的要点看了代码：
  - **@**：只有从列表选中的 `@名字` 进入 `to`，按在文字里出现的顺序去重；手打和粘贴的 `@名字` 只是文字。在标记末尾退格会整段删掉；改动标记中间后，它变回普通文字。`/task` 只发文字。与用户定的规则一致。
  - **未完成**：运行进入终态后，没有结束事件的工具调用显示「未完成」。
  - **中断**：任务卡片显示「中断」和「继续」，「继续」发 `run`；各操作直接用返回的任务详情更新卡片。
  - **假服务**：只看 `to`，`to` 为空时返回 422；`run` 只对中断的任务成功。测试用的开关 `/__mock/tasks/:id/interrupt` 不在 `/api` 下；开发代理只在没有配置真实后端时，才把 `/__mock/` 转给假服务。

**必须改**：无。

**建议**：无。完整 `npm audit` 的 12 项都在打包工具链里，同一主版本内已经没有修复；以后升级 `electron-builder` 的主版本时再处理。

**人工核对**（验收最后一条，留给用户）：用 `npm run dev` 试一遍 @ 选择；顺便点一次原生的选择文件夹面板（M6 留下的）。

**结论**：通过。用户 2026-12-10 决定合入，合并提交 `b0694c0`，没有推送。

## 交接

- **分支与提交** `codex/m6b-desktop` · `/Users/xinjielin/.codex/worktrees/m6b-desktop/sebLand`。从 `main` 的 `039bf0b` 开始，代码与交接随本分支的 `feat(desktop): require explicit agent selections and resume tasks` 一起提交。
- **改动** 输入 `@` 可按名字或显示名找 agent，选中后高亮，发送时按文本位置去重。普通文字里的 `@名字` 走默认收件人，历史从 `message.user.targets` 显示实际收件人。运行进入终态后，没有结束事件的工具调用显示「未完成」。中断卡片可继续，操作成功后直接使用返回的任务详情。假服务同步支持 `to`、任务中断与继续，并提供停止时工具尚未结束的场景。试用命令见 [桌面端 README](../../desktop/README.md)。
- **自动检查** Node 24.21.0、npm 11.19.0、macOS arm64 下，`npm ci`、`npm run typecheck`、`npm test`（22 项）、`npm run build` 均通过。HTTP 检查覆盖显式收件人、空 `to` 的 422、中断前后任务详情及 `run` 的 409。测试和开发试跑结束后已核对，没有本 worktree 启动的假服务遗留。相对 `main` 的改动限于 `desktop/`、根 `README.md` 和本卡。
- **开发窗口** 在 `npm run dev` 的 Electron 窗口用 CDP 核对了键盘和鼠标选择、名字与显示名过滤、三种模型显示来源、整段退格、标记内部编辑、模拟粘贴、默认及历史收件人、停止后的「未完成」、中断后继续，以及 740 px 下的列表布局。通过 `curl` 验证了开发代理下的中断开关。
- **依赖审计** `npm audit --omit=dev` 为 0。完整 `npm audit` 为 12 项（11 中危、1 高危），均来自开发打包工具链。临时副本执行 `npm audit fix --package-lock-only --ignore-scripts` 后，`electron-builder` 升至 26.18.1，数量仍为 12。当前 `tar`、`glob`、`minimatch` 的同主版本已无可用修复，强制修复会跨 `electron-builder` 主版本，因此保留依赖和锁文件。 [tar 公告](https://github.com/advisories/GHSA-7c32-79xj-j3jp) [glob 公告](https://github.com/advisories/GHSA-c6wh-w8c3-cv3g) [minimatch 公告](https://github.com/advisories/GHSA-c859-jr93-m5j4)
- **待验收** 用户用 `npm run dev` 手动试一次 @ 选择，并核对 M6 留下的 macOS 原生文件夹选择面板。
