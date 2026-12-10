# M7-0 DeepSeek 探针与样本

在仓库根目录用 Python 3.12 或更高版本执行。脚本只用标准库，默认按顺序运行 E1–E8。

```sh
probe_dir=$(mktemp -d "${TMPDIR%/}/sebland-m7.XXXXXX")
uv run --locked python docs/probes/m7/deepseek_probe.py --out "$probe_dir/evidence"
```

输出目录须尚未创建。脚本只访问 DeepSeek 的 Chat Completions、模型和余额接口。认证从 `DEEPSEEK_API_KEY` 或 macOS 钥匙串中的 `sebland-deepseek` 读取。stdout 每行记录一次调用的北京时间、用量和估算花费，`report.json` 保存完整检查信息和起止余额，保存在本机。请求只含合成内容。可用 `--only 5 8` 单独运行两项样本实验。中国法定节假日运行时传入 `--china-public-holiday`，以谷价估算。脚本始终用峰价判断预算，未知用量按请求大小和输出上限预留。同一次实测分批运行时，合计各批次的预算。

| 文件 | 内容 |
| --- | --- |
| [e5-text.sse](e5-text.sse) | E5 正常文本流，原始 SSE 行，带最后的用量与 `[DONE]` |
| [e5-tool.sse](e5-tool.sse) | E5 工具流，保留同一个 `delegate` 的 41 个非空参数分片、结束帧用量与 `[DONE]` |
| [e8-system.md](e8-system.md) | E8 使用的系统提示，带虚构计数器目标 |
| [e8-rehearsal.json](e8-rehearsal.json) | E8 补入合成目标后的第 3 次试演，逐行保存请求、响应和宿主事件。每个 `request` 是完整 JSON 请求体。宿主事件含模拟审批、运行完成、用户回答和实际拼接的 agent 输入 |
| [calls.jsonl](calls.jsonl) | 两批共 78 次 HTTP 调用。按 `batch` 区分初测与复测，错误认证中的合成凭据后缀已经遮盖 |

E5 的截断来自本机 loopback 重放，会在 HTTP chunk 中途断开。E8 的 agent 回复、执行确认和用户选择都是固定模拟输入。E5 和 E8 的请求使用 `deepseek-v4-pro`。[任务卡交接](../../tasks/m7-0-orchestrator-probe.md#交接)
