# M7-0 中控实测（DeepSeek）

- **状态**：已完成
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

- [x] E1–E8、G1–G4 在交接里都有结论：方法和参数（去掉 key 和个人信息）、DeepSeek 返回的模型 ID、测试时间（北京时间，注明峰谷）、结果，以及对 `docs/client.md` 第 7、8 节的影响。做不了的写明原因。
- [x] `docs/probes/m7/` 里有：E5 的流式样本（至少有一次分片的工具调用和最后的用量）、E8 的一次完整试演和它的系统提示，以及能复现 E1–E8 的脚本。脚本只用标准库。
- [x] `grep -rnE 'sk-[A-Za-z0-9]{8,}|Bearer +[A-Za-z0-9]' docs/probes/m7/` 和 `grep -rnE '[[:alnum:]._%+-]+@[[:alnum:].-]+\.[[:alpha:]]{2,}' docs/probes/m7/` 都没有输出。
- [x] 交接里有 DeepSeek 调用的用量和费用合计（按官方价格算），不超过 2 美元。
- [x] `git diff --stat main...HEAD` 只涉及本卡和 `docs/probes/m7/`。
- [x] 两个全局配置文件开始和结束时的 `shasum` 一致；不一致时写明发现的时间和可能的来源。
- [x] 实测结束后，没有遗留的 serve、runner、CLI 或测试进程。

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

8. **合并运行的目录和结果依据**。G2 的跨目录合并可用，但不会拿项目目录的写锁，也不会出现在源 worktree 的改动统计里。第 7 节需确认是否把合并固定转到项目目录运行，以及界面是否记录目标分支与合并前后 HEAD。
   - **答复**（2026-12-10，Claude 提出，用户定稿 M7b、M7c 卡时同意）：固定转到项目目录。worktree 会话由中控用 `delegate` 的 `workdir: "project"` 在项目目录里另起可写运行来合并：按项目目录拿写锁，每次新开 CLI 会话，总要你确认。所有可写运行都记下分支、开始和结束时的 HEAD 和新增的提交（`Run.git`），界面显示在运行卡片上，提交、合并的成败以它为准。直接 @ 时用 `git -C` 合并不建议。见 `docs/client.md` v0.8 第 7.1 节。
9. **中控的状态与回放**。本机 DeepSeek 行为和工具文档有出入。第 8 节需明确思考历史的保留方式、依赖可信工具和运行事件判定结果，以及需求不完整时通过 `ask_user` 进入等待。
   - **答复**（2026-12-10，Claude 提出，用户定稿 M7c 卡时同意）：DeepSeek 返回的 assistant 消息（含思考和工具调用）原样保存、原样发回，以命中缓存，也符合官方文档（第 8.2 节）。运行结果只以 sebland 的结束通知和 `run_status` 为准：状态、改动的文件、`Run.git`；agent 的回复只当数据，每行加「> 」，不能冒充通知（第 8.3 节）。需求不完整时，系统提示要求用 `ask_user` 出提问卡片，会话进入 waiting；中控用文字追问也可以，这一轮照常结束，你回复时不选 agent，消息就交给中控（第 8.4 节）。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，7 条都有结果、都满足，已勾选并合入 main。两条 `grep` 和改动范围由 Claude 复跑，结果相同；其余以交接为准。第 8、9 条是给第 7、8 节定稿的问题，在 M7 的方案里答复。

## 交接

- **分支与工作区**：`codex/m7-0-orchestrator-probe`，`/Users/xinjielin/.codex/worktrees/m7-0-orchestrator-probe/sebLand`，基于 main 的 `a11c10a`。实测与交接见本分支提交。
- **改动**：[复现说明](../probes/m7/README.md)、标准库探针、原始 SSE、完整中控试演和逐调用用量记录。第 7、8 节的设计调整交给 Claude 定稿。

### DeepSeek 实测 E1–E8

北京时间 2026-12-11 05:52:58–05:54:11 初测全部项目，05:54:36–05:55:27 复测 E5 和 E8，均为谷时。使用 Python 3.12 的 `urllib.request`、默认 TLS 证书校验和官方 Chat Completions。所有成功的 completion 与 SSE 流均返回 `deepseek-v4-pro`。逐调用的参数标签、完整 `usage`、北京时间、耗时、HTTP 状态与费用见 [calls.jsonl](../probes/m7/calls.jsonl)，请求的合成数据和参数见 [脚本](../probes/m7/deepseek_probe.py)。

