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
import fnmatch
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


LIVE_SIGTERM_GRACE_SECONDS = 35
LIVE_MINIMAL_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
INJECTION_ENV_EXACT = frozenset(
    {
        "BASH_ENV",
        "ENV",
        "CDPATH",
        "IFS",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "PYTHONPATH",
        "PYTHONSTARTUP",
        "NODE_OPTIONS",
        "PERL5OPT",
        "RUBYOPT",
    }
)
INJECTION_ENV_PREFIXES = ("DYLD_",)
RUN_CMD_TOOLCHAIN_ENV = frozenset(
    {
        "PATH",
        "HOME",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "GOPATH",
        "GOMODCACHE",
        "GOCACHE",
        "CARGO_HOME",
        "RUSTUP_HOME",
        "VIRTUAL_ENV",
        "NODE_PATH",
        "USER",
        "LOGNAME",
        "TERM",
        "SYSTEMROOT",
    }
)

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
RUNTIME_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (label, pat) for label, pat, _ in SECRET_PATTERNS
] + [
    ("BEARER_TOKEN", re.compile(r"\bBearer\s+([A-Za-z0-9._~+/=-]{16,})")),
    ("BASIC_AUTH", re.compile(r"\bBasic\s+([A-Za-z0-9+/=]{12,})")),
    ("CREDENTIALED_URI", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:([^/\s@]{4,})@[^/\s]+")),
    ("API_KEY_HEADER", re.compile(r"(?i)\bX-API-Key\s*:\s*([^\s]{16,})")),
    (
        "ENV_SECRET_ASSIGNMENT",
        re.compile(
            r"(?i)\b[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|API_KEY|ACCESS_TOKEN|RUNNER_TOKEN|PRIVATE_KEY)"
            r"\s*[:=]\s*['\"]?([^\s'\"\r\n]{12,})"
        ),
    ),
]
COOKIE_HEADER_RE = re.compile(r"(?i)\b(?:Set-Cookie|Cookie)\s*:\s*([^\r\n]+)")
COOKIE_STD_ATTRS = frozenset(
    {"path", "domain", "expires", "max-age", "samesite", "secure", "httponly", "priority", "partitioned"}
)
LIVE_SAFE_EXACT_RE = re.compile(
    r"(?:true|false|yes|no|set|unset|ok|configured|present|redacted|masked|empty|none|example|dummy|placeholder|<redacted>)",
    re.I,
)
SAFE_PLACEHOLDER_RE = re.compile(
    r"(?:example|dummy|synthetic|placeholder|fake|redacted|test[_-]?key|xxxx|0000|your[_-])",
    re.I,
)

LIVE_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,47}$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
DEPLOY_EXACT_NAMES = frozenset(
    {"fly.toml", "wrangler.toml", "serverless.yml", "serverless.yaml", "Procfile", "flake.nix"}
)
DEPLOY_DIR_SEGMENTS = frozenset({"k8s", "helm", "deploy", "infra"})

TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:go|py|rs|ts|js)|"
    r"[^/]+\.(?:test|spec)\.(?:ts|tsx|js|jsx|mjs|cjs)|tests?/[^/]+)$"
)
IMPL_EXT_RE = re.compile(r"\.(?:go|py|ts|tsx|js|jsx|rs|java|c|cpp|h|hpp|rb|php|sh)$")


def is_injection_env(name: str) -> bool:
    if name in INJECTION_ENV_EXACT:
        return True
    return any(name.startswith(pref) for pref in INJECTION_ENV_PREFIXES)


def scan_runtime_secrets(text: str) -> list[str]:
    """Scan runtime text/args against all 11 secret classes using exact whole-value exemptions only."""
    hits: set[str] = set()
    for line in text.splitlines():
        for label, pat in RUNTIME_SECRET_PATTERNS:
            for sm in pat.finditer(line):
                val = sm.group(1) if sm.lastindex else sm.group(0)
                if LIVE_SAFE_EXACT_RE.fullmatch(val.strip()):
                    continue
                hits.add(label)
        for cm in COOKIE_HEADER_RE.finditer(line):
            raw_cookie = cm.group(1)
            for part in raw_cookie.split(";"):
                tok = part.strip()
                if "=" not in tok:
                    continue
                k, v = tok.split("=", 1)
                if k.strip().lower() in COOKIE_STD_ATTRS:
                    continue
                v_clean = v.strip().strip('"').strip("'")
                if len(v_clean) < 12:
                    continue
                if LIVE_SAFE_EXACT_RE.fullmatch(v_clean):
                    continue
                hits.add("COOKIE_HEADER")
    return sorted(hits)


def run_cmd(
    cmd: list[str] | str,
    cwd: Path,
    shell: bool = False,
    env: dict[str, str] | None = None,
) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        shell=shell,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _git_cmd(*git_args: str) -> list[str]:
    return ["git", "--no-replace-objects", *git_args]


def git_rev_parse(repo: Path, ref: str) -> str | None:
    rc, out, _ = run_cmd(_git_cmd("rev-parse", "--verify", ref), repo)
    return out.strip() if rc == 0 else None


def git_replace_refs(repo: Path) -> tuple[int, list[str]]:
    rc, out, _ = run_cmd(_git_cmd("for-each-ref", "--format=%(refname)", "refs/replace/"), repo)
    if rc != 0:
        return rc, []
    return 0, [line.strip() for line in out.splitlines() if line.strip()]


def git_status_porcelain(repo: Path) -> list[str]:
    rc, out, _ = run_cmd(_git_cmd("status", "--porcelain"), repo)
    if rc != 0:
        return [f"GIT_STATUS_ERROR(rc={rc})"]
    return [line for line in out.splitlines() if line.strip()]


