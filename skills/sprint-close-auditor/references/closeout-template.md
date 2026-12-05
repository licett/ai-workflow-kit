# Sprint Closeout Audit Template

## Verdict Rules
- **`Complete`**: `devflow_check.py --mode close --run-cmd` exits `0` on clean immutable `candidate_sha`, zero open `P0/P1`, runtime/build parity verified (when applicable), and any deferred `P2/P3` items carry explicit risk rationale.
- **`Partial`**: zero `P0`, but open `P1/P2` gaps, unarchived ledger, dirty tree, or missing non-author rerun on current `HEAD`.
- **`Blocked`**: any open `P0` gap or failing acceptance/runtime check.

## Report Skeleton

```markdown
# Sprint N Independent Closeout Audit

> **Audit Baseline**
> - **Implementation Repo**: `<path>` branch `<branch>` @ `<candidate_sha>` (range `<base_sha>..<candidate_sha>`, clean tree, freeze tag `<tag>`)
> - **Ledger Repo** *(if separate)*: `<path>` branch `<branch>` @ `<ledger_sha>` (clean tree)
> - **Build / Runtime Parity** *(if deployed)*: image/binary SHA-256 + VCS revision + `selfcheck`/soak summary
> - **Mechanical Gate (`devflow_check.py --mode close`)**: `PASS / BLOCK` | cmd=`<native_test_cmd>` | exit=`0` | executed=`N` | skipped=`0` | bound_sha=`<candidate_sha>`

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
