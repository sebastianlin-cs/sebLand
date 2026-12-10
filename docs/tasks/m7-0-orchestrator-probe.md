# M7-0 中控实测（DeepSeek）

- **状态**：待开始
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m7-0-orchestrator-probe` · `/Users/xinjielin/.codex/worktrees/m7-0-orchestrator-probe/sebLand`
- **依据**：`docs/client.md` v0.7，以第 8 节（中控）为准；另见第 2 节（已定决定）、第 6.1、6.3 节（消息分配、上下文）、第 7 节（提交与合并）、第 9.3 节（接口）。`docs/architecture.md` 第 14 节（安全边界）。写法参照 M4b 卡：只实测，结论写进交接
- **前置**：M5、M6 和 `docs/client.md` v0.7 都已合入 main（已满足）；用户准备好 DeepSeek 的 API key 和少量余额（见「准备」）。只写 `docs/probes/m7/` 和本卡，可以和其他卡同时进行

## 派活

### 目标

用户选定中控用 DeepSeek 的 `deepseek-v4-pro`（2026-12-10）。本卡在本机测清楚两件事，结论交给 Claude 定稿 `docs/client.md` 第 7、8 节，再拆 M7 的实现卡：

1. DeepSeek API 能不能撑起第 8 节的中控：工具调用、思考模式、流式输出、用量和费用、错误，以及只用 Python 标准库能不能实现。
2. 用户决定把提交、合并交给具体的 agent 去做（第 7 节）：在 sebland 现有的 agent 配置下，哪些 agent 做得了，需要什么设置。

本卡只做实测和记录，不写 `src/`、`tests/`、`desktop/` 的代码。

### 准备（用户做）

- 在 DeepSeek 开放平台创建 API key，充值少量余额（本卡的花费上限是 2 美元）。
- 把 key 存进 macOS 钥匙串，不要贴进任何对话或文件。在自己的终端里运行下面的命令，按提示输入两次 key：

  ```bash
  security add-generic-password -a deepseek -s sebland-deepseek -w
  ```

### 怎么测

**通用**

- 只用 OpenAI 兼容的 Chat Completions 接口（`https://api.deepseek.com`），不测 Anthropic 兼容接口。先读官方文档（模型与价格、Chat Completions、工具调用、思考模式、错误码），再实测；文档和实测不一致时以实测为准，两者都记下。
- **读 key**：脚本先读环境变量 `DEEPSEEK_API_KEY`，没有时运行 `security find-generic-password -a deepseek -s sebland-deepseek -w` 从钥匙串读。不打印 key，不写进文件、日志或样本，也不放进命令行参数（`ps` 看得到），所以不要用 curl 带着 key 调接口。
- Codex 的沙箱可能不允许联网，也可能过滤名字里带 KEY 的环境变量。遇到时按 Codex 的提示申请权限，或者请用户在自己的终端里运行脚本；不要让用户把 key 发给你。
- **花费**：每次调用记下用量，按官方价格算费用（价格分峰谷时段，记下北京时间）。全部合计不超过 2 美元，快到上限时停下来问用户。有余额接口的话，开始和结束各查一次。
- 发给 DeepSeek 的只能是本卡自己编的测试内容，不发 sebLand 或用户其他仓库的代码和文件。
- 脚本只用标准库（`urllib.request`、`json`、`ssl` 等），放在 `docs/probes/m7/`，能复现下面 E1–E8 各项。