def git_status_porcelain_z(repo: Path) -> tuple[int, list[tuple[str, str, str | None]]]:
    """Run `git --no-replace-objects status --porcelain -z -uall` and return (rc, [(xy, path, orig_path)])."""
    rc, out, _ = run_cmd(_git_cmd("status", "--porcelain", "-z", "-uall"), repo)
    if rc != 0:
        return rc, []
    tokens = out.split("\0")
    entries: list[tuple[str, str, str | None]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        xy = tok[:2]
        path = tok[3:] if len(tok) > 3 else ""
        orig: str | None = None
        if "R" in xy or "C" in xy:
            i += 1
            if i < len(tokens):
                orig = tokens[i]
        entries.append((xy, path, orig))
        i += 1
    return 0, entries


def git_blob_sha1_bytes(data: bytes) -> str:
    h = hashlib.sha1()
    h.update(f"blob {len(data)}\0".encode("ascii"))
    h.update(data)
    return h.hexdigest()


def git_blob_sha1(path: Path) -> str:
    return git_blob_sha1_bytes(path.read_bytes())


def git_ls_tree_entry(repo: Path, rev: str, relpath: str) -> tuple[int, str | None, str | None, str | None, str | None]:
    """Query exact tracked entry in `<rev>` via `git --no-replace-objects --literal-pathspecs ls-tree -z`."""
    rc, out, _ = run_cmd(_git_cmd("--literal-pathspecs", "ls-tree", "-z", rev, "--", relpath), repo)
    if rc != 0:
        return rc, None, None, None, None
    records = [r for r in out.split("\0") if r]
    if len(records) != 1:
        return 0, None, None, None, None
    rec = records[0]
    if "\t" not in rec:
        return 0, None, None, None, None
    meta, matched_path = rec.split("\t", 1)
    parts = meta.split()
    if len(parts) != 3:
        return 0, None, None, None, None
    mode, obj_type, sha = parts
    return 0, mode, obj_type, sha, matched_path


def git_ls_tree_manifest(repo: Path, rev: str) -> tuple[int, dict[str, tuple[str, str]]]:
    """Return tracked regular files (100644/100755) and symlinks (120000) in `<rev>` as `{relpath: (mode, blob_sha)}`."""
    rc, out, _ = run_cmd(_git_cmd("--literal-pathspecs", "ls-tree", "-r", "-z", rev), repo)
    if rc != 0:
        return rc, {}
    manifest: dict[str, tuple[str, str]] = {}
    for rec in out.split("\0"):
        if not rec or "\t" not in rec:
            continue
        meta, path = rec.split("\t", 1)
        parts = meta.split()
        if len(parts) != 3:
            continue
        mode, obj_type, sha = parts
        if obj_type == "blob" and mode in ("100644", "100755", "120000"):
            manifest[path] = (mode, sha)
    return 0, manifest


def git_diff_name_only(repo: Path, base_sha: str, head_sha: str) -> tuple[int, list[str]]:
    rc, out, _ = run_cmd(_git_cmd("diff", "--no-renames", "--name-only", "-z", f"{base_sha}..{head_sha}"), repo)
    if rc != 0:
        return rc, []
    return 0, [p for p in out.split("\0") if p]


def _strip_leading_dot_slash(raw: str) -> str:
    norm = raw.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    return norm


def normalize_repo_relpath(raw: str, allow_glob_chars: bool = False) -> str | None:
    """Normalize a POSIX repo-relative path; reject absolute, NUL, `..`, Windows drives (and wildcards unless allowed)."""
    if not raw or "\0" in raw or "\\" in raw:
        return None
    if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return None
    if (not allow_glob_chars) and any(ch in raw for ch in ("*", "?", "[", "]")):
        return None
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def deploy_manifest_touched(diff_files: list[str]) -> list[str]:
    """Return stack-agnostic deploy/infra manifest paths touched in diff (excluding *.md and tests/)."""
    matched: list[str] = []
    for raw in diff_files:
        p = _strip_leading_dot_slash(raw)
        if not p:
            continue
        if p.lower().endswith(".md"):
            continue
        parts = [seg for seg in p.split("/") if seg]
        if not parts:
            continue
        if any(seg.lower() in ("test", "tests") for seg in parts[:-1]):
            continue
        base = parts[-1]
        base_l = base.lower()
        is_match = (
            base.startswith("Dockerfile")
            or ("compose" in base_l and (base_l.endswith(".yml") or base_l.endswith(".yaml")))
            or base_l.endswith(".tf")
            or base_l.endswith(".service")
            or base in DEPLOY_EXACT_NAMES
            or any(seg in DEPLOY_DIR_SEGMENTS for seg in parts[:-1])
        )
        if is_match:
            matched.append(p)
    return sorted(set(matched))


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
    m = re.search(r"\bTier(?:\*\*)?\s*[:：]\s*([^\n]+)", combined, re.I)
    if not m:
        return None, "MISSING_PACK_TIER"
    line_tail = m.group(1)
    clean_tail = line_tail.replace("*", "").replace("`", "")
    # Evaluate multi-tier ambiguity BEFORE splitting on `|` or `)`
    if re.search(r"\bT[123]\s*[/|]\s*T[123]\b", clean_tail, re.I):
        return None, "AMBIGUOUS_PACK_TIER"
    seg = re.split(r"[|）)\];,，。]", clean_tail, maxsplit=1)[0].strip()
    token = seg.split()[0] if seg else ""
    if re.fullmatch(r"T[123]", token, re.I):
        return token.upper(), None
    return None, "AMBIGUOUS_PACK_TIER"


def _strip_paren_note(val: str) -> str:
    idx_candidates = [i for i in (val.find("("), val.find("（")) if i != -1]
    if idx_candidates:
        val = val[: min(idx_candidates)]
    return val.replace("*", "").replace("`", "").strip()


def parse_sprint_type_info(sprint_text: str) -> dict[str, Any]:
    """Scan all `Sprint type` occurrences outside fences; preserve all concrete types & conflict state."""
    rx = re.compile(r"^(?:[-*+]\s*)?(?:\*\*)?Sprint\s+type(?:\*\*)?\s*[:：]\s*(.*)$", re.I)
    concrete: set[str] = set()
    saw_placeholder = False
    saw_empty = False
    in_fence = False
    for line in sprint_text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = rx.match(s)
        if not m:
            continue
        cleaned = _strip_paren_note(m.group(1))
        if not cleaned:
            saw_empty = True
            continue
        if "/" in cleaned or "|" in cleaned:
            saw_placeholder = True
            continue
        token = cleaned.split()[0].rstrip(",;，。").lower()
        if token:
            concrete.add(token)
        else:
            saw_empty = True

    sorted_concrete = sorted(concrete)
    if len(concrete) == 1:
        return {
            "sprint_type": sorted_concrete[0],
            "concrete_types": sorted_concrete,
            "has_conflict": False,
            "is_ambiguous": False,
            "detail": None,
        }
    if len(concrete) > 1:
        return {
            "sprint_type": None,
            "concrete_types": sorted_concrete,
            "has_conflict": True,
            "is_ambiguous": True,
            "detail": f"conflicting Sprint type values: {sorted_concrete}",
        }
    if saw_placeholder or saw_empty:
        return {
            "sprint_type": None,
            "concrete_types": [],
            "has_conflict": False,
            "is_ambiguous": True,
            "detail": "no single concrete Sprint type declared (placeholder/empty only)",
        }
    return {
        "sprint_type": None,
        "concrete_types": [],
        "has_conflict": False,
        "is_ambiguous": False,
        "detail": None,
    }


def parse_sprint_type(sprint_text: str) -> tuple[str | None, bool, str | None]:
    """Scan all `Sprint type` occurrences outside fences; return (concrete_type, is_ambiguous, detail)."""
    info = parse_sprint_type_info(sprint_text)
    return info["sprint_type"], info["is_ambiguous"], info["detail"]


def parse_pack_type(header: str, body_lines: list[str]) -> str | None:
    """Parse single concrete Pack type from header `(Tier: T3 | Type: ...)` or `(Type: ... | Tier: T3)` or body `- Pack type: ...`."""
    concrete: set[str] = set()
    hm = re.search(r"\b(?:Pack\s+)?Type(?:\*\*)?\s*[:：]\s*([^)\]\n）]+)", header, re.I)
    if hm:
        raw_h = hm.group(1)
        if "|" in raw_h:
            lhs, rhs = raw_h.split("|", 1)
            if re.match(r"^\s*(?:\*\*)?(?:Tier|Status|Owner|Priority)\b", rhs, re.I):
                raw_h = lhs
        cleaned = _strip_paren_note(raw_h)
        if cleaned and "/" not in cleaned and "|" not in cleaned:
            tok = cleaned.split()[0].rstrip(",;，。").lower()
            if tok:
                concrete.add(tok)

    body_rx = re.compile(r"^(?:[-*+]\s*)?(?:\*\*)?Pack\s+type(?:\*\*)?\s*[:：]\s*(.+)$", re.I)
    in_fence = False
    for line in body_lines:
        s = line.strip()
        if s.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        bm = body_rx.match(s)
        if not bm:
            continue
        cleaned = _strip_paren_note(bm.group(1))
        if not cleaned or "/" in cleaned or "|" in cleaned:
            continue
        tok = cleaned.split()[0].rstrip(",;，。").lower()
        if tok:
            concrete.add(tok)

    if len(concrete) == 1:
        return next(iter(concrete))
    return None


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
    ledger_repo = Path(args.ledger_repo).resolve() if getattr(args, "ledger_repo", None) else repo
    sprint_owner_repo = ledger_repo if ledger_repo != repo else repo
    sprint_path: Path | None = None
    if args.sprint:
        raw_sprint = Path(args.sprint)
        if not raw_sprint.is_absolute():
            cand_sprint = sprint_owner_repo / raw_sprint
            sprint_path = cand_sprint.resolve() if (cand_sprint.exists() or cand_sprint.is_symlink()) else raw_sprint.resolve()
        else:
            sprint_path = raw_sprint.resolve()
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
    st_info = parse_sprint_type_info(text)
    sprint_type = st_info["sprint_type"]
    if st_info["is_ambiguous"]:
        warnings.append(
            {
                "code": "WARN_AMBIGUOUS_SPRINT_TYPE",
                "detail": st_info["detail"] or "Ambiguous or conflicting Sprint type declaration.",
            }
        )

    packs_meta: list[dict[str, Any]] = []
    if not compat_legacy:
        if not packs:
            blockers.append({
                "code": "NO_PACKS_FOUND",
                "detail": "Sprint document contains 0 Pack headers (`### Pack:` / `### D1`); pass --compat-legacy only for pre-v3 historical sprints.",
            })
        for header, body_lines in packs:
            tier, tier_err = parse_pack_tier(header, body_lines)
            pack_type = parse_pack_type(header, body_lines)
            packs_meta.append({"pack": header, "tier": tier, "pack_type": pack_type})
            if tier_err:
                blockers.append({
                    "code": tier_err,
                    "pack": header,
                    "detail": f"Pack `{header}` must declare one concrete Tier (`Tier: T1`, `T2`, or `T3`).",
                })
                continue
            assert tier is not None
            if tier == "T3" and pack_type is None:
                warnings.append(
                    {
                        "code": "WARN_T3_MISSING_PACK_TYPE",
                        "pack": header,
                        "detail": f"T3 Pack `{header}` omits concrete `Pack type` (e.g., `deploy_gate`, `production_change`, `runtime_translation`, `research_only`).",
                    }
                )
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
    else:
        for header, body_lines in packs:
            tier, _ = parse_pack_tier(header, body_lines)
            pack_type = parse_pack_type(header, body_lines)
            packs_meta.append({"pack": header, "tier": tier, "pack_type": pack_type})

    if not re.search(r"\b(?:DoD|DONE|验收标准|Acceptance|完成标准)\b", text, re.I):
        warnings.append({"code": "MISSING_DOD_SECTION", "detail": "No explicit DoD / DONE / acceptance section detected"})
    if not re.search(r"(?:rollback|回滚|降级|revert)", text, re.I):
        warnings.append({"code": "MISSING_ROLLBACK_SECTION", "detail": "No rollback / degradation strategy detected"})

    return {
        "mode": "design",
        "repo": str(repo),
        "sprint": str(sprint_path),
        "compat_legacy": compat_legacy,
        "sprint_type": sprint_type,
        "sprint_types_declared": st_info["concrete_types"],
        "sprint_type_conflict": st_info["has_conflict"],
        "checked_existing_paths": len(candidates),
        "skipped_new_paths": len(skipped_new),
        "pack_count": len(packs),
        "packs": packs_meta,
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
                    if not high_conf and SAFE_PLACEHOLDER_RE.search(val):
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
        base_ref = args.base if args.base is not None else "HEAD"
        base_sha = git_rev_parse(repo, f"{base_ref}^{{commit}}") if base_ref else None
        if args.base is not None and not base_sha:
            return {
                "mode": "diff",
                "ok": False,
                "verdict_cap": "BLOCK",
                "blockers": [{"code": "INVALID_BASE_REF", "base": args.base}],
                "warnings": [],
            }
        diff_cmd = _git_cmd("diff", base_sha) if base_sha else _git_cmd("diff")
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
        base_ref = args.base if args.base is not None else f"{candidate_sha}~1"
        base_sha = git_rev_parse(repo, f"{base_ref}^{{commit}}") if base_ref else None
        if args.base is not None and not base_sha:
            return {
                "mode": "diff",
                "ok": False,
                "verdict_cap": "BLOCK",
                "blockers": [{"code": "INVALID_BASE_REF", "base": args.base}],
                "warnings": [],
            }
        diff_cmd = _git_cmd("diff", f"{base_sha}..{candidate_sha}") if base_sha else _git_cmd("show", "--format=", candidate_sha)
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
    """Parse structured runner terminal summaries (Go / unittest / pytest / Cargo / Jest-Vitest / Node / TAP)."""
    executed: int | None = None
    non_skipped_executed: int | None = None
    skipped = 0
    failed_count = 0

    def _add(ex: int, ns: int, sk: int, fa: int) -> None:
        nonlocal executed, non_skipped_executed, skipped, failed_count
        executed = (executed or 0) + ex
        non_skipped_executed = (non_skipped_executed or 0) + ns
        skipped += sk
        failed_count += fa

    # 1) Explicit machine-readable count for legitimate custom runners
    m_custom = re.findall(r"^\s*DEVFLOW_TESTS_EXECUTED\s*=\s*(\d+)\s*$", output, re.M)
    if m_custom:
        c_sum = sum(int(x) for x in m_custom)
        _add(c_sum, c_sum, 0, 0)

    # 2) Go: `--- PASS:` / `--- SKIP:` / `--- FAIL:` (including indented subtests) + per-package `ok` & `FAIL`
    go_cached = bool(re.search(r"^ok\s+\S+\s+\(cached\)", output, re.M))
    go_nonverbose_fallback = False
    go_pass = len(re.findall(r"^\s*---\s+PASS:", output, re.M))
    go_skip = len(re.findall(r"^\s*---\s+SKIP:", output, re.M))
    go_fail_tests = len(re.findall(r"^\s*---\s+FAIL:", output, re.M))
    go_fail_pkgs = len(re.findall(r"^FAIL(?:\t|\s+\S+)", output, re.M))
    go_pkg_ok_re = re.compile(r"^ok\s+\S+\s+(?:\d+(?:\.\d+)?s|\(cached\))")
    go_event_re = re.compile(r"^\s*---\s+(?:PASS|SKIP|FAIL):")
    go_pkg_reset_re = re.compile(r"^(?:FAIL|\?)\s+\S+")

    go_pkg_ok_count = 0
    saw_go_event_in_block = False
    for raw_line in output.splitlines():
        if go_event_re.match(raw_line):
            saw_go_event_in_block = True
        elif go_pkg_ok_re.match(raw_line) and "[no test files]" not in raw_line:
            go_pkg_ok_count += 1
            if not saw_go_event_in_block:
                go_nonverbose_fallback = True
            saw_go_event_in_block = False
        elif go_pkg_reset_re.match(raw_line):
            saw_go_event_in_block = False

    if go_pass or go_skip or go_fail_tests or go_fail_pkgs:
        _add(
            go_pass + go_skip + go_fail_tests,
            go_pass + go_fail_tests,
            go_skip,
            max(go_fail_tests, go_fail_pkgs),
        )
    elif go_pkg_ok_count > 0:
        _add(go_pkg_ok_count, go_pkg_ok_count, 0, 0)

    # 3) Python unittest: `Ran N tests in Xs` + `OK [(...)]` / `FAILED [(...)]`
    u_ran_matches = re.findall(r"^Ran\s+(\d+)\s+tests?\s+in\s+", output, re.M)
    if u_ran_matches:
        u_ran = sum(int(x) for x in u_ran_matches)
        u_skip = 0
        u_fail = 0
        for ok_m in re.finditer(r"^OK(?:\s*\(([^)]*)\))?\s*$", output, re.M):
            if ok_m.group(1):
                u_skip += sum(int(x) for x in re.findall(r"\bskipped\s*=\s*(\d+)\b", ok_m.group(1)))
        for fl_m in re.finditer(r"^FAILED(?:\s*\(([^)]*)\))?\s*$", output, re.M):
            parens = fl_m.group(1) or ""
            u_skip += sum(int(x) for x in re.findall(r"\bskipped\s*=\s*(\d+)\b", parens))
            line_fails = sum(
                int(x)
                for x in re.findall(r"\b(?:failures|errors|unexpected successes)\s*=\s*(\d+)\b", parens)
            )
            u_fail += line_fails if line_fails > 0 else 1
        _add(u_ran, max(0, u_ran - u_skip), u_skip, u_fail)

    # 4) Cargo (`cargo test`): `test result: ok|FAILED. N passed; M failed; K ignored;`
    for m_rs in re.finditer(
        r"^test result:\s*(ok|FAILED)\.\s*(\d+)\s+passed;\s*(\d+)\s+failed;\s*(\d+)\s+ignored;",
        output,
        re.M,
    ):
        status, p_n, f_n, ign_n = m_rs.group(1), int(m_rs.group(2)), int(m_rs.group(3)), int(m_rs.group(4))
        c_fail = f_n if f_n > 0 else (1 if status == "FAILED" else 0)
        _add(p_n + f_n + ign_n, p_n + f_n, ign_n, c_fail)

    # 5) Jest / Vitest: `Tests:` / `Tests  ` AND `Test Suites:` / `Test Files` failures
    jest_suite_failed = 0
    for raw_line in output.splitlines():
        sm = re.match(r"^\s*Test\s+(?:Suites|Files)(?:\s*:|\s{2,})(.+)$", raw_line)
        if sm:
            jest_suite_failed += sum(int(x) for x in re.findall(r"\b(\d+)\s+failed\b", sm.group(1)))
            continue
        jm = re.match(r"^\s*Tests(?:\s*:|\s{2,})(.+)$", raw_line)
        if not jm:
            continue
        rest = jm.group(1)
        j_pass = sum(int(x) for x in re.findall(r"\b(\d+)\s+passed\b", rest))
        j_fail = sum(int(x) for x in re.findall(r"\b(\d+)\s+failed\b", rest))
        j_skip = sum(int(x) for x in re.findall(r"\b(\d+)\s+(?:skipped|todo|pending)\b", rest))
        if j_pass or j_fail or j_skip:
            _add(j_pass + j_fail + j_skip, j_pass + j_fail, j_skip, j_fail)
    if jest_suite_failed > 0:
        failed_count += jest_suite_failed
        if executed is None:
            executed = 0
            non_skipped_executed = 0

    # 6) Node (`node --test`): track `ℹ` spec-reporter SEPARATELY from `#` TAP-comment summary (including `todo`)
    node_spec_counts = {"tests": 0, "pass": 0, "fail": 0, "skipped": 0, "cancelled": 0, "todo": 0}
    node_spec_matched = False
    for nm in re.finditer(r"^\s*ℹ\s*(tests|pass|fail|skipped|cancelled|todo)\s+(\d+)\s*$", output, re.M):
        node_spec_counts[nm.group(1)] += int(nm.group(2))
        node_spec_matched = True
    if node_spec_matched:
        ns_skip = node_spec_counts["skipped"] + node_spec_counts["todo"]
        ns_fail = node_spec_counts["fail"] + node_spec_counts["cancelled"]
        ns_exec = max(node_spec_counts["tests"], node_spec_counts["pass"] + ns_fail + ns_skip)
        _add(ns_exec, node_spec_counts["pass"] + ns_fail, ns_skip, ns_fail)

    node_tap_counts = {"tests": 0, "pass": 0, "fail": 0, "skipped": 0, "cancelled": 0, "todo": 0}
    node_tap_matched = False
    for nm in re.finditer(r"^\s*#\s*(tests|pass|fail|skipped|cancelled|todo)\s+(\d+)\s*$", output, re.M):
        node_tap_counts[nm.group(1)] += int(nm.group(2))
        node_tap_matched = True
    if node_tap_matched:
        nt_skip = node_tap_counts["skipped"] + node_tap_counts["todo"]
        nt_fail = node_tap_counts["fail"] + node_tap_counts["cancelled"]
        nt_exec = max(node_tap_counts["tests"], node_tap_counts["pass"] + nt_fail + nt_skip)
        _add(nt_exec, node_tap_counts["pass"] + nt_fail, nt_skip, nt_fail)

    # 7) Strict anchored pytest terminal summary + dedicated shell-suite footer
    pytest_item = r"\d+\s+(?:passed|failed|skipped|errors?|xfailed|xpassed|deselected|warnings?|rerun)"
    pytest_line_re = re.compile(
        rf"^\s*(?:=+\s*)?({pytest_item}(?:\s*,\s*{pytest_item})*)(?:\s+in\s+\d+(?:\.\d+)?s(?:\s*\([^)]*\))?)?(?:\s*=+)?\s*$",
        re.I,
    )
    shell_footer_re = re.compile(
        r"^\s*[A-Za-z0-9_./-]+\s+tests:\s*(\d+)\s+passed,\s*(\d+)\s+failed(?:\s*,\s*(\d+)\s+skipped)?\s*$",
        re.I,
    )
    for raw_line in output.splitlines():
        s = raw_line.strip()
        if not s:
            continue
        sfm = shell_footer_re.match(s)
        if sfm:
            sp, sf, ss = int(sfm.group(1)), int(sfm.group(2)), int(sfm.group(3) or 0)
            _add(sp + sf + ss, sp + sf, ss, sf)
            continue
        pm = pytest_line_re.match(s)
        if not pm:
            continue
        items_str = pm.group(1)
        p_pass = sum(int(x) for x in re.findall(r"\b(\d+)\s+passed\b", items_str, re.I))
        p_fail = sum(int(x) for x in re.findall(r"\b(\d+)\s+failed\b", items_str, re.I))
        p_err = sum(int(x) for x in re.findall(r"\b(\d+)\s+errors?\b", items_str, re.I))
        p_skip = sum(int(x) for x in re.findall(r"\b(\d+)\s+skipped\b", items_str, re.I))
        p_xfail = sum(int(x) for x in re.findall(r"\b(\d+)\s+xfailed\b", items_str, re.I))
        p_xpass = sum(int(x) for x in re.findall(r"\b(\d+)\s+xpassed\b", items_str, re.I))
        p_exec = p_pass + p_fail + p_err + p_skip + p_xfail + p_xpass
        if p_exec > 0:
            _add(p_exec, p_exec - p_skip, p_skip, p_fail + p_err)

    # 8) TAP (`ok N` / `not ok N`) — independent of Node `ℹ` spec-reporter; only deduct overlapping `#` Node TAP counts
    tap_ok_lines = re.findall(r"^\s*ok\s+\d+\b(.*)$", output, re.M)
    tap_not_ok_lines = re.findall(r"^\s*not ok\s+\d+\b(.*)$", output, re.M)
    if tap_ok_lines or tap_not_ok_lines:
        tap_pass = 0
        tap_skip = 0
        tap_fail = 0
        for rest in tap_ok_lines:
            if re.search(r"(?:^|[^\\])(?:\\\\)*#\s*(?:SKIP|TODO)\b", rest, re.I):
                tap_skip += 1
            else:
                tap_pass += 1
        for rest in tap_not_ok_lines:
            if re.search(r"(?:^|[^\\])(?:\\\\)*#\s*TODO\b", rest, re.I):
                tap_skip += 1
            else:
                tap_fail += 1
        if node_tap_matched:
            extra_skip = max(0, tap_skip - (node_tap_counts["skipped"] + node_tap_counts["todo"]))
            extra_fail = max(0, tap_fail - (node_tap_counts["fail"] + node_tap_counts["cancelled"]))
            if extra_skip > 0 or extra_fail > 0:
                _add(extra_skip, 0, extra_skip, extra_fail)
        else:
            if tap_pass or tap_skip or tap_fail:
                _add(tap_pass + tap_skip + tap_fail, tap_pass + tap_fail, tap_skip, tap_fail)

    # 9) Zero-test hard markers across ecosystems (when no tests actually executed)
    zero_markers = [
        re.compile(r"collected 0 items", re.I),
        re.compile(r"no tests ran", re.I),
        re.compile(r"\[no test files\]", re.I),
        re.compile(r"running 0 tests", re.I),
        re.compile(r"Ran 0 tests in", re.I),
        re.compile(r"No test files found", re.I),
    ]
    if executed is None and any(p.search(output) for p in zero_markers):
        executed = 0
        non_skipped_executed = 0

    return {
        "executed_count": executed,
        "skipped_count": skipped,
        "failed_count": failed_count,
        "non_skipped_executed": non_skipped_executed,
        "go_cached": go_cached,
        "go_nonverbose_fallback": go_nonverbose_fallback,
    }


def _path_is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _strip_repo_prefix_parts(repo_root: Path, raw_path: Path) -> list[str] | None:
    """Return path components relative to `repo_root` without collapsing `..` or resolving symlinks inside `repo_root`."""
    if not raw_path.is_absolute():
        return list(raw_path.parts)
    parts = raw_path.parts
    root_parts = repo_root.parts
    if len(parts) >= len(root_parts) and parts[: len(root_parts)] == root_parts:
        return list(parts[len(root_parts) :])
    # Handle OS-level ancestor aliases above repo_root (e.g. /tmp -> /private/tmp on macOS)
    # Strictly < len(parts) so the leaf itself is NEVER resolved; reject `..` or symlinks before repo_root.
    for idx in range(1, len(parts)):
        if ".." in parts[:idx]:
            break
        prefix = Path(*parts[:idx])
        if prefix.is_symlink():
            continue
        try:
            if prefix.resolve() == repo_root:
                return list(parts[idx:])
        except OSError:
            continue
    return None


def _collect_symlink_chain_rels(
    repo_root: Path,
    raw_path: Path,
    allow_dir_target: bool = False,
) -> tuple[str | None, list[str], list[str], Path | None]:
    """Walk EVERY path component and symlink hop from `repo_root` (max 40 hops).
    Returns `(error_code, symlink_rels, all_rels, final_path)` where `all_rels` lists all
    intermediate/leaf symlinks plus the final resolved target (deduplicated, repo-relative POSIX).
    """
    pending = _strip_repo_prefix_parts(repo_root, raw_path)
    if pending is None:
        return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", [], [], None

    cur = repo_root
    symlink_rels: list[str] = []
    hops = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not cur.is_dir():
                return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", symlink_rels, list(symlink_rels), None
            cur = cur.parent
            if not _path_is_within(cur, repo_root):
                return "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", [], [], None
            continue
        nxt = cur / part
        if not nxt.exists() and not nxt.is_symlink():
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", symlink_rels, list(symlink_rels), None
        if nxt.is_symlink():
            hops += 1
            if hops > 40:
                return "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", symlink_rels, list(symlink_rels), None
            if not _path_is_within(nxt, repo_root):
                return "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", symlink_rels, list(symlink_rels), None
            link_rel = nxt.relative_to(repo_root).as_posix()
            if link_rel not in symlink_rels:
                symlink_rels.append(link_rel)
            try:
                target_str = os.readlink(nxt)
            except OSError:
                return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", symlink_rels, list(symlink_rels), None
            if os.path.isabs(target_str):
                abs_parts = _strip_repo_prefix_parts(repo_root, Path(target_str))
                if abs_parts is None:
                    return "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", symlink_rels, list(symlink_rels), None
                cur = repo_root
                pending = abs_parts + pending
            else:
                pending = list(Path(target_str).parts) + pending
        else:
            cur = nxt

    if not _path_is_within(cur, repo_root):
        return "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", symlink_rels, list(symlink_rels), None
    if cur.is_file():
        final_rel = cur.relative_to(repo_root).as_posix()
        all_rels = list(symlink_rels)
        if final_rel not in all_rels:
            all_rels.append(final_rel)
        return None, symlink_rels, all_rels, cur
    if allow_dir_target and cur.is_dir() and symlink_rels:
        return None, symlink_rels, list(symlink_rels), cur
    return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", symlink_rels, list(symlink_rels), None


def _verify_pinned_file_paths(
    repo_root: Path,
    rev: str,
    raw_path: Path,
    allow_dir_symlink: bool = False,
) -> tuple[str | None, list[str]]:
    """Verify EVERY intermediate/leaf symlink hop AND final target of `raw_path` match `<rev>`.
    Returns `(error_code, relpaths)` including every symlink hop plus the final target file.
    """
    err, symlink_rels, all_rels, final_path = _collect_symlink_chain_rels(
        repo_root, raw_path, allow_dir_target=allow_dir_symlink
    )
    if err is not None or final_path is None:
        return err or "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels

    # Verify EVERY intermediate and leaf symlink hop is a tracked 120000 blob with matching readlink target
    for link_rel in symlink_rels:
        link_p = repo_root / link_rel
        rc, mode, obj_type, sha, matched = git_ls_tree_entry(repo_root, rev, link_rel)
        if rc != 0 or matched != link_rel or obj_type != "blob" or mode != "120000" or not sha:
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels
        try:
            link_target_bytes = os.readlink(link_p).encode("utf-8", errors="surrogateescape")
        except OSError:
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels
        if git_blob_sha1_bytes(link_target_bytes) != sha:
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels

    if final_path.is_file():
        rel = final_path.relative_to(repo_root).as_posix()
        rc, mode, obj_type, sha, matched = git_ls_tree_entry(repo_root, rev, rel)
        if rc != 0 or matched != rel or obj_type != "blob" or mode not in ("100644", "100755") or not sha:
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels
        if git_blob_sha1(final_path) != sha:
            return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels
    elif not (allow_dir_symlink and final_path.is_dir() and symlink_rels):
        return "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", all_rels

    return None, all_rels


def _verify_pinned_file(repo_root: Path, rev: str, raw_path: Path) -> tuple[str | None, str | None]:
    """Verify `raw_path` (including directory symlinks in pinned chain) matches tracked blob in `<rev>`.
    Returns (error_code, relpath). error_code is None on success.
    """
    err, rels = _verify_pinned_file_paths(repo_root, rev, raw_path, allow_dir_symlink=raw_path.is_symlink())
    return err, (rels[-1] if rels else None)


_HOOK_INTERPRETERS = frozenset(
    {
        "bash",
        "sh",
        "zsh",
        "python",
        "python3",
        "node",
        "env",
        "/usr/bin/env",
        "/bin/sh",
        "/bin/bash",
        "/usr/bin/python3",
    }
)
_SHELL_META_RE = re.compile(r"[;|&`><\n\r]|\$\(")
_HOOK_SCRIPT_EXTS = (".py", ".sh", ".js", ".ts", ".mjs", ".cjs", ".json", ".yaml", ".yml", ".toml")


def _extract_hook_commands_from_json(obj: Any, inside_hooks: bool = False) -> list[str]:
    cmds: list[str] = []
    if isinstance(obj, dict):
        if inside_hooks and isinstance(obj.get("command"), str):
            cmds.append(obj["command"])
        for k, v in obj.items():
            cmds.extend(_extract_hook_commands_from_json(v, inside_hooks=inside_hooks or (k == "hooks")))
    elif isinstance(obj, list):
        for item in obj:
            cmds.extend(_extract_hook_commands_from_json(item, inside_hooks=inside_hooks))
    return cmds


CANONICAL_H_GATES_PY = frozenset({".claude/hooks/h-gates-stop.py", ".agents/hooks/h-gates-stop.py"})
CANONICAL_H_GATES_SH = frozenset({".claude/hooks/h-gates-stop.sh", ".agents/hooks/h-gates-stop.sh"})
SHIPPED_HOOK_MARKER = "# managed-by: ai-workflow-kit"
_SAFE_SET_LINE_RE = re.compile(r"^set(?:\s+(?:-[eu]+|-[eu]*o\s+pipefail))+$")
_SAFE_STATIC_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=(?:\"[^\"]*\"|'[^']*'|[^\s;|&`><$()]+)$")
_SAFE_SCRIPT_DIR_ASSIGN_RE = re.compile(
    r'^SCRIPT_DIR=(?:"\$\(cd "\$\(dirname "\$0"\)" && pwd\)"|"\$\(dirname "\$0"\)"|\$\(dirname "\$0"\))$'
)


def _is_canonical_h_gates_py(path: Path, repo_root: Path) -> bool:
    try:
        res = path.resolve(strict=True)
    except OSError:
        return False
    if not _path_is_within(res, repo_root) or not res.is_file():
        return False
    rel = res.relative_to(repo_root).as_posix()
    if rel not in CANONICAL_H_GATES_PY:
        return False
    try:
        text = res.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return SHIPPED_HOOK_MARKER in text


def _is_canonical_h_gates_sh(
    path: Path,
    repo_root: Path,
    wrapper_targets: list[Path],
    wrapper_had_error: bool,
) -> bool:
    if wrapper_had_error or len(wrapper_targets) != 1:
        return False
    try:
        res = path.resolve(strict=True)
    except OSError:
        return False
    if not _path_is_within(res, repo_root) or not res.is_file():
        return False
    rel = res.relative_to(repo_root).as_posix()
    if rel not in CANONICAL_H_GATES_SH:
        return False
    try:
        text = res.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    if SHIPPED_HOOK_MARKER not in text:
        return False
    return _is_canonical_h_gates_py(wrapper_targets[0], repo_root)


def _parse_shell_wrapper_targets(
    script_path: Path,
    repo_root: Path,
    blockers: list[dict[str, Any]],
) -> tuple[list[Path], bool]:
    """Parse explicit script targets invoked by a shell wrapper hook. Fails closed on unsupported lines."""
    targets: list[Path] = []
    had_error = False
    try:
        text = script_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "path": str(script_path)})
        return targets, True

    parent_str = str(script_path.parent)
    repo_str = str(repo_root)
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if _SAFE_SET_LINE_RE.fullmatch(line):
            continue
        if _SAFE_SCRIPT_DIR_ASSIGN_RE.match(line):
            continue
        if _SAFE_STATIC_ASSIGN_RE.match(line) and not _SHELL_META_RE.search(line):
            continue
        expanded = (
            line.replace('"$(dirname "$0")"', f'"{parent_str}"')
            .replace('$(dirname "$0")', parent_str)
            .replace("${SCRIPT_DIR}", parent_str)
            .replace("$SCRIPT_DIR", parent_str)
            .replace("${CLAUDE_PROJECT_DIR}", repo_str)
            .replace("$CLAUDE_PROJECT_DIR", repo_str)
            .replace('"$@"', "")
            .replace("$@", "")
        )
        if _SHELL_META_RE.search(expanded):
            blockers.append(
                {
                    "code": "UNRESOLVABLE_GOVERNANCE_REF",
                    "source": str(script_path),
                    "detail": "Shell hook wrapper contains unresolvable shell metacharacters.",
                }
            )
            had_error = True
            continue
        try:
            tokens = shlex.split(expanded)
        except ValueError:
            blockers.append(
                {
                    "code": "UNRESOLVABLE_GOVERNANCE_REF",
                    "source": str(script_path),
                    "detail": "Failed to tokenize shell hook wrapper invocation.",
                }
            )
            had_error = True
            continue
        if not tokens:
            continue
        if tokens[0] == "exec":
            tokens = tokens[1:]
        if not tokens:
            blockers.append(
                {
                    "code": "UNRESOLVABLE_GOVERNANCE_REF",
                    "source": str(script_path),
                    "detail": "Empty exec invocation in shell hook wrapper.",
                }
            )
            had_error = True
            continue

        # Must be either a recognized interpreter invocation OR a direct repo-local executable path
        first_tok = tokens[0]
        is_interp = first_tok in _HOOK_INTERPRETERS
        is_direct_path = ("/" in first_tok) and not is_interp
        if not is_interp and not is_direct_path:
            blockers.append(
                {
                    "code": "UNRESOLVABLE_GOVERNANCE_REF",
                    "source": str(script_path),
                    "detail": f"Unsupported shell hook wrapper command `{first_tok}`.",
                }
            )
            had_error = True
            continue

        resolved_in_line = False
        skip_next = False
        for idx, tok in enumerate(tokens):
            if skip_next:
                skip_next = False
                continue
            if idx == 0 and is_interp:
                continue
            if is_interp and tok in _HOOK_INTERPRETERS:
                continue
            if tok.startswith("-"):
                if tok in ("-c", "-e"):
                    blockers.append(
                        {
                            "code": "UNRESOLVABLE_GOVERNANCE_REF",
                            "source": str(script_path),
                            "detail": f"Dynamic inline execution flag `{tok}` in hook wrapper.",
                        }
                    )
                    had_error = True
                    resolved_in_line = True
                    break
                if tok in ("-m", "--mode", "--protocol", "--repo"):
                    skip_next = True
                continue
            if "$" in tok:
                blockers.append(
                    {
                        "code": "UNRESOLVABLE_GOVERNANCE_REF",
                        "source": str(script_path),
                        "detail": "Unexpanded variable in shell hook wrapper target.",
                    }
                )
                had_error = True
                resolved_in_line = True
                break
            cand = Path(tok) if os.path.isabs(tok) else (repo_root / tok)
            try:
                cres = cand.resolve(strict=True)
            except OSError:
                blockers.append(
                    {
                        "code": "UNRESOLVABLE_GOVERNANCE_REF",
                        "source": str(script_path),
                        "ref": tok,
                    }
                )
                had_error = True
                resolved_in_line = True
                break
            if not _path_is_within(cres, repo_root):
                blockers.append(
                    {
                        "code": "LEDGER_GOVERNANCE_SYMLINK_ESCAPE",
                        "source": str(script_path),
                        "ref": tok,
                    }
                )
                had_error = True
                resolved_in_line = True
                break
            targets.append(cand)
            resolved_in_line = True
            break

        if not resolved_in_line:
            blockers.append(
                {
                    "code": "UNRESOLVABLE_GOVERNANCE_REF",
                    "source": str(script_path),
                    "detail": "Shell hook wrapper line did not resolve to an in-repo target script.",
                }
            )
            had_error = True
    return targets, had_error


