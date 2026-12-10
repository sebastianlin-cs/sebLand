# M5c 推送流的开销

- **状态**：草稿（用户确认后改为待开始）
- **负责 agent**：Codex（独立开发会话）
- **分支 / worktree**：`codex/m5c-stream-cost` · `/Users/xinjielin/.codex/worktrees/m5c-stream-cost/sebLand`
- **依据**：`docs/client.md` v0.5 第 9.5 节（实时推送），以及第 9.3 节里 `Thread.status` 和会话关联任务的规则；M5a 卡里 Claude 审核的建议 1（`docs/tasks/m5a-serve.md`）
- **前置**：M5a 已合入 main（已满足）；`docs/client.md` v0.5 合入 main。负责文件与 M5b 不重叠，可以同时进行

## 派活

### 目标

推送流每 0.2 秒检查一次，让每次检查只看新增的内容，开销不再随会话历史变长。推送的内容和时机不变：新事件、`task.update`、`thread.status`、`notify` 照常及时送到。

### 现状

M5a 每次检查时：

- **会话流**（`serve.py` 的 `thread_stream`）：调 `active(thread)`，把这个会话每个运行的 run.json 都读一遍；又调 `task_summaries(thread)`，把整个 `events.jsonl` 从头解析一遍，只为找出 `task.created`。
- **`/api/stream`**（`global_stream` → `_stream_state`）：对每个项目的每个会话都这样做一遍。

M5a 审核时的实测：临时 `SEBLAND_HOME`，每个会话的 `events.jsonl` 有 2 万条 `text.delta`，约 7.6 MB。

- 1 个会话时，会话流每次检查要 35 毫秒。
- 10 个会话时，`/api/stream` 每次检查要 357 毫秒，比检查间隔还长。

桌面端会一直开着 `/api/stream`，所以会一直占满一个 CPU 核。

### 实现要点

下面是建议的做法，可以调整：

- **读到的位置**：每个会话记住上次读到的位置。每次检查先看 `events.jsonl` 的长度，变长了才从上次的位置往后读（用 `chat.store.events(thread, cursor)`）；变短了（不应出现）就从头重建。
- **两份集合**：从新读到的事件里维护：
  - 会话关联的任务（来自 `task.created`）；
  - 还没有终态的运行：有 queued 或 running 的 `run.status`，但还没有 done、failed、stopped。
- **运行状态**：每次检查只对还没有终态的运行调 `runner.read_run`。它会顺带把 runner 意外退出的运行记为 failed，并补写终态事件（M5a 的行为）；补写的事件，下一次检查就能读到。
- **任务状态**：每个关联任务先看 `state.json` 的修改时间和大小，变了才重读。状态为 running 的任务，每次检查都要看任务锁，因为「中断」取决于锁，不取决于文件内容。
- **会话列表**：`/api/stream` 每次检查列一次项目和会话的目录（只列目录，不读文件）。发现新会话就加入，消失的就去掉。
- **缓存**：放在服务进程里。`ThreadingHTTPServer` 为每条连接开一个线程，几条连接共用一份缓存时要加锁；每条连接各用一份也可以。
- **不变的部分**：推送的内容、帧的格式、补发、心跳都按第 9.5 节，不变。`GET /api/threads` 等接口里的 `status` 照旧计算即可，能复用缓存更好。

### 负责文件

- `src/sebland/serve.py`
- `src/sebland/chat/service.py`：只改状态、任务摘要和推送用到的部分；`message()`、提交、项目和 agent 的操作都不改
- 新模块可以放在 `src/sebland/chat/` 下（例如 `watch.py`）。在交接里写明，由 Claude 在合并时补进架构第 4 节
- `tests/test_m5c_*.py`（新建）：fixture 写在自己的测试文件里
- 本卡：状态、待确认、交接

### 不要动

- `src/sebland/chat/` 下的 `runner.py`、`claude.py`、`codex.py`、`agents.py`、`store.py`、`context.py`、`git.py`：只调用，不改（M5b 在改其中几个）
- 已有的测试、`tests/conftest.py`、`tests/fakes/`（M5b 在改）
- `README.md`、`docs/architecture.md`（M5b 在改）；`docs/client.md`
- `desktop/`、`pyproject.toml`
- `~/.sebland`、`~/.claude`、`~/.codex`

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 75 秒；没有遗留进程。`git diff main...HEAD -- tests/` 只有新增的文件
- [ ] 有测试证明开销不随历史增长：准备一个有 2 万条事件、200 个已结束运行的会话，第一次检查之后，没有新事件时的检查既不读 `events.jsonl` 的内容，也不读已结束运行的 run.json（例如数打开文件的次数）。会话流和 `/api/stream` 都要测
- [ ] 推送照常：
  - 新事件 1 秒内出现在会话流里；
  - 对 runner 发 `kill -9` 后，开着的流 1 秒内收到 failed 的终态 `run.status` 和变化后的 `thread.status`；
  - 关联任务的状态变化（包括中断）推 `task.update`，`/api/stream` 推 `thread.status` 和 `notify`；
  - 新建的会话会出现在 `/api/stream` 里。
- [ ] 交接里记下实测：1 个和 10 个会话（每个 2 万条事件）时，会话流和 `/api/stream` 每次检查的耗时，包括改之前（M5a：35 毫秒、357 毫秒）和改之后。改之后都在 5 毫秒以内
- [ ] `git diff --stat main...HEAD` 只涉及负责文件

## 待确认

（执行中有新问题写在这里）

## 交接

（完成后填写：分支、worktree 和提交；改动；验证和实测；未完成 / 下一步）
