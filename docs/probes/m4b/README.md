# M4b Codex App Server D4 样本

[双向 JSONL](codex-app-server-d4.jsonl) 记录 Codex CLI `0.174.0-alpha.17` 经 `stdio://` 完成一次工作区改动的 100 帧，从 `initialize` 到 `turn/completed`。每行的 `direction` 为 `client_to_server` 或 `server_to_client`，`rpc` 对应原本发到该方向的一整行。客户端包装只用于样本，模拟 App Server 时应收发 `rpc` 的内容。

样本保留请求编号、帧顺序、工具输出、文件 diff、会话用量及各 ID 的对应关系。主机名、安装与会话标识、本机路径、时间戳、账户限额及现有技能和服务的清单详情已替换为示例。`skills/list` 中用于实测的合成技能仍为 `m4b-probe-stamp`。`account/rateLimits/updated` 的示例数值与测试用量无关，真实用量见 `thread/tokenUsage/updated`。

关键序列为 `item/agentMessage/delta` → `item/completed`（`agentMessage`），以及同一 `item.id` 的 `commandExecution` 和 `fileChange` 开始与完成。`turn/completed` 带最终轮次状态。完整结论见 [M4b 任务卡](../../tasks/m4b-codex-app-server.md#交接)。