def _walk_files_in_dir(
    root_dir: Path,
    repo_root: Path,
    blockers: list[dict[str, Any]],
    visited: set[Path] | None = None,
) -> list[Path]:
    if visited is None:
        visited = set()
    files: list[Path] = []
    if not root_dir.exists() and not root_dir.is_symlink():
        return files
    if root_dir.is_symlink():
        try:
            r = root_dir.resolve(strict=True)
        except OSError:
            blockers.append({"code": "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", "path": str(root_dir)})
            return files
        if not _path_is_within(r, repo_root):
            blockers.append({"code": "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", "path": str(root_dir)})
            return files
        if r.is_file():
            return [root_dir]
        if r in visited:
            return files
        visited.add(r)
        root_dir = r
    else:
        try:
            r_dir = root_dir.resolve(strict=True)
        except OSError:
            return files
        if r_dir in visited:
            return files
        visited.add(r_dir)

    for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
        dp = Path(dirpath)
        for dname in list(dirnames):
            d_full = dp / dname
            if d_full.is_symlink():
                dirnames.remove(dname)
                try:
                    dr = d_full.resolve(strict=True)
                except OSError:
                    blockers.append({"code": "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", "path": str(d_full)})
                    continue
                if not _path_is_within(dr, repo_root):
                    blockers.append({"code": "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", "path": str(d_full)})
                    continue
                if dr.is_dir() and dr not in visited:
                    files.extend(_walk_files_in_dir(dr, repo_root, blockers, visited=visited))
        for fname in filenames:
            files.append(dp / fname)
    return files


