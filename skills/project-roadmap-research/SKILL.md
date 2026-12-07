---
name: project-roadmap-research
description: Deep, read-only roadmap research for software repositories using AGENTS.md or CLAUDE.md and linked docs. Maps architecture, core data flow, current sprint status, and risks with file-path evidence. Writes docs/research/roadmap.md only for roots with AGENTS.md/CLAUDE.md.
---

# Project Roadmap Research

## Overview
Produce an evidence-based, read-only investigation anchored on `AGENTS.md` / `CLAUDE.md`, linked sprint/progress docs, and actual module entrypoints.

## Defaults
- `multi_project`: true
- `output_mode`: write `docs/research/roadmap.md` ONLY for roots containing `AGENTS.md` or `CLAUDE.md` (chat-only for other roots)
- `write_policy`: controlled block replacement (`<!-- CLAUDE:ROADMAP:BEGIN -->` .. `<!-- CLAUDE:ROADMAP:END -->`)
- `missing_dir_policy`: create

## Workflow
1. Discover project roots via `scripts/list-project-roots.sh` (recognizes both `AGENTS.md` and `CLAUDE.md`, plus manifest roots with `.git`/`src/`/`docs/`/`config/` signals).
2. For each root with `AGENTS.md` or `CLAUDE.md`:
   - Read `AGENTS.md` (fallback `CLAUDE.md`), and `docs/README.md` if present (4-file `minimal` and 3-file `impl-only` repos omit `docs/README.md`).
   - Read `docs/task/progress.md` (or linked `--ledger-repo` for `impl-only` repos), latest `docs/sprint/sprint*.md`, and active `pitfalls.md` (`docs/task/pitfalls.md`, legacy `docs/qa/pitfalls.md`, or root `pitfalls.md`).
   - Run `scripts/entrypoint-scan.sh` and `scripts/roadmap-index.sh` to anchor core entrypoints and doc topology (use `scripts/doc-link-graph.py` when doc links are dense).
3. **Targeted module & entrypoint sampling (context-budgeted)**:
   - Open `entrypoint-scan.sh` hits (`main.*`, `app.*`, `server.*`, `index.*`, `lib.rs`) and any existing domain docs (`docs/design/`, `docs/spec/`, or existing module READMEs if present).
   - Do NOT brute-force read headers of every source file in large repos; inspect additional files on demand when tracing a core data flow.
   - Record at least one verified code path per major module; log missing coverage explicitly as a gap.
4. Format report per `references/report-template.md` and update `docs/research/roadmap.md` using controlled block replacement (preserve any existing content outside the markers).

## Evidence Rules
- Every architectural or status claim must cite a concrete file path.
- Missing or unreadable docs must be reported as gaps rather than guessed.
- Read-only with respect to source code and sprint/progress docs.
