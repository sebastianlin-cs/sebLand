# M7b 中控分派的运行

- **状态**：待开始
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

- [ ] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量
- [ ] 权限：可写的 Claude agent 以 `access="read"` 起运行，假 CLI 收到 `--permission-mode plan`，没有 `--allowedTools`；可写的 Codex agent 以 read 起运行，假 App Server 收到 `read-only` 沙箱；只读的 agent 要求 write 时 422
- [ ] 输入与游标：
  - 带 `prompt` 的运行，`prompt.md` 与给定的文本逐字节相同；
  - 运行前后，`thread.json` 里这个 agent 的 `seen` 不变，Claude、Codex 各一例；
  - 之后直接 @ 它，`prompt.md` 补上的内容包括这期间你的消息和「[中控] …」；
  - agent 在会话里第一次运行就是中控分派的，结束后 `seen` 为 `"0"`
- [ ] `fresh`：worktree 会话里，在项目目录起可写运行，`run.json` 的 `workdir` 是项目路径，CLI 新开会话，`thread.json` 的 `agents` 前后相同。它拿的是项目目录的写锁：另一个项目目录模式的会话同时有可写运行时，后起的那个排队，两个运行的 running 时段不重叠
- [ ] `Run.git`：
  - 假 Claude 在可写运行里提交 2 次：`branch`、`head_before`、`head_after` 正确，`commits` 两项、新的在前、`subject` 正确；终态 `run.status` 的 data 里有同样的 `git`；
  - 没有提交时，`commits` 为空，前后 HEAD 相同；提交 25 次时只记 20 个；
  - 非 git 目录、只读运行时，`git` 为 null；
  - 运行失败、被停止时也记 `git`
- [ ] 附件：`orchestrated_prompt` 的格式与第 6.3 节的示例一致（顺序、运行回复的全文、改动的文件和提交、消息原文）；超过 2 万字符时，指令完整，附件截断并注明全文位置。`resolve_attachment` 对不存在的编号、别的会话的运行、还没结束的运行、指向 agent 回复的游标，各报 422
- [ ] `[中控]`：事件里有 `message.orchestrator` 时，`compose()` 的输出里是「[中控] …」
- [ ] `confirm_write`：默认 true；`PUT /api/agents/{name}` 设为 false 后，`GET` 能读到，`agent.toml` 里有这一项，`config_hash` 变了；设为 `"no"` 时 422
- [ ] 旧行为不变：不带新参数的运行，`run.json` 只多 `origin: "user"` 和 `git`。`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

Claude 提出的设计：

1. **合并在项目目录里另起运行，可写运行记下 `Run.git`**（答复 M7-0 卡「待确认」第 8 条）：见 `docs/client.md` v0.8 第 7.1 节。另一种做法是让 agent 在 worktree 里用 `git -C <项目目录> merge`，但要在 agent 的配置里写项目的绝对路径，而且这个运行不拿项目目录的写锁（G2），所以不选。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **`confirm_write` 放在 `agent.toml` 里**：改它会改变配置哈希，下一次 @ 这个 agent 会新开 CLI 会话。这个开关很少改，可以接受。如果不想这样，可以挪到 sebland 自己的配置里，代价是多一份配置。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

## 交接

<!-- 完成时由 agent 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **实测结论**：
- **未完成 / 下一步**：
