#!/usr/bin/env python3
"""
Build dual-index FTS5 search database from project knowledge sources.

Sources indexed:
  - docs/qa/pitfalls_archive/*.md   (pitfalls)
  - docs/sprint/sprint*.md          (sprint)
  - docs/task/archive/*.md          (progress)
  - docs/spec/*.md                  (spec)

Output: data/knowledge.sqlite3

Usage:
    python3 -m scripts.qa.build_knowledge_db
    python3 -m scripts.qa.build_knowledge_db --db /custom/path.sqlite3
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

def _default_memory_dir(repo_root: Path) -> Path:
    slug = "-" + str(repo_root.resolve()).lstrip("/").replace("/", "-")
    return Path.home() / ".claude" / "projects" / slug / "memory"


SOURCES: dict[str, list[str]] = {
    "pitfalls": [
        "docs/task/pitfalls.md",
        "docs/qa/pitfalls.md",
        "pitfalls.md",
        "docs/task/pitfalls_archive/*.md",
        "docs/qa/pitfalls_archive/*.md",
    ],
    "sprint": ["docs/sprint/sprint*.md"],
    "progress": ["docs/task/progress.md", "docs/task/archive/*.md"],
    "spec": ["docs/spec/*.md"],
}

# Memory is outside repo root, handled separately
MEMORY_GLOB = "*.md"

EXCLUDE_NAMES = {"README.md"}
DEFAULT_DB = Path.cwd() / "data" / "knowledge.sqlite3"

HEADING_RE = re.compile(r"^#{1,6}\s+(.*\S)\s*$")
SEARCH_KEYWORDS_INLINE_RE = re.compile(r"^-\s*Search keywords:\s*(.*)$", re.IGNORECASE)
SPRINT_RE = re.compile(r"(?:^|\b)sprint(\d+)\b", re.IGNORECASE)
SPRINT_SHORT_RE = re.compile(r"(?:^|\b)s(\d{1,3})\b", re.IGNORECASE)
WORD_BREAK_RE = re.compile(r"[^0-9A-Za-z_]+")


@dataclass(frozen=True)
class DocRow:
    scope: str
    path: str
    path_tokens: str
    title: str
    headings: str
    keywords: str
    content: str
    sprint_no: str
    mtime: float


def _read_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _extract_title(content: str, filename: str) -> str:
    for line in content.splitlines()[:10]:
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return filename


def _extract_headings(content: str) -> str:
    headings: list[str] = []
    for line in content.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            headings.append(match.group(1).strip())
    return "\n".join(headings)


def _split_keyword_text(raw_text: str) -> list[str]:
    cleaned = raw_text.replace("`", " ").replace("[", " ").replace("]", " ")
    parts = re.split(r"[,，;；|/]", cleaned)
    keywords: list[str] = []
    for part in parts:
        candidate = " ".join(part.strip().split())
        if candidate:
            keywords.append(candidate)
    return keywords


def _extract_keywords(content: str) -> str:
    keywords: list[str] = []
    capture_block = False

    for line in content.splitlines():
        stripped = line.strip()
        inline_match = SEARCH_KEYWORDS_INLINE_RE.match(stripped)
        if inline_match:
            keywords.extend(_split_keyword_text(inline_match.group(1)))
            capture_block = False
            continue
        if stripped.lower() in {"## search keywords", "### search keywords"}:
            capture_block = True
            continue
        if not capture_block:
            continue
        if stripped.startswith("#"):
            capture_block = False
            continue
        if not stripped:
            continue
        keywords.extend(_split_keyword_text(stripped.lstrip("-* ")))

    deduped: list[str] = []
    seen: set[str] = set()
    for keyword in keywords:
        lowered = keyword.lower()
        if lowered in seen:
            continue
        deduped.append(keyword)
        seen.add(lowered)
    return "\n".join(deduped)


def _extract_sprint_no(path_text: str, title: str) -> str:
    search_text = f"{path_text} {title}"
    match = SPRINT_RE.search(search_text)
    if match:
        return match.group(1)
    match = SPRINT_SHORT_RE.search(search_text)
    if match:
        return match.group(1)
    return ""


def _extract_path_tokens(rel_path: str, scope: str, sprint_no: str) -> str:
    raw_path = rel_path.replace("/", " ").replace(".", " ")
    normalized_path = WORD_BREAK_RE.sub(" ", rel_path)
    parts = [raw_path, normalized_path, scope]
    if sprint_no:
        parts.append(f"sprint{sprint_no} s{sprint_no} sprint {sprint_no}")
    return " ".join(part for part in parts if part).strip()


def _iter_docs(repo_root: Path, ledger_repo: Path | None = None) -> tuple[list[DocRow], dict[str, int]]:
    rows: list[DocRow] = []
    scope_counts: dict[str, int] = {}
    seen_resolved: set[Path] = set()
    seen_rel_paths: set[str] = set()

    # Search ledger repo first (if provided), then implementation/project repo
    roots_to_scan = [ledger_repo.resolve(), repo_root.resolve()] if ledger_repo else [repo_root.resolve()]
    # Deduplicate scan roots while preserving order
    unique_roots: list[Path] = []
    for r in roots_to_scan:
        if r not in unique_roots:
            unique_roots.append(r)

    for scope, glob_patterns in SOURCES.items():
        count = 0
        for scan_root in unique_roots:
            for glob_pattern in glob_patterns:
                for fpath in sorted(scan_root.glob(glob_pattern)):
                    if not fpath.is_file() or fpath.name in EXCLUDE_NAMES:
                        continue
                    resolved = fpath.resolve()
                    if resolved in seen_resolved:
                        continue
                    content = _read_file(fpath)
                    if not content.strip():
                        continue
                    rel_path = fpath.relative_to(scan_root).as_posix()
                    if rel_path in seen_rel_paths:
                        rel_path = f"{scan_root.name}/{rel_path}"
                    seen_resolved.add(resolved)
                    seen_rel_paths.add(rel_path)
                    title = _extract_title(content, fpath.name)
                    headings = _extract_headings(content)
                    keywords = _extract_keywords(content)
                    sprint_no = _extract_sprint_no(rel_path, title)
                    path_tokens = _extract_path_tokens(rel_path, scope, sprint_no)
                    rows.append(
                        DocRow(
                            scope=scope,
                            path=rel_path,
                            path_tokens=path_tokens,
                            title=title,
                            headings=headings,
                            keywords=keywords,
                            content=content,
                            sprint_no=sprint_no,
                            mtime=fpath.stat().st_mtime,
                        )
                    )
                    count += 1
        scope_counts[scope] = count

    # Index CC auto-memory (outside repo root)
    memory_dir = _default_memory_dir(ledger_repo or repo_root)
    if memory_dir.exists():
        count = 0
        for fpath in sorted(memory_dir.glob(MEMORY_GLOB)):
            if fpath.name in EXCLUDE_NAMES or fpath.name == "MEMORY.md":
                continue
            resolved = fpath.resolve()
            if resolved in seen_resolved:
                continue
            content = _read_file(fpath)
            if not content.strip():
                continue
            seen_resolved.add(resolved)
            title = _extract_title(content, fpath.name)
            headings = _extract_headings(content)
            keywords = _extract_keywords(content)
            sprint_no = _extract_sprint_no(fpath.name, title)
            path_tokens = _extract_path_tokens(f"memory/{fpath.name}", "memory", sprint_no)
            rows.append(
                DocRow(
                    scope="memory",
                    path=f"memory/{fpath.name}",
                    path_tokens=path_tokens,
                    title=title,
                    headings=headings,
                    keywords=keywords,
                    content=content,
                    sprint_no=sprint_no,
                    mtime=fpath.stat().st_mtime,
                )
            )
            count += 1
        scope_counts["memory"] = count

    return rows, scope_counts


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE docs (
            id          INTEGER PRIMARY KEY,
            scope       TEXT NOT NULL,
            path        TEXT NOT NULL UNIQUE,
            path_tokens TEXT NOT NULL,
            title       TEXT NOT NULL,
            headings    TEXT NOT NULL,
            keywords    TEXT NOT NULL,
            content     TEXT NOT NULL,
            sprint_no   TEXT NOT NULL,
            mtime       REAL NOT NULL
        );

        CREATE INDEX docs_scope_idx ON docs(scope);

        CREATE VIRTUAL TABLE docs_fts_unicode USING fts5(
            path_tokens,
            title,
            headings,
            keywords,
            content,
            content='docs',
            content_rowid='id',
            tokenize="unicode61 remove_diacritics 2 tokenchars '_'"
        );

        CREATE VIRTUAL TABLE docs_fts_trigram USING fts5(
            path_tokens,
            title,
            headings,
            keywords,
            content,
            content='docs',
            content_rowid='id',
            tokenize='trigram'
        );
        """
    )


