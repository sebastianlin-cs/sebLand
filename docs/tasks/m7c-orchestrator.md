# M7c 中控循环与接口

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7c-orchestrator` · `/Users/xinjielin/.codex/worktrees/m7c-orchestrator/sebLand`
- **依据**：`docs/client.md` v0.8 第 6.1、8、9.3–9.6 节，以它为准
- **前置**：M7a、M7b 已验收并合入 main（已满足，2026-12-10）；本卡已由用户定稿（2026-12-10）。M7d 只改 `desktop/`，可以同时进行

## 派活

### 目标

中控能用了：没选 agent、或者选了两个及以上时，消息交给中控。中控在后台按需起进程，调用 DeepSeek，按顺序分派 agent，出确认卡片和提问卡片，等运行结束，最后汇总。你可以处理卡片、停止它；花费有上限。接口按第 9.3 节，桌面端由 M7d 接上。

### 要做的事

1. **`orchestrator/wake.py`**：`wake(paths, thread_dir)` 在后台启动 `python -m sebland _orchestrate <会话编号>`，用 `background.start_background`，stderr 写进 `orchestrator/turn.log`。只依赖 `background` 和 `paths`。
2. **`orchestrator/loop.py`**：按第 8.2 节实现一轮的流程、锁、哪些新内容需要处理、历史、中断后的修复、意外退出的识别、一轮 20 次的上限、`finish_reason` 为 length 时的处理，以及 timeout 和 incomplete 时自动重试一次。花费的检查和估算按第 8.5 节；收到 SIGTERM 时只记下估算用量就退出。
   - 一轮结束时，只把 thinking 改成 idle；服务已经把状态改成 stopped 的，不要覆盖。
   - `orchestrator/state.json` 在 `thread.lock` 下读改写（第 9.6 节）；状态的变化和对应的事件在同一次加锁里写，免得界面看到前后不一致。
   - `calls.jsonl` 每次调用写一行（第 9.6 节），不记消息内容和 key。
3. **`orchestrator/prompt.py`**：按第 8.3 节生成系统提示和每轮的输入。agent 配置、项目和会话模式不变时，系统提示要逐字节相同。
4. **`orchestrator/tools.py`**：三个工具的 JSON Schema 和执行，按第 8.3、8.4 节。用 M7b 的 `create_run(access=…, origin="orchestrator", prompt=…, fresh=…)`、`orchestrated_prompt`、`resolve_attachment` 和 `runner.launch`。确认卡片、提问卡片记进 `state.json` 的 `pending`，并发 `orchestrator.request`；直接起的运行发 `orchestrator.delegate`。这两种事件都带工具调用的 id。
5. **`chat/service.py`**：
   - 消息的分配：中控启用后，`to` 为空或有两个及以上名字时交给中控（第 6.1、9.3 节）；只有一个名字时照旧。没启用时完全不变。
   - 读会话时带上 `orchestrator`；`Thread.status` 算上中控（第 9.3 节）；识别中控进程的意外退出（第 8.2 节）。
   - 处理卡片、停止中控两个接口，以及 `GET /api/orchestrator`（第 9.3 节）。卡片「执行」「修改」时，服务直接建运行，执行前再校验一次；「取消」「回答」之后唤醒中控。
   - 中控在处理时，切换工作模式和删除项目返回 409。
6. **`chat/runner.py`**：中控分派的运行写完终态 `run.status` 之后调用 `wake`，包括服务替意外退出的 runner 补写终态时（`_publish_finish`）。
7. **`chat/watch.py`**：左栏状态算上中控；`notify` 按第 9.5 节加两种。只读 `state.json` 和新增的事件，不重读全部历史（M5c 的要求）。
8. **`serve.py`** 加新路由；**`cli.py`** 加隐藏的 `_orchestrate` 子命令。
9. **`README.md`**：写中控怎么启用、key 怎么设置、配置项、停止、花费和上限；只写实际跑过的命令。

### 负责文件

- 新建：`src/sebland/orchestrator/wake.py`、`src/sebland/orchestrator/loop.py`、`src/sebland/orchestrator/tools.py`、`src/sebland/orchestrator/prompt.py`、`tests/test_m7c_orchestrator.py`
- 修改：`src/sebland/chat/service.py`、`src/sebland/chat/runner.py`（只加唤醒）、`src/sebland/chat/watch.py`、`src/sebland/serve.py`、`src/sebland/cli.py`、`src/sebland/paths.py`（需要加中控的路径时）、`tests/fakes/fake_deepseek.py`（需要扩展时）、`tests/conftest.py`（只加 fixture）、`README.md`、本卡

### 不要动

- `src/sebland/orchestrator/provider.py`、`deepseek.py` 的接口：M7a 已定，发现问题写进「待确认」
- `desktop/`：属于 M7d；`docs/`：本卡除外
- 中控不读项目文件、不做 git 操作：`orchestrator/` 下的代码不调用 git，也不读工作目录里的文件
- key 不进任何文件、日志、事件、测试输出和命令行参数；不用 `--dangerously-*`、`bypassPermissions`、`danger-full-access`

### 验收

离线测试用 M7a 的假 DeepSeek 和已有的假 CLI，不连真实网络。

- [x] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [x] 分配：中控启用时，`to` 为空、或者为 `["claude", "codex"]`，都交给中控：202 带 `"orchestrator": true`，`message.user` 带 `orchestrator: true` 和 `targets`，没有起运行；`["claude"]` 直接起运行。没启用时，`to` 为空返回 422，其他与 M5 相同
- [x] 完整流程，一个测试按脚本走：
  1. 交给中控 → 中控以只读方式分派 @claude → 这一轮结束；
  2. 假 Claude 结束后中控被唤醒，输入里有结束通知和回复 → 中控以可写方式分派 @codex，附上 @claude 的运行 → 出确认卡片，会话状态为 waiting；
  3. 通过接口「执行」→ 运行建好，它的 `prompt.md` 是指令加附件；
  4. 假 Codex 结束后中控被唤醒 → 中控汇总。

  断言：
  - 事件的种类和顺序；
  - `history.jsonl` 里的 assistant 消息原样保存（含 `reasoning_content`、`tool_calls`），每个工具调用都有结果；
  - 发给假服务的请求里，系统提示逐字节不变，后一个请求的消息是前一个的延续；
  - `state.json` 的 `cost_usd` 等于各次 `orchestrator.usage` 之和；
  - @claude、@codex 的 `seen` 没有前移
- [x] 卡片：
  - 「修改」后，运行用的是改过的指令；
  - 「取消」带原因后中控被唤醒，输入里有这个原因；
  - `ask_user` 出提问卡片，「回答」后中控被唤醒，输入里有回答；
  - 处理过的卡片再处理返回 409；执行前的校验不通过（例如 agent 的权限已经改成只读）时返回 409，卡片还在
- [x] `delegate` 的校验：
  - 权限高于配置、编号不存在、运行没结束、附件超过 5 个、指令超过 8000 字符、参数不是合法 JSON，各返回 `{"error"}`，都没有起运行；
  - `confirm_write = false` 的 agent，直接起可写运行；
  - worktree 会话里 `workdir: "project"` 的可写运行，即使 `confirm_write = false` 也出确认卡片；执行后，运行的 `workdir` 是项目目录
- [x] 一个进程：同时唤醒两次，只有一个进程调用模型；处理中途到的新消息，在同一个进程里处理掉（断言它出现在下一次请求里），没有遗漏
- [x] 停止：在假服务停顿时停止。断言：
  - 进程退出，状态为 stopped；
  - 在等的卡片被取消，`orchestrator.resolve` 的 reason 为「停止了中控」；
  - 这次调用按估算记了用量；
  - 之后它分派的运行结束时，不再唤醒它；
  - 再发给中控的消息让它继续，输入里有期间结束的运行
- [x] 花费与上限：`cost_usd` 达到上限后不再调用模型，状态为 idle 并带 `error`；改大上限后再发消息，能继续
- [x] 出错与修复：
  - 401 时这一轮结束，`error` 里没有假服务返回的原文，也没有 key；
  - 流中途断开时，自动重试一次；
  - `finish_reason` 为 length 时，不执行工具，回复不进历史；
  - 在执行工具时杀掉进程，下一轮按第 8.2 节补上工具结果（已经建了运行的，补运行编号；没建的，补 error），之后的请求假服务能正常接收；
  - 状态停在 thinking、进程已经不在时，读会话得到 idle 和「中控进程意外退出」；
  - 一轮调用 20 次后停下并提示
- [x] 输入与提示：
  - 系统提示里有 agent 列表，以及按 `allowed_tools` 算出的能否提交、合并（Codex 一律不能）；
  - agent 回复的每一行以「> 」开头，单条超过 4000 字符时截断并注明；
  - 对没结束的运行，`run_status` 带 `note`
- [x] 状态与通知：中控 thinking 时会话为 running，有卡片时为 waiting；出卡片和一轮结束时，`/api/stream` 发 `notify`。没有 key 时，`GET /api/orchestrator` 的 `ready` 为 false，`problem` 里有设置方法，响应里没有 key
- [x] 真实试跑：Codex 用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里做。总花费不超过 0.5 美元，快到时停下来问用户。
  1. 项目目录模式：交给中控「@claude 出方案，@codex 实现，@claude 验收并提交」，过程中通过接口处理确认卡片。交接里写每一轮的分派、卡片、`Run.git` 的提交、`orchestrator.usage` 的合计和耗时；
  2. worktree 模式：让中控把会话分支合并进 main。确认用的是 `workdir: "project"`，项目目录里的 agent 只有 `Bash(git merge:*)` 就能合并，`Run.git` 记下 main 在合并前后的 HEAD；
  3. `calls.jsonl`、`history.jsonl` 里都搜不到 key；全局配置的 SHA-1 前后一致；没有遗留的进程
- [x] `README.md` 只写实际跑过的命令；`grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

