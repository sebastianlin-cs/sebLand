# M6 桌面客户端

- **状态**：已完成
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m6-desktop` · `/Users/xinjielin/.codex/worktrees/m6-desktop/sebLand`
- **依据**：`docs/client.md` 第 9 节（接口契约，以它为准）、第 10 节（桌面客户端），以及第 6.1、6.4、7 节（发消息、运行、diff 与提交）；M4 的 C1–C3 实测（`docs/tasks/m4-client-probe.md`）
- **前置**：`docs/client.md` v0.3 已合入 main（已满足）。不依赖 M3、M4b、M5：后端还没有的时候，用本卡自带的假服务；负责文件只在 `desktop/` 下，可以和它们同时进行

## 派活

### 目标

做出桌面客户端的第一版：Electron 壳加 React 界面，按 `docs/client.md` 第 9 节的契约对接本地服务。M5（`sebland serve`）还没有完成，本卡同时写一个按契约实现的假服务，开发、测试和试用都先接它。M5 完成后，app 改为启动真的 `sebland serve`，界面代码不用改。

### 实现要点

**目录与依赖**

```text
desktop/
  package.json  package-lock.json  tsconfig*.json  vite.config.ts
  electron/          # 主进程、preload
  src/               # React 界面；不依赖 React 和 DOM 的逻辑放 src/lib/，便于单元测试
  mock/              # 假服务（只用 Node 自带模块）和它的事件脚本
  README.md          # 安装、开发、测试、打包的命令，只写实际跑过的
  .gitignore         # node_modules、构建产物、打包产物
```

- 用 TypeScript（「待确认」第 1 条）。版本与 M4 C1 实测的一致或更新：Node 24、Electron 45、Vite 8、React 19、electron-builder 26。提交 `package-lock.json`。
- 依赖只用下面这些，需要别的先写进「待确认」：
  - 界面：`react`、`react-dom`、`react-markdown`、`remark-gfm`（agent 的回复是 Markdown；不渲染其中的原始 HTML）；
  - 开发：`electron`、`electron-builder`、`vite`、`@vitejs/plugin-react`、`typescript`、`vitest`、`@types/react`、`@types/react-dom`、`@types/node`。

**主进程与 preload**

- 只允许一个实例，再次打开时把已有的窗口提到前面。
- 窗口开启 `contextIsolation` 和 `sandbox`，关闭 `nodeIntegration`。窗口选项写成单独导出的常量，测试里断言这几项。
- 窗口只加载后端的地址；其他跳转和新窗口一律拦下，其中 http、https 链接交给系统浏览器打开，其他协议忽略。
- 构建出的界面带 CSP（只允许同源，不允许内联脚本）。开发模式可以放宽，在 README 里说明原因。
- **找后端**（第 10 节）：
  - 运行 `$SHELL -ilc env`（3 秒超时），只取其中的 `PATH` 和 `SEBLAND_HOME`（如果有）；失败时退回在 PATH 前面加上 `~/.local/bin`。
  - 启动 `<后端> serve --ui <app 里的界面目录>`。`<后端>` 默认是 `sebland`，环境变量 `SEBLAND_DESKTOP_BACKEND` 可以换成别的可执行文件（例如假服务）。
- **握手**：读后端 stdout 的第一行 JSON `{"port", "token"}`，10 秒内没读到就算失败。启动失败（找不到命令、提前退出、超时、第一行不是 JSON），或者后端中途退出时，窗口显示错误页：原因、stderr 的最后几行和「重试」按钮，不白屏。
- 成功后加载 `http://127.0.0.1:<port>/`。preload 用 `contextBridge` 只暴露：令牌、选择文件夹、打开外部链接，以及（需要的话）系统通知和 Dock 角标。
- 退出时给后端发 SIGTERM，最多等 3 秒，再 SIGKILL。后台 runner 是后端另起的进程，不受影响。
- **系统通知**：窗口不在前台时，收到 `/api/stream` 的 `notify` 就弹 macOS 通知。未签名的 app 可能弹不出来：实测后写进交接；弹不出时，退回 Dock 图标跳动和角标（`app.dock.bounce`、`app.dock.setBadge`）。

