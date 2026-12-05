---
name: adversarial-cross-model-review
description: Source-verified audit of external model, PR-bot, or peer review findings (GPT, Gemini, Bugbot, human comments). Use when the user pastes external claims to verify, challenge, or decide whether to adopt. Locks scope strictly and enforces Pre-CONCEDE omission hunting.
---

# Adversarial Cross-Model Review

Verify every pasted external finding against actual source code, specs, or runtime output and issue `Adopt / Partial / Reject / Defer`—preventing both sycophantic over-conceding and defensive dismissal.

## Step 0: Mixed-Request Symmetry Handshake (MANDATORY)
If the user BOTH pastes external findings AND asks to merge/ship/`GO/NO-GO`:
- This thread is already tainted—**never self-review code here, and never do nested subagent spawns**.
- Formal `GO` requires a clean tree + immutable `(base_sha, candidate_sha)` (dirty `WORKTREE` pre-review is capped at `Partial`).
- Directly **flat-fan-out <=4 clean-room experts** (`cross-review-gate` panel) with ONLY `(role_definition, base_sha, candidate_sha, AGENTS.md/CLAUDE.md, original DoD)`—**zero external text, zero pre-computed diff** (experts run `git diff <base_sha>..<candidate_sha>` themselves). Seal the blind report against `candidate_sha` first, THEN audit external findings below; QA `BLOCK` vetoes all. Without clean-room isolation, mark **"Independent blind review incomplete"** and cap at `Partial`.

## Pure External Claim Audit (Scope-Locked)
1. **Strict scope lock**: audit ONLY submitted claims—never expand into a full repo review, and never assume a `git diff` exists (claims may target specs, docs, or legacy code).
2. **Baseline**: read `AGENTS.md` (fallback `CLAUDE.md`), active `pitfalls.md`, and relevant sprint/spec doc.
3. **Normalize**: list `F1..Fn` (claimed severity, one-line claim, cited location, proposed fix).
4. **Verify in source (never by plausibility)**:
   - Read `+/-50` lines around cited lines; test counter-hypotheses (real bug vs convention misread vs stale line vs different root cause vs already tested vs out of scope).
   - **No-messenger rule**: never relay external options asking *"what do you think?"*—present your independently verified verdict and recommendation.

## Mandatory Pre-CONCEDE Omission-Hunting Checklist
External models are most often wrong **by omission** (citing real `file:line X` while omitting contradicting clause/code `Y`). Before ANY `Adopt` / `CONCEDE`:
1. Frame the claim as a falsifiable hypothesis.
2. Run **>=1 NEW tool call** beyond what was cited (repo-wide `grep` for the symbol/clause, sibling callers/specs, or running the cited command) to hunt counter-evidence or common-source bias (code + its own mirror test are not independent witnesses).
3. Draft a 1–2 line **Attempted DISPUTE** first; `Adopt` only if the dispute fails against your own tool output.
4. Cite **your own tool output**. Process theater without new tool calls is forbidden.

## Verdicts & Output
- **`Adopt`**: source-confirmed + survived omission hunt & reverse-hypothesis.
- **`Partial`**: direction valid, diagnosis/fix adjusted (provide corrected patch).
- **`Reject`**: disproved (`source_contradicts` | `convention_misread` | `already_handled` | `out_of_scope` | `theoretical_only`); note if `out_of_scope` appears valid elsewhere.
- **`Defer`**: needs runtime proof—**must give exact runnable command/grep/assertion** and confirm/refute criteria.

Output: (1) Counts table (`Adopt/Partial/Reject/Defer`); (2) `F1..Fn` verdicts with own tool output, `file:line`, attempted dispute, action; (3) Executable `Adopt` list + `Defer` commands + concise adjacent risk note.
