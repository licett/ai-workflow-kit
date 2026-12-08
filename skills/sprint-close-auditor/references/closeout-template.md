# Sprint Closeout Audit Template

## Verdict Rules
- **`Complete`**: `devflow_check.py --mode close --release-close --run-cmd` (plus verifier-owned `--live-profile` / `--live-script` for deploy/production sprints) exits `0` on clean immutable `candidate_sha` (`formal_release_bound=true`), zero open `P0/P1`, runtime/build parity verified (when applicable), and any deferred `P2/P3` items carry explicit risk rationale.
- **`Partial`**: zero `P0`, but open `P1/P2` gaps, unarchived ledger, dirty governance tree, missing non-author rerun on current `HEAD`, or airgapped sandbox pending independent live gate (`MISSING_LIVE_VERIFICATION`).
- **`Blocked`**: any open `P0` gap or failing acceptance/runtime check.

## Two-Stage Airgapped Handoff (`Partial -> Complete`)
1. **Stage 1 (Airgapped Auditor)**: Runs `devflow_check.py --mode close --release-close ...` without live access (receiving `exit 1, verdict_cap=Partial, MISSING_LIVE_VERIFICATION`); because `--release-close` suppresses `--run-cmd` when `--live-profile` is absent, also attach a separate candidate-bound unit-test receipt (e.g., `devflow_check.py --mode close` unit run bound to the same `candidate_sha`) before signing *"Code/doc/unit verified; pending independent live gate."*
2. **Stage 2 (Non-Airgapped Verifier / CI Runner)**: Executes `devflow_check.py --mode close --release-close --repo <impl_repo> [--ledger-repo <ledger_repo> --expected-ledger-head <ledger_sha>] --base <base_sha> --expected-head <candidate_sha> --sprint <sprint.md> --live-profile <verifier_profile.json> --run-cmd "<native_test_cmd>"`. The probe runs from an immutable `<head_sha>` Git object snapshot (`git ls-tree` + `git cat-file --batch`, immune to `.gitattributes`; `--live-ro-snapshot` + `--require-ro-snapshot` when kernel-enforced RO isolation is required) and emits strictly anchored stdout lines:
   - `DEVFLOW_LIVE_TARGET=<target_id>` (exact match with `expected_target`)
   - `DEVFLOW_LIVE_REVISION=<40-char-lowercase-sha>` (exact match with `head_sha`, never injected via env)
   - `DEVFLOW_LIVE_CHECK_PASS=<check_id>` (exact set equality with `required_checks`)
   - `DEVFLOW_LIVE_CHECKS=<N>` (exact count matching emitted pass lines; `exit_code != 0` unconditionally vetoes)

## Report Skeleton

```markdown
# Sprint N Independent Closeout Audit

> **Audit Baseline**
> - **Implementation Repo**: `<path>` branch `<branch>` @ `<candidate_sha>` (range `<base_sha>..<candidate_sha>`, clean tree, freeze tag `<tag>`)
> - **Ledger Repo** *(if separate)*: `<path>` branch `<branch>` @ `<ledger_sha>` (clean governance scope)
> - **Build / Runtime Parity** *(if deployed)*: image/binary SHA-256 + VCS revision + `DEVFLOW_LIVE_*` structured receipt (`target`, `live_revision`, `passed_check_ids`, `script_git_blob_sha`)
> - **Mechanical Gate (`devflow_check.py --mode close --release-close`)**: `PASS / BLOCK` | `formal_release_bound=true/false` | `cmd_sha256=<sha>` | exit=`0` | executed=`N` | skipped=`0` | bound_sha=`<candidate_sha>`

## 0. Verdict Transition (if initial audit was Partial)
- **Initial Verdict**: `Partial` (`0xP0 / NxP1 / MxP2 / KxP3`)
- **Final Verdict**: `Complete` (after closing P1/key P2 on `<final_sha>` and recording deferred items below)

| ID | Finding | Disposition |
|---|---|---|
| P1-1 | ... | Closed in `<sha>` / Deferred to Sprint N+1 (rationale) |

## 1. Completion Matrix
| Pack / Task | Doc Status | Code Evidence | Test & Runtime Evidence | Audit Status |
|---|---|---|---|---|
| ... | done | `path:line` | `<cmd>` (0-SKIP) + runtime probe | PASS / GAP |

## 2. Findings by Severity
- `[P1][0.88]` Title — `path:line`
  - Impact: ...
  - Required action: ...

## 3. Deferred to Sprint N+1 & Residual Risks
- ...

## 4. Compound Knowledge
- `pitfalls.md` updated: yes/no (cards touched)
- `progress.md` archived/updated: yes/no
```
