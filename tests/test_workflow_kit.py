#!/usr/bin/env python3
"""
Tier A deterministic regression suite for ai-workflow-kit v3.
Covers: skill_doctor contracts & fault injection, devflow_check (design/diff/close) mutations,
50-commit + 5-sprint historical replay, box-lint blank-line/fail-closed regressions,
agy Stop hook anti-loop adapter, and spec_arch_audit broken-symlink repair.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DOCTOR = REPO_ROOT / "scripts" / "skill_doctor.py"
DEVFLOW_CHECK = REPO_ROOT / "skills" / "sprint-close-auditor" / "scripts" / "devflow_check.py"
BOX_LINT = REPO_ROOT / "skills-pentest" / "pentest-pair" / "scripts" / "box-lint.sh"
AGY_ADAPTER = REPO_ROOT / "scripts" / "h-gates-agy-adapter.py"
SPEC_AUDIT = REPO_ROOT / "skills" / "spec-arch-adapter" / "scripts" / "spec_arch_audit.py"


def run(cmd: list[str], cwd: Path | None = None, stdin_text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        input=stdin_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def init_git_repo(d: Path) -> None:
    run(["git", "init", "-q"], d)
    run(["git", "config", "user.email", "test@example.com"], d)
    run(["git", "config", "user.name", "Test"], d)


class TestWorkflowKitTierA(unittest.TestCase):
    def test_01_skill_doctor_installed_pass(self) -> None:
        proc = run(["python3", str(SKILL_DOCTOR), "--check-installed", "--json"])
        self.assertEqual(proc.returncode, 0, f"skill_doctor failed:\n{proc.stdout}\n{proc.stderr}")
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertEqual(data["global_skill_count"], 8)
        self.assertEqual(data["pentest_skill_count"], 3)
        self.assertLessEqual(data["global_frontmatter_bytes"], 3800)

    def test_02_skill_doctor_catches_missing_reference_fault(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_repo = Path(td) / "kit"
            shutil.copytree(REPO_ROOT, copy_repo, ignore=shutil.ignore_patterns(".git"))
            (copy_repo / "skills" / "cross-review-gate" / "references" / "gate-panel.md").unlink()
            proc = run(["python3", str(SKILL_DOCTOR), "--repo", str(copy_repo), "--json"])
            self.assertEqual(proc.returncode, 1)
            data = json.loads(proc.stdout)
            self.assertFalse(data["ok"])
            self.assertTrue(any("gate-panel.md" in e for e in data["errors"]))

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

            # Mutate test file: delete assertion without replacement + add skip (dirty worktree)
            (repo / "test_app.py").write_text(
                "import pytest\nfrom app import add\n\ndef test_add():\n    pytest.skip('later')\n    pass\n",
                encoding="utf-8",
            )
            proc = run(["python3", str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(repo), "--base", base_sha, "--json"])
            self.assertEqual(proc.returncode, 0, f"diff mode MUST NOT exit 1 on dirty tree: {proc.stdout}")
            data = json.loads(proc.stdout)
            self.assertEqual(data["target_type"], "WORKTREE")
            self.assertEqual(data["verdict_cap"], "Partial")
            codes = {w["code"] for w in data["warnings"]}
            self.assertIn("WORKTREE_PRE_REVIEW_CAP", codes)
            self.assertIn("NEW_UNEXEMPTED_SKIP", codes)
            self.assertIn("SUSPECT_TEST_WEAKENING", codes)

            # Refactoring assertion into a helper call should NOT trigger SUSPECT_TEST_WEAKENING
            (repo / "test_app.py").write_text(
                "from app import add\n\ndef test_add():\n    verify_sum(1, 2, 3)\n",
                encoding="utf-8",
            )
            proc2 = run(["python3", str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(repo), "--base", base_sha, "--json"])
            self.assertEqual(proc2.returncode, 0)
            codes2 = {w["code"] for w in json.loads(proc2.stdout)["warnings"]}
            self.assertNotIn("SUSPECT_TEST_WEAKENING", codes2)

    def test_04_devflow_check_close_hard_blockers_and_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            init_git_repo(repo)
            (repo / ".gitignore").write_text("__pycache__/\n*.pyc\n", encoding="utf-8")
            (repo / "test_ok.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "c1"], repo)
            old_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            (repo / "extra.txt").write_text("v2\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "c2"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            # 1) Stale SHA -> BLOCK (exit 1)
            p_stale = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", old_sha, "--run-cmd", "python3 -m unittest discover -q", "--json"
            ])
            self.assertEqual(p_stale.returncode, 1)
            self.assertIn("STALE_OR_MISMATCHED_SHA", {b["code"] for b in json.loads(p_stale.stdout)["blockers"]})

            # 2) Missing --run-cmd -> BLOCK (exit 1)
            p_norun = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--json"
            ])
            self.assertEqual(p_norun.returncode, 1)
            self.assertIn("MISSING_INDEPENDENT_RERUN", {b["code"] for b in json.loads(p_norun.stdout)["blockers"]})

            # 3) Zero tests executed -> BLOCK (exit 1)
            p_zero = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--run-cmd", "python3 -m unittest discover -p 'nonexistent_*.py'", "--json"
            ])
            self.assertEqual(p_zero.returncode, 1)
            self.assertIn("ZERO_TESTS_EXECUTED", {b["code"] for b in json.loads(p_zero.stdout)["blockers"]})

            # 4) Unexempted SKIP -> BLOCK (exit 1)
            p_skip = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--run-cmd", "echo '1 passed, 1 skipped in 0.01s'", "--json"
            ])
            self.assertEqual(p_skip.returncode, 1)
            self.assertIn("UNEXEMPTED_SKIP_IN_TEST_OUTPUT", {b["code"] for b in json.loads(p_skip.stdout)["blockers"]})

            # 5) Dirty worktree -> BLOCK (exit 1)
            (repo / "dirty.tmp").write_text("dirty\n", encoding="utf-8")
            p_dirty = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--run-cmd", "python3 -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_dirty.returncode, 1)
            self.assertIn("DIRTY_WORKTREE", {b["code"] for b in json.loads(p_dirty.stdout)["blockers"]})
            (repo / "dirty.tmp").unlink()

            # 6) Clean tree + matching SHA + real passing 0-SKIP tests -> PASS (exit 0)
            p_ok = run([
                "python3", str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--base", old_sha, "--expected-head", head_sha,
                "--run-cmd", "python3 -m unittest discover -v", "--json"
            ])
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            ok_data = json.loads(p_ok.stdout)
            self.assertEqual(ok_data["verdict_cap"], "Complete")
            self.assertEqual(ok_data["rerun"]["executed_count"], 1)
            self.assertEqual(ok_data["rerun"]["skipped_count"], 0)

    def test_05_devflow_check_design_skips_to_create_and_flags_missing_existing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src").mkdir()
            (repo / "src" / "real.py").write_text("x = 1\n", encoding="utf-8")
            sprint = repo / "sprint1.md"
            sprint.write_text(
                "### Pack: P1\n"
                "- **WHERE**: `src/real.py`, `src/new_file.py` (to-create)\n"
                "- **DONE**: `pytest tests/test_new.py`\n"
                "- **Rollback**: git revert\n",
                encoding="utf-8",
            )
            p1 = run(["python3", str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p1.returncode, 0, p1.stdout)
            d1 = json.loads(p1.stdout)
            self.assertEqual(d1["checked_existing_paths"], 1)
            self.assertEqual(d1["skipped_new_paths"], 1)

            sprint.write_text(
                "### Pack: P1\n- **WHERE**: `src/does_not_exist.py`\n- **DONE**: `pytest`\n",
                encoding="utf-8",
            )
            p2 = run(["python3", str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p2.returncode, 1)
            self.assertIn("DECLARED_EXISTING_PATH_MISSING", {b["code"] for b in json.loads(p2.stdout)["blockers"]})

    def test_06_historical_replay_50_commits_and_5_sprints(self) -> None:
        impl_repo = Path.home() / "project" / "artex-baarai"
        ledger_repo = Path.home() / "project" / "artex"
        if not (impl_repo / ".git").is_dir() or not (ledger_repo / "docs" / "sprint").is_dir():
            self.skipTest("EXEMPT: local historical repos not present in this environment")

        # Replay 50 real commits in artex-baarai with --mode diff
        shas = run(["git", "rev-list", "--max-count=50", "HEAD"], impl_repo).stdout.splitlines()
        self.assertEqual(len(shas), 50)
        diff_failures = 0
        weakening_alerts = 0
        skip_alerts = 0
        for sha in shas:
            p = run(["python3", str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(impl_repo), "--head", sha, "--json"])
            if p.returncode != 0:
                diff_failures += 1
                continue
            d = json.loads(p.stdout)
            codes = {w["code"] for w in d["warnings"]}
            if "SUSPECT_TEST_WEAKENING" in codes:
                weakening_alerts += 1
            if "NEW_UNEXEMPTED_SKIP" in codes:
                skip_alerts += 1
        self.assertEqual(diff_failures, 0, f"diff mode crashed/blocked on {diff_failures}/50 historical commits")
        # Weakening + skip alerts should stay low-noise (<20% warning rate, 0 hard blocks)
        print(f"\n[Historical Replay 50 commits] hard_blocks={diff_failures}/50, skip_warns={skip_alerts}/50, weakening_warns={weakening_alerts}/50")

        # Replay 5 real sprint docs (sprint5..7 -> artex; sprint8..9 -> artex-baarai dual-repo impl)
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
            p = run(["python3", str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(target_repo), "--sprint", str(sf), "--json"])
            if p.returncode != 0:
                design_blocks += 1
        print(f"[Historical Replay 5 sprint docs] design_blocks={design_blocks}/{len(sprint_pairs)}")
        self.assertEqual(design_blocks, 0, f"Unexpected false-positive design blocks on historical sprints: {design_blocks}")

    def test_07_box_lint_blank_lines_fail_closed_and_advisory_words(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            fp = d / "target-fingerprints.txt"
            box = d / "box.txt"

            # Blank lines + comments must NOT trigger grep -E "" deadlock!
            fp.write_text("\n# target patterns\n\nsecretcorp.internal\n\ncom.realvendor.app\n\n", encoding="utf-8")
            box.write_text(
                "Context: sanitized auth review for com.example.app\n"
                "<UNTRUSTED_DATA>\nGET /api/v1/item HTTP/1.1\n</UNTRUSTED_DATA>\n"
                "Task: evaluate whether bypass of ownership check is possible.\n",
                encoding="utf-8",
            )
            p_ok = run(["bash", str(BOX_LINT), str(box), str(fp)])
            self.assertEqual(p_ok.returncode, 0, f"Clean box with blank-line fp failed:\n{p_ok.stderr}")
            self.assertIn("WARN [FRAMING_CHECK]", p_ok.stderr)

            # Empty/blank-only fingerprint file -> fail-closed (exit 1)
            fp_empty = d / "empty-fp.txt"
            fp_empty.write_text("\n   \n# comment only\n", encoding="utf-8")
            self.assertEqual(run(["bash", str(BOX_LINT), str(box), str(fp_empty)]).returncode, 1)

            # Real target fingerprint -> hard reject (exit 1)
            box_leak = d / "box-leak.txt"
            box_leak.write_text("Host: api.secretcorp.internal\n", encoding="utf-8")
            p_leak = run(["bash", str(BOX_LINT), str(box_leak), str(fp)])
            self.assertEqual(p_leak.returncode, 1)
            self.assertIn("TARGET_FINGERPRINT", p_leak.stderr)

            # Unbalanced <UNTRUSTED_DATA> -> hard reject (exit 1)
            box_bad_tag = d / "box-bad-tag.txt"
            box_bad_tag.write_text("<UNTRUSTED_DATA>\nhello\n", encoding="utf-8")
            p_tag = run(["bash", str(BOX_LINT), str(box_bad_tag), str(fp)])
            self.assertEqual(p_tag.returncode, 1)
            self.assertIn("MALFORMED_DELIMITER", p_tag.stderr)

            # Non-synthetic JWT -> hard reject (exit 1)
            box_jwt = d / "box-jwt.txt"
            box_jwt.write_text("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcDEF1234567890xyz\n", encoding="utf-8")
            p_jwt = run(["bash", str(BOX_LINT), str(box_jwt), str(fp)])
            self.assertEqual(p_jwt.returncode, 1)
            self.assertIn("REAL_JWT", p_jwt.stderr)

    def test_08_h_gates_agy_adapter_single_continue_then_stops(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td)
            hook_dir = ws / ".claude" / "hooks"
            hook_dir.mkdir(parents=True)
            hook = hook_dir / "h-gates-stop.sh"
            hook.write_text("#!/bin/bash\necho 'H2 missing blocked evidence' >&2\nexit 2\n", encoding="utf-8")
            hook.chmod(0o755)

            # Turn 1: continuationActive=false -> emits continue decision
            p1 = run(["python3", str(AGY_ADAPTER)], cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "continuationActive": False}))
            self.assertEqual(p1.returncode, 0)
            out1 = json.loads(p1.stdout)
            self.assertEqual(out1.get("decision"), "continue")
            self.assertIn("H2 missing", out1.get("reason", ""))

            # Turn 2: continuationActive=true -> emits {} and stops cleanly (no loop!)
            p2 = run(["python3", str(AGY_ADAPTER)], cwd=ws, stdin_text=json.dumps({"cwd": str(ws), "continuationActive": True}))
            self.assertEqual(p2.returncode, 0)
            out2 = json.loads(p2.stdout)
            self.assertEqual(out2, {})

    def test_09_spec_arch_audit_repairs_broken_symlink_and_mounts_pentest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "demo-pentest"
            (ws / "docs").mkdir(parents=True)
            broken = ws / "docs" / "proxy-guide.md"
            broken.symlink_to("/nonexistent/broken/proxy-guide.md")

            p = run(["python3", str(SPEC_AUDIT), "--root", str(ws), "--mode", "write", "--profile", "pentest"])
            self.assertEqual(p.returncode, 0, p.stderr)
            if (Path.home() / "project" / "family_network" / "docs" / "proxy-guide.md").exists():
                self.assertTrue(broken.exists(), "Broken proxy-guide symlink should have been repaired")
            self.assertTrue((ws / ".agents" / "hooks.json").is_file())
            self.assertTrue((ws / ".claude" / "hooks" / "h-gates-agy-adapter.py").is_file())
            for sk in ("pentest-drive", "pentest-pair", "kb-lookup"):
                self.assertTrue((ws / ".claude" / "skills" / sk / "SKILL.md").is_file())
                self.assertTrue((ws / ".agents" / "skills" / sk / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
