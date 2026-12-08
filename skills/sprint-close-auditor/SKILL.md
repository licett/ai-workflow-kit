---
name: sprint-close-auditor
description: Evidence-backed sprint closeout audit reconciling sprint docs, code, mechanical test re-execution, dual-repo baselines, and runtime/image parity. Use when verifying whether a sprint is truly Complete, Partial, or Blocked before freezing a release tag.
---

# Sprint Close Auditor

## Goal
Issue a verifiable closeout verdict (`Complete` / `Partial` / `Blocked`) backed by independent mechanical test execution on an immutable commit—never by self-reported prose.

## Trigger shortcuts
- `/sprint-close-auditor sN close` / `closeout sprintN` -> maps to `docs/sprint/sprintN.md`.

## Workflow

### Step 1: Scope & baseline setup
- Read `AGENTS.md` (fallback `CLAUDE.md`), `docs/sprint/sprintN.md`, `docs/task/progress.md`, and active `pitfalls.md` (`docs/task/` or `docs/qa/`).
- Identify repository topology: single repo vs **dual-repo** (separate decision/ledger repo and implementation repo). Record branch, resolved immutable `base_sha`, `candidate_sha`, and baseline tag for each repo.

### Step 2: Mandatory mechanical closeout gate (Non-Author Re-Execution)
Run the closeout checker against the implementation repo with the native test command (never infer pass from prose):
```bash
python3 ~/.claude/skills/sprint-close-auditor/scripts/devflow_check.py \
  --mode close --release-close --repo <impl_repo> \
  [--ledger-repo <ledger_repo> --expected-ledger-head <ledger_sha>] \
  --base <base_sha> --expected-head <candidate_sha> \
  --sprint docs/sprint/sprintN.md [--live-profile <profile.json>] \
  --run-cmd "<native_test_cmd>"
```
**Hard blockers (`exit 1` -> verdict capped at `Partial`/`Blocked`)**:
- Dirty tree (impl repo, or active/loaded governance scope in ledger repo)
- `HEAD != expected candidate_sha`, missing `--run-cmd`, non-zero exit, `0` tests, or unexempted `SKIP`
- Declared existing file missing in sprint spec
- Formal `Complete` requires `--release-close` (`--sprint`, `--base`, `--expected-head`, dual-repo `--expected-ledger-head`); deploy/production sprints require verifier-bound `--live-profile` + `--live-script` passing exact checks & target (airgapped sandboxes cap at `Partial`, never `Complete` from prose or unsigned files).

*(Doc line-count checks emit warnings only; never delete context for length warnings.)*

### Step 3: Code, runtime & build parity reconciliation
1. Enumerate every sprint Pack and DoD item; verify code evidence (`file:line`) and test evidence against reality—flag doc/code drift.
2. **Runtime & artifact parity** (for deployed services/containers/binaries): verify `source HEAD SHA == built binary/image VCS revision == live soak/canary/selfcheck evidence`. Source HEAD passing unit tests does NOT prove runtime parity.
3. **Secret & migration hygiene**: confirm zero leaked secrets/credentials and verify DB/config migration boundaries match sprint scope.

### Step 4: Severity & burden-of-proof classification
- `P0` Blocking: marked done but missing core behavior, failing test/runtime check, security/isolation regression, or unverified irreversible change.
- `P1` High: implemented but missing required acceptance test/guard, unarchived closeout ledger, or unresolved review finding.
- `P2` Medium: doc/metric wording drift, bounded non-blocking UX/edge mismatch.
- `P3` Low: minor cleanup.
- **Burden-of-proof downgrade**: any claim lacking current-HEAD proof downgrades (`done -> implemented but unverified`, `GO -> needs more evidence`).

### Step 5: Closeout transition loop (`Partial -> Complete`)
If initial audit is `Partial` (zero `P0`, open `P1`/key `P2`):
- Record the initial finding table (`Partial`).
- After fixes are committed to a new clean `candidate_sha` (or non-blocking `P2/P3` items are explicitly deferred to Sprint N+1 with documented risk & owner rationale), re-run Step 2 on the final `candidate_sha`, verify closure, and record the **Verdict Transition (`Partial -> Complete`)** plus freeze tag.

### Step 6: Output (see `references/closeout-template.md`)
1. Audit baseline (single/dual repo, immutable SHAs, image/binary digests if applicable)
2. Verdict & disposition table (including `Partial -> Complete` transition if resolved)
3. Task-by-task completion matrix (`Task | Doc Status | Code Evidence | Mechanical Test & Runtime Evidence | Audit Status`)
4. Findings by severity (`P0-P3`) with `file:line`
5. Deferred items carried to Sprint N+1 (explicit risk rationale)
6. Compound knowledge: pitfalls/memory updated this sprint
