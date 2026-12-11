# M7b 中控分派的运行

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7b-orchestrated-runs` · `/Users/xinjielin/.codex/worktrees/m7b-orchestrated-runs/sebLand`
- **依据**：`docs/client.md` v0.8 第 5、6.3、7.1、9.3、9.4、9.6 节，以它为准
- **前置**：本卡和 `docs/client.md` v0.8 已由用户定稿并合入 main（已满足）。可以和 M7a、M7d 同时进行

## 派活

### 目标

为中控准备好「中控分派的运行」：按指定的权限和工作目录起运行；输入换成中控的指令加附件；不前移 agent 的游标。可写运行都记下 `Run.git`；agent 配置多一个 `confirm_write`。做完以后，M7c 只要调用这里的函数。本卡不涉及 DeepSeek，也不加 HTTP 路由。

### 要做的事

1. **建运行**：`Store.create_run` 加几个仅限关键字的参数。不带这些参数时，行为与现在相同：
   - `access: str | None = None`：省略时用 agent 的配置；给了就不能高于配置（read 低于 write），否则抛 `Problem(422, …)`；
   - `origin: str = "user"`：`"user"` 或 `"orchestrator"`。写进 `run.json`，queued 的 `run.status` 也带上它（第 9.4 节）；
   - `prompt: str | None = None`：给了就原样作为这次的完整输入，不用 `compose()`；
   - `fresh: bool = False`：新开 CLI 会话，结果不记进 `thread.json`（第 7.1 节的 `workdir: "project"`）；
   - 新建的运行，`run.json` 都带 `origin` 和 `git`（先是 null）。
2. **runner**：
   - 构造 CLI 参数时用运行的 `access`（例如传 `{**agent, "access": run["access"]}`），这样可写的 agent 也能以只读方式运行：Claude 用 `plan`、不带 `--allowedTools`；Codex 用 `read-only` 沙箱。
   - 有 `prompt` 时，`prompt.md` 就是它，不前移 `agents.<名字>.seen`。如果这次新开了 CLI 会话（第一次用、被重置或配置变了），`seen` 记为 `"0"`，这样以后你直接 @ 它时，会补上全部对话（第 6.3 节）。
   - `fresh` 时：不读也不写 `thread.json` 里这个 agent 的 `session`、`seen`、`usage_base`、`config_hash`；Codex 的用量基线按 0 计；不发「这次新开会话」的提示。
   - 可写运行：开始时记下 `branch`（分离 HEAD 时为 null）和 `head_before`；结束时，包括失败和停止，记下 `head_after` 和 `commits`。`commits` 是 `head_before..head_after` 之间的提交，新的在前，最多 20 个，每个是 `{sha, subject}`。这些写进 `run.json` 的 `git`，也放进终态 `run.status` 的 data（第 7.1、9.3 节）。工作目录不是 git 仓库、或者还没有任何提交时，`git` 为 null；只读运行的 `git` 也是 null。git 命令出错不能让运行失败：`git` 记为 null，并在 `stderr.log` 里留一行原因。
3. **`chat/context.py`**：
   - `compose()` 把 `message.orchestrator` 记作「[中控] …」。过长时与 agent 的回复一样截断，注明全文在中控的历史里（`orchestrator/history.jsonl`）。
   - 新增 `orchestrated_prompt(thread, instructions, attach) -> str`：按第 6.3 节拼出中控分派的输入。附件按顺序排：运行附 `reply.md` 的全文、改动的文件和提交，消息附原文。总长 2 万字符：指令完整保留，附件依次放入，放不下的截断，并注明全文的位置（运行是 `runs/<rid>/reply.md`）。
   - 新增 `resolve_attachment(thread, ref) -> dict`：校验一个编号（`m<游标>` 或运行 id），返回附件的内容。编号不存在、运行不在这个会话、运行还没结束、游标处不是你发的消息时，抛 `Problem(422, …)`，写清是哪个编号、为什么。M7c 的 `delegate` 用它做校验。
4. **agent 配置**（`chat/agents.py`）：`agent.toml` 加 `confirm_write`，布尔，默认 true，出现在 Agent 对象里（第 9.3 节）。新建、修改 agent 的接口可以带它，类型不对时 422。默认的两个 agent 不写这一项，按 true 处理。
5. **假 CLI**：按需要扩展 `tests/fakes/fake_claude_chat.py`、`tests/fakes/fake_codex_app_server.py`，例如按环境变量在工作目录里写文件、提交，记下收到的参数和输入。

### 负责文件

- 修改：`src/sebland/chat/store.py`、`src/sebland/chat/runner.py`、`src/sebland/chat/context.py`、`src/sebland/chat/agents.py`、`src/sebland/chat/git.py`；确有需要时 `src/sebland/chat/claude.py`、`src/sebland/chat/codex.py`；`tests/fakes/fake_claude_chat.py`、`tests/fakes/fake_codex_app_server.py`、`tests/conftest.py`（只加 fixture）；本卡
- 新建：`tests/test_m7b_runs.py`

### 不要动

- `src/sebland/orchestrator/`、`src/sebland/config.py`、`README.md`：属于 M7a
- `src/sebland/serve.py`、`src/sebland/cli.py`、`src/sebland/chat/service.py`、`src/sebland/chat/watch.py`：属于 M7c；`desktop/`：属于 M7d
- 已有运行的行为：不带新参数时，`run.json`、事件和 `thread.json` 与现在相同，只多 `origin`、`git` 两个字段
- 不用 `--dangerously-*`、`bypassPermissions`、`danger-full-access`

### 验收

- [x] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [x] 权限：可写的 Claude agent 以 `access="read"` 起运行，假 CLI 收到 `--permission-mode plan`，没有 `--allowedTools`；可写的 Codex agent 以 read 起运行，假 App Server 收到 `read-only` 沙箱；只读的 agent 要求 write 时 422
- [x] 输入与游标：
  - 带 `prompt` 的运行，`prompt.md` 与给定的文本逐字节相同；
  - 运行前后，`thread.json` 里这个 agent 的 `seen` 不变，Claude、Codex 各一例；
  - 之后直接 @ 它，`prompt.md` 补上的内容包括这期间你的消息和「[中控] …」；
  - agent 在会话里第一次运行就是中控分派的，结束后 `seen` 为 `"0"`
- [x] `fresh`：worktree 会话里，在项目目录起可写运行，`run.json` 的 `workdir` 是项目路径，CLI 新开会话，`thread.json` 的 `agents` 前后相同。它拿的是项目目录的写锁：另一个项目目录模式的会话同时有可写运行时，后起的那个排队，两个运行的 running 时段不重叠
- [x] `Run.git`：
  - 假 Claude 在可写运行里提交 2 次：`branch`、`head_before`、`head_after` 正确，`commits` 两项、新的在前、`subject` 正确；终态 `run.status` 的 data 里有同样的 `git`；
  - 没有提交时，`commits` 为空，前后 HEAD 相同；提交 25 次时只记 20 个；
  - 非 git 目录、只读运行时，`git` 为 null；
  - 运行失败、被停止时也记 `git`
- [x] 附件：`orchestrated_prompt` 的格式与第 6.3 节的示例一致（顺序、运行回复的全文、改动的文件和提交、消息原文）；超过 2 万字符时，指令完整，附件截断并注明全文位置。`resolve_attachment` 对不存在的编号、别的会话的运行、还没结束的运行、指向 agent 回复的游标，各报 422
- [x] `[中控]`：事件里有 `message.orchestrator` 时，`compose()` 的输出里是「[中控] …」
- [x] `confirm_write`：默认 true；`PUT /api/agents/{name}` 设为 false 后，`GET` 能读到，`agent.toml` 里有这一项，`config_hash` 变了；设为 `"no"` 时 422
- [x] 旧行为不变：不带新参数的运行，`run.json` 只多 `origin: "user"` 和 `git`。`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

