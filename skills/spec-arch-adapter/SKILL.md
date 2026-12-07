---
name: spec-arch-adapter
description: Bootstrap or audit a repository's spec documentation architecture (AGENTS.md, CLAUDE.md, docs index, progress/pitfalls, dual-repo impl-only, or pentest dossier shell with unified stdlib h-gates-stop.py and repo-local pentest skills).
---

# Spec Architecture Adapter (v3.1)

## Quick Start

- **Software project (full — 6 files)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile full
  ```
- **Software project (minimal — 4 files)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile minimal
  ```
- **Dual-repo implementation repo (`impl-only` — 3 files, zero duplicate cursors)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <impl_repo> --mode write --profile impl-only --ledger-repo <ledger_repo>
  ```
- **Pentest engagement dossier (Day-0 active spine + `_internal/` + `data/` + `h-gates-stop.py` + auto-linked runbook/proxy + repo-local pentest skills)**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile pentest [--runbook-path <path>] [--goal-stop-enforce]
  ```
- **Pentest Phase-6 full report materialization & close gate**:
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode write --profile pentest --with-full-report
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode audit --profile pentest --check-complete --print-json
  ```
- **Read-only structural audit** (checks missing files, broken symlinks, unexpanded tokens, broken local markdown links, permissions, dual pitfalls conflict):
  ```bash
  python3 ~/.claude/skills/spec-arch-adapter/scripts/spec_arch_audit.py --root <repo> --mode audit --profile full --strict --print-json
  ```

## Profiles & Opt-In Flags
- **`minimal` (4 files)**: `AGENTS.md` (with Always-On Read-Only Analysis Guard & inline v3 Pack card), `CLAUDE.md` (2-line file, never a symlink), `README.md`, `docs/task/progress.md`.
- **`full` (6 files)**: `minimal` + `docs/README.md` (managed index block) + `docs/task/pitfalls.md` (preserves existing legacy `docs/qa/pitfalls.md` or root `pitfalls.md` without creating duplicates).
- **`impl-only` (3 files)**: `AGENTS.md` (points cursors/sprints to `--ledger-repo`), `CLAUDE.md`, `README.md`.
- **`pentest` (Day-0)**: `AGENTS.md`, `CLAUDE.md`, `docs/task/progress.md` (`UNINITIALIZED` sentinel + `GATE_SCHEMA: 3`), `assessment/{00-overview,01-scope,03-findings}.md`, `assessment/_internal/{index-process,ops-assets,attack-route,master-verdicts}.md`, `_templates/{blocked-evidence,skeptic-prompt,redgate-prompt,boundary-master-prompt}.md`, `data/{index.md,derived/ledger.md,derived/known-pool.md}`, unified `.claude/hooks/h-gates-stop.{py,sh}` + `h-gates-config.json` (`stop_policy: advisory` default; `--goal-stop-enforce` for opt-in `enforce-once`), merged `.claude/settings.json` + `.agents/hooks.json`, managed `.gitignore` block, `docs/ptes-runbook.md`, `docs/proxy-guide.md`, and repo-local `.claude/skills/` & `.agents/skills/`.
- **Opt-in flags**: `--with-workflow-doc` (`docs/review/ai-workflow.md`), `--with-sprint-index` (`docs/sprint/README.md`), `--with-full-report` (Phase-6 `02/04/05/06`), `--link-proxy-guide` (software opt-in), `--update-managed` (refreshes kit-owned hooks/templates ONLY after verifying ownership; never overwrites `create-only` living docs).

## Content Generation Gate
Before filling narrative summaries beyond detected facts:
1. Explore architecture, entrypoints, tests, and `docs/task/progress.md` / sprint docs.
2. Cite file paths for every factual claim and list an explicit `Evidence Index`.
3. Keep placeholders whenever evidence is insufficient; never invent architecture or status.
4. Script never deletes files, never writes through symlinks, and never overwrites `create-only` living records.
