#!/usr/bin/env python3
"""
Spec Document Architecture bootstrap & doc-health auditor (v3.1).
Zero external dependencies (Python 3 stdlib only).

Key invariants:
- Single physical template tree inside `skills/spec-arch-adapter/templates/`.
- Resolves SKILL_DIR via `os.path.realpath(__file__)` (safe through client symlinks).
- Unified profile manifest shared by `--mode audit` and `--mode write`.
- 3-class file ownership: `create-only` (never overwritten), `kit-managed` (overwritten
  on `--update-managed` ONLY when kit ownership is verified), and `merged` (JSON/marker merge).
- `os.path.lexists()` + parent-directory root containment check (never writes through symlinks
  or outside `--root`).
- Single-pass `__TOKEN__` substitution (never `str.format`).
- Pure JSON stdout when `--print-json` is set; strictly read-only in `--mode audit`.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


SCRIPT_REALPATH = os.path.realpath(__file__)
SKILL_DIR = os.path.realpath(os.path.join(os.path.dirname(SCRIPT_REALPATH), ".."))
KIT_ROOT = os.path.realpath(os.path.join(SKILL_DIR, "..", ".."))
TEMPLATES_DIR = os.path.join(SKILL_DIR, "templates")

MANAGED_SKILL_MARKER = ".managed-by-ai-workflow-kit"
KIT_OWNERSHIP_MARKERS = (
    "# managed-by: ai-workflow-kit",
    "<!-- managed-by: ai-workflow-kit -->",
    '"managed_by": "ai-workflow-kit"',
)

KNOWN_LEGACY_DIGESTS: dict[str, set[str]] = {
    ".claude/hooks/h-gates-stop.sh": {
        "1d0413f64ed474472df250369806accf48a94d1aa587946fe40ae3dc77f00c27",
    },
    "assessment/_internal/_templates/blocked-evidence.md": {
        "12fcecbdd12f55a1c8e503aed9663ae133639205cd0a47b88cdf0454906940d4",
    },
    "assessment/_internal/_templates/skeptic-prompt.md": {
        "f6c3d28f1c2a9e1cbc09d42130c5d9a89cd46d24be97b61c7d194e6373450f02",
    },
    "assessment/_internal/_templates/boundary-master-prompt.md": {
        "68c0794934381cb2b8995ec5fdb1055f7f69dc39554dcab0dab0ac8df79d0fe1",
    },
}

PENTEST_SKILLS = ("pentest-drive", "pentest-pair", "kb-lookup")

LANGUAGE_FILES = {
    "Python": ["requirements.txt", "pyproject.toml", "setup.py"],
    "Node": ["package.json"],
    "Go": ["go.mod"],
    "Rust": ["Cargo.toml"],
    "Java": ["pom.xml", "build.gradle", "build.gradle.kts"],
    ".NET": ["*.csproj", "*.sln"],
    "Ruby": ["Gemfile"],
    "PHP": ["composer.json"],
    "Swift": ["Package.swift"],
}

ENTRYPOINT_CANDIDATES = [
    "src/main.py", "src/app.py", "main.py", "app.py",
    "src/index.js", "src/index.ts", "index.js", "index.ts",
    "src/main.go", "main.go", "cmd/main.go",
    "src/main.rs", "src/lib.rs",
    "src/Main.java", "src/main/java/Main.java",
    "src/Program.cs", "Program.cs",
]

DECLARED_TOKENS = {
    "__PROJECT_NAME__",
    "__PROJECT_SLUG__",
    "__DATE__",
    "__LANGUAGES__",
    "__ENTRYPOINTS__",
    "__MANIFESTS__",
    "__QUICK_START__",
    "__TEST_COMMANDS__",
    "__PITFALLS_PATH__",
    "__NAV_LINKS__",
    "__DOC_LINKS__",
    "__DOCS_INDEX_ITEMS__",
    "__PROGRESS_LINKS__",
    "__LEDGER_REPO__",
}

TOKEN_RE = re.compile(r"__[A-Z][A-Z0-9_]+__")
FENCE_RE = re.compile(r"```.*?```", re.S)
MD_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")
DEPRECATED_LEGACY_FILES = (
    "docs/rules/PROJECT_RULES.md",
    "docs/qa/tests_guideline.txt",
    "assessment/_internal/_templates/hardgates-canon.md",
)

GITIGNORE_BEGIN = "# BEGIN managed-by-spec-arch-adapter"
GITIGNORE_END = "# END managed-by-spec-arch-adapter"
DOCS_INDEX_BEGIN = "<!-- BEGIN managed-by-spec-arch-adapter -->"
DOCS_INDEX_END = "<!-- END managed-by-spec-arch-adapter -->"

PENTEST_PHASE6_CHAPTERS = (
    "assessment/00-overview.md",
    "assessment/01-scope.md",
    "assessment/02-methodology.md",
    "assessment/03-findings.md",
    "assessment/04-hardening-roadmap.md",
    "assessment/05-runbook.md",
    "assessment/06-appendix.md",
)


@dataclass(frozen=True)
class FileSpec:
    rel: str
    template_rel: str | None  # relative to TEMPLATES_DIR; None for generated/merged-only
    ownership: str  # "create-only" | "kit-managed" | "merged"
    executable: bool = False


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "project"


def render_tokens(template: str, tokens: dict[str, str]) -> str:
    """Single-pass replacement of declared __TOKEN__ placeholders only."""
    return TOKEN_RE.sub(lambda m: tokens[m.group(0)] if m.group(0) in tokens else m.group(0), template)


def is_within_root(root_real: str, target_path: str) -> bool:
    """Ensure every existing ancestor of target_path resolves within root_real."""
    cur = os.path.abspath(target_path)
    root_norm = os.path.normpath(root_real)
    # Walk up until we hit an existing path
    probe = cur
    while not os.path.lexists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    if os.path.islink(probe):
        # A symlink itself must resolve inside root_real (or not be written through)
        resolved = os.path.realpath(probe)
    else:
        resolved = os.path.realpath(probe)
    return resolved == root_norm or resolved.startswith(root_norm + os.sep)


def has_symlink_parent(root_abs: str, rel: str) -> bool:
    """Return True if any parent directory component inside root is a symlink."""
    parts = Path(rel).parts[:-1]
    cur = root_abs
    for part in parts:
        cur = os.path.join(cur, part)
        if os.path.islink(cur):
            return True
    return False


def is_kit_owned_file(path: str, rel: str) -> bool:
    if not os.path.isfile(path) or os.path.islink(path):
        return False
    raw = Path(path).read_bytes()
    text = raw.decode("utf-8", errors="ignore")
    if any(marker in text for marker in KIT_OWNERSHIP_MARKERS):
        return True
    digest = hashlib.sha256(raw).hexdigest()
    return digest in KNOWN_LEGACY_DIGESTS.get(rel, set())


def safe_write_file(
    root_abs: str,
    root_real: str,
    rel: str,
    content: str,
    ownership: str,
    update_managed: bool,
    executable: bool,
    errors: list[dict[str, Any]],
    unmanaged_collisions: list[str],
) -> str:
    """Write a file honoring ownership, lexists, symlink-parent containment, and idempotency."""
    target = os.path.join(root_abs, rel)
    if has_symlink_parent(root_abs, rel) or not is_within_root(root_real, target):
        errors.append({
            "code": "SYMLINK_PARENT_ESCAPE",
            "path": rel,
            "detail": f"Refusing to write {rel}: parent directory is a symlink or escapes repo root.",
        })
        return "blocked"

    if os.path.islink(target):
        errors.append({
            "code": "SYMLINK_TARGET_COLLISION",
            "path": rel,
            "detail": f"Refusing to write through symlink at {rel}.",
        })
        return "blocked"

    existed = os.path.lexists(target)
    if existed:
        if ownership == "create-only":
            return "skipped"
        if ownership == "kit-managed":
            if not update_managed:
                return "skipped"
            if not is_kit_owned_file(target, rel):
                unmanaged_collisions.append(rel)
                return "collision"
            existing_text = Path(target).read_text(encoding="utf-8", errors="ignore")
            if existing_text == content:
                if executable and not os.access(target, os.X_OK):
                    os.chmod(target, os.stat(target).st_mode | 0o111)
                    return "updated"
                return "unchanged"
            Path(target).write_text(content, encoding="utf-8")
            if executable:
                os.chmod(target, 0o755)
            return "updated"

    os.makedirs(os.path.dirname(target) or root_abs, exist_ok=True)
    Path(target).write_text(content, encoding="utf-8")
    if executable:
        os.chmod(target, 0o755)
    return "created"


def merge_json_stop_hook(
    root_abs: str,
    root_real: str,
    rel: str,
    desired_entry: dict[str, Any],
    match_substring: str,
    errors: list[dict[str, Any]],
) -> str:
    """Idempotently merge kit Stop hook entry into .claude/settings.json or .agents/hooks.json."""
    target = os.path.join(root_abs, rel)
    if has_symlink_parent(root_abs, rel) or not is_within_root(root_real, target):
        errors.append({"code": "SYMLINK_PARENT_ESCAPE", "path": rel, "detail": f"Refusing to merge {rel}."})
        return "blocked"
    if os.path.islink(target):
        errors.append({"code": "SYMLINK_TARGET_COLLISION", "path": rel, "detail": f"Refusing to merge symlink {rel}."})
        return "blocked"

    existed = os.path.lexists(target)
    data: dict[str, Any] = {}
    original_text = ""
    if existed:
        original_text = Path(target).read_text(encoding="utf-8", errors="ignore")
        try:
            parsed = json.loads(original_text) if original_text.strip() else {}
            if not isinstance(parsed, dict):
                errors.append({"code": "INVALID_SETTINGS_JSON", "path": rel, "detail": f"{rel} root is not a JSON object."})
                return "blocked"
            data = parsed
        except json.JSONDecodeError as exc:
            errors.append({"code": "INVALID_SETTINGS_JSON", "path": rel, "detail": f"{rel} invalid JSON: {exc}"})
            return "blocked"

    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        errors.append({"code": "INVALID_SETTINGS_JSON", "path": rel, "detail": f"{rel} hooks field is not an object."})
        return "blocked"
    stop_list = hooks.setdefault("Stop", [])
    if not isinstance(stop_list, list):
        errors.append({"code": "INVALID_SETTINGS_JSON", "path": rel, "detail": f"{rel} hooks.Stop is not a list."})
        return "blocked"

    replaced = False
    for idx, entry in enumerate(stop_list):
        if isinstance(entry, dict):
            sub_hooks = entry.get("hooks", [])
            if isinstance(sub_hooks, list) and any(
                isinstance(h, dict) and match_substring in str(h.get("command", ""))
                for h in sub_hooks
            ):
                stop_list[idx] = desired_entry
                replaced = True
                break
    if not replaced:
        stop_list.append(desired_entry)

    new_text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if existed and new_text == original_text:
        return "unchanged"
    os.makedirs(os.path.dirname(target) or root_abs, exist_ok=True)
    Path(target).write_text(new_text, encoding="utf-8")
    return "updated" if existed else "created"


def merge_managed_block(
    root_abs: str,
    root_real: str,
    rel: str,
    begin_marker: str,
    end_marker: str,
    block_body: str,
    default_full_content: str,
    errors: list[dict[str, Any]],
) -> str:
    """Idempotently create or update a marker-bounded block while preserving user text outside it."""
    target = os.path.join(root_abs, rel)
    if has_symlink_parent(root_abs, rel) or not is_within_root(root_real, target):
        errors.append({"code": "SYMLINK_PARENT_ESCAPE", "path": rel, "detail": f"Refusing to merge {rel}."})
        return "blocked"
    if os.path.islink(target):
        errors.append({"code": "SYMLINK_TARGET_COLLISION", "path": rel, "detail": f"Refusing to merge symlink {rel}."})
        return "blocked"

    managed_section = f"{begin_marker}\n{block_body.rstrip()}\n{end_marker}"
    existed = os.path.lexists(target)
    if not existed:
        os.makedirs(os.path.dirname(target) or root_abs, exist_ok=True)
        Path(target).write_text(default_full_content, encoding="utf-8")
        return "created"

    original = Path(target).read_text(encoding="utf-8", errors="ignore")
    if begin_marker in original and end_marker in original:
        pattern = re.compile(re.escape(begin_marker) + r".*?" + re.escape(end_marker), re.S)
        new_text = pattern.sub(lambda _m: managed_section, original, count=1)
    else:
        sep = "\n\n" if original and not original.endswith("\n\n") else ""
        if original and not original.endswith("\n"):
            sep = "\n\n"
        elif original.endswith("\n") and not original.endswith("\n\n"):
            sep = "\n"
        new_text = original + sep + managed_section + "\n"

    if new_text == original:
        return "unchanged"
    Path(target).write_text(new_text, encoding="utf-8")
    return "updated"


def _glob_in_root(root: str, pattern: str) -> list[str]:
    if "*" not in pattern:
        return [pattern] if os.path.lexists(os.path.join(root, pattern)) else []
    try:
        return [name for name in os.listdir(root) if fnmatch.fnmatch(name, pattern)]
    except OSError:
        return []


def detect_languages(root: str) -> tuple[list[str], list[str]]:
    languages: list[str] = []
    manifests: list[str] = []
    for lang, patterns in LANGUAGE_FILES.items():
        for pattern in patterns:
            hits = _glob_in_root(root, pattern)
            if hits:
                languages.append(lang)
                manifests.extend(hits)
                break
    return sorted(set(languages)), sorted(set(manifests))


def detect_entrypoints(root: str) -> list[str]:
    return [rel for rel in ENTRYPOINT_CANDIDATES if os.path.isfile(os.path.join(root, rel))]


def parse_package_json(root: str) -> dict[str, Any]:
    path = os.path.join(root, "package.json")
    if not os.path.isfile(path):
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def detect_project_name(root: str, default_name: str) -> str:
    for fname, rx in (
        ("pyproject.toml", r'\bname\s*=\s*"([^"]+)"'),
        ("Cargo.toml", r'\bname\s*=\s*"([^"]+)"'),
        ("go.mod", r"^module\s+(.+)$"),
    ):
        p = os.path.join(root, fname)
        if os.path.isfile(p):
            try:
                m = re.search(rx, Path(p).read_text(encoding="utf-8", errors="ignore"), flags=re.M)
                if m:
                    return m.group(1).strip()
            except Exception:
                pass
    pkg = parse_package_json(root)
    if pkg.get("name"):
        return str(pkg["name"])
    return default_name


def has_pytest(root: str) -> bool:
    for name in ("requirements.txt", "pyproject.toml"):
        p = os.path.join(root, name)
        if os.path.isfile(p) and "pytest" in Path(p).read_text(encoding="utf-8", errors="ignore").lower():
            return True
    return False


def build_quickstart(languages: list[str], entrypoints: list[str], pkg_json: dict[str, Any]) -> str:
    lines: list[str] = []
    entry = entrypoints[0] if entrypoints else None
    if "Python" in languages:
        lines.append("- Python: `python3 -m venv .venv && source .venv/bin/activate`")
        if entry:
            lines.append(f"- Run: `python3 {entry}`")
    if "Node" in languages:
        scripts = pkg_json.get("scripts", {}) if isinstance(pkg_json, dict) else {}
        if "start" in scripts:
            lines.append("- Node: `npm install && npm run start`")
        elif entry:
            lines.append(f"- Node: `node {entry}`")
        else:
            lines.append("- Node: `npm install`")
    if "Go" in languages:
        lines.append("- Go: `go run ./...`")
    if "Rust" in languages:
        lines.append("- Rust: `cargo run`")
    if "Java" in languages:
        lines.append("- Java: `mvn -q test` / `gradle test`")
    if ".NET" in languages:
        lines.append("- .NET: `dotnet run`")
    if "Ruby" in languages:
        lines.append("- Ruby: `bundle exec rspec`")
    if "PHP" in languages:
        lines.append("- PHP: `composer install`")
    if "Swift" in languages:
        lines.append("- Swift: `swift run`")
    return "\n".join(lines) if lines else "- Add build and run commands here."


def build_test_commands(languages: list[str], pkg_json: dict[str, Any], root: str) -> str:
    cmds: list[str] = []
    if "Python" in languages:
        cmds.append("pytest" if has_pytest(root) else "python3 -m unittest discover -s tests -v")
    if "Node" in languages:
        scripts = pkg_json.get("scripts", {}) if isinstance(pkg_json, dict) else {}
        cmds.append("npm test" if "test" in scripts else "npm run test")
    if "Go" in languages:
        cmds.append("go test ./...")
    if "Rust" in languages:
        cmds.append("cargo test")
    if "Java" in languages:
        cmds.append("mvn -q test")
    if ".NET" in languages:
        cmds.append("dotnet test")
    if "Ruby" in languages:
        cmds.append("bundle exec rspec")
    if "PHP" in languages:
        cmds.append("composer test")
    if "Swift" in languages:
        cmds.append("swift test")
    return " / ".join(cmds) if cmds else "TBD"


def detect_sprint_files(root: str) -> list[str]:
    sprint_dir = os.path.join(root, "docs", "sprint")
    if not os.path.isdir(sprint_dir):
        return []
    return [
        f"docs/sprint/{name}"
        for name in sorted(os.listdir(sprint_dir))
        if name.startswith("sprint") and name.endswith(".md")
    ]


def detect_existing_pitfalls(root: str) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Enforce single-cursor pitfalls policy across docs/task/, docs/qa/, and root."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    task_p = os.path.isfile(os.path.join(root, "docs/task/pitfalls.md"))
    qa_p = os.path.isfile(os.path.join(root, "docs/qa/pitfalls.md"))
    root_p = os.path.isfile(os.path.join(root, "pitfalls.md"))

    if task_p and qa_p:
        errors.append({
            "code": "DUAL_PITFALLS_CONFLICT",
            "detail": "Both docs/task/pitfalls.md and docs/qa/pitfalls.md exist; consolidate into one active pitfalls file.",
        })
        return "docs/task/pitfalls.md", errors, warnings
    if qa_p:
        warnings.append({
            "code": "LEGACY_QA_PITFALLS_PRESERVED",
            "path": "docs/qa/pitfalls.md",
            "detail": "Preserving existing legacy docs/qa/pitfalls.md (no duplicate docs/task/pitfalls.md created).",
        })
        return "docs/qa/pitfalls.md", errors, warnings
    if root_p and not task_p:
        warnings.append({
            "code": "LEGACY_ROOT_PITFALLS_PRESERVED",
            "path": "pitfalls.md",
            "detail": "Preserving existing root pitfalls.md (no duplicate docs/task/pitfalls.md created).",
        })
        return "pitfalls.md", errors, warnings
    return "docs/task/pitfalls.md", errors, warnings


def ensure_valid_symlink(
    link: str,
    target: str,
    label: str,
    relink_wrong_target: bool,
    links_log: list[dict[str, str]],
) -> None:
    """Create or repair symlink without ever clobbering a real non-symlink file/dir."""
    if os.path.islink(link):
        if os.path.exists(link) and os.path.realpath(link) == os.path.realpath(target):
            links_log.append({"path": label, "target": target, "status": "ok"})
            return
        if not os.path.exists(link):
            os.unlink(link)
            os.symlink(target, link)
            links_log.append({"path": label, "target": target, "status": "repaired_broken"})
            return
        if relink_wrong_target:
            os.unlink(link)
            os.symlink(target, link)
            links_log.append({"path": label, "target": target, "status": "relinked"})
            return
        links_log.append({"path": label, "target": os.readlink(link), "status": "kept_existing_link"})
        return
    if os.path.lexists(link):
        links_log.append({"path": label, "target": target, "status": "kept_real_file"})
        return
    os.makedirs(os.path.dirname(link), exist_ok=True)
    os.symlink(target, link)
    links_log.append({"path": label, "target": target, "status": "created"})


def mount_pentest_skills(
    root: str,
    mode: str,
    links_log: list[dict[str, str]],
) -> tuple[list[str], list[str]]:
    """Mount 3 repo-local pentest skills (symlink .claude/skills + managed copy .agents/skills)."""
    pentest_src = os.path.join(KIT_ROOT, "skills-pentest")
    mounted: list[str] = []
    unmounted: list[str] = []

    for sk in PENTEST_SKILLS:
        src = os.path.join(pentest_src, sk)
        if not os.path.isdir(src):
            unmounted.append(sk)
            continue
        cc_dst = os.path.join(root, ".claude", "skills", sk)
        ag_dst = os.path.join(root, ".agents", "skills", sk)
        if mode == "write":
            ensure_valid_symlink(cc_dst, src, f".claude/skills/{sk}", relink_wrong_target=True, links_log=links_log)
            os.makedirs(os.path.dirname(ag_dst), exist_ok=True)
            if os.path.islink(ag_dst):
                os.unlink(ag_dst)
                shutil.copytree(src, ag_dst)
                Path(ag_dst, MANAGED_SKILL_MARKER).write_text(os.path.realpath(src) + "\n", encoding="utf-8")
            elif not os.path.lexists(ag_dst):
                shutil.copytree(src, ag_dst)
                Path(ag_dst, MANAGED_SKILL_MARKER).write_text(os.path.realpath(src) + "\n", encoding="utf-8")
            elif os.path.isfile(os.path.join(ag_dst, MANAGED_SKILL_MARKER)):
                shutil.rmtree(ag_dst)
                shutil.copytree(src, ag_dst)
                Path(ag_dst, MANAGED_SKILL_MARKER).write_text(os.path.realpath(src) + "\n", encoding="utf-8")
            mounted.append(sk)
        else:
            cc_ok = os.path.isfile(os.path.join(cc_dst, "SKILL.md"))
            ag_ok = os.path.isfile(os.path.join(ag_dst, "SKILL.md"))
            if cc_ok and ag_ok:
                mounted.append(sk)
            else:
                unmounted.append(sk)
    return mounted, unmounted


def build_profile_specs(args: argparse.Namespace, root: str, pitfalls_rel: str) -> list[FileSpec]:
    """Single source-of-truth inventory shared by --mode audit and --mode write."""
    if args.profile == "impl-only":
        return [
            FileSpec("AGENTS.md", "software/AGENTS.impl-only.md", "create-only"),
            FileSpec("CLAUDE.md", "software/CLAUDE.md", "create-only"),
            FileSpec("README.md", "software/README.md", "create-only"),
        ]

    if args.profile == "minimal":
        specs = [
            FileSpec("AGENTS.md", "software/AGENTS.md", "create-only"),
            FileSpec("CLAUDE.md", "software/CLAUDE.md", "create-only"),
            FileSpec("README.md", "software/README.md", "create-only"),
            FileSpec("docs/task/progress.md", "software/docs/task/progress.md", "create-only"),
        ]
        if args.with_workflow_doc:
            specs.append(FileSpec("docs/review/ai-workflow.md", "optional/ai-workflow.md", "create-only"))
        return specs

    if args.profile == "full":
        specs = [
            FileSpec("AGENTS.md", "software/AGENTS.md", "create-only"),
            FileSpec("CLAUDE.md", "software/CLAUDE.md", "create-only"),
            FileSpec("README.md", "software/README.md", "create-only"),
            FileSpec("docs/README.md", "software/docs/README.md", "merged"),
            FileSpec("docs/task/progress.md", "software/docs/task/progress.md", "create-only"),
            FileSpec(pitfalls_rel, "software/docs/task/pitfalls.md", "create-only"),
        ]
        if args.with_workflow_doc:
            specs.append(FileSpec("docs/review/ai-workflow.md", "optional/ai-workflow.md", "create-only"))
        sprints = detect_sprint_files(root)
        if args.with_sprint_index or sprints:
            specs.append(FileSpec("docs/sprint/README.md", None, "merged"))
        return specs

    # Pentest profile: explicit declarative manifest
    specs = [
        FileSpec("AGENTS.md", "pentest/AGENTS.md", "create-only"),
        FileSpec("CLAUDE.md", "pentest/CLAUDE.md", "create-only"),
        FileSpec("docs/task/progress.md", "pentest/docs/task/progress.md", "create-only"),
        FileSpec("assessment/00-overview.md", "pentest/assessment/00-overview.md", "create-only"),
        FileSpec("assessment/01-scope.md", "pentest/assessment/01-scope.md", "create-only"),
        FileSpec("assessment/03-findings.md", "pentest/assessment/03-findings.md", "create-only"),
        FileSpec("assessment/_internal/index-process.md", "pentest/assessment/_internal/index-process.md", "create-only"),
        FileSpec("assessment/_internal/ops-assets.md", "pentest/assessment/_internal/ops-assets.md", "create-only"),
        FileSpec("assessment/_internal/attack-route.md", "pentest/assessment/_internal/attack-route.md", "create-only"),
        FileSpec("assessment/_internal/master-verdicts.md", "pentest/assessment/_internal/master-verdicts.md", "create-only"),
        FileSpec("assessment/_internal/_templates/blocked-evidence.md", "pentest/assessment/_internal/_templates/blocked-evidence.md", "kit-managed"),
        FileSpec("assessment/_internal/_templates/skeptic-prompt.md", "pentest/assessment/_internal/_templates/skeptic-prompt.md", "kit-managed"),
        FileSpec("assessment/_internal/_templates/redgate-prompt.md", "pentest/assessment/_internal/_templates/redgate-prompt.md", "kit-managed"),
        FileSpec("assessment/_internal/_templates/boundary-master-prompt.md", "pentest/assessment/_internal/_templates/boundary-master-prompt.md", "kit-managed"),
        FileSpec("data/index.md", "pentest/data/index.md", "create-only"),
        FileSpec("data/derived/ledger.md", "pentest/data/derived/ledger.md", "create-only"),
        FileSpec("data/derived/known-pool.md", "pentest/data/derived/known-pool.md", "create-only"),
        FileSpec("data/raw/.gitkeep", "pentest/data/raw/.gitkeep", "create-only"),
        FileSpec("data/findings/.gitkeep", "pentest/data/findings/.gitkeep", "create-only"),
        FileSpec("data/pii/.gitkeep", "pentest/data/pii/.gitkeep", "create-only"),
        FileSpec(".claude/hooks/h-gates-stop.py", "pentest/.claude/hooks/h-gates-stop.py", "kit-managed", executable=True),
        FileSpec(".claude/hooks/h-gates-stop.sh", "pentest/.claude/hooks/h-gates-stop.sh", "kit-managed", executable=True),
        FileSpec(".claude/hooks/h-gates-config.json", "pentest/.claude/hooks/h-gates-config.json", "kit-managed"),
        FileSpec(".claude/settings.json", "pentest/.claude/settings.json", "merged"),
        FileSpec(".agents/hooks.json", "pentest/.agents/hooks.json", "merged"),
    ]
    if args.with_full_report or args.check_complete:
        for ch in PENTEST_PHASE6_CHAPTERS:
            if ch in ("assessment/00-overview.md", "assessment/01-scope.md", "assessment/03-findings.md"):
                continue
            specs.append(FileSpec(ch, f"pentest_report/{ch}", "create-only"))
    return specs


def strip_fences_and_quotes(text: str) -> str:
    no_fences = FENCE_RE.sub("", text)
    return "\n".join(line for line in no_fences.splitlines() if not line.lstrip().startswith(">"))


def audit_markdown_health(root: str, args: argparse.Namespace) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Scan generated/project markdown docs for broken local links, unexpanded tokens, cursor bloat, and legacy files."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    md_files: list[Path] = []
    root_p = Path(root)
    for name in ("AGENTS.md", "CLAUDE.md", "README.md"):
        fp = root_p / name
        if fp.is_file():
            md_files.append(fp)
    for sub in ("docs", "assessment"):
        sd = root_p / sub
        if sd.is_dir():
            for fp in sorted(sd.rglob("*.md")):
                if fp.is_symlink():
                    # Check broken symlink directly; do not audit external vault files
                    if not fp.exists():
                        errors.append({"code": "BROKEN_SYMLINK", "path": str(fp.relative_to(root_p)), "target": os.readlink(fp)})
                    continue
                if "_templates" in fp.parts:
                    continue
                md_files.append(fp)

    # Check broken symlinks across root/docs/.claude/.agents
    for check_dir in (root_p / "docs", root_p / ".claude" / "skills", root_p / ".agents" / "skills"):
        if not check_dir.is_dir():
            continue
        for entry in sorted(check_dir.iterdir()):
            if entry.is_symlink() and not entry.exists():
                rel = str(entry.relative_to(root_p))
                if not any(e.get("code") == "BROKEN_SYMLINK" and e.get("path") == rel for e in errors):
                    errors.append({"code": "BROKEN_SYMLINK", "path": rel, "target": os.readlink(entry)})

    for fp in md_files:
        rel = fp.relative_to(root_p).as_posix()
        raw = fp.read_text(encoding="utf-8", errors="ignore")
        body = FENCE_RE.sub("", raw)

        # 1. Unexpanded declared tokens
        for tok in sorted(set(TOKEN_RE.findall(body))):
            if tok in DECLARED_TOKENS:
                errors.append({"code": "UNEXPANDED_TOKEN", "path": rel, "token": tok})

        # 2. Local markdown links [label](target)
        for m in MD_LINK_RE.finditer(body):
            raw_link = m.group(1).strip()
            if not raw_link or raw_link.startswith(("#", "http://", "https://", "mailto:", "file://")):
                continue
            target_part = raw_link.split("#", 1)[0].strip()
            if not target_part or "<" in target_part or "*" in target_part:
                continue
            resolved = (fp.parent / target_part).resolve()
            # Also check lexists on un-resolved path to distinguish broken symlink vs missing file
            raw_target = os.path.normpath(os.path.join(str(fp.parent), target_part))
            if not os.path.exists(raw_target):
                if os.path.islink(raw_target):
                    errors.append({"code": "BROKEN_SYMLINK_LINK", "path": rel, "link": raw_link})
                else:
                    errors.append({"code": "BROKEN_LOCAL_LINK", "path": rel, "link": raw_link})

    # Cursor bloat warnings (never hard errors)
    progress = root_p / "docs/task/progress.md"
    if progress.is_file():
        plines = len(progress.read_text(encoding="utf-8", errors="ignore").splitlines())
        limit = 150 if args.profile == "pentest" else 100
        if plines > limit:
            warnings.append({"code": "PROGRESS_CURSOR_BLOAT", "path": "docs/task/progress.md", "lines": plines, "limit": limit})

    for prel in ("docs/task/pitfalls.md", "docs/qa/pitfalls.md", "pitfalls.md"):
        pf = root_p / prel
        if pf.is_file():
            lines = len(pf.read_text(encoding="utf-8", errors="ignore").splitlines())
            if lines > 250:
                warnings.append({"code": "PITFALLS_OVER_250_LINES", "path": prel, "lines": lines})

    for legacy in DEPRECATED_LEGACY_FILES:
        if (root_p / legacy).is_file():
            warnings.append({"code": "DEPRECATED_LEGACY_DOC", "path": legacy})

    return errors, warnings


def audit_pentest_phase6_complete(root: str) -> list[dict[str, Any]]:
    """Phase-6 deliverable gate: substantive sections, scoped placeholder rejection, and h-gates check."""
    errors: list[dict[str, Any]] = []
    root_p = Path(root)
    placeholder_tokens = ("<待填", "<PROJECT_CAGE_PORT>", "____", "[PENDING OWNER CONSENT]", "<!-- SCAFFOLD_STATE: UNINITIALIZED -->")

    for rel in PENTEST_PHASE6_CHAPTERS:
        fp = root_p / rel
        if not fp.is_file():
            errors.append({"code": "PHASE6_MISSING_CHAPTER", "path": rel})
            continue
        raw = fp.read_text(encoding="utf-8", errors="ignore")
        if not raw.strip():
            errors.append({"code": "PHASE6_EMPTY_CHAPTER", "path": rel})
            continue
        # Strip blockquotes and fenced code blocks so illustrative quoted examples never false-positive
        normative = strip_fences_and_quotes(raw)
        # Check unresolved placeholder literals in non-quoted normative text
        for tok in placeholder_tokens:
            if tok in normative:
                errors.append({
                    "code": "PHASE6_UNRESOLVED_PLACEHOLDER",
                    "path": rel,
                    "placeholder": tok,
                })
        # Check every ## section has substantive content (not heading-only / blank / separator-only)
        sections: list[tuple[str, list[str]]] = []
        cur_heading: str | None = None
        cur_lines: list[str] = []
        for line in normative.splitlines():
            s = line.strip()
            if s.startswith("## "):
                if cur_heading is not None:
                    sections.append((cur_heading, cur_lines))
                cur_heading = s
                cur_lines = []
            elif cur_heading is not None:
                cur_lines.append(s)
        if cur_heading is not None:
            sections.append((cur_heading, cur_lines))

        if not sections:
            errors.append({"code": "PHASE6_NO_SECTIONS", "path": rel})
        for heading, slines in sections:
            substantive = [
                ln for ln in slines
                if ln
                and not re.match(r"^[-|:—\s]+$", ln)
                and not re.match(r"^\|\s*#\s*\||^\|\s*排名\s*\||^\|\s*维度\s*\||^\|\s*类别\s*\||^\|\s*阶段\s*\||^\|\s*已达成\s*\|", ln)
            ]
            if not substantive:
                errors.append({
                    "code": "PHASE6_EMPTY_OR_HEADING_ONLY_SECTION",
                    "path": rel,
                    "section": heading,
                })

    # Also check ops-assets.md for unresolved cage port
    ops = root_p / "assessment/_internal/ops-assets.md"
    if ops.is_file():
        ops_norm = strip_fences_and_quotes(ops.read_text(encoding="utf-8", errors="ignore"))
        for tok in ("<待填", "<PROJECT_CAGE_PORT>"):
            if tok in ops_norm:
                errors.append({"code": "PHASE6_UNRESOLVED_PLACEHOLDER", "path": "assessment/_internal/ops-assets.md", "placeholder": tok})

    # Run authoritative pure h-gates-stop.py --mode check --phase6
    hook_py = root_p / ".claude/hooks/h-gates-stop.py"
    if hook_py.is_file():
        proc = subprocess.run(
            [sys.executable, str(hook_py), "--mode", "check", "--repo", root, "--phase6", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        if proc.returncode != 0:
            try:
                hdata = json.loads(proc.stdout)
                for v in hdata.get("violations", []):
                    errors.append({
                        "code": f"H_GATE_{v.get('code', 'VIOLATION')}",
                        "gate": v.get("gate"),
                        "detail": v.get("detail"),
                    })
            except Exception:
                errors.append({"code": "H_GATE_CHECK_FAILED", "detail": proc.stderr.strip() or proc.stdout.strip()})
    else:
        errors.append({"code": "PHASE6_MISSING_HGATE_ENGINE", "path": ".claude/hooks/h-gates-stop.py"})

    return errors


def build_software_links_tokens(args: argparse.Namespace, root: str, pitfalls_rel: str) -> dict[str, str]:
    nav_lines = ["- [README.md](README.md) — 项目概览与运行方式"]
    doc_lines = ["- 规则与流程：[AGENTS.md](AGENTS.md)"]
    index_lines: list[str] = []
    progress_lines = ["- [README.md](../../README.md)", "- [AGENTS.md](../../AGENTS.md)"]

    has_docs_readme = args.profile == "full" or os.path.isfile(os.path.join(root, "docs/README.md"))
    has_pitfalls = args.profile == "full" or os.path.isfile(os.path.join(root, pitfalls_rel))
    has_workflow = args.with_workflow_doc or os.path.isfile(os.path.join(root, "docs/review/ai-workflow.md"))
    sprints = detect_sprint_files(root)
    has_sprint_index = (args.profile == "full" and (args.with_sprint_index or bool(sprints))) or os.path.isfile(os.path.join(root, "docs/sprint/README.md"))

    if has_docs_readme:
        nav_lines.append("- [docs/README.md](docs/README.md) — 文档导航索引")
        doc_lines.append("- 文档索引：[docs/README.md](docs/README.md)")
        progress_lines.append("- [docs/README.md](../README.md)")

    if args.profile != "impl-only":
        nav_lines.append("- [docs/task/progress.md](docs/task/progress.md) — 活跃任务游标")
        doc_lines.append("- 进度游标：[docs/task/progress.md](docs/task/progress.md)")
        index_lines.append("- [task/progress.md](task/progress.md) — 活跃任务游标")

    if has_pitfalls:
        nav_lines.append(f"- [{pitfalls_rel}]({pitfalls_rel}) — 活跃坑位卡片")
        doc_lines.append(f"- 活跃坑位：[{pitfalls_rel}]({pitfalls_rel})")
        rel_from_docs = pitfalls_rel[len("docs/"):] if pitfalls_rel.startswith("docs/") else f"../{pitfalls_rel}"
        index_lines.append(f"- [{pitfalls_rel}]({rel_from_docs}) — 活跃坑位卡片")
        rel_from_task = os.path.relpath(pitfalls_rel, "docs/task").replace(os.sep, "/")
        progress_lines.append(f"- [{pitfalls_rel}]({rel_from_task})")

    if has_sprint_index:
        nav_lines.append("- [docs/sprint/README.md](docs/sprint/README.md) — Sprint 索引")
        index_lines.append("- [sprint/README.md](sprint/README.md) — Sprint 索引")
    elif sprints:
        for sf in sprints:
            index_lines.append(f"- [{sf}]({sf[len('docs/'):]})")

    if has_workflow:
        nav_lines.append("- [docs/review/ai-workflow.md](docs/review/ai-workflow.md) — 完整工作流参考手册（opt-in）")
        index_lines.append("- [review/ai-workflow.md](review/ai-workflow.md) — 完整工作流参考手册")

    # Include any existing domain docs dirs in docs/README.md without fabricating stubs
    for extra_sub in ("spec", "design", "research"):
        sub_readme = os.path.join(root, "docs", extra_sub, "README.md")
        if os.path.isfile(sub_readme):
            index_lines.append(f"- [docs/{extra_sub}/README.md]({extra_sub}/README.md)")

    return {
        "__NAV_LINKS__": "\n".join(nav_lines),
        "__DOC_LINKS__": "\n".join(doc_lines),
        "__DOCS_INDEX_ITEMS__": "\n".join(index_lines) if index_lines else "- [README.md](../README.md)",
        "__PROGRESS_LINKS__": "\n".join(progress_lines),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Spec architecture bootstrap & doc-health auditor (v3.1)")
    parser.add_argument("--root", default=os.getcwd(), help="Target repository root")
    parser.add_argument("--mode", choices=["audit", "write"], default="write")
    parser.add_argument("--profile", choices=["minimal", "full", "impl-only", "pentest"], default=None)
    parser.add_argument("--ledger-repo", default=None, help="Distinct decision/ledger repo path (required for impl-only)")
    parser.add_argument("--with-workflow-doc", action="store_true", help="Opt-in: stamp docs/review/ai-workflow.md")
    parser.add_argument("--with-sprint-index", action="store_true", help="Opt-in: materialize docs/sprint/README.md")
    parser.add_argument("--with-full-report", action="store_true", help="Pentest Phase 6: materialize 02/04/05/06 chapters")
    parser.add_argument("--link-proxy-guide", action="store_true", help="Opt-in for software repos: link docs/proxy-guide.md")
    parser.add_argument("--runbook-path", default=None, help="Custom path to ptes-runbook.md (pentest profile)")
    parser.add_argument("--goal-stop-enforce", action="store_true", help="Pentest opt-in: set h-gates stop_policy to enforce-once")
    parser.add_argument("--update-managed", action="store_true", help="Refresh kit-managed files (preserving user-authored collisions)")
    parser.add_argument("--update-existing", action="store_true", help="Deprecated alias for --update-managed (never overwrites create-only files)")
    parser.add_argument("--allow-missing-skills", action="store_true", help="Allow isolated pentest write when skills-pentest/ is absent")
    parser.add_argument("--strict", action="store_true", help="Audit mode: exit 1 on any error or warning")
    parser.add_argument("--check-complete", action="store_true", help="Audit mode (pentest): enforce Phase-6 deliverable completeness & H-gate check")
    parser.add_argument("--print-json", action="store_true")
    args = parser.parse_args()

    # Profile defaulting & fail-fast --ledger-repo contract
    if args.profile is None:
        args.profile = "impl-only" if args.ledger_repo else "full"

    root_abs = os.path.abspath(args.root)
    root_real = os.path.realpath(root_abs)

    ledger_repo_display = ""
    if args.profile == "impl-only":
        if not args.ledger_repo:
            print("error: --profile impl-only requires --ledger-repo <path>", file=sys.stderr)
            return 2
        ledger_abs = os.path.abspath(os.path.expanduser(args.ledger_repo))
        if not os.path.isdir(ledger_abs):
            print(f"error: --ledger-repo path does not exist: {ledger_abs}", file=sys.stderr)
            return 2
        if os.path.realpath(ledger_abs) == root_real:
            print("error: --ledger-repo must resolve to a directory distinct from --root", file=sys.stderr)
            return 2
        ledger_repo_display = os.path.relpath(ledger_abs, root_abs).replace(os.sep, "/")

    update_managed = args.update_managed or args.update_existing
    default_name = os.path.basename(root_abs.rstrip(os.sep)) or "Project"
    date = datetime.now().strftime("%Y-%m-%d")

    languages, manifests = detect_languages(root_abs)
    entrypoints = detect_entrypoints(root_abs)
    pkg_json = parse_package_json(root_abs)
    project_name = default_name if args.profile == "pentest" else detect_project_name(root_abs, default_name)
    project_slug = slugify(default_name)

    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    links_log: list[dict[str, str]] = []
    created: list[str] = []
    updated: list[str] = []
    skipped: list[str] = []
    missing: list[str] = []
    unmanaged_collisions: list[str] = []
    mounted_skills: list[str] = []
    unmounted_pentest_skills: list[str] = []

    pitfalls_rel = "docs/task/pitfalls.md"
    if args.profile in ("minimal", "full"):
        pitfalls_rel, p_errs, p_warns = detect_existing_pitfalls(root_abs)
        errors.extend(p_errs)
        warnings.extend(p_warns)

    specs = build_profile_specs(args, root_abs, pitfalls_rel)

    tokens: dict[str, str] = {
        "__PROJECT_NAME__": project_name,
        "__PROJECT_SLUG__": project_slug,
        "__DATE__": date,
        "__LANGUAGES__": ", ".join(languages) if languages else "TBD",
        "__ENTRYPOINTS__": ", ".join(entrypoints) if entrypoints else "TBD",
        "__MANIFESTS__": ", ".join(manifests) if manifests else "TBD",
        "__QUICK_START__": build_quickstart(languages, entrypoints, pkg_json),
        "__TEST_COMMANDS__": build_test_commands(languages, pkg_json, root_abs),
        "__PITFALLS_PATH__": pitfalls_rel,
        "__LEDGER_REPO__": ledger_repo_display or "<ledger-repo>",
    }
    if args.profile != "pentest":
        tokens.update(build_software_links_tokens(args, root_abs, pitfalls_rel))

    # Validate template availability upfront (damaged install must NEVER look healthy)
    loaded_templates: dict[str, str] = {}
    for spec in specs:
        if spec.template_rel is None:
            continue
        tpath = os.path.join(TEMPLATES_DIR, spec.template_rel)
        if not os.path.isfile(tpath):
            errors.append({
                "code": "MISSING_PACKAGE_TEMPLATE",
                "path": spec.rel,
                "template": spec.template_rel,
                "detail": f"Required skill template missing: {tpath}",
            })
            continue
        loaded_templates[spec.rel] = Path(tpath).read_text(encoding="utf-8")

    # Handle profile files
    for spec in specs:
        target_path = os.path.join(root_abs, spec.rel)
        exists = os.path.lexists(target_path)
        if not exists:
            missing.append(spec.rel)

        if args.mode == "audit":
            if exists:
                if os.path.islink(target_path) and not os.path.exists(target_path):
                    errors.append({"code": "BROKEN_SYMLINK", "path": spec.rel, "target": os.readlink(target_path)})
                elif spec.executable and not os.access(target_path, os.X_OK):
                    errors.append({"code": "MISSING_EXECUTABLE_BIT", "path": spec.rel})
            continue

        # Write mode
        if spec.rel == ".claude/settings.json":
            desired = {
                "matcher": "",
                "hooks": [{"type": "command", "command": "bash .claude/hooks/h-gates-stop.sh"}],
            }
            res = merge_json_stop_hook(root_abs, root_real, spec.rel, desired, "h-gates-stop", errors)
            if res == "created":
                created.append(spec.rel)
            elif res == "updated":
                updated.append(spec.rel)
            else:
                skipped.append(spec.rel)
            continue

        if spec.rel == ".agents/hooks.json":
            desired = {
                "hooks": [{"type": "command", "command": "python3 .claude/hooks/h-gates-stop.py --mode stop --protocol agy", "timeout": 30}],
            }
            res = merge_json_stop_hook(root_abs, root_real, spec.rel, desired, "h-gates-stop", errors)
            if res == "created":
                created.append(spec.rel)
            elif res == "updated":
                updated.append(spec.rel)
            else:
                skipped.append(spec.rel)
            continue

        if spec.rel == "docs/README.md":
            tpl = loaded_templates.get(spec.rel)
            if tpl is None:
                continue
            rendered = render_tokens(tpl, tokens)
            block_body = "## Active Documents\n" + tokens["__DOCS_INDEX_ITEMS__"]
            res = merge_managed_block(root_abs, root_real, spec.rel, DOCS_INDEX_BEGIN, DOCS_INDEX_END, block_body, rendered, errors)
            if res == "created":
                created.append(spec.rel)
            elif res == "updated":
                updated.append(spec.rel)
            else:
                skipped.append(spec.rel)
            continue

        if spec.rel == "docs/sprint/README.md":
            sprints = detect_sprint_files(root_abs)
            s_lines = "\n".join(f"- [{os.path.basename(sf)}]({os.path.basename(sf)})" for sf in sprints) if sprints else "- （尚未创建 sprint 文档）"
            full_doc = f"# Sprint Index\n\n{DOCS_INDEX_BEGIN}\n{s_lines}\n{DOCS_INDEX_END}\n"
            res = merge_managed_block(root_abs, root_real, spec.rel, DOCS_INDEX_BEGIN, DOCS_INDEX_END, s_lines, full_doc, errors)
            if res == "created":
                created.append(spec.rel)
            elif res == "updated":
                updated.append(spec.rel)
            else:
                skipped.append(spec.rel)
            continue

        tpl = loaded_templates.get(spec.rel)
        if tpl is None:
            continue
        content = render_tokens(tpl, tokens)
        if spec.rel == ".claude/hooks/h-gates-config.json" and args.goal_stop_enforce:
            cfg = json.loads(content)
            cfg["stop_policy"] = "enforce-once"
            content = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"

        res = safe_write_file(
            root_abs, root_real, spec.rel, content, spec.ownership, update_managed, spec.executable, errors, unmanaged_collisions
        )
        if res == "created":
            created.append(spec.rel)
        elif res == "updated":
            updated.append(spec.rel)
        else:
            skipped.append(spec.rel)

    # External symlinks, pentest skill mounts, and .gitignore hygiene
    need_proxy = args.profile == "pentest" or args.link_proxy_guide
    if need_proxy:
        proxy_target = os.path.expanduser("~/project/family_network/docs/proxy-guide.md")
        proxy_link = os.path.join(root_abs, "docs", "proxy-guide.md")
        if args.mode == "write":
            if os.path.exists(proxy_target):
                ensure_valid_symlink(proxy_link, proxy_target, "docs/proxy-guide.md", relink_wrong_target=False, links_log=links_log)
            else:
                warnings.append({"code": "PROXY_GUIDE_HOST_MISSING", "target": proxy_target})
        else:
            if os.path.islink(proxy_link) and not os.path.exists(proxy_link):
                errors.append({"code": "BROKEN_SYMLINK", "path": "docs/proxy-guide.md", "target": os.readlink(proxy_link)})
            elif not os.path.exists(proxy_link) and os.path.exists(proxy_target):
                warnings.append({"code": "MISSING_PROXY_GUIDE_LINK", "path": "docs/proxy-guide.md"})

    if args.profile == "pentest":
        runbook_target = os.path.expanduser(
            args.runbook_path or "~/project/obsidian/20-Topics/兵器库-主流程runbook-PTES对齐.md"
        )
        runbook_link = os.path.join(root_abs, "docs", "ptes-runbook.md")
        if args.mode == "write":
            if os.path.exists(runbook_target):
                ensure_valid_symlink(runbook_link, runbook_target, "docs/ptes-runbook.md", relink_wrong_target=False, links_log=links_log)
            else:
                warnings.append({"code": "PTES_RUNBOOK_HOST_MISSING", "target": runbook_target})
        else:
            if os.path.islink(runbook_link) and not os.path.exists(runbook_link):
                errors.append({"code": "BROKEN_SYMLINK", "path": "docs/ptes-runbook.md", "target": os.readlink(runbook_link)})

        mounted_skills, unmounted_pentest_skills = mount_pentest_skills(root_abs, args.mode, links_log)
        if unmounted_pentest_skills:
            if args.mode == "write" and not args.allow_missing_skills:
                errors.append({
                    "code": "MISSING_PENTEST_SKILLS_SOURCE",
                    "skills": unmounted_pentest_skills,
                    "detail": f"Required pentest skills not found under {os.path.join(KIT_ROOT, 'skills-pentest')}.",
                })
            elif args.mode == "audit":
                errors.append({
                    "code": "UNMOUNTED_PENTEST_SKILLS",
                    "skills": unmounted_pentest_skills,
                    "detail": "Repo-local pentest skills missing from .claude/skills/ or .agents/skills/.",
                })
            else:
                warnings.append({"code": "UNMOUNTED_PENTEST_SKILLS", "skills": unmounted_pentest_skills})

        if args.mode == "write":
            gi_entries = [
                "docs/proxy-guide.md",
                "docs/ptes-runbook.md",
                ".claude/skills/",
                ".agents/skills/",
                "assessment/_internal/.kb-events-state",
                "assessment/_internal/kb-drive.json",
            ]
            gi_body = "\n".join(gi_entries)
            gi_full = f"{GITIGNORE_BEGIN}\n{gi_body}\n{GITIGNORE_END}\n"
            res = merge_managed_block(root_abs, root_real, ".gitignore", GITIGNORE_BEGIN, GITIGNORE_END, gi_body, gi_full, errors)
            if res == "created":
                created.append(".gitignore")
            elif res == "updated":
                updated.append(".gitignore")
    elif args.link_proxy_guide and args.mode == "write":
        gi_body = "docs/proxy-guide.md"
        gi_full = f"{GITIGNORE_BEGIN}\n{gi_body}\n{GITIGNORE_END}\n"
        res = merge_managed_block(root_abs, root_real, ".gitignore", GITIGNORE_BEGIN, GITIGNORE_END, gi_body, gi_full, errors)
        if res == "created":
            created.append(".gitignore")
        elif res == "updated":
            updated.append(".gitignore")

    # Audit checks (strictly read-only!)
    if args.mode == "audit":
        for mrel in missing:
            errors.append({"code": "MISSING_REQUIRED_FILE", "path": mrel})
        md_errs, md_warns = audit_markdown_health(root_abs, args)
        errors.extend(md_errs)
        warnings.extend(md_warns)
        if args.check_complete:
            if args.profile != "pentest":
                errors.append({"code": "CHECK_COMPLETE_PENTEST_ONLY", "detail": "--check-complete applies to --profile pentest."})
            else:
                errors.extend(audit_pentest_phase6_complete(root_abs))

    ok = len(errors) == 0 and (not args.strict or len(warnings) == 0)
    summary = {
        "root": root_abs,
        "mode": args.mode,
        "profile": args.profile,
        "ok": ok,
        "missing": missing,
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "links": links_log,
        "mounted_skills": mounted_skills,
        "unmounted_pentest_skills": unmounted_pentest_skills,
        "unmanaged_collisions": unmanaged_collisions,
        "errors": errors,
        "warnings": warnings,
        "module_maps": [],
    }

    if args.print_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("Spec architecture summary")
        print(f"root: {root_abs}")
        print(f"mode: {args.mode}")
        print(f"profile: {args.profile}")
        print(f"missing: {len(missing)}")
        print(f"created: {len(created)}")
        print(f"updated: {len(updated)}")
        print(f"skipped: {len(skipped)}")
        print(f"errors: {len(errors)}")
        print(f"warnings: {len(warnings)}")
        for e in errors:
            print(f"  ERROR [{e.get('code')}]: {json.dumps(e, ensure_ascii=False)}", file=sys.stderr)
        for w in warnings:
            print(f"  WARN  [{w.get('code')}]: {json.dumps(w, ensure_ascii=False)}", file=sys.stderr)

    if args.mode == "write":
        return 0 if len(errors) == 0 else 1
    if args.strict or args.check_complete:
        return 0 if ok else 1
    return 0 if len(errors) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