def check_active_governance(
    gov_repo: Path,
    gov_head_sha: str | None,
    sprint_path: Path | None,
    is_separate_ledger: bool,
    blockers: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    pinned_sprint_rel: str | None = None,
    pinned_sprint_rels: list[str] | None = None,
) -> dict[str, Any]:
    """A1.3: Active governance scope dirty check + loaded/hook input pinning."""
    gov_root = gov_repo.resolve()
    pinned_files: list[Path] = []
    governed_data_patterns: list[str] = []
    h_gates_active = False
    has_custom_active_hook = False
    manifest_found = False

    # 1) Always-active top-level governance docs if present on disk
    always_active_docs = (
        "docs/task/progress.md",
        "docs/task/pitfalls.md",
        "docs/qa/pitfalls.md",
        "pitfalls.md",
        "AGENTS.md",
        "CLAUDE.md",
        "README.md",
    )
    for rel in always_active_docs:
        cand = gov_root / rel
        if cand.exists() or cand.is_symlink():
            pinned_files.append(cand)

    sprint_rels_in_gov: list[str] = []
    for sr in (pinned_sprint_rels or []):
        if sr and sr not in sprint_rels_in_gov:
            sprint_rels_in_gov.append(sr)
    if pinned_sprint_rel and pinned_sprint_rel not in sprint_rels_in_gov:
        sprint_rels_in_gov.append(pinned_sprint_rel)
    if sprint_rels_in_gov:
        for sr in sprint_rels_in_gov:
            pinned_files.append(gov_root / sr)
    elif sprint_path is not None:
        if sprint_path.is_symlink():
            try:
                lp = sprint_path.parent.resolve(strict=True)
                if _path_is_within(lp, gov_root):
                    l_rel = (lp / sprint_path.name).relative_to(gov_root).as_posix()
                    if l_rel not in sprint_rels_in_gov:
                        sprint_rels_in_gov.append(l_rel)
            except OSError:
                pass
        try:
            s_res = sprint_path.resolve(strict=True)
            if _path_is_within(s_res, gov_root):
                r_rel = s_res.relative_to(gov_root).as_posix()
                if r_rel not in sprint_rels_in_gov:
                    sprint_rels_in_gov.append(r_rel)
                pinned_files.append(sprint_path)
        except OSError:
            pass
    sprint_rels_set = set(sprint_rels_in_gov)

    # 2) All files (ignoring empty directories!) under .claude/, .gemini/, .agents/
    for cfg_dir in (".claude", ".gemini", ".agents"):
        pinned_files.extend(_walk_files_in_dir(gov_root / cfg_dir, gov_root, blockers))

    # 3) Parse active hook JSON configs
    hook_json_files: list[Path] = []
    for base_dir in (gov_root / ".claude", gov_root / ".gemini"):
        if base_dir.is_dir():
            for p in sorted(base_dir.glob("settings*.json")):
                if p.is_file() or p.is_symlink():
                    hook_json_files.append(p)
    agents_hooks = gov_root / ".agents" / "hooks.json"
    if agents_hooks.is_file() or agents_hooks.is_symlink():
        hook_json_files.append(agents_hooks)

    hook_scripts: list[Path] = []
    wrapper_cache: dict[Path, tuple[list[Path], bool]] = {}

    def _inspect_wrapper(hs: Path) -> tuple[list[Path], bool]:
        key = hs.resolve() if hs.exists() else hs
        if key not in wrapper_cache:
            wrapper_cache[key] = _parse_shell_wrapper_targets(hs, gov_root, blockers)
        return wrapper_cache[key]

    for hj in hook_json_files:
        try:
            data = json.loads(hj.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "path": str(hj), "detail": "Invalid hook JSON config."})
            continue
        is_hooks_root = hj.name == "hooks.json"
        cmds = _extract_hook_commands_from_json(data, inside_hooks=is_hooks_root)
        for cmd in cmds:
            if _SHELL_META_RE.search(cmd):
                blockers.append(
                    {
                        "code": "UNRESOLVABLE_GOVERNANCE_REF",
                        "source": str(hj),
                        "detail": "Hook command contains disallowed shell metacharacters.",
                    }
                )
                has_custom_active_hook = True
                continue
            expanded_cmd = (
                cmd.replace("${CLAUDE_PROJECT_DIR}", str(gov_root))
                .replace("$CLAUDE_PROJECT_DIR", str(gov_root))
                .replace("${PWD}", str(gov_root))
                .replace("$PWD", str(gov_root))
            )
            try:
                tokens = shlex.split(expanded_cmd)
            except ValueError:
                blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "source": str(hj), "detail": "Unparseable hook command."})
                has_custom_active_hook = True
                continue
            if not tokens or any("$" in t for t in tokens):
                blockers.append(
                    {
                        "code": "UNRESOLVABLE_GOVERNANCE_REF",
                        "source": str(hj),
                        "detail": "Hook command is empty or contains unexpanded environment variable.",
                    }
                )
                has_custom_active_hook = True
                continue
            cmd_targets: list[Path] = []
            cmd_had_error = False
            found_target = False
            skip_next = False
            for tok in tokens:
                if skip_next:
                    skip_next = False
                    continue
                if tok in _HOOK_INTERPRETERS:
                    continue
                if tok.startswith("-"):
                    if tok in ("-c", "-e"):
                        blockers.append(
                            {
                                "code": "UNRESOLVABLE_GOVERNANCE_REF",
                                "source": str(hj),
                                "detail": f"Dynamic inline execution `{tok}` in hook command.",
                            }
                        )
                        cmd_had_error = True
                        found_target = True
                        break
                    if tok in ("-m", "--mode", "--protocol", "--repo"):
                        skip_next = True
                    continue
                if "/" in tok or tok.endswith(_HOOK_SCRIPT_EXTS) or not found_target:
                    cand = Path(tok) if os.path.isabs(tok) else (gov_root / tok)
                    try:
                        cres = cand.resolve(strict=True)
                    except OSError:
                        blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "source": str(hj), "ref": tok})
                        cmd_had_error = True
                        found_target = True
                        break
                    if not _path_is_within(cres, gov_root):
                        blockers.append({"code": "LEDGER_GOVERNANCE_SYMLINK_ESCAPE", "source": str(hj), "ref": tok})
                        cmd_had_error = True
                        found_target = True
                        break
                    pinned_files.append(cand)
                    hook_scripts.append(cand)
                    cmd_targets.append(cand)
                    found_target = True

            # Classify ONLY by canonical shipped path + marker (never substring match!)
            cmd_is_shipped = False
            if (not cmd_had_error) and len(cmd_targets) == 1:
                t0 = cmd_targets[0]
                if _is_canonical_h_gates_py(t0, gov_root):
                    cmd_is_shipped = True
                elif t0.suffix == ".sh":
                    wt, werr = _inspect_wrapper(t0)
                    for wt_p in wt:
                        pinned_files.append(wt_p)
                    if _is_canonical_h_gates_sh(t0, gov_root, wt, werr):
                        cmd_is_shipped = True

            if cmd_is_shipped:
                h_gates_active = True
            else:
                has_custom_active_hook = True

    # 4) Parse any remaining shell wrapper hooks under .claude/hooks/* or .agents/hooks/*
    for hooks_dir in (gov_root / ".claude" / "hooks", gov_root / ".agents" / "hooks"):
        if hooks_dir.is_dir():
            for hp in sorted(hooks_dir.iterdir()):
                if hp.is_file() and hp.suffix == ".sh" and hp not in hook_scripts:
                    hook_scripts.append(hp)
    for hs in list(hook_scripts):
        if hs.is_file() and hs.suffix == ".sh":
            wrapper_targets, _ = _inspect_wrapper(hs)
            for wt in wrapper_targets:
                pinned_files.append(wt)

    # 5) Explicit governance data manifests (.claude/governance-inputs.json or .agents/governance-inputs.json)
    for mf_rel in (".claude/governance-inputs.json", ".agents/governance-inputs.json"):
        mf = gov_root / mf_rel
        if mf.exists() or mf.is_symlink():
            manifest_found = True
            pinned_files.append(mf)
            try:
                mdata = json.loads(mf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "path": mf_rel, "detail": "Invalid governance-inputs.json."})
                continue
            raw_list = mdata if isinstance(mdata, list) else (mdata.get("paths") if isinstance(mdata, dict) else None)
            if raw_list is None and isinstance(mdata, dict):
                raw_list = mdata.get("inputs")
            if not isinstance(raw_list, list) or not all(isinstance(x, str) for x in raw_list):
                blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "path": mf_rel, "detail": "Manifest must list repo-relative path/glob strings."})
                continue
            for pat in raw_list:
                if not pat or pat.startswith("/") or "\\" in pat or ".." in pat.split("/") or re.match(r"^[A-Za-z]:", pat):
                    blockers.append({"code": "UNRESOLVABLE_GOVERNANCE_REF", "path": mf_rel, "ref": pat})
                    continue
                governed_data_patterns.append(pat)
                for match_p in sorted(gov_root.glob(pat)):
                    if match_p.is_dir():
                        pinned_files.extend(_walk_files_in_dir(match_p, gov_root, blockers))
                    elif match_p.exists() or match_p.is_symlink():
                        pinned_files.append(match_p)

    # 6) Built-in h-gates-stop data roots
    if h_gates_active:
        for data_root in ("assessment", "data/derived"):
            pinned_files.extend(_walk_files_in_dir(gov_root / data_root, gov_root, blockers))

    # 7) Custom active hook requires explicit governance-inputs.json manifest
    if has_custom_active_hook and not manifest_found:
        blockers.append(
            {
                "code": "UNDECLARED_HOOK_GOVERNANCE_INPUTS",
                "detail": "Custom active hook configured without .claude/governance-inputs.json or .agents/governance-inputs.json manifest.",
            }
        )

    def _is_gov_path(p: str) -> bool:
        norm = _strip_leading_dot_slash(p)
        if norm in ("AGENTS.md", "CLAUDE.md", "README.md", "pitfalls.md"):
            return True
        if norm.startswith(("docs/", ".claude/", ".gemini/", ".agents/")):
            return True
        if norm in sprint_rels_set:
            return True
        if h_gates_active and norm.startswith(("assessment/", "data/derived/")):
            return True
        for pat in governed_data_patterns:
            if fnmatch.fnmatch(norm, pat) or norm.startswith(pat.rstrip("/") + "/"):
                return True
        return False

    # 8) Dual-repo ledger dirty classification (`git status --porcelain -z -uall`)
    dirty_total = 0
    if is_separate_ledger:
        l_rc, l_entries = git_status_porcelain_z(gov_root)
        if l_rc != 0:
            blockers.append({"code": "LEDGER_GIT_STATUS_FAILED", "exit_code": l_rc})
        else:
            dirty_total = len(l_entries)
            gov_dirty: list[str] = []
            non_gov_dirty: list[str] = []

            for _, p_new, p_old in l_entries:
                paths_to_check = [p for p in (p_new, p_old) if p]
                for p_item in paths_to_check:
                    if _is_gov_path(p_item):
                        gov_dirty.append(p_item)
                    else:
                        non_gov_dirty.append(p_item)

            if gov_dirty:
                blockers.append(
                    {
                        "code": "DIRTY_LEDGER_WORKTREE",
                        "detail": f"Ledger repo has {len(gov_dirty)} uncommitted governance-scope entries.",
                        "sample": sorted(set(gov_dirty))[:15],
                    }
                )
            if non_gov_dirty:
                warnings.append(
                    {
                        "code": "WARN_LEDGER_NON_GOVERNANCE_DIRTY",
                        "detail": f"Ledger repo has {len(set(non_gov_dirty))} dirty path(s) outside active governance scope.",
                        "paths": sorted(set(non_gov_dirty)),
                    }
                )

    # 9) Pin-verify all enumerated active governance files + detect deleted tracked governance files
    if gov_head_sha:
        seen_raw: set[str] = set()
        bad_untracked: list[str] = []
        bad_escapes: list[str] = []
        for pf in pinned_files:
            key = str(pf)
            if key in seen_raw:
                continue
            seen_raw.add(key)
            err_code, rel = _verify_pinned_file(gov_root, gov_head_sha, pf)
            if err_code == "LEDGER_GOVERNANCE_SYMLINK_ESCAPE":
                bad_escapes.append(rel or str(pf))
            elif err_code == "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT":
                bad_untracked.append(rel or str(pf))

        # Catch deleted tracked active governance files via git ls-tree
        tm_rc, tracked_manifest = git_ls_tree_manifest(gov_root, gov_head_sha)
        if tm_rc == 0:
            for t_rel in tracked_manifest:
                in_active_tracked = (
                    t_rel in always_active_docs
                    or t_rel.startswith((".claude/", ".gemini/", ".agents/"))
                    or (t_rel in sprint_rels_set)
                    or (h_gates_active and t_rel.startswith(("assessment/", "data/derived/")))
                    or any(
                        fnmatch.fnmatch(t_rel, pat) or t_rel.startswith(pat.rstrip("/") + "/")
                        for pat in governed_data_patterns
                    )
                )
                if in_active_tracked:
                    disk_p = gov_root / t_rel
                    if not disk_p.exists() and not disk_p.is_symlink():
                        bad_untracked.append(t_rel)

        if bad_escapes:
            blockers.append(
                {
                    "code": "LEDGER_GOVERNANCE_SYMLINK_ESCAPE",
                    "paths": sorted(set(bad_escapes))[:15],
                }
            )
        if bad_untracked:
            blockers.append(
                {
                    "code": "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT",
                    "detail": "Active/loaded governance input is untracked, gitignored, deleted, or modified vs HEAD.",
                    "paths": sorted(set(bad_untracked))[:15],
                }
            )

    return {
        "repo": str(gov_root),
        "head_sha": gov_head_sha,
        "dirty_files": dirty_total,
        "pinned_count": len(pinned_files),
        "h_gates_active": h_gates_active,
        "sprint_rel_in_gov": sprint_rels_in_gov[-1] if sprint_rels_in_gov else None,
        "sprint_rels_in_gov": sprint_rels_in_gov,
    }


