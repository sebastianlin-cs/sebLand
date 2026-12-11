# M7e 中控只协调和传递

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7e-orchestrator-handoff` · `/Users/xinjielin/.codex/worktrees/m7e-orchestrator-handoff/sebLand`
- **依据**：`docs/client.md` v0.9 第 6.3、8.1–8.3 节，以它为准
- **前置**：M7 已完成（2026-12-10）；本卡已由用户定稿（2026-12-10）

## 背景

用户试用中控时（2026-12-10，`sebland-try` 项目的会话 `57156db1`），让 @claude 写一份调研报告，再交给 @codex 整理。@claude 的回复有 12,716 字。中控先在结束通知里读到报告的前 4000 字，又调 `run_status` 想读全文，拿到的还是这 4000 字，而且没有标截断。下一次调用的 8192 个输出 token 全部用在思考上，一个工具调用都没写出来，这一轮以「中控的输出超过了 max_tokens」结束。这个会话 4 次调用共 $0.056，后两次占 $0.052。

用户决定（2026-12-10）：中控只负责任务的协调和传递，不参与内容的理解；子 agent 给中控的只有流程上的说明，例如「技术方案已生成，文件路径为 xxx」；内容上的决策由子 agent 自己处理。

## 派活

### 目标

中控看不到 agent 回复的正文，只看运行信息和 agent 在回复末尾写的「交接」；上一步的产物用运行编号（`attach`）或文件路径交给下一个 agent。

### 要做的事

1. **交接要求**（`chat/context.py`）：`orchestrated_prompt` 在最后固定加上第 6.3 节的「交接要求」，文字放成模块级常量。总长度超过 2 万字符时，指令和交接要求都完整保留，附件用剩下的额度。你直接 @ agent 的运行不加。
2. **交接的取法**：写一个函数，按第 8.3 节从回复里取交接，放在 `chat/context.py` 或 `orchestrator/prompt.py`，由你定。找不到时返回 None。
3. **`orchestrator/prompt.py`**：
   - 系统提示的角色和规则按第 8.3 节改；
   - 每轮的输入按第 8.3 节改：中控分派的运行，结束通知写回复的字数和交接，不再带正文；不是中控分派的运行，只写回复的字数。你直接发给 agent 的消息照旧。
4. **`orchestrator/tools.py`**：`run_status` 终态时返回 `reply_chars` 和 `handoff`，不再返回 `reply`。
5. **`orchestrator/loop.py`**：只改 `finish_reason` 为 length 时的错误文字，按第 8.2 节带上这次思考用的 token 数。
6. **`README.md`**：中控一节的标题去掉「开发中」；补上：中控分派的运行，agent 会在回复最后写「【交接】」一段，中控只看这一段，产物由中控用运行编号或文件路径交给下一个 agent；已有会话的历史里存着旧格式的输入，建议新开会话。

### 负责文件

- 新建：`tests/test_m7e_handoff.py`
- 修改：`src/sebland/chat/context.py`、`src/sebland/orchestrator/prompt.py`、`src/sebland/orchestrator/tools.py`、`src/sebland/orchestrator/loop.py`（只改 length 的错误文字）、`tests/test_m7c_orchestrator.py`、`tests/test_m7b_runs.py`（只改受交接要求影响的断言）、`tests/fakes/fake_claude_chat.py`、`tests/fakes/fake_deepseek.py`（需要扩展时）、`README.md`、本卡

### 不要动

- `docs/`（本卡除外）、`desktop/`：界面不用改，交接就在 agent 的回复里
- 中控的另外两个工具（`delegate`、`ask_user`）、历史的格式、DeepSeek 的配置默认值（`max_tokens`、`reasoning_effort`）
- 已有会话的 `history.jsonl`：原样保存，不迁移
- key 不进任何文件、日志、事件、测试输出和命令行参数；不用 `--dangerously-*`、`bypassPermissions`、`danger-full-access`

### 验收

离线测试用假 DeepSeek 和已有的假 CLI，不连真实网络。

- [x] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量；改了原有测试的断言时，逐条写改了什么、为什么
- [x] 交接要求：中控分派的运行，`prompt.md` 以第 6.3 节的交接要求结尾；指令加附件超过 2 万字符时，交接要求仍然完整，截断的是附件；你直接 @ agent 的运行，`prompt.md` 里没有交接要求
- [x] 交接的取法，单元测试覆盖：标记单独一行；标记和文字在同一行；`## 【交接】`、`**【交接】**`、`> 【交接】`；出现两次时取最后一次；超过 500 字符时截断并注明；没有标记；回复为空
- [x] 复现这次的场景，一个测试按脚本走：假 Claude 的回复是 12,000 到 15,000 字的报告，末尾写「【交接】调研报告已完成，见本次回复。下一步：交给 @codex 整理」。断言：
  - 从报告的开头、中间、结尾各取 50 字，都不在发给假 DeepSeek 的任何请求里；结束通知里有回复的字数和这段交接；
  - 中控 `delegate` 给 @codex 并 `attach` 这个运行后，@codex 的 `prompt.md` 里有报告全文，最后是交接要求；
  - 对这个运行调 `run_status`，返回 `reply_chars`（等于报告的字符数）和 `handoff`，没有 `reply`
