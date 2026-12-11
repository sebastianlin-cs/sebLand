# M7c 中控循环与接口

- **状态**：待开始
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

- [ ] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [ ] 分配：中控启用时，`to` 为空、或者为 `["claude", "codex"]`，都交给中控：202 带 `"orchestrator": true`，`message.user` 带 `orchestrator: true` 和 `targets`，没有起运行；`["claude"]` 直接起运行。没启用时，`to` 为空返回 422，其他与 M5 相同
- [ ] 完整流程，一个测试按脚本走：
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
- [ ] 卡片：
  - 「修改」后，运行用的是改过的指令；
  - 「取消」带原因后中控被唤醒，输入里有这个原因；
  - `ask_user` 出提问卡片，「回答」后中控被唤醒，输入里有回答；
  - 处理过的卡片再处理返回 409；执行前的校验不通过（例如 agent 的权限已经改成只读）时返回 409，卡片还在
- [ ] `delegate` 的校验：
  - 权限高于配置、编号不存在、运行没结束、附件超过 5 个、指令超过 8000 字符、参数不是合法 JSON，各返回 `{"error"}`，都没有起运行；
  - `confirm_write = false` 的 agent，直接起可写运行；
  - worktree 会话里 `workdir: "project"` 的可写运行，即使 `confirm_write = false` 也出确认卡片；执行后，运行的 `workdir` 是项目目录
- [ ] 一个进程：同时唤醒两次，只有一个进程调用模型；处理中途到的新消息，在同一个进程里处理掉（断言它出现在下一次请求里），没有遗漏
- [ ] 停止：在假服务停顿时停止。断言：
  - 进程退出，状态为 stopped；
  - 在等的卡片被取消，`orchestrator.resolve` 的 reason 为「停止了中控」；
  - 这次调用按估算记了用量；
  - 之后它分派的运行结束时，不再唤醒它；
  - 再发给中控的消息让它继续，输入里有期间结束的运行
- [ ] 花费与上限：`cost_usd` 达到上限后不再调用模型，状态为 idle 并带 `error`；改大上限后再发消息，能继续
- [ ] 出错与修复：
  - 401 时这一轮结束，`error` 里没有假服务返回的原文，也没有 key；
  - 流中途断开时，自动重试一次；
  - `finish_reason` 为 length 时，不执行工具，回复不进历史；
  - 在执行工具时杀掉进程，下一轮按第 8.2 节补上工具结果（已经建了运行的，补运行编号；没建的，补 error），之后的请求假服务能正常接收；
  - 状态停在 thinking、进程已经不在时，读会话得到 idle 和「中控进程意外退出」；
  - 一轮调用 20 次后停下并提示
- [ ] 输入与提示：
  - 系统提示里有 agent 列表，以及按 `allowed_tools` 算出的能否提交、合并（Codex 一律不能）；
  - agent 回复的每一行以「> 」开头，单条超过 4000 字符时截断并注明；
  - 对没结束的运行，`run_status` 带 `note`
- [ ] 状态与通知：中控 thinking 时会话为 running，有卡片时为 waiting；出卡片和一轮结束时，`/api/stream` 发 `notify`。没有 key 时，`GET /api/orchestrator` 的 `ready` 为 false，`problem` 里有设置方法，响应里没有 key
- [ ] 真实试跑：Codex 用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里做。总花费不超过 0.5 美元，快到时停下来问用户。
  1. 项目目录模式：交给中控「@claude 出方案，@codex 实现，@claude 验收并提交」，过程中通过接口处理确认卡片。交接里写每一轮的分派、卡片、`Run.git` 的提交、`orchestrator.usage` 的合计和耗时；
  2. worktree 模式：让中控把会话分支合并进 main。确认用的是 `workdir: "project"`，项目目录里的 agent 只有 `Bash(git merge:*)` 就能合并，`Run.git` 记下 main 在合并前后的 HEAD；
  3. `calls.jsonl`、`history.jsonl` 里都搜不到 key；全局配置的 SHA-1 前后一致；没有遗留的进程
- [ ] `README.md` 只写实际跑过的命令；`grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests README.md` 没有输出；`git diff --stat main...HEAD` 只涉及「负责文件」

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

## 交接

<!-- 完成时由 agent 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **实测结论**：
- **未完成 / 下一步**：