def _symlink_target_safe(relpath: str, link_target: str, snap_resolved: Path) -> bool:
    """Return True iff `link_target` is relative, NUL-free, and stays within `snap_resolved`."""
    if not link_target or "\0" in link_target or link_target.startswith("/") or re.match(r"^[A-Za-z]:", link_target):
        return False
    sim = os.path.normpath(os.path.join(os.path.dirname(relpath), link_target))
    if sim == ".." or sim.startswith("../") or os.path.isabs(sim):
        return False
    try:
        resolved = (snap_resolved / relpath).parent.joinpath(link_target).resolve()
    except OSError:
        return False
    return _path_is_within(resolved, snap_resolved)


def _check_snapshot_manifest(
    snapshot: Path,
    manifest: dict[str, tuple[str, str]],
    err_code: str,
) -> dict[str, Any] | None:
    """Verify snapshot contains zero .git, exact manifest paths (100644/100755/120000), safe symlinks, and exact Git blob SHA-1s."""
    snap_resolved = snapshot.resolve()
    if (snapshot / ".git").exists() or (snapshot / ".git").is_symlink():
        return {"code": err_code, "detail": "Snapshot unexpectedly contains .git entry."}

    found_paths: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(snapshot, followlinks=False):
        dp = Path(dirpath)
        for dname in list(dirnames):
            d_full = dp / dname
            if dname == ".git":
                return {"code": err_code, "detail": "Disallowed .git directory in snapshot."}
            if d_full.is_symlink():
                rel = d_full.relative_to(snapshot).as_posix()
                found_paths.add(rel)
                dirnames.remove(dname)
        for fname in filenames:
            f_full = dp / fname
            try:
                st = os.lstat(f_full)
            except OSError:
                return {"code": err_code, "detail": f"Unable to stat snapshot entry: {fname}"}
            if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
                return {"code": err_code, "detail": f"Non-regular/non-symlink entry in snapshot: {fname}"}
            rel = f_full.relative_to(snapshot).as_posix()
            found_paths.add(rel)

    expected_paths = set(manifest.keys())
    if found_paths != expected_paths:
        missing = sorted(expected_paths - found_paths)[:10]
        extra = sorted(found_paths - expected_paths)[:10]
        return {
            "code": err_code,
            "detail": "Snapshot file set does not match immutable git ls-tree manifest.",
            "missing_sample": missing,
            "extra_sample": extra,
        }

    for rel, (expected_mode, expected_sha) in manifest.items():
        entry_path = snapshot / rel
        try:
            st = os.lstat(entry_path)
        except OSError:
            return {"code": err_code, "detail": f"Missing snapshot entry `{rel}`.", "path": rel}
        if expected_mode == "120000":
            if not stat.S_ISLNK(st.st_mode):
                return {"code": err_code, "detail": f"Expected symlink for `{rel}`.", "path": rel}
            link_target = os.readlink(entry_path)
            if not _symlink_target_safe(rel, link_target, snap_resolved):
                return {"code": "LIVE_SCRIPT_SYMLINK_FORBIDDEN", "detail": f"Escaping symlink `{rel}` in snapshot.", "path": rel}
            actual_sha = git_blob_sha1_bytes(link_target.encode("utf-8", errors="surrogateescape"))
            if actual_sha != expected_sha:
                return {"code": err_code, "detail": f"Snapshot symlink blob SHA mismatch for `{rel}`.", "path": rel}
        else:
            if not stat.S_ISREG(st.st_mode):
                return {"code": err_code, "detail": f"Expected regular file for `{rel}`.", "path": rel}
            if bool(st.st_mode & 0o111) != (expected_mode == "100755"):
                return {
                    "code": err_code,
                    "detail": f"Snapshot executable mode mismatch for `{rel}`.",
                    "path": rel,
                }
            actual_sha = git_blob_sha1(entry_path)
            if actual_sha != expected_sha:
                return {
                    "code": err_code,
                    "detail": f"Snapshot file blob SHA mismatch for `{rel}`.",
                    "path": rel,
                }
    return None


def _verify_ro_snapshot_isolation(snapshot: Path) -> bool:
    """Verify kernel RO mount across snapshot + all subdirs + regular files (with protected parent), OR non-owner unwritable tree & parent."""
    if not snapshot.is_dir() or snapshot.is_symlink():
        return False
    euid = os.geteuid() if hasattr(os, "geteuid") else -1
    st_rdonly = getattr(os, "ST_RDONLY", 0)

    def _is_rdonly_mount(p: Path) -> bool:
        if not st_rdonly:
            return False
        try:
            return bool(os.statvfs(p).f_flag & st_rdonly)
        except OSError:
            return False

    def _is_non_owner_unwritable(p: Path) -> bool:
        if euid == 0:
            return False
        try:
            st = os.lstat(p)
        except OSError:
            return False
        if st.st_uid == euid:
            return False
        if not stat.S_ISLNK(st.st_mode) and os.access(p, os.W_OK):
            return False
        return True

    # Parent directory MUST be protected against swap/rename by current euid
    parent = snapshot.parent
    if not (_is_rdonly_mount(parent) or _is_non_owner_unwritable(parent)):
        return False

    # Branch 1: Verify kernel ST_RDONLY on snapshot root, EVERY subdirectory, AND EVERY non-symlink file entry (catches writable bind mounts)
    if _is_rdonly_mount(snapshot):
        walk_failed = False

        def _on_walk_err(_exc: OSError) -> None:
            nonlocal walk_failed
            walk_failed = True

        all_sub_ro = True
        for dirpath, dirnames, filenames in os.walk(snapshot, followlinks=False, onerror=_on_walk_err):
            if walk_failed:
                return False
            dp = Path(dirpath)
            if not _is_rdonly_mount(dp):
                all_sub_ro = False
                break
            for dname in list(dirnames):
                if (dp / dname).is_symlink():
                    dirnames.remove(dname)
            for fname in filenames:
                f_full = dp / fname
                try:
                    fst = os.lstat(f_full)
                except OSError:
                    all_sub_ro = False
                    break
                if stat.S_ISLNK(fst.st_mode):
                    continue
                if not _is_rdonly_mount(f_full):
                    all_sub_ro = False
                    break
            if not all_sub_ro:
                break
        if walk_failed:
            return False
        if all_sub_ro:
            return True

    # Branch 2: Non-owner unwritable UID across root, subdirs, files, and symlinks (without following symlinks in os.access)
    if not _is_non_owner_unwritable(snapshot):
        return False
    walk_failed_uid = False

    def _on_walk_err_uid(_exc: OSError) -> None:
        nonlocal walk_failed_uid
        walk_failed_uid = True

    for dirpath, dirnames, filenames in os.walk(snapshot, followlinks=False, onerror=_on_walk_err_uid):
        if walk_failed_uid:
            return False
        dp = Path(dirpath)
        for dname in list(dirnames):
            d_full = dp / dname
            if not _is_non_owner_unwritable(d_full):
                return False
            if d_full.is_symlink():
                dirnames.remove(dname)
        for fname in filenames:
            if not _is_non_owner_unwritable(dp / fname):
                return False
    if walk_failed_uid:
        return False
    return True


def _read_exact(stream: Any, size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _materialize_snapshot_from_git(
    repo: Path,
    manifest: dict[str, tuple[str, str]],
    snapshot: Path,
) -> tuple[str | None, str | None]:
    """Materialize immutable snapshot directly from Git object store via single `git cat-file --batch`.
    Immune to `.gitattributes` (`export-ignore`, `export-subst`, `eol=crlf`); zero `.git/` dir.
    Files get 0500/0400, subdirs stay 0700 so finally cleanup succeeds cleanly.
    Returns `(error_code, detail)` where `error_code` is None on success.
    """
    snap_resolved = snapshot.resolve()
    items = sorted(manifest.items())

    for relpath, _ in items:
        norm = normalize_repo_relpath(relpath, allow_glob_chars=True)
        if norm != relpath or ".git" in relpath.split("/"):
            return "SNAPSHOT_MANIFEST_MISMATCH", f"Unsafe manifest path: {relpath}"
        if not _path_is_within(snap_resolved / relpath, snap_resolved):
            return "SNAPSHOT_MANIFEST_MISMATCH", f"Manifest path escapes snapshot: {relpath}"

    if not items:
        return None, None

    cat_env = os.environ.copy()
    cat_env["GIT_NO_REPLACE_OBJECTS"] = "1"
    proc = subprocess.Popen(
        _git_cmd("cat-file", "--batch"),
        cwd=str(repo),
        env=cat_env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None

    def _feed_stdin() -> None:
        try:
            for _, (_, sha) in items:
                proc.stdin.write(f"{sha}\n".encode("ascii"))
            proc.stdin.flush()
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    feeder = threading.Thread(target=_feed_stdin, daemon=True)
    feeder.start()

    err_code: str | None = None
    err_detail: str | None = None
    symlink_entries: list[tuple[str, str]] = []
    try:
        for relpath, (mode, expected_sha) in items:
            hdr_raw = proc.stdout.readline()
            if not hdr_raw:
                err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Unexpected EOF from git cat-file for `{relpath}`."
                break
            hdr_parts = hdr_raw.decode("ascii", errors="replace").strip().split()
            if len(hdr_parts) != 3 or hdr_parts[0] != expected_sha or hdr_parts[1] != "blob":
                err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Unexpected git object header for `{relpath}`."
                break
            try:
                size = int(hdr_parts[2])
            except ValueError:
                err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Invalid git object size for `{relpath}`."
                break
            data = _read_exact(proc.stdout, size)
            lf = _read_exact(proc.stdout, 1)
            if data is None or lf != b"\n":
                err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Truncated git object stream for `{relpath}`."
                break
            if git_blob_sha1_bytes(data) != expected_sha:
                err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Object SHA mismatch for `{relpath}`."
                break

            dest = snap_resolved / relpath
            # Create parent dirs with 0700
            cur = snap_resolved
            for part in Path(relpath).parts[:-1]:
                cur = cur / part
                if cur.is_symlink():
                    err_code, err_detail = "LIVE_SCRIPT_SYMLINK_FORBIDDEN", f"Parent path `{cur}` is a symlink."
                    break
                if not cur.exists():
                    cur.mkdir(mode=0o700)
                os.chmod(cur, 0o700)
            if err_code:
                break

            if mode == "120000":
                link_target = data.decode("utf-8", errors="surrogateescape")
                if not _symlink_target_safe(relpath, link_target, snap_resolved):
                    err_code = "LIVE_SCRIPT_SYMLINK_FORBIDDEN"
                    err_detail = f"Tracked symlink `{relpath}` escapes snapshot root."
                    break
                os.symlink(link_target, dest)
                symlink_entries.append((relpath, link_target))
            else:
                dest.write_bytes(data)
                os.chmod(dest, 0o500 if mode == "100755" else 0o400)
    except OSError as exc:
        err_code, err_detail = "SNAPSHOT_MANIFEST_MISMATCH", f"Snapshot write error: {exc}"
    finally:
        if err_code is not None:
            try:
                proc.terminate()
            except OSError:
                pass
        feeder.join(timeout=5)
        try:
            proc.stdout.close()
        except OSError:
            pass
        stderr_bytes = proc.stderr.read()
        try:
            proc.stderr.close()
        except OSError:
            pass
        rc = proc.wait()
        if err_code is None and rc != 0:
            err_code = "SNAPSHOT_MANIFEST_MISMATCH"
            err_detail = f"git cat-file --batch failed (rc={rc}): {stderr_bytes.decode('utf-8', errors='ignore').strip()}"

    if err_code is None:
        # Post-pass: verify even chained symlinks resolve strictly within snapshot root
        for relpath, link_target in symlink_entries:
            if not _symlink_target_safe(relpath, link_target, snap_resolved):
                return "LIVE_SCRIPT_SYMLINK_FORBIDDEN", f"Chained symlink `{relpath}` escapes snapshot root."

    return err_code, err_detail


def _rmtree_dir_fd(dir_fd: int) -> None:
    open_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        os.fchmod(dir_fd, 0o700)
    except OSError:
        pass
    try:
        names = os.listdir(dir_fd)
    except OSError:
        return
    for name in names:
        try:
            st = os.lstat(name, dir_fd=dir_fd)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            child_fd: int | None = None
            try:
                child_fd = os.open(name, open_flags, dir_fd=dir_fd)
                _rmtree_dir_fd(child_fd)
            except OSError:
                pass
            finally:
                if child_fd is not None:
                    try:
                        os.close(child_fd)
                    except OSError:
                        pass
            try:
                os.rmdir(name, dir_fd=dir_fd)
            except OSError:
                pass
        else:
            try:
                os.unlink(name, dir_fd=dir_fd)
            except OSError:
                pass


def _safe_rmtree(path: Path) -> None:
    """Symlink-safe dir_fd recursive teardown: never follows symlinks at root or any intermediate component."""
    try:
        st = os.lstat(path)
    except OSError:
        return
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        try:
            os.unlink(path)
        except OSError:
            pass
        return
    open_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    root_fd: int | None = None
    try:
        root_fd = os.open(path, open_flags)
        _rmtree_dir_fd(root_fd)
    except OSError:
        return
    finally:
        if root_fd is not None:
            try:
                os.close(root_fd)
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def _build_run_cmd_env(extra_pass: list[str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for k in RUN_CMD_TOOLCHAIN_ENV:
        if k in os.environ and not is_injection_env(k):
            env[k] = os.environ[k]
    if "PATH" not in env:
        env["PATH"] = LIVE_MINIMAL_PATH
    for k in extra_pass:
        if k in os.environ and not is_injection_env(k):
            env[k] = os.environ[k]
    return env


def _build_live_env(allow_vars: list[str]) -> dict[str, str]:
    env: dict[str, str] = {
        "PATH": LIVE_MINIMAL_PATH,
        "LC_ALL": "C",
        "LANG": "C.UTF-8",
    }
    for k in allow_vars:
        if k == "DEVFLOW_EXPECTED_HEAD":
            continue
        if is_injection_env(k):
            continue
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def _parse_live_profile(
    profile_path: Path,
    release_close: bool,
    args: argparse.Namespace,
    blockers: list[dict[str, Any]],
) -> dict[str, Any] | None:
    try:
        raw = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": f"Cannot read/parse --live-profile: {exc}"})
        return None
    if not isinstance(raw, dict):
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "--live-profile must be a JSON object."})
        return None

    script_raw = raw.get("script_path")
    script_norm = normalize_repo_relpath(script_raw) if isinstance(script_raw, str) else None
    if not script_norm:
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Profile missing valid repo-relative `script_path`."})
        return None

    blob_sha = raw.get("script_blob_sha")
    if release_close:
        if not isinstance(blob_sha, str) or not HEX40_RE.fullmatch(blob_sha):
            blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "--release-close requires 40-char lowercase `script_blob_sha` in profile."})
            return None
    elif blob_sha is not None and (not isinstance(blob_sha, str) or not HEX40_RE.fullmatch(blob_sha)):
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Invalid `script_blob_sha` in profile."})
        return None

    expected_target = raw.get("expected_target")
    if not isinstance(expected_target, str) or not LIVE_ID_RE.fullmatch(expected_target):
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Profile missing valid `expected_target`."})
        return None

    req_checks = raw.get("required_checks")
    if (
        not isinstance(req_checks, list)
        or not req_checks
        or not all(isinstance(c, str) and LIVE_ID_RE.fullmatch(c) for c in req_checks)
    ):
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Profile requires non-empty `required_checks` list of valid check IDs."})
        return None

    allowed_args = raw.get("allowed_args", [])
    is_argv_lists = False
    if isinstance(allowed_args, list) and all(isinstance(x, str) for x in allowed_args):
        is_argv_lists = False
    elif isinstance(allowed_args, list) and all(
        isinstance(x, list) and all(isinstance(a, str) for a in x) for x in allowed_args
    ):
        is_argv_lists = True
    else:
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Profile `allowed_args` must be list of strings (or list of argv lists)."})
        return None

    allowed_env = raw.get("allowed_env_vars", [])
    if not isinstance(allowed_env, list) or not all(isinstance(v, str) for v in allowed_env):
        blockers.append({"code": "INVALID_LIVE_PROFILE", "detail": "Profile `allowed_env_vars` must be list of env var names."})
        return None
    if any(is_injection_env(v) or v == "DEVFLOW_EXPECTED_HEAD" for v in allowed_env):
        blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "Profile `allowed_env_vars` includes disallowed injection/expected-head variable."})
        return None

    # Validate CLI args against profile (UNCONDITIONAL exact argv sequence + fail-closed env allowlist)
    if args.live_script:
        cli_norm = normalize_repo_relpath(args.live_script)
        if cli_norm != script_norm:
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --live-script contradicts profile `script_path`."})
            return None
    if args.expect_live_target and args.expect_live_target != expected_target:
        blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --expect-live-target contradicts profile `expected_target`."})
        return None
    if args.expect_live_check:
        if set(args.expect_live_check) != set(req_checks):
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --expect-live-check contradicts profile `required_checks`."})
            return None
    cli_args = list(args.live_arg or [])
    if is_argv_lists:
        if cli_args not in allowed_args:
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --live-arg sequence not in profile `allowed_args`."})
            return None
    else:
        if cli_args != allowed_args:
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --live-arg sequence does not match profile `allowed_args`."})
            return None
    cli_env = list(args.live_env_pass or [])
    if cli_env:
        if any(is_injection_env(v) or v == "DEVFLOW_EXPECTED_HEAD" for v in cli_env):
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --live-env-pass includes disallowed variable."})
            return None
        if any(v not in allowed_env for v in cli_env):
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "CLI --live-env-pass includes variable not in profile `allowed_env_vars`."})
            return None

    return {
        "script_path": script_norm,
        "script_blob_sha": blob_sha,
        "expected_target": expected_target,
        "required_checks": sorted(set(req_checks)),
        "allowed_env_vars": allowed_env,
    }