**A. DeepSeek API**

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| E1 | 认证和模型：列出模型；查余额（如果有这个接口）；用错误的 key 调一次 | 「pro」对应的模型 ID 和上下文长度；余额接口的字段；401 的响应体；key 是从环境变量还是钥匙串读到的，在 Codex 的沙箱里能不能联网、能不能读到 key |
| E2 | 最简单的一次对话：非流式，system 加 user | 请求和响应的字段；`usage` 的全部字段（含缓存命中和推理用的 token）；耗时，连续测 3 次 |
| E3 | 思考模式：默认是否思考，用什么参数开关；推理内容在响应里的位置 | 参数和字段；多轮对话时推理内容要不要、能不能传回；思考对耗时和用量的影响 |
| E4 | 工具调用：定义第 8.2 节的工具（`start_task` 可以不测），让模型调用；回传工具结果后继续；`tool_choice` 的几种取值；一次返回多个工具调用 | 请求和响应的格式；工具调用的编号怎么和结果对应；思考模式下能不能用工具、多轮时要回传什么；参数是否总是合法的 JSON（跑 10 次统计） |
| E5 | 流式：E2 和 E4 各用流式再跑一次，并请求在最后附上用量 | SSE 每一行的格式、心跳、结束标记；文字和工具调用参数怎么分片；用量在哪一帧；连接中途断开时客户端看到什么 |
| E6 | 前缀缓存：同一段约 2,000–4,000 token 的 system 连续请求两次 | 第二次的缓存命中数和费用差别（中控的系统提示和历史要尽量保持前缀不变） |
| E7 | 错误和超时：不存在的模型名、格式错误的 messages、很短的客户端超时 | 各种错误的状态码和响应体；哪些可以重试、等多久；请求超时设多少合适。余额不足、限流和服务端错误不刻意触发，也不发超长输入，按文档记录 |
| E8 | 中控试演：按第 8 节写一份中控的系统提示（agent 列表和角色、工具、分派规则），输入用户的例子（见下）。工具结果用模拟的 agent 回复，不启动真实 CLI：`delegate` 立刻返回运行编号，运行结束时以一条新消息把结果交给中控（第 8.2 节）。跑 3 次 | 是否一步一步地分派：先让 @claude 以只读方式出方案和任务卡，再让 @codex 以可写方式实现，最后让 @claude 以可写方式验收、合并；是否用 `attach` 原样转发上一步的回复，而不是自己转述；需要用户决定时是否调用 `ask_user`；每次试演的轮数、token、费用和耗时；3 次之间的差别 |

E8 的输入用用户 2026-12-10 给的例子：「@claude 架构师，帮我完成架构设计并制定程序实现的任务卡片分发给 codex，@codex 程序员来根据任务卡片完成代码实现，完成后重新交给 @claude 架构师验收、合并」。模拟的回复由你来编，保持简短，例如 @claude 给出三行的任务卡，@codex 回复改了哪些文件、测试是否通过。

**样本**：E5 的流式响应原文（保留 SSE 的原始行）、E8 的一次完整试演（每次请求和响应的 JSON）和它的系统提示，删去 key 和个人信息后放进 `docs/probes/m7/`，每份不超过 300 行，供 M7 做假的 provider 和测试。

**B. agent 做提交和合并**（不调用 DeepSeek；用真实的 Claude、Codex）

- 在 `$TMPDIR` 下新建一次性的 git 仓库和临时的 `SEBLAND_HOME`，用本分支的 `uv run sebland serve` 和第 9.3 节的接口建项目、会话和 agent，在对话里让 agent 操作。不要用 sebLand 本身或用户的其他仓库。
- 允许真实运行写入 Claude、Codex 正常的会话历史（`~/.claude/projects/`、`~/.codex/sessions/`），与 M5a、M5b 相同。不改全局配置：开始和结束时各记录一次 `~/.claude/settings.json`、`~/.codex/config.toml` 的 `shasum`。
- 永远不用跳过权限或关闭沙箱的参数（架构第 14 节）。

