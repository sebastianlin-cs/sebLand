# M7a 中控的 provider 与 DeepSeek 适配器

- **状态**：待开始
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

- [ ] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [ ] 配置：默认值与第 8.6 节一致；每条校验规则各有一个不合法的例子抛 `ValueError`；`http://example.com`、`ftp://127.0.0.1` 被拒，`http://127.0.0.1:8765` 可以
- [ ] 请求：断言假服务收到的路径、`Authorization`、`User-Agent`、`stream`、`stream_options.include_usage`、`tool_choice: "auto"`、`max_tokens`；工具定义包成 `{"type": "function", "function": {…}}`；系统提示是第一条 system 消息。`reasoning_effort = "low"` 时发 `thinking.type=enabled` 和 `reasoning_effort=low`；为 `"none"` 时发 `thinking.type=disabled`，不发 `reasoning_effort`。没有工具时不发 `tools` 和 `tool_choice`
- [ ] 流解析：回放 `e5-text.sse`，得到完整的文字、结束原因和用量；回放 `e5-tool.sse`，得到工具调用的 id、名字和拼好的参数（能 `json.loads`），与样本一致。带 `: keep-alive` 注释和多余空行的流照常解析；用量单独一帧、`choices` 为空的流照常解析；`reasoning_content` 累积进 `Completion.message`
- [ ] 金额：E6 第二次调用的用量（命中 2944、未命中 128、输出 4），按默认的峰时价得 0.000314336 美元，误差小于 1e-12。估算用量按第 8.5 节计算，`estimated` 为真
- [ ] 错误，各一个测试：
  - 401：kind 为 auth，说明里没有假服务返回的 message 原文，也没有 key；
  - 402：balance；400 和 422：invalid，附 DeepSeek 原文的前 300 个字符；
  - 429 先带 `Retry-After: 2`、再成功：重试一次，替换的 sleep 记录等了 2 秒；
  - 连续 4 次 500：server，共请求 4 次，等待 1、2、4 秒各加不超过 0.5 秒；
  - 连接被拒：network，重试 3 次；
  - 流在中途断开：incomplete，不重试，带估算用量；
  - 两帧之间停顿超过 `io_timeout_s`、整次调用超过 `timeout_s`：都是 timeout
- [ ] 重定向：假服务返回 302 指向另一个假服务时抛错，另一个假服务没有收到请求
- [ ] key：只有环境变量时用环境变量；没有环境变量时用 PATH 里的假 `security`，并断言它收到的参数是 `find-generic-password -a deepseek -s sebland-deepseek -w`；两者都没有时抛 `ProviderError(kind="config")`，说明里有设置方法；假 `security` 卡住超过超时时也是 config（测试里可以把超时调短）。所有错误的 `str()`、`repr()` 和异常链里都搜不到测试用的 key
- [ ] 真实冒烟：Codex 用钥匙串里的真 key 跑一次，脚本不提交。一次调用，`reasoning_effort = "none"`、`max_tokens = 16`。交接里写模型名、用量、金额（应小于 0.01 美元）和耗时；终端输出和交接里都没有 key
- [ ] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

Claude 提出的设计：

1. **花费的默认值**：单价默认用峰时价，界面上的金额是上限估算（谷时实际只要一半）。每个会话默认上限 1 美元；v0.7 写的是 0，即不限。M7-0 一次完整的三步分派约 0.0035 美元（谷时价），1 美元够用几百次，上限主要防止失控（第 8.5 节）。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **首版不把中控的文字流式推到界面**：中控的回复一般很短，一次调用结束后发一条完整的消息，所以 provider 接口去掉 v0.7 的 `on_text` 参数。以后需要时再加（第 8.6 节）。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

## 交接

<!-- 完成时由 agent 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **实测结论**：
- **未完成 / 下一步**：
