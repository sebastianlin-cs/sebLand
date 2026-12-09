#!/usr/bin/env python3
"""Claude 假 CLI：与 fake_codex 共用场景，仅输出封装不同。"""

from fake_codex import main

if __name__ == "__main__":
    raise SystemExit(main("claude"))
