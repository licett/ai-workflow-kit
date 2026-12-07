#!/usr/bin/env python3
"""
Deterministic mechanical checker for Dev Flow v3 (design / diff / close).
Zero external dependencies (Python 3 stdlib only).

Strict mode isolation:
- design: verifies explicitly declared existing paths (skipping to-create/new) & Pack DoD presence.
- diff:   NEVER exits 1 for dirty worktree or missing independent rerun; outputs structured review
          signals (skip additions, [SUSPECT_TEST_WEAKENING] hunks, large diff, redacted secret hints).
- close:  THE hard release gate (exit 1 on dirty worktree, SHA mismatch, missing --run-cmd,
          test failure, 0 tests executed, or unexempted SKIP in test output).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any


SKIP_LINE_RE = re.compile(
    r"(?:\bt\.Skip(?:Now|f)?\s*\(|pytest\.skip\s*\(|@pytest\.mark\.skip\b|"
    r"@unittest\.skip\b|\b(?:it|test|describe)\.skip\s*\(|#\[ignore(?:\s*\()?\])"
)
EXEMPT_RE = re.compile(r"(?:EXEMPT:|skip-exempt|ALLOW_SKIP)", re.I)

ASSERT_RE = re.compile(
    r"(?:\bassert\b|\bassertEqual\b|\bassertTrue\b|\bassertFalse\b|\bassertRaises\b|"
    r"\bpytest\.raises\s*\(|\brequire\.[A-Z]\w*\(|\bassert\.[A-Z]\w*\(|\bexpect\s*\(|"
    r"\bt\.(?:Error|Errorf|Fatal|Fatalf)\s*\(|\bassert_eq!\b|\bassert_ne!\b|\bassert!\b)"
)
HELPER_CALL_RE = re.compile(
    r"(?:\b(?:check|verify|assert|require|expect|validate)[A-Z_]\w*\s*\(|\bt\.Helper\s*\()"
)

SECRET_PATTERNS: list[tuple[str, re.Pattern[str], bool]] = [
    ("PRIVATE_KEY_HEADER", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"), True),
    ("AWS_ACCESS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), False),
    ("GITHUB_PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[A-Za-z0-9]{20,}\b"), False),
    ("OPENAI_LIKE_KEY", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), False),
    (
        "REAL_JWT",
        re.compile(r"\beyJ[A-Za-z0-9_-]{12,}\.eyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b"),
        False,
    ),
]
SAFE_PLACEHOLDER_RE = re.compile(
    r"(?:example|dummy|synthetic|placeholder|fake|redacted|test[_-]?key|xxxx|0000|your[_-])",
    re.I,
)

TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:go|py|rs|ts|js)|"
    r"[^/]+\.(?:test|spec)\.(?:ts|tsx|js|jsx|mjs|cjs)|tests?/[^/]+)$"
)
IMPL_EXT_RE = re.compile(r"\.(?:go|py|ts|tsx|js|jsx|rs|java|c|cpp|h|hpp|rb|php|sh)$")


def run_cmd(cmd: list[str] | str, cwd: Path, shell: bool = False) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        shell=shell,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr


def git_rev_parse(repo: Path, ref: str) -> str | None:
    rc, out, _ = run_cmd(["git", "rev-parse", "--verify", ref], repo)
    return out.strip() if rc == 0 else None


def git_status_porcelain(repo: Path) -> list[str]:
    rc, out, _ = run_cmd(["git", "status", "--porcelain"], repo)
    if rc != 0:
        return [f"GIT_STATUS_ERROR(rc={rc})"]
    return [line for line in out.splitlines() if line.strip()]


def redact(secret: str) -> str:
    if len(secret) <= 8:
        return "***"
    return f"{secret[:4]}...{secret[-2:]}"


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE_RE.search(path))


def is_impl_file(path: str) -> bool:
    if is_test_file(path):
        return False
    return bool(IMPL_EXT_RE.search(path))


def find_pitfalls_file(repo: Path) -> Path | None:
    for rel in ("docs/task/pitfalls.md", "docs/qa/pitfalls.md", "pitfalls.md"):
        p = repo / rel
        if p.is_file():
            return p
    return None


def parse_explicit_existing_paths(sprint_text: str) -> tuple[list[str], list[str]]:
    """Extract paths ONLY from explicit WHERE/Modify/Existing lines, skipping new/to-create items."""
    existing_candidates: list[str] = []
    skipped_new: list[str] = []
    in_where_block = False
    # Capture full backtick span so both `path` (to-create) and `path (to-create)` are handled safely
    backtick_re = re.compile(r"`([^`]+)`")
    path_extract_re = re.compile(r"^([A-Za-z0-9_./-]+\.[A-Za-z0-9_-]+(?::\d+(?:-\d+)?)?)")
    new_marker_re = re.compile(
        r"(?:\bnew\b|to[- ]?create|待新建|新建|新增文件|新增|创建|[（(]\s*新\s*[）)]|will create|create:)", re.I
    )
    where_header_re = re.compile(
        r"^(?:(?:#{1,6}|[-*+])\s*)?(?:\*\*)?(?:WHERE|Modify|Existing|改动文件|修改文件|范围边界)\b", re.I
    )

    for raw in sprint_text.splitlines():
        line = raw.strip()
        if where_header_re.search(line):
            in_where_block = True
        elif line.startswith("#") or (in_where_block and line == ""):
            in_where_block = False
        elif in_where_block and re.match(r"^(?:[-*+]\s*)?(?:\*\*)?(?:WHY|WHAT|HOW|TRUTH|PITFALL|DONE|DON'T|DoD|Rollback|风险|产物)\b", line, re.I):
            in_where_block = False

        if not in_where_block:
            continue

        for m in backtick_re.finditer(line):
            span = m.group(1).strip()
            pm = path_extract_re.match(span)
            if not pm:
                continue
            token = pm.group(1).split(":", 1)[0]
            if token.startswith(("http", "/tmp/", "var/", "dist/")):
                continue
            if "/" not in token and not token.endswith((".md", ".py", ".go", ".ts", ".js", ".rs", ".sh", ".json", ".yaml", ".yml", ".toml")):
                continue
            # Check new/to-create marker inside the backtick span OR in the token's local comma/semicolon clause
            left = max(line.rfind(",", 0, m.start()), line.rfind(";", 0, m.start()), line.rfind("、", 0, m.start()))
            right_candidates = [idx for idx in (line.find(",", m.end()), line.find(";", m.end()), line.find("、", m.end())) if idx != -1]
            right = min(right_candidates) if right_candidates else len(line)
            clause = line[left + 1 : right]
            if new_marker_re.search(span) or new_marker_re.search(clause):
                skipped_new.append(token)
            else:
                existing_candidates.append(token)

    return sorted(set(existing_candidates)), sorted(set(skipped_new))


PACK_HEADER_RE = re.compile(r"^(#{2,4})\s+((?:Pack\b|D\d+[a-z]?\b|P\d+\b|Wave\s*\d+\b)[^\n]*)", re.I)
PACK_PLACEHOLDER_RE = re.compile(
    r"^(?:tbd|todo|<待填[^>]*>|待填|待补充|\{[^}]+\}|\.\.\.|—|-|_+|xxx+)$", re.I
)

FIELD_SPECS: list[tuple[str, re.Pattern[str]]] = [
    ("WHY", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?WHY(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("WHAT", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?WHAT(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("WHERE", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?WHERE(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("HOW MUCH", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?HOW\s+MUCH(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("TRUTH / PROXY", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?TRUTH(?:\s*/\s*PROXY)?(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("PITFALLS HIT", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?PITFALLS?(?:\s+HIT)?(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("DONE", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?DONE(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("DON'T", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?DON['’]?T(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
    ("Rollback", re.compile(r"^(?:[-*+]\s*|#{3,6}\s*)?(?:\*\*)?(?:Rollback|回滚|降级策略?)(?:\*\*)?\s*(?::|：)?\s*(.*)$", re.I)),
]

TIER_REQUIRED_FIELDS: dict[str, list[str]] = {
    "T1": ["WHAT", "WHERE", "DONE"],
    "T2": ["WHY", "WHAT", "WHERE", "HOW MUCH", "TRUTH / PROXY", "PITFALLS HIT", "DONE", "DON'T"],
    "T3": ["WHY", "WHAT", "WHERE", "HOW MUCH", "TRUTH / PROXY", "PITFALLS HIT", "DONE", "DON'T", "Rollback"],
}


def extract_pack_blocks(sprint_text: str) -> list[tuple[str, list[str]]]:
    """Extract (pack_header, body_lines) tuples ignoring fenced code blocks."""
    packs: list[tuple[str, list[str]]] = []
    cur_header: str | None = None
    cur_level = 0
    cur_lines: list[str] = []
    in_fence = False

    for line in sprint_text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            if cur_header is not None:
                cur_lines.append(line)
            continue
        if not in_fence:
            pm = PACK_HEADER_RE.match(line.strip())
            if pm:
                if cur_header is not None:
                    packs.append((cur_header, cur_lines))
                cur_level = len(pm.group(1))
                cur_header = pm.group(2).strip()
                cur_lines = []
                continue
            hm = re.match(r"^(#{1,6})\s+", line.strip())
            if hm and cur_header is not None and len(hm.group(1)) <= cur_level:
                packs.append((cur_header, cur_lines))
                cur_header = None
                cur_lines = []
                continue
        if cur_header is not None:
            cur_lines.append(line)

    if cur_header is not None:
        packs.append((cur_header, cur_lines))
    return packs


def parse_pack_tier(header: str, body_lines: list[str]) -> tuple[str | None, str | None]:
    """Return (concrete_tier, error_code) where concrete_tier is T1|T2|T3 or None."""
    combined = header + "\n" + "\n".join(body_lines)
    m = re.search(r"\bTier\s*[:：]\s*(?:\*\*)?([^\n|)\]`]+)", combined, re.I)
    if not m:
        return None, "MISSING_PACK_TIER"
    raw_val = m.group(1).strip().strip("*").strip("`").strip()
    # Strip trailing parenthetical notes or punctuation
    token = raw_val.split()[0].rstrip("）),;，。") if raw_val else ""
    if re.fullmatch(r"T[123]", token, re.I):
        # Ensure it's not followed by `/T3` or `|T3`
        if re.search(r"T[123]\s*[/|]\s*T[123]", raw_val, re.I):
            return None, "AMBIGUOUS_PACK_TIER"
        return token.upper(), None
    return None, "AMBIGUOUS_PACK_TIER"


def parse_pack_fields(body_lines: list[str]) -> dict[str, str]:
    """Extract canonical Pack field values (including indented continuation lines)."""
    found: dict[str, str] = {}
    i = 0
    n = len(body_lines)
    while i < n:
        stripped = body_lines[i].strip()
        matched_field = None
        val = ""
        for fname, rx in FIELD_SPECS:
            fm = rx.match(stripped)
            if fm:
                # Ensure line actually has a colon or is a heading (avoid prose starting with "What ...")
                if ":" in stripped or "：" in stripped or stripped.startswith("#"):
                    matched_field = fname
                    val = fm.group(1).strip()
                    break
        if matched_field is None:
            i += 1
            continue
        parts = [val] if val else []
        j = i + 1
        while j < n:
            nxt = body_lines[j]
            nxt_s = nxt.strip()
            if not nxt_s:
                break
            if nxt_s.startswith("#"):
                break
            # Stop if next line starts another top-level Pack field
            is_next_field = any(
                rx.match(nxt_s) and (":" in nxt_s or "：" in nxt_s or nxt_s.startswith("#"))
                for _, rx in FIELD_SPECS
            )
            if is_next_field:
                break
            if nxt.startswith((" ", "\t")) or stripped.startswith("#"):
                parts.append(nxt_s.lstrip("-*+ ").strip())
                j += 1
                continue
            break
        found[matched_field] = " ".join(p for p in parts if p).strip()
        i = j
    return found


def is_empty_or_placeholder(val: str) -> bool:
    cleaned = val.strip().strip("`").strip()
    if not cleaned:
        return True
    if "<待填" in cleaned or "<待补" in cleaned:
        return True
    return bool(PACK_PLACEHOLDER_RE.match(cleaned))


def mode_design(args: argparse.Namespace) -> dict[str, Any]:
    repo = Path(args.repo).resolve()
    sprint_path = Path(args.sprint).resolve() if args.sprint else None
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if not sprint_path or not sprint_path.is_file():
        blockers.append({"code": "MISSING_SPRINT_DOC", "detail": str(sprint_path)})
        return {"mode": "design", "ok": False, "blockers": blockers, "warnings": warnings}

    text = sprint_path.read_text(encoding="utf-8", errors="ignore")
    candidates, skipped_new = parse_explicit_existing_paths(text)
    missing_paths = [p for p in candidates if not (repo / p).exists()]
    for mp in missing_paths:
        blockers.append({"code": "DECLARED_EXISTING_PATH_MISSING", "path": mp})

    packs = extract_pack_blocks(text)
    compat_legacy = bool(getattr(args, "compat_legacy", False))

    if not compat_legacy:
        if not packs:
            blockers.append({
                "code": "NO_PACKS_FOUND",
                "detail": "Sprint document contains 0 Pack headers (`### Pack:` / `### D1`); pass --compat-legacy only for pre-v3 historical sprints.",
            })
        for header, body_lines in packs:
            tier, tier_err = parse_pack_tier(header, body_lines)
            if tier_err:
                blockers.append({
                    "code": tier_err,
                    "pack": header,
                    "detail": f"Pack `{header}` must declare one concrete Tier (`Tier: T1`, `T2`, or `T3`).",
                })
                continue
            assert tier is not None
            fields = parse_pack_fields(body_lines)
            for req in TIER_REQUIRED_FIELDS[tier]:
                if req not in fields:
                    blockers.append({
                        "code": "MISSING_PACK_FIELD",
                        "pack": header,
                        "tier": tier,
                        "field": req,
                        "detail": f"Pack `{header}` ({tier}) missing required field `{req}`.",
                    })
                elif is_empty_or_placeholder(fields[req]):
                    blockers.append({
                        "code": "EMPTY_PACK_FIELD",
                        "pack": header,
                        "tier": tier,
                        "field": req,
                        "detail": f"Pack `{header}` ({tier}) field `{req}` is empty or placeholder-only.",
                    })

    if not re.search(r"\b(?:DoD|DONE|验收标准|Acceptance|完成标准)\b", text, re.I):
        warnings.append({"code": "MISSING_DOD_SECTION", "detail": "No explicit DoD / DONE / acceptance section detected"})
    if not re.search(r"(?:rollback|回滚|降级|revert)", text, re.I):
        warnings.append({"code": "MISSING_ROLLBACK_SECTION", "detail": "No rollback / degradation strategy detected"})

    return {
        "mode": "design",
        "repo": str(repo),
        "sprint": str(sprint_path),
        "compat_legacy": compat_legacy,
        "checked_existing_paths": len(candidates),
        "skipped_new_paths": len(skipped_new),
        "pack_count": len(packs),
        "ok": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
    }


def analyze_diff_text(diff_text: str) -> dict[str, Any]:
    """Parse unified diff for skip additions, suspect test weakening hunks, and secret hints."""
    current_file = ""
    current_hunk_header = ""
    hunk_added: list[str] = []
    hunk_removed: list[str] = []
    skip_hits: list[dict[str, Any]] = []
    weakening_hunks: list[dict[str, Any]] = []
    secret_hits: list[dict[str, Any]] = []
    touched_files: set[str] = set()
    added_lines = 0
    removed_lines = 0

    def flush_hunk() -> None:
        if not current_file or not is_test_file(current_file):
            return
        rem_asserts = [l for l in hunk_removed if ASSERT_RE.search(l)]
        add_asserts_or_helpers = [
            l for l in hunk_added if ASSERT_RE.search(l) or HELPER_CALL_RE.search(l)
        ]
        # Only flag when an existing test hunk deletes assertions and adds zero assertions/helpers
        if rem_asserts and not add_asserts_or_helpers:
            weakening_hunks.append(
                {
                    "file": current_file,
                    "hunk": current_hunk_header,
                    "removed_assertions": rem_asserts[:6],
                    "added_sample": hunk_added[:6],
                }
            )

    prev_added = ""
    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            flush_hunk()
            hunk_added, hunk_removed = [], []
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            current_file = m.group(2) if m else ""
            if current_file:
                touched_files.add(current_file)
            current_hunk_header = ""
            prev_added = ""
            continue
        if line.startswith("@@ "):
            flush_hunk()
            hunk_added, hunk_removed = [], []
            current_hunk_header = line
            prev_added = ""
            continue
        if line.startswith("+++ ") or line.startswith("--- "):
            continue
        if line.startswith("+"):
            body = line[1:]
            added_lines += 1
            hunk_added.append(body)
            if SKIP_LINE_RE.search(body) and not (EXEMPT_RE.search(body) or EXEMPT_RE.search(prev_added)):
                skip_hits.append({"file": current_file, "hunk": current_hunk_header, "line": body.strip()[:140]})
            for label, pat, high_conf in SECRET_PATTERNS:
                for sm in pat.finditer(body):
                    val = sm.group(0)
                    if not high_conf and SAFE_PLACEHOLDER_RE.search(body):
                        continue
                    secret_hits.append(
                        {
                            "file": current_file,
                            "type": label,
                            "high_confidence": high_conf,
                            "sample": redact(val),
                        }
                    )
            prev_added = body
        elif line.startswith("-"):
            removed_lines += 1
            hunk_removed.append(line[1:])

    flush_hunk()
    return {
        "touched_files": sorted(touched_files),
        "added_lines": added_lines,
        "removed_lines": removed_lines,
        "total_churn": added_lines + removed_lines,
        "skip_hits": skip_hits,
        "suspect_test_weakening": weakening_hunks,
        "secret_hits": secret_hits,
    }


def mode_diff(args: argparse.Namespace) -> dict[str, Any]:
    """Diff inspection mode: ALWAYS exits 0 for review signals (never fails on dirty tree or no rerun)."""
    repo = Path(args.repo).resolve()
    dirty = git_status_porcelain(repo)
    head_sha = git_rev_parse(repo, "HEAD")

    target_spec = args.head
    if not target_spec:
        target_spec = "WORKTREE" if dirty else "HEAD"

    if target_spec.upper() == "WORKTREE":
        base_ref = args.base or "HEAD"
        base_sha = git_rev_parse(repo, base_ref)
        diff_cmd = ["git", "diff", base_sha] if base_sha else ["git", "diff"]
        target_type = "WORKTREE"
        candidate_sha = head_sha
        verdict_cap = "Partial"
    else:
        candidate_sha = git_rev_parse(repo, target_spec)
        if not candidate_sha:
            return {
                "mode": "diff",
                "ok": False,
                "blockers": [{"code": "INVALID_HEAD_REF", "ref": target_spec}],
                "warnings": [],
            }
        base_ref = args.base or f"{candidate_sha}~1"
        base_sha = git_rev_parse(repo, base_ref)
        diff_cmd = ["git", "diff", f"{base_sha}..{candidate_sha}"] if base_sha else ["git", "show", "--format=", candidate_sha]
        target_type = "COMMIT"
        verdict_cap = "Partial" if dirty else "GO_ELIGIBLE"

    rc, diff_out, err = run_cmd(diff_cmd, repo)
    if rc != 0:
        return {
            "mode": "diff",
            "ok": False,
            "blockers": [{"code": "GIT_DIFF_FAILED", "detail": err.strip()}],
            "warnings": [],
        }

    stats = analyze_diff_text(diff_out)
    warnings: list[dict[str, Any]] = []

    if target_type == "WORKTREE":
        warnings.append(
            {
                "code": "WORKTREE_PRE_REVIEW_CAP",
                "detail": "Dirty WORKTREE pre-review is capped at Partial; formal GO requires committed immutable (base_sha, candidate_sha).",
            }
        )
    if stats["total_churn"] > 400:
        warnings.append(
            {
                "code": "LARGE_DIFF",
                "detail": f"Total churn {stats['total_churn']} LOC (>400); decompose review or attach hotspot map.",
            }
        )
    if stats["skip_hits"]:
        warnings.append(
            {
                "code": "NEW_UNEXEMPTED_SKIP",
                "count": len(stats["skip_hits"]),
                "items": stats["skip_hits"][:15],
            }
        )
    if stats["suspect_test_weakening"]:
        warnings.append(
            {
                "code": "SUSPECT_TEST_WEAKENING",
                "count": len(stats["suspect_test_weakening"]),
                "items": stats["suspect_test_weakening"][:10],
            }
        )
    impl_changed = [f for f in stats["touched_files"] if is_impl_file(f)]
    test_changed = [f for f in stats["touched_files"] if is_test_file(f)]
    if impl_changed and not test_changed:
        warnings.append(
            {
                "code": "IMPL_WITHOUT_TEST_CHANGE",
                "detail": f"{len(impl_changed)} implementation file(s) changed with 0 test files modified.",
                "impl_files": impl_changed[:15],
            }
        )
    if stats["secret_hits"]:
        warnings.append(
            {
                "code": "POSSIBLE_SECRET_IN_DIFF",
                "count": len(stats["secret_hits"]),
                "items": stats["secret_hits"][:10],
            }
        )

    return {
        "mode": "diff",
        "repo": str(repo),
        "target_type": target_type,
        "verdict_cap": verdict_cap,
        "base_sha": base_sha,
        "candidate_sha": candidate_sha,
        "dirty_files": len(dirty),
        "files_changed": len(stats["touched_files"]),
        "added_lines": stats["added_lines"],
        "removed_lines": stats["removed_lines"],
        "ok": True,
        "blockers": [],
        "warnings": warnings,
    }


def parse_test_output(output: str) -> dict[str, Any]:
    """Parse common Go / Python (pytest/unittest) / JS (vitest/jest) / Rust test runner summaries."""
    executed: int | None = None
    skipped = 0

    # Explicit machine-readable count for legitimate custom runners
    m_custom = re.findall(r"^\s*DEVFLOW_TESTS_EXECUTED\s*=\s*(\d+)\s*$", output, re.M)
    if m_custom:
        executed = sum(int(x) for x in m_custom)

    # Zero-test hard markers across ecosystems
    zero_markers = [
        re.compile(r"collected 0 items", re.I),
        re.compile(r"no tests ran", re.I),
        re.compile(r"\[no test files\]", re.I),
        re.compile(r"running 0 tests", re.I),
        re.compile(r"Ran 0 tests in", re.I),
        re.compile(r"No test files found", re.I),
    ]
    if any(p.search(output) for p in zero_markers):
        executed = 0

    # pytest summary: "12 passed, 1 skipped in 0.4s"
    m_pytest = re.findall(r"(\d+)\s+passed", output)
    if m_pytest:
        executed = sum(int(x) for x in m_pytest)
    m_pytest_skip = re.findall(r"(\d+)\s+skipped", output)
    if m_pytest_skip:
        skipped += sum(int(x) for x in m_pytest_skip)

    # unittest: "Ran 14 tests in 0.02s"
    m_unit = re.findall(r"Ran\s+(\d+)\s+tests?\s+in", output)
    if m_unit and executed is None:
        executed = sum(int(x) for x in m_unit)

    # go test -v or package summary: "--- PASS:" / "--- SKIP:" / "ok  pkg/..."
    go_pass = len(re.findall(r"^---\s+PASS:", output, re.M))
    go_skip = len(re.findall(r"^---\s+SKIP:", output, re.M))
    if go_pass or go_skip:
        executed = (executed or 0) + go_pass + go_skip
        skipped += go_skip
    elif executed is None and re.search(r"^ok\s+\S+\s+(?:\d+\.\d+s|\(cached\))", output, re.M):
        # Non-verbose `go test` package pass line without `[no test files]`
        ok_pkgs = len(re.findall(r"^ok\s+\S+", output, re.M))
        if ok_pkgs > 0:
            executed = ok_pkgs

    # cargo test: "test result: ok. 5 passed; 0 failed; 1 ignored;"
    for m_rs in re.finditer(r"test result:\s+\w+\.\s+(\d+)\s+passed;\s+(\d+)\s+failed;\s+(\d+)\s+ignored", output):
        executed = (executed or 0) + int(m_rs.group(1)) + int(m_rs.group(2))
        skipped += int(m_rs.group(3))

    # vitest / jest: "Tests  8 passed (8)" or "Tests: 5 passed, 5 total"
    m_js = re.findall(r"Tests?:?\s+(?:\d+\s+failed,\s*)?(?:\d+\s+skipped,\s*)?(\d+)\s+passed", output)
    if m_js and executed is None:
        executed = sum(int(x) for x in m_js)

    # Generic SKIP token scan if structured counter missed it
    if skipped == 0 and re.search(r"(?:^---\s+SKIP:|\bSKIPPED\b|\(\s*skipped=\d+\s*\))", output, re.M):
        skipped = 1

    return {"executed_count": executed, "skipped_count": skipped}


def mode_close(args: argparse.Namespace) -> dict[str, Any]:
    """Hard release closeout gate."""
    repo = Path(args.repo).resolve()
    ledger_repo = Path(args.ledger_repo).resolve() if args.ledger_repo else repo
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    dirty = git_status_porcelain(repo)
    if dirty:
        blockers.append(
            {
                "code": "DIRTY_WORKTREE",
                "detail": f"Implementation repo has {len(dirty)} uncommitted/untracked entries; closeout requires clean immutable commit.",
                "sample": dirty[:10],
            }
        )

    head_sha = git_rev_parse(repo, "HEAD")
    if not head_sha:
        blockers.append({"code": "NO_HEAD_COMMIT", "detail": "Unable to resolve git HEAD"})

    if args.expected_head and head_sha:
        expected_resolved = git_rev_parse(repo, args.expected_head) or args.expected_head.strip()
        if not head_sha.startswith(expected_resolved) and expected_resolved != head_sha:
            blockers.append(
                {
                    "code": "STALE_OR_MISMATCHED_SHA",
                    "expected": args.expected_head,
                    "actual_head": head_sha,
                }
            )

    base_sha = None
    if args.base:
        base_sha = git_rev_parse(repo, args.base)
        if not base_sha:
            blockers.append({"code": "INVALID_BASE_REF", "base": args.base})

    ledger_info: dict[str, Any] | None = None
    if ledger_repo != repo:
        l_dirty = git_status_porcelain(ledger_repo)
        l_head = git_rev_parse(ledger_repo, "HEAD")
        ledger_info = {"repo": str(ledger_repo), "head_sha": l_head, "dirty_files": len(l_dirty)}
        if l_dirty:
            blockers.append(
                {
                    "code": "DIRTY_LEDGER_WORKTREE",
                    "detail": f"Ledger repo has {len(l_dirty)} uncommitted entries.",
                    "sample": l_dirty[:10],
                }
            )

    rerun_evidence: dict[str, Any] | None = None
    if not args.run_cmd:
        blockers.append(
            {
                "code": "MISSING_INDEPENDENT_RERUN",
                "detail": "Closeout requires --run-cmd '<native_test_cmd>' executed against clean HEAD.",
            }
        )
    else:
        rc, out, err = run_cmd(args.run_cmd, repo, shell=True)
        combined = f"{out}\n{err}".strip()
        parsed = parse_test_output(combined)
        rerun_evidence = {
            "cmd": args.run_cmd,
            "bound_head_sha": head_sha,
            "exit_code": rc,
            "executed_count": parsed["executed_count"],
            "skipped_count": parsed["skipped_count"],
            "tail": combined.splitlines()[-15:],
        }
        if rc != 0:
            blockers.append({"code": "TEST_COMMAND_FAILED", "exit_code": rc, "cmd": args.run_cmd})
        if parsed["executed_count"] is None:
            blockers.append(
                {
                    "code": "EXECUTION_COUNT_UNVERIFIED",
                    "detail": "Test command produced no recognized execution count; use a standard runner summary or emit DEVFLOW_TESTS_EXECUTED=<N> (N > 0).",
                }
            )
        elif parsed["executed_count"] == 0:
            blockers.append(
                {
                    "code": "ZERO_TESTS_EXECUTED",
                    "detail": "Test command exited 0 but executed 0 tests.",
                }
            )
        if parsed["skipped_count"] > 0 and not args.allow_skip:
            blockers.append(
                {
                    "code": "UNEXEMPTED_SKIP_IN_TEST_OUTPUT",
                    "skipped_count": parsed["skipped_count"],
                    "detail": "Skipped tests are not counted as PASS unless explicitly exempted via --allow-skip.",
                }
            )

    # Diff range inspection (warnings only on heuristics; hard blocker if git diff itself fails)
    if base_sha and head_sha:
        d_rc, d_out, d_err = run_cmd(["git", "diff", f"{base_sha}..{head_sha}"], repo)
        if d_rc != 0:
            blockers.append({"code": "GIT_DIFF_FAILED", "detail": d_err.strip()})
        else:
            d_stats = analyze_diff_text(d_out)
            if d_stats["skip_hits"]:
                warnings.append(
                    {
                        "code": "NEW_UNEXEMPTED_SKIP",
                        "count": len(d_stats["skip_hits"]),
                        "items": d_stats["skip_hits"][:15],
                    }
                )
            if d_stats["suspect_test_weakening"]:
                warnings.append(
                    {
                        "code": "SUSPECT_TEST_WEAKENING",
                        "count": len(d_stats["suspect_test_weakening"]),
                        "items": d_stats["suspect_test_weakening"][:10],
                    }
                )
            d_impl = [f for f in d_stats["touched_files"] if is_impl_file(f)]
            d_test = [f for f in d_stats["touched_files"] if is_test_file(f)]
            if d_impl and not d_test:
                warnings.append(
                    {
                        "code": "IMPL_WITHOUT_TEST_CHANGE",
                        "detail": f"{len(d_impl)} implementation file(s) changed with 0 test files modified.",
                        "impl_files": d_impl[:15],
                    }
                )
            if d_stats["secret_hits"]:
                warnings.append(
                    {
                        "code": "POSSIBLE_SECRET_IN_DIFF",
                        "count": len(d_stats["secret_hits"]),
                        "items": d_stats["secret_hits"][:10],
                    }
                )
    elif not args.base and head_sha:
        warnings.append(
            {
                "code": "DIFF_UNASSESSED",
                "detail": "No --base ref supplied; diff weakening/skip/secret signals were not assessed (pass --base for formal sign-off).",
            }
        )

    # Doc cursor hygiene checks (warnings only — never hard-block)
    progress = ledger_repo / "docs/task/progress.md"
    if progress.is_file():
        lines = len(progress.read_text(encoding="utf-8", errors="ignore").splitlines())
        if lines > 100:
            warnings.append(
                {
                    "code": "WARN_PROGRESS_OVER_100_LINES",
                    "path": str(progress),
                    "lines": lines,
                    "detail": "Consider archiving completed rounds to docs/task/archive/.",
                }
            )

    pitfalls = find_pitfalls_file(ledger_repo) or find_pitfalls_file(repo)
    if pitfalls:
        plines = len(pitfalls.read_text(encoding="utf-8", errors="ignore").splitlines())
        if plines > 250:
            warnings.append(
                {
                    "code": "WARN_PITFALLS_OVER_250_LINES",
                    "path": str(pitfalls),
                    "lines": plines,
                }
            )

    if args.sprint:
        design_res = mode_design(args)
        for b in design_res["blockers"]:
            blockers.append(b)

    ok = len(blockers) == 0
    return {
        "mode": "close",
        "repo": str(repo),
        "base_sha": base_sha,
        "head_sha": head_sha,
        "ledger": ledger_info,
        "rerun": rerun_evidence,
        "verdict_cap": "Complete" if ok else "Partial",
        "ok": ok,
        "blockers": blockers,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Dev Flow v3 mechanical checker")
    parser.add_argument("--mode", required=True, choices=["design", "diff", "close"])
    parser.add_argument("--repo", default=".", help="Implementation repository root")
    parser.add_argument("--ledger-repo", default=None, help="Optional separate decision/ledger repo")
    parser.add_argument("--sprint", default=None, help="Sprint markdown doc path")
    parser.add_argument("--base", default=None, help="Base git ref / SHA")
    parser.add_argument("--head", default=None, help="Candidate git ref / SHA or WORKTREE (diff mode)")
    parser.add_argument("--expected-head", default=None, help="Expected candidate SHA to bind against HEAD (close mode)")
    parser.add_argument("--run-cmd", default=None, help="Native test command to execute mechanically (close mode)")
    parser.add_argument("--allow-skip", action="store_true", help="Explicitly exempt skipped tests in close mode")
    parser.add_argument("--compat-legacy", action="store_true", help="Allow pre-v3 sprint docs without strict per-Pack Tier/8-element fields")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args()

    if args.mode == "design":
        res = mode_design(args)
    elif args.mode == "diff":
        res = mode_diff(args)
    else:
        res = mode_close(args)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if res["ok"] else "BLOCK"
        print(f"[devflow_check:{args.mode}] {status} (verdict_cap={res.get('verdict_cap', 'N/A')})")
        if res.get("head_sha") or res.get("candidate_sha"):
            print(f"  base={res.get('base_sha') or '-'}  head={res.get('head_sha') or res.get('candidate_sha') or '-'}")
        for b in res.get("blockers", []):
            print(f"  BLOCKER [{b['code']}]: {json.dumps(b, ensure_ascii=False)}")
        for w in res.get("warnings", []):
            print(f"  WARN    [{w['code']}]: {json.dumps(w, ensure_ascii=False)}")

    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