Claude 提出的设计：

1. **中控不常驻，按需起进程**（第 8.2 节）：关掉 app 也照常进行，不需要常驻服务，与架构第 1 节「没有常驻服务」一致。代价是每次唤醒要起一个 Python 进程，约 0.1 秒。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **工具**（第 8.3 节）：`list_agents` 改为写进系统提示；`start_task` 首版不做，要用流水线时你自己发 `/task`。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
3. **停止只停中控**（第 8.5 节）：它分派的运行照常跑完，要停就在运行上点停止。另一种做法是一起停掉它分派的、还没结束的运行。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
4. **文字提问**（第 8.4 节）：中控用文字提问时不出卡片，这一轮照常结束，会话状态是 idle 而不是 waiting，通知照发；你回复时不选 agent，消息就交给中控。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
5. **思考历史与结果的依据**：答复 M7-0 卡「待确认」第 9 条，见第 8.2–8.4 节。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，13 条都有结果、都满足，已勾选并合入 main。改动范围由 Claude 复核，只涉及「负责文件」。交接里「停止时卡片的取消原因」「`delegate` 校验失败返回 `{"error"}`」写得不够具体，Claude 查了测试（`tests/test_m7c_orchestrator.py` 第 312、238 行），确认有断言；其余以交接为准。真实试跑三次共约 0.058 美元（含一次因试跑脚本误判而中止的估算），低于 0.5 美元的上限。在项目目录里只用 `Bash(git merge:*)` 合并，已经实测可行，`docs/client.md` 第 7.1 节随之更新。Codex 加的临时文件 `orchestrator/tool-intent.json`（执行工具时中断后的修复用）已补进第 9.6 节。

