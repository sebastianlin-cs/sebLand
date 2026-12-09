# M0 骨架

- **状态**：待开始
- **负责 agent**：待指派
- **分支 / worktree**：`<agent>/m0-skeleton` · `../sebLand-worktrees/m0-skeleton`
- **依据**：`docs/architecture.md` 第 4、5、6、8（仅锁）、9（仅 `new`/`ls`/`show`）、11、12、13 节
- **前置**：无

## 派活

### 目标

搭好 Python + uv 项目和 sebland 的状态层，让 `sebland new`、`ls`、`show` 能在真实的 `~/.sebland` 上使用，并建好后续里程碑要用的测试框架（含假 CLI）。本卡不调用任何 agent CLI，也不实现运行阶段。

### 负责文件

- `pyproject.toml`、`.python-version`、`uv.lock`
- `src/sebland/__init__.py`、`__main__.py`、`cli.py`、`paths.py`、`config.py`、`ids.py`、`taskfile.py`、`state.py`、`events.py`、`lock.py`
- `tests/conftest.py`、`tests/fakes/fake_claude.py`、`tests/fakes/fake_codex.py`、`tests/test_*.py`
- `README.md`：只加「安装与开发」一节，写实际验证过的命令
- 本任务卡：状态、待确认、交接

### 不要动

- `docs/architecture.md`：需要修改时，在「待确认」中提出
- `AGENTS.md`、`CLAUDE.md`、`GEMINI.md`、`.github/`
- 第 4 节中属于 M1 及以后的模块（schema、prompts、adapters、gitops、verify、runner、background），不要提前创建
- 不引入任何运行时依赖；开发依赖只有 pytest

### 验收

- [ ] `uv sync` 后 `uv run pytest` 全部通过，耗时少于 30 秒
- [ ] `uv tool install -e .` 后，在任意目录都能直接运行 `sebland --help`
- [ ] `sebland new --repo <某个 git 仓库> --title 测试 --accept "true" --no-edit` 生成符合第 5.3、5.4 节格式的 `task.md` 和 `state.json`，并输出编号
- [ ] 同一天连续执行 `new`，编号依次递增；测试中并发执行 `new`（多进程）不会得到重复编号
- [ ] `--repo` 不是 git 仓库时报错，退出码 4
- [ ] `ls` 与 `show` 的默认输出符合第 9 节（单列、宽度不超过 60）；两者都支持 `--json`
- [ ] task.md 缺少 `accept` 时，`show` 明确提示缺什么
- [ ] 编号支持唯一前缀；前缀有歧义或不存在时退出码 3
- [ ] state.json 采用原子写入（有测试覆盖：写入中途失败不会留下损坏的文件）
- [ ] `lock.py` 有测试：同一任务第二次加锁立即失败，持锁进程退出后锁自动释放
- [ ] `SEBLAND_HOME` 生效，所有测试都不碰真实的 `~/.sebland`
- [ ] 假 CLI 实现第 12 节列出的全部场景，并有一个冒烟测试证明可以通过 config 的 `bin` 调用到它们
- [ ] `events.jsonl` 在 `new` 时写入一条 `created`

## 待确认

## 交接

- **分支与提交**：
- **改动**：
- **验证**：
- **〔实测〕结论**：本卡不涉及
- **未完成 / 下一步**：