- [x] 没写交接：假 agent 的回复里没有标记时，结束通知写「（没有写交接）」，`run_status` 的 `handoff` 为 null，这一轮照常进行
- [x] 不是中控分派的运行：你直接 @claude 后，它的回复出现在中控的输入里时只有字数，没有正文
- [x] 系统提示有第 8.3 节新的角色和规则；agent 配置、项目和会话模式不变时，仍然逐字节相同
- [x] length：假 DeepSeek 返回 `finish_reason: length` 并带思考的 token 数时，`state.json` 的 `error` 是第 8.2 节的新文字，带上这个数；没有这个数时省略括号
- [x] 真实试跑：用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里，复现用户的场景：交给中控「@claude 写一份 1 万字以上的调研报告，然后交给 @codex 整理成一个 Markdown 文件存进仓库」，过程中通过接口处理确认卡片。总花费不超过 0.2 美元，快到时停下来问用户。交接里写：
  - 每次模型调用的输入、输出和思考 token（来自 `calls.jsonl`），以及思考最多的一次；
  - @claude 的回复末尾有没有交接，写了什么；
  - @codex 的 `prompt.md` 里有没有报告全文，它产出的文件路径；
  - 合计花费和耗时
- [x] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --check main...HEAD` 没有问题；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

1. **交接的写法**（Claude 提出）：sebland 在中控分派的指令最后固定加交接要求，agent 在回复末尾写以「【交接】」开头的一段；中控只看这一段，最多 500 字符。用标记而不用 JSON，是因为 agent 写起来不容易出错，写错了也只是取不到交接。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **没写交接时**（Claude 提出）：中控只看到「（没有写交接）」和运行信息，按你的需求安排下一步，拿不准时问你。不退回去给它看回复的开头或结尾。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
3. **你直接 @ agent 的运行**（Claude 提出）：中控也只看字数，不看正文。这些运行不加交接要求，因为你直接和 agent 聊天时用不上。要中控接手时，在消息里说明转交哪个回复，中控用 `attach` 附上。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
4. **旧会话**（Claude 提出）：`history.jsonl` 不迁移。出错的会话 `57156db1` 的历史里还存着报告的前 4000 字（两份），修好后建议新开会话。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
5. **思考的设置不变**（Claude 提出）：`max_tokens` 8192、`reasoning_effort = "low"` 不改。去掉正文以后，这类调用应该只需要很少的思考；真实试跑记下每次调用的思考量，如果还会用满，再考虑关掉思考或调大 `max_tokens`。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，10 条都有结果、都满足，已勾选并合入 main。改动范围由 Claude 复核，只涉及「负责文件」；其余以交接为准。Codex 另加了一处和设计一致的处理：Claude 把回复正文放进出错原因时，中控看到的出错原因省略这段正文，已补进 `docs/client.md` 第 8.3 节。真实试跑里中控思考最多的一次是 122 个 token，报告正文没有进中控的历史，@codex 通过 `attach` 拿到了全文。DeepSeek 合计约 0.086 美元，其中约 0.076 美元是两次被试跑脚本停止的调用按上限估的；Claude CLI 的 0.53 美元是按 API 单价折算，实际走的是 Pro 订阅。Claude 查看试跑的事件时注意到：报告完成后，中控先用提问卡问了一次「是否授权 @codex 写文件」，而可写分派本来就会出确认卡片，多了一步，留作后续改进。

## 交接

### 分支与改动

- 分支为 `codex/m7e-orchestrator-handoff`，worktree 为 `/Users/xinjielin/.codex/worktrees/m7e-orchestrator-handoff/sebLand`，基于 `92387f0`。实现和交接见本分支的 `feat(orchestrator): relay agent handoffs without reply bodies` 提交。
- 中控分派的提示以固定交接要求结尾。达到 2 万字符时，先为指令和交接要求留足空间，再截断附件并注明全文位置。
- 中控的结束通知和 `run_status` 使用回复字数与交接。直接 @ 的运行只提供字数。Claude 把回复嵌进失败原因时，中控保留错误类型并省略其中重复的回复正文。
- 更新中控的角色、分派和汇总规则。遇到 `length` 时提示模型的思考 token 数（若已知），并告诉用户如何继续。README 说明了交接和旧会话的处理方式。

### 离线验收

1. `uv run pytest -q`，最终版 295 项通过，耗时 86.38 秒。更新了以下旧断言。
   - `test_attachments_format_truncation_and_validation` 的完整提示期望加入固定交接要求，另加断言检查超出上限时仍以完整的交接要求结尾。原有附件顺序、原文和截断路径断言保留。
   - `test_review_implement_and_summarize` 将中控输入包含 Claude 正文开头的断言改为正文缺席且显示「没有写交接」。下游 Codex 附件仍核对 Claude 全文。
   - `test_cards_revalidation_edit_cancel_and_answer` 从检查修改后的指令在提示末尾，改为核对完整提示里的修改后指令与固定交接要求。
   - `test_auth_incomplete_retry_and_length` 更新无思考量时的错误文案，并继续断言截断的工具调用未执行也未记入历史。
   - `test_system_capabilities_reply_count_and_notifications`（原名含 `quoted_reply`）将直接 @ 的 4000 字正文与截断提示断言改为检查实际 4500 字计数和正文缺席。
2. 同一命令中，`test_attachments_format_truncation_and_validation` 核对超过 2 万字符时保留指令和交接要求，仅截断附件；新测试核对两次中控分派的 `prompt.md` 结尾和直接 @ 的提示。另用 `.venv/bin/python` 将 `HANDOFF_REQUIREMENT` 和 `docs/client.md` 第 6.3 节原文逐字符比对，相同。
3. `test_extract_handoff` 和 `test_extract_handoff_truncates_above_500_chars` 覆盖单独一行、同一行、标题、粗体、引用、同一回复取最后一处、500 字边界和超限提示、没有标记和空回复。
4. `test_report_is_only_forwarded_to_next_agent` 走假 Claude → 假 DeepSeek → 假 Codex 的后台链路。假报告为 12,000–15,000 字，三处各取 50 字检查所有模型请求，均缺席。结束通知含回复总字符数和交接。Codex 从 `attach` 收到完整回复，提示以交接要求结尾。`run_status` 中 `reply_chars` 与完整回复等长（包括交接），`handoff` 是末尾交接，没有 `reply` 字段。
5. `test_missing_handoff_does_not_interrupt_coordination` 验证「（没有写交接）」通知、`handoff: null` 与正常结束。另用 `test_failed_run_error_does_not_duplicate_reply_body` 核对两条中控输出路径都省略失败诊断中重复的正文。
6. `test_direct_run_only_shares_reply_count` 使用带交接标记的普通 @ 回复，核对中控只看到字数，用户发给 Claude 的消息照常进入中控输入。
7. 同一测试核对角色、交接与分派规则，两次相同配置下的系统提示 UTF-8 字节完全一致。
8. `test_length_error_lists_reasoning_tokens_when_reported` 直接读 `state.json`，核对 8192 token 的思考量及未提供思考量时的两种确切文案。

### 真实试跑

- 使用钥匙串的 key，从当前 worktree 执行 `.venv/bin/python -u /tmp/sebland-m7e-live.9yj8NQ1w/probe.py`。首次调用返回 HTTP 503，账本金额 $0，耗时 10.032 秒。
- 在新的临时 `SEBLAND_HOME` 与一次性仓库执行 `.venv/bin/python -u /tmp/sebland-m7e-retry.2UgFjpg9/probe.py`。Claude 运行 `43872ca45747` 生成 10,995 字符的报告，含交接的完整回复为 11,149 字符。回复末尾有「【交接】」，说明报告见本次回复，并要求将原回复附给 Codex，写成仓库根目录的 `research-report.md`。
- 中控先生成询问写入授权的提问卡 `q1`。脚本停止该轮后，通过 `resume.py` 在同一会话提示用 `delegate` 进行带附件的可写分派。中控生成确认卡 `c2`，经接口用 `edit` 确认，限定在一次性仓库写报告文件。Codex 运行 `2813976e90aa` 成功。它的 `prompt.md` 包含完整的 11,149 字符回复，末尾与第 6.3 节交接要求相同。
- 文件位于 `/private/tmp/sebland-m7e-retry.2UgFjpg9/synthetic-report/research-report.md`，共 10,991 字符。与 Claude 的报告正文逐字符比较，只移除了正文末尾的 Markdown 分隔线并整理了文件结尾换行。一次性仓库只有这一个未跟踪文件。报告开头、中间、末尾的三个 50 字符样本均未进入中控历史。
- 续跑脚本在读取终态事件时误把原始 JSONL 当作带游标的 API 事件。Codex 已写完文件。随后的 `finish.py` 首次把字符串游标传给本地事件读取函数并中止；修正后脚本又提前读到了唤醒时的 `idle`。最后直接核对事件与状态文件，确认 DeepSeek 在 Codex 结束后发出了包含两位 agent 和产物路径的汇总，会话已回到 `idle`，无待处理卡片和残留 PID 文件。
- 下表来自两次隔离环境的 `calls.jsonl`，编号 1–8 为同一会话的累计记录。思考最多的是第 3 次，122 token。DeepSeek 合计 **$0.086296672**，含两次中止的 $0.076497960 上界估算，低于 $0.20。Claude 使用 Claude.ai Pro，CLI 的 $0.5330498 为 API 单价折算，按客户端契约单独列示。Codex 使用 ChatGPT 登录。成功会话从第一条事件到最终汇总结束共 595.484 秒，含暂停、诊断和续跑。
- 真实 key 和各次本地服务令牌均在内存中使用。隔离的输出目录扫描未发现持久化的真实 key 或已扫描的服务令牌。

| 调用 | 输入未命中 | 输入缓存命中 | 输出 | 思考 | 金额（美元） | 结果 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 首次 | 0 | 0 | 0 | 0 | 0.000000000 | HTTP 503 |
| 1 | 1220 | 0 | 330 | 53 | 0.002917200 | tool_calls |
| 2 | 40 | 1536 | 50 | 0 | 0.000318384 | stop |
| 3 | 225 | 1536 | 258 | 122 | 0.001386264 | tool_calls |
| 4 | 3866 | 0 | 8192 | 0 | 0.037543440 | 停止，按上界估算 |
| 5 | 2132 | 0 | 269 | 29 | 0.003879480 | tool_calls |
| 6 | 122 | 2304 | 39 | 0 | 0.000416856 | stop |
| 7 | 4935 | 0 | 8192 | 0 | 0.038954520 | 停止，按上界估算 |
| 8 | 190 | 2432 | 132 | 0 | 0.000880528 | stop |

### 变更范围与下一步

- `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 无输出，退出码为 1（无匹配）。
- `git diff --check main...HEAD` 无输出。`git diff --stat main...HEAD` 涉及 10 个文件，均在本卡的负责范围。
- 下一步由 Claude 按任务卡核对交接并验收。
