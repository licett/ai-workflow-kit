#!/usr/bin/env bash
# AI Workflow Kit v3 — 三端统一投射入口（Claude Code / Codex / Antigravity agy）
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec python3 "$SCRIPT_DIR/scripts/install_skills.py" "$@"
