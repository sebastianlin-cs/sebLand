import shlex
import sys
from textwrap import dedent

import pytest

from sebland.verify import run_verify


@pytest.mark.parametrize("code", [0, 17])
def test_verify_captures_cwd_both_streams_and_exit_code(tmp_path, code, monkeypatch):
    tree = tmp_path / "working tree"
    tree.mkdir()
    log_path = tmp_path / "verify.log"
    monkeypatch.setenv("VERIFY_ONLY_PROBE", "inherited-by-verification")
    accept = f"""pwd && printf 'STDOUT\\n' && printf 'STDERR\\n' >&2; printf '%s\\n' "$VERIFY_ONLY_PROBE"; exit {code}"""
    result = run_verify(worktree=tree, accept=accept, log_path=log_path, timeout_s=3)
    assert result.exit_code == code and 0 <= result.duration_s < 3 and result.log_path == log_path
    log = log_path.read_text()
    assert all(piece in log for piece in (
        accept, str(tree.resolve()), "开始时间：", "STDOUT\nSTDERR", "inherited-by-verification",
        f"退出码：{code}", "耗时：",
    ))


def test_verify_timeout_terminates_process_group(tmp_path):
    script = tmp_path / "child.py"
    script.write_text(
        "import signal, time\n"
        "def terminate(*_):\n"
        "    print('child got TERM', flush=True)\n"
        "    raise SystemExit(0)\n"
        "signal.signal(signal.SIGTERM, terminate)\n"
        "print('child ready', flush=True)\n"
        "time.sleep(60)\n"
    )
    accept = f"{shlex.join([sys.executable, str(script)])} & wait"
    log_path = tmp_path / "verify.log"
    result = run_verify(worktree=tmp_path, accept=accept, log_path=log_path, timeout_s=1)
    assert result.exit_code == 124
    assert "child ready\nchild got TERM" in log_path.read_text()
    assert "退出码：124" in log_path.read_text()


def test_verify_cleans_up_descendants_before_reraising_interrupt(tmp_path, interruptible_tree):
    driver = dedent("""\
        import shlex
        import sys
        from pathlib import Path
        from sebland.verify import run_verify

        accept = "exec " + shlex.join([sys.executable, *sys.argv[1:]])
        try:
            run_verify(worktree=Path.cwd(), accept=accept, log_path=Path("verify.log"), timeout_s=20)
        except KeyboardInterrupt:
            print("KeyboardInterrupt")
            sys.exit(130)
        """)
    result = interruptible_tree.interrupt(
        [sys.executable, "-c", driver, str(interruptible_tree.script), str(interruptible_tree.ready)],
        cwd=tmp_path,
    )
    assert result.returncode == 130 and result.stdout.strip() == "KeyboardInterrupt", result.stderr
    assert "process_tree.py" in (tmp_path / "verify.log").read_text()