## 交接

- **分支与提交**　`codex/m7c-orchestrator`，worktree 位于 `/Users/xinjielin/.codex/worktrees/m7c-orchestrator/sebLand`。基线 `3ccae61`，实现与本卡同在提交 `feat(chat): run the orchestrator and expose its local API`。
- **改动**　中控按需启动并处理会话，接入消息分配、确认和提问卡片、停止、费用上限、HTTP 和 SSE。工具执行使用临时落盘记录，覆盖运行或卡片已保存、事件尚未发布时的恢复；正常发布后清理记录。桌面端沿用 M7d 的接口。

### 验证

#### 全量测试

- 最终执行 `uv run pytest -q`，**280 项通过**，用时 84.11 秒，包含原有 265 项和 M7c 新增 15 项。
- 单独运行 `uv run pytest -q tests/test_m7c_orchestrator.py`，15 项通过，用时 8.34 秒。

#### 分配

- `uv run pytest -q tests/test_m7c_orchestrator.py` 的 `test_message_routing_and_readiness` 验证启用后省略 `to` 或选择两位 agent 返回 202、`orchestrator: true` 和空 `runs`，持久化用户消息的来源和收件提示。选一位直接运行，关闭时空收件人返回 422。

#### 完整分派流程

- 同一命令的 `test_review_implement_and_summarize` 以后台假 Claude、假 Codex 和假 DeepSeek 走完整三轮。确认卡片等待后通过 HTTP 执行，Codex 的输入含原始方案附件。核对事件顺序、assistant 思考和工具调用记录、全部工具结果、请求前缀稳定、费用总和及两位 agent 的 `seen` 为 `"0"`。

