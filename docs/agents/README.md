# Agent 角色

共同规则在根目录的 `AGENTS.md`，所有 agent 都要遵守。在此之上，每个 agent 可以有一份自己的**角色文件**，写明它在本项目里负责什么、能改哪些文件、不做什么。

## 名单

| Agent | 角色 | 角色文件 | 加载方式 | 状态 |
| --- | --- | --- | --- | --- |
| Claude Code | 原技术方案与验收 | [claude.role.md](claude.role.md) | `CLAUDE.md` 自动导入 | 已停用 |
| Gemini CLI | 前端（具体范围待定） | [gemini.role.md](gemini.role.md) | `GEMINI.md` 自动导入 | 预留 |
| Codex | 主会话统筹产品、架构、派活、验收与本地合并，子代理按卡执行 | — | `AGENTS.md` | 启用 |
| 其他读取 `AGENTS.md` 的工具 | 无固定角色，按任务卡执行（写代码、测试、实测） | — | — | 通用 |

## 规则

- **只读自己的角色文件。** 每个 agent 启动后只需要 `AGENTS.md` 和自己的角色文件；不读、不改其他 agent 的角色文件。本名单可以读，用来了解谁负责什么。
- **未指定分工的工具按通用角色工作。** 只做任务卡分配的事，不主动承担设计、前端等已有负责人的工作。
- **角色划定范围，任务卡划定这一次。** 任务卡的「负责文件」应当落在该 agent 的角色范围内。两者冲突时，停下来在卡上的「待确认」里提出。
- **状态为「预留」的角色还不能派活。** 启用前由用户补全角色文件。
- 角色文件由用户决定；agent 可以起草修改建议，但不要自行修改自己或他人的角色文件。

## 接入一个新 agent

1. 复制 [`_template.role.md`](_template.role.md)，命名为 `<agent 名>.role.md`，填写内容，状态先写「预留」。
2. 让该 agent 启动时自动加载两份文件：`AGENTS.md` 和它的角色文件。
   - **工具有自己的入口文件、并支持 `@` 导入**（例如 Claude Code 的 `CLAUDE.md`、Gemini CLI 的 `GEMINI.md`）：入口文件写两行，`@AGENTS.md` 和 `@docs/agents/<agent 名>.role.md`。
   - **工具只读 `AGENTS.md`**（例如 Codex）：`AGENTS.md` 是所有 agent 共用的，不能写入某个 agent 的角色。可以在启动该工具时指定额外的指令文件（如果工具支持），或者在派活时说「先读 `docs/agents/<agent 名>.role.md`」。
3. 在上面的名单中加一行，在根目录 `README.md` 的「Agent 入口」表中更新入口方式。
4. 首次会话时问它「你加载了哪些规则文件？你的角色是什么？」，确认加载正确后再把状态改为「启用」。

## 命名

角色文件统一用 `<agent 名>.role.md`，不要命名为 `claude.md`、`gemini.md`、`agents.md` 这类名字。macOS 的文件名不区分大小写，这些名字会被对应工具当成子目录里的 `CLAUDE.md`、`GEMINI.md`、`AGENTS.md`，在不该加载的时候被自动加载。
