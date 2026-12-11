# sebLand 桌面客户端

开发需要 Node 24、npm 和 macOS。首次运行 Electron 或打包时，需要下载 Electron。以下命令在本目录执行。

## 安装与开发

```sh
npm ci
npm run dev
```

开发模式默认启动内存假服务，可从「示例项目 → 项目讨论」开始。在输入框打 `@`，从列表选中 Codex 后输入「检查入口」并发送，可查看流式回复、工具调用和文件改动；用第一行 `/task 标题`、后续各行目标发起流水线任务。新添加的项目可在「项目设置」填写默认基础分支和验收命令。

只调网页时运行以下命令，并在浏览器打开终端显示的 loopback 地址。浏览器模式的「添加项目」使用手填绝对路径。

```sh
npm run dev -- --browser
```

开发时 Vite 转发 `/api`，为请求注入令牌，并在转发前校验 Host 和 Origin。开发页面允许 Vite HMR 和 React Refresh 注入的脚本。构建页面的 CSP 仅允许加载同源资源，并禁止内联脚本。Agent 回复中的原始 HTML 会被忽略，链接由系统浏览器打开。

## 检查与构建

```sh
npm run typecheck
npm test
npm run build
```

Vitest 的 HTTP 测试启动独立假服务，通过网络使用其公开接口。可用 `SEBLAND_TEST_BACKEND` 指定另一个后端可执行文件，运行通用接口检查。依赖假事件脚本的场景仅对默认假服务运行。

假服务仅检查所选路径是否为目录。消息、任务和提交记录都在内存中，重启会清空，执行脚本也不会运行真实 agent 或 Git 命令。需要调整节奏时，可以给假服务设置 `SEBLAND_MOCK_HEARTBEAT_MS`、`SEBLAND_MOCK_EVENT_MS` 或 `SEBLAND_MOCK_TASK_MS`。带令牌的 `POST /__mock/disconnect` 会关闭现有推送连接，便于验证重连。

### 试用中控

默认开发场景关闭中控，沿用 @ 选择收件人的流程。用下面的命令打开中控：

```sh
SEBLAND_MOCK_ORCHESTRATOR=on npm run dev
```

在「示例项目 → 项目讨论」直接输入一条消息并发送。中控先请 `@claude` 只读检查，再请你确认让可写的 Claude 示例 agent `@committer` 执行。可以直接执行、修改指令后执行，或取消并填写原因。执行结束后，运行卡片显示模拟提交，右侧「用量」显示中控占用的费用。选中两个及以上 agent 时，他们的名字会作为提示一并发给中控。

用 `SEBLAND_MOCK_ORCHESTRATOR=question` 启动时，只读检查之后会出现提问卡片。用 `SEBLAND_MOCK_ORCHESTRATOR=no-key` 启动时，输入框上方会显示缺少 key 的提示，发送给中控后本轮以错误结束。假服务无需配置真实 key。

可以在思考期间点击「停止中控」。用 `SEBLAND_MOCK_ORCHESTRATOR_MS=5000` 启动时，每次模拟思考约 5 秒，方便操作。

### 试用停止和继续

用下列命令启动后，从列表选中 Codex 并发送消息。展开「工具调用」，在 `commandExecution` 完成前点「停止」。这一场景会给你约 8 秒操作，停止后该调用显示「未完成」。

```sh
SEBLAND_MOCK_SCENARIO=stop-during-tool SEBLAND_MOCK_TASK_MS=8000 npm run dev
```

用 `/task` 创建任务，趁卡片仍显示「运行中」时，从另一个终端调用开发代理的假服务接口。将端口换成开发终端显示的端口，任务编号换成卡片上的编号。卡片显示「中断」后，点「继续」可回到运行中。

```sh
curl -fsS -X POST 'http://127.0.0.1:5174/__mock/tasks/任务编号/interrupt'
```

## 本机打包

```sh
npm run package
```

产物位于 `release/mac-arm64/sebLand.app`，适用于本机 Apple Silicon macOS。产物未签名和公证，假服务保留在源码目录。M5 完成前，用以下命令试跑打包版。

```sh
SEBLAND_DESKTOP_BACKEND="$PWD/mock/sebland-mock" ./release/mac-arm64/sebLand.app/Contents/MacOS/sebLand
```

从 Finder 启动时，桌面端默认按登录 shell 的 PATH 查找 `sebland`，再启动 `sebland serve`。本机安装的 CLI 尚未支持 `serve` 时，窗口显示启动错误、stderr 和「重试」。未签名构建若无法弹出系统通知，会在窗口处于后台时使用 Dock 跳动与角标。
