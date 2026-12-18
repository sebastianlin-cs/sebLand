# sebLand

**English** · [简体中文](README.zh-CN.md)

**Manage coding agents across projects and conversations on macOS.** Give Codex a task in its own Git worktree, switch to another project while it runs, and jump straight to the question or change that needs your review.

[Desktop 0.3.0](https://github.com/sebastianlin-cs/sebLand/tree/desktop-v0.3.0) · [Quick start](#quick-start) · [Run on a repository](#run-on-a-repository) · [CLI workflows](#cli-workflows) · [Build and test](#build-and-test)

## Quick start

Try the desktop app with **macOS, Node.js 24, and npm**. The default demo runs in memory and needs no Python installation, agent accounts, or API keys.

```sh
git clone https://github.com/sebastianlin-cs/sebLand.git
cd sebLand/desktop
npm ci
npm run dev
```

The interface is currently in Chinese. Open **示例项目 → 项目讨论** (Sample project → Project discussion). Type `@`, choose **Codex** from the suggestions, and send a message. The demo streams a scripted reply, tool calls, and file changes. Restarting the mock service clears its conversations and tasks.

To try the approval flow, stop the demo and run `SEBLAND_MOCK_ORCHESTRATOR=on npm run dev` from `desktop/`. Send a message without an @ mention, then press **⌘ J** to find the pending request.

## Projects and sessions

Click a project name to resume its last conversation. Use the arrow beside it to collapse the list, or the **+** button to start a session. Pin sessions from different repositories together at the top of the sidebar.

| What you want to do | macOS shortcut |
| --- | --- |
| Find a session by project, title, branch, agent, or ID | `⌘ K` |
| See running tasks, questions, approvals, and reviews across projects | `⌘ J` |
| Search the current conversation and its tool output | `⌘ F` |
| Start a session in the current project | `⌘ N` |
| Go back or forward | `⌘ [` / `⌘ ]` |
| Pin or unpin the current session | `⌘ ⌥ P` |
| Rename the current session | `⌘ ⌥ R` |
| Archive the current session | `⌘ ⇧ A` |

**Reopen work.** Press `⌘ K` and choose **已归档** (Archived) or **已关闭项目** (Closed projects). Archiving a session or closing a project keeps its history, files, branches, and worktrees intact. Restoring a session also reopens its project.

**Pick up where you left off.** The desktop app remembers project order, collapsed groups, pins, and your last session across restarts. Unsent drafts, reading positions, and back/forward history live only in the current window. Save any draft you need before reloading or quitting.

## Run on a repository

Close the demo first. You need Git, Python 3.12 or later, uv, and the desktop prerequisites above. Install and sign in to the agent CLI you want to use. From the repository root, run the following commands. Skip `npm ci` if you already installed the desktop dependencies.

```sh
uv sync
cd desktop
npm ci
SEBLAND_DESKTOP_BACKEND="$PWD/../.venv/bin/sebland" npm run dev
```

The dev server starts the local backend automatically. Select **添加项目** (Add project), choose a Git repository, and create a session.

- **Work in place** to use the files in your current checkout. The default Codex agent can edit files and run commands. The default Claude agent has read-only access.
- **Work in isolation** by selecting **使用独立 worktree** when creating the session. On the first run, sebLand creates a branch from the current `HEAD`. Uncommitted changes stay in the original checkout.
- **Review the result** in the session details pane. Inspect the diff, run history, and usage before deciding what to commit.

Real agent runs use your configured accounts and may incur charges. Check the working directory shown on a write confirmation before approving it.

## CLI workflows

The CLI and desktop app share project and task data under `~/.sebland` by default. Set `SEBLAND_HOME` to use a different directory. Use `uv run sebland --help` from the repository root, or install the CLI for use from any directory.

```sh
uv tool install -e .
sebland --help
```

The editable installation points at this checkout. Keep it in place and make sure your login shell can find `sebland` on `PATH`.

### Create and inspect a task

From the root of a target Git repository, create a task with a verification command that works for that project. This example assumes a Python project with pytest and a `main` branch. Use `--base` to select another branch.

```sh
task_id=$(sebland new --repo "$PWD" \
  --title "Add a regression test for an empty task list" \
  --accept "uv run pytest" --no-edit)
sebland ls
sebland show "$task_id" --json
```

Creating a task prints an ID. You can edit the goal and expected behavior in `~/.sebland/tasks/<ID>/task.md` before starting a run. Omit `--accept` to save a draft.

### Run and review

The built-in task pipeline uses **Claude Code** for design, **Codex CLI** for implementation in a separate worktree, and your acceptance command for verification. Sign in to both CLIs before running the pipeline. A direct desktop chat needs only the CLI you select.

```sh
sebland run "$task_id"
sebland logs "$task_id" -f
sebland show "$task_id"
```

Tasks run in the background by default. Use `--fg` to wait in the terminal. For a repository added to the desktop app, the activity view (`⌘ J`) also shows open tasks created in the terminal.

| Task state | Next step |
| --- | --- |
| Waiting for input | `sebland answer ID` or `sebland approve ID` for a design review |
| Running | `sebland logs ID -f` to follow progress or `sebland stop ID` to stop |
| Interrupted | `sebland run ID` to resume from the current stage |
| Failed | Inspect the logs, then retry a stage with `sebland retry ID --from implement` |
| Ready for review | Inspect the diff, then run `sebland accept ID` or `sebland reject ID` |
| Accepted or rejected | `sebland clean ID` removes the task worktree and keeps the branch |

Replace `ID` with the task ID or a unique abbreviation. Accepting a task prints a Git merge command. You decide when to merge. Use `sebland ls --all` to include closed tasks.

## Optional orchestration

To let DeepSeek coordinate agents in desktop chats, configure `~/.sebland/config.toml` and provide `DEEPSEEK_API_KEY` in the backend environment. The orchestrator is disabled by default.

```toml
[orchestrator]
provider = "deepseek"
max_cost_usd_per_thread = 1
```

With orchestration enabled, selecting one agent sends the message directly to it. Selecting multiple agents or none routes the message through the orchestrator. It can pass a prior run's output to another agent, ask questions, and request approval for writes. The cost check runs before each orchestrator call, so the last call can exceed the configured estimate.

## Build and test

Run the Python checks at the repository root and the desktop checks in `desktop/`. The test suites use temporary data and simulated agents.

```sh
uv sync
uv run pytest
cd desktop
npm ci
npm run typecheck
npm test
npm run build
```

Run `npm run package` from `desktop/` to build `desktop/release/mac-arm64/sebLand.app` for Apple Silicon. The local build is unsigned and unnotarized. Install the CLI separately so the packaged app can start `sebland serve` from your login shell's `PATH`.

## Project documentation

The Python backend uses only the standard library at runtime. The desktop client uses Electron, React, TypeScript, and Vite. For standalone API development, run `uv run sebland serve` from the repository root. It listens on `127.0.0.1` and prints a JSON handshake containing a port and a per-launch bearer token. Keep the token private.

The detailed engineering guides are in Chinese.

- [Desktop setup and demo scenarios](desktop/README.md)
- [Core architecture and CLI contracts](docs/architecture.md)
- [Desktop architecture and local API](docs/client.md)
- [Development conventions](AGENTS.md) and [task history](docs/tasks/README.md)