def build(db_path: Path | None = None, repo_root: Path | None = None, ledger_repo: Path | None = None) -> tuple[int, dict[str, int], int]:
    root = (repo_root or Path.cwd()).resolve()
    out_db = db_path or (root / "data" / "knowledge.sqlite3")
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()

    rows, scope_counts = _iter_docs(root, ledger_repo)

    conn = sqlite3.connect(str(out_db))
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")

    _create_schema(conn)

    conn.executemany(
        """
        INSERT INTO docs (
            scope, path, path_tokens, title, headings, keywords, content, sprint_no, mtime
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                row.scope,
                row.path,
                row.path_tokens,
                row.title,
                row.headings,
                row.keywords,
                row.content,
                row.sprint_no,
                row.mtime,
            )
            for row in rows
        ],
    )
    conn.commit()

    conn.execute("INSERT INTO docs_fts_unicode(docs_fts_unicode) VALUES ('rebuild')")
    conn.execute("INSERT INTO docs_fts_trigram(docs_fts_trigram) VALUES ('rebuild')")
    conn.commit()

    db_size = out_db.stat().st_size
    conn.close()
    return len(rows), scope_counts, db_size


def main() -> None:
    parser = argparse.ArgumentParser(description="Build knowledge FTS5 database")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Target repository root (default: cwd)")
    parser.add_argument("--ledger-repo", type=Path, default=None, help="Optional separate decision/ledger repo root")
    parser.add_argument("--db", type=Path, default=None, help="Output database path (default: <root>/data/knowledge.sqlite3)")
    args = parser.parse_args()

    out_db = args.db or (args.root.resolve() / "data" / "knowledge.sqlite3")
    t0 = time.monotonic()
    total, scope_counts, db_size = build(out_db, repo_root=args.root, ledger_repo=args.ledger_repo)
    elapsed = time.monotonic() - t0

    print(f"Indexed {total} documents in {elapsed:.2f}s")
    for scope, count in scope_counts.items():
        print(f"  {scope}: {count}")
    print(f"Database: {out_db} ({db_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