#### 卡片

- `test_cards_revalidation_edit_cancel_and_answer` 验证修改后的指令、取消原因和提问回答。取消与回答进入下一次请求。已处理、权限降低分别返回 409，降权失败时原卡片保留，不存在的卡片返回 404。

#### delegate 校验

- `test_validation_then_project_confirmation_and_readable_run_status` 验证权限升级、无效编号、不存在的消息、运行未结束、附件超量和重复、指令超长、错误 JSON 等不启动运行，并验证未结束时 `run_status` 返回 `note`。可写免确认 agent 在会话目录直接运行，在独立 worktree 会话指定项目目录时仍待确认，确认后的实际目录正确。

#### 并发唤醒

- `test_one_process_handles_midturn_message` 并发唤醒两次，核对第一次模型请求未释放时没有重复请求。随后同一中控 PID 发下一次请求并包含中途发来的消息。处理中切换工作模式或删除项目均返回 409。

#### 停止与恢复

- `test_stop_estimates_usage_and_resume_collects_finished_run` 在假模型流停顿后通过 HTTP 停止。进程退出，状态维持 stopped，取消卡片和估算的 token、金额均有事件。先前分派的运行结束后无新请求，再发消息恢复时会交付期间的运行结果。

#### 花费与上限

- `test_cost_limit_and_config_reload` 验证到达上限后停在 idle，返回费用错误且模型请求数不变。上调上限后无需重启服务，再发消息即可继续，之前未处理的输入仍可见。

#### 出错与修复

- `test_auth_incomplete_retry_and_length` 验证 401 不带返回原文和假凭据、断流重试一次、模型输出截断时不保存回复或执行工具。`test_repair_after_tool_process_is_killed` 在分派事件写出后及运行落盘但事件尚未写出时分别杀掉后台进程，核对意外退出状态、恢复已有运行编号、补未执行的工具错误，以及假服务接受恢复后的历史。
- `test_recovered_terminal_run_wakes_orchestrator` 验证服务替意外退出的 runner 补终态后唤醒中控。`test_call_limit` 验证单轮恰好 20 次调用之后提示并退出。

#### 提示与通知

- `test_system_capabilities_quoted_reply_and_notifications` 验证 agent 名单、Claude 和 Codex 的提交及合并能力、超长回复限长并逐行引用，以及左栏 running、waiting 和出卡片、整轮完成的通知。`test_no_key_readiness_explains_setup` 和 `test_invalid_enabled_config_still_routes_to_orchestrator` 分别验证无 key 和配置错误的状态及提示。

#### README 与改动范围

