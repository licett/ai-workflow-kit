#!/usr/bin/env python3
"""
Skill contract inspector for ai-workflow-kit v3.
Verifies frontmatter validity, entry uniqueness, permission-firewall hygiene,
zero broken references, zero legacy-project leaks, size budgets, and three-client symlinks.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any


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

MAX_BODY_BYTES = {
    "sprint-design-reviewer": 5800,
    "tdd-loop-executor": 5200,
    "cross-review-gate": 5800,
    "adversarial-cross-model-review": 4000,
    "sprint-close-auditor": 4800,
    "spec-arch-adapter": 4800,
    "project-roadmap-research": 4200,
    "pentest-start": 4000,
    "pentest-drive": 10800,  # 9.5 KB soft target, 10.8 KB hard ceiling
    "pentest-pair": 6800,
    "kb-lookup": 3800,
}

SOFT_BODY_BYTES = {
    "pentest-drive": 9800,
}

BANNED_LEGACY_TOKENS = [
    "polyinit",
    "bet365",
    "pinnacle",
    "polymarket",
    "betclient",
    "devpig",
    "live_moneyline",
    "sniper.py",
    "chase_max_ticks",
    "probe-nba",
    "probe-esports",
    "exitability_tax",
    "wallet_compatible",
    "HTC811619678C0",
    "tnsl-tracking",
    "ord-dropz",
    "aurim",
    "plussloan",
    "precise1ed",
]

BANNED_GHOST_REFS = [
    "~/.claude/agents/",
    "build_pitfalls_index.py",
    "codex-pair.sh",
    "pairing-calibration.md",
    "/log-rootcause-triage",
    "/code-review-expert",
    "acpx ",
    "acpx\n",
]

TDD_FORBIDDEN_DESC_WORDS = [
    "日志",
    "报错",
    "排查",
    "traceback",
    "stack trace",
    "log triage",
    "log analysis",
    "diagnose log",
]


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str]:
    m = re.match(r"^---\n(.*?)\n---\n?", text, re.S)
    if not m:
        return None, ""
    raw = m.group(1)
    fields: dict[str, str] = {}
    cur_key: str | None = None
    cur_lines: list[str] = []
    for line in raw.splitlines():
        km = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if km and not line.startswith(" "):
            if cur_key is not None:
                fields[cur_key] = " ".join(x.strip() for x in cur_lines).strip()
            cur_key = km.group(1)
            val = km.group(2).strip()
            cur_lines = [] if val in (">", "|", ">-", "|-") else [val.strip("\"'")]
        elif cur_key is not None:
            cur_lines.append(line.strip())
    if cur_key is not None:
        fields[cur_key] = " ".join(x.strip() for x in cur_lines).strip()
    return fields, raw


def inspect_repo(repo: Path, check_installed: bool) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    seen_names: dict[str, str] = {}
    global_fm_bytes = 0
    inventory: list[dict[str, Any]] = []

    groups = [("global", repo / "skills", GLOBAL_SKILLS), ("pentest", repo / "skills-pentest", PENTEST_SKILLS)]

    for group_name, base_dir, expected_list in groups:
        if not base_dir.is_dir():
            errors.append(f"Missing skill group dir: {base_dir}")
            continue
        actual = sorted(d.name for d in base_dir.iterdir() if d.is_dir() and not d.name.startswith("."))
        if actual != sorted(expected_list):
            errors.append(f"{group_name} skill set mismatch: expected={sorted(expected_list)}, actual={actual}")

        for sk_name in actual:
            sk_dir = base_dir / sk_name
            sk_md = sk_dir / "SKILL.md"
            if not sk_md.is_file():
                errors.append(f"Missing SKILL.md in {sk_dir}")
                continue
            raw_bytes = sk_md.read_bytes()
            text = raw_bytes.decode("utf-8", errors="ignore")
            fm, fm_raw = parse_frontmatter(text)
            if not fm:
                errors.append(f"Missing YAML frontmatter: {sk_md}")
                continue
            name = fm.get("name", "")
            desc = fm.get("description", "")
            if name != sk_name:
                errors.append(f"Frontmatter name mismatch in {sk_md}: {name!r} != {sk_name!r}")
            if not desc:
                errors.append(f"Empty description in {sk_md}")
            if name in seen_names:
                errors.append(f"Duplicate skill name {name!r} in {sk_md} and {seen_names[name]}")
            seen_names[name] = str(sk_md)

            if group_name == "global":
                global_fm_bytes += len(fm_raw.encode("utf-8"))

            if sk_name == "tdd-loop-executor":
                desc_lower = desc.lower()
                for bad in TDD_FORBIDDEN_DESC_WORDS:
                    if bad in desc_lower:
                        errors.append(f"Permission firewall breach: tdd-loop-executor description contains {bad!r}")

            max_b = MAX_BODY_BYTES.get(sk_name, 8000)
            if len(raw_bytes) > max_b:
                errors.append(f"SKILL.md size {len(raw_bytes)}B exceeds hard budget {max_b}B: {sk_md}")
            elif sk_name in SOFT_BODY_BYTES and len(raw_bytes) > SOFT_BODY_BYTES[sk_name]:
                warnings.append(f"SKILL.md size {len(raw_bytes)}B exceeds soft target {SOFT_BODY_BYTES[sk_name]}B: {sk_md}")

            # Verify all local relative references/ and scripts/ pointers exist
            for ref in set(re.findall(r"`((?:references|scripts)/[A-Za-z0-9_./-]+)`", text)):
                if "*" in ref or "<" in ref:
                    continue
                if not (sk_dir / ref).exists():
                    errors.append(f"Broken local reference `{ref}` in {sk_md}")

            # Check ghost refs and legacy tokens across all text files in skill dir
            for fp in sorted(sk_dir.rglob("*")):
                if fp.is_dir() or "__pycache__" in fp.parts:
                    continue
                if fp.suffix in (".pyc", ".png", ".jpg", ".sqlite3"):
                    errors.append(f"Binary/cache artifact should not be in skill dir: {fp}")
                    continue
                ftxt = fp.read_text(encoding="utf-8", errors="ignore")
                for ghost in BANNED_GHOST_REFS:
                    if ghost in ftxt:
                        errors.append(f"Ghost reference {ghost!r} found in {fp}")
                for legacy in BANNED_LEGACY_TOKENS:
                    if legacy in ftxt:
                        errors.append(f"Legacy project leak {legacy!r} found in {fp}")

            inventory.append(
                {
                    "group": group_name,
                    "name": sk_name,
                    "skill_md_bytes": len(raw_bytes),
                    "frontmatter_bytes": len(fm_raw.encode("utf-8")),
                }
            )

    if global_fm_bytes > 3800:
        errors.append(f"Global frontmatter total {global_fm_bytes}B exceeds 3800B budget")

    # Also verify no legacy leaks or ghost refs in scripts/, templates/, and examples/
    for extra_dir in (repo / "scripts", repo / "templates", repo / "examples"):
        if not extra_dir.is_dir():
            continue
        for fp in sorted(extra_dir.rglob("*")):
            if fp.is_dir() or "__pycache__" in fp.parts or fp.name == "skill_doctor.py":
                continue
            if fp.suffix in (".py", ".sh", ".md", ".json", ".txt"):
                ftxt = fp.read_text(encoding="utf-8", errors="ignore")
                for ghost in BANNED_GHOST_REFS:
                    if ghost in ftxt:
                        errors.append(f"Ghost reference {ghost!r} found in {fp}")
                for legacy in BANNED_LEGACY_TOKENS:
                    if legacy in ftxt:
                        errors.append(f"Legacy project leak {legacy!r} found in {fp}")

    # Verify executables have +x
    for exec_rel in (
        "skills/sprint-close-auditor/scripts/devflow_check.py",
        "skills/spec-arch-adapter/scripts/spec_arch_audit.py",
        "skills/spec-arch-adapter/templates/pentest/.claude/hooks/h-gates-stop.py",
        "skills/spec-arch-adapter/templates/pentest/.claude/hooks/h-gates-stop.sh",
        "skills-pentest/pentest-pair/scripts/box-lint.sh",
        "scripts/skill_doctor.py",
        "scripts/install_skills.py",
    ):
        ep = repo / exec_rel
        if not ep.is_file():
            errors.append(f"Missing required executable: {ep}")
        elif not os.access(ep, os.X_OK):
            errors.append(f"Script missing executable bit (+x): {ep}")

    if check_installed:
        home = Path.home()
        targets = [
            home / ".claude" / "skills",
            home / ".codex" / "skills",
            home / ".gemini" / "config" / "skills",
        ]
        for tdir in targets:
            if not tdir.is_dir():
                errors.append(f"Missing client global skills dir: {tdir}")
                continue
            for sk_name in GLOBAL_SKILLS:
                link = tdir / sk_name
                expected_src = (repo / "skills" / sk_name).resolve()
                if not link.is_symlink():
                    errors.append(f"Expected symlink missing or non-symlink: {link}")
                elif not link.exists():
                    errors.append(f"Broken symlink: {link}")
                elif link.resolve() != expected_src:
                    errors.append(f"Symlink target mismatch: {link} -> {link.resolve()} (expected {expected_src})")
            # Ensure heavy pentest skills are NOT in global client dirs
            for psk in PENTEST_SKILLS:
                if (tdir / psk).exists() or (tdir / psk).is_symlink():
                    errors.append(f"Heavy pentest skill leaked into global client dir: {tdir / psk}")

        cc_sw = home / ".cc-switch" / "skills"
        if cc_sw.is_dir():
            leftovers = list(cc_sw.iterdir())
            if leftovers:
                errors.append(f"~/.cc-switch/skills expected empty, found {len(leftovers)} entries")

        codex_hooks = home / ".codex" / "hooks.json"
        if codex_hooks.is_file() and "hyperion_exploit" in codex_hooks.read_text(encoding="utf-8", errors="ignore"):
            errors.append("~/.codex/hooks.json still contains hyperion_exploit global Stop hook leak")

    return {
        "repo": str(repo),
        "global_skill_count": len(GLOBAL_SKILLS),
        "pentest_skill_count": len(PENTEST_SKILLS),
        "global_frontmatter_bytes": global_fm_bytes,
        "inventory": inventory,
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate ai-workflow-kit v3 skill contracts")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--check-installed", action="store_true", help="Also verify three-client global symlinks")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    res = inspect_repo(Path(args.repo).resolve(), args.check_installed)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if res["ok"] else "FAIL"
        print(f"[skill_doctor] {status} | global={res['global_skill_count']} pentest={res['pentest_skill_count']} global_fm={res['global_frontmatter_bytes']}B")
        for e in res["errors"]:
            print(f"  ERROR: {e}")
        for w in res["warnings"]:
            print(f"  WARN : {w}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