**开发模式**

- `npm run dev`：Vite 启动时由一个本地插件启动后端（默认是假服务，同样读握手），`/api` 由 Vite 代理转发并带上令牌；Electron 加载 Vite 的地址。也可以直接在浏览器里打开 Vite 的地址调界面，这时没有 preload，选择文件夹改为手动输入路径。
- 代理必须去掉浏览器带的 `Origin` 头（或改写成后端自己的地址）：按第 9.1 节，跨源的 Origin 会被拒绝（403）。SSE 经过代理时不能被缓冲。

**界面**（第 10 节；数据全部走第 9.3 节的接口）

- **左栏**：项目列表、添加项目（选择文件夹）、项目下的会话列表和新建会话。状态点（运行中、等你、空闲）来自 `/api/stream` 的 `thread.status`。
- **对话区**：
  - 打开会话时先用 `GET /api/threads/{tid}/events` 读历史，再用返回的 `next` 连 SSE（第 9.5 节）。
  - 同一个运行的事件聚成一块：agent、状态、实际模型（`run.status` running 的 `model`）、正文、工具调用、改动的文件、用量。
  - 正文：`text.delta` 依次拼接，收到同一 item 的 `text.done` 后替换。读历史时，已结束的运行没有 `text.delta`，只有 `text.done`。`message.agent` 不重复显示正文（只在这个运行没有任何 text 事件时显示它），另外用于「复制回复」。
  - 工具调用按 item 配对 `tool.start` 和 `tool.end`，默认折叠。终态 `run.status` 里的 `denials` 按 item 标在对应的工具调用上；`file.change` 的 `outside` 为真时显示警告。
  - 运行中的块有停止按钮。queued 显示「排队中」，stopped 显示「已停止」，failed 显示 `error`。`notice` 显示为一行提示。
- **任务卡片**：由 `task.created` 生成，状态来自 SSE 的 `task.update` 和 `GET /api/tasks/{id}`。
  - 只显示当前状态允许的操作按钮；`answer` 逐题回答。
  - `retry` 选阶段。勾选 reset 时先弹窗列出将要执行的命令（任务 worktree 里的 `git reset --hard <base_sha>` 和 `git clean -fd`，信息取自任务详情），你确认后才发送。
- **输入框**：
  - `@` 补全：列出 agent 的名字、显示名和角色说明的第一行（`GET /api/agents`）。`@` 的识别与第 9.3 节「发消息的规则」完全一致。
  - 没有 @ 时，输入框上方显示这条消息会发给谁：本会话里上一个回复你的 agent，可以改，发送时放进 `to`。会话里还没有 agent 回复过、又没有 @ 时，提示用 @ 指定。
  - `/task` 开头时提示格式：第一行是标题，其余是目标。
- **会话设置**：改标题；切换成独立 worktree（确认后发送，切换后不能切回）；单个 agent 的「新开会话」。`agents.<名字>.stale` 为真时，在 agent 名旁提示「配置已改，下次新开会话」。
- **右栏（可折叠）**：diff（未跟踪的文件只列出；`truncated` 时提示）；提交（填写说明，可以只勾选部分文件；有可写运行时不可用）；本会话的运行列表；用量合计。
- **agent 管理**：列出、新建、编辑、删除（确认后发送）。
- **错误**：接口返回的 `error.message` 原样显示；401、403 时提示重启 app。
- **断线**：SSE 读取出错或结束时显示「已断开」，按第 9.5 节重连（1 秒、2 秒，之后每 5 秒），从最后的游标接上，不重复、不丢事件。`/api/stream` 没有游标，重连后用它给出的当前状态覆盖。

**假服务**（`desktop/mock/`）

