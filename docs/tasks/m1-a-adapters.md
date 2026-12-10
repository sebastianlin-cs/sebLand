# M1-A 协议、提示词与 CLI 适配器

- **状态**：待验收
- **负责 agent**：Codex A（独立开发会话）
- **分支 / worktree**：`codex/m1-adapters` · `/Users/xinjielin/.codex/worktrees/m1-adapters/sebLand`
- **依据**：`docs/architecture.md` 第 5.6、7.1–7.3、7.7、**7.8（模块接口）**、10、11、12、14 节
- **前置**：M1-0 已合入 main。与 B 从同一个 main 提交开始，并在交接中记录这个基线 SHA

## 派活

### 目标

按第 7.8 节交付 runner 可调用的 schema 校验、提示词渲染和两个 CLI 适配器，并按 M1-0 的实测结论调整假 CLI。本卡与 B 并行，不接 runner，也不加用户命令。

### 负责文件

- `src/sebland/schema.py`、`src/sebland/prompts.py`
- `src/sebland/adapters/__init__.py`、`base.py`、`claude.py`、`codex.py`
- `tests/conftest.py`：并行期间只有本卡可以改；仅扩充假 CLI 相关的 fixture，保留 M0 的隔离约束
- `tests/fakes/fake_claude.py`、`tests/fakes/fake_codex.py`、`tests/test_fakes.py`
- `tests/test_schema.py`、`tests/test_prompts.py`、`tests/test_adapters.py`
- `src/sebland/config.py`：只给 `AgentConfig` 增加 `env_passthrough: list[str]`（默认空列表，校验方式与 `extra_args` 相同），不改其他配置项；对应测试加在 `tests/test_core.py` 或新建 `tests/test_config_env.py`
- 本任务卡：状态、待确认、交接

### 实现要点

- 函数签名、数据类、异常一律照第 7.8 节写。觉得 7.8 节不合适时，写进「待确认」，不要自行改动接口。
- schema 校验不引入 jsonschema，按第 5.6 节校验：必填字段、类型、枚举、禁止额外字段、问题结构，以及 `needs_input` 时问题不能为空。
- 提示词用 `string.Template`；task、design、answers 原文照搬（花括号、`$`、引号、换行都不能被误解释）。
- 两个适配器的命令参数、提示词传入方式（stdin 还是参数）、结构化结果的取法，都以 M1-0 更新后的第 7.2、7.3 节为准。
- 超时、以及等待期间被任何异常打断（包括 `KeyboardInterrupt`），都按第 7.7 节终止整个进程组；被打断时清理完再原样抛出。stdout/stderr 落盘到调用方给定的运行目录。M1 允许和 B 的 verify 各写一份，由 C 合并。
- **环境变量**：按第 7.8 节用 `build_agent_env()` 构造白名单环境，`run_cli()` 不再合并 `os.environ`。
- **假 CLI**：按 M1-0 交接中的「需要 A 调整假 CLI 的地方」修改，使其输出格式和参数解析与真实 CLI 一致；保留原有六种场景。

### 不要动

- B 的 `gitops.py`、`verify.py` 及其测试；`runner.py`、`cli.py`、README；M0 的 paths、state、events、lock、ids、taskfile；config 除 `env_passthrough` 外
- `docs/architecture.md`、依赖文件、`AGENTS.md`、角色文件、工具入口
- 自动测试中不得调用真实的 claude 或 codex（真实探测已在 M1-0 完成）

### 验收

- [ ] `uv run pytest` 全部通过，耗时少于 30 秒，M0 的测试保持通过
- [ ] 对外接口与第 7.8 节逐一对应（名称、参数、返回值、异常）
- [ ] schema：合法输出、缺字段、类型错误、枚举错误、额外字段、`needs_input` 无问题，都有测试
- [ ] 提示词：包含第 10 节规定的内容；正文里的花括号、`$`、引号、换行原样保留，有测试
- [ ] 通过假 CLI 日志断言两个适配器的完整参数、提示词内容和工作目录，与第 7.2、7.3 节一致
- [ ] 两个适配器都覆盖 done、needs_input、非零退出、超时、坏输出；失败时抛出第 7.8 节规定的异常，原始日志可查
- [ ] 假 CLI 已按 M1-0 的实测结论调整，原有六种场景仍然可用
- [ ] 被打断时清理：在另一个线程或用信号让 `run_cli()` 等待期间抛出 `KeyboardInterrupt`，异常原样传出，假 CLI 子进程（含它派生的孙进程）已不存在，日志文件保留
- [ ] 环境白名单：`build_agent_env()` 有单元测试（白名单、`LC_*`、`SEBLAND_FAKE_*`、`env_passthrough`、缺失变量）；在设置了 `CLAUDECODE`、`ANTHROPIC_BASE_URL` 的环境下运行适配器，假 CLI 日志记录的环境中没有这两个变量，`env_passthrough` 列出的变量存在
- [ ] 配置：`env_passthrough` 缺省为空列表，类型不对时报错，M0 的配置测试保持通过
- [ ] 交接记录基线 SHA、交付提交 SHA，以及与 7.8 节不一致的地方（应当没有）

## 待确认

- **开工前需要先确定**：M1-0 卡「Claude 设计审核」中的必须改第 1 条（`run_cli()` 被异常中断时清理进程组）和第 2 条（子进程的环境变量怎么传）。——用户已确认按建议修改（2026-12-09），第 7.7、7.8、11 节已更新，本卡的负责文件、实现要点和验收已同步，可以开始

## 交接

- **分支、基线 SHA 与交付提交**：按本轮指令，A → B → C 在 `codex/m1` 和 `/Users/xinjielin/.codex/worktrees/m1/sebLand` 串行开发。main 基线为 `b61826a`。A 的交付 SHA 可用 `git log -1 --format=%h -- docs/tasks/m1-a-adapters.md` 查看。
- **改动**：按架构 7.8 实现 StageResult 校验、提示词、进程调用和两种适配器。Claude 用 stdin 并优先读取 structured_output。Codex 保留 JSONL，读取 last.json。假 CLI 保留原六种场景，可单独设定两阶段的结果。未偏离 7.8 的接口签名和结果约定。
- **验证**：`uv sync --locked`、`uv run pytest -q` 通过（104 项，9.35 秒）。测试覆盖架构 schema 一致性、正文保真、完整参数、工作目录、日志、超时、坏输出和启动失败。所有 CLI 均为假程序。
- **未完成 / 下一步**：A 已交付，待验收。B 从本提交继续，C 再提取公共进程组清理逻辑。
