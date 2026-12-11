# M7a 中控的 provider 与 DeepSeek 适配器

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7a-provider` · `/Users/xinjielin/.codex/worktrees/m7a-provider/sebLand`
- **依据**：`docs/client.md` v0.8 第 8.5、8.6 节，以它为准；M7-0 的实测记录（`docs/tasks/m7-0-orchestrator-probe.md`、`docs/probes/m7/`）
- **前置**：本卡和 `docs/client.md` v0.8 已由用户定稿并合入 main（已满足）。可以和 M7b、M7d 同时进行

## 派活

### 目标

sebland 能只用标准库调用 DeepSeek：给出系统提示、消息和工具，拿回完整的 assistant 消息、工具调用、用量和估算金额；出错时给出分好类、不含 key 的错误。M7c 的中控循环直接使用它。

### 要做的事

1. **配置**：`config.py` 加 `[orchestrator]` 一节，字段和默认值照第 8.6 节。校验规则：
   - `provider` 只能是 `""` 或 `"deepseek"`；`model`、`reasoning_effort` 不能为空；
   - `base_url` 必须是 https，或者 `http://127.0.0.1`、`http://localhost`（可以带端口）；去掉末尾的 `/`；
   - `max_tokens` 是正整数；`timeout_s`、`io_timeout_s` 大于 0；`max_cost_usd_per_thread` 和三个单价不小于 0；这些数字项都接受整数和小数（与 `max_budget_usd` 一样）；
   - 不合法时抛 `ValueError`，说明是哪一项。
2. **`src/sebland/orchestrator/provider.py`**：实现第 8.6 节的 `LLMProvider`、`ToolCall`、`Completion`、`ProviderError`，另加：
   - `Usage`：`input_tokens`（未命中缓存的输入）、`cache_read_tokens`、`output_tokens`、`reasoning_tokens`、`cost_usd`、`estimated`；提供一个方法，转成 `orchestrator.usage` 事件的 data（第 9.4 节，`model` 由调用方补上）；
   - `cost(hit, miss, output, config) -> float`：按配置里每百万 token 的单价计算；
   - `estimate(request_bytes, config) -> Usage`：按第 8.5 节估算（字节数除以 2 记为未命中的输入，输出按 `max_tokens`），`estimated` 为真。
3. **`src/sebland/orchestrator/deepseek.py`**：`DeepSeek(config)` 实现 `LLMProvider`。请求体、请求头、不跟随重定向、流解析、用量、两种超时、重试、错误的分类和说明，都按第 8.6 节。另外：
   - `read_key(config) -> str`：先读环境变量，再从 PATH 里找 `security` 读钥匙串（测试会放一个假的），5 秒超时。都没有时抛 `ProviderError(kind="config")`，说明里写怎么设置，给出 `security add-generic-password -a deepseek -s sebland-deepseek -w` 这条命令。key 不缓存到文件。
   - `ProviderError` 的 `str()`、`repr()`、`args` 里都不能有 key；异常链（`__cause__`、`__context__`）里也不能带着含 key 的请求头。
   - 重试的等待用可以替换的 `sleep`，测试里换掉，不真等。
   - `orchestrator/__init__.py` 保持为空，避免 M7c 出现循环引用。
4. **`tests/fakes/fake_deepseek.py`**：本机的假 DeepSeek，M7c 也要用。
   - 在测试进程里用 `ThreadingHTTPServer` 监听 `127.0.0.1:0`，按脚本依次回应。每个回应可以是：一组 SSE 帧，可以在指定的帧之后断开、或者在帧之间停顿；一个 HTTP 状态码加 JSON 错误体和响应头（例如 `Retry-After`）；一个重定向。
   - 记下每个请求的路径、请求头和 JSON 请求体，供测试断言。
   - 提供拼 SSE 帧的帮助函数：文字片段、思考片段、工具调用（第一片带 id 和函数名，参数分成几片）、结束原因加用量、注释行、`[DONE]`。
   - 能直接回放 `docs/probes/m7/e5-text.sse` 和 `e5-tool.sse`。
   - M7c 的中控在后台进程里运行，通过 `base_url` 连到测试进程里的假服务，所以脚本只需要在测试进程里设置。
5. **测试** `tests/test_m7a_provider.py`：全部离线。测试用的假 key 不要以 `sk-` 开头。fixture 写在这个测试文件或 `fake_deepseek.py` 里，不改 `tests/conftest.py`（M7b 可能同时在改它）。
6. **`README.md`**：在对话（`sebland serve`）的说明后面加一小节「中控（M7，开发中）」，写 `[orchestrator]` 的配置项和设置 key 的两种方式，不写真实的 key。