Claude 提出的设计：

1. **合并在项目目录里另起运行，可写运行记下 `Run.git`**（答复 M7-0 卡「待确认」第 8 条）：见 `docs/client.md` v0.8 第 7.1 节。另一种做法是让 agent 在 worktree 里用 `git -C <项目目录> merge`，但要在 agent 的配置里写项目的绝对路径，而且这个运行不拿项目目录的写锁（G2），所以不选。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **`confirm_write` 放在 `agent.toml` 里**：改它会改变配置哈希，下一次 @ 这个 agent 会新开 CLI 会话。这个开关很少改，可以接受。如果不想这样，可以挪到 sebland 自己的配置里，代价是多一份配置。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-10，Claude）：对照交接逐条核对「验收」，9 条都有结果、都满足，已勾选并合入 main。M7a、M7d 先合入了 main，本分支按规则交回 Codex：Codex 把 main 合进分支（`ba93cfe`，没有冲突）并重跑，265 个测试全部通过，之后快进合并。改动范围、合并提交里没有手工改动，由 Claude 复核；其余以交接为准。

## 交接

- **分支与提交**　`codex/m7b-orchestrated-runs`，worktree 位于 `/Users/xinjielin/.codex/worktrees/m7b-orchestrated-runs/sebLand`。实现提交为 `f2fda42`，起始基线为 `5b8a099`。合并提交 `ba93cfe` 纳入了 `main` 的 `ac73695`，合并无冲突。
- **改动**　`Store.create_run` 受理实际权限、来源、完整输入和 `fresh`。runner 沿用实际目录的写锁，保存 Git 结果，并把已提交的文件计入 `changed_files`。`orchestrated_prompt(thread, instructions, attach)` 接收按顺序排列的附件编号，复用 `resolve_attachment(thread, ref)` 读取、校验。旧客户端更新 agent 时若省略 `confirm_write`，保留已经保存的值。

