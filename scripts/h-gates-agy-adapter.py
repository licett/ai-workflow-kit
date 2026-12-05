#!/usr/bin/env python3
"""
Antigravity (agy) Stop Hook adapter for pentest H-gate enforcement.

Protocol translation:
- Reads agy Stop hook JSON from stdin.
- If `continuationActive` (or `stop_hook_active`) is true, returns `{}` immediately to prevent loops.
- Otherwise runs `<workspace>/.claude/hooks/h-gates-stop.sh`.
  - exit 0 -> `{}`
  - exit 2 -> `{"decision": "continue", "reason": "<hook message>"}`
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    raw = sys.stdin.read().strip()
    payload: dict = {}
    if raw:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {}

    if payload.get("continuationActive") is True or payload.get("stop_hook_active") is True:
        print("{}")
        return 0

    cwd = Path(payload.get("cwd") or os.getcwd())
    hook_script = cwd / ".claude" / "hooks" / "h-gates-stop.sh"
    if not hook_script.is_file():
        print("{}")
        return 0

    proc = subprocess.run(
        ["/bin/bash", str(hook_script)],
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=25,
    )
    if proc.returncode == 2:
        msg = "\n".join(p for p in (proc.stderr.strip(), proc.stdout.strip()) if p).strip()
        if not msg:
            msg = "H-gate check blocked stop; resolve missing blocked/skeptic evidence before finishing."
        print(json.dumps({"decision": "continue", "reason": msg[:1500]}, ensure_ascii=False))
        return 0

    print("{}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
