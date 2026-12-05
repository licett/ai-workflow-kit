# Code Review Checklists (Stack-Selective)

Select ONLY the sections matching the language and risk surface in scope.

## 1. Universal Correctness & Reliability
- Behavior change is intentional and backed by tests exercising real behavior, not mocks of the unit under test.
- Edge cases covered: empty/null/zero, partial reads/EOF, timeout, retry/backoff, idempotency, concurrency/races.
- Failure paths clean up state (transactions, temp files, locks, subprocesses, containers).
- Errors return actionable context without leaking secrets, stack internals, or credentials.

## 2. Go / Rust / Systems
- Go: check `go test -race`, context cancellation propagation, goroutine leaks, slice/rune boundary handling, symlink-safe filesystem ops (`os.Root` / path containment), error wrapping (`%w`) vs silent discard.
- Rust: avoid `unwrap()`/`expect()` on untrusted input, check integer overflow/casts, `unsafe` invariants, lock ordering across `.await`.

## 3. TypeScript / Frontend / Node
- Strict null/undefined handling at API boundaries (`undefined` vs `0` vs `""` semantics in forms/payloads).
- Race conditions in async state updates / stale closures / cleanup on unmount.
- XSS/injection hygiene, i18n/build/typecheck (`tsc`, linter, build) green.

## 4. Python
- Public boundaries have coherent type annotations; no mutable default arguments.
- Specific exception catching (no bare `except:` hiding bugs); context managers (`with`) for resources.
- No blocking I/O on `async` event loops; `Decimal` for exact monetary/precision math.

## 5. Security & Trust Boundaries
- Inputs validated at trust boundaries; parameterized SQL/command args (never shell-concat untrusted strings).
- AuthN/AuthZ enforced server-side on every entrypoint (including batch/restart/admin routes).
- Outbound requests guarded against SSRF / DNS rebinding / redirect bypass; secrets excluded from logs, git, and images.

## 6. Tests & Observability
- Bug fixes include a regression test that fails before the fix and passes after.
- No vacuous assertions (`assert True`), flaky `sleep` assertions, or unexempted `skip/ignore`.
- High-risk runtime changes include structured logs/metrics and a reversible rollout switch.
