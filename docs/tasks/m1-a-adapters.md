# M1-A 协议、提示词与 CLI 适配器

- **状态**：待开始
- **负责 agent**：Codex A（独立开发会话；完成后接 C 集成卡）
- **分支 / worktree**：`codex/m1-adapters` · `/Users/xinjielin/.codex/worktrees/m1-adapters/sebLand`
- **依据**：`docs/architecture.md` 第 4、5.6、7.1–7.3、7.7、10–14 节；M1-0 已验收的衔接结论
- **前置**：M1-0 验收结论已纳入 main；与 B 从同一个 main 提交创建分支，并在交接记录共同基线 SHA

## 派活

### 目标

交付 runner 可调用的 schema、提示词和两种 CLI 适配器，并扩充假 CLI 证明调用协议正确。本卡与 B 并行，不串接 runner 或用户命令。

### 负责文件

- `src/sebland/schema.py`、`src/sebland/prompts.py`
- `src/sebland/adapters/__init__.py`、`src/sebland/adapters/base.py`
- `src/sebland/adapters/claude.py`、`src/sebland/adapters/codex.py`
- `tests/conftest.py`：仅扩充假 CLI 配置和相关 fixture，保留 M0 隔离约束
- `tests/fakes/fake_claude.py`、`tests/fakes/fake_codex.py`、`tests/test_fakes.py`
- `tests/test_schema.py`、`tests/test_prompts.py`、`tests/test_adapters.py`
- 本任务卡：状态、待确认、交接

### 实现边界

- schema 遵循第 5.6 节：不引入 jsonschema；校验字段、类型、枚举、问题结构及 `needs_input` 非空问题等约束，支持严格 JSON Schema 所需格式。
- 提示词用 `string.Template`；保留 task/design/answers 原文，明确设计只读、实现只写指定 worktree、不执行 commit/push、不切换分支。
- Claude 适配器按第 7.2 节构造参数，兼容 `structured_output` 与 `result` 中的 JSON 字符串；Codex 按第 7.3 节从 stdin 传 prompt，从指定 `last.json` 获取结构化结果。
- 配置中的 bin/model/timeout/extra_args，以及 Claude 的预算参数按现有配置语义使用。进程组和超时处理遵循第 7.7 节，保留 stdout/stderr 供排查。
- 接口按 M1-0 的结论衔接；C 决定运行次数、路径和阶段文档落盘，适配器不修改任务的 state/events，不创建任务 worktree、不提交代码。

### 不要动

- B 的 `gitops.py`、`verify.py` 及测试；`runner.py`、`cli.py`、README、M0 状态/路径/配置/锁模块
- 依赖文件、架构契约、共同规则、角色文件和工具入口；需变更时先写「待确认」
- 自动测试中的真实 Claude/Codex 调用；真实探测与 pytest 分开

### 验收

- [ ] `uv run pytest` 全部通过且少于 30 秒，M0 测试保持通过
- [ ] schema 的合法输出、缺字段、类型/枚举错误、额外字段和问题约束均有测试
- [ ] 两种提示词包含规定内容；正文花括号、引号、换行和回答内容不会被模板误解释
- [ ] 假 CLI 日志能断言完整 argv、prompt、cwd 及配置参数；Codex 的 stdin/schema/last.json 路径和 Claude 的权限/输出参数正确
- [ ] Claude 两种封装均可解析；两种适配器都覆盖 done、needs_input、非零退出、超时、坏输出，错误和原始日志能供 C 使用
- [ ] 假 CLI 原有六种场景继续可用，扩充保持与实际 CLI 协议一致，自动测试不调用真实 agent
- [ ] 完成下方归属本卡的全部〔实测〕，记录 CLI 版本、命令、结果和本机日志路径；影响契约的结论先经确认
- [ ] 交接记录供 C 导入的入口、结果/异常类型、路径责任和已验收提交 SHA；与 B 停笔前核对文件无交叉修改

### 〔实测〕归属

1. Claude JSON 外层实际字段，以及 `plan` 模式在 `-p` 下能否读取仓库并直接结束；仅在架构规定条件下采用 `dontAsk` + 只读工具方案。
2. Codex 在 `workspace-write` 中能否于任务 worktree 运行测试、读取 Git 状态；提交仍由 sebland 执行。需要额外 `.git` 目录访问时先提出。
3. 查明 `--trust`、`--approve-for-me` 的含义与适用性；没有确认含义前不使用，也不绕过架构第 14 节边界。

探测使用独立临时 Git 仓库与明确的测试目标；通过已安装 Git 建探测 worktree，不依赖 B 的未完成代码。真实调用按届时用户派活授权执行，日志留本机；这次建卡不执行上述探测。

## 待确认

记录真实 CLI 行为与架构不一致之处，以及任何需要偏离接口的改动；结论未确认前保留当前约定。

## 交接

- **分支、共同基线与已验收提交**：
- **改动**：
- **供 C 使用的接口 / 异常 / 路径约定**：
- **验证**：
- **〔实测〕版本、命令、结果与本机日志路径**：
- **未完成 / 下一步**：