- 可执行文件 `desktop/mock/sebland-mock`（Node，只用自带模块），用法与 `sebland serve` 相同：`serve [--ui DIR] [--port N]`。握手、鉴权（令牌、Host、Origin）、错误格式、SSE 的帧格式和心跳都按第 9 节实现；心跳间隔可以用环境变量调短，方便测试。
- 数据放在内存里，启动时带两个 agent（`claude` 只读、`codex` 可写）和一个示例项目。不读写真实的项目目录和 `~/.sebland`，不启动任何 CLI。diff 返回固定的样例，提交返回假的 sha。任务详情的字段照 `sebland show ID --json`。
- 发消息后，按 `desktop/mock/scripts/` 里的事件脚本（每个 agent 一份，内容是第 9.4 节的事件），每隔约 50 毫秒推送一条。
  - 脚本要覆盖：流式文字、工具调用、文件改动（含一条 `outside`）、被拒绝的操作、用量、最终回复。
  - 同一会话里已有可写运行时，新的可写运行先是 queued。支持停止（推送 stopped）。
  - `/task` 消息生成一张任务卡片，各个 action 按第 9.3 节的规则响应（不允许时 409），状态变化用 `task.update` 推送。
- 测试用的开关放在 `/__mock/` 下（例如断开所有 SSE 连接），同样要令牌。契约里没有的字段和接口，不要加在 `/api` 下。
- 假服务不打包进 app。

**测试**（Vitest，`npm test`）

- `src/lib/` 的单元测试：
  - SSE 帧解析：一帧跨多个数据块、一个数据块里有多帧、`: ping` 注释、没有 `id` 的帧；
  - 重连：退避间隔，以及用最后的游标重连（用假计时器）；
  - 事件归并：delta 被 done 替换、只有 done 的历史、工具调用配对、denials 标注、stopped 的运行、`outside` 警告、`message.agent` 不重复显示；
  - @ 解析：与第 9.3 节的规则一致（前面是字母、数字或 @ 时不算；名字格式按第 5 节）。
- 假服务的接口测试：启动 `sebland-mock serve`，只通过 HTTP 检查：
  - 握手，401，403（错误的 Host、跨源的 Origin）；
  - 第 9.3 节表中每个接口，至少一次成功、一次出错；
  - SSE 补发（`after`）、心跳，以及用测试开关断开后，客户端用最后的游标接上，事件不重复、不缺。
- 接口测试不引用假服务的内部代码，后端命令可以用环境变量换掉。M5 完成后，可以用它检查真服务里不需要启动 agent 的部分（联调时做，不在本卡验收内）。

**打包**：`npm run package` 用 electron-builder（`--mac dir --arm64`，不签名、不公证）。界面的构建产物打进 app，假服务不打进去。

### 负责文件

- `desktop/`（新建，全部）
- 本任务卡：状态、待确认、交接

### 不要动

- `src/`、`tests/`、`pyproject.toml`、根目录的 `README.md` 和 `.gitignore`（忽略规则写在 `desktop/.gitignore`）
- `docs/architecture.md`、`docs/client.md`、`AGENTS.md`：契约说不通或缺字段时，写进「待确认」，由 Claude 修改契约；不要在假服务里自行扩展契约
- 全局的 npm 配置；不全局安装任何包；`~/.sebland/`

### 验收

- [x] 在 `desktop/` 下，`npm ci`、`npm run typecheck`、`npm test`、`npm run build` 都成功；测试结束后没有遗留的假服务进程
- [x] 测试覆盖上面「测试」列出的每一项；窗口的安全选项有测试断言
- [x] `npm run dev` 打开窗口并连上假服务：添加项目、新建会话、`@codex` 发消息后，实时看到流式文字、工具调用、文件改动和最终回复；`outside` 的改动和被拒绝的操作有标记；运行中点停止后，这一块显示「已停止」
- [x] 不写 @ 时，默认发给上一个回复的 agent；输入框上方显示收件人，可以改
- [x] `/task` 生成任务卡片，按钮随状态变化；勾选 reset 的重试会先弹窗确认
- [x] diff 和提交、agent 管理、会话设置，都能用假服务走通一遍
- [x] 用测试开关断开 SSE 后，界面显示「已断开」，随后自动接上
- [x] `npm run package` 打出 .app。设置 `SEBLAND_DESKTOP_BACKEND` 指向假服务、直接运行 app 里的可执行文件时，可以正常使用；不设时（M5 之前还没有 `sebland serve`），从 Finder 打开显示后端启动失败的错误页，附 stderr，不白屏
- [x] 通知：窗口不在前台时运行结束，有 macOS 通知，或者按上面的要点退回 Dock 跳动和角标；交接里写明实际是哪种
- [x] `desktop/README.md` 只写实际跑过的命令；`git diff --stat main...HEAD` 只涉及 `desktop/` 和本卡
- [ ] 人工核对（用户）：用 `npm run dev` 走一遍对话、停止、任务卡片和提交，界面可用