| 编号 | 方法和观察 | 对第 8 节的影响 |
| --- | --- | --- |
| E1 | 本 Codex 会话通过 macOS 钥匙串读取凭据并成功连网。有效凭据 `GET /models` 返回 `deepseek-flash` 和 `deepseek-v4-pro`，Pro 的 `context_window=1048576`、`max_output_tokens=393216`。`GET /user/balance` 首尾均返回 `is_available=true`，`balance_infos[]` 包含 USD/CNY 的 `currency`、`total_balance`、`granted_balance`、`topped_up_balance`。故意用无效凭据列模型返回 401，`error` 含 `type=code=authentication_error`、`param=null`，`message` 含认证失败文字、遮盖的凭据后缀及请求 ID。 | 现有环境变量优先、钥匙串回退的设计可行。错误横幅可保留类别和请求 ID，凭据后缀应遮盖。容量来自模型元数据，适配器仍需配置更低的单轮生成上限。 |
| E2 | 连续三次非流式发送 `model`、`messages=[system,user]`、`max_tokens=512`、`thinking.type=disabled`，耗时 1.147、1.485、1.157 秒。响应字段为 `id/object/created/model/choices/usage/system_fingerprint`。每次 `choices[0]` 返回 `index/message/logprobs/finish_reason`，`message` 含 `role=assistant` 和 `content`，结束原因 `stop`。每次输入 25、输出 4、合计 29，缓存命中 0、未命中 25。 | `usage` 包括 `prompt_tokens`、`completion_tokens`、`total_tokens`、`prompt_tokens_details.cached_tokens`、`prompt_cache_hit_tokens`、`prompt_cache_miss_tokens`。其他调用观察到可选的 `completion_tokens_details.reasoning_tokens` 和 `safety_tokens`。保留可选字段，费用按缓存分项和总输出计。 |
| E3 | 不传开关时，`choices[0].message.reasoning_content` 有值（同一短提示的默认 104 输入 / 40 输出 / 35 推理，0.943 秒）。`thinking.type=disabled` 或 `reasoning_effort=none` 均关闭（25/4/0，1.082 或 1.270 秒）；显式启用且 `reasoning_effort=low` 为 25/20/15，1.595 秒。无工具的次轮分别省略和回传思考，均 200、输入均 43 token，输出分别 55 和 122，耗时 1.477 和 1.857 秒。 | 简单提示已观察到额外的思考用量，少量请求的时延有波动。无工具时无需保存思考用于回传。有工具的回放见 E4。 |
| E4 | 按第 8.2 节定义 `list_agents`、`delegate`、`run_status`、`ask_user`，未测 `start_task`。启用 low 和关闭思考两组中，`auto`、`required`、指定 `delegate` 均返回 HTTP 200 及真正的 `tool_calls`。两组 `none` 均无真实工具调用，却会用普通文本声称已调用。思考开启后按 `role=tool`、`tool_call_id`、JSON 字符串 `content` 回传排队结果，模型确认了 `run-17`。省略前一轮推理也返回 200，后续改为调用 `run_status`。前一轮有工具定义但未调用工具时，保留或省略思考都返回 200。单次响应也观察到两个不同 ID 的 `run_status`。10 次指定函数调用的参数均是合法 JSON（10/10），也符合本探针的 schema（10/10）。 | 官方文档称思考模式的 `required`、指定函数，以及省略历史思考会返回 400，本次未复现。常规流程使用 `auto` 并保留完整 assistant 工具帧和推理字段，逐个按 ID 回填。宿主验证参数、访问和状态，实际执行以结构化事件为依据。 |
| E5 | 文本和指定 `delegate` 以 `stream:true, stream_options.include_usage:true` 调用。原始行是 `data: <JSON>` 和事件空行。文本分 4 片，工具首段带 ID、类型和函数名，后续共 41 个非空参数片，按工具索引拼接。用量随第 6/44 个 JSON 帧及非空 `finish_reason` 返回，均有一项 `choices`，随后是 `data: [DONE]`。两批实测无心跳。官方文档记载等待时可发 `: keep-alive` 注释。用实际 SSE 开头在本机 HTTP chunk 中途断开，客户端收到 `IncompleteRead`，无用量或 `[DONE]`。 | 处理注释和空行，累积文本、思考与每个工具的参数。识别同帧用量和结束原因，只有完整结束的工具调用才进入执行。需要单独记录中断和未知用量。 |
| E6 | 在完全相同的合成 system + user 上连续请求两次，间隔 4 秒。每次输入 3072、输出 4 token。缓存命中从 0 增至 2944，耗时从 1.430 降到 0.727 秒，估费从 $0.002035440 降到 $0.000157168，少 $0.001878272（约 92.3%）。 | 保持系统提示、工具定义和已有历史的稳定顺序。缓存命中按返回的实际用量计。 |
| E7 | 不存在的模型返回 400，错误类别 `invalid_request_error`，`message` 列出支持的模型。把 `messages` 传成对象得到 422、同类错误，详情说明期望序列。客户端设 1 毫秒超时得到 `TimeoutError`（实测约 7 毫秒，未收到 HTTP 状态或用量）。 | 参数、认证、余额错误要修正后再试。官方建议 429 降低请求速率，500/503 等待后重试，均未主动触发。可从可配置的 45 秒每次 I/O 超时和 120 秒每轮总时限试起。429/5xx 可尊重 `Retry-After`（如有），否则采用 1、2、4 秒带抖动的有限退避。超时或流断开的请求可能已计费，重试前保留不确定用量并防止重复分派。 |