### 负责文件

- 新建：`src/sebland/orchestrator/__init__.py`、`src/sebland/orchestrator/provider.py`、`src/sebland/orchestrator/deepseek.py`、`tests/fakes/fake_deepseek.py`、`tests/test_m7a_provider.py`
- 修改：`src/sebland/config.py`、`README.md`、本卡

### 不要动

- `src/sebland/chat/`、`src/sebland/serve.py`、`src/sebland/cli.py`、`tests/conftest.py`、`desktop/`：这些属于 M7b、M7c、M7d
- `docs/`（本卡除外）；`pyproject.toml` 不加依赖
- 不改 `~/.claude`、`~/.codex` 和钥匙串里的条目。key 不进任何文件、日志、测试输出和命令行参数

### 验收

- [x] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [x] 配置：默认值与第 8.6 节一致；每条校验规则各有一个不合法的例子抛 `ValueError`；`http://example.com`、`ftp://127.0.0.1` 被拒，`http://127.0.0.1:8765` 可以
- [x] 请求：断言假服务收到的路径、`Authorization`、`User-Agent`、`stream`、`stream_options.include_usage`、`tool_choice: "auto"`、`max_tokens`；工具定义包成 `{"type": "function", "function": {…}}`；系统提示是第一条 system 消息。`reasoning_effort = "low"` 时发 `thinking.type=enabled` 和 `reasoning_effort=low`；为 `"none"` 时发 `thinking.type=disabled`，不发 `reasoning_effort`。没有工具时不发 `tools` 和 `tool_choice`
- [x] 流解析：回放 `e5-text.sse`，得到完整的文字、结束原因和用量；回放 `e5-tool.sse`，得到工具调用的 id、名字和拼好的参数（能 `json.loads`），与样本一致。带 `: keep-alive` 注释和多余空行的流照常解析；用量单独一帧、`choices` 为空的流照常解析；`reasoning_content` 累积进 `Completion.message`
- [x] 金额：E6 第二次调用的用量（命中 2944、未命中 128、输出 4），按默认的峰时价得 0.000314336 美元，误差小于 1e-12。估算用量按第 8.5 节计算，`estimated` 为真
- [x] 错误，各一个测试：
  - 401：kind 为 auth，说明里没有假服务返回的 message 原文，也没有 key；
  - 402：balance；400 和 422：invalid，附 DeepSeek 原文的前 300 个字符；
  - 429 先带 `Retry-After: 2`、再成功：重试一次，替换的 sleep 记录等了 2 秒；
  - 连续 4 次 500：server，共请求 4 次，等待 1、2、4 秒各加不超过 0.5 秒；
  - 连接被拒：network，重试 3 次；
  - 流在中途断开：incomplete，不重试，带估算用量；
  - 两帧之间停顿超过 `io_timeout_s`、整次调用超过 `timeout_s`：都是 timeout
- [x] 重定向：假服务返回 302 指向另一个假服务时抛错，另一个假服务没有收到请求
- [x] key：只有环境变量时用环境变量；没有环境变量时用 PATH 里的假 `security`，并断言它收到的参数是 `find-generic-password -a deepseek -s sebland-deepseek -w`；两者都没有时抛 `ProviderError(kind="config")`，说明里有设置方法；假 `security` 卡住超过超时时也是 config（测试里可以把超时调短）。所有错误的 `str()`、`repr()` 和异常链里都搜不到测试用的 key
- [x] 真实冒烟：Codex 用钥匙串里的真 key 跑一次，脚本不提交。一次调用，`reasoning_effort = "none"`、`max_tokens = 16`。交接里写模型名、用量、金额（应小于 0.01 美元）和耗时；终端输出和交接里都没有 key
- [x] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

Claude 提出的设计：

1. **花费的默认值**：单价默认用峰时价，界面上的金额是上限估算（谷时实际只要一半）。每个会话默认上限 1 美元；v0.7 写的是 0，即不限。M7-0 一次完整的三步分派约 0.0035 美元（谷时价），1 美元够用几百次，上限主要防止失控（第 8.5 节）。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **首版不把中控的文字流式推到界面**：中控的回复一般很短，一次调用结束后发一条完整的消息，所以 provider 接口去掉 v0.7 的 `on_text` 参数。以后需要时再加（第 8.6 节）。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，10 条都有结果、都满足，已勾选并合入 main。改动范围由 Claude 复核，只涉及「负责文件」。「`none` 时不发 `reasoning_effort`」交接里写得不够明确，Claude 查了测试（`tests/test_m7a_provider.py` 第 175 行）确认有断言；其余以交接为准。