## 待确认

1. **前端用 TypeScript**：第 9.3 节的对象可以直接写成类型，字段写错在编译时就能发现；代价是多一步类型检查。确认后同步修改 `AGENTS.md` 的技术栈。
   - **答复**（2026-12-09）：用户确认用 TypeScript；`AGENTS.md` 的技术栈已同步更新。

2. **任务操作的成功响应**：`docs/client.md` 第 9.3 节约定返回对应 CLI 的 `--json` 输出。当前 `stop`、`accept`、`reject`、`clean` 在 CLI 中只有文本输出，`answer`、`approve`、`retry` 返回任务状态 JSON。需明确前四个操作的 HTTP 成功响应。界面在成功后读取任务详情。
   - **答复**（2026-12-10）：用户确认这四个操作返回 HTTP 200 和任务状态 JSON，与其余任务操作一致。

3. **@ 的识别**（Claude 审核时发现）：第 9.3 节原来的规则是「前面不是字母、数字或 `@`」，中文也算字母，所以「请@codex 看看」不算 @ 了 codex。
   - **答复**（2026-12-10）：用户决定：输入 `@` 后，输入框上方弹出 agent 列表，从列表里选中才算调用；正常打出来的 `@` 不算。已写进 `docs/client.md` v0.4 第 6.1、9.3 节，界面和假服务的修改见 M6b 卡。

### Claude 审核 `codex/m6-desktop`（2026-12-10，审核时 HEAD 为 `17448db`）

`codex/m6-desktop` 从 `657cb09` 开始，用一个提交 `17448db` 完成，只涉及 `desktop/` 和本卡。审核时在 worktree 的 `desktop/` 里（Node 24.21.0，用已装好的 `node_modules`，没有重跑 `npm ci`）：`npm run typecheck` 通过，`npm test` 13 项通过（5.4 秒），`npm run build` 通过；测试没有留下假服务进程（当时另有一个 11:32 启动的 `npm run dev` 带着假服务在运行，早于审核，没有动它）。`release/mac-arm64/sebLand.app` 在，约 259 MB；没有重跑 `npm run package`，也没有操作界面。测试名称与「测试」一节列的各项都对得上。

安全相关的代码逐项看过，符合第 9.1、10 节和本卡的要点：

- 窗口开 `contextIsolation`、`sandbox`，关 `nodeIntegration`，写成导出的常量，有测试断言；
- 跳转和新窗口只放行后端的源，其他的 http、https 交给系统浏览器，别的协议忽略；
- preload 只暴露令牌、选文件夹、打开外部链接和通知；主进程的每个 IPC 都核对发送方是主窗口的主框架、地址同源，令牌只交给同源页面；
- 权限请求只放行剪贴板写入；构建出的界面带严格的 CSP；
- 开发代理核对 Host 和 Origin，去掉 Origin、带上令牌；
- 握手核对端口范围和 64 位十六进制令牌，10 秒超时；退出时先 SIGTERM，3 秒后 SIGKILL；
- SSE 解析能处理跨块的帧和 `\r\n`，重连后按游标去重。

**必须改**：无。

**跟进**（写进 [M6b 卡](m6b-desktop-followup.md)）：

