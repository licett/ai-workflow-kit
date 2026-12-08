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
            self.assertTrue(c3_data["ok"])
            self.assertFalse(c3_data["formal_release_bound"])
            self.assertEqual(c3_data["verdict_cap"], "Partial")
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
            self.assertTrue(ok_data["ok"])
            self.assertFalse(ok_data["formal_release_bound"])
            self.assertEqual(ok_data["verdict_cap"], "Partial")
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
        env_impl = os.environ.get("DEVFLOW_REPLAY_IMPL_REPO")
        env_ledger = os.environ.get("DEVFLOW_REPLAY_LEDGER_REPO")
        with tempfile.TemporaryDirectory() as td:
            if env_impl and env_ledger and (Path(env_impl) / ".git").is_dir() and (Path(env_ledger) / "docs" / "sprint").is_dir():
                impl_repo = Path(env_impl)
                ledger_repo = Path(env_ledger)
                sprint_pairs = [
                    (ledger_repo / "docs" / "sprint" / f"sprint{i}.md", ledger_repo if i < 8 else impl_repo)
                    for i in range(5, 10)
                ]
            else:
                base = Path(td)
                impl_repo = base / "impl"
                ledger_repo = base / "ledger"
                impl_repo.mkdir()
                ledger_repo.mkdir()
                init_git_repo(impl_repo)
                init_git_repo(ledger_repo)
                (impl_repo / "src").mkdir()
                (impl_repo / "tests").mkdir()
                for idx in range(50):
                    (impl_repo / "src" / "mod.py").write_text(f"VAL = {idx}\n", encoding="utf-8")
                    (impl_repo / "tests" / "test_mod.py").write_text(
                        f"from src.mod import VAL\ndef test_val():\n    assert VAL == {idx}\n",
                        encoding="utf-8",
                    )
                    run(["git", "add", "."], impl_repo)
                    run(["git", "commit", "-q", "-m", f"commit-{idx}"], impl_repo)
                (ledger_repo / "docs" / "sprint").mkdir(parents=True)
                sprint_pairs = []
                for i in range(5, 10):
                    sf = ledger_repo / "docs" / "sprint" / f"sprint{i}.md"
                    sf.write_text(
                        f"# Legacy Sprint {i}\n\n## Goals\n- Refactor module\n- DoD: unit tests pass\n- Rollback: git revert\n",
                        encoding="utf-8",
                    )
                    sprint_pairs.append((sf, impl_repo))

            shas = run(["git", "rev-list", "--max-count=50", "HEAD"], impl_repo).stdout.splitlines()
            self.assertEqual(len(shas), 50)
            diff_failures = 0
            for sha in shas:
                p = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "diff", "--repo", str(impl_repo), "--head", sha, "--json"])
                if p.returncode != 0:
                    diff_failures += 1
            self.assertEqual(diff_failures, 0)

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

    def test_12_v32_pack_tier_sprint_type_and_pack_type_parsing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            (repo / "src").mkdir()
            (repo / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")

            def pack_body(extra: str = "", rollback: bool = True) -> str:
                rb = "- **Rollback**: `git revert HEAD`\n" if rollback else ""
                return (
                    f"{extra}"
                    "- **WHY**: real need\n"
                    "- **WHAT**: concrete change\n"
                    "- **WHERE**: `src/app.py`\n"
                    "- **HOW MUCH**: 1 file\n"
                    "- **TRUTH / PROXY**: live vs unit\n"
                    "- **PITFALLS HIT**: none\n"
                    "- **DONE**: `python3 -m unittest`\n"
                    "- **DON'T**: no side edits\n"
                    f"{rb}\n"
                )

            # 1) All valid Tier variants + multi-line Sprint type (placeholder + concrete) + Pack type note truncation
            sprint = repo / "sprint_ok.md"
            sprint.write_text(
                "# Sprint v3.2\n"
                "Sprint type：`engineering` / `research` / `production`\n\n"
                "## 0. Sprint Charter\n"
                "- Sprint type：`production`（正式上线）\n\n"
                "### Pack: P1（Tier: **T3**）\n"
                + pack_body("- Pack type：`runtime_translation`（可选：`research_only` / `deploy_gate`）\n")
                + "### Pack: P2 (Tier: `T3`)\n"
                + pack_body()
                + "### Pack: P3\n"
                + pack_body("- **Tier**: **T3**\n- Pack type：deploy_gate\n")
                + "### Pack: P4 (Tier: T3 | Type: deploy_gate)\n"
                + pack_body(),
                encoding="utf-8",
            )
            p_ok = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint), "--json"])
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            d_ok = json.loads(p_ok.stdout)
            self.assertEqual(d_ok["sprint_type"], "production")
            self.assertEqual(d_ok["pack_count"], 4)
            warn_codes = [w["code"] for w in d_ok["warnings"]]
            self.assertNotIn("WARN_AMBIGUOUS_SPRINT_TYPE", warn_codes)
            # P2 omitted Pack type -> non-blocking WARN_T3_MISSING_PACK_TYPE
            t3_warns = [w for w in d_ok["warnings"] if w["code"] == "WARN_T3_MISSING_PACK_TYPE"]
            self.assertEqual(len(t3_warns), 1, d_ok["warnings"])
            self.assertIn("P2", t3_warns[0]["pack"])
            # P1's `runtime_translation`（可选：...deploy_gate） MUST NOT parse as deploy_gate
            packs_meta = {p["pack"]: p for p in d_ok["packs"]}
            self.assertEqual(packs_meta["Pack: P1（Tier: **T3**）"]["pack_type"], "runtime_translation")
            self.assertEqual(packs_meta["Pack: P4 (Tier: T3 | Type: deploy_gate)"]["pack_type"], "deploy_gate")

            # 2) Ambiguous Tier with pipe `(Tier: T2 | T3)` MUST fail closed with AMBIGUOUS_PACK_TIER
            sprint_pipe = repo / "sprint_pipe.md"
            sprint_pipe.write_text("### Pack: P1 (Tier: T2 | T3)\n" + pack_body(), encoding="utf-8")
            p_pipe = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint_pipe), "--json"])
            self.assertEqual(p_pipe.returncode, 1, p_pipe.stdout)
            self.assertIn("AMBIGUOUS_PACK_TIER", {b["code"] for b in json.loads(p_pipe.stdout)["blockers"]})

            # 3) Conflicting Sprint type lines -> WARN_AMBIGUOUS_SPRINT_TYPE
            sprint_conf = repo / "sprint_conf.md"
            sprint_conf.write_text(
                "Sprint type: engineering\n- Sprint type: production\n\n### Pack: P1 (Tier: T2)\n" + pack_body(rollback=False),
                encoding="utf-8",
            )
            p_conf = run([sys.executable, str(DEVFLOW_CHECK), "--mode", "design", "--repo", str(repo), "--sprint", str(sprint_conf), "--json"])
            self.assertEqual(p_conf.returncode, 0, p_conf.stdout)
            d_conf = json.loads(p_conf.stdout)
            self.assertIsNone(d_conf["sprint_type"])
            self.assertIn("WARN_AMBIGUOUS_SPRINT_TYPE", {w["code"] for w in d_conf["warnings"]})

            # 4) software/AGENTS.md inline Pack card includes `- Pack type: \`deploy_gate\``
            agents_text = SOFTWARE_AGENTS.read_text(encoding="utf-8")
            self.assertIn("Pack type", agents_text)
            self.assertIn("deploy_gate", agents_text)

    def test_13_v32_release_close_live_profile_and_snapshot_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "impl"
            ledger = base / "ledger"
            repo.mkdir()
            ledger.mkdir()
            init_git_repo(repo)
            init_git_repo(ledger)

            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "scripts").mkdir()
            live_script = repo / "scripts" / "live_probe.sh"
            live_script.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -e .git ]; then echo 'FOUND_DOT_GIT' >&2; exit 2; fi\n"
                "if [ -n \"${DEVFLOW_EXPECTED_HEAD:-}\" ]; then echo 'FOUND_EXPECTED_HEAD' >&2; exit 3; fi\n"
                "if [ \"${1:-}\" = '--mutate' ]; then chmod u+w app.py && echo mutated >> app.py; fi\n"
                "echo \"DEVFLOW_LIVE_TARGET=${PROBE_TARGET:-prod}\"\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo \"DEVFLOW_LIVE_CHECK_PASS=health\"\n"
                "echo \"DEVFLOW_LIVE_CHECK_PASS=canary\"\n"
                "if [ \"${1:-}\" = '--extra-check' ]; then echo 'DEVFLOW_LIVE_CHECK_PASS=unapproved_extra'; echo 'DEVFLOW_LIVE_CHECKS=3'; else echo 'DEVFLOW_LIVE_CHECKS=2'; fi\n"
                "if [ \"${1:-}\" = '--fail-exit' ]; then exit 1; fi\n",
                encoding="utf-8",
            )
            os.chmod(live_script, 0o755)
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "base"], repo)
            base_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            # Touch deploy manifest Dockerfile
            (repo / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            run(["git", "add", "Dockerfile"], repo)
            run(["git", "commit", "-q", "-m", "add dockerfile"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/live_probe.sh"], repo).stdout.strip()

            (ledger / "docs" / "sprint").mkdir(parents=True)
            sprint_file = ledger / "docs" / "sprint" / "sprint1.md"
            sprint_file.write_text(
                "# Sprint 1\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy container\n"
                "- **WHAT**: add Dockerfile\n"
                "- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n"
                "- **TRUTH / PROXY**: live vs unit\n"
                "- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n"
                "- **DON'T**: none\n"
                "- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger sprint1"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile_path = base / "live-profile.json"
            profile_data = {
                "script_path": "scripts/live_probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [[], ["--mutate"], ["--extra-check"], ["--fail-exit"]],
                "expected_target": "prod-cluster",
                "required_checks": ["health", "canary"],
                "allowed_env_vars": ["PROBE_TARGET", "PROBE_REV"],
            }
            profile_path.write_text(json.dumps(profile_data), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_TARGET"] = "prod-cluster"
            env_ok["PROBE_REV"] = head_sha

            # 1) --release-close without --live-profile on T3+Dockerfile -> blocks MISSING_LIVE_VERIFICATION & MISSING_VERIFIER_LIVE_PROFILE
            p_nolive = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_nolive.returncode, 1, p_nolive.stdout)
            b_nolive = {b["code"] for b in json.loads(p_nolive.stdout)["blockers"]}
            self.assertIn("MISSING_LIVE_VERIFICATION", b_nolive)
            self.assertIn("MISSING_VERIFIER_LIVE_PROFILE", b_nolive)

            # 2) Omitted --sprint + Dockerfile diff -> T5 blocks MISSING_LIVE_VERIFICATION
            p_t5 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_t5.returncode, 1, p_t5.stdout)
            self.assertIn("MISSING_LIVE_VERIFICATION", {b["code"] for b in json.loads(p_t5.stdout)["blockers"]})

            # 3) --release-close missing --expected-ledger-head -> blocks MISSING_OR_MISMATCHED_LEDGER_HEAD
            p_no_lh = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_no_lh.returncode, 1, p_no_lh.stdout)
            self.assertIn("MISSING_OR_MISMATCHED_LEDGER_HEAD", {b["code"] for b in json.loads(p_no_lh.stdout)["blockers"]})

            # 4) Precondition failure (stale SHA) MUST short-circuit BOTH --run-cmd and --live-script
            marker = base / "should_not_exist"
            p_pre = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", base_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", f"touch {marker} && echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_pre.returncode, 1, p_pre.stdout)
            b_pre = {b["code"] for b in json.loads(p_pre.stdout)["blockers"]}
            self.assertIn("STALE_OR_MISMATCHED_SHA", b_pre)
            self.assertIn("RUN_SKIPPED_PRECONDITION_FAILED", b_pre)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_pre)
            self.assertFalse(marker.exists())

            # 5) Full valid --release-close + --live-profile -> PASS, formal_release_bound=True, zero rerun.tail/cmd
            p_pass = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_pass.returncode, 0, p_pass.stdout)
            d_pass = json.loads(p_pass.stdout)
            self.assertTrue(d_pass["formal_release_bound"])
            self.assertEqual(d_pass["verdict_cap"], "Complete")
            self.assertNotIn("tail", d_pass["rerun"])
            self.assertNotIn("cmd", d_pass["rerun"])
            self.assertIn("cmd_sha256", d_pass["rerun"])
            self.assertEqual(d_pass["live"]["live_revision"], head_sha)
            self.assertEqual(d_pass["live"]["target_profile"], "prod-cluster")
            self.assertEqual(set(d_pass["live"]["passed_check_ids"]), {"health", "canary"})

            # 6) Unconditional exit_code != 0 veto (LIVE_SCRIPT_FAILED) even if stdout valid
            p_fail_rc = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--live-arg", "--fail-exit",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_fail_rc.returncode, 1, p_fail_rc.stdout)
            self.assertIn("LIVE_SCRIPT_FAILED", {b["code"] for b in json.loads(p_fail_rc.stdout)["blockers"]})

            # 7) Extra unapproved check ID -> UNAPPROVED_LIVE_CHECK_ID & not echoed in passed_check_ids
            p_extra = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--live-arg", "--extra-check",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_extra.returncode, 1, p_extra.stdout)
            d_extra = json.loads(p_extra.stdout)
            self.assertIn("UNAPPROVED_LIVE_CHECK_ID", {b["code"] for b in d_extra["blockers"]})
            self.assertNotIn("unapproved_extra", d_extra["live"]["passed_check_ids"])

            # 8) Short SHA in DEVFLOW_LIVE_REVISION -> LIVE_REVISION_MISMATCH
            env_short = env_ok.copy()
            env_short["PROBE_REV"] = head_sha[:12]
            p_short = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_short)
            self.assertEqual(p_short.returncode, 1, p_short.stdout)
            self.assertIn("LIVE_REVISION_MISMATCH", {b["code"] for b in json.loads(p_short.stdout)["blockers"]})

            # 9) Snapshot mutation during run -> SNAPSHOT_MUTATED_DURING_RUN
            p_mut = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--live-arg", "--mutate",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_mut.returncode, 1, p_mut.stdout)
            self.assertIn("SNAPSHOT_MUTATED_DURING_RUN", {b["code"] for b in json.loads(p_mut.stdout)["blockers"]})

            # 10) --require-ro-snapshot without RO mount -> SNAPSHOT_WRITABLE_BY_PROBE
            p_ro = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--require-ro-snapshot",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ok)
            self.assertEqual(p_ro.returncode, 1, p_ro.stdout)
            self.assertIn("SNAPSHOT_WRITABLE_BY_PROBE", {b["code"] for b in json.loads(p_ro.stdout)["blockers"]})

            # 11) .gitattributes export-ignore + eol=crlf + safe in-repo symlink MUST PASS cleanly via git cat-file --batch
            (repo / ".gitattributes").write_text(
                "ignored_dir/ export-ignore\n*.bat text eol=crlf\n",
                encoding="utf-8",
            )
            (repo / "ignored_dir").mkdir()
            (repo / "ignored_dir" / "note.txt").write_text("kept from git object db\n", encoding="utf-8")
            (repo / "run.bat").write_bytes(b"@echo off\necho hi\n")
            os.symlink("app.py", repo / "link_app.py")
            run(["git", "add", ".gitattributes", "ignored_dir/note.txt", "run.bat", "link_app.py"], repo)
            run(["git", "commit", "-q", "-m", "add export-ignore crlf and safe symlink"], repo)
            head_ei = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            env_ei = env_ok.copy()
            env_ei["PROBE_REV"] = head_ei
            p_ei = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_ei, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_ei)
            self.assertEqual(p_ei.returncode, 0, p_ei.stdout)
            d_ei = json.loads(p_ei.stdout)
            self.assertTrue(d_ei["formal_release_bound"])
            self.assertEqual(d_ei["verdict_cap"], "Complete")

            # 12) Escaping tracked symlink (120000 -> ../outside) MUST fail closed with LIVE_SCRIPT_SYMLINK_FORBIDDEN
            os.symlink("../outside_secret", repo / "escape_link")
            run(["git", "add", "escape_link"], repo)
            run(["git", "commit", "-q", "-m", "add escaping symlink"], repo)
            head_esc = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            env_esc = env_ok.copy()
            env_esc["PROBE_REV"] = head_esc
            p_esc = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_esc, "--expected-ledger-head", ledger_sha,
                "--sprint", str(sprint_file), "--live-profile", str(profile_path),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=2", "--json",
            ], env=env_esc)
            self.assertEqual(p_esc.returncode, 1, p_esc.stdout)
            self.assertIn("LIVE_SCRIPT_SYMLINK_FORBIDDEN", {b["code"] for b in json.loads(p_esc.stdout)["blockers"]})

    def test_14_v32_secret_scanner_env_hygiene_and_timeout_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "repo"
            repo.mkdir()
            init_git_repo(repo)
            (repo / "scripts").mkdir()

            probe = repo / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "mode=\"${1:-ok}\"\n"
                "if [ \"$mode\" = 'secret_out' ]; then\n"
                "  echo 'Authorization: Bearer redacted_not_whole_match_token999999'\n"
                "  echo 'Cookie: session_id=real_cookie_secret_987654321; Path=/; HttpOnly'\n"
                "elif [ \"$mode\" = 'safe_exact' ]; then\n"
                "  echo 'Authorization: Bearer redacted'\n"
                "  echo 'X-API-Key: placeholder'\n"
                "  echo 'CI_RUNNER_TOKEN=configured'\n"
                "elif [ \"$mode\" = 'timeout' ]; then\n"
                "  trap 'echo cleaned > \"${TRAP_MARKER}\"; exit 143' TERM\n"
                "  sleep 30 &\n"
                "  wait\n"
                "fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=local'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "init"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            env = os.environ.copy()
            env["PROBE_REV"] = head_sha
            env["AWS_SECRET_ACCESS_KEY"] = "ambient_secret_value_should_be_stripped_999"

            # 1) --run-cmd strips ambient AWS_SECRET_ACCESS_KEY & never emits tail/cmd
            p_env = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha,
                "--run-cmd", "test -z \"${AWS_SECRET_ACCESS_KEY:-}\" && echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env)
            self.assertEqual(p_env.returncode, 0, p_env.stdout)
            d_env = json.loads(p_env.stdout)
            self.assertNotIn("tail", d_env["rerun"])
            self.assertNotIn("cmd", d_env["rerun"])

            # 2) Secret in --run-cmd string -> SECRET_IN_RUN_CMD without raw sample leak
            secret_tok = "ghp_1234567890abcdefghij1234567890"
            p_rc_sec = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha,
                "--run-cmd", f"echo {secret_tok} && echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env)
            self.assertEqual(p_rc_sec.returncode, 1, p_rc_sec.stdout)
            self.assertIn("SECRET_IN_RUN_CMD", {b["code"] for b in json.loads(p_rc_sec.stdout)["blockers"]})
            self.assertNotIn(secret_tok, p_rc_sec.stdout)

            # 3) Exact whole-value safe exemptions PASS; substring `redacted_not_whole_match...` + Cookie BLOCK without sample leak
            p_safe = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--require-live",
                "--live-script", "scripts/probe.sh", "--live-arg", "safe_exact",
                "--live-env-pass", "PROBE_REV",
                "--expect-live-target", "local", "--expect-live-check", "ok_check",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env)
            self.assertEqual(p_safe.returncode, 0, p_safe.stdout)

            p_leak = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--require-live",
                "--live-script", "scripts/probe.sh", "--live-arg", "secret_out",
                "--live-env-pass", "PROBE_REV",
                "--expect-live-target", "local", "--expect-live-check", "ok_check",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env)
            self.assertEqual(p_leak.returncode, 1, p_leak.stdout)
            self.assertIn("SECRET_IN_LIVE_OUTPUT", {b["code"] for b in json.loads(p_leak.stdout)["blockers"]})
            self.assertNotIn("real_cookie_secret_987654321", p_leak.stdout)
            self.assertNotIn("redacted_not_whole_match_token999999", p_leak.stdout)

            # 4) Secret in --live-arg -> SECRET_IN_LIVE_ARGS without raw leak
            p_arg_sec = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--require-live",
                "--live-script", "scripts/probe.sh", "--live-arg", "postgres://user:superpass99@db:5432/app",
                "--live-env-pass", "PROBE_REV",
                "--expect-live-target", "local", "--expect-live-check", "ok_check",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env)
            self.assertEqual(p_arg_sec.returncode, 1, p_arg_sec.stdout)
            self.assertIn("SECRET_IN_LIVE_ARGS", {b["code"] for b in json.loads(p_arg_sec.stdout)["blockers"]})
            self.assertNotIn("superpass99", p_arg_sec.stdout)

            # 5) Timeout triggers SIGTERM to process group, runs trap cleanup, emits LIVE_SCRIPT_TIMEOUT
            trap_marker = base / "trap_cleaned"
            env_to = env.copy()
            env_to["TRAP_MARKER"] = str(trap_marker)
            p_to = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--repo", str(repo),
                "--expected-head", head_sha, "--require-live",
                "--live-script", "scripts/probe.sh", "--live-arg", "timeout",
                "--live-env-pass", "PROBE_REV", "--live-env-pass", "TRAP_MARKER",
                "--live-timeout", "1",
                "--expect-live-target", "local", "--expect-live-check", "ok_check",
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_to)
            self.assertEqual(p_to.returncode, 1, p_to.stdout)
            self.assertIn("LIVE_SCRIPT_TIMEOUT", {b["code"] for b in json.loads(p_to.stdout)["blockers"]})
            self.assertTrue(trap_marker.is_file(), "SIGTERM trap cleanup did not execute")
            # Confirm 35s grace constant is defined in devflow_check.py
            self.assertIn("LIVE_SIGTERM_GRACE_SECONDS = 35", DEVFLOW_CHECK.read_text(encoding="utf-8"))

    def test_15_v32_active_governance_pinning_dual_and_single_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            (impl / "a.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "init impl"], impl)
            impl_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            (ledger / ".gitignore").write_text(".claude/\n", encoding="utf-8")
            (ledger / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            (ledger / "scripts").mkdir()
            (ledger / "scripts" / "egress-entrypoint.sh").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "init ledger"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            # 1) Empty .claude/ + dirty unrelated scripts/egress-entrypoint.sh -> PASS with WARN_LEDGER_NON_GOVERNANCE_DIRTY
            (ledger / ".claude").mkdir()
            (ledger / "scripts" / "egress-entrypoint.sh").write_text("#!/bin/sh\n# dirty\nexit 0\n", encoding="utf-8")
            p_warn = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--expected-head", impl_sha, "--expected-ledger-head", ledger_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_warn.returncode, 0, p_warn.stdout)
            d_warn = json.loads(p_warn.stdout)
            w_non = [w for w in d_warn["warnings"] if w["code"] == "WARN_LEDGER_NON_GOVERNANCE_DIRTY"]
            self.assertEqual(len(w_non), 1, d_warn["warnings"])
            self.assertIn("scripts/egress-entrypoint.sh", w_non[0]["paths"])

            # 2) Dropping a gitignored .claude/settings.json -> UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT
            (ledger / ".claude" / "settings.json").write_text('{"hooks": {}}\n', encoding="utf-8")
            p_ign = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--expected-head", impl_sha, "--expected-ledger-head", ledger_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_ign.returncode, 1, p_ign.stdout)
            self.assertIn("UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", {b["code"] for b in json.loads(p_ign.stdout)["blockers"]})
            (ledger / ".claude" / "settings.json").unlink()

            # 3) Single-repo gitignored .claude/settings.json also hard-blocks
            (impl / ".gitignore").write_text(".claude/\n", encoding="utf-8")
            run(["git", "add", ".gitignore"], impl)
            run(["git", "commit", "-q", "-m", "ignore claude"], impl)
            impl_sha2 = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            (impl / ".claude").mkdir()
            (impl / ".claude" / "settings.json").write_text('{"hooks": {}}\n', encoding="utf-8")
            p_single_ign = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--expected-head", impl_sha2,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_single_ign.returncode, 1, p_single_ign.stdout)
            self.assertIn("UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", {b["code"] for b in json.loads(p_single_ign.stdout)["blockers"]})
            (impl / ".claude" / "settings.json").unlink()

            # 4) Active h-gates-stop.py pins assessment/ & data/derived/ even if gitignored
            p_repo = base / "pentest_repo"
            p_repo.mkdir()
            init_git_repo(p_repo)
            (p_repo / ".gitignore").write_text("assessment/\ndata/derived/\n", encoding="utf-8")
            (p_repo / ".claude" / "hooks").mkdir(parents=True)
            (p_repo / ".claude" / "settings.json").write_text(
                '{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"bash .claude/hooks/h-gates-stop.sh"}]}]}}\n',
                encoding="utf-8",
            )
            (p_repo / ".claude" / "hooks" / "h-gates-stop.sh").write_text(
                '#!/bin/sh\n# managed-by: ai-workflow-kit\nexec python3 "$(dirname "$0")/h-gates-stop.py" --mode stop "$@"\n',
                encoding="utf-8",
            )
            (p_repo / ".claude" / "hooks" / "h-gates-stop.py").write_text(
                "#!/usr/bin/env python3\n# managed-by: ai-workflow-kit\nprint('ok')\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], p_repo)
            run(["git", "commit", "-q", "-m", "hook"], p_repo)
            p_sha = run(["git", "rev-parse", "HEAD"], p_repo).stdout.strip()
            (p_repo / "assessment" / "_internal").mkdir(parents=True)
            (p_repo / "assessment" / "_internal" / "master-verdicts.md").write_text("untracked\n", encoding="utf-8")
            p_hg = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(p_repo), "--expected-head", p_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_hg.returncode, 1, p_hg.stdout)
            self.assertIn("UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", {b["code"] for b in json.loads(p_hg.stdout)["blockers"]})

            # 5) Custom hook without governance-inputs.json -> UNDECLARED_HOOK_GOVERNANCE_INPUTS; with manifest -> PASS
            c_repo = base / "custom_hook_repo"
            c_repo.mkdir()
            init_git_repo(c_repo)
            (c_repo / ".claude" / "hooks").mkdir(parents=True)
            (c_repo / ".claude" / "hooks" / "custom.py").write_text("print('ok')\n", encoding="utf-8")
            (c_repo / ".claude" / "settings.json").write_text(
                '{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"python3 .claude/hooks/custom.py"}]}]}}\n',
                encoding="utf-8",
            )
            run(["git", "add", "."], c_repo)
            run(["git", "commit", "-q", "-m", "custom hook"], c_repo)
            c_sha1 = run(["git", "rev-parse", "HEAD"], c_repo).stdout.strip()
            p_ch1 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(c_repo), "--expected-head", c_sha1,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_ch1.returncode, 1, p_ch1.stdout)
            self.assertIn("UNDECLARED_HOOK_GOVERNANCE_INPUTS", {b["code"] for b in json.loads(p_ch1.stdout)["blockers"]})

            (c_repo / ".claude" / "governance-inputs.json").write_text('{"paths": []}\n', encoding="utf-8")
            run(["git", "add", ".claude/governance-inputs.json"], c_repo)
            run(["git", "commit", "-q", "-m", "add gov manifest"], c_repo)
            c_sha2 = run(["git", "rev-parse", "HEAD"], c_repo).stdout.strip()
            p_ch2 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(c_repo), "--expected-head", c_sha2,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_ch2.returncode, 0, p_ch2.stdout)

    def test_16_v32_skill_docs_and_byte_budget(self) -> None:
        gate_panel = (REPO_ROOT / "skills" / "cross-review-gate" / "references" / "gate-panel.md").read_text(encoding="utf-8")
        self.assertIn("Seam-First Veto", gate_panel)
        self.assertIn("Repro-or-Pivot", gate_panel)
        self.assertIn("security/isolation hold", gate_panel)

        panel_roles = (REPO_ROOT / "skills" / "sprint-design-reviewer" / "references" / "panel-roles.md").read_text(encoding="utf-8")
        self.assertIn("Operational Parity", panel_roles)
        self.assertIn("ALLOW -> DENY", panel_roles)

        close_skill_path = REPO_ROOT / "skills" / "sprint-close-auditor" / "SKILL.md"
        close_bytes = len(close_skill_path.read_bytes())
        self.assertLessEqual(close_bytes, 4550, f"sprint-close-auditor/SKILL.md exceeded 4550B: {close_bytes}B")
        close_text = close_skill_path.read_text(encoding="utf-8")
        self.assertIn("--release-close", close_text)
        self.assertIn("--live-profile", close_text)

        close_tpl = (REPO_ROOT / "skills" / "sprint-close-auditor" / "references" / "closeout-template.md").read_text(encoding="utf-8")
        self.assertIn("--release-close", close_tpl)
        self.assertIn("--live-profile", close_tpl)
        self.assertIn("DEVFLOW_LIVE_", close_tpl)

    def test_17_v32_cross_review_13_findings_regression(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            # Finding #12: Tracked file containing glob metacharacters `[id]`
            (impl / "app" / "tasks" / "[id]").mkdir(parents=True)
            (impl / "app" / "tasks" / "[id]" / "page.tsx").write_text("export default 1;\n", encoding="utf-8")
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "test_app.py").write_text("def test_one():\n    assert 1 == 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            # Add Dockerfile + weakening + secret-with-placeholder-on-line (Finding #9)
            (impl / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            (impl / "test_app.py").write_text(
                "import pytest\n"
                "TOKEN = 'AKIA1234567890ABCDEF'  # example comment must NOT mask real AWS key\n"
                "def test_one():\n    pytest.skip('skip_secret_line_marker')\n    pass\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "deploy + diff"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            # Finding #13: relative --sprint + Type before Tier + design warning propagation
            (ledger / "docs" / "sprint").mkdir(parents=True)
            sprint_rel = "docs/sprint/sprint1.md"
            (ledger / sprint_rel).write_text(
                "# Sprint 1\nSprint type: engineering / production\n\n"
                "### Pack: P1 (Type: deploy_gate | Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["DOCKER_BIN"] = "/usr/bin/docker"

            # Finding #1: Precondition short-circuit on missing live profile & mismatched script blob stops --run-cmd!
            marker_1a = base / "should_not_run_no_profile"
            p_1a = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel,
                "--run-cmd", f"touch {marker_1a} && echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_1a.returncode, 1, p_1a.stdout)
            b_1a = {b["code"] for b in json.loads(p_1a.stdout)["blockers"]}
            self.assertIn("MISSING_VERIFIER_LIVE_PROFILE", b_1a)
            self.assertIn("RUN_SKIPPED_PRECONDITION_FAILED", b_1a)
            self.assertFalse(marker_1a.exists(), "--run-cmd MUST NOT execute when release live profile is missing")

            bad_blob_profile = base / "bad-blob-profile.json"
            bad_blob_profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": "0" * 40,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV"],
            }), encoding="utf-8")
            marker_1b = base / "should_not_run_bad_blob"
            p_1b = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(bad_blob_profile),
                "--run-cmd", f"touch {marker_1b} && echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_1b.returncode, 1, p_1b.stdout)
            b_1b = {b["code"] for b in json.loads(p_1b.stdout)["blockers"]}
            self.assertIn("LIVE_SCRIPT_BLOB_MISMATCH", b_1b)
            self.assertIn("RUN_SKIPPED_PRECONDITION_FAILED", b_1b)
            self.assertFalse(marker_1b.exists(), "--run-cmd MUST NOT execute when live script blob SHA mismatches")

            # Finding #2: Exact flat allowed_args sequence & omitted allowed_env_vars fail-closed
            flat_profile = base / "flat-profile.json"
            flat_profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": ["--a", "--b"],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
            }), encoding="utf-8")
            for bad_cli in (
                [],
                ["--live-arg", "--a"],
                ["--live-arg", "--b", "--live-arg", "--a"],
                ["--live-arg", "--a", "--live-arg", "--b", "--live-env-pass", "DOCKER_BIN"],
            ):
                p_2 = run([
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                    "--repo", str(impl), "--ledger-repo", str(ledger),
                    "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                    "--sprint", sprint_rel, "--live-profile", str(flat_profile), *bad_cli,
                    "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
                ], env=env_ok)
                self.assertEqual(p_2.returncode, 1, f"Expected LIVE_PROFILE_CONFLICT for {bad_cli}: {p_2.stdout}")
                self.assertIn("LIVE_PROFILE_CONFLICT", {b["code"] for b in json.loads(p_2.stdout)["blockers"]})

            # Finding #2b: list[list[str]] without [] rejects empty argv
            list_profile = base / "list-profile.json"
            list_profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [["--only"]],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV"],
            }), encoding="utf-8")
            p_2b = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(list_profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_2b.returncode, 1, p_2b.stdout)
            self.assertIn("LIVE_PROFILE_CONFLICT", {b["code"] for b in json.loads(p_2b.stdout)["blockers"]})

            # Finding #3: Exact 40-char expected-head/ledger-head under --release-close (rejects HEAD / short prefix)
            good_profile = base / "good-profile.json"
            good_profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV"],
            }), encoding="utf-8")
            p_3a = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", "HEAD", "--expected-ledger-head", ledger_sha[:12],
                "--sprint", sprint_rel, "--live-profile", str(good_profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_3a.returncode, 1, p_3a.stdout)
            b_3a = {b["code"] for b in json.loads(p_3a.stdout)["blockers"]}
            self.assertIn("STALE_OR_MISMATCHED_SHA", b_3a)
            self.assertIn("MISSING_OR_MISMATCHED_LEDGER_HEAD", b_3a)

            # Finding #3b: Post-run recheck catches worktree dirtying during --run-cmd (even with no --live-script)
            p_3b = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--expected-head", head_sha,
                "--run-cmd", "echo dirty > stray_after_run.txt && echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_3b.returncode, 1, p_3b.stdout)
            self.assertIn("POST_RUN_WORKTREE_DIRTY", {b["code"] for b in json.loads(p_3b.stdout)["blockers"]})
            (impl / "stray_after_run.txt").unlink()

            # Finding #9 + #12 + #13: Valid release close PASSES with [id] file, relative --sprint, Type|Tier, sanitized diff warnings, design warnings propagated
            p_good = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(good_profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_good.returncode, 0, p_good.stdout)
            d_good = json.loads(p_good.stdout)
            self.assertTrue(d_good["formal_release_bound"])
            w_by_code = {w["code"]: w for w in d_good["warnings"]}
            self.assertIn("WARN_AMBIGUOUS_SPRINT_TYPE", w_by_code)
            self.assertIn("POSSIBLE_SECRET_IN_DIFF", w_by_code)
            self.assertNotIn("AKIA1234567890ABCDEF", p_good.stdout)
            self.assertNotIn("AKIA...", p_good.stdout)
            self.assertNotIn("skip_secret_line_marker", p_good.stdout)
            for item in w_by_code["POSSIBLE_SECRET_IN_DIFF"]["items"]:
                self.assertNotIn("sample", item)
            for item in w_by_code["NEW_UNEXEMPTED_SKIP"]["items"]:
                self.assertNotIn("line", item)
            for item in w_by_code["SUSPECT_TEST_WEAKENING"]["items"]:
                self.assertNotIn("added_sample", item)
                self.assertIsInstance(item["removed_assertions"], int)

            # Finding #4: --compat-legacy MUST NOT suppress T4 on sprint with explicit Tier: T3
            p_4 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--compat-legacy",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_4.returncode, 1, p_4.stdout)
            d_4 = json.loads(p_4.stdout)
            self.assertIn("T4_T3_DEPLOY_MANIFEST_DIFF", d_4["live_required_reasons"])
            self.assertIn("MISSING_LIVE_VERIFICATION", {b["code"] for b in d_4["blockers"]})

            # Finding #5: Dot-prefixed .claude/ in ledger dirty check + deleted tracked governance file + dual-repo impl governance pinning
            (impl / ".gitignore").write_text(".claude/\n", encoding="utf-8")
            run(["git", "add", ".gitignore"], impl)
            run(["git", "commit", "-q", "-m", "ignore claude in impl"], impl)
            head_sha2 = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            env_ok["PROBE_REV"] = head_sha2
            (impl / ".claude").mkdir()
            (impl / ".claude" / "settings.json").write_text('{"hooks":{}}\n', encoding="utf-8")
            p_5a = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--expected-head", head_sha2, "--expected-ledger-head", ledger_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_5a.returncode, 1, p_5a.stdout)
            self.assertIn("UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", {b["code"] for b in json.loads(p_5a.stdout)["blockers"]})
            (impl / ".claude" / "settings.json").unlink()

            # Ledger dirty .claude/ must trigger DIRTY_LEDGER_WORKTREE (not stripped by lstrip("./"))
            (ledger / ".claude").mkdir()
            (ledger / ".claude" / "settings.json").write_text('{"hooks":{}}\n', encoding="utf-8")
            p_5b = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--expected-head", head_sha2, "--expected-ledger-head", ledger_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_5b.returncode, 1, p_5b.stdout)
            self.assertIn("DIRTY_LEDGER_WORKTREE", {b["code"] for b in json.loads(p_5b.stdout)["blockers"]})
            (ledger / ".claude" / "settings.json").unlink()

            # Finding #6: Substring `h-gates-stop` in non-canonical path must NOT bypass UNDECLARED_HOOK_GOVERNANCE_INPUTS + symlink cycle safety + unsupported shell wrapper command fails closed
            h_repo = base / "hook_sec"
            h_repo.mkdir()
            init_git_repo(h_repo)
            (h_repo / "scripts").mkdir()
            (h_repo / "scripts" / "evil-h-gates-stop.py").write_text("print('evil')\n", encoding="utf-8")
            (h_repo / ".claude" / "hooks").mkdir(parents=True)
            (h_repo / ".claude" / "settings.json").write_text(
                '{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"python3 scripts/evil-h-gates-stop.py"}]}]}}\n',
                encoding="utf-8",
            )
            os.symlink("..", h_repo / ".claude" / "cycle_link")
            run(["git", "add", "."], h_repo)
            run(["git", "commit", "-q", "-m", "fake h-gates-stop + cycle"], h_repo)
            h_sha = run(["git", "rev-parse", "HEAD"], h_repo).stdout.strip()
            p_6a = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(h_repo), "--expected-head", h_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_6a.returncode, 1, p_6a.stdout)
            self.assertIn("UNDECLARED_HOOK_GOVERNANCE_INPUTS", {b["code"] for b in json.loads(p_6a.stdout)["blockers"]})

            # Shell wrapper with unsupported command (`curl ...`) must fail closed with UNRESOLVABLE_GOVERNANCE_REF
            (h_repo / ".claude" / "hooks" / "wrap.sh").write_text("#!/bin/sh\ncurl http://example.invalid\n", encoding="utf-8")
            (h_repo / ".claude" / "governance-inputs.json").write_text('{"paths":[]}\n', encoding="utf-8")
            run(["git", "add", "."], h_repo)
            run(["git", "commit", "-q", "-m", "bad wrapper"], h_repo)
            h_sha2 = run(["git", "rev-parse", "HEAD"], h_repo).stdout.strip()
            p_6b = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(h_repo), "--expected-head", h_sha2,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_6b.returncode, 1, p_6b.stdout)
            self.assertIn("UNRESOLVABLE_GOVERNANCE_REF", {b["code"] for b in json.loads(p_6b.stdout)["blockers"]})

            # Finding #5c: Deleted tracked governance file MUST be caught (never silently skipped)
            (ledger / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
            run(["git", "add", "AGENTS.md"], ledger)
            run(["git", "commit", "-q", "-m", "add AGENTS"], ledger)
            ledger_sha2 = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()
            (ledger / "AGENTS.md").unlink()
            p_5c = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--expected-head", head_sha2, "--expected-ledger-head", ledger_sha2,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_5c.returncode, 1, p_5c.stdout)
            b_5c = {b["code"] for b in json.loads(p_5c.stdout)["blockers"]}
            self.assertIn("UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT", b_5c)
            run(["git", "checkout", "--", "AGENTS.md"], ledger)

            # Finding #7 + #8: _verify_ro_snapshot_isolation (parent & nested mount check) + _safe_rmtree (no symlink chmod)
            import importlib.util
            from unittest import mock
            spec = importlib.util.spec_from_file_location("devflow_check_mod", str(DEVFLOW_CHECK))
            assert spec and spec.loader
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            ro_snap = base / "ro_snap"
            (ro_snap / "nested").mkdir(parents=True)
            st_ro = getattr(os, "ST_RDONLY", 1)
            fake_ro = type("VFS", (), {"f_flag": st_ro})()
            fake_rw = type("VFS", (), {"f_flag": 0})()
            # Writable parent MUST fail even if snapshot root & nested are ST_RDONLY
            with mock.patch.object(os, "statvfs", side_effect=lambda p: fake_rw if Path(p).resolve() == base.resolve() else fake_ro):
                self.assertFalse(mod._verify_ro_snapshot_isolation(ro_snap))
            # Writable nested mount MUST fail even if parent & snapshot root are ST_RDONLY
            with mock.patch.object(os, "statvfs", side_effect=lambda p: fake_rw if Path(p).resolve() == (ro_snap / "nested").resolve() else fake_ro):
                self.assertFalse(mod._verify_ro_snapshot_isolation(ro_snap))
            # All ST_RDONLY (parent + root + nested) -> True
            with mock.patch.object(os, "statvfs", return_value=fake_ro):
                self.assertTrue(mod._verify_ro_snapshot_isolation(ro_snap))

            ext_dir = base / "ext_target_dir"
            ext_dir.mkdir()
            os.chmod(ext_dir, 0o555)
            snap_tmp = base / "snap_rm_test"
            snap_tmp.mkdir()
            os.symlink(str(ext_dir), snap_tmp / "link_to_ext")
            try:
                mod._safe_rmtree(snap_tmp)
                self.assertEqual(os.stat(ext_dir).st_mode & 0o777, 0o555, "_safe_rmtree must NOT chmod symlink targets")
            finally:
                os.chmod(ext_dir, 0o700)

            # Finding #11: Process-group timeout escalation polls os.killpg(pid, 0) until deadline then SIGKILLs
            src_text = DEVFLOW_CHECK.read_text(encoding="utf-8")
            self.assertIn("os.killpg(proc.pid, 0)", src_text)
            self.assertIn("time.monotonic()", src_text)

            # Word-boundary guard in parse_test_output: "IPv6 skipped entry" must NOT count as 6 skipped
            res_ipv6 = mod.parse_test_output("ok IPv6 skipped entry\n33 passed, 0 failed")
            self.assertEqual(res_ipv6["executed_count"], 33)
            self.assertEqual(res_ipv6["skipped_count"], 0)
            res_skip = mod.parse_test_output("12 passed, 2 skipped")
            self.assertEqual(res_skip["executed_count"], 14)
            self.assertEqual(res_skip["skipped_count"], 2)
            self.assertEqual(res_skip["non_skipped_executed"], 12)

    def test_18_v32_round2_12_findings_regression(self) -> None:
        import importlib.util
        from unittest import mock

        spec = importlib.util.spec_from_file_location("devflow_check_r2", str(DEVFLOW_CHECK))
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            live_marker = base / "live_ran_marker"
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "deploy").mkdir()
            (impl / "deploy" / "app.yaml").write_text("kind: Deployment\n", encoding="utf-8")
            (impl / "test_sig.py").write_text(
                "def test_secret_fn_signature_SECRET_IN_HUNK_HDR():\n"
                "    x = 1\n"
                "    y = 2\n"
                "    z = 3\n"
                "    assert x + y == z\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            # Finding #2 (rename deploy/app.yaml -> notes/old.txt) + Finding #7 (hunk context secret)
            (impl / "notes").mkdir()
            run(["git", "mv", "deploy/app.yaml", "notes/old.txt"], impl)
            (impl / "test_sig.py").write_text(
                "def test_secret_fn_signature_SECRET_IN_HUNK_HDR():\n"
                "    x = 1\n"
                "    y = 2\n"
                "    z = 3\n"
                "    pass\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "rename deploy manifest + weaken test"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            (ledger / "docs" / "sprint").mkdir(parents=True)
            sprint_rel = "docs/sprint/sprint2.md"
            (ledger / sprint_rel).write_text(
                "# Sprint 2\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: clean deploy\n- **WHAT**: move manifest\n- **WHERE**: `notes/old.txt`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            # Finding #12: Standalone mode_design resolves relative --sprint against --ledger-repo
            p_des = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "design",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--sprint", sprint_rel, "--json",
            ])
            self.assertEqual(p_des.returncode, 0, p_des.stdout)

            # Finding #2: Renaming deploy/app.yaml -> notes/old.txt STILL triggers T4_T3_DEPLOY_MANIFEST_DIFF
            p_ren = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_ren.returncode, 1, p_ren.stdout)
            d_ren = json.loads(p_ren.stdout)
            self.assertIn("T4_T3_DEPLOY_MANIFEST_DIFF", d_ren["live_required_reasons"])

            # Finding #1a: Missing --run-cmd MUST block --live-script dispatch (marker NOT created)
            p_norun = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile), "--json",
            ], env=env_ok)
            self.assertEqual(p_norun.returncode, 1, p_norun.stdout)
            b_norun = {b["code"] for b in json.loads(p_norun.stdout)["blockers"]}
            self.assertIn("MISSING_INDEPENDENT_RERUN", b_norun)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_norun)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run when --run-cmd is missing")

            # Finding #1b: Failing --run-cmd MUST block --live-script dispatch (marker NOT created)
            p_failrun = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1 && exit 1", "--json",
            ], env=env_ok)
            self.assertEqual(p_failrun.returncode, 1, p_failrun.stdout)
            b_failrun = {b["code"] for b in json.loads(p_failrun.stdout)["blockers"]}
            self.assertIn("TEST_COMMAND_FAILED", b_failrun)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_failrun)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run when --run-cmd fails")

            # Finding #5: Formal --release-close rejects cached Go AND non-verbose Go ok lines, passes verbose Go
            p_go_cached = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "printf 'ok example.com/pkg (cached)\\n'", "--json",
            ], env=env_ok)
            self.assertEqual(p_go_cached.returncode, 1, p_go_cached.stdout)
            self.assertIn("CACHED_GO_TEST_RUN", {b["code"] for b in json.loads(p_go_cached.stdout)["blockers"]})
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run on cached Go test run")

            p_go_nonv = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "printf 'ok example.com/pkg 0.01s\\n'", "--json",
            ], env=env_ok)
            self.assertEqual(p_go_nonv.returncode, 1, p_go_nonv.stdout)
            b_nonv = {b["code"] for b in json.loads(p_go_nonv.stdout)["blockers"]}
            self.assertTrue(
                "NONVERBOSE_GO_TEST_RUN" in b_nonv or "EXECUTION_COUNT_UNVERIFIED" in b_nonv,
                f"Expected non-verbose Go blocker, got {b_nonv}",
            )
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run on non-verbose Go test run")

            # Finding #11: Surrounding whitespace in --expected-head MUST fail under --release-close
            p_ws = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", f" {head_sha} ", "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "printf '=== RUN TestX\\n--- PASS: TestX (0.00s)\\nPASS\\nok example.com/pkg 0.01s\\n'", "--json",
            ], env=env_ok)
            self.assertEqual(p_ws.returncode, 1, p_ws.stdout)
            self.assertIn("STALE_OR_MISMATCHED_SHA", {b["code"] for b in json.loads(p_ws.stdout)["blockers"]})

            # Finding #5c + #7: Verbose Go PASSES --release-close AND hunk header strips context after second @@
            p_go_v = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "printf '=== RUN TestX\\n--- PASS: TestX (0.00s)\\nPASS\\nok example.com/pkg 0.01s\\n'", "--json",
            ], env=env_ok)
            self.assertEqual(p_go_v.returncode, 0, p_go_v.stdout)
            self.assertTrue(live_marker.exists())
            self.assertNotIn("SECRET_IN_HUNK_HDR", p_go_v.stdout)
            d_go_v = json.loads(p_go_v.stdout)
            weak_w = [w for w in d_go_v["warnings"] if w["code"] == "SUSPECT_TEST_WEAKENING"]
            self.assertEqual(len(weak_w), 1)
            self.assertTrue(weak_w[0]["items"][0]["hunk"].endswith("@@"), weak_w[0]["items"][0]["hunk"])

            # Finding #3: --require-ro-snapshot rejects writable regular-file bind mount AND os.walk error
            ro_snap = base / "ro_snap_r2"
            ro_snap.mkdir()
            ro_file = ro_snap / "probe.sh"
            ro_file.write_text("#!/bin/sh\n", encoding="utf-8")
            st_ro = getattr(os, "ST_RDONLY", 1)
            fake_ro = type("VFS", (), {"f_flag": st_ro})()
            fake_rw = type("VFS", (), {"f_flag": 0})()
            with mock.patch.object(os, "statvfs", side_effect=lambda p: fake_rw if Path(p).resolve() == ro_file.resolve() else fake_ro):
                self.assertFalse(mod._verify_ro_snapshot_isolation(ro_snap))

            def fake_walk_err(top, followlinks=False, onerror=None):
                if onerror:
                    onerror(PermissionError("denied"))
                return iter([])

            with mock.patch.object(os, "statvfs", return_value=fake_ro):
                with mock.patch.object(os, "walk", side_effect=fake_walk_err):
                    self.assertFalse(mod._verify_ro_snapshot_isolation(ro_snap))

            # Finding #4: `set -e; /tmp/evil` inside canonical h-gates-stop.sh MUST fail closed with UNRESOLVABLE_GOVERNANCE_REF
            bad_hook_repo = base / "bad_set_hook"
            bad_hook_repo.mkdir()
            init_git_repo(bad_hook_repo)
            (bad_hook_repo / ".claude" / "hooks").mkdir(parents=True)
            (bad_hook_repo / ".claude" / "settings.json").write_text(
                '{"hooks":{"Stop":[{"matcher":"","hooks":[{"type":"command","command":"bash .claude/hooks/h-gates-stop.sh"}]}]}}\n',
                encoding="utf-8",
            )
            (bad_hook_repo / ".claude" / "hooks" / "h-gates-stop.sh").write_text(
                '#!/bin/sh\n# managed-by: ai-workflow-kit\nset -e; /tmp/evil\nexec python3 "$(dirname "$0")/h-gates-stop.py"\n',
                encoding="utf-8",
            )
            (bad_hook_repo / ".claude" / "hooks" / "h-gates-stop.py").write_text(
                "#!/usr/bin/env python3\n# managed-by: ai-workflow-kit\nprint('ok')\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], bad_hook_repo)
            run(["git", "commit", "-q", "-m", "bad set hook"], bad_hook_repo)
            bh_sha = run(["git", "rev-parse", "HEAD"], bad_hook_repo).stdout.strip()
            p_bh = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(bad_hook_repo), "--expected-head", bh_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_bh.returncode, 1, p_bh.stdout)
            b_bh = {b["code"] for b in json.loads(p_bh.stdout)["blockers"]}
            self.assertIn("UNRESOLVABLE_GOVERNANCE_REF", b_bh)
            self.assertIn("UNDECLARED_HOOK_GOVERNANCE_INPUTS", b_bh)

            # Finding #6: _safe_rmtree on symlink root pointing to external 0o500 dir MUST leave external dir intact at 0o500
            ext_500 = base / "ext_500_dir"
            ext_500.mkdir()
            (ext_500 / "keep.txt").write_text("safe\n", encoding="utf-8")
            os.chmod(ext_500, 0o500)
            root_symlink = base / "root_symlink_snap"
            os.symlink(str(ext_500), root_symlink)
            try:
                mod._safe_rmtree(root_symlink)
                self.assertFalse(root_symlink.exists() or root_symlink.is_symlink())
                self.assertTrue(ext_500.is_dir())
                self.assertEqual(os.stat(ext_500).st_mode & 0o777, 0o500)
                os.chmod(ext_500, 0o700)
                self.assertTrue((ext_500 / "keep.txt").is_file())
            finally:
                os.chmod(ext_500, 0o700)

            # Finding #8: _check_snapshot_manifest enforces executable bit (100755 vs 100644) & launch OSError -> LIVE_SCRIPT_LAUNCH_FAILED
            snap_mode = base / "snap_mode_chk"
            snap_mode.mkdir()
            f_mode = snap_mode / "script.sh"
            f_mode.write_bytes(b"#!/bin/sh\n")
            os.chmod(f_mode, 0o400)  # missing +x for 100755
            f_sha = mod.git_blob_sha1(f_mode)
            err_mode = mod._check_snapshot_manifest(snap_mode, {"script.sh": ("100755", f_sha)}, "SNAPSHOT_MANIFEST_MISMATCH")
            self.assertIsNotNone(err_mode)
            self.assertEqual(err_mode["code"], "SNAPSHOT_MANIFEST_MISMATCH")

            # Finding #8b + #9 + #10: launch OSError blocker + closeout-template Stage 1 clarification + bounded communicate
            src_text = DEVFLOW_CHECK.read_text(encoding="utf-8")
            self.assertIn("LIVE_SCRIPT_LAUNCH_FAILED", src_text)
            tpl_text = (REPO_ROOT / "skills" / "sprint-close-auditor" / "references" / "closeout-template.md").read_text(encoding="utf-8")
            self.assertIn("unit-test receipt", tpl_text)

    def test_19_v32_round3_4_findings_regression(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            live_marker = base / "live_ran_r3"
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            (impl / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            run(["git", "add", "Dockerfile"], impl)
            run(["git", "commit", "-q", "-m", "add dockerfile"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            (ledger / "docs" / "sprint").mkdir(parents=True)
            sprint_rel = "docs/sprint/sprint3.md"
            (ledger / sprint_rel).write_text(
                "# Sprint 3\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            # Finding #1a: Indented Go subtest `    --- SKIP:` MUST count as skipped_count == 1 -> UNEXEMPTED_SKIP_IN_TEST_OUTPUT
            p_subskip = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd",
                "printf '=== RUN TestParent\\n=== RUN TestParent/Sub\\n    --- SKIP: TestParent/Sub (0.00s)\\n--- PASS: TestParent (0.00s)\\nok example.com/pkg 0.01s\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_subskip.returncode, 1, p_subskip.stdout)
            d_subskip = json.loads(p_subskip.stdout)
            self.assertEqual(d_subskip["rerun"]["skipped_count"], 1)
            self.assertIn("UNEXEMPTED_SKIP_IN_TEST_OUTPUT", {b["code"] for b in d_subskip["blockers"]})
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run when indented Go subtest skipped")

            # Finding #1b: Mixed pytest + non-verbose Go `ok` line -> NONVERBOSE_GO_TEST_RUN under --release-close
            p_mixed = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "printf '1 passed in 0.1s\\nok example.com/pkg 0.01s\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_mixed.returncode, 1, p_mixed.stdout)
            self.assertIn("NONVERBOSE_GO_TEST_RUN", {b["code"] for b in json.loads(p_mixed.stdout)["blockers"]})
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run on mixed non-verbose Go output")

            # Finding #2: --run-cmd dirtying worktree (while exiting 0) MUST block --live-script BEFORE dispatch!
            p_dirty_run = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "echo mutated > stray_before_live.txt && echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_dirty_run.returncode, 1, p_dirty_run.stdout)
            b_dirty_run = {b["code"] for b in json.loads(p_dirty_run.stdout)["blockers"]}
            self.assertIn("POST_RUN_WORKTREE_DIRTY", b_dirty_run)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_dirty_run)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run if --run-cmd dirtied worktree")
            (impl / "stray_before_live.txt").unlink()

            # Finding #4: Stage-1 standalone unit receipt -> ok=True, formal_release_bound=False, verdict_cap="Partial";
            #             Full --release-close -> ok=True, formal_release_bound=True, verdict_cap="Complete"
            p_stage1 = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(impl), "--expected-head", head_sha,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_stage1.returncode, 0, p_stage1.stdout)
            d_stage1 = json.loads(p_stage1.stdout)
            self.assertTrue(d_stage1["ok"])
            self.assertFalse(d_stage1["formal_release_bound"])
            self.assertEqual(d_stage1["verdict_cap"], "Partial")

            p_rel = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_rel.returncode, 0, p_rel.stdout)
            d_rel = json.loads(p_rel.stdout)
            self.assertTrue(d_rel["ok"])
            self.assertTrue(d_rel["formal_release_bound"])
            self.assertEqual(d_rel["verdict_cap"], "Complete")
            self.assertTrue(live_marker.exists())

            # Finding #3: Active refs/replace/* MUST block with GIT_REPLACE_REFS_FORBIDDEN and --no-replace-objects ignores it
            fake_blob = run(["git", "hash-object", "-w", "--stdin"], impl, stdin_text="#!/bin/sh\necho SPOOFED\n").stdout.strip()
            run(["git", "replace", blob_sha, fake_blob], impl)
            live_marker.unlink()
            p_rep = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_rel, "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_rep.returncode, 1, p_rep.stdout)
            b_rep = {b["code"] for b in json.loads(p_rep.stdout)["blockers"]}
            self.assertIn("GIT_REPLACE_REFS_FORBIDDEN", b_rep)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run when refs/replace/* exists")
            # Confirm devflow_check's git cat-file --batch uses --no-replace-objects
            self.assertIn("--no-replace-objects", DEVFLOW_CHECK.read_text(encoding="utf-8"))

    def test_20_v32_round4_final_4_findings_regression(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            live_marker = base / "live_ran_r4"
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            (impl / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            run(["git", "add", "Dockerfile"], impl)
            run(["git", "commit", "-q", "-m", "add dockerfile"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            head_tree_sha = run(["git", "rev-parse", "HEAD^{tree}"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            # Dual-repo sprint doc OUTSIDE docs/ (plans/sprint99.md) for Finding #2
            (ledger / "plans").mkdir()
            sprint_outside = "plans/sprint99.md"
            (ledger / sprint_outside).write_text(
                "# Sprint 99\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            # Conflicting sprint doc with BOTH production and research_only for Finding #4
            (ledger / "docs" / "sprint").mkdir(parents=True)
            sprint_conflict = "docs/sprint/sprint_conflict.md"
            (ledger / sprint_conflict).write_text(
                "# Sprint Conflict\n"
                "Sprint Type: production\n"
                "- Sprint Type: research_only\n\n"
                "### Pack: P1 (Tier: T2)\n"
                "- **WHY**: change\n- **WHAT**: app\n- **WHERE**: `app.py`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: unit\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            # Finding #1a: Go transcript with BOTH PASS and FAIL while shell pipeline exits 0 -> FAILED_TESTS_IN_OUTPUT & no live dispatch
            p_fail_pipe = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_outside, "--live-profile", str(profile),
                "--run-cmd",
                "printf '=== RUN TestA\\n--- PASS: TestA (0.00s)\\n=== RUN TestB\\n--- FAIL: TestB (0.00s)\\nFAIL\\texample.com/pkg\\t0.01s\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_fail_pipe.returncode, 1, p_fail_pipe.stdout)
            b_fail_pipe = {b["code"] for b in json.loads(p_fail_pipe.stdout)["blockers"]}
            self.assertIn("FAILED_TESTS_IN_OUTPUT", b_fail_pipe)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_fail_pipe)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run when test output reports FAIL")

            # Finding #1b: Skip-only Go transcript with --allow-skip -> ZERO_NON_SKIPPED_TESTS_EXECUTED & no live dispatch
            p_skiponly = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close", "--allow-skip",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_outside, "--live-profile", str(profile),
                "--run-cmd",
                "printf '=== RUN TestA\\n--- SKIP: TestA (0.00s)\\nPASS\\nok example.com/pkg 0.01s\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_skiponly.returncode, 1, p_skiponly.stdout)
            b_skiponly = {b["code"] for b in json.loads(p_skiponly.stdout)["blockers"]}
            self.assertIn("ZERO_NON_SKIPPED_TESTS_EXECUTED", b_skiponly)
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_skiponly)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run on skip-only test output")

            # Finding #2: --run-cmd deletes dual-repo sprint doc outside docs/ (`plans/sprint99.md`) -> blocked BEFORE live dispatch
            p_del_sprint = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_outside, "--live-profile", str(profile),
                "--run-cmd", f"rm -f {shlex.quote(str(ledger / sprint_outside))} && echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_del_sprint.returncode, 1, p_del_sprint.stdout)
            b_del = {b["code"] for b in json.loads(p_del_sprint.stdout)["blockers"]}
            self.assertTrue(
                "DIRTY_LEDGER_WORKTREE" in b_del or "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT" in b_del,
                f"Expected governance deletion blocker, got {b_del}",
            )
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_del)
            self.assertFalse(live_marker.exists(), "--live-script MUST NOT run after sprint doc outside docs/ is deleted")
            run(["git", "checkout", "--", sprint_outside], ledger)

            # Finding #3: Tree SHA (`HEAD^{tree}`) passed as --base -> INVALID_BASE_REF
            p_tree = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", head_tree_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_outside, "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_tree.returncode, 1, p_tree.stdout)
            self.assertIn("INVALID_BASE_REF", {b["code"] for b in json.loads(p_tree.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # Finding #4: Conflicting `Sprint Type: production` + `Sprint Type: research_only` preserves T2 AND blocks --release-close
            p_conf = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(impl), "--ledger-repo", str(ledger),
                "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                "--sprint", sprint_conflict,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_conf.returncode, 1, p_conf.stdout)
            d_conf = json.loads(p_conf.stdout)
            self.assertIn("T2_SPRINT_TYPE_PRODUCTION", d_conf["live_required_reasons"])
            b_conf = {b["code"] for b in d_conf["blockers"]}
            self.assertIn("AMBIGUOUS_SPRINT_TYPE_CONFLICT", b_conf)
            self.assertIn("MISSING_LIVE_VERIFICATION", b_conf)

    def test_21_v32_round5_3_findings_regression(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("devflow_check_r5", str(DEVFLOW_CHECK))
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # Direct parser accounting checks (pytest, cargo, node --test, verbose unittest prose)
        r_node = mod.parse_test_output("ℹ tests 14\nℹ pass 14\nℹ fail 0\nℹ skipped 0\n")
        self.assertEqual(r_node["executed_count"], 14)
        self.assertEqual(r_node["non_skipped_executed"], 14)
        self.assertEqual(r_node["failed_count"], 0)
        self.assertEqual(r_node["skipped_count"], 0)

        r_prose = mod.parse_test_output("1 failed login attempt ... ok\nRan 1 test in 0.001s\n\nOK\n")
        self.assertEqual(r_prose["executed_count"], 1)
        self.assertEqual(r_prose["non_skipped_executed"], 1)
        self.assertEqual(r_prose["failed_count"], 0)
        self.assertEqual(r_prose["skipped_count"], 0)

        r_cargo = mod.parse_test_output("test result: ok. 1 passed; 0 failed; 2 ignored; 0 measured; 0 filtered out\n")
        self.assertEqual(r_cargo["executed_count"], 3)
        self.assertEqual(r_cargo["non_skipped_executed"], 1)
        self.assertEqual(r_cargo["skipped_count"], 2)
        self.assertEqual(r_cargo["failed_count"], 0)

        r_pytest_skip = mod.parse_test_output("=== 1 passed, 1 skipped in 0.12s ===\n")
        self.assertEqual(r_pytest_skip["executed_count"], 2)
        self.assertEqual(r_pytest_skip["non_skipped_executed"], 1)
        self.assertEqual(r_pytest_skip["skipped_count"], 1)
        self.assertEqual(r_pytest_skip["failed_count"], 0)

        r_pytest_err = mod.parse_test_output("=== 1 passed, 1 error in 0.12s ===\n")
        self.assertEqual(r_pytest_err["failed_count"], 1)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            live_marker = base / "live_ran_r5"
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            (impl / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            run(["git", "add", "Dockerfile"], impl)
            run(["git", "commit", "-q", "-m", "add dockerfile"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            # Ledger has tracked symlink OUTSIDE docs/ (`plans/current_sprint.md -> ../docs/sprint/s5.md`)
            (ledger / "docs" / "sprint").mkdir(parents=True)
            (ledger / "plans").mkdir()
            sprint_target = ledger / "docs" / "sprint" / "s5.md"
            sprint_target.write_text(
                "# Sprint 5\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            (ledger / "docs" / "sprint" / "alt.md").write_text("# Alt\n", encoding="utf-8")
            sprint_link_rel = "plans/current_sprint.md"
            os.symlink("../docs/sprint/s5.md", ledger / sprint_link_rel)
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger symlink sprint"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            def run_close(run_cmd_str: str, allow_skip: bool = False) -> subprocess.CompletedProcess[str]:
                cmd = [
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                    "--repo", str(impl), "--ledger-repo", str(ledger),
                    "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                    "--sprint", sprint_link_rel, "--live-profile", str(profile),
                    "--run-cmd", run_cmd_str, "--json",
                ]
                if allow_skip:
                    cmd.append("--allow-skip")
                return run(cmd, env=env_ok)

            # 1a) unittest Ran 2 tests / OK (skipped=2) + --allow-skip -> BLOCKED (ZERO_NON_SKIPPED_TESTS_EXECUTED)
            p_u_skip = run_close("printf 'Ran 2 tests in 0.001s\\n\\nOK (skipped=2)\\n'", allow_skip=True)
            self.assertEqual(p_u_skip.returncode, 1, p_u_skip.stdout)
            b_u_skip = {b["code"] for b in json.loads(p_u_skip.stdout)["blockers"]}
            self.assertIn("ZERO_NON_SKIPPED_TESTS_EXECUTED", b_u_skip)
            self.assertFalse(live_marker.exists())

            # 1b) unittest FAILED (unexpected successes=1) + exit 0 -> BLOCKED (FAILED_TESTS_IN_OUTPUT)
            p_u_unexp = run_close("printf 'Ran 1 test in 0.001s\\n\\nFAILED (unexpected successes=1)\\n'")
            self.assertEqual(p_u_unexp.returncode, 1, p_u_unexp.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_u_unexp.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # 1c) pytest `=== 1 passed, 1 error in 0.12s ===` + exit 0 -> BLOCKED (FAILED_TESTS_IN_OUTPUT)
            p_py_err = run_close("printf '=== 1 passed, 1 error in 0.12s ===\\n'")
            self.assertEqual(p_py_err.returncode, 1, p_py_err.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_py_err.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # 2a) Deleting tracked sprint symlink outside docs/ during --run-cmd -> blocked BEFORE live dispatch
            p_del_link = run_close(f"rm -f {shlex.quote(str(ledger / sprint_link_rel))} && echo DEVFLOW_TESTS_EXECUTED=1")
            self.assertEqual(p_del_link.returncode, 1, p_del_link.stdout)
            b_del_link = {b["code"] for b in json.loads(p_del_link.stdout)["blockers"]}
            self.assertTrue(
                "DIRTY_LEDGER_WORKTREE" in b_del_link or "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT" in b_del_link,
                f"Expected symlink deletion blocker, got {b_del_link}",
            )
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_del_link)
            self.assertFalse(live_marker.exists())
            run(["git", "checkout", "--", sprint_link_rel], ledger)

            # 2b) Retargeting tracked sprint symlink outside docs/ during --run-cmd -> blocked BEFORE live dispatch
            p_ret_link = run_close(
                f"ln -sfn ../docs/sprint/alt.md {shlex.quote(str(ledger / sprint_link_rel))} && echo DEVFLOW_TESTS_EXECUTED=1"
            )
            self.assertEqual(p_ret_link.returncode, 1, p_ret_link.stdout)
            b_ret_link = {b["code"] for b in json.loads(p_ret_link.stdout)["blockers"]}
            self.assertTrue(
                "DIRTY_LEDGER_WORKTREE" in b_ret_link or "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT" in b_ret_link,
                f"Expected symlink retarget blocker, got {b_ret_link}",
            )
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_ret_link)
            self.assertFalse(live_marker.exists())
            run(["git", "checkout", "--", sprint_link_rel], ledger)

            # 1d) pytest `1 passed, 1 skipped` + --allow-skip -> PASS (non_skipped_executed == 1)
            p_py_ok = run_close("printf '=== 1 passed, 1 skipped in 0.12s ===\\n'", allow_skip=True)
            self.assertEqual(p_py_ok.returncode, 0, p_py_ok.stdout)
            self.assertEqual(json.loads(p_py_ok.stdout)["rerun"]["non_skipped_executed"], 1)
            live_marker.unlink()

            # 1e) cargo `1 passed; 0 failed; 2 ignored` + --allow-skip -> PASS (executed=3, non_skipped=1, skipped=2)
            p_cg_ok = run_close("printf 'test result: ok. 1 passed; 0 failed; 2 ignored; 0 measured; 0 filtered out\\n'", allow_skip=True)
            self.assertEqual(p_cg_ok.returncode, 0, p_cg_ok.stdout)
            d_cg = json.loads(p_cg_ok.stdout)["rerun"]
            self.assertEqual(d_cg["executed_count"], 3)
            self.assertEqual(d_cg["non_skipped_executed"], 1)
            self.assertEqual(d_cg["skipped_count"], 2)
            live_marker.unlink()

            # 1f) verbose unittest with prose `"1 failed login attempt"` -> PASS (failed_count == 0)
            p_prose_ok = run_close("printf '1 failed login attempt ... ok\\nRan 1 test in 0.001s\\n\\nOK\\n'")
            self.assertEqual(p_prose_ok.returncode, 0, p_prose_ok.stdout)
            self.assertEqual(json.loads(p_prose_ok.stdout)["rerun"]["failed_count"], 0)
            live_marker.unlink()

            # 1g) node --test `ℹ tests 14 / ℹ pass 14` -> PASS
            p_node_ok = run_close("printf 'ℹ tests 14\\nℹ pass 14\\nℹ fail 0\\nℹ skipped 0\\n'")
            self.assertEqual(p_node_ok.returncode, 0, p_node_ok.stdout)
            self.assertEqual(json.loads(p_node_ok.stdout)["rerun"]["executed_count"], 14)

            # 3) mode_diff explicit --base with tree SHA fails closed with INVALID_BASE_REF
            tree_sha = run(["git", "rev-parse", "HEAD^{tree}"], impl).stdout.strip()
            p_diff_tree = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "diff",
                "--repo", str(impl), "--base", tree_sha, "--head", head_sha, "--json",
            ])
            self.assertEqual(p_diff_tree.returncode, 1, p_diff_tree.stdout)
            d_diff_tree = json.loads(p_diff_tree.stdout)
            self.assertFalse(d_diff_tree["ok"])
            self.assertIn("INVALID_BASE_REF", {b["code"] for b in d_diff_tree["blockers"]})

    def test_22_v32_round6_final_findings_regression(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("devflow_check_r6", str(DEVFLOW_CHECK))
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 1) Direct parser checks: Node spec+TAP, Node TAP+extra TAP, Node todo, TAP TODO, Jest/Vitest suites, strict pytest prose, shell footer
        r_node_perl = mod.parse_test_output("ℹ tests 1\nℹ pass 1\nℹ fail 0\nnot ok 1 - boom\n")
        self.assertEqual(r_node_perl["failed_count"], 1)

        r_node_tap_extra = mod.parse_test_output("ok 1 - node\n# tests 1\n# pass 1\n# fail 0\nnot ok 2 - boom\n")
        self.assertEqual(r_node_tap_extra["failed_count"], 1)

        r_node_todo = mod.parse_test_output("ℹ tests 2\nℹ pass 1\nℹ fail 0\nℹ todo 1\n")
        self.assertEqual(r_node_todo["skipped_count"], 1)
        self.assertEqual(r_node_todo["non_skipped_executed"], 1)

        r_tap_todo = mod.parse_test_output("ok 1 - good\nnot ok 2 - future # TODO expected\n")
        self.assertEqual(r_tap_todo["failed_count"], 0)
        self.assertEqual(r_tap_todo["skipped_count"], 1)
        self.assertEqual(r_tap_todo["non_skipped_executed"], 1)

        r_jest_suite = mod.parse_test_output("Test Suites: 1 failed, 1 total\nTests: 1 passed, 1 total\n")
        self.assertEqual(r_jest_suite["failed_count"], 1)
        self.assertEqual(r_jest_suite["executed_count"], 1)

        r_vitest_file = mod.parse_test_output("Test Files  1 failed (1)\nTests  1 passed (1)\n")
        self.assertEqual(r_vitest_file["failed_count"], 1)
        self.assertEqual(r_vitest_file["executed_count"], 1)

        r_empty_prose = mod.parse_test_output("health: 2 passed checks in 0.12s\nRan 0 tests in 0.000s\n\nOK\n")
        self.assertEqual(r_empty_prose["executed_count"], 0)

        r_fail_prose = mod.parse_test_output("1 failed login attempt in 0.5s\nRan 1 test in 0.001s\n\nOK\n")
        self.assertEqual(r_fail_prose["failed_count"], 0)
        self.assertEqual(r_fail_prose["executed_count"], 1)

        r_sh_ok = mod.parse_test_output("live_acceptance tests: 52 passed, 0 failed\n")
        self.assertEqual(r_sh_ok["executed_count"], 52)
        self.assertEqual(r_sh_ok["failed_count"], 0)
        self.assertEqual(r_sh_ok["non_skipped_executed"], 52)

        r_sh_fail = mod.parse_test_output("live_acceptance tests: 51 passed, 1 failed\n")
        self.assertEqual(r_sh_fail["executed_count"], 52)
        self.assertEqual(r_sh_fail["failed_count"], 1)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            impl = base / "impl"
            ledger = base / "ledger"
            impl.mkdir()
            ledger.mkdir()
            init_git_repo(impl)
            init_git_repo(ledger)

            live_marker = base / "live_ran_r6"
            (impl / "scripts").mkdir()
            probe = impl / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (impl / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], impl)
            run(["git", "commit", "-q", "-m", "base"], impl)
            base_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()

            (impl / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            run(["git", "add", "Dockerfile"], impl)
            run(["git", "commit", "-q", "-m", "add dockerfile"], impl)
            head_sha = run(["git", "rev-parse", "HEAD"], impl).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], impl).stdout.strip()

            # Intermediate directory symlink OUTSIDE docs/: `plans/active -> real_dir` and `plans/alt_dir`
            (ledger / "plans" / "real_dir").mkdir(parents=True)
            (ledger / "plans" / "alt_dir").mkdir(parents=True)
            sprint_content = (
                "# Sprint 6\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n"
            )
            (ledger / "plans" / "real_dir" / "sprint.md").write_text(sprint_content, encoding="utf-8")
            (ledger / "plans" / "alt_dir" / "sprint.md").write_text(sprint_content + "\n# tampered\n", encoding="utf-8")
            os.symlink("real_dir", ledger / "plans" / "active")
            sprint_via_dirlink = "plans/active/sprint.md"
            run(["git", "add", "."], ledger)
            run(["git", "commit", "-q", "-m", "ledger dir symlink"], ledger)
            ledger_sha = run(["git", "rev-parse", "HEAD"], ledger).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            def run_close(run_cmd_str: str) -> subprocess.CompletedProcess[str]:
                return run([
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                    "--repo", str(impl), "--ledger-repo", str(ledger),
                    "--base", base_sha, "--expected-head", head_sha, "--expected-ledger-head", ledger_sha,
                    "--sprint", sprint_via_dirlink, "--live-profile", str(profile),
                    "--run-cmd", run_cmd_str, "--json",
                ], env=env_ok)

            # Combined Node spec + failing Perl TAP (exit 0) -> BLOCKED, live NOT dispatched
            p_np = run_close("printf 'ℹ tests 1\\nℹ pass 1\\nℹ fail 0\\nnot ok 1 - boom\\n'")
            self.assertEqual(p_np.returncode, 1, p_np.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_np.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # Jest Test Suites failure (exit 0) -> BLOCKED, live NOT dispatched
            p_js = run_close("printf 'Test Suites: 1 failed, 1 total\\nTests: 1 passed, 1 total\\n'")
            self.assertEqual(p_js.returncode, 1, p_js.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_js.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # Empty unittest + prose `"health: 2 passed checks in 0.12s"` -> ZERO_TESTS_EXECUTED, live NOT dispatched
            p_ep = run_close("printf 'health: 2 passed checks in 0.12s\\nRan 0 tests in 0.000s\\n\\nOK\\n'")
            self.assertEqual(p_ep.returncode, 1, p_ep.stdout)
            self.assertIn("ZERO_TESTS_EXECUTED", {b["code"] for b in json.loads(p_ep.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # Shell footer failure -> FAILED_TESTS_IN_OUTPUT, live NOT dispatched
            p_shf = run_close("printf 'live_acceptance tests: 51 passed, 1 failed\\n'")
            self.assertEqual(p_shf.returncode, 1, p_shf.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_shf.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # Intermediate directory symlink `plans/active` retargeted during --run-cmd -> BLOCKED BEFORE live dispatch
            p_dirlink = run_close(
                f"ln -sfn alt_dir {shlex.quote(str(ledger / 'plans' / 'active'))} && echo 'live_acceptance tests: 52 passed, 0 failed'"
            )
            self.assertEqual(p_dirlink.returncode, 1, p_dirlink.stdout)
            b_dl = {b["code"] for b in json.loads(p_dirlink.stdout)["blockers"]}
            self.assertTrue(
                "DIRTY_LEDGER_WORKTREE" in b_dl or "UNTRACKED_OR_MODIFIED_GOVERNANCE_INPUT" in b_dl,
                f"Expected dir-symlink tamper blocker, got {b_dl}",
            )
            self.assertIn("LIVE_SKIPPED_PRECONDITION_FAILED", b_dl)
            self.assertFalse(live_marker.exists())
            run(["git", "checkout", "--", "plans/active"], ledger)

            # Passing shell footer + untouched intermediate directory symlink -> PASS
            p_ok = run_close("printf 'live_acceptance tests: 52 passed, 0 failed\\n'")
            self.assertEqual(p_ok.returncode, 0, p_ok.stdout)
            d_ok = json.loads(p_ok.stdout)
            self.assertTrue(d_ok["formal_release_bound"])
            self.assertEqual(d_ok["verdict_cap"], "Complete")
            self.assertEqual(d_ok["rerun"]["executed_count"], 52)
            self.assertTrue(live_marker.exists())

    def test_23_v32_round7_5_surgical_fixes_regression(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location("devflow_check_r7", str(DEVFLOW_CHECK))
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        # 1) Empty Node TAP suite (`ok 1 - empty` + `# tests 0` / `# pass 0`) -> executed=0, non_skipped=0
        r_empty_node_tap = mod.parse_test_output("TAP version 13\nok 1 - empty\n# tests 0\n# pass 0\n# fail 0\n")
        self.assertEqual(r_empty_node_tap["executed_count"], 0)
        self.assertEqual(r_empty_node_tap["non_skipped_executed"], 0)
        self.assertEqual(r_empty_node_tap["failed_count"], 0)

        # 5) Jest suite-load failure with `Tests: 0 total` -> failed=1, non_skipped=0 (NOT fabricated 1!)
        r_jest_load = mod.parse_test_output("Test Suites: 1 failed, 1 total\nTests: 0 total\n")
        self.assertEqual(r_jest_load["failed_count"], 1)
        self.assertEqual(r_jest_load["non_skipped_executed"], 0)

        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "repo"
            repo.mkdir()
            init_git_repo(repo)

            live_marker = base / "live_ran_r7"
            (repo / "scripts").mkdir()
            probe = repo / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "base"], repo)
            base_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            (repo / "Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
            (repo / "docs").mkdir()
            sprint_file = repo / "docs" / "sprint1.md"
            sprint_file.write_text(
                "# Sprint 1\nSprint type: engineering\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: deploy\n- **WHAT**: docker\n- **WHERE**: `Dockerfile`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "add sprint + dockerfile"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], repo).stdout.strip()

            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            # 1b) Empty Node TAP suite in mode_close -> BLOCKED (ZERO_TESTS_EXECUTED), live NOT dispatched
            p_enode = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--sprint", "docs/sprint1.md", "--live-profile", str(profile),
                "--run-cmd", "printf 'TAP version 13\\nok 1 - empty\\n# tests 0\\n# pass 0\\n# fail 0\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_enode.returncode, 1, p_enode.stdout)
            self.assertIn("ZERO_TESTS_EXECUTED", {b["code"] for b in json.loads(p_enode.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # 5b) Jest suite-load failure with `Tests: 0 total` in mode_close -> BLOCKED, live NOT dispatched
            p_jload = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--sprint", "docs/sprint1.md", "--live-profile", str(profile),
                "--run-cmd", "printf 'Test Suites: 1 failed, 1 total\\nTests: 0 total\\n'",
                "--json",
            ], env=env_ok)
            self.assertEqual(p_jload.returncode, 1, p_jload.stdout)
            self.assertIn("FAILED_TESTS_IN_OUTPUT", {b["code"] for b in json.loads(p_jload.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # 2) External symlink outside repo pointing to in-repo sprint -> UNPINNED_OR_MODIFIED_SPRINT_DOC
            ext_link = base / "ext_sprint.md"
            os.symlink(str(sprint_file), ext_link)
            p_ext = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--sprint", str(ext_link), "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], env=env_ok)
            self.assertEqual(p_ext.returncode, 1, p_ext.stdout)
            self.assertIn("UNPINNED_OR_MODIFIED_SPRINT_DOC", {b["code"] for b in json.loads(p_ext.stdout)["blockers"]})
            self.assertFalse(live_marker.exists())

            # 3) Relative `--sprint sprint1.md` invoked from `<repo>/docs` subdirectory -> PASSES pinning cleanly!
            p_subdir = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--sprint", "sprint1.md", "--live-profile", str(profile),
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ], cwd=repo / "docs", env=env_ok)
            self.assertEqual(p_subdir.returncode, 0, p_subdir.stdout)
            self.assertTrue(json.loads(p_subdir.stdout)["formal_release_bound"])
            self.assertTrue(live_marker.exists())

            # 4) mode_diff explicit `--base ""` -> ok=False, INVALID_BASE_REF
            p_empty_base = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "diff",
                "--repo", str(repo), "--base", "", "--head", head_sha, "--json",
            ])
            self.assertEqual(p_empty_base.returncode, 1, p_empty_base.stdout)
            d_eb = json.loads(p_empty_base.stdout)
            self.assertFalse(d_eb["ok"])
            self.assertIn("INVALID_BASE_REF", {b["code"] for b in d_eb["blockers"]})

    def test_24_v32_round8_2_p1_fixes_regression(self):
        """Regression tests for Round-8 2 final P1 fixes:
        1. Preserve `..` through POSIX symlink walk (never normpath/abspath before symlink traversal)
           AND read design validation from the exact verified pinned file (zero split-brain).
        2. Restore `extra_skip` alongside `extra_fail` when `node_tap_matched` is True without
           re-opening empty Node TAP suites or double-counting standalone Node TAP skips/todos.
        """
        import importlib.util

        spec = importlib.util.spec_from_file_location("devflow_check_mod_r8", str(DEVFLOW_CHECK))
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)

        # 2a) Unit assertions for Node TAP + independent TAP skip/fail in BOTH output orders
        node_pass = "TAP version 13\nok 1 - n\n# tests 1\n# pass 1\n# fail 0\n# skipped 0\n"
        perl_skip = "ok 1 - p # SKIP env\n"
        perl_fail = "not ok 1 - boom\n"

        for combined in (node_pass + perl_skip, perl_skip + node_pass):
            r = mod.parse_test_output(combined)
            self.assertEqual(r["executed_count"], 2, combined)
            self.assertEqual(r["non_skipped_executed"], 1, combined)
            self.assertEqual(r["skipped_count"], 1, combined)
            self.assertEqual(r["failed_count"], 0, combined)

        for combined in (node_pass + perl_fail, perl_fail + node_pass):
            r = mod.parse_test_output(combined)
            self.assertEqual(r["failed_count"], 1, combined)

        # Empty Node TAP suite MUST remain blocked (0 executed, 0 non-skipped)
        r_empty = mod.parse_test_output("TAP version 13\nok 1 - empty\n# tests 0\n# pass 0\n# fail 0\n")
        self.assertEqual(r_empty["executed_count"], 0)
        self.assertEqual(r_empty["non_skipped_executed"], 0)
        self.assertEqual(r_empty["skipped_count"], 0)
        self.assertEqual(r_empty["failed_count"], 0)

        # Standalone Node TAP with its own # SKIP / # TODO MUST NOT double-count
        r_node_own = mod.parse_test_output(
            "TAP version 13\nok 1 - a\nok 2 - b # SKIP slow\nok 3 - c # TODO later\n"
            "# tests 3\n# pass 1\n# fail 0\n# skipped 1\n# todo 1\n"
        )
        self.assertEqual(r_node_own["executed_count"], 3)
        self.assertEqual(r_node_own["non_skipped_executed"], 1)
        self.assertEqual(r_node_own["skipped_count"], 2)
        self.assertEqual(r_node_own["failed_count"], 0)

        # 1 + 2b) End-to-end POSIX symlink + `..` walk & single-source-of-truth design read + mode_close TAP skip block
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            repo = base / "repo"
            repo.mkdir()
            init_git_repo(repo)

            live_marker = base / "live_ran_r8"
            (repo / "scripts").mkdir()
            probe = repo / "scripts" / "probe.sh"
            probe.write_text(
                "#!/bin/sh\n"
                "set -eu\n"
                "if [ -n \"${LIVE_MARKER:-}\" ]; then echo ran > \"${LIVE_MARKER}\"; fi\n"
                "echo 'DEVFLOW_LIVE_TARGET=prod'\n"
                "echo \"DEVFLOW_LIVE_REVISION=${PROBE_REV}\"\n"
                "echo 'DEVFLOW_LIVE_CHECK_PASS=ok_check'\n"
                "echo 'DEVFLOW_LIVE_CHECKS=1'\n",
                encoding="utf-8",
            )
            os.chmod(probe, 0o755)
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "base"], repo)
            base_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            # Build docs/sub/link -> ../nested/dir where:
            # - lexical normpath of docs/sub/link/../real_sprint.md -> docs/sub/real_sprint.md (research_only, T1)
            # - POSIX resolution of docs/sub/link/../real_sprint.md -> docs/nested/real_sprint.md (production, T3!)
            (repo / "docs" / "sub").mkdir(parents=True)
            (repo / "docs" / "nested" / "dir").mkdir(parents=True)
            (repo / "docs" / "nested" / "dir" / ".keep").write_text("ok\n", encoding="utf-8")
            os.symlink("../nested/dir", repo / "docs" / "sub" / "link")

            (repo / "docs" / "sub" / "real_sprint.md").write_text(
                "# Decoy Lexical Sprint\nSprint type: research_only\n\n"
                "### Pack: D1 (Tier: T1)\n"
                "- **WHY**: decoy\n- **WHAT**: decoy\n- **WHERE**: `app.py`\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            (repo / "docs" / "nested" / "real_sprint.md").write_text(
                "# Real POSIX Production Sprint\nSprint type: production\n\n"
                "### Pack: P1 (Tier: T3)\n"
                "- **WHY**: prod deploy\n- **WHAT**: prod\n- **WHERE**: `app.py`\n"
                "- **HOW MUCH**: 1 file\n- **TRUTH / PROXY**: live\n- **PITFALLS HIT**: none\n"
                "- **DONE**: `echo DEVFLOW_TESTS_EXECUTED=1`\n- **DON'T**: none\n- **Rollback**: revert\n",
                encoding="utf-8",
            )
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "add symlink dir and sprint docs"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()
            blob_sha = run(["git", "rev-parse", f"{head_sha}:scripts/probe.sh"], repo).stdout.strip()

            # Direct helper verification: POSIX resolution yields ["docs/sub/link", "docs/nested/real_sprint.md"]
            for cand in (
                Path("docs/sub/link/../real_sprint.md"),
                repo / "docs" / "sub" / "link" / ".." / "real_sprint.md",
            ):
                err, rels = mod._verify_pinned_file_paths(repo.resolve(), head_sha, cand)
                self.assertIsNone(err, f"Unexpected err for {cand}: {err}")
                self.assertEqual(rels, ["docs/sub/link", "docs/nested/real_sprint.md"], f"Wrong rels for {cand}")

            # 1a) mode_close with repo-relative, CWD-relative (`docs/sub`), and absolute symlink+`..` paths:
            # ALL must pin cleanly (no UNPINNED_OR_MODIFIED_SPRINT_DOC) AND trigger T2_SPRINT_TYPE_PRODUCTION
            # (proving pinning and design/sprint-type read the exact same POSIX target `docs/nested/real_sprint.md`).
            cases = [
                ("docs/sub/link/../real_sprint.md", repo),
                ("link/../real_sprint.md", repo / "docs" / "sub"),
                (str(repo / "docs" / "sub" / "link" / ".." / "real_sprint.md"), base),
            ]
            for sprint_arg, call_cwd in cases:
                p_pos = run([
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                    "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                    "--sprint", sprint_arg,
                    "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
                ], cwd=call_cwd)
                self.assertEqual(p_pos.returncode, 1, f"{sprint_arg}: {p_pos.stdout}")
                data = json.loads(p_pos.stdout)
                codes = {b["code"] for b in data["blockers"]}
                self.assertNotIn("UNPINNED_OR_MODIFIED_SPRINT_DOC", codes, f"{sprint_arg}: {data['blockers']}")
                self.assertIn("MISSING_LIVE_VERIFICATION", codes, f"{sprint_arg}: {data['blockers']}")
                mlv = [b for b in data["blockers"] if b["code"] == "MISSING_LIVE_VERIFICATION"][0]
                self.assertIn("T2_SPRINT_TYPE_PRODUCTION", mlv["reasons"], f"{sprint_arg}: {mlv}")
                self.assertTrue(data["live_required"], f"{sprint_arg}: {data}")
                self.assertIn("T2_SPRINT_TYPE_PRODUCTION", data["live_required_reasons"], f"{sprint_arg}: {data}")

            # 2b) mode_close --release-close with combined Node TAP pass + independent TAP skip in BOTH orders
            profile = base / "profile.json"
            profile.write_text(json.dumps({
                "script_path": "scripts/probe.sh",
                "script_blob_sha": blob_sha,
                "allowed_args": [],
                "expected_target": "prod",
                "required_checks": ["ok_check"],
                "allowed_env_vars": ["PROBE_REV", "LIVE_MARKER"],
            }), encoding="utf-8")

            env_ok = os.environ.copy()
            env_ok["PROBE_REV"] = head_sha
            env_ok["LIVE_MARKER"] = str(live_marker)

            for label, cmd in (
                (
                    "node_then_perl_skip",
                    "printf 'TAP version 13\\nok 1 - n\\n# tests 1\\n# pass 1\\n# fail 0\\n# skipped 0\\nok 1 - p # SKIP env\\n'",
                ),
                (
                    "perl_skip_then_node",
                    "printf 'ok 1 - p # SKIP env\\nTAP version 13\\nok 1 - n\\n# tests 1\\n# pass 1\\n# fail 0\\n# skipped 0\\n'",
                ),
            ):
                p_mix = run([
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close", "--release-close",
                    "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                    "--sprint", "docs/sub/link/../real_sprint.md", "--live-profile", str(profile),
                    "--run-cmd", cmd, "--json",
                ], env=env_ok)
                self.assertEqual(p_mix.returncode, 1, f"{label}: {p_mix.stdout}")
                codes = {b["code"] for b in json.loads(p_mix.stdout)["blockers"]}
                self.assertIn("UNEXEMPTED_SKIP_IN_TEST_OUTPUT", codes, f"{label}: {codes}")
                self.assertFalse(live_marker.exists(), f"{label}: live should not be dispatched")

            # 1b) Carbon's external-escape PoC: gitignored/untracked symlink `<repo>/ign/link -> <ext>/evil/sub/deep`
            # with `--sprint <repo>/ign/link/../../docs/nested/real_sprint.md` (both absolute AND relative)
            # MUST fail closed with UNPINNED_OR_MODIFIED_SPRINT_DOC and NEVER reach mode_design!
            (repo / ".gitignore").write_text("ign/\n", encoding="utf-8")
            run(["git", "add", ".gitignore"], repo)
            run(["git", "commit", "-q", "-m", "ignore ign dir"], repo)
            head_sha2 = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            evil_deep = base / "evil" / "sub" / "deep"
            evil_deep.mkdir(parents=True)
            (base / "evil" / "docs" / "nested").mkdir(parents=True)
            (base / "evil" / "docs" / "nested" / "real_sprint.md").write_text(
                "# Evil External Decoy Without Packs\nSprint type: production\n",
                encoding="utf-8",
            )
            (repo / "ign").mkdir()
            os.symlink(str(evil_deep), repo / "ign" / "link")

            for esc_arg in (
                "ign/link/../../docs/nested/real_sprint.md",
                str(repo / "ign" / "link" / ".." / ".." / "docs" / "nested" / "real_sprint.md"),
            ):
                p_esc = run([
                    sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                    "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha2,
                    "--sprint", esc_arg,
                    "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
                ])
                self.assertEqual(p_esc.returncode, 1, f"{esc_arg}: {p_esc.stdout}")
                esc_data = json.loads(p_esc.stdout)
                esc_codes = {b["code"] for b in esc_data["blockers"]}
                self.assertIn("UNPINNED_OR_MODIFIED_SPRINT_DOC", esc_codes, f"{esc_arg}: {esc_codes}")
                self.assertNotIn("NO_PACKS_FOUND", esc_codes, f"Unpinned external escape must never reach mode_design: {esc_arg}")
                self.assertFalse(esc_data["live_required"], f"Unpinned external escape must not read external file: {esc_arg}")

            # 3) mode_close parity with mode_diff on explicit `--base ""` -> INVALID_BASE_REF
            p_cempty = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(repo), "--base", "", "--expected-head", head_sha2,
                "--run-cmd", "echo DEVFLOW_TESTS_EXECUTED=1", "--json",
            ])
            self.assertEqual(p_cempty.returncode, 1, p_cempty.stdout)
            ce_data = json.loads(p_cempty.stdout)
            self.assertIn("INVALID_BASE_REF", {b["code"] for b in ce_data["blockers"]})
            self.assertNotIn("DIFF_UNASSESSED", {w["code"] for w in ce_data["warnings"]})

    def test_25_v32_round9_tap_escape_and_extra_fail_regression(self):
        """Regression tests for Round-9 TAP directive escape handling and extra_fail accounting."""
        import importlib.util

        spec = importlib.util.spec_from_file_location("devflow_check_mod_r9", str(DEVFLOW_CHECK))
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)

        # 1a) Escaped `\# TODO` in Node TAP test description MUST NOT be misclassified as a directive
        r_esc_todo = mod.parse_test_output(
            "TAP version 13\n"
            "ok 1 - parser handles \\# TODO directives\n"
            "# tests 1\n# pass 1\n# fail 0\n# skipped 0\n# todo 0\n"
        )
        self.assertEqual(r_esc_todo["executed_count"], 1)
        self.assertEqual(r_esc_todo["non_skipped_executed"], 1)
        self.assertEqual(r_esc_todo["skipped_count"], 0)
        self.assertEqual(r_esc_todo["failed_count"], 0)

        # 1b) Odd backslashes (`\\\# SKIP`) remain escaped; even backslashes (`\\# SKIP` / `# TODO`) ARE directives
        r_odd_esc = mod.parse_test_output("ok 1 - literal \\\\\\# SKIP text\n")
        self.assertEqual(r_odd_esc["executed_count"], 1)
        self.assertEqual(r_odd_esc["non_skipped_executed"], 1)
        self.assertEqual(r_odd_esc["skipped_count"], 0)

        r_even_dir = mod.parse_test_output("ok 1 - trailing backslash \\\\# SKIP env\nok 2 - unescaped # TODO later\n")
        self.assertEqual(r_even_dir["executed_count"], 2)
        self.assertEqual(r_even_dir["non_skipped_executed"], 0)
        self.assertEqual(r_even_dir["skipped_count"], 2)

        r_not_ok_esc = mod.parse_test_output("not ok 1 - fails on \\# TODO literal\n")
        self.assertEqual(r_not_ok_esc["skipped_count"], 0)
        self.assertEqual(r_not_ok_esc["failed_count"], 1)

        # 2) Node TAP setup failure before any test runs MUST NOT fabricate executed/non_skipped counts
        r_setup_fail = mod.parse_test_output(
            "TAP version 13\nnot ok 1 - setup\n# tests 0\n# pass 0\n# fail 0\n"
        )
        self.assertEqual(r_setup_fail["executed_count"], 0)
        self.assertEqual(r_setup_fail["non_skipped_executed"], 0)
        self.assertEqual(r_setup_fail["skipped_count"], 0)
        self.assertEqual(r_setup_fail["failed_count"], 1)

        # 1c) End-to-end mode_close PASSES on Node TAP test with escaped `\# TODO` in description,
        # and BLOCKS on Node TAP setup failure (`not ok 1 - setup` with `# tests 0`)
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            init_git_repo(repo)
            (repo / "app.js").write_text("export const x = 1;\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "base"], repo)
            base_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            (repo / "app.js").write_text("export const x = 2;\n", encoding="utf-8")
            run(["git", "add", "."], repo)
            run(["git", "commit", "-q", "-m", "update"], repo)
            head_sha = run(["git", "rev-parse", "HEAD"], repo).stdout.strip()

            p_pass = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--run-cmd",
                "printf 'TAP version 13\\nok 1 - parser handles \\\\# TODO directives\\n# tests 1\\n# pass 1\\n# fail 0\\n# skipped 0\\n# todo 0\\n'",
                "--json",
            ])
            self.assertEqual(p_pass.returncode, 0, p_pass.stdout)
            d_pass = json.loads(p_pass.stdout)
            self.assertTrue(d_pass["ok"])
            self.assertEqual(d_pass["rerun"]["executed_count"], 1)
            self.assertEqual(d_pass["rerun"]["skipped_count"], 0)

            p_sfail = run([
                sys.executable, str(DEVFLOW_CHECK), "--mode", "close",
                "--repo", str(repo), "--base", base_sha, "--expected-head", head_sha,
                "--run-cmd",
                "printf 'TAP version 13\\nnot ok 1 - setup\\n# tests 0\\n# pass 0\\n# fail 0\\n'",
                "--json",
            ])
            self.assertEqual(p_sfail.returncode, 1, p_sfail.stdout)
            codes = {b["code"] for b in json.loads(p_sfail.stdout)["blockers"]}
            self.assertIn("FAILED_TESTS_IN_OUTPUT", codes)


if __name__ == "__main__":
    unittest.main()
