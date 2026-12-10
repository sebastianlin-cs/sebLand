# M5c 推送流的开销

- **状态**：已完成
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

- [x] `uv run pytest` 全部通过，耗时少于 75 秒；没有遗留进程。`git diff main...HEAD -- tests/` 只有新增的文件
- [x] 有测试证明开销不随历史增长：准备一个有 2 万条事件、200 个已结束运行的会话，第一次检查之后，没有新事件时的检查既不读 `events.jsonl` 的内容，也不读已结束运行的 run.json（例如数打开文件的次数）。会话流和 `/api/stream` 都要测
- [x] 推送照常：
  - 新事件 1 秒内出现在会话流里；
  - 对 runner 发 `kill -9` 后，开着的流 1 秒内收到 failed 的终态 `run.status` 和变化后的 `thread.status`；
  - 关联任务的状态变化（包括中断）推 `task.update`，`/api/stream` 推 `thread.status` 和 `notify`；
  - 新建的会话会出现在 `/api/stream` 里。
- [x] 交接里记下实测：1 个和 10 个会话（每个 2 万条事件）时，会话流和 `/api/stream` 每次检查的耗时，包括改之前（M5a：35 毫秒、357 毫秒）和改之后。改之后都在 5 毫秒以内
- [x] `git diff --stat main...HEAD` 只涉及负责文件

## 待确认

### Claude 审核 `codex/m5c-stream-cost`（2026-12-10，审核时 HEAD 为 `a6f884a`）

`codex/m5c-stream-cost` 从 `384cb13` 开始，用一个提交 `a6f884a` 完成，只涉及 `serve.py`、新模块 `chat/watch.py`、新测试和本卡。

- 在 worktree 里 `uv run pytest` 183 项通过（52.9 秒），没有遗留进程。与 M5b 一起合入 main 后重跑：195 项通过（64.5 秒）。
- Claude 用 M5a 审核时的数据重新计时：每个会话 2 万条 `text.delta`，另加 200 个已结束的运行；直接调用 `ThreadWatch`，不含 HTTP 和等待间隔。第一次读取之后，`/api/stream` 每次检查的中位数在 1 个会话时为 0.038 毫秒，10 个会话时为 0.104 毫秒，最大 0.242 毫秒。M5a 审核时，1 个会话的会话流每次要 35 毫秒，10 个会话的 `/api/stream` 每次要 357 毫秒。与交接的实测一致。
- 对照第 9.5 节看了代码：
  - 每条连接为每个会话记住读到的位置，只在 `events.jsonl` 变长时往后读；文件被替换或变短时从头重建。
  - 只对还没有终态的运行调 `read_run`，所以 runner 意外退出的运行照样会被补记为 failed；运行结束的通知不会重复发。
  - 任务的 `state.json` 没变就不重读；运行中的任务每次检查都看任务锁，「中断」照样能推送。
  - 推送的帧、补发、心跳都没有变。

**必须改**：无。

**建议**（低优先级，M5a 起就有，不是本卡引入的）：为了判断「中断」，推送流每次检查都会对运行中的任务短暂拿一下任务锁，拿不到就算正常运行。后台 runner 拿锁时会在 1 秒内重试，不受影响。但 `taskops.start` 只试一次，恰好撞上时会报「任务正在运行」：桌面上点「继续」，或者回答、批准、重试之后接着启动 runner，会返回 409；命令行的 `sebland run` 也一样。推送流每次拿锁的时间很短，撞上的概率很小，失败后再点一次即可。以后改到这里时，让 `taskops.start` 像 `_run_internal` 一样短暂重试。

**架构文档**：按交接的请求，Claude 在合并时把 `chat/watch.py` 补进了 `docs/architecture.md` 第 4 节。

**结论**：通过。用户 2026-12-10 决定合入，合并提交 `b9bee23`，没有推送。

## 交接

- 分支 `codex/m5c-stream-cost`，worktree `/Users/xinjielin/.codex/worktrees/m5c-stream-cost/sebLand`。
- 提交 `perf: make SSE polling incremental`，本交接随实现一起提交。

### 实现

- `src/sebland/chat/watch.py` 为每条 SSE 连接维护独立的会话缓存。初次建立索引后，从最后一条完整事件的字节游标增量读取。日志缩短或被替换时重建索引，会话流继续保持已发游标单调递增。
- 轮询只用 `runner.read_run` 检查事件中还没有终态的运行。全局流合并先读到 `run.json` 终态和随后读到终态事件两种情况，每次运行只发一次通知。
- 关联任务缓存摘要，`state.json` 的文件指纹改变时重读。运行中的任务每轮检查任务锁，即使状态文件没写入也能推送「中断」。全局流每轮枚举项目和会话目录，发现新增会话，清除已删除会话的缓存。
- 会话补发沿用 `LocalService.history()`。若 runner 恰在写入 `finishing.json` 后退出，原有恢复代码可能为防止重复终态再扫描一次事件日志。

### 验证

- `uv run pytest` 全部通过，183 项，耗时 51.75 秒。测试结束后用 `ps` 检查，未发现遗留的 sebland 进程、假 CLI 或测试进程。分支差异仅涉及负责文件，`tests/` 下只有新增的 `tests/test_m5c_stream_cost.py`。
- 两个真实 HTTP SSE 端点各用含 20,000 条事件、200 个已结束运行的会话验证。启动后连续三轮打开 `events.jsonl`、`run.json`、`thread.json` 和未改动的 `state.json` 均为 0 次。
- 使用真实后台 runner 和假 Claude 验证新事件在 1 秒内送达。向 runner 发送 `SIGKILL` 后，打开的会话流和全局流在 1 秒内收到 `failed`、`thread.status` 和失败通知，子进程已清理。
- 实测仅释放任务锁即可收到 `interrupted` 变化，进入 `waiting_user` 时收到完整的 `task.update`、全局 `thread.status` 和 `notify`；全局流也能发现通过 API 新建的会话。另验证了终态通知去重和日志截短后的索引重建。

### 轮询实测

临时 `SEBLAND_HOME`，每个会话 20,000 条 `text.delta`，共 7,600,000 字节。每组预热后测 25 次稳态轮询，排除等待间隔和 HTTP 传输。M5a 原审核记录的单会话流为 35 毫秒，10 会话全局流为 357 毫秒。下表用同一脚本复测 `main`（`384cb13`）与本分支。

| 会话数 | 会话流改前中位数 | 会话流改后中位数 | 全局流改前中位数 | 全局流改后中位数 |
| --- | ---: | ---: | ---: | ---: |
| 1 | 31.496 ms | 0.006 ms | 31.323 ms | 0.049 ms |
| 10 | 31.159 ms | 0.006 ms | 314.090 ms | 0.161 ms |

改后四组单次最大值为 0.234 毫秒，低于 5 毫秒的验收阈值。

### 下一步

交由用户验收。合并时请 Claude 在 `docs/architecture.md` 第 4 节补记 `chat/watch.py` 和它的依赖关系。