def _execute_live_script(
    repo: Path,
    head_sha: str,
    script_rel: str,
    expected_blob_sha: str | None,
    live_args: list[str],
    expected_checks: list[str],
    expected_target: str | None,
    env_allowlist: list[str],
    live_required: bool,
    live_profile_bound: bool,
    ro_snapshot_arg: str | None,
    require_ro_snapshot: bool,
    live_timeout: int,
    blockers: list[dict[str, Any]],
) -> dict[str, Any]:
    """A1.2: Snapshot-executed verifier-bound live script & zero-uncontrolled-string receipt."""
    receipt: dict[str, Any] = {
        "script_path": script_rel,
        "script_git_blob_sha": None,
        "live_profile_bound": live_profile_bound,
        "live_arg_count": len(live_args),
        "bound_head_sha": head_sha,
        "exit_code": None,
        "checks_executed": 0,
        "expected_check_ids": sorted(set(expected_checks)),
        "passed_check_ids": [],
        "live_revision": None,
        "target_profile": None,
    }
    if live_args:
        receipt["live_args_sha256"] = hashlib.sha256("\0".join(live_args).encode("utf-8")).hexdigest()

    # 1) Verify script is tracked 100755 blob in immutable <head_sha>
    rc, mode, obj_type, blob_sha, matched = git_ls_tree_entry(repo, head_sha, script_rel)
    if rc != 0 or matched != script_rel or obj_type != "blob" or not blob_sha:
        blockers.append({"code": "LIVE_SCRIPT_NOT_TRACKED_EXECUTABLE_BLOB", "script_path": script_rel})
        return receipt
    if mode == "100644":
        blockers.append(
            {
                "code": "LIVE_SCRIPT_NOT_EXECUTABLE",
                "script_path": script_rel,
                "hint": f"git update-index --chmod=+x {script_rel} && git commit",
            }
        )
        return receipt
    if mode != "100755":
        blockers.append({"code": "LIVE_SCRIPT_NOT_TRACKED_EXECUTABLE_BLOB", "script_path": script_rel, "mode": mode})
        return receipt

    receipt["script_git_blob_sha"] = blob_sha
    if expected_blob_sha and blob_sha != expected_blob_sha:
        blockers.append(
            {
                "code": "LIVE_SCRIPT_BLOB_MISMATCH",
                "expected": expected_blob_sha,
                "actual": blob_sha,
            }
        )
        return receipt

    # 2) Build full immutable manifest from git ls-tree -r -z <head_sha>
    m_rc, manifest = git_ls_tree_manifest(repo, head_sha)
    if m_rc != 0 or script_rel not in manifest:
        blockers.append({"code": "SNAPSHOT_MANIFEST_MISMATCH", "detail": "Unable to build git ls-tree manifest."})
        return receipt

    # 3) Prepare snapshot (hardened RO mount / non-owner OR local 0700 temp archive)
    temp_dir: Path | None = None
    try:
        if ro_snapshot_arg:
            snapshot = Path(ro_snapshot_arg).resolve()
            if not _verify_ro_snapshot_isolation(snapshot):
                blockers.append(
                    {
                        "code": "SNAPSHOT_WRITABLE_BY_PROBE",
                        "detail": "--live-ro-snapshot must reside on a read-only mount or be owned by a separate non-writable UID.",
                    }
                )
                return receipt
        else:
            if require_ro_snapshot:
                blockers.append(
                    {
                        "code": "SNAPSHOT_WRITABLE_BY_PROBE",
                        "detail": "--require-ro-snapshot requires --live-ro-snapshot on a read-only mount or non-owner UID.",
                    }
                )
                return receipt
            temp_dir = Path(tempfile.mkdtemp(prefix="devflow-live-"))
            os.chmod(temp_dir, 0o700)
            snapshot = temp_dir
            mat_code, mat_detail = _materialize_snapshot_from_git(repo, manifest, snapshot)
            if mat_code:
                blockers.append({"code": mat_code, "detail": mat_detail or "Snapshot materialization failed."})
                return receipt

        # 4) Pre-exec full-tree manifest & blob SHA-1 check
        pre_err = _check_snapshot_manifest(snapshot, manifest, "SNAPSHOT_MANIFEST_MISMATCH")
        if pre_err:
            blockers.append(pre_err)
            return receipt
        if git_blob_sha1(snapshot / script_rel) != blob_sha:
            blockers.append({"code": "SNAPSHOT_MANIFEST_MISMATCH", "detail": "Extracted live script blob SHA mismatch."})
            return receipt

        # 5) Launch probe with clean minimal env & process-group timeout (35s SIGTERM grace)
        live_env = _build_live_env(env_allowlist)
        timed_out = False
        try:
            proc = subprocess.Popen(
                [str(snapshot / script_rel), *live_args],
                cwd=str(snapshot),
                shell=False,
                env=live_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
        except OSError as exc:
            blockers.append({"code": "LIVE_SCRIPT_LAUNCH_FAILED", "detail": str(exc)})
            return receipt

        try:
            stdout_text, stderr_text = proc.communicate(timeout=live_timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            deadline = time.monotonic() + LIVE_SIGTERM_GRACE_SECONDS
            stdout_text, stderr_text = "", ""
            try:
                stdout_text, stderr_text = proc.communicate(timeout=max(0.05, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    stdout_text, stderr_text = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    for pipe in (proc.stdout, proc.stderr):
                        if pipe is not None:
                            try:
                                pipe.close()
                            except OSError:
                                pass
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        pass
            else:
                # Even if leader exited early, poll process-group lifetime until empty or deadline
                while time.monotonic() < deadline:
                    try:
                        os.killpg(proc.pid, 0)
                    except (ProcessLookupError, PermissionError):
                        break
                    time.sleep(0.05)
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass

        exit_code = proc.returncode if proc.returncode is not None else -1
        receipt["exit_code"] = exit_code
        if timed_out:
            blockers.append({"code": "LIVE_SCRIPT_TIMEOUT", "timeout_seconds": live_timeout})

        # 6) Post-exec full-tree snapshot integrity
        post_err = _check_snapshot_manifest(snapshot, manifest, "SNAPSHOT_MUTATED_DURING_RUN")
        if post_err:
            blockers.append(post_err)
    finally:
        if temp_dir is not None:
            _safe_rmtree(temp_dir)

    # 7) Full 11-pattern secret scan on stdout + stderr (pattern type only, zero sample bytes)
    live_secret_types = scan_runtime_secrets(f"{stdout_text}\n{stderr_text}")
    if live_secret_types:
        blockers.append({"code": "SECRET_IN_LIVE_OUTPUT", "types": live_secret_types})

    # 8) Unconditional exit_code != 0 veto
    if exit_code != 0 and not timed_out:
        blockers.append({"code": "LIVE_SCRIPT_FAILED", "exit_code": exit_code})

    # 9) Parse stdout ONLY for strictly anchored DEVFLOW_LIVE_* protocol lines
    passed_checks: list[str] = []
    passed_seen: set[str] = set()
    checks_decl: list[int] = []
    revisions: list[str] = []
    targets: list[str] = []
    protocol_conflict = False
    rev_bad = False
    target_bad = False

    for raw_line in stdout_text.splitlines():
        if raw_line.startswith("DEVFLOW_LIVE_CHECK_PASS="):
            val = raw_line.split("=", 1)[1]
            if not LIVE_ID_RE.fullmatch(val):
                protocol_conflict = True
            elif val in passed_seen:
                protocol_conflict = True
            else:
                passed_seen.add(val)
                passed_checks.append(val)
        elif raw_line.startswith("DEVFLOW_LIVE_CHECKS="):
            val = raw_line.split("=", 1)[1]
            if not re.fullmatch(r"\d+", val):
                protocol_conflict = True
            else:
                checks_decl.append(int(val))
        elif raw_line.startswith("DEVFLOW_LIVE_REVISION="):
            val = raw_line.split("=", 1)[1]
            if not HEX40_RE.fullmatch(val):
                rev_bad = True
            else:
                revisions.append(val)
        elif raw_line.startswith("DEVFLOW_LIVE_TARGET="):
            val = raw_line.split("=", 1)[1]
            if not LIVE_ID_RE.fullmatch(val):
                target_bad = True
            else:
                targets.append(val)

    if protocol_conflict or len(checks_decl) > 1 or len(revisions) > 1 or len(targets) > 1:
        blockers.append({"code": "LIVE_PROTOCOL_CONFLICT"})

    if not checks_decl or checks_decl[0] <= 0 or len(passed_checks) == 0:
        blockers.append({"code": "LIVE_CHECKS_UNVERIFIED"})
    else:
        receipt["checks_executed"] = checks_decl[0]
        if checks_decl[0] != len(passed_checks):
            blockers.append(
                {
                    "code": "LIVE_CHECK_COUNT_MISMATCH",
                    "declared": checks_decl[0],
                    "actual": len(passed_checks),
                }
            )

    live_rev = revisions[0] if len(revisions) == 1 else None
    if rev_bad:
        blockers.append({"code": "LIVE_REVISION_MISMATCH"})
    elif live_rev is None:
        if live_required:
            blockers.append({"code": "MISSING_LIVE_REVISION"})
    else:
        receipt["live_revision"] = live_rev
        if live_rev != head_sha:
            blockers.append({"code": "LIVE_REVISION_MISMATCH", "expected": head_sha, "actual": live_rev})

    live_target = targets[0] if len(targets) == 1 else None
    if target_bad:
        blockers.append({"code": "LIVE_TARGET_MISMATCH"})
    elif live_target is None:
        if live_required:
            blockers.append({"code": "MISSING_LIVE_TARGET"})

    # 10) Verifier reconciliation: exact set equality & exact target equality
    expected_set = set(expected_checks)
    if live_required and not expected_set:
        blockers.append({"code": "MISSING_VERIFIER_LIVE_EXPECTATIONS"})
    if live_required and not expected_target:
        blockers.append({"code": "MISSING_VERIFIER_LIVE_TARGET"})

    if expected_set:
        missing_checks = sorted(expected_set - passed_seen)
        extra_checks = sorted(passed_seen - expected_set)
        if missing_checks:
            blockers.append({"code": "MISSING_REQUIRED_LIVE_CHECK", "missing": missing_checks})
        if extra_checks:
            blockers.append({"code": "UNAPPROVED_LIVE_CHECK_ID", "count": len(extra_checks)})
        # Only verifier-approved IDs can ever enter receipt
        receipt["passed_check_ids"] = [c for c in passed_checks if c in expected_set]
    else:
        receipt["passed_check_ids"] = []

    if expected_target:
        if live_target != expected_target:
            if not target_bad:
                blockers.append({"code": "LIVE_TARGET_MISMATCH"})
        else:
            receipt["target_profile"] = expected_target

    return receipt


def _matches_expected_commit(repo_path: Path, raw_expected: str, actual_head: str, exact_40_only: bool) -> bool:
    if exact_40_only:
        return bool(HEX40_RE.fullmatch(raw_expected) and raw_expected == actual_head)
    val = raw_expected.strip()
    if HEX40_RE.fullmatch(val):
        return val == actual_head
    if re.fullmatch(r"[0-9a-fA-F]{7,39}", val):
        return actual_head.startswith(val.lower())
    if re.fullmatch(r"[0-9a-fA-F]{1,6}", val):
        return False
    resolved = git_rev_parse(repo_path, val)
    return resolved is not None and resolved == actual_head


def _sanitize_hunk_header(hunk: str) -> str:
    m = re.match(r"^(@@\s+[^@]+@@)", hunk)
    return m.group(1) if m else "@@"


def mode_close(args: argparse.Namespace) -> dict[str, Any]:
    """Hard release closeout gate (v3.2)."""
    repo = Path(args.repo).resolve()
    ledger_repo = Path(args.ledger_repo).resolve() if args.ledger_repo else repo
    is_dual_repo = ledger_repo != repo
    release_close = bool(getattr(args, "release_close", False))
    compat_legacy = bool(getattr(args, "compat_legacy", False))
    blockers: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    # 1) Single-resolution immutable HEAD SHAs
    head_sha = git_rev_parse(repo, "HEAD")
    if not head_sha:
        blockers.append({"code": "NO_HEAD_COMMIT", "detail": "Unable to resolve git HEAD"})

    ledger_head = git_rev_parse(ledger_repo, "HEAD") if is_dual_repo else head_sha
    if is_dual_repo and not ledger_head:
        blockers.append({"code": "NO_HEAD_COMMIT", "detail": "Unable to resolve ledger git HEAD"})

    # 2) Preconditions (ALL evaluated BEFORE launching --run-cmd or --live-script)
    rep_rc, rep_refs = git_replace_refs(repo)
    if rep_rc != 0 or rep_refs:
        blockers.append(
            {
                "code": "GIT_REPLACE_REFS_FORBIDDEN",
                "repo": str(repo),
                "refs": rep_refs[:10],
                "detail": "Active refs/replace/* refs are forbidden during closeout verification.",
            }
        )
    if is_dual_repo:
        lrep_rc, lrep_refs = git_replace_refs(ledger_repo)
        if lrep_rc != 0 or lrep_refs:
            blockers.append(
                {
                    "code": "GIT_REPLACE_REFS_FORBIDDEN",
                    "repo": str(ledger_repo),
                    "refs": lrep_refs[:10],
                    "detail": "Active refs/replace/* refs in ledger repo are forbidden during closeout verification.",
                }
            )

    impl_rc, impl_dirty_entries = git_status_porcelain_z(repo)
    if impl_rc != 0:
        blockers.append({"code": "DIRTY_WORKTREE", "detail": f"git status failed (rc={impl_rc})"})
    elif impl_dirty_entries:
        sample = [f"{xy} {p}" for xy, p, _ in impl_dirty_entries[:10]]
        blockers.append(
            {
                "code": "DIRTY_WORKTREE",
                "detail": f"Implementation repo has {len(impl_dirty_entries)} uncommitted/untracked entries; closeout requires clean immutable commit.",
                "sample": sample,
            }
        )

    if release_close and not args.expected_head:
        blockers.append({"code": "MISSING_EXPECTED_HEAD", "detail": "--release-close requires exact 40-char --expected-head."})
    if args.expected_head and head_sha:
        if not _matches_expected_commit(repo, args.expected_head, head_sha, exact_40_only=release_close):
            blockers.append(
                {
                    "code": "STALE_OR_MISMATCHED_SHA",
                    "expected": args.expected_head,
                    "actual_head": head_sha,
                }
            )

    base_sha = None
    if args.base is not None:
        base_sha = git_rev_parse(repo, f"{args.base}^{{commit}}") if args.base else None
        if not base_sha:
            blockers.append({"code": "INVALID_BASE_REF", "base": args.base})
    elif release_close:
        blockers.append({"code": "MISSING_RELEASE_BASE", "detail": "--release-close requires --base."})

    if is_dual_repo:
        if release_close and not args.expected_ledger_head:
            blockers.append(
                {
                    "code": "MISSING_OR_MISMATCHED_LEDGER_HEAD",
                    "detail": "--release-close in dual-repo mode requires exact 40-char --expected-ledger-head.",
                }
            )
        elif args.expected_ledger_head and ledger_head:
            if not _matches_expected_commit(ledger_repo, args.expected_ledger_head, ledger_head, exact_40_only=release_close):
                blockers.append(
                    {
                        "code": "MISSING_OR_MISMATCHED_LEDGER_HEAD" if release_close else "STALE_OR_MISMATCHED_LEDGER_SHA",
                        "expected": args.expected_ledger_head,
                        "actual_head": ledger_head,
                    }
                )

    # Resolve relative --sprint against sprint_owner_repo before CWD fallback & pin-verify full symlink chain
    sprint_path: Path | None = None
    pinned_sprint_rels: list[str] = []
    pinned_sprint_resolved_rel: str | None = None
    pinned_sprint_sha256: str | None = None
    sprint_owner_repo = ledger_repo if is_dual_repo else repo
    sprint_owner_head = ledger_head if is_dual_repo else head_sha
    if args.sprint:
        raw_sprint = Path(args.sprint)
        if not raw_sprint.is_absolute():
            cand_sprint = sprint_owner_repo / raw_sprint
            if os.path.lexists(str(cand_sprint)):
                sprint_path = cand_sprint
            else:
                sprint_path = Path(os.getcwd()) / raw_sprint
        else:
            sprint_path = raw_sprint
        if sprint_owner_head:
            s_err, verified_rels = _verify_pinned_file_paths(sprint_owner_repo, sprint_owner_head, sprint_path)
            if s_err is not None or not verified_rels:
                blockers.append(
                    {
                        "code": "UNPINNED_OR_MODIFIED_SPRINT_DOC",
                        "detail": f"--sprint must reside inside {sprint_owner_repo} and match its tracked blob in HEAD.",
                    }
                )
            else:
                pinned_sprint_rels = verified_rels
                pinned_sprint_resolved_rel = verified_rels[-1]
                try:
                    pinned_sprint_sha256 = hashlib.sha256(
                        (sprint_owner_repo / pinned_sprint_resolved_rel).read_bytes()
                    ).hexdigest()
                except OSError:
                    blockers.append(
                        {
                            "code": "UNPINNED_OR_MODIFIED_SPRINT_DOC",
                            "detail": "Unable to hash verified --sprint document.",
                        }
                    )
    elif release_close:
        blockers.append(
            {
                "code": "UNPINNED_OR_MODIFIED_SPRINT_DOC",
                "detail": "--release-close requires a pinned --sprint document.",
            }
        )

    # A1.3 Active governance scope & loaded-input pinning (BOTH ledger_repo AND impl_repo in dual-repo mode)
    gov_info = check_active_governance(
        gov_repo=ledger_repo if is_dual_repo else repo,
        gov_head_sha=ledger_head if is_dual_repo else head_sha,
        sprint_path=sprint_path,
        is_separate_ledger=is_dual_repo,
        blockers=blockers,
        warnings=warnings,
        pinned_sprint_rels=pinned_sprint_rels,
    )
    if not pinned_sprint_rels:
        pinned_sprint_rels = list(gov_info.get("sprint_rels_in_gov") or [])
    if is_dual_repo:
        check_active_governance(
            gov_repo=repo,
            gov_head_sha=head_sha,
            sprint_path=None,
            is_separate_ledger=False,
            blockers=blockers,
            warnings=warnings,
        )
    ledger_info: dict[str, Any] | None = (
        {"repo": gov_info["repo"], "head_sha": gov_info["head_sha"], "dirty_files": gov_info["dirty_files"]}
        if is_dual_repo
        else None
    )

    # Validate --live-profile & CLI live options
    profile: dict[str, Any] | None = None
    if args.live_profile:
        profile = _parse_live_profile(Path(args.live_profile), release_close, args, blockers)

    live_timeout = getattr(args, "live_timeout", 180)
    if not isinstance(live_timeout, int) or live_timeout <= 0:
        blockers.append({"code": "INVALID_LIVE_TIMEOUT", "detail": "--live-timeout must be a positive integer."})

    # Pre-execution secret scan on --run-cmd & --live-arg
    if args.run_cmd:
        rc_sec = scan_runtime_secrets(args.run_cmd)
        if rc_sec:
            blockers.append({"code": "SECRET_IN_RUN_CMD", "types": rc_sec})

    live_args = list(args.live_arg or [])
    if live_args:
        la_sec = scan_runtime_secrets("\n".join(live_args))
        if la_sec:
            blockers.append({"code": "SECRET_IN_LIVE_ARGS", "types": la_sec})

    # Validate standalone --live-script relpath & --live-env-pass injection hygiene
    effective_live_script: str | None = profile["script_path"] if profile else None
    if not profile and args.live_script:
        norm_s = normalize_repo_relpath(args.live_script)
        if not norm_s:
            blockers.append({"code": "LIVE_SCRIPT_NOT_TRACKED_EXECUTABLE_BLOB", "detail": "Invalid --live-script path."})
        else:
            effective_live_script = norm_s
    if not profile and args.live_env_pass:
        if any(is_injection_env(v) or v == "DEVFLOW_EXPECTED_HEAD" for v in args.live_env_pass):
            blockers.append({"code": "LIVE_PROFILE_CONFLICT", "detail": "Disallowed variable in --live-env-pass."})

    # 3) Diff range inspection using immutable <base_sha>..<head_sha> (sanitized metadata ONLY — zero raw lines/samples)
    diff_files: list[str] = []
    if base_sha and head_sha:
        nf_rc, diff_files = git_diff_name_only(repo, base_sha, head_sha)
        if nf_rc != 0:
            blockers.append({"code": "GIT_DIFF_FAILED", "detail": "git diff --name-only failed"})
        d_rc, d_out, d_err = run_cmd(_git_cmd("diff", f"{base_sha}..{head_sha}"), repo)
        if d_rc != 0:
            blockers.append({"code": "GIT_DIFF_FAILED", "detail": d_err.strip()})
        else:
            d_stats = analyze_diff_text(d_out)
            if not diff_files:
                diff_files = d_stats["touched_files"]
            if d_stats["skip_hits"]:
                warnings.append(
                    {
                        "code": "NEW_UNEXEMPTED_SKIP",
                        "count": len(d_stats["skip_hits"]),
                        "items": [{"file": h["file"], "hunk": _sanitize_hunk_header(h["hunk"])} for h in d_stats["skip_hits"][:15]],
                    }
                )
            if d_stats["suspect_test_weakening"]:
                warnings.append(
                    {
                        "code": "SUSPECT_TEST_WEAKENING",
                        "count": len(d_stats["suspect_test_weakening"]),
                        "items": [
                            {
                                "file": h["file"],
                                "hunk": _sanitize_hunk_header(h["hunk"]),
                                "removed_assertions": len(h["removed_assertions"]),
                                "added_assertions": 0,
                            }
                            for h in d_stats["suspect_test_weakening"][:10]
                        ],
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
                        "items": [
                            {
                                "file": h["file"],
                                "type": h["type"],
                                "high_confidence": h["high_confidence"],
                            }
                            for h in d_stats["secret_hits"][:10]
                        ],
                    }
                )
    elif args.base is None and head_sha:
        warnings.append(
            {
                "code": "DIFF_UNASSESSED",
                "detail": "No --base ref supplied; diff weakening/skip/secret signals were not assessed (pass --base for formal sign-off).",
            }
        )

    # 4) Design propagation & live-verification trigger predicate (T1-T6) BEFORE child execution
    # Read strictly from the verified pinned regular file (single source of truth; never an unpinned raw path)
    design_res: dict[str, Any] | None = None
    verified_sprint_file: Path | None = (
        (sprint_owner_repo / pinned_sprint_resolved_rel)
        if pinned_sprint_resolved_rel
        else None
    )
    if verified_sprint_file is not None:
        design_args = argparse.Namespace(**vars(args))
        design_args.sprint = str(verified_sprint_file)
        design_res = mode_design(design_args)
        for b in design_res["blockers"]:
            blockers.append(b)
        for w in design_res["warnings"]:
            warnings.append(w)

    sprint_type = design_res.get("sprint_type") if design_res else None
    declared_sprint_types = design_res.get("sprint_types_declared", []) if design_res else []
    sprint_type_conflict = bool(design_res.get("sprint_type_conflict", False)) if design_res else False
    if release_close and sprint_type_conflict:
        blockers.append(
            {
                "code": "AMBIGUOUS_SPRINT_TYPE_CONFLICT",
                "declared": declared_sprint_types,
                "detail": "Conflicting concrete Sprint type declarations are forbidden under --release-close.",
            }
        )
    packs_meta = design_res.get("packs", []) if design_res else []
    has_deploy_pack_type = any(p.get("pack_type") in ("deploy_gate", "production_change") for p in packs_meta)
    has_t3_non_research = any(p.get("tier") == "T3" and p.get("pack_type") != "research_only" for p in packs_meta)
    deploy_touched = deploy_manifest_touched(diff_files)

    live_reasons: list[str] = []
    if args.require_live or args.live_profile:
        live_reasons.append("T1_EXPLICIT_REQUIRE_OR_PROFILE")
    if sprint_type == "production" or "production" in declared_sprint_types:
        live_reasons.append("T2_SPRINT_TYPE_PRODUCTION")
    if has_deploy_pack_type:
        live_reasons.append("T3_DEPLOY_OR_PROD_PACK_TYPE")
    # Never let --compat-legacy suppress T4 when concrete Tier: T3 metadata exists
    if bool(args.sprint) and has_t3_non_research and deploy_touched:
        live_reasons.append("T4_T3_DEPLOY_MANIFEST_DIFF")
    if (not compat_legacy) and (not args.sprint) and deploy_touched:
        live_reasons.append("T5_UNSCOPED_DEPLOY_MANIFEST_DIFF")

    live_required = len(live_reasons) > 0
    has_live_invocation = bool(effective_live_script or args.live_profile or args.live_script)

    if bool(args.sprint) and has_t3_non_research and (not args.base) and (not has_live_invocation):
        blockers.append(
            {
                "code": "MISSING_BASE_FOR_T3_CLOSE",
                "detail": "T3 non-research sprint close without --base cannot assess deploy manifest changes.",
            }
        )

    if live_required and not has_live_invocation:
        blockers.append(
            {
                "code": "MISSING_LIVE_VERIFICATION",
                "reasons": live_reasons,
                "deploy_manifests": deploy_touched[:15],
                "detail": "Deploy/production sprint requires verifier-bound --live-script / --live-profile execution on clean HEAD.",
            }
        )
    if release_close and live_required and not args.live_profile:
        blockers.append(
            {
                "code": "MISSING_VERIFIER_LIVE_PROFILE",
                "reasons": live_reasons,
                "detail": "--release-close requires verifier-owned --live-profile when live verification is required.",
            }
        )

    # Pre-verify tracked executable live script & profile blob SHA BEFORE launching ANY child command
    if effective_live_script and head_sha:
        ls_rc, ls_mode, ls_type, ls_blob, ls_matched = git_ls_tree_entry(repo, head_sha, effective_live_script)
        if ls_rc != 0 or ls_matched != effective_live_script or ls_type != "blob" or not ls_blob:
            blockers.append({"code": "LIVE_SCRIPT_NOT_TRACKED_EXECUTABLE_BLOB", "script_path": effective_live_script})
        elif ls_mode == "100644":
            blockers.append(
                {
                    "code": "LIVE_SCRIPT_NOT_EXECUTABLE",
                    "script_path": effective_live_script,
                    "hint": f"git update-index --chmod=+x {effective_live_script} && git commit",
                }
            )
        elif ls_mode != "100755":
            blockers.append(
                {
                    "code": "LIVE_SCRIPT_NOT_TRACKED_EXECUTABLE_BLOB",
                    "script_path": effective_live_script,
                    "mode": ls_mode,
                }
            )
        elif profile and profile["script_blob_sha"] and ls_blob != profile["script_blob_sha"]:
            blockers.append(
                {
                    "code": "LIVE_SCRIPT_BLOB_MISMATCH",
                    "expected": profile["script_blob_sha"],
                    "actual": ls_blob,
                }
            )

    if not args.run_cmd:
        blockers.append(
            {
                "code": "MISSING_INDEPENDENT_RERUN",
                "detail": "Closeout requires --run-cmd '<native_test_cmd>' executed against clean HEAD.",
            }
        )

    # Freeze preconditions_failed AFTER ALL release/design/trigger/profile/blob/rerun-presence checks
    preconditions_failed = len(blockers) > 0

    def _recheck_post_exec_integrity() -> None:
        if not head_sha:
            return
        existing_codes = {b["code"] for b in blockers}
        if git_rev_parse(repo, "HEAD") != head_sha and "POST_RUN_HEAD_CHANGED" not in existing_codes:
            blockers.append({"code": "POST_RUN_HEAD_CHANGED"})
            existing_codes.add("POST_RUN_HEAD_CHANGED")
        post_rc, post_dirty = git_status_porcelain_z(repo)
        if (post_rc != 0 or post_dirty) and "POST_RUN_WORKTREE_DIRTY" not in existing_codes:
            blockers.append({"code": "POST_RUN_WORKTREE_DIRTY"})
            existing_codes.add("POST_RUN_WORKTREE_DIRTY")
        pr_rc, pr_refs = git_replace_refs(repo)
        if (pr_rc != 0 or pr_refs) and "GIT_REPLACE_REFS_FORBIDDEN" not in existing_codes:
            blockers.append({"code": "GIT_REPLACE_REFS_FORBIDDEN", "repo": str(repo), "refs": pr_refs[:10]})
            existing_codes.add("GIT_REPLACE_REFS_FORBIDDEN")

        post_gov_blockers: list[dict[str, Any]] = []
        post_gov_warnings: list[dict[str, Any]] = []
        check_active_governance(
            gov_repo=repo,
            gov_head_sha=head_sha,
            sprint_path=None if is_dual_repo else sprint_path,
            is_separate_ledger=False,
            blockers=post_gov_blockers,
            warnings=post_gov_warnings,
            pinned_sprint_rels=None if is_dual_repo else pinned_sprint_rels,
        )
        if is_dual_repo and ledger_head:
            if git_rev_parse(ledger_repo, "HEAD") != ledger_head and "POST_RUN_LEDGER_HEAD_CHANGED" not in existing_codes:
                blockers.append({"code": "POST_RUN_LEDGER_HEAD_CHANGED"})
                existing_codes.add("POST_RUN_LEDGER_HEAD_CHANGED")
            lpr_rc, lpr_refs = git_replace_refs(ledger_repo)
            if (lpr_rc != 0 or lpr_refs) and "GIT_REPLACE_REFS_FORBIDDEN" not in existing_codes:
                blockers.append({"code": "GIT_REPLACE_REFS_FORBIDDEN", "repo": str(ledger_repo), "refs": lpr_refs[:10]})
                existing_codes.add("GIT_REPLACE_REFS_FORBIDDEN")
            check_active_governance(
                gov_repo=ledger_repo,
                gov_head_sha=ledger_head,
                sprint_path=sprint_path,
                is_separate_ledger=True,
                blockers=post_gov_blockers,
                warnings=post_gov_warnings,
                pinned_sprint_rels=pinned_sprint_rels,
            )
        # Re-verify original raw sprint_path symlink chain, resolved target, and SHA-256 digest
        if sprint_path is not None and sprint_owner_head and pinned_sprint_rels and pinned_sprint_sha256:
            re_err, re_rels = _verify_pinned_file_paths(sprint_owner_repo, sprint_owner_head, sprint_path)
            sprint_tampered = (
                re_err is not None
                or re_rels != pinned_sprint_rels
                or (not re_rels)
                or re_rels[-1] != pinned_sprint_resolved_rel
            )
            if not sprint_tampered:
                try:
                    cur_sha = hashlib.sha256((sprint_owner_repo / re_rels[-1]).read_bytes()).hexdigest()
                    if cur_sha != pinned_sprint_sha256:
                        sprint_tampered = True
                except OSError:
                    sprint_tampered = True
            if sprint_tampered:
                post_gov_blockers.append(
                    {
                        "code": "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT",
                        "detail": "Sprint document path, symlink chain, or digest mutated during execution.",
                        "paths": pinned_sprint_rels,
                    }
                )
        for pb in post_gov_blockers:
            if pb["code"] not in existing_codes:
                blockers.append(pb)
                existing_codes.add(pb["code"])

    # 5) Independent test rerun (`--run-cmd`) with minimal toolchain env, cmd_sha256 only, zero tail
    rerun_evidence: dict[str, Any] | None = None
    rerun_passed = False
    if args.run_cmd:
        if preconditions_failed:
            blockers.append(
                {
                    "code": "RUN_SKIPPED_PRECONDITION_FAILED",
                    "detail": "Skipped --run-cmd because closeout preconditions failed.",
                }
            )
        else:
            cmd_sha256 = hashlib.sha256(args.run_cmd.encode("utf-8")).hexdigest()
            run_env = _build_run_cmd_env(list(args.run_env_pass or []))
            rc, out, err = run_cmd(args.run_cmd, repo, shell=True, env=run_env)
            combined = f"{out}\n{err}".strip()
            parsed = parse_test_output(combined)
            effective_executed = parsed["executed_count"]
            go_release_blocked = False
            if release_close:
                if parsed["go_cached"]:
                    blockers.append(
                        {
                            "code": "CACHED_GO_TEST_RUN",
                            "detail": "Formal --release-close forbids cached Go test runs; pass -count=1.",
                        }
                    )
                    go_release_blocked = True
                if parsed["go_nonverbose_fallback"]:
                    blockers.append(
                        {
                            "code": "NONVERBOSE_GO_TEST_RUN",
                            "detail": "Formal --release-close requires verbose Go test output (-v -count=1) with per-test pass/skip events.",
                        }
                    )
                    effective_executed = None
                    go_release_blocked = True
            effective_non_skipped = (
                None if effective_executed is None else parsed["non_skipped_executed"]
            )
            rerun_evidence = {
                "cmd_sha256": cmd_sha256,
                "bound_head_sha": head_sha,
                "exit_code": rc,
                "executed_count": effective_executed,
                "skipped_count": parsed["skipped_count"],
                "failed_count": parsed["failed_count"],
                "non_skipped_executed": effective_non_skipped,
            }
            test_secret_types = scan_runtime_secrets(combined)
            if test_secret_types:
                blockers.append({"code": "SECRET_IN_TEST_OUTPUT", "types": test_secret_types})
            if rc != 0:
                blockers.append({"code": "TEST_COMMAND_FAILED", "exit_code": rc, "cmd_sha256": cmd_sha256})
            if parsed["failed_count"] > 0:
                blockers.append(
                    {
                        "code": "FAILED_TESTS_IN_OUTPUT",
                        "failed_count": parsed["failed_count"],
                        "detail": "Test output reported failing test(s) even if command exit code was 0.",
                    }
                )
            if effective_executed is None:
                blockers.append(
                    {
                        "code": "EXECUTION_COUNT_UNVERIFIED",
                        "detail": "Test command produced no recognized execution count; use a standard runner summary or emit DEVFLOW_TESTS_EXECUTED=<N> (N > 0).",
                    }
                )
            elif effective_executed == 0:
                blockers.append(
                    {
                        "code": "ZERO_TESTS_EXECUTED",
                        "detail": "Test command exited 0 but executed 0 tests.",
                    }
                )
            elif effective_non_skipped == 0:
                blockers.append(
                    {
                        "code": "ZERO_NON_SKIPPED_TESTS_EXECUTED",
                        "detail": "All executed tests were skipped; at least 1 non-skipped test must execute.",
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
            rerun_passed = (
                rc == 0
                and parsed["failed_count"] == 0
                and not test_secret_types
                and not go_release_blocked
                and effective_executed is not None
                and effective_executed > 0
                and effective_non_skipped is not None
                and effective_non_skipped > 0
                and (parsed["skipped_count"] == 0 or bool(args.allow_skip))
            )
            # Recheck BOTH repos IMMEDIATELY after --run-cmd and BEFORE dispatching --live-script
            _recheck_post_exec_integrity()

    # 6) Direct snapshot-executed `--live-script` (ONLY after --run-cmd passed and zero blockers remain)
    live_evidence: dict[str, Any] | None = None
    if has_live_invocation:
        if preconditions_failed or len(blockers) > 0 or not rerun_passed or not head_sha or not effective_live_script:
            blockers.append(
                {
                    "code": "LIVE_SKIPPED_PRECONDITION_FAILED",
                    "detail": "Skipped --live-script because closeout preconditions or independent rerun failed.",
                }
            )
        else:
            expected_checks = profile["required_checks"] if profile else list(args.expect_live_check or [])
            expected_target = profile["expected_target"] if profile else args.expect_live_target
            if profile:
                env_allowlist = list(args.live_env_pass or profile["allowed_env_vars"])
            else:
                env_allowlist = list(args.live_env_pass or [])
            live_evidence = _execute_live_script(
                repo=repo,
                head_sha=head_sha,
                script_rel=effective_live_script,
                expected_blob_sha=profile["script_blob_sha"] if profile else None,
                live_args=live_args,
                expected_checks=expected_checks,
                expected_target=expected_target,
                env_allowlist=env_allowlist,
                live_required=live_required,
                live_profile_bound=profile is not None,
                ro_snapshot_arg=args.live_ro_snapshot,
                require_ro_snapshot=bool(args.require_ro_snapshot),
                live_timeout=live_timeout,
                blockers=blockers,
            )
            # Final post-live integrity recheck across BOTH repos
            _recheck_post_exec_integrity()

    # 8) Doc cursor hygiene checks (warnings only — never hard-block)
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

    ok = len(blockers) == 0
    formal_release_bound = bool(
        release_close
        and ok
        and args.sprint
        and base_sha
        and args.expected_head
        and ((not is_dual_repo) or args.expected_ledger_head)
    )
    return {
        "mode": "close",
        "repo": str(repo),
        "base_sha": base_sha,
        "head_sha": head_sha,
        "formal_release_bound": formal_release_bound,
        "live_required": live_required,
        "live_required_reasons": live_reasons,
        "ledger": ledger_info,
        "rerun": rerun_evidence,
        "live": live_evidence,
        "verdict_cap": "Complete" if (ok and formal_release_bound) else "Partial",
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
    parser.add_argument("--expected-ledger-head", default=None, help="Expected immutable SHA of --ledger-repo (close mode)")
    parser.add_argument("--release-close", action="store_true", help="Enforce formal Sprint release bindings for Complete (close mode)")
    parser.add_argument("--run-cmd", default=None, help="Native test command to execute mechanically (close mode)")
    parser.add_argument("--run-env-pass", action="append", default=[], help="Explicit non-injection env var name to pass into --run-cmd")
    parser.add_argument("--allow-skip", action="store_true", help="Explicitly exempt skipped tests in close mode")
    parser.add_argument("--compat-legacy", action="store_true", help="Allow pre-v3 sprint docs without strict per-Pack Tier/8-element fields")
    parser.add_argument("--live-profile", default=None, help="Verifier-owned live probe profile JSON path (close mode)")
    parser.add_argument("--live-script", default=None, help="Git-tracked executable live probe relative path (close mode)")
    parser.add_argument("--live-arg", action="append", default=[], help="Non-secret argument passed to --live-script (close mode)")
    parser.add_argument("--expect-live-check", action="append", default=[], help="Required live check ID (close mode)")
    parser.add_argument("--expect-live-target", default=None, help="Required live deployment target ID (close mode)")
    parser.add_argument("--live-env-pass", action="append", default=[], help="Explicit non-injection env var name to forward to --live-script")
    parser.add_argument("--live-ro-snapshot", default=None, help="Pre-mounted read-only or non-owner snapshot directory (close mode)")
    parser.add_argument("--require-ro-snapshot", action="store_true", help="Fail closed unless live snapshot is kernel-RO or non-owner unwritable")
    parser.add_argument("--live-timeout", type=int, default=180, help="Live script timeout in seconds (close mode)")
    parser.add_argument("--require-live", action="store_true", help="Require passing live verification (close mode)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    raw_argv = sys.argv[1:]
    norm_argv: list[str] = []
    i = 0
    while i < len(raw_argv):
        if raw_argv[i] == "--live-arg" and i + 1 < len(raw_argv):
            norm_argv.append(f"--live-arg={raw_argv[i + 1]}")
            i += 2
        else:
            norm_argv.append(raw_argv[i])
            i += 1
    args = parser.parse_args(norm_argv)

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
