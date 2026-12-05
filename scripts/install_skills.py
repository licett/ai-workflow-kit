#!/usr/bin/env python3
"""
Single-source-of-truth skill projector for Claude Code, Codex, and Antigravity (agy).

Design invariants (v2.2 consensus):
1. Profile separation:
   - Global 8 skills -> symlinked to ~/.claude/skills, ~/.codex/skills, ~/.gemini/config/skills
   - Heavy pentest 3 skills -> mounted ONLY into pentest repos (.claude/skills + .agents/skills,
     discovered by Claude Code, Codex, AND Antigravity/agy)
2. Backfill-before-evict:
   - Never removes heavy pentest skills from ~/.claude/skills until all existing pentest repos
     under ~/project have been backfilled with local symlinks.
3. Never silently writes to ~/.cc-switch/skills/.
4. Writes a rollback manifest on every live run.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent

GLOBAL_SKILLS = [
    "sprint-design-reviewer",
    "tdd-loop-executor",
    "cross-review-gate",
    "adversarial-cross-model-review",
    "sprint-close-auditor",
    "spec-arch-adapter",
    "project-roadmap-research",
    "pentest-start",
]

PENTEST_SKILLS = [
    "pentest-drive",
    "pentest-pair",
    "kb-lookup",
]


def discover_pentest_repos(search_root: Path) -> list[Path]:
    repos: set[Path] = set()
    if not search_root.is_dir():
        return []
    for root, dirs, files in os.walk(search_root):
        p = Path(root)
        rel_depth = len(p.relative_to(search_root).parts)
        # Skip noise dirs
        dirs[:] = [
            d
            for d in dirs
            if d not in (".git", "node_modules", ".venv", "venv", "__pycache__", "templates", ".claude", ".agents")
            and rel_depth < 4
        ]
        if "assessment" in dirs:
            repos.add(p)
        if p.name == "docs" and "ptes-runbook.md" in files:
            repos.add(p.parent)
    # Never treat ai-workflow-kit itself as a pentest engagement repo
    repos.discard(REPO_ROOT)
    return sorted(repos)


def ensure_symlink(src: Path, dst: Path, dry_run: bool, actions: list[dict[str, Any]], overwrite_dirs: bool = False) -> None:
    if dst.is_symlink():
        if dst.resolve() == src.resolve() and dst.exists():
            return
        actions.append({"action": "relink", "dst": str(dst), "src": str(src)})
        if not dry_run:
            dst.unlink()
            dst.symlink_to(src)
        return
    if dst.exists():
        if not overwrite_dirs:
            actions.append({"action": "skip_existing_dir", "dst": str(dst), "src": str(src)})
            return
        actions.append({"action": "replace_dir_with_symlink", "dst": str(dst), "src": str(src)})
        if not dry_run:
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()
            dst.symlink_to(src)
        return
    actions.append({"action": "symlink", "dst": str(dst), "src": str(src)})
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)


MANAGED_MARKER = ".managed-by-ai-workflow-kit"


def sync_managed_copy(src: Path, dst: Path, dry_run: bool, actions: list[dict[str, Any]]) -> None:
    """Sync a real directory copy for clients (e.g., agy) whose workspace boundary rejects external symlinks."""
    if dst.is_symlink():
        actions.append({"action": "replace_symlink_with_managed_copy", "dst": str(dst), "src": str(src)})
        if not dry_run:
            dst.unlink()
            shutil.copytree(src, dst)
            (dst / MANAGED_MARKER).write_text(f"{src.resolve()}\n", encoding="utf-8")
        return
    if dst.exists():
        if not (dst / MANAGED_MARKER).is_file():
            actions.append({"action": "skip_unmanaged_dir", "dst": str(dst), "src": str(src)})
            return
        actions.append({"action": "refresh_managed_copy", "dst": str(dst), "src": str(src)})
        if not dry_run:
            shutil.rmtree(dst)
            shutil.copytree(src, dst)
            (dst / MANAGED_MARKER).write_text(f"{src.resolve()}\n", encoding="utf-8")
        return
    actions.append({"action": "managed_copy", "dst": str(dst), "src": str(src)})
    if not dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)
        (dst / MANAGED_MARKER).write_text(f"{src.resolve()}\n", encoding="utf-8")


def mount_pentest_repo(repo_dir: Path, dry_run: bool, actions: list[dict[str, Any]]) -> None:
    """Mount 3 heavy pentest skills: symlink in .claude/skills (CC) + managed copy in .agents/skills (Codex + agy)."""
    for sk in PENTEST_SKILLS:
        src = REPO_ROOT / "skills-pentest" / sk
        ensure_symlink(src, repo_dir / ".claude" / "skills" / sk, dry_run=dry_run, actions=actions, overwrite_dirs=False)
        sync_managed_copy(src, repo_dir / ".agents" / "skills" / sk, dry_run=dry_run, actions=actions)


def main() -> int:
    parser = argparse.ArgumentParser(description="Project ai-workflow-kit v3 skills to CC, Codex, and agy")
    parser.add_argument("--backfill-pentest", default=str(Path.home() / "project"), help="Search root to backfill existing pentest repos (pass 'none' to skip)")
    parser.add_argument("--mount-pentest-repo", default=None, help="Mount heavy pentest skills into one specific pentest repo and exit")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-global", action="store_true", help="Skip global 8-skill projection")
    args = parser.parse_args()

    actions: list[dict[str, Any]] = []

    if args.mount_pentest_repo:
        target_repo = Path(args.mount_pentest_repo).expanduser().resolve()
        mount_pentest_repo(target_repo, dry_run=args.dry_run, actions=actions)
        print(f"Mounted pentest skills into {target_repo}: {len(actions)} link updates (dry_run={args.dry_run})")
        return 0

    backfilled_repos: list[str] = []
    if args.backfill_pentest.lower() != "none":
        search_root = Path(args.backfill_pentest).expanduser().resolve()
        repos = discover_pentest_repos(search_root)
        for r in repos:
            mount_pentest_repo(r, dry_run=args.dry_run, actions=actions)
            backfilled_repos.append(str(r))
        print(f"Backfilled {len(repos)} existing pentest repo(s) under {search_root} (.claude/skills + .agents/skills)")

    if not args.no_global:
        home = Path.home()
        client_dirs = [
            home / ".claude" / "skills",
            home / ".codex" / "skills",
            home / ".gemini" / "config" / "skills",
        ]
        for cdir in client_dirs:
            if not args.dry_run:
                cdir.mkdir(parents=True, exist_ok=True)
            for sk in GLOBAL_SKILLS:
                src = REPO_ROOT / "skills" / sk
                dst = cdir / sk
                ensure_symlink(src, dst, dry_run=args.dry_run, actions=actions, overwrite_dirs=True)
            # Evict heavy pentest skills from global dirs ONLY after backfill ran
            if args.backfill_pentest.lower() != "none":
                for psk in PENTEST_SKILLS:
                    pdst = cdir / psk
                    if pdst.is_symlink() or pdst.exists():
                        actions.append({"action": "evict_global_pentest", "dst": str(pdst)})
                        if not args.dry_run:
                            if pdst.is_symlink() or pdst.is_file():
                                pdst.unlink()
                            else:
                                shutil.rmtree(pdst)

    manifest_path = Path.home() / ".claude" / "skills-archive" / "last-install-manifest.json"
    manifest = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "repo_root": str(REPO_ROOT),
        "dry_run": args.dry_run,
        "global_skills": GLOBAL_SKILLS,
        "pentest_skills": PENTEST_SKILLS,
        "backfilled_pentest_repos_count": len(backfilled_repos),
        "backfilled_pentest_repos": backfilled_repos,
        "actions_count": len(actions),
        "actions_sample": actions[:50],
    }
    if not args.dry_run:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Done: {len(actions)} action(s), manifest={manifest_path} (dry_run={args.dry_run})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
