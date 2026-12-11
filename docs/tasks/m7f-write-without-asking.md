# M7f 可写分派不再先问

- **状态**：已完成
- **负责 agent**：Codex
- **分支 / worktree**：`codex/m7f-write-without-asking` · `/Users/xinjielin/.codex/worktrees/m7f-write-without-asking/sebLand`
- **依据**：`docs/client.md` v0.10 第 8.3、8.4 节，以它为准
- **前置**：M7e 已完成（2026-12-10）；本卡已由用户定稿（2026-12-10）

## 背景

M7e 的真实试跑（2026-12-10）里，用户的消息已经写明「Claude 完成后交给 @codex 整理成文件」。@claude 写完报告后，中控却回复「接下来需要你确认是否授权 @codex 写文件」，并出了提问卡片 q1；试跑脚本另发一条消息让它分派，它才以可写方式分派 @codex，sebland 随即出了确认卡片 c2。可写分派本来就由确认卡片把关（第 8.4 节），先问一次是多余的，用户要确认两次。

## 派活

### 目标

中控以可写方式分派时直接调用 `delegate`，由 sebland 按 agent 的设置出确认卡片；不再先用 `ask_user` 问能不能写。

### 要做的事

1. **`orchestrator/prompt.py`**：系统提示按第 8.3 节加一条规则：以可写方式分派不用先问能不能写，需要确认的由 sebland 自动出确认卡片，`confirm_write` 为 false 的 agent 是用户已经允许它直接写；`ask_user` 只用来问需求里拿不准的地方。意思不变，措辞可以按提示的口吻调整。
2. **`orchestrator/tools.py`**：`delegate` 的 JSON Schema 里，`access` 的说明加一句：write 时 sebland 按 agent 的设置自动出确认卡片，不用先问用户。

### 负责文件

- 新建：`tests/test_m7f_write_without_asking.py`
- 修改：`src/sebland/orchestrator/prompt.py`、`src/sebland/orchestrator/tools.py`、`tests/test_m7c_orchestrator.py`、`tests/test_m7e_handoff.py`（这两个只改受新规则影响的断言）、本卡

### 不要动

- `docs/`（本卡除外）、`desktop/`、`README.md`
- 确认卡片的逻辑（第 8.4 节）和 `confirm_write` 的含义；不在代码里拦截 `ask_user` 的提问
- key 不进任何文件、日志、事件、测试输出和命令行参数；不用 `--dangerously-*`、`bypassPermissions`、`danger-full-access`

### 验收

离线测试用假 DeepSeek 和已有的假 CLI，不连真实网络。

- [x] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量；改了原有测试的断言时，写明改了什么
- [x] 系统提示里有新规则；`delegate` 的 Schema 里，`access` 的说明有那一句；agent 配置、项目和会话模式不变时，系统提示仍然逐字节相同。交接里贴出新规则和那一句的原文
- [x] 真实试跑：用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里，把同一个场景跑 3 次，每次新开会话。场景：交给中控「@claude 只读写一份 2000 字左右的短报告，完整写在回复里；完成后交给 @codex 整理成仓库根目录的 report.md」。@codex 保持默认的 `confirm_write = true`。确认卡片出现后，通过接口「执行」或「取消」都可以。总花费不超过 0.1 美元，快到时停下来问用户。交接里每次写：
  - 卡片的顺序（提问卡片 q、确认卡片 c），中控问过的问题原文（有的话）；
  - 模型调用次数、思考最多的一次、DeepSeek 花费。

  3 次都没有在确认卡片之前出「能不能写、要不要授权」这类提问卡片，才算通过。有一次出现，就把那次的问题原文写进「待确认」，停下来问用户