## 交接

- **分支与提交**：`codex/m7a-provider`，worktree 为 `/Users/xinjielin/.codex/worktrees/m7a-provider/sebLand`，基线为 `5b8a099`。代码与本卡在同一交付提交。
- **改动**：新增 `[orchestrator]` 配置和 README 用法。标准库适配器提供 `DeepSeek.complete`、用量和费用计算、SSE 拼接、超时与重试、错误分类和凭据读取。M7c 可用 `Usage.event_data()` 生成用量事件字段并补上 `model`，可用 `estimate` 按请求体字节数估算。测试用的 `fake_deepseek(*responses)` 通过 `base_url` 接受后台进程的请求。

### 离线验收

`uv run pytest -q` 共 247 个测试通过，含原有测试。`uv run pytest -q tests/test_m7a_provider.py` 共 52 个测试通过。各项验收对应的结果如下。

| 项目 | 结果 |
| --- | --- |
| 配置 | 默认值逐项与第 8.6 节一致。非法 provider、空 model 或 reasoning_effort、不合法 URL、越界或类型不符的数字均抛出带字段名的 `ValueError`。验证了拒绝 `http://example.com` 和 `ftp://127.0.0.1`，接受 `http://127.0.0.1:8765`、localhost 和 HTTPS，并删除末尾斜线。正整值的小数写法（如 `16.0`）归一化为整数。 |
| 请求 | 假服务核对了请求路径、Bearer 认证、版本 User-Agent、`stream`、`stream_options.include_usage`、`max_tokens`、首条 system 消息和工具封装。有工具时为 `tool_choice: "auto"`，无工具时省略这两个字段。分别断言 `low` 的思考开关及强度与 `none` 的关闭开关。 |
| 流解析 | 原样回放 `e5-text.sse` 得到「探针就绪」、`stop` 和 25 输入 / 4 输出 token。回放 `e5-tool.sse` 得到样本的 `delegate` 调用 ID、名称和可解析为同一对象的参数。另测了按索引拼接交错工具、注释、额外空行、独立用量帧及 `reasoning_content` 拼接。 |
| 金额 | 2944 命中、128 未命中、4 输出得 0.000314336 美元，误差小于 1e-12。估算用未命中输入计费，字节数除以 2 后向上取整，输出取 `max_tokens`，`estimated` 为真。 |
| 401、402、400、422 | 分别归类为 `auth`、`balance`、`invalid`、`invalid`。认证与余额错误只用本地说明，参数错误附脱敏后的前 300 个字符。 |
| 429 和服务端错误 | 假 `sleep` 记录 429 的 `Retry-After: 2` 等待 2 秒后成功，另验证 30 秒上限。连续四次 500 分类为 `server`，等待分别为 1、2、4 秒加不超过 0.5 秒的抖动。 |
| 连接失败、断流和超时 | 连接被拒重试三次，最终为 `network`。缺少 `[DONE]` 的断流返回 `incomplete` 和估算用量，请求仅一次，保留已收到的请求 ID。帧间停顿超过 I/O 时限、持续收到同一行的少量字节仍超总时限，均返回 `timeout` 和估算用量。总时限也限制重试等待。 |
| 重定向 | 302 分类为 `invalid`，目标假服务收到 0 个请求。 |
| key | 验证了环境变量、PATH 中的假 `security` 及其参数、两者均无和钥匙串超时四种情况。缺失与超时返回 `config` 并提供设置方法。错误的 `str()`、`repr()`、`args` 和异常链均无测试 key，参数原文和请求 ID 回显的测试 key 也已脱敏。 |
| 凭据扫描和改动范围 | `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 无输出，退出码 1。`git diff --check` 通过。`git diff --stat main...HEAD` 仅列出本卡负责的 8 个文件。 |

### 真实冒烟

用 `env -u DEEPSEEK_API_KEY uv run python -` 执行一次性脚本，从 macOS 钥匙串读取 key，通过正式适配器发起一次请求。设置 `reasoning_effort = "none"`、`max_tokens = 16`，将脚本内的重试次数设为零。终端只输出用量、金额、模型和耗时等统计，不含 key。

| 模型 | 未命中输入 token | 缓存读 token | 输出 token | 思考 token | 按默认价计算（美元） | 耗时 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `deepseek-v4-pro` | 12 | 0 | 2 | 0 | 0.00002376 | 1.46 秒 |

**下一步** 交由 Claude 按本卡验收并合入 main。M7c 在 M7a、M7b 合入后接入中控循环。