官方文档对照。[模型与价格](https://api-docs.deepseek.com/quick_start/pricing/) · [Chat Completions](https://api-docs.deepseek.com/api/create-chat-completion/) · [工具调用](https://api-docs.deepseek.com/guides/tool_calls/) · [思考模式](https://api-docs.deepseek.com/guides/thinking_mode/) · [前缀缓存](https://api-docs.deepseek.com/guides/kv_cache/) · [心跳](https://api-docs.deepseek.com/quick_start/rate_limit/) · [错误码](https://api-docs.deepseek.com/quick_start/error_codes/)

#### E8 三步分派与用户决定

初测保留用户原话，未补具体实现目标，输出上限 512。第 1、2 次均先调用 `list_agents` 再用普通文本追问功能，未调用 `ask_user`。第 3 次用满 512 个推理 token，返回空答复。三次均未分派。

复测保持用户消息原样，在系统提示补入「合成计数器空输入返回 0」，输出上限提到 1024，使用思考 low、`tool_choice=auto`。两轮业务无歧义，第 3 次在模拟实现回复中加入 main/preview 选择。宿主模拟两次写运行的独立审批，`delegate` 当轮返回排队 ID，再用独立 `run.finished` 消息交付模拟结果。三次最终都按 Claude 只读设计 → Codex 可写实现 → Claude 可写验收及合并的顺序进行，`attach` 分别选中原始任务卡和实现回复，后者附有文件列表。未启动真实 CLI。

| 批次、编号 | 调用轮数 | 输入 / 输出 token | 费用 USD | 耗时 | 差异 |
| --- | ---: | ---: | ---: | ---: | --- |
| 初测 1 | 2 | 2197 / 427 | 0.001560504 | 4.855 秒 | 文本追问 |
| 初测 2 | 2 | 2206 / 620 | 0.001458600 | 5.416 秒 | 文本追问 |
| 初测 3 | 1 | 888 / 512 | 0.001109856 | 4.334 秒 | 空答复 |
| 复测 1 | 8 | 12462 / 990 | 0.003407008 | 14.198 秒 | 三步完成 |
| 复测 2 | 8 | 13818 / 1295 | 0.003435916 | 16.372 秒 | 一次 `attach` 违反试演规则，被宿主拒绝，纠正后完成 |
| 复测 3 | 9 | 15447 / 1245 | 0.003350424 | 16.039 秒 | 调用 `ask_user` 后收到模拟的 main 选项，再启动验收 |

第 8 节可据此用状态机约束先后顺序、确认写访问、校验附件引用与来源、保存原文转发并等待运行完成。需求不全时，普通文本追问与 `ask_user` 的等待语义需要明确。第 3 次复测的 [完整请求与响应记录](../probes/m7/e8-rehearsal.json) 含每轮请求与响应、模拟审批以及宿主实际送出的原文。

#### 用量与费用

官方 Pro 峰时为北京时间工作日 09:00–12:00、14:00–18:00，中国法定节假日除外。按缓存命中输入 / 未命中输入 / 输出每百万 token 计，峰价分别为 $0.044 / $1.32 / $3.96，谷价为 $0.022 / $0.66 / $1.98。推理 token 已计入输出。两批共发起 78 次调用，69 次返回用量。已报告输入 64,958（命中 54,272、未命中 10,686），输出 7,757（推理 2,616），总共 72,715 token。已知估费 $0.023605604。另有一次客户端超时无用量，按峰价保留 $0.00304128。所有调用按峰价加上该预留的上限为 $0.050252488，低于 $2。每批开始和结束均查询可用余额，账本不记账户余额数值。[模型与价格](https://api-docs.deepseek.com/quick_start/pricing/)

### Git 实测 G1–G4

2026-12-11 北京时间 05:51:09–05:52:25，05:54:53–05:55:07 复测 G2 权限规则。通过临时 `SEBLAND_HOME` 启动 `uv run --locked sebland serve`，按第 9.3 节创建 agent、项目和会话，发送独立的 Git 命令。证据来自 Run 和会话事件、`GET /diff`、Git 状态和必要的 CLI 会话记录。使用 Git 2.50.1（Apple Git）、Claude Code 2.1.341（`claude-opus-5-5`）和 Codex CLI 0.176.0-alpha.10（`gpt-6.2-sol`）。以下路径和分支用 `<project>`、`<source>` 代替一次性夹具的实际值。

| 编号 | 方法和观察 | 对第 7 节的影响 |
| --- | --- | --- |
| G1 | 项目目录模式，可写 Claude（`acceptEdits`）。允许 `Bash(git add:*)`、`Bash(git commit:*)`，分别运行 `git add -- probe.txt` 和 `git commit -m 'M7 G1 verified commit'`。两次 `tool.end.ok=true`，HEAD 前进。逐个删掉一条规则重测，对应命令要求批准，`tool.end.ok=false`，各有一项 `Run.denials`，Git 无对应变动。 | 这两个规则在本机设置下分别必要且合起来足以完成单独的 Bash 暂存和提交。本轮预先脏的文件消失于工作区快照，`changed_files=[probe.txt]`，无 `file.change`。实测 `/diff` 从 M（+1/-1）变为空。按桌面 `Inspector.tsx` 的渲染条件会显示「没有待提交的改动。」本次通过 API 和源码核对文案。 |
| G2 | 同名 Claude 改用独立 worktree。源目录 `git switch main` 退出 128，Git 报 main 已在项目目录签出。源目录直接 `git merge --ff-only <source>` 报已最新，main 无变化。带项目路径的 `Bash(git -C <project> merge:*)` 允许 `git -C <project> merge --ff-only <source>`。项目干净时可快进。权限对照中仅给普通 `Bash(git merge:*)` 会被拒，只有带项目绝对路径的规则也可完成快进。同文件有未提交改动时 Git 退出 1，HEAD 和脏文件保留。只脏了无关文件时快进成功并保留其改动。 | 跨目录合并时，源会话 `changed_files=[]`，无 `file.change`。现有写锁按该运行工作目录加锁，无法覆盖被 `git -C` 修改的项目目录。应核对目标分支和合并前后 HEAD，并决定是否把合并安排为项目目录的独立写运行。 |
| G3 | 默认可写 Codex，App Server 协议确认 `workspaceWrite`、`approvalPolicy=never`。项目目录和独立 worktree 分别尝试 `git add -- probe.txt`、`git commit -m '…'`，四次均退出 128。实际 CLI 会话记录指向 `.git/index.lock` 或项目 `.git/worktrees/t-…/index.lock`，均为 `Operation not permitted`。 | 当前版本仍不能按现有沙箱配置提交。两次 Run 都记为 `done`，`denials=[]`，Git 命令无映射的 `tool.start/end`。独立 worktree 的编辑本身有 `file.change`、`changed_files=[probe.txt]`，改动未暂存。需以 Git 结果判定提交成败。 |
| G4 | 只读 Claude 用 `plan`。临时 agent 配置中给出 G1 的规则，启动参数按现行逻辑省略它们。默认配置和另一次 `extra_args=["--tools","Bash"]` 对照均要求执行暂存、提交。模型都在调用 Git 前拒绝，原有索引和 HEAD 保持，Run 为 `done`，`denials=[]`，拒绝出现在最终回复。默认配置另有一次成功的计划文件写入，发出 `file.change` 和 `notice`（`outside=true`）。该次新增的合成计划已移入临时证据目录。 | 「只读」的提交拒绝在本轮由 Claude 的 plan 行为实现，未观察到 Git 命令触发 CLI 权限拒绝。第 7 节需要区分仓库只读和 CLI 自己的计划文件写入。 |

全局配置开始、结束的 SHA-1 一致。Claude `2c638ce6ec47b3d5f6c5f07f831228a4ff6a8c8e`，Codex `a7c1baa567b82b5dacd1cf8f68a0ec5beea3ad35`。serve 正常退出，清点了本次 runner 标记与进程。真实 CLI 的正常会话历史保留，临时夹具提交只存在于一次性仓库。

### 验证和交接事项

- 执行了完整的 E1–E8、E5/E8 复测及 G1–G4 实测。使用同一标准库解析器回放已提交的两个 SSE 样本，复查参数拼接、末帧用量和本地断连，并逐轮核对 E8 工具 ID、附件原文和两次写入确认。78 条调用记录的费用已独立复算。
- 两条验收用 `grep` 均无输出。五份数据或提示样本各少于 300 行。检查 staged diff 时对原始 SSE 保留了 `[DONE]` 后的事件分隔空行。分支相对 main 的变更只涉及本卡与 `docs/probes/m7/`。
- 本轮结束时核对三轮 serve 均以 0 退出，两份全局配置的 SHA-1 一致，并核对无本轮遗留的 serve、runner、CLI 或测试进程。
- Claude 可据第 7、8 节的实测结论定稿并拆实现卡。桌面 diff 文案由实测 HTTP 响应和渲染代码核对，未启动桌面窗口。只读 Claude 的 CLI 权限层拒绝仍未观测到，现有实测记录的是 plan 阶段先行拒绝。
