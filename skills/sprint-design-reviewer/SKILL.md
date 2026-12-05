---
name: sprint-design-reviewer
description: Evidence-based design review of sprint specs before coding. Verifies architecture boundaries, Pack 8-element contracts, DoD testability, reverse-order hypotheses, and runtime/rollback readiness with <=3 parallel experts. Outputs GO, PARTIAL, or NO-GO.
---

# Sprint Design Reviewer

## Goal
Produce an evidence-backed design readiness verdict (`GO` / `PARTIAL` / `NO-GO`) for a sprint document before implementation starts.

## Trigger shortcuts
- `/sprint-design-reviewer sN review` / `review sprintN.md`
- Default mapping: `sprintN` -> `docs/sprint/sprintN.md`
- Optional `--type strategy|hybrid` loads `references/strategy-panel.md` (default is `engineering`).

## Workflow

### Step 0: Shared baseline & mechanical pre-check
1. Read project entry doc first: `AGENTS.md` (fallback `CLAUDE.md`), then `docs/sprint/sprintN.md`, `docs/task/progress.md`, and active pitfalls (`docs/task/pitfalls.md` or `docs/qa/pitfalls.md`).
2. Run deterministic pre-check (verifies declared existing code paths and Pack DoD/rollback presence without flagging `to-create` files):
   ```bash
   python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py --mode design --repo . --sprint docs/sprint/sprintN.md
   ```
3. Classify each Pack by risk tier:
   - `T1`: low-risk single-module change.
   - `T2`: multi-file or interface/data-contract change.
   - `T3`: touches runtime core, deploy path, auth/security boundary, default config, schema migration, or requires `GO/NO-GO`.
   - Every `T2/T3` Pack must satisfy the **8-element contract**: `WHY` / `WHAT` / `WHERE` / `HOW MUCH` / `TRUTH / PROXY` / `PITFALLS HIT` / `DONE` / `DON'T`. Missing `DONE` or `TRUTH / PROXY` on a production-affecting Pack is at least `P1`.

### Step 1: Independent parallel expert review (<=3 concurrent)
Read `references/panel-roles.md`. Spawn at most **3 parallel subagents** (respecting the machine `<=4` concurrency ceiling):
1. **Architect** — design rationality, module boundaries, trade-offs, YAGNI, reversibility, Pack dependency ordering.
2. **Implementation & Contract Reviewer** — code path existence, schema/interface sufficiency, DoD executability, fresh-agent ambiguity check.
3. **QA & Runtime Risk Lead** — testability (unit vs real-dependency integration, 0-SKIP), blast radius, failure modes, rollback feasibility (has veto on rollout safety).

*(If the sprint is quantitative/trading strategy work or `--type strategy|hybrid` is passed, read `references/strategy-panel.md` and swap/extend within the `<=4` concurrency cap.)*

**Independence discipline**:
- **Give tasks, never conclusions**: feed each expert the sprint doc, shared baseline paths, and their role lens—never pre-seed conclusions.
- **Reverse-hypothesis pass (mandatory)**: explicitly test Pack ordering ("if reversed, is boundary/testability better or worse?"), opposite refactor routes, and whether any "freeze X for now" is true containment vs hidden debt transfer.
- **DoD oracle check**: every Pack needs a direct executable oracle (test command, diff oracle, artifact path, or runtime/selfcheck probe). Adjectives like "cleaner/easier" are not DoD.

### Step 2: Cross-examination & source verification
1. Compare findings across experts; every `Confirmed` finding must cite verified `file:line` or `docs/sprint/sprintN.md:section`.
2. Distinguish finding types explicitly: `design flaw` / `doc inconsistency` / `missing evidence gate` / `oversized pack`.
3. Filter false positives against `AGENTS.md` and `pitfalls.md`; flag any Pack exceeding `<=1 day / <=2 PR` sizing unless justified.

### Step 3: Verdict & report
Verdict vocabulary (single unified scale):
- **`GO`**: zero Confirmed P0/P1 blockers; every Pack is execution-ready with testable DoD.
- **`PARTIAL`**: minor fixes or doc-only closures needed before/during start; list must-fix items and separate "doc-only closure" from "real implementation risk".
- **`NO-GO`**: blocking design flaw, unverified irreversible lock-in, missing safety rollback, or QA rollout veto.

Output sections:
1. `Verdict: GO / PARTIAL / NO-GO` + Sprint type & panel used
2. Pack readiness table (`Pack | Tier | execution_ready | DoD_testable | boundary_cut_ok | size_realism | split_or_merge_advice`)
3. `Confirmed Findings` (`[Px][confidence][role]` + evidence + impact + concrete fix)
4. `Disputed / Rejected` (with counter-evidence)
5. `Must-fix before coding` (split into **Implementation Risks** vs **Doc-Only Closures**)

## Safety rails
- Read-only review skill: never modify sprint docs or code during review.
- Verify cited code paths directly in the repo; never trust doc claims at face value.
- Missing evidence downgrades confidence—never fabricate pass verdicts.