### 验证

#### 全量测试

- 合入 `main` 后，在 M7b worktree 重跑 `uv run pytest -q`，**265 项全部通过**，用时 77.89 秒。
- 合并前的全量测试通过 213 项，用时 76.32 秒，包含原有 195 项和 M7b 新增 18 项。专项命令 `uv run pytest -q tests/test_m7b_runs.py` 也单独通过 18 项。

#### 权限

- `uv run pytest -q tests/test_m7b_runs.py` 中的 `test_read_override_prompt_and_seen` 和 `test_read_agent_cannot_request_write` 验证 Claude 收到 `--permission-mode plan` 且没有 `--allowedTools`，Codex 续接请求使用 `read-only`，只读 agent 要求 write 返回 422。

#### 输入与游标

- 同一专项命令中的 `test_read_override_prompt_and_seen` 在 Claude、Codex 各验证了带 CRLF 的 `prompt.md` 逐字节一致，续接的 `seen` 保持原值，之后直接 @ 补上用户消息和中控回复。首次或重置后分派时 `seen` 为 `"0"`，同时覆盖了显式空输入。

#### fresh 与项目目录锁

- 同一专项命令中的 `test_fresh_uses_project_lock_and_keeps_codex_state` 在 worktree 会话中，把可写运行的实际目录设为项目路径。假 Codex 新开线程、从零计算用量、无新开提示，`thread.json` 的 `agents` 前后相同。另一个会话在项目目录的可写运行先排队，前一个运行结束后才进入 running。

#### Run.git

- 同一专项命令中的 `test_run_git_records_writes_at_every_exit` 对照真实临时仓库检查分支、前后 HEAD、提交 SHA 和标题，覆盖 0、2、25 次提交。25 次只保留最新的 20 次。终态事件与 `run.json` 一致，失败、停止、runner 被杀死后的恢复均有记录，也覆盖了分离 HEAD 和已提交的改动文件仍列出的情况。
- `test_project_without_head_has_null_git` 验证非 Git 目录和没有提交的仓库均为 null。只读例也为 null。`test_git_error_does_not_fail_chat` 分别模拟开始和结束时读取 Git 失败，运行仍完成，写入一行 stderr 诊断。

#### 附件

- 同一专项命令中的 `test_attachments_format_truncation_and_validation` 验证第 6.3 节的格式、顺序、完整回复、文件与提交、消息原文。超过 2 万字符时指令完整，截断注明全文位置。不存在的编号、其他会话的运行、未结束的运行和回复游标均返回带原因的 422，也覆盖了失败运行缺少回复的提示。

#### 中控回复

- 同一专项命令中的 `test_compose_orchestrator_history` 验证 `[中控]` 和截断时指向 `orchestrator/history.jsonl` 的提示。

#### confirm_write

- 同一专项命令中的 `test_confirm_write_http_and_toml` 通过现有 `PUT /api/agents/{name}` 设置 false，通过 `GET /api/agents` 读回。两个默认 agent 的 TOML 不写该项，读取结果为 true。修改后 TOML 保存 false 且配置哈希变化，非布尔值返回 422。旧客户端省略该字段时保留已保存的值。

#### 普通运行及改动范围

- 同一专项命令中的 `test_ordinary_and_legacy_run_shape` 核对普通运行仅新增 `origin: "user"` 和 `git`。旧运行读取时补默认值，磁盘上的原记录无需迁移。
- 合入 `main` 后，`git diff --stat main...HEAD` 仍只列出本卡负责的 8 个文件。`git diff --check main...HEAD` 无格式错误。

### 实测结论与下一步

- 验收使用假 Claude、假 Codex App Server、真实临时 Git 仓库和本地 HTTP 服务。
- 交给 Claude 按卡验收。M7c 合入前的真实代理与快进合并联调按其任务卡进行。
