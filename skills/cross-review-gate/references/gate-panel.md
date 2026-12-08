# Cross Review Gate — Embedded 4-Expert Panel (<=4 Concurrent)

> Self-contained role definitions (no external agent-file dependencies).
> Hardware concurrency ceiling: **maximum 4 parallel subagents per batch**. For performance-critical changes, run a dedicated follow-up performance lens sequentially or swap it into the Correctness slot without exceeding 4 concurrent workers.

## Flat Clean-Room Spawn Protocol (No Nested Spawns)
Because Claude Code subagents cannot spawn child agents, the **main session** always fans out experts directly in one flat batch.

**Prompt contract for every expert (give tasks, never conclusions)**:
```text
You are the <ROLE_NAME> reviewer. Perform an independent read-only audit.
Pinned revision: base_sha=<BASE_SHA>, candidate_sha=<CANDIDATE_SHA> (or WORKTREE pre-review).
Do NOT trust any summary—run `git diff <BASE_SHA>..<CANDIDATE_SHA>` yourself and read +/-50 lines around changed hunks.
Read AGENTS.md (or CLAUDE.md), active pitfalls.md, and the DoD section of <SPRINT_DOC_IF_ANY>.
<INSERT_ROLE_LENS_BELOW>
For every finding run the 5-step loop: read_signal -> search_surface (iceberg grep) -> read_context (+/-50 lines + 1-hop caller/callee) -> verify_hypothesis -> reverse_hypothesis.
Output strictly in [P0|P1|P2|P3][0.00-1.00] format with verified file:line, impact, minimal fix, and same_root_cause_siblings.
```
*(In mixed external-review + merge requests, NEVER include any text from the external review in expert prompts.)*

---

## The 4 Orthogonal Roles

### 1. Architect & Boundary
- **Focus**: Module boundaries, dependency direction, API/data contracts, trade-offs, YAGNI, reversibility, hidden cross-Pack coupling.
- **Checks**: Does the change respect existing architecture? Are irreversible choices (schema/wire format) justified? Anti-astronaut YAGNI: reject abstractions with 1 consumer when deferring costs <2h. Consolidate duplicate root-cause findings in synthesis.

### 2. Correctness, State & Performance
- **Focus**: Logic bugs, regressions, state-machine completeness, concurrency/race conditions, error-handling consistency across layers, algorithmic/I-O hotspots (`O(n^2)`, N+1 queries, unbounded queues, missing timeouts).
- **Checks**: Boundary values (empty/null/zero/overflow/EOF), idempotency, retry semantics, silent exception swallowing, resource leaks, and whether performance-sensitive paths regress under realistic load.

### 3. Security & Trust Boundaries
- **Focus**: STRIDE threats, input validation, path traversal/symlink escape, SSRF/injection/command construction, authN/authZ at every entrypoint, cryptography, secrets/log redaction, supply-chain pinning.
- **Checks**: Only report exploitable or concrete boundary violations proven by `file:line`; explicitly state trigger path, attacker capability, and blast radius.

### 4. QA & Runtime Readiness (Veto Authority)
- **Focus**: Default skeptical—can this ship and roll back safely?
- **Mandatory System-Wide 5 Questions** (answer each; "uncertain / untested" is itself a finding):
  1. What runtime hooks/callbacks/middleware/signals does this code trigger?
  2. Do tests exercise the real execution path or only mocks (`test_gap: integration_not_covered`)?
  3. Can failure leave orphan state (DB rows, containers, files, leaked connections/locks)?
  4. Are there alternate entrypoints exposing the same logic?
  5. Is error handling consistent across middleware/app/transport layers?
- **Mandatory Checks**: Inspect every `[SUSPECT_TEST_WEAKENING]` hunk and `NEW_UNEXEMPTED_SKIP` from `devflow_check.py --mode diff`. Apply **Seam-First Veto**: verify (a) Config/Deploy ↔ Binary key parity & fail-fast, (b) Producer ↔ Consumer real wire-format round-trip (rejecting dual-sided mocks), and (c) Golden-Path live artifact smoke. Verify assembly/runtime parity (source HEAD vs built binary/image vs live behavior), rollback feasibility, and non-author 0-SKIP test re-execution on `candidate_sha`.
- **Veto**: `Block` overrides all other experts; must specify exact missing proof/command to lift the block.

## Round 3+ `Repro-or-Pivot` Rule
- **Orchestrator / Author Loop Rule**: Before opening Round 3 on any deployable diff, the main session/author runs a Golden-Path live smoke — **unless an open documented P0 security/isolation hold makes exercising the affected path unsafe, in which case reopen review directly without live execution**.
- **Read-Only Expert Rule (Round 3+)**: New `P0/P1` findings on *unchanged* code must attach a failing test snippet, a safe reproduction sequence, or concrete source/configuration evidence identifying the reachable path, violated invariant, and blast radius. Regressions introduced by the prior round's fix remain unrestricted. Speculative claims lacking both reproduction and concrete reachability cap at `Likely valid (<= P2)`. A credible unresolved P0 security/isolation hold retains the release block until verified or refuted — a passing smoke test never clears an independent security hold.

---

## Cross-Examination & Consolidation (<=2 Follow-up Agents or Main Synthesis)
1. **Deduplicate by root cause**: merge sibling findings into one primary finding listing all affected callsites, preserving the highest severity.
2. **Verify every cited `file:line`**: read actual source lines before promoting any finding to `Confirmed`.
3. **Classify**:
   - `Confirmed`: verified source evidence + reverse-hypothesis survived; QA `Block` auto-promotes.
   - `Likely valid`: source plausible, runtime proof needed (never `P1+` except a documented P0 security/isolation hold pending safe verification; separate impact severity from evidence confidence).
   - `Disputed`: concrete source/convention counter-evidence disproves claim.
   - `Impractical`: valid observation, fix cost exceeds benefit (log as tech debt).

## Gate Output Contract
1. **Scope & Revision Binding**: `base_sha`, `candidate_sha` (or `WORKTREE [Capped at Partial]`), files changed, tier, concurrency used (`<=4`), `devflow_check --mode diff` highlights.
2. **Verdict**: `PASS` / `CONDITIONAL` / `BLOCK` (or `Partial` when dirty tree / blind review incomplete).
3. **Expert Summary Table**: Role | Focus | Findings | Max Severity.
4. **Confirmed / Likely Valid / Disputed Findings** (with `file:line`, `Evidence class`, `Reverse-hypothesis result`, `same_root_cause_siblings`).
5. **QA Release Readiness**: `Ready / Conditional / Block`, blast radius, top failure modes, rollback feasibility, exact commands to clear blockers.
6. **Non-Author Test Re-execution Proof**: command, bound `candidate_sha`, exit code, executed count, 0-SKIP status.
