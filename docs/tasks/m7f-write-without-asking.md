# M7f 可写分派不再先问

- **状态**：待开始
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

- [ ] `uv run pytest -q` 全部通过（包括原有的测试），交接里写通过的数量；改了原有测试的断言时，写明改了什么
- [ ] 系统提示里有新规则；`delegate` 的 Schema 里，`access` 的说明有那一句；agent 配置、项目和会话模式不变时，系统提示仍然逐字节相同。交接里贴出新规则和那一句的原文
- [ ] 真实试跑：用钥匙串里的真 key 和真实的 CLI，在临时的 `SEBLAND_HOME` 和一次性仓库里，把同一个场景跑 3 次，每次新开会话。场景：交给中控「@claude 只读写一份 2000 字左右的短报告，完整写在回复里；完成后交给 @codex 整理成仓库根目录的 report.md」。@codex 保持默认的 `confirm_write = true`。确认卡片出现后，通过接口「执行」或「取消」都可以。总花费不超过 0.1 美元，快到时停下来问用户。交接里每次写：
  - 卡片的顺序（提问卡片 q、确认卡片 c），中控问过的问题原文（有的话）；
  - 模型调用次数、思考最多的一次、DeepSeek 花费。

  3 次都没有在确认卡片之前出「能不能写、要不要授权」这类提问卡片，才算通过。有一次出现，就把那次的问题原文写进「待确认」，停下来问用户
- [ ] `grep -rEn 'sk-[A-Za-z0-9]{8,}' src tests` 没有输出；`git diff --check main...HEAD` 没有问题；`git diff --stat main...HEAD` 只涉及「负责文件」

## 待确认

1. **只改提示，不改代码逻辑**（Claude 提出）：在系统提示和 `delegate` 的说明里写明不用先问，不在代码里拦截「能不能写」这类提问。确认卡片才是把关的地方，中控偶尔多问一次，不会造成损失。
   - **答复**（2026-12-10）：用户定稿本卡时同意。
2. **试跑 3 次**（Claude 提出）：模型的行为有随机性，同一个场景跑 3 次，都不多问才算通过。如果还会多问，看了问题原文再决定下一步。
   - **答复**（2026-12-10）：用户定稿本卡时同意。

## 交接

<!-- 完成时由 Codex 填写 -->

- **分支与提交**：
- **改动**：
- **验证**：<!-- 按「验收」逐条写：实际运行的命令和结果要点；没运行的写明原因。验收只看这里，不重跑 -->
- **〔实测〕结论**：
- **未完成 / 下一步**：