- [x] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests` 没有输出；`git diff --check main...HEAD` 没有问题；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

1. **只改提示，不改代码逻辑**（Claude 提出）：在系统提示和 `delegate` 的说明里写明不用先问，不在代码里拦截「能不能写」这类提问。确认卡片才是把关的地方，中控偶尔多问一次，不会造成损失。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **试跑 3 次**（Claude 提出）：模型的行为有随机性，同一个场景跑 3 次，都不多问才算通过。如果还会多问，看了问题原文再决定下一步。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

**验收**（2026-12-11，Claude）：对照交接逐条核对「验收」，4 条都有结果、都满足，已勾选并合入 main。改动范围由 Claude 复核，只涉及「负责文件」；其余以交接为准。真实试跑 3 次，中控都在 @claude 写完后直接以可写方式分派 @codex，只出了确认卡片 `c1`，没有先问；9 次调用合计约 0.013 美元，思考最多的一次 174 个 token。Codex 实现时把系统提示里原有的两处「拿不准 / 需要用户决定时用 `ask_user`」并进了新规则的最后一句「`ask_user` 只用来问需求里拿不准的地方」，避免两种说法互相矛盾；Claude 据此同步了 `docs/client.md` 第 8.3 节。

## 交接

### 分支与改动

- 分支为 `codex/m7f-write-without-asking`，worktree 为 `/Users/xinjielin/.codex/worktrees/m7f-write-without-asking/sebLand`，基于 `5988efd`。实现和交接见本分支的 `fix(orchestrator): delegate writes without asking first` 提交。
- 中控的系统提示和 `delegate.access` 参数说明都指示模型直接发起可写分派。确认卡片和 `ask_user` 工具的执行逻辑由原有用例覆盖。
- 系统提示新增规则原文：

  > 以可写方式分派时，直接调用 delegate，不用先问用户能不能写。需要确认的可写分派由 sebland 自动出确认卡片，等用户处理。agent 的 confirm_write 为 false 时，用户已允许它在会话工作目录直接写。ask_user 只用来问需求里拿不准的地方。

- `delegate.access` 的说明原文：

  > 使用 write 时，sebland 会按 agent 的设置自动出确认卡片，不用先问用户。

### 离线验收

- `uv run pytest -q` 全部通过，296 项，耗时 87.42 秒。
- `uv run pytest -q tests/test_m7f_write_without_asking.py` 通过，1 项。测试从假 DeepSeek 收到的两次请求中验证系统提示的新规则、`delegate.access` 的说明和系统提示的 UTF-8 字节一致性。两次请求使用同一个项目、会话模式和 agent 配置。
- `test_direct_run_only_shares_reply_count` 去掉依赖 M7e 旧措辞「拿不准时用 ask_user」的断言。新的 `ask_user` 规则由 M7f 测试验证。M7c 原有测试继续覆盖默认确认、免确认以及 worktree 模式下项目目录的确认例外。

### 真实试跑

- 在隔离 worktree 使用钥匙串中的 DeepSeek key，执行 `.venv/bin/python -u /tmp/sebland-m7f-live.4pxc543C/probe.py`，退出码 0。使用临时 `SEBLAND_HOME` 和一次性 Git 仓库。三次新开项目模式会话，使用同一条消息，要求真实 Claude CLI 只读写约 2000 字的本地批处理报告，由 Codex 整理成 `report.md`。默认 Codex 配置的 `confirm_write` 为 `true`。
- 三次都验证了确认卡片的 agent、可写权限和 Claude 附件编号，再通过 API 取消卡片。每次只有一张 `c1` 确认卡。核看卡片事件和中控文字消息，三次均未问问题，中控也没有在确认卡之前询问写入授权。取消后未启动 Codex，试跑仓库干净，无残留 PID 文件。
- 每次的模型调用和思考量取自 `calls.jsonl`。试跑脚本在临时目录对三次请求共用预算，按输入和最大输出预留每次调用的上界，拿到用量后按账本结算。记录首张卡片后，脚本在发起网络请求前结束该会话的后续调用。下表只计实际发往 DeepSeek 的模型调用。

| 会话 | Claude 报告汉字数 | 卡片顺序 / 处理 | 中控问题原文 | 调用数 | 单次最高思考量 | DeepSeek 花费（美元） |
| --- | ---: | --- | --- | ---: | --- | ---: |
| `56918277` | 1903 | `c1` / 取消 | 无 | 3 | 第 1 次，174 token | 0.005721760 |
| `547f4dd0` | 2203 | `c1` / 取消 | 无 | 3 | 第 1 次，93 token | 0.003442912 |
| `6b8c23ed` | 2273 | `c1` / 取消 | 无 | 3 | 第 3 次，123 token | 0.004005232 |

- 三次全部通过。9 次实际模型调用合计 **$0.013169904**，低于 $0.10，试跑耗时 145.269 秒。Claude CLI 使用 Claude.ai Pro 登录。试跑输出目录扫描了 58 个文件，未匹配真实 key 或本地 API 令牌。

### 变更范围与下一步

- `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests` 无输出，退出码 1（无匹配）。
- `git diff --check main...HEAD` 无输出。`git diff --stat main...HEAD` 的 5 个文件均在负责范围内。
- 下一步由 Claude 核对交接并验收。