- 在临时 `SEBLAND_HOME` 执行 `uv run sebland serve`，使用启动时的本地令牌调用 `GET /api/orchestrator`，返回 HTTP 200 且默认关闭。README 复用 M7a 已验证的钥匙串设置命令，记录启用、停止、恢复和费用配置。
- `uv run sebland --help` 正常退出，帮助只列出公开命令。
- `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 无输出，退出码 1。`git diff --check main...HEAD` 无格式错误，`git diff --stat main...HEAD` 仅涉及本卡负责文件。

### 真实试跑

#### 项目目录模式

- 在一次性仓库和临时 `SEBLAND_HOME` 中，由 `.venv/bin/python -u /tmp/sebland-m7c-live.X0ByZiOT/probe.py` 启动 `python -m sebland serve`。取消环境变量 `DEEPSEEK_API_KEY`，由钥匙串提供真实 key。模型为 DeepSeek v4 Pro、Claude Opus 5.5 和 Codex GPT-6.2 Sol。
- 会话 `b1b677da` 中，Claude 只读运行 `607c79eef146` 给出方案，用时 9.389 秒，`git` 为 null。通过 API 执行确认卡片 `c1`，Codex 可写运行 `4162320bcb97` 收到 Claude 方案全文，仅修改 `counter.py` 并通过测试，HEAD 相同，用时 17.746 秒。通过 API 执行 `c2`，Claude 可写运行 `74a4bcfdac2d` 收到 Codex 回复全文，复核、运行测试并提交，用时 13.018 秒。
- `Run.git` 记录 `main` 从 `0011364c75c290c5da7046a2d48cf3f20b45a6dc` 前进到 `9f8fe1c3e134e647f685152630f1c578eb517b0f`，提交标题为 `Fix synthetic counter addition`。中控随后汇总。整个场景 57.909 秒，7 次模型调用，`orchestrator.usage` 累计 $0.009036192。

#### 独立 worktree 模式

- 会话 `7b37ed12` 的分支为 `sebland/t-7b37ed12`。中控在 `confirm_write = false` 时仍为 project/write 分派创建确认卡片 `c1`。API 执行后，Claude 运行 `0e0fcd10f6b7` 在项目目录新开 CLI 会话，允许清单仅含 `Bash(git merge:*)`，成功执行 `git merge --ff-only sebland/t-7b37ed12`，无权限拒绝。
- `Run.git` 记录 `main` 从 `9f8fe1c3e134e647f685152630f1c578eb517b0f` 前进到会话分支提交 `1e06a1264dc10d749bafb03ba9732b11244dd238`，标题为 `Seed synthetic worktree merge fixture`。运行用时 5.289 秒，整个场景 16.108 秒，3 次模型调用，`orchestrator.usage` 累计 $0.005417544。

#### 费用、凭据和进程

- 两个场景共 10 次模型调用，按配置峰时价为 $0.014453736，整次试跑 76.585 秒。在内存中比对实际 key 和本地令牌，扫描 `calls.jsonl`、`history.jsonl`、事件和运行日志均无匹配。两份全局 CLI 配置的 SHA-1 前后一致，服务正常退出，抽查的 33 个本次进程全部退出，PID 标记归零。
- 最终复验首次尝试在第二张确认卡片停下。试跑脚本误把卡片里的「不 git push」识别为推送指令，未执行该卡片。此次按峰时价计 $0.028279416，其中 $0.019842240 是中止估算。凭据扫描、CLI 配置及进程清理检查通过。

#### 最终版本复验

- 修正试跑脚本后，在新的临时环境执行 `env -u DEEPSEEK_API_KEY .venv/bin/python -u /tmp/sebland-m7c-finalretry.6tFIJOoe/probe.py`，两条流程通过。项目会话 `f8429f09` 先由 Claude 只读运行 `aad33f5f43f5` 出方案，随后执行 `c1` 让 Codex 可写运行 `e0b138f4f40b` 实现并通过测试，执行 `c2` 让 Claude 可写运行 `8875419d7c06` 复核、测试和提交。两次分派均核对了前一轮的附件全文。主分支从 `e0ebd9dda2c64406f61bfe04568ef58d7f4dfc31` 前进到 `5539eec7fe75e0aff51e41f88736450bc310a627`，标题 `Fix synthetic counter addition`。7 次调用，$0.008085704，52.881 秒。
- worktree 会话 `e38bbf4e` 再次验证免确认 agent 指定 project/write 时仍出 `c1`。确认后 Claude 运行 `a252e354f1e7` 在项目目录新开会话，只凭 `Bash(git merge:*)` 成功执行 `git merge --ff-only sebland/t-e38bbf4e`，运行用时 5.244 秒。主分支从 `5539eec7fe75e0aff51e41f88736450bc310a627` 前进到 `191615e308eb5164b4c576685cb1403e542d0dee`，与会话分支的 HEAD 一致，标题 `Seed synthetic worktree merge fixture`。3 次调用，$0.007026096，18.593 秒。
- 最终复验共 10 次模型调用，耗时 73.670 秒，按配置峰时价计 $0.015111800。三次试跑累计 **$0.057844952**，含中止估算，低于 $0.50 上限。最终复验扫描 24 个历史、调用、事件和运行日志文件，未找到真实 key 或本地令牌。全局 CLI 配置 SHA-1 前后一致，服务退出码为 0，34 个跟踪进程全部退出，PID 标记和工具临时记录均已清理。

### 下一步

- 交给 Claude 按卡验收。桌面真实界面由用户按 M7d 任务卡核对。
