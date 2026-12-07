#!/usr/bin/env python3
"""
Tier A deterministic regression suite for ai-workflow-kit v3.1.
Covers:
- skill_doctor contracts, ghost refs across examples/, and fault injection
- devflow_check (design strict Pack Tier/8-element validation, diff signals, close propagation, historical --compat-legacy replay)
- box-lint blank-line / fail-closed regressions
- spec_arch_audit public-CLI matrix (minimal/full/impl-only/pentest/pentest-full, symlinked out-of-repo skill install,
  isolated standalone package, 3-class ownership & authored collision preservation, dual-pitfalls conflict,
  broken/wrong-target symlinks, symlinked parent escape, audit filesystem immutability, Phase-6 --check-complete paired fixtures)
- Unified shipped h-gates-stop.py/.sh protocol tests through BOTH .claude/settings.json and .agents/hooks.json
  (decisive advisory-Stop + report-bound certification failure fixture, monotonic gate_schema=3 anti-downgrade,
  full enforce-once fault injection, Unicode/backslash JSON event dedup, kb-drive preservation)
- Portable scripts/qa/build_knowledge_db.py & search.py (--root / --ledger-repo multi-glob dedup)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DOCTOR = REPO_ROOT / "scripts" / "skill_doctor.py"
DEVFLOW_CHECK = REPO_ROOT / "skills" / "sprint-close-auditor" / "scripts" / "devflow_check.py"
BOX_LINT = REPO_ROOT / "skills-pentest" / "pentest-pair" / "scripts" / "box-lint.sh"
SPEC_AUDIT = REPO_ROOT / "skills" / "spec-arch-adapter" / "scripts" / "spec_arch_audit.py"
SPRINT_TEMPLATE = REPO_ROOT / "templates" / "sprint-template.md"
SOFTWARE_AGENTS = REPO_ROOT / "skills" / "spec-arch-adapter" / "templates" / "software" / "AGENTS.md"
BUILD_KB = REPO_ROOT / "scripts" / "qa" / "build_knowledge_db.py"
SEARCH_KB = REPO_ROOT / "scripts" / "qa" / "search.py"


def run(
    cmd: list[str] | str,
    cwd: Path | None = None,
    stdin_text: str | None = None,
    env: dict[str, str] | None = None,
    shell: bool = False,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=stdin_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=merged_env,
        shell=shell,
    )


def init_git_repo(d: Path) -> None:
    run(["git", "init", "-q"], d)
    run(["git", "config", "user.email", "test@example.com"], d)
    run(["git", "config", "user.name", "Test"], d)


def snapshot_tree(root: Path) -> dict[str, tuple[str, int, str]]:
    """Snapshot relative paths -> (kind, size_or_len, sha256_or_linktarget) for immutability checks."""
    snap: dict[str, tuple[str, int, str]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        dp = Path(dirpath)
        for d in list(dirnames):
            p = dp / d
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                snap[rel] = ("dirlink", 0, os.readlink(p))
                dirnames.remove(d)
            else:
                snap[rel] = ("dir", 0, "")
        for f in filenames:
            p = dp / f
            rel = p.relative_to(root).as_posix()
            if p.is_symlink():
                snap[rel] = ("link", 0, os.readlink(p))
            else:
                raw = p.read_bytes()
                snap[rel] = ("file", len(raw), hashlib.sha256(raw).hexdigest())
    return snap


def make_valid_blocked(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# blocked-api.md\n\n"
        "> 合法取值示例（保留模板提示）：\n"
        "> - `Context`: `real-client` 或 `synthetic-tooling`\n"
        "> - `Positive-Control`: `closed` 或 `unclosed`\n\n"
        "## 判负四元组证据槽\n"
        "- Context: real-client\n"
        "- Pre-Registered-Anchor: HTTP 200 JSON item id matches target account vs 403 denied\n"
        "- Positive-Control: closed\n"
        "- Evidence-Tier: wire-certified\n\n"
        "## G2.5 变体穷尽\n"
        "> 示例：`- .php ✅ | .phtml ❌`\n"
        "- direct-origin-get ✅ 403 denied (data/raw/g1.txt)\n"
        "- cdn-host-header ✅ 403 denied (data/raw/g2.txt)\n"
        "- alt-token-bearer ✅ 403 denied (data/raw/g3.txt)\n\n"
        "## 结论\n"
        "blocked (2026-12-07)\n",
        encoding="utf-8",
    )


class TestWorkflowKitTierA(unittest.TestCase):
    def test_01_skill_doctor_installed_pass(self) -> None:
        proc = run([sys.executable, str(SKILL_DOCTOR), "--check-installed", "--json"])
        self.assertEqual(proc.returncode, 0, f"skill_doctor failed:\n{proc.stdout}\n{proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["global_skill_count"], 8)
        self.assertEqual(data["pentest_skill_count"], 3)
        self.assertLessEqual(data["global_frontmatter_bytes"], 3800)

    def test_02_skill_doctor_catches_missing_reference_and_example_ghost_ref(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_repo = Path(td) / "kit"
            shutil.copytree(REPO_ROOT, copy_repo, ignore=shutil.ignore_patterns(".git"))
            (copy_repo / "skills" / "cross-review-gate" / "references" / "gate-panel.md").unlink()
            (copy_repo / "examples" / "workflow-diagram.md").write_text("Use /code-review-expert here\n", encoding="utf-8")
            proc = run([sys.executable, str(SKILL_DOCTOR), "--repo", str(copy_repo), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["ok"])
            self.assertTrue(any("gate-panel.md" in e for e in data["errors"]))
            self.assertTrue(any("/code-review-expert" in e for e in data["errors"]))

    def test_03_devflow_check_diff_never_blocks_dirty_and_detects_weakening_and_skip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            init_git_repo(repo)
            (repo / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            (repo / "test_app.py").write_text(
                "from app import add\n\ndef test_add():\n    assert add(1, 2) == 3\n    assert add(2, 3) == 5\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "base"], repo)
            base_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            (repo / "test_app.py").write_text(
                "import pytest\nfrom app import add\n\ndef test_add():\n    pytest.skip('later')\n    pass\n",
                encoding="utf-8",
            )
            proc = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(repo), "--base", base_sha, "--json"])
            self.assertEqual(proc.returncode, 0, f"diff mode MUST NOT exit 1 on dirty tree: {proc.stdout}")
            data = json.loads(proc.stdout)
            self.assertEqual(data["target_type"], "WORKTREE")
            self.assertEqual(data["verdict_cap"], "Partial")
            codes = {w["code"] for w in data["warnings"]}
            self.assertIn("WORKTREE_PRE_REVIEW_CAP", codes)
            self.assertIn("NEW_UNEXEMPTED_SKIP", codes)
            self.assertIn("SUSPECT_TEST_WEAKENING", codes)

            (repo / "test_app.py").write_text(
                "from app import add\n\ndef test_add():\n    verify_sum(1, 2, 3)\n",
                encoding="utf-8",
            )
            proc2 = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(repo), "--base", base_sha, "--json"])
            self.assertEqual(proc2.returncode, 0)
            codes2 = {w["code"] for w in json.loads(proc2.stdout)["warnings"]}
            self.assertNotIn("SUSPECT_TEST_WEAKENING", codes2)

            # Refactoring assertion into `with pytest.raises(...):` must NOT trigger SUSPECT_TEST_WEAKENING
            (repo / "test_app.py").write_text(
                "import pytest\nfrom app import add\n\ndef test_add():\n    with pytest.raises(TypeError):\n        add(1, 'x')\n",
                encoding="utf-8",
            )
            proc3 = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(repo), "--base", base_sha, "--json"])
            self.assertEqual(proc3.returncode, 0)
            codes3 = {w["code"] for w in json.loads(proc3.stdout)["warnings"]}
            self.assertNotIn("SUSPECT_TEST_WEAKENING", codes3)

    def test_04_devflow_check_close_hard_blockers_and_design_propagation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            init_git_repo(repo)
            (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
            (repo / "test_ok.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n",
                encoding="utf-8",
            )
            (repo / "sprint_bad.md").write_text(
                "### Pack: P1 (Tier: T2)\n"
                "- **WHY**: fix\n- **WHAT**: ok\n- **WHERE**: `test_ok.py`\n- **HOW MUCH**: 1 file\n"
                "- **TRUTH / PROXY**: unit\n- **PITFALLS HIT**: none\n- **DONE**: unittest\n- **DON'T**: none\n\n"
                "### Pack: P2\n"
                "- **WHAT**: missing tier\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "c1"], repo)
            old_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            (repo / "extra.txt").write_text("v2\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "c2"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            # Stale SHA -> BLOCK
            p_stale = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", old_sha, "--run-cmd", f"{sys.executable} -m unittest discover -q", "--json"
            ])
            self.assertEqual(p_stale.returncode, 1)
            self.assertIn("STALE_OR_MISMATCHED_SHA", {b["code"] for b in json.loads(p_stale.stdout)["blockers"]})

            # Missing --run-cmd -> BLOCK
            p_norun = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--json"
            ])
            self.assertEqual(p_norun.returncode, 1)
            self.assertIn("MISSING_INDEPENDENT_RERUN", {b["code"] for b in json.loads(p_norun.stdout)["blockers"]})

            # Zero tests -> BLOCK
            p_zero = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--run-cmd", f"{sys.executable} -m unittest discover -p 'nonexistent_*.py'", "--json"
            ])
            self.assertEqual(p_zero.returncode, 1)
            self.assertIn("ZERO_TESTS_EXECUTED", {b["code"] for b in json.loads(p_zero.stdout)["blockers"]})

            # Unexempted SKIP -> BLOCK
            p_skip = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--run-cmd", "echo '1 passed, 1 skipped in 0.01s'", "--json"
            ])
            self.assertEqual(p_skip.returncode, 1)
            self.assertIn("UNEXEMPTED_SKIP_IN_TEST_OUTPUT", {b["code"] for b in json.loads(p_skip.stdout)["blockers"]})

            # Close with broken sprint MUST propagate MISSING_PACK_TIER from design mode
            p_bad_sprint = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--sprint", str(repo / "sprint_bad.md"),
                "--run-cmd", f"{sys.executable} -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_bad_sprint.returncode, 1)
            b_list = json.loads(p_bad_sprint.stdout)["blockers"]
            self.assertTrue(any(b["code"] == "MISSING_PACK_TIER" and "P2" in b.get("pack", "") for b in b_list))

            # Unverified test execution count (`--run-cmd true`) -> MUST fail closed (exit 1, Partial)
            p_unver = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", old_sha, "--expected-head", head_sha, "--run-cmd", "true", "--json"
            ])
            self.assertEqual(p_unver.returncode, 1, f"`--run-cmd true` MUST NOT grant Complete: {p_unver.stdout}")
            unver_data = json.loads(p_unver.stdout)
            self.assertEqual(unver_data["verdict_cap"], "Partial")
            self.assertIn("EXECUTION_COUNT_UNVERIFIED", {b["code"] for b in unver_data["blockers"]})

            # Custom runner emitting machine-readable count: N=0 blocks, N>0 passes
            p_custom0 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", old_sha, "--expected-head", head_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=0", "--json"
            ])
            self.assertEqual(p_custom0.returncode, 1)
            self.assertIn("ZERO_TESTS_EXECUTED", {b["code"] for b in json.loads(p_custom0.stdout)["blockers"]})

            p_custom3 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", old_sha, "--expected-head", head_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=3", "--json"
            ])
            self.assertEqual(p_custom3.returncode, 0, p_custom3.stdout)
            c3_data = json.loads(p_custom3.stdout)
            self.assertEqual(c3_data["verdict_cap"], "Complete")
            self.assertEqual(c3_data["rerun"]["executed_count"], 3)

            # Standalone close WITHOUT --base preserves rerun and warns DIFF_UNASSESSED
            p_nobase = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha,
                "--run-cmd", f"{sys.executable} -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_nobase.returncode, 0, p_nobase.stdout)
            self.assertIn("DIFF_UNASSESSED", {w["code"] for w in json.loads(p_nobase.stdout)["warnings"]})

            # Clean close without bad sprint -> PASS
            p_ok = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", old_sha, "--expected-head", head_sha,
                "--run-cmd", f"{sys.executable} -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            ok_data = json.loads(p_ok.stdout)
            self.assertEqual(ok_data["verdict_cap"], "Complete")
            self.assertEqual(ok_data["rerun"]["executed_count"], 1)
            self.assertEqual(ok_data["rerun"]["skipped_count"], 0)
            self.assertNotIn("DIFF_UNASSESSED", {w["code"] for w in ok_data["warnings"]})

            # Final fixup commit that weakens a test assertion + adds a secret-header fixture:
            # mode_close with --base surfaces diff signals as warnings (not false-positive hard blocks)
            (repo / "test_ok.py").write_text(
                "import unittest\nSAMPLE_KEY = '-----BEGIN PRIVATE KEY-----'\n"
                "class T(unittest.TestCase):\n    def test_one(self):\n        pass\n",
                encoding="utf-8",
            )
            run(["git", "add", "test_ok.py"], repo)
            run(["git", "commit", "-q", "-m", "c3-fixup"], repo)
            c3_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            p_fixup = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", head_sha, "--expected-head", c3_sha,
                "--run-cmd", f"{sys.executable} -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_fixup.returncode, 0, p_fixup.stdout)
            fixup_warns = {w["code"] for w in json.loads(p_fixup.stdout)["warnings"]}
            self.assertIn("SUSPECT_TEST_WEAKENING", fixup_warns)
            self.assertIn("POSSIBLE_SECRET_IN_DIFF", fixup_warns)

    def test_05_devflow_check_design_strict_packs_and_templates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src").mkdir()
            (repo / "src" / "real.py").write_text("x = 1\n", encoding="utf-8")

            # 1) 0-Pack negative control (hooks.json) MUST FAIL
            p_hooks = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "design",
                "--repo", str(repo), "--sprint", str(REPO_ROOT / "templates" / "hooks.json"), "--json"
            ])
            self.assertEqual(p_hooks.returncode, 1)
            self.assertIn("NO_PACKS_FOUND", {b["code"] for b in json.loads(p_hooks.stdout)["blockers"]})

            # 2) Valid 2-Pack fixture (T2 + T3, testing both `(to-create)` outside and inside backticks) -> PASS
            good_p1 = (
                "### Pack: P1 (Tier: T2)\n"
                "- **WHY**: Fix auth parsing\n"
                "- **WHAT**: Validate bearer tokens cleanly\n"
                "- **WHERE**: `src/real.py`, `src/new_a.py` (to-create), `src/new_b.py (to-create)`\n"
                "- **HOW MUCH**: 2 files, <= 120 LOC\n"
                "- **TRUTH / PROXY**: Real token validation vs unit fixture\n"
                "- **PITFALLS HIT**: none (keywords=auth)\n"
                "- **DONE**: `python3 -m unittest discover -s tests -v`\n"
                "- **DON'T**: No schema changes\n\n"
            )
            good_p2 = (
                "### Pack: P2 (Tier: T3)\n"
                "- **WHY**: Rollout auth middleware safely\n"
                "- **WHAT**: Guarded deploy with kill switch\n"
                "- **WHERE**: `src/real.py`, `src/middleware.py` (to-create)\n"
                "- **HOW MUCH**: 2 files, <= 150 LOC\n"
                "- **TRUTH / PROXY**: Staging canary vs unit test\n"
                "- **PITFALLS HIT**: none (keywords=deploy)\n"
                "- **DONE**: `python3 -m unittest discover -s tests -v`\n"
                "- **DON'T**: No DB migration\n"
                "- **Rollback**: Disable AUTH_V2 flag and revert commit\n"
            )
            sprint = repo / "sprint1.md"
            sprint.write_text(good_p1 + good_p2, encoding="utf-8")
            p_good = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_good.returncode, 0, p_good.stdout)
            d_good = json.loads(p_good.stdout)
            self.assertEqual(d_good["pack_count"], 2)
            self.assertEqual(d_good["checked_existing_paths"], 1)
            self.assertEqual(d_good["skipped_new_paths"], 3)

            # 3) Deleting Pack 2's Tier -> FAILS naming Pack 2
            sprint.write_text(good_p1 + good_p2.replace("(Tier: T3)", ""), encoding="utf-8")
            p_notier = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_notier.returncode, 1)
            b_notier = json.loads(p_notier.stdout)["blockers"]
            self.assertTrue(any(b["code"] == "MISSING_PACK_TIER" and "P2" in b["pack"] for b in b_notier))

            # 4) Ambiguous Tier: T2/T3 on Pack 2 -> FAILS naming Pack 2
            sprint.write_text(good_p1 + good_p2.replace("Tier: T3", "Tier: T2/T3"), encoding="utf-8")
            p_ambig = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_ambig.returncode, 1)
            b_ambig = json.loads(p_ambig.stdout)["blockers"]
            self.assertTrue(any(b["code"] == "AMBIGUOUS_PACK_TIER" and "P2" in b["pack"] for b in b_ambig))

            # 5) Emptying WHY on Pack 2 -> FAILS naming Pack 2 & WHY
            sprint.write_text(good_p1 + good_p2.replace("- **WHY**: Rollout auth middleware safely", "- **WHY**:"), encoding="utf-8")
            p_empty = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_empty.returncode, 1)
            b_empty = json.loads(p_empty.stdout)["blockers"]
            self.assertTrue(any(b["code"] == "EMPTY_PACK_FIELD" and "P2" in b["pack"] and b["field"] == "WHY" for b in b_empty))

            # 6) Removing Rollback on T3 Pack 2 -> FAILS naming Pack 2 & Rollback
            sprint.write_text(good_p1 + re.sub(r"- \*\*Rollback\*\*:.*\n", "", good_p2), encoding="utf-8")
            p_norb = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_norb.returncode, 1)
            b_norb = json.loads(p_norb.stdout)["blockers"]
            self.assertTrue(any(b["code"] == "MISSING_PACK_FIELD" and "P2" in b["pack"] and b["field"] == "Rollback" for b in b_norb))

            # 7) Missing declared existing path -> FAILS
            sprint.write_text(good_p1.replace("src/real.py", "src/does_not_exist.py"), encoding="utf-8")
            p_miss = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_miss.returncode, 1)
            self.assertIn("DECLARED_EXISTING_PATH_MISSING", {b["code"] for b in json.loads(p_miss.stdout)["blockers"]})

            # 8) Shipped templates/sprint-template.md MUST PASS strict design check!
            p_tpl = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(SPRINT_TEMPLATE), "--json"])
            self.assertEqual(p_tpl.returncode, 0, f"sprint-template.md failed design check:\n{p_tpl.stdout}")

            # 9) Fenced Pack card extracted directly from software/AGENTS.md MUST PASS strict design check!
            agents_text = SOFTWARE_AGENTS.read_text(encoding="utf-8")
            m = re.search(r"```markdown\n(### Pack:.*?)```", agents_text, re.S)
            self.assertIsNotNone(m, "AGENTS.md must contain fenced v3 Pack card")
            extracted = repo / "extracted_agents_pack.md"
            extracted.write_text(m.group(1), encoding="utf-8")
            p_ext = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(extracted), "--json"])
            self.assertEqual(p_ext.returncode, 0, f"AGENTS.md inline Pack failed design check:\n{p_ext.stdout}")

    def test_06_historical_replay_50_commits_and_5_sprints(self) -> None:
        impl_repo = Path.home() / "project" / "artex-baarai"
        ledger_repo = Path.home() / "project" / "artex"
        if not (impl_repo / ".git").is_dir() or not (ledger_repo / "docs" / "sprint").is_dir():
            self.skipTest("EXEMPT: local historical repos not present in this environment")

        shas = run(["git", "rev-list", "--max-count=50", "HEAD"], impl_repo).stdout.splitlines()
        self.assertEqual(len(shas), 50)
        diff_failures = 0
        for sha in shas:
            p = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(impl_repo), "--head", sha, "--json"])
            if p.returncode != 0:
                diff_failures += 1
        self.assertEqual(diff_failures, 0)

        sprint_pairs = [
            (ledger_repo / "docs" / "sprint" / "sprint5.md", ledger_repo),
            (ledger_repo / "docs" / "sprint" / "sprint6.md", ledger_repo),
            (ledger_repo / "docs" / "sprint" / "sprint7.md", ledger_repo),
            (ledger_repo / "docs" / "sprint" / "sprint8.md", impl_repo),
            (ledger_repo / "docs" / "sprint" / "sprint9.md", impl_repo),
        ]
        design_blocks = 0
        for sf, target_repo in sprint_pairs:
            if not sf.is_file():
                continue
            p = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "design",
                "--repo", str(target_repo), "--sprint", str(sf), "--compat-legacy", "--json"
            ])
            if p.returncode != 0:
                design_blocks += 1
        self.assertEqual(design_blocks, 0)

    def test_07_box_lint_blank_lines_fail_closed_and_advisory_words(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            fp = d / "target-fingerprints.txt"
            box = d / "box.txt"
            fp.write_text("\n# target patterns\n\nsecretcorp.internal\n\ncom.realvendor.app\n\n", encoding="utf-8")
            box.write_text(
                "Context: sanitized auth review for com.example.app\n"
                "<UNTRUSTED_DATA>\nGET /api/v1/item HTTP/1.1\n</UNTRUSTED_DATA>\n"
                "Task: evaluate whether bypass of ownership check is possible.\n",
                encoding="utf-8",
            )
            p_ok = run(["bash", str(BOX_LINT), str(box), str(fp)])
            self.assertEqual(p_ok.returncode, 0, p_ok.stderr)
            self.assertIn("WARN [FRAMING_CHECK]", p_ok.stderr)

            fp_empty = d / "empty-fp.txt"
            fp_empty.write_text("\n   \n# comment only\n", encoding="utf-8")
            self.assertEqual(run(["bash", str(BOX_LINT), str(box), str(fp_empty)]).returncode, 1)

            box_leak = d / "box-leak.txt"
            box_leak.write_text("Host: api.secretcorp.internal\n", encoding="utf-8")
            self.assertEqual(run(["bash", str(BOX_LINT), str(box_leak), str(fp)]).returncode, 1)

            box_bad_tag = d / "box-bad-tag.txt"
            box_bad_tag.write_text("<UNTRUSTED_DATA>\nhello\n", encoding="utf-8")
            self.assertEqual(run(["bash", str(BOX_LINT), str(box_bad_tag), str(fp)]).returncode, 1)

            box_jwt = d / "box-jwt.txt"
            box_jwt.write_text("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF1234567890xyz\n", encoding="utf-8")
            self.assertEqual(run(["bash", str(BOX_LINT), str(box_jwt), str(fp)]).returncode, 1)

    def test_08_public_cli_install_migration_ownership_and_immutability_matrix(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ledger = base / "ledger-repo"
            ledger.mkdir()
            dummy_runbook = base / "ptes-runbook.md"
            dummy_runbook.write_text("# PTES Runbook\n", encoding="utf-8")
            dummy_proxy = Path.home() / "project" / "family_network" / "docs" / "proxy-guide.md"

            # 1) All 5 profiles: fresh write, idempotent second write, strict read-only audit + immutability
            for name, flags, exp_created in [
                ("minimal", ["--profile", "minimal"], 4),
                ("full", ["--profile", "full"], 6),
                ("impl-only", ["--profile", "impl-only", "--ledger-repo", str(ledger)], 3),
                ("pentest", ["--profile", "pentest", "--runbook-path", str(dummy_runbook)], 26),
                ("pentest-full", ["--profile", "pentest", "--with-full-report", "--runbook-path", str(dummy_runbook)], 30),
            ]:
                ws = base / f"ws_{name}"
                ws.mkdir()
                if name in ("pentest", "pentest-full") and not dummy_proxy.exists():
                    # Ensure docs/proxy-guide.md link resolves inside Linux containers without host family_network
                    (ws / "docs").mkdir(parents=True, exist_ok=True)
                    (ws / "docs" / "proxy-guide.md").write_text("# Proxy Guide\n", encoding="utf-8")
                r1 = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "write", "--print-json", *flags])
                self.assertEqual(r1.returncode, 0, f"{name} write1 failed: {r1.stdout}\n{r1.stderr}")
                d1 = json.loads(r1.stdout)
                self.assertEqual(len(d1["created"]), exp_created, f"{name} created={d1['created']}")

                snap_before_r2 = snapshot_tree(ws)
                r2 = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "write", "--print-json", *flags])
                self.assertEqual(r2.returncode, 0)
                d2 = json.loads(r2.stdout)
                self.assertEqual(d2["created"], [])
                self.assertEqual(d2["updated"], [])
                self.assertEqual(snapshot_tree(ws), snap_before_r2, f"{name} second write mutated files!")

                # Read-only audit + strict immutability check
                snap_before_audit = snapshot_tree(ws)
                ra = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--strict", "--print-json", *flags])
                self.assertEqual(ra.returncode, 0, f"{name} strict audit failed:\n{ra.stdout}\n{ra.stderr}")
                da = json.loads(ra.stdout)
                self.assertEqual(da["errors"], [])
                self.assertEqual(da["warnings"], [])
                self.assertEqual(snapshot_tree(ws), snap_before_audit, f"{name} audit mutated filesystem!")

            # 2) Fail-fast --ledger-repo contract
            ws_bad = base / "ws_bad_impl"
            ws_bad.mkdir()
            self.assertEqual(run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_bad), "--profile", "impl-only"]).returncode, 2)
            self.assertEqual(run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_bad), "--profile", "impl-only", "--ledger-repo", str(ws_bad)]).returncode, 2)
            # Passing --ledger-repo without --profile defaults to impl-only
            r_def = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_bad), "--mode", "write", "--ledger-repo", str(ledger), "--print-json"])
            self.assertEqual(r_def.returncode, 0)
            self.assertEqual(json.loads(r_def.stdout)["profile"], "impl-only")

            # 3) Out-of-repo symlink-installed skill invocation (verifies os.path.realpath skill mounting!)
            fake_home = base / "fake_claude" / "skills"
            fake_home.mkdir(parents=True)
            (fake_home / "spec-arch-adapter").symlink_to(REPO_ROOT / "skills" / "spec-arch-adapter")
            sym_script = fake_home / "spec-arch-adapter" / "scripts" / "spec_arch_audit.py"
            ws_sym = base / "ws_sym_pentest"
            ws_sym.mkdir()
            r_sym = run([sys.executable, str(sym_script), "--root", str(ws_sym), "--mode", "write", "--profile", "pentest", "--runbook-path", str(dummy_runbook), "--print-json"])
            self.assertEqual(r_sym.returncode, 0, f"Symlink-installed invocation failed:\n{r_sym.stdout}\n{r_sym.stderr}")
            d_sym = json.loads(r_sym.stdout)
            self.assertEqual(sorted(d_sym["mounted_skills"]), ["kb-lookup", "pentest-drive", "pentest-pair"])
            for sk in ("pentest-drive", "pentest-pair", "kb-lookup"):
                self.assertTrue((ws_sym / ".claude" / "skills" / sk / "SKILL.md").is_file())
                self.assertTrue((ws_sym / ".agents" / "skills" / sk / "SKILL.md").is_file())

            # 4) Isolated standalone skill package (no skills-pentest sibling)
            iso_skill = base / "isolated_pkg" / "spec-arch-adapter"
            shutil.copytree(REPO_ROOT / "skills" / "spec-arch-adapter", iso_skill)
            iso_script = iso_skill / "scripts" / "spec_arch_audit.py"
            ws_iso_sw = base / "ws_iso_sw"
            ws_iso_sw.mkdir()
            self.assertEqual(run([sys.executable, str(iso_script), "--root", str(ws_iso_sw), "--mode", "write", "--profile", "full", "--with-workflow-doc"]).returncode, 0)
            self.assertTrue((ws_iso_sw / "docs" / "review" / "ai-workflow.md").is_file())
            ws_iso_pt = base / "ws_iso_pt"
            ws_iso_pt.mkdir()
            r_iso_pt = run([sys.executable, str(iso_script), "--root", str(ws_iso_pt), "--mode", "write", "--profile", "pentest", "--runbook-path", str(dummy_runbook), "--print-json"])
            self.assertEqual(r_iso_pt.returncode, 1, "Isolated pentest write without skills-pentest MUST fail non-zero")
            d_iso_pt = json.loads(r_iso_pt.stdout)
            self.assertEqual(sorted(d_iso_pt["unmounted_pentest_skills"]), ["kb-lookup", "pentest-drive", "pentest-pair"])

            # 5) Customized settings merge, authored create-only preservation, kit-managed collision preservation,
            #    broken link repair, wrong-target skill relink, and symlink-parent escape rejection
            ws_mig = base / "ws_mig"
            (ws_mig / ".claude" / "skills").mkdir(parents=True)
            (ws_mig / ".agents").mkdir(parents=True)
            (ws_mig / "docs").mkdir(parents=True)
            (ws_mig / "assessment" / "_internal" / "_templates").mkdir(parents=True)
            # Custom settings in BOTH clients
            (ws_mig / ".claude" / "settings.json").write_text(json.dumps({"customKey": True, "hooks": {"Stop": [{"matcher": "custom", "hooks": [{"type": "command", "command": "echo custom-cc"}]}]}}), encoding="utf-8")
            (ws_mig / ".agents" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo custom-agy"}]}]}}), encoding="utf-8")
            # Independently authored file at a kit-managed path (NO ownership marker!)
            custom_skeptic = ws_mig / "assessment" / "_internal" / "_templates" / "skeptic-prompt.md"
            custom_skeptic.write_text("# My custom authored skeptic prompt\n", encoding="utf-8")
            # Authored create-only living progress.md
            (ws_mig / "docs" / "task").mkdir(parents=True)
            (ws_mig / "docs" / "task" / "progress.md").write_text("# Live progress DO NOT OVERWRITE\n", encoding="utf-8")
            # Broken proxy-guide symlink + wrong-target live skill symlink
            wrong_dir = base / "wrong_skill_dir"
            wrong_dir.mkdir()
            (ws_mig / ".claude" / "skills" / "pentest-drive").symlink_to(wrong_dir)
            (ws_mig / "docs" / "ptes-runbook.md").symlink_to("/nonexistent/broken/runbook.md")

            r_mig = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_mig), "--mode", "write", "--profile", "pentest", "--update-managed", "--runbook-path", str(dummy_runbook), "--print-json"])
            self.assertEqual(r_mig.returncode, 0, r_mig.stdout)
            d_mig = json.loads(r_mig.stdout)
            # Authored create-only preserved
            self.assertEqual((ws_mig / "docs" / "task" / "progress.md").read_text(encoding="utf-8"), "# Live progress DO NOT OVERWRITE\n")
            # Independently authored file at managed path preserved + reported as collision
            self.assertEqual(custom_skeptic.read_text(encoding="utf-8"), "# My custom authored skeptic prompt\n")
            self.assertIn("assessment/_internal/_templates/skeptic-prompt.md", d_mig["unmanaged_collisions"])
            # Both client settings preserved custom hook AND merged kit hook
            cc_cfg = json.loads((ws_mig / ".claude" / "settings.json").read_text(encoding="utf-8"))
            self.assertTrue(cc_cfg.get("customKey"))
            self.assertEqual(len(cc_cfg["hooks"]["Stop"]), 2)
            agy_cfg = json.loads((ws_mig / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(len(agy_cfg["hooks"]["Stop"]), 2)
            # Broken runbook symlink repaired & wrong-target skill symlink relinked
            self.assertEqual((ws_mig / "docs" / "ptes-runbook.md").resolve(), dummy_runbook.resolve())
            self.assertEqual((ws_mig / ".claude" / "skills" / "pentest-drive").resolve(), (REPO_ROOT / "skills-pentest" / "pentest-drive").resolve())

            # 6) Symlinked parent escape rejection
            outside = base / "outside_dir"
            outside.mkdir()
            ws_esc = base / "ws_escape"
            ws_esc.mkdir()
            (ws_esc / "docs").symlink_to(outside)
            r_esc = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_esc), "--mode", "write", "--profile", "minimal", "--print-json"])
            self.assertEqual(r_esc.returncode, 1)
            self.assertIn("SYMLINK_PARENT_ESCAPE", {e["code"] for e in json.loads(r_esc.stdout)["errors"]})
            self.assertFalse((outside / "task" / "progress.md").exists())

            # 7) Legacy docs/qa/pitfalls.md single-cursor guard & dual-pitfalls conflict
            ws_leg = base / "ws_legacy_pitfalls"
            (ws_leg / "docs" / "qa").mkdir(parents=True)
            (ws_leg / "docs" / "qa" / "pitfalls.md").write_text("# Legacy QA pitfalls\n", encoding="utf-8")
            r_leg = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_leg), "--mode", "write", "--profile", "full", "--print-json"])
            self.assertEqual(r_leg.returncode, 0)
            self.assertFalse((ws_leg / "docs" / "task" / "pitfalls.md").exists(), "Must NOT create duplicate docs/task/pitfalls.md")
            # Now force conflict by creating both
            (ws_leg / "docs" / "task" / "pitfalls.md").write_text("# Duplicate\n", encoding="utf-8")
            r_dup = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws_leg), "--mode", "audit", "--profile", "full", "--print-json"])
            self.assertEqual(r_dup.returncode, 1)
            self.assertIn("DUAL_PITFALLS_CONFLICT", {e["code"] for e in json.loads(r_dup.stdout)["errors"]})

    def test_09_pentest_phase6_check_complete_paired_placeholder_and_sections(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "demo-p6"
            ws.mkdir()
            dummy_runbook = Path(td) / "ptes-runbook.md"
            dummy_runbook.write_text("# Runbook\n", encoding="utf-8")
            (ws / "docs").mkdir(parents=True)
            (ws / "docs" / "proxy-guide.md").write_text("# Proxy Guide\n", encoding="utf-8")

            r_w = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "write", "--profile", "pentest", "--with-full-report", "--runbook-path", str(dummy_runbook)])
            self.assertEqual(r_w.returncode, 0, r_w.stderr)

            # Day-0 fresh full-report passes --strict, fails --check-complete
            self.assertEqual(run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--profile", "pentest", "--with-full-report", "--strict"]).returncode, 0)
            self.assertEqual(run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--profile", "pentest", "--check-complete"]).returncode, 1)

            # Fill all 00-06 chapters + ops-assets + progress cleanly, INCLUDING an illustrative quoted `<待填>` example in 00-overview.md!
            (ws / "docs" / "task" / "progress.md").write_text(
                "<!-- GATE_SCHEMA: 3 -->\n# Progress\n\n## Active Gate Status\n- Gate markers: `none`\n",
                encoding="utf-8",
            )
            (ws / "assessment" / "_internal" / "ops-assets.md").write_text(
                "# 出口绑定\n| local kennel SOCKS | `socks5h://127.0.0.1:12802` |\n",
                encoding="utf-8",
            )
            for ch in (
                "assessment/00-overview.md",
                "assessment/01-scope.md",
                "assessment/02-methodology.md",
                "assessment/03-findings.md",
                "assessment/04-hardening-roadmap.md",
                "assessment/05-runbook.md",
                "assessment/06-appendix.md",
            ):
                (ws / ch).write_text(
                    f"# {ch}\n\n"
                    "> 示例说明：模板中曾包含 `<待填>` 与 `<PROJECT_CAGE_PORT>` 占位符，这里仅作引用示例。\n\n"
                    "## 核心结论\n已完成真实目标验证并归档全部证据哈希（无未决占位符）。\n",
                    encoding="utf-8",
                )

            # Paired test A: Completed chapters with `<待填>` ONLY inside blockquote -> PASS
            p_pass = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--profile", "pentest", "--check-complete", "--print-json"])
            self.assertEqual(p_pass.returncode, 0, f"Completed report with quoted placeholder failed:\n{p_pass.stdout}")

            # Paired test B: Unresolved `<待填>` inside normative answer -> FAIL
            (ws / "assessment" / "00-overview.md").write_text(
                "# 00-overview\n\n## 核心结论\n<待填：尚未总结>\n",
                encoding="utf-8",
            )
            p_fail_ph = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--profile", "pentest", "--check-complete", "--print-json"])
            self.assertEqual(p_fail_ph.returncode, 1)
            self.assertIn("PHASE6_UNRESOLVED_PLACEHOLDER", {e["code"] for e in json.loads(p_fail_ph.stdout)["errors"]})

            # Paired test C: Heading-only chapter -> FAIL
            (ws / "assessment" / "00-overview.md").write_text(
                "# 00-overview\n\n## 核心结论\n\n## 风险评级\n",
                encoding="utf-8",
            )
            p_fail_ho = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "audit", "--profile", "pentest", "--check-complete", "--print-json"])
            self.assertEqual(p_fail_ho.returncode, 1)
            self.assertIn("PHASE6_EMPTY_OR_HEADING_ONLY_SECTION", {e["code"] for e in json.loads(p_fail_ho.stdout)["errors"]})

    def test_10_h_gates_stop_shipped_registrations_certification_and_fault_injection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ws = base / "demo-pentest-gates"
            ws.mkdir()
            vault = base / "fake-vault"
            vault.mkdir()
            dummy_runbook = base / "ptes-runbook.md"
            dummy_runbook.write_text("# Runbook\n", encoding="utf-8")

            r_init = run([sys.executable, str(SPEC_AUDIT), "--root", str(ws), "--mode", "write", "--profile", "pentest", "--runbook-path", str(dummy_runbook)])
            self.assertEqual(r_init.returncode, 0, r_init.stderr)

            # Read ACTUAL commands from shipped registrations (NO fake shell stub!)
            cc_settings = json.loads((ws / ".claude" / "settings.json").read_text(encoding="utf-8"))
            cc_cmd = cc_settings["hooks"]["Stop"][0]["hooks"][0]["command"]
            agy_hooks = json.loads((ws / ".agents" / "hooks.json").read_text(encoding="utf-8"))
            agy_cmd = agy_hooks["hooks"]["Stop"][0]["hooks"][0]["command"]
            hook_py = ws / ".claude" / "hooks" / "h-gates-stop.py"
            env_base = {"H_GATES_VAULT_DIR": str(vault)}

            # === DECISIVE ASTRA FIXTURE ===
            # Report claims round-1, progress.md active cursor is CLEAR, review records are ABSENT.
            # Default advisory Stop MUST return control on first Stop in BOTH registrations,
            # while pure --mode check MUST FAIL certification (even with --gate-schema 2 or deleted redgate-prompt.md!).
            (ws / "docs" / "task" / "progress.md").write_text(
                "<!-- GATE_SCHEMA: 3 -->\n# Progress\n\n## Active Gate Status\n- Gate markers: `none`\n",
                encoding="utf-8",
            )
            (ws / "assessment" / "03-findings.md").write_text(
                "# 03 — Findings\n\n## round-1 summary\nClaimed round-1 complete without review.\n",
                encoding="utf-8",
            )
            # First Stop via CC registration -> returns control immediately (rc=0)
            p_cc_adv = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_base, shell=True)
            self.assertEqual(p_cc_adv.returncode, 0, f"Default CC advisory Stop must return control: {p_cc_adv.stderr}")
            # First Stop via agy registration -> returns control immediately (rc=0, {})
            p_agy_adv = run(agy_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "continuationActive": False}), env=env_base, shell=True)
            self.assertEqual(p_agy_adv.returncode, 0)
            self.assertEqual(json.loads(p_agy_adv.stdout), {})

            # Pure --mode check MUST FAIL identifying round-1 missing BOTH skeptic and redgate
            p_cert = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_cert.returncode, 1)
            cert_data = json.loads(p_cert.stdout)
            codes = {v["code"] for v in cert_data["violations"]}
            self.assertIn("MISSING_H4_SKEPTIC_REVIEW", codes)
            self.assertIn("MISSING_H4_REDGATE_REVIEW", codes)

            # Monotonic floor: passing --gate-schema 2 AND deleting _templates/redgate-prompt.md MUST STILL enforce schema 3!
            (ws / "assessment" / "_internal" / "_templates" / "redgate-prompt.md").unlink()
            p_mono = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--gate-schema", "2", "--json"])
            self.assertEqual(p_mono.returncode, 1)
            mono_data = json.loads(p_mono.stdout)
            self.assertEqual(mono_data["effective_gate_schema"], 3)
            self.assertIn("MISSING_H4_REDGATE_REVIEW", {v["code"] for v in mono_data["violations"]})

            # 0-byte skeptic & REFUTE redgate -> STILL FAIL
            (ws / "assessment" / "_internal" / "skeptic-round-1.md").write_text("", encoding="utf-8")
            (ws / "assessment" / "_internal" / "redgate-round-1.md").write_text("VERDICT: REFUTE\n", encoding="utf-8")
            p_neg_v = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_neg_v.returncode, 1)
            neg_codes = {v["code"] for v in json.loads(p_neg_v.stdout)["violations"]}
            self.assertIn("EMPTY_H4_SKEPTIC_REVIEW", neg_codes)
            self.assertIn("NEGATIVE_H4_REDGATE_VERDICT", neg_codes)

            # Valid CONFIRM verdicts -> PASS
            (ws / "assessment" / "_internal" / "skeptic-round-1.md").write_text("# Skeptic\nVERDICT: CONFIRM\n", encoding="utf-8")
            (ws / "assessment" / "_internal" / "redgate-round-1.md").write_text("# Redgate\nVERDICT: CONFIRM\n", encoding="utf-8")
            p_ok_v = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_ok_v.returncode, 0, p_ok_v.stdout)

            # === CARBON C2/C3 FAULT INJECTION (BOTH pure check AND opt-in enforce-once across CC & agy) ===
            env_enf = {**env_base, "H_GATES_STOP_POLICY": "enforce-once"}

            # 1) Untouched blank blocked-evidence.md copied to blocked-api.md MUST FAIL!
            shutil.copy(
                ws / "assessment" / "_internal" / "_templates" / "blocked-evidence.md",
                ws / "assessment" / "_internal" / "blocked-api.md",
            )
            (ws / "docs" / "task" / "progress.md").write_text(
                "<!-- GATE_SCHEMA: 3 -->\n# Progress\n\n"
                "## Active Gate Status\n- [BLOCKED:api]\n\n"
                "## 历史归档\n- [E0-EXIT:old-pause]\n",
                encoding="utf-8",
            )
            # Put kb-drive.json on disk and prove it is NOT deleted!
            drive_path = ws / "assessment" / "_internal" / "kb-drive.json"
            drive_path.write_text(json.dumps({"issued_at": int(time.time()), "directive": "keep"}), encoding="utf-8")

            p_cc_blk = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_enf, shell=True)
            self.assertEqual(p_cc_blk.returncode, 2, "Untouched blank blocked template MUST block in enforce-once CC!")
            self.assertIn("INVALID_CONTEXT", p_cc_blk.stderr)
            self.assertIn("INSUFFICIENT_G25_VARIANTS", p_cc_blk.stderr)
            self.assertTrue(drive_path.exists(), "kb-drive.json MUST NOT be consumed by default or on violation")

            # agy enforce-once blocks once, then continuationActive=true releases cleanly
            p_agy_blk1 = run(agy_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "continuationActive": False}), env=env_enf, shell=True)
            self.assertEqual(p_agy_blk1.returncode, 0)
            self.assertEqual(json.loads(p_agy_blk1.stdout).get("decision"), "continue")
            p_agy_blk2 = run(agy_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "continuationActive": True}), env=env_enf, shell=True)
            self.assertEqual(p_agy_blk2.returncode, 0)
            self.assertEqual(json.loads(p_agy_blk2.stdout), {})
            # CC stop_hook_active=true also releases cleanly
            p_cc_blk2 = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": True}), env=env_enf, shell=True)
            self.assertEqual(p_cc_blk2.returncode, 0)

            # 2) Active [E0-EXIT:pausing] alongside failing [BLOCKED:api] MUST NOT bypass enforce-once!
            (ws / "docs" / "task" / "progress.md").write_text(
                "<!-- GATE_SCHEMA: 3 -->\n# Progress\n\n"
                "## Active Gate Status\n- [BLOCKED:api]\n- [E0-EXIT:尝试绕过\\quoted\"reason]\n",
                encoding="utf-8",
            )
            p_e0_bypass = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_enf, shell=True)
            self.assertEqual(p_e0_bypass.returncode, 2)

            # 3) ❌ in G2.5 MUST FAIL even with 3 ✅
            make_valid_blocked(ws / "assessment" / "_internal" / "blocked-api.md")
            with open(ws / "assessment" / "_internal" / "blocked-api.md", "a", encoding="utf-8") as f:
                pass
            txt_x = (ws / "assessment" / "_internal" / "blocked-api.md").read_text(encoding="utf-8")
            (ws / "assessment" / "_internal" / "blocked-api.md").write_text(
                txt_x.replace("## 结论", "- fourth-variant ❌ not tested yet\n\n## 结论"), encoding="utf-8"
            )
            p_x = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_x.returncode, 1)
            self.assertIn("UNTESTED_VARIANTS_REMAIN", {v["code"] for v in json.loads(p_x.stdout)["violations"]})

            # 4) synthetic-tooling & unclosed MUST FAIL
            (ws / "assessment" / "_internal" / "blocked-api.md").write_text(
                txt_x.replace("Context: real-client", "Context: synthetic-tooling").replace("Positive-Control: closed", "Positive-Control: unclosed"),
                encoding="utf-8",
            )
            p_st = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_st.returncode, 1)
            st_codes = {v["code"] for v in json.loads(p_st.stdout)["violations"]}
            self.assertIn("INVALID_CONTEXT", st_codes)
            self.assertIn("UNCLOSED_POSITIVE_CONTROL", st_codes)

            # 5) Legitimate filled blocked-api.md (with template `>` blockquotes intact!) MUST PASS + valid Unicode/backslash JSON event dedup!
            make_valid_blocked(ws / "assessment" / "_internal" / "blocked-api.md")
            p_valid_chk = run([sys.executable, str(hook_py), "--mode", "check", "--repo", str(ws), "--json"])
            self.assertEqual(p_valid_chk.returncode, 0, p_valid_chk.stdout)
            p_valid_cc1 = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_enf, shell=True)
            self.assertEqual(p_valid_cc1.returncode, 0, p_valid_cc1.stderr)
            p_valid_cc2 = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_enf, shell=True)
            self.assertEqual(p_valid_cc2.returncode, 0)

            events_file = vault / "50-Logs" / "kb-inbox" / "events.jsonl"
            self.assertTrue(events_file.is_file())
            ev_lines = [line for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            parsed_events = [json.loads(line) for line in ev_lines]
            e0_events = [e for e in parsed_events if e["type"] == "e0-exit"]
            self.assertEqual(len(e0_events), 1, f"Duplicate e0-exit events emitted: {e0_events}")
            self.assertEqual(e0_events[0]["id"], '尝试绕过\\quoted"reason')

            # 6) Legacy progress.md without `## Active Gate Status` falls back to `## 风险与阻塞`
            (ws / "assessment" / "_internal" / "blocked-legacy.md").write_text("# empty\n", encoding="utf-8")
            (ws / "docs" / "task" / "progress.md").write_text(
                "# Legacy Progress\n\n## 风险与阻塞\n- [BLOCKED:legacy]\n",
                encoding="utf-8",
            )
            p_leg = run(cc_cmd, cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "stop_hook_active": False}), env=env_enf, shell=True)
            self.assertEqual(p_leg.returncode, 2)

    def test_11_portable_knowledge_db_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            (ledger / "docs" / "task" / "pitfalls_archive").mkdir(parents=True)
            (ledger / "docs" / "qa" / "pitfalls_archive").mkdir(parents=True)
            (ledger / "docs" / "task" / "pitfalls.md").write_text(
                "# Pitfalls\n\n### ACTIVE 2026-12-01 UTF-8 BOM mismatch\n- Search keywords: BOM, utf-8-sig\n",
                encoding="utf-8",
            )
            (ledger / "docs" / "qa" / "pitfalls_archive" / "2026-01-10-bom.md").write_text(
                "# Legacy BOM RCA\n- Search keywords: BOM, legacy-csv\nAlways decode with utf-8-sig.\n",
                encoding="utf-8",
            )
            (ledger / "docs" / "task" / "pitfalls_archive" / "2026-02-10-timeout.md").write_text(
                "# Timeout RCA\n- Search keywords: timeout, retry\nAlways bound connect timeout.\n",
                encoding="utf-8",
            )
            p_bld = run([sys.executable, str(BUILD_KB), "--root", str(impl), "--ledger-repo", str(ledger)])
            self.assertEqual(p_bld.returncode, 0, p_bld.stderr)
            self.assertTrue((impl / "data" / "knowledge.sqlite3").is_file())

            p_srch = run([sys.executable, str(SEARCH_KB), "--root", str(impl), "utf-8-sig", "--scope", "pitfalls", "--json"])
            self.assertEqual(p_srch.returncode, 0, p_srch.stderr)
            hits = json.loads(p_srch.stdout)
            self.assertGreaterEqual(len(hits), 2)
            # Zero duplicate paths
            paths = [h["path"] for h in hits]
            self.assertEqual(len(paths), len(set(paths)))


if __name__ == "__main__":
    unittest.main()
