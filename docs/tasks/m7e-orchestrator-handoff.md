# M7e 中控只协调和传递

- **状态**：待开始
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

- [ ] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量；改了原有测试的断言时，逐条写改了什么、为什么
- [ ] 交接要求：中控分派的运行，`prompt.md` 以第 6.3 节的交接要求结尾；指令加附件超过 2 万字符时，交接要求仍然完整，截断的是附件；你直接 @ agent 的运行，`prompt.md` 里没有交接要求
- [ ] 交接的取法，单元测试覆盖：标记单独一行；标记和文字在同一行；`## 【交接】`、`**【交接】**`、`> 【交接】`；出现两次时取最后一次；超过 500 字符时截断并注明；没有标记；回复为空
- [ ] 复现这次的场景，一个测试按脚本走：假 Claude 的回复是 12,000 到 15,000 字的报告，末尾写「【交接】调研报告已完成，见本次回复。下一步：交给 @codex 整理」。断言：
  - 从报告的开头、中间、结尾各取 50 字，都不在发给假 DeepSeek 的任何请求里；结束通知里有回复的字数和这段交接；
  - 中控 `delegate` 给 @codex 并 `attach` 这个运行后，@codex 的 `prompt.md` 里有报告全文，最后是交接要求；
  - 对这个运行调 `run_status`，返回 `reply_chars`（等于报告的字符数）和 `handoff`，没有 `reply`
- [ ] 没写交接：假 agent 的回复里没有标记时，结束通知写「（没有写交接）」，`run_status` 的 `handoff` 为 null，这一轮照常进行
- [ ] 不是中控分派的运行：你直接 @claude 后，它的回复出现在中控的输入里时只有字数，没有正文
- [ ] 系统提示有第 8.3 节新的角色和规则；agent 配置、项目和会话模式不变时，仍然逐字节相同
- [ ] length：假 DeepSeek 返回 `finish_reason: length` 并带思考的 token 数时，`state.json` 的 `error` 是第 8.2 节的新文字，带上这个数；没有这个数时省略括号
- [ ] 真实试跑：用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里，复现用户的场景：交给中控「@claude 写一份 1 万字以上的调研报告，然后交给 @codex 整理成一个 Markdown 文件存进仓库」，过程中通过接口处理确认卡片。总花费不超过 0.2 美元，快到时停下来问用户。交接里写：
  - 每次模型调用的输入、输出和思考 token（来自 `calls.jsonl`），以及思考最多的一次；
  - @claude 的回复末尾有没有交接，写了什么；
  - @codex 的 `prompt.md` 里有没有报告全文，它产出的文件路径；
  - 合计花费和耗时
- [ ] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --check main...HEAD` 没有问题；`git diff --stat main...HEAD` 只涉及「负责文件」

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

## 交接

<!-- 完成时由 Codex 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **〔实测〕结论**：
- **未完成 / 下一步**：
