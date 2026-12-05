---
name: spec-arch-adapter
description: Bootstrap or audit a repository's spec documentation architecture (AGENTS.md, CLAUDE.md, docs index, progress/pitfalls, sprint layout, or pentest dossier shell with dual-protocol hooks and repo-local pentest skills).
---

# Spec Architecture Adapter

## Quick Start

- **Software project (full layout)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile full
  ```
- **Software project (minimal layout)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile minimal
  ```
- **Pentest engagement dossier shell** (assessment spine + data tree + pentest `AGENTS.md` + `h-gates-stop.sh` + `h-gates-agy-adapter.py` + `.agents/hooks.json` + auto-linked `docs/ptes-runbook.md` + repo-local `.claude/skills/` & `.agents/skills/` for `pentest-drive`/`pentest-pair`/`kb-lookup`):
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile pentest [--runbook-path <path>]
  ```
- **Read-only audit**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode audit --profile full --print-json
  ```
- Pass `--update-existing` ONLY when explicitly asked to overwrite existing files.

## Automatic Symlinks & Hygiene
- In `--mode write`, the script **automatically creates (and repairs broken symlinks for)**:
  - `docs/proxy-guide.md -> ~/project/family_network/docs/proxy-guide.md` (when the shared guide exists locally; register any new sing-box port in that single registry).
  - In `--profile pentest`: `docs/ptes-runbook.md -> ~/project/obsidian/20-Topics/兵器库-主流程runbook-PTES对齐.md` (override via `--runbook-path`), plus repo-local symlinks for `pentest-drive`, `pentest-pair`, and `kb-lookup` under both `.claude/skills/` and `.agents/skills/` (discovered by Claude Code, Codex, and Antigravity).
- Manual post-step for pentest engagements: fill `docs/opsec/opsec-policy.md` if project-specific OPSEC rules apply.

## What It Creates (Software Profiles)
- Entry docs: `README.md`, `README.en.md`, `AGENTS.md` (with Always-On Read-Only Analysis Guard), `CLAUDE.md`
- Navigation & cursors: `docs/README.md`, `docs/task/progress.md`, `docs/sprint/README.md`, `docs/spec/README.md`, `docs/design/README.md`
- Full profile additions: `docs/rules/PROJECT_RULES.md`, `docs/review/ai-workflow.md` (single source of truth for detailed workflow), `docs/qa/tests_guideline.txt`, `docs/qa/pitfalls.md`, `docs/qa/pitfalls_archive/README.md`, `docs/research/README.md`
- Module maps: `config/README.md`, `src/*/README.md` (only for directories that already exist)

## Content Generation Gate
Before filling narrative summaries beyond detected facts:
1. Explore architecture, entrypoints, tests, and `docs/task/progress.md` / sprint docs.
2. Cite file paths for every factual claim and list an explicit `Evidence Index`.
3. Keep placeholders (`TBD`) whenever evidence is insufficient; never invent architecture or status.
4. Script never deletes files and never overwrites without `--update-existing`.