1. **@ 的规则改了**：见「待确认」第 3 条，界面和假服务都要改。
2. **未完成的工具调用**：运行结束后，没有 `tool.end` 的工具调用仍显示「运行中」。第 9.4 节补了规则：运行进入终态后显示「未完成」。
3. **中断的任务**：`TaskSummary` 和任务详情里有 M3 加的 `interrupted`，界面还没用上；第 9.3 节加了 `run` 操作（用户已同意，见 M5a 卡「待确认」第 1 条），卡片上要能继续中断的任务。
4. **开发依赖的安全提示**：完整的 `npm audit` 有 12 项，其中 `tar` 1 项高危，都在开发依赖（打包工具链）里，不进 app。建议看看能否不升大版本就消掉。
5. **根目录 README** 还没有指向 `desktop/README.md` 的说明。

**人工核对**（验收最后一条，留给用户）：用 `npm run dev` 走一遍对话、停止、任务卡片和提交；原生的选择文件夹面板也请实际点一次（Codex 那边当时锁屏了）。

**结论**：通过。用户 2026-12-10 决定合入，合并提交 `de0a106`，没有推送。

## 交接

- **分支与提交**：`codex/m6-desktop` · `/Users/xinjielin/.codex/worktrees/m6-desktop/sebLand`。从 `main` 的 `657cb09` 开始，代码和交接在本分支的同一个提交。
- **改动**：新增 Electron 桌面壳、React 三栏工作区、Vite 同源开发代理、内存假服务、Vitest 测试和 [桌面端 README](../../desktop/README.md)。假服务遵循第 9 节接口，以脚本推送两个默认 agent 的事件。任务操作成功响应采用本卡「待确认」第 2 条的答复。
- **验证**
  - 在 Node 24.21.0 / npm 11.19.0、macOS arm64 上通过 `npm ci`、`npm run typecheck`、`npm test`（13 项）、`npm run build` 和 `npm run package`。HTTP 测试覆盖第 9.3 节全部路由的成功和错误响应，以及任务各 action、SSE 补发、心跳和续接。测试与试跑后检查过进程，无遗留假服务。
  - 在 `npm run dev` 的实际窗口里验证新建会话、@ 补全和分段输出、工具调用、权限拒绝、目录外改动、停止、默认收件人和修改收件人、任务逐题回答及设计审批、重置确认及取消、部分提交、Agent 管理、stale 提示和新开会话、改标题和独立 worktree 切换。核对了三栏和 740 px 布局。浏览器模式成功添加临时文件夹为项目；打包版通过选择器 IPC 模拟返回临时文件夹后也成功添加。
  - 打包产物为 `desktop/release/mac-arm64/sebLand.app`，约 259 MiB。检查了 app.asar 和 Resources，外置 UI 资源可由后端读取，包内无假服务。直接运行可执行文件并指定假服务可用。打包版断开 SSE 后显示「已断开」并自行恢复，单次回复没有重复。第二次启动恢复既有窗口。
  - 不指定假服务，通过 Finder 使用的 LaunchServices 路径打开 .app，显示当前 CLI 不支持 `serve` 的 stderr、退出码和「重试」。试跑中终止后端也显示错误及 stderr，点击「重试」连接到新进程。另用临时夹具核对了找不到后端、提前退出、握手首行无效、10 秒握手超时，以及 SIGTERM 后约 3 秒升级为 SIGKILL。
  - 窗口失焦时未签名构建的 macOS 通知返回 `UNErrorDomain` 错误 1，实测回退后 Dock 角标为 `1`，回退路径同时调用 Dock 跳动。打包版复制功能验证了受信页面的剪贴板写入权限和完整回复内容。
  - `npm audit --omit=dev` 报告 0 项。完整 `npm audit` 报告开发依赖树中 12 项，包括 `tar` 的 1 项高危。
- **未完成 / 下一步**：macOS 会话锁定，原生文件夹面板的实际选取待用户人工核对。用户验收时用 `npm run dev` 走一遍对话、停止、任务卡片和提交，再决定是否合入。M5 完成后用真实 `sebland serve` 联调；本卡第 2 条答复可供 M5 更新契约。
