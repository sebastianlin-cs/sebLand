# M4 CLI 输出样本

两个样本都来自本机实测，输入只包含一次性仓库和合成探测值。每行是一条 stdout JSON 事件，保留原始顺序，从进程启动到最后的结果事件。实测命令、版本和结论见 [M4 任务卡](../../tasks/m4-client-probe.md#交接)。

| 样本 | 事件 | 脱敏 |
| --- | --- | --- |
| [Claude A1](claude-a1.jsonl) | 32 行，包含 `Read` 调用和返回、`text_delta` 以及最终的 `result` | 替换本机路径、关联 ID 和账户限额数据，平移时间戳。工具路径跨多个 `input_json_delta` 帧，脱敏后重新拆分，帧数和拼接语义一致。 |
| [Codex B1](codex-b1.jsonl) | 7 行，包含 `command_execution` 开始和完成、最终 `agent_message` 及 `turn.completed` | 替换 thread UUID。 |