| 编号 | 测什么 | 要记录的结论 |
| --- | --- | --- |
| G1 | 可写的 Claude agent，`allowed_tools` 只加需要的 git 规则（例如 `Bash(git add:*)`、`Bash(git commit:*)`），在项目目录模式下提交工作区里的改动 | 能否成功；最少需要哪些规则；提交以后，这次运行的改动统计、`file.change` 和界面的 diff 显示什么 |
| G2 | 同一个 agent，在独立 worktree 模式下把 `sebland/t-*` 合并进 main | 哪种做法可行（在 worktree 里操作，还是对项目目录用 `git -C`）；Claude 的权限是否允许；项目目录有未提交的改动时会怎样 |
| G3 | 可写的 Codex agent 提交改动 | M1 的结论（沙箱里不能 `git add`）在当前版本是否仍然成立；失败在事件里怎么体现 |
| G4 | 只读的 Claude agent 尝试提交 | 是否被拒绝，拒绝记在哪里 |

### 负责文件

- `docs/tasks/m7-0-orchestrator-probe.md`（本卡：状态、待确认、交接）
- `docs/probes/m7/`（新建：脚本、样本、系统提示和必要的说明）

### 不要动

- `src/`、`tests/`、`desktop/`、`pyproject.toml`、`README.md`
- `docs/architecture.md`、`docs/client.md`：结论写进本卡的交接，需要改设计的地方写进「待确认」，由 Claude 定稿
- 全局配置；钥匙串里只读 `sebland-deepseek` 这一项，不新建、不修改
- 一次性的仓库不提交

### 验收

- [ ] E1–E8、G1–G4 在交接里都有结论：方法和参数（去掉 key 和个人信息）、DeepSeek 返回的模型 ID、测试时间（北京时间，注明峰谷）、结果，以及对 `docs/client.md` 第 7、8 节的影响。做不了的写明原因。
- [ ] `docs/probes/m7/` 里有：E5 的流式样本（至少有一次分片的工具调用和最后的用量）、E8 的一次完整试演和它的系统提示，以及能复现 E1–E8 的脚本。脚本只用标准库。
- [ ] `grep -rnE 'sk-[A-Za-z0-9]{8,}|Bearer +[A-Za-z0-9]' docs/probes/m7/` 和 `grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m7/` 都没有输出。
- [ ] 交接里有 DeepSeek 调用的用量和费用合计（按官方价格算），不超过 2 美元。
- [ ] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m7/`。
- [ ] 两个全局配置文件开始和结束时的 `shasum` 一致；不一致时写明发现的时间和可能的来源。
- [ ] 实测结束后，没有遗留的 serve、runner、CLI 或测试进程。

## 待确认

用户 2026-12-10 的决定，已写进 `docs/client.md` v0.7 第 2 节：

1. **中控的模型**：DeepSeek 的 `deepseek-v4-pro`。
2. **消息分配**：中控启用后，只选一个 agent 时直接发给它；选了两个及以上，或者一个都没选，都交给中控安排（第 6.1、9.3 节）。
3. **信息传递**：agent 之间的信息都经中控转发；中控分派的运行，agent 只收到中控发的内容（第 6.3、8.2 节）。
4. **提交与合并**：交给具体的 agent 去做，中控自己不做 git 操作（第 7 节）。
5. **中控不读项目文件**：只做分派，需要看代码时交给 agent（第 8.2 节）。

Claude 据此做的设计（第 8 节），已写进 `docs/client.md` v0.7：

6. `delegate` 加两个参数。`attach`：sebland 把指定的消息或回复原样附在指令后面，免得中控转述走样。`access`：中控可以用只读方式运行一个可写的 agent；只有以可写方式运行时，才需要你确认。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

7. key 先读环境变量，没有时读钥匙串里的 `sebland-deepseek`。原因是桌面 app 从登录 shell 只取 `PATH` 和 `SEBLAND_HOME`（`desktop/electron/backend.ts`），从访达打开时，读不到你在 shell 里设的 key。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

（执行中有新问题写在这里）

## 交接

<!-- 完成时由 Codex 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 实际运行过的命令和结果；没运行的写明原因 -->
- **实测结论**：
- **未完成 / 下一步**：
