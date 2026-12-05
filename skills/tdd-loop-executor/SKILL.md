---
name: tdd-loop-executor
description: Execute an iterative Ask-to-Code software implementation workflow with observed-red TDD, root-cause bug fixes, and progress sync. Use ONLY when the user instructs to implement features, build sprint Packs, apply code fixes, or keep iterating until scoped DoD tasks pass.
---

# TDD Loop Executor

## Goal
Drive a bounded, language-agnostic Ask-to-Code implementation loop from open sprint tasks to verified delivery without scope drift or self-deception.

## Trigger shortcuts
- `/tdd-loop-executor sN go` / `sprintN go` / `执行 sprintN` -> maps to `docs/sprint/sprintN.md` and `docs/task/progress.md`.
- `continue` -> resume directly from the next concrete action in `docs/task/progress.md`.
- See `references/loop-shortcuts.md` for reusable prompts.

## Core Execution Gates (Zero-Wrapper, High-Signal)
Use the repository's native test/build commands (`go test -race`, `pytest`, `npm test`/`vitest`/`tsc`, `cargo test`). No custom test runner wrapper or manual git trailer ceremony is required during the inner loop.

1. **G2 — Observed Red (Truthful Falsifier)**:
   - **Existing interface bugfix**: write/adjust the regression test first, run it against current behavior, and confirm **the actual failure signature matches the fault hypothesis** (a green run or wrong-reason failure means fix the test first, never implement yet).
   - **New API / package**: write the minimal compilable interface skeleton, then observe the behavior assertion fail before implementing logic (if the acceptance criterion itself is a type contract, the expected compiler diagnostic counts as red).
   - If pre-implementation failure was not captured, state that explicitly—never fabricate retroactive red-light evidence.
2. **G3 — Falsifiable Negative Claims**:
   - Claiming "cannot be done / untestable / blocked / needs rewrite" requires a concrete, runnable or observable condition that would falsify that claim.
3. **2-Strike Pivot (Anti-Spinning)**:
   - If 2 consecutive test/probe iterations produce no new information (same failure signature / unchanged hypothesis), **stop tweaking parameters**. Read +/-50 lines of surrounding callers/callees or ask a fresh-context subagent one question: *"Given this symptom and what was tried, what would you probe first?"*
4. **G1 — Independent Exit Verification (Beyond Unit Mocks)**:
   - Unit tests passing on mocks do not certify runtime/deploy changes. For runtime, container, CLI, or DB work, run real-dependency integration / assembly verification (`selfcheck`, temp DB, canary) with **0-SKIP** (`SKIP` is never counted as pass).
   - Before claiming sprint/loop completion, commit to a clean tree (`candidate_sha`) and verify via `devflow_check.py --mode close --run-cmd "<native_test_cmd>"` (or hand off to `cross-review-gate` / `sprint-close-auditor` for non-author re-execution on `candidate_sha`).

## Mandatory Burden-of-Proof Downgrade Table
Whoever makes a claim owns its evidence. Without matching current-HEAD proof, downgrade strictly:
- `done` -> `implemented but unverified`
- `root cause` -> `working hypothesis`
- `GO` -> `needs more evidence`
- `ship-safe` -> `needs rollout guardrail`

## Workflow

### 1) Ask Phase (Bounded Plan First)
- **Read-only brake (misroute guard)**: if the user only asked why an error occurred or to inspect output *without instructing code changes*, output the evidence timeline, competing hypotheses, and minimal verification command, then **stop in Ask phase—do NOT edit files**.
- Read `AGENTS.md` (fallback `CLAUDE.md`), `docs/sprint/sprintN.md`, `docs/task/progress.md`, and active pitfalls (`docs/task/pitfalls.md` or `docs/qa/pitfalls.md`).
- State scope, non-goals, affected files, pitfalls hit, and bounded iteration plan (`<= ~400 LOC` per unit).

### 2) Code Phase (Observed Red -> Minimal Green -> Refactor)
Repeat until all scoped tasks pass:
1. Pick the smallest unfinished Pack/item from the progress cursor.
2. Observe red (G2), implement the minimal change to turn green, run targeted native tests first then broader regression suite.
3. Fix failures by root cause—never bypass checks, never weaken assertions or add unexempted `skip/ignore` to force green.
4. For bug fixes, record/update the root cause in active `pitfalls.md`.
5. Run lightweight diff self-check before commit:
   ```bash
   python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py --mode diff --repo .
   ```
6. Update `docs/task/progress.md` (keep cursor concise; archive old rounds when >100 lines).

## Response Contract
1. Current loop state (task, test status, blockers)
2. Actions executed this round (including observed-red signature when applicable)
3. Evidence (native commands, exit codes, touched files, commit SHA)
4. Next concrete action

## Safety Rails
- No unrelated refactors during loop mode.
- Follow project `AGENTS.md`/`CLAUDE.md` conventions over personal preference.
- Respect hardware concurrency ceiling (`<=4` parallel subagents).
