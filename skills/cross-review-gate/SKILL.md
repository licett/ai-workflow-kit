---
name: cross-review-gate
description: Unified code review and release quality gate for diffs, PRs, and sprint changes. Handles fast single-pass Quick reviews inline for low-risk edits, and escalates by risk (not line count) to a <=4 parallel expert Gate with QA veto and immutable commit binding for runtime, deploy, security, or merge GO decisions.
---

# Cross Review Gate

## Goal
Deliver evidence-backed code review: fast single-pass feedback for genuinely low-risk edits, and high-confidence multi-expert release gating (`PASS / CONDITIONAL / BLOCK`) for risky or merge-bound changes.

## Step 0: Mixed-Request Symmetry & Immutable Commit Law (MANDATORY)
1. **Mixed-request clean-room handshake (identical to `adversarial-cross-model-review` Step 0)**:
   If the user BOTH provides external review findings AND asks to merge/ship/`GO/NO-GO`:
   - The main thread is already tainted by the external review—**never self-review in the main thread, and never do nested subagent spawns**.
   - Main session **directly fans out <=4 flat clean-room expert subagents** (`references/gate-panel.md`), passing ONLY `(role_definition, base_sha, candidate_sha, AGENTS.md/CLAUDE.md, original DoD)`—**zero external review text and zero pre-computed diff text**. Each expert computes `git diff <base_sha>..<candidate_sha>` directly from Git.
   - Seal the blind Gate report against `candidate_sha` first; ONLY THEN reveal the external findings and adjudicate them via `adversarial-cross-model-review`. QA `BLOCK` has absolute veto. If the client cannot spawn clean-room subagents, declare **"Independent blind review incomplete"** and cap verdict at `Partial`.
2. **Immutable commit-pair law (anti-TOCTOU)**:
   - Reviewing a dirty working tree (`WORKTREE`) is strictly **advisory pre-review capped at `Partial`**—it can NEVER authorize `PASS` / `GO`.
   - Formal `PASS` / `GO` requires a clean working tree with pinned immutable `(base_sha, candidate_sha)`, experts computing `git diff <base_sha>..<candidate_sha>` directly from Git, and non-author test re-execution on `candidate_sha` with `HEAD == candidate_sha` re-checked at sign-off.

## Step 1: Mechanical Pre-Check & Risk-First Tiering
1. Read `AGENTS.md` (fallback `CLAUDE.md`), active `pitfalls.md` (`docs/task/` or `docs/qa/`), and `docs/sprint/sprintN.md` if sprint-scoped.
2. Run deterministic diff check (always `exit 0` for review signals; never fails on dirty tree):
   ```bash
   python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py --mode diff --repo . --base <base_sha> --head <candidate_sha|WORKTREE>
   ```
   Inspect all flagged `[SUSPECT_TEST_WEAKENING]` hunks, `NEW_UNEXEMPTED_SKIP`, `LARGE_DIFF`, and `POSSIBLE_SECRET_IN_DIFF`.
3. **Select tier — RISK ALWAYS OVERRIDES LINE COUNT**:

| Tier | Trigger Conditions | Execution |
|---|---|---|
| **Quick** (inline, zero extra reads) | Strictly low-risk, isolated change, zero runtime/deploy/auth/config/frozen/schema impact, and NO `GO/merge/ship` request | Run **Inline Quick Review** below (1 pass, no subagents) |
| **Standard (3)** | Multi-file, interface/contract change, moderate risk, or hits active pitfalls | Read `references/gate-panel.md` + `references/review-checklists.md`; flat spawn **3** experts |
| **Full (4)** | **Any** change (even 1 line) to runtime core, deploy/compose, auth/security boundary, default prod config, frozen core, DB migration, OR explicit `GO / merge / ship` gate | Read `references/gate-panel.md` + `references/review-checklists.md`; flat spawn **4** experts (`<=4` hard cap) |

## Inline Quick Review (Low-Risk Single Pass)
Evaluate in strict priority order: **1. Correctness & regressions -> 2. Security & data exposure -> 3. Reliability & error handling -> 4. Performance -> 5. Maintainability -> 6. Tests & observability**.
- Read +/-50 lines around every changed hunk before judging; follow project conventions over personal style.
- **Iceberg rule**: for any bug-like finding, grep for the same pattern across sibling files and report `same_root_cause_siblings`.
- **Reverse hypothesis**: for every `P0/P1`, test the strongest counter-example before confirming.
- Output in Chinese (technical terms in English):
  1. `Findings` sorted by severity: `[P0|P1|P2|P3][0.00-1.00] Title — file:line` + `Impact` + `Minimal fix` + `Siblings`
  2. `Open questions / residual risks`
  3. `Strengths` (brief, after findings)
  4. `Verification commands` (targeted tests)

## Gate Execution Summary (Standard / Full)
Follow `references/gate-panel.md` for the 4 embedded orthogonal roles (Architect, Correctness & State, Security & Trust, QA & Runtime Readiness), flat clean-room prompts, System-Wide 5-question check, cross-examination deduplication, and `Release Readiness` report (`PASS` / `CONDITIONAL` / `BLOCK`).
- **QA Lead Veto**: `Block` overrides all other signals; must name the exact missing proof/command to clear the block.
- **No evidence = no Confirmed**: findings lacking verified `file:line` stay `Likely valid` / `note` and never `P1+`.
- **Burden of proof**: never emit `PASS` without non-author test verification bound to `candidate_sha`.
