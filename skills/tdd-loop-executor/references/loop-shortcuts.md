# Dev Flow v3 — One-Line Entry & Loop Shortcuts

## Standard Dev Flow Entries
- `/sprint-design-reviewer sN review`: design review (`GO / PARTIAL / NO-GO`, <=3 experts).
- `/tdd-loop-executor sN go`: Ask-to-Code loop with observed-red TDD and progress sync.
- `/tdd-loop-executor continue`: resume from `docs/task/progress.md` next action.
- `/cross-review-gate`: code review (inline Quick for low-risk edits; risk-first auto-escalation to <=4 expert Gate).
- `/adversarial-cross-model-review`: source-verified audit of external model/PR-bot findings (`Adopt / Partial / Reject / Defer`).
- `/sprint-close-auditor sN close`: closeout audit with mechanical `--run-cmd` verification (`Complete / Partial / Blocked`).

## Fixed Prompt Templates

### Start bounded loop
```text
Use /tdd-loop-executor.
Goal: <goal>
Scope: <files/modules>
DoD: <executable acceptance commands and artifact paths>
Start Ask phase first, then run observed-red TDD until verified completion.
```

### Root-cause fix (explicit code-change authorization)
```text
Use /tdd-loop-executor.
Issue: <error signature / failing test>
Reproduce with observed red first, confirm root cause, apply minimal fix, add regression test, verify 0-SKIP green, and sync progress/pitfalls.
```
