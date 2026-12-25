"""Connected workflow: real CLI subprocess, real git identity, local store, backup -> drill.

The temp tree is its own git repo so source identity and class T are exercised for real.
"""
import tests._isolation  # noqa: F401 - must precede any backend import
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

from offsite_backup.__main__ import Paths
import uuid
from unittest import mock

from tests.offsite_backup_fixtures import add_trade, build_backend_with_ledger

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tree_digest(root: str) -> dict:
    out = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            p = os.path.join(dirpath, name)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = hashlib.sha256(f.read()).hexdigest()
    return out


# Test-only: runs the real CLI entry point in a subprocess with a session-local mutex injected through
# main(lock=...). The production CLI has no option to change its mutex (X-35).
TEST_LOCK_PREFIX = "Local\\trading_app_offsite_backup_test_"
_CLI_WITH_TEST_LOCK = (
    "import sys\n"
    "from offsite_backup.__main__ import main\n"
    "from offsite_backup.lock import NamedMutexLock\n"
    "sys.exit(main(sys.argv[2:], lock=NamedMutexLock(sys.argv[1])))\n"
)


def run_cli(backend: str, *argv: str) -> subprocess.CompletedProcess:
    """Run the CLI with its own session-local test mutex, so concurrent test runs never contend.

    The real CLI needs the Windows named mutex; elsewhere it fails closed (lock_unavailable, X-29), so these
    end-to-end runs are Windows-only. Portable coverage of the same paths uses a fake lock in test_offsite_backup_cli.
    """
    if sys.platform != "win32":
        raise unittest.SkipTest("real CLI run needs the Windows named mutex (fails closed elsewhere, X-29)")
    lock = TEST_LOCK_PREFIX + uuid.uuid4().hex
    return subprocess.run([sys.executable, "-c", _CLI_WITH_TEST_LOCK, lock, "--backend-dir", backend, *argv],
                          cwd=BACKEND, capture_output=True, text=True, timeout=300)


def git(repo: str, *args: str) -> str:
    return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                           "-c", "commit.gpgsign=false", *args],
                          capture_output=True, check=True, text=True).stdout.strip()


class E2ETests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        self.backend = build_backend_with_ledger(self.repo)
        with open(os.path.join(self.backend, "requirements.txt"), "w") as f:
            f.write("boto3==1.42.83\n")
        with open(os.path.join(self.repo, ".gitignore"), "w") as f:
            f.write("backend/*.json\nbackend/trading.db*\nbackend/data/history/\nbackend/data/trade_history/\n"
                    "backend/data/models/\nbackend/data/__pycache__/\nbackend/offsite_backup_*\nbackend/.offsite*\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "fixture")
        self.sha = git(self.repo, "rev-parse", "HEAD")
        self.store = os.path.join(self.tmp.name, "store")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cli(self, *argv: str) -> subprocess.CompletedProcess:
        return run_cli(self.backend, *argv)

    def test_e2e_backup_drill_local(self) -> None:
        add_trade(os.path.join(self.backend, "trading.db"), 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        before = tree_digest(self.repo)
        b = self.cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(b.returncode, 0, b.stderr)
        with open(Paths(self.backend).status_for(f"local:{self.store}")) as f:  # that store's record
            st = json.load(f)
        self.assertEqual(st["last_success_source_sha"], self.sha)
        d = self.cli("drill", "--store", f"local:{self.store}", "--generation", st["last_success_generation"],
                     "--target", os.path.join(self.tmp.name, "t1"), "--expect-digest", st["last_success_digest"],
                     "--expect-sha", self.sha)
        self.assertEqual(d.returncode, 0, d.stderr)
        rep = json.loads(d.stdout)
        self.assertEqual(rep["label"], "structural-recovery")
        base = os.path.join(self.tmp.name, "baseline_v1.json")
        with open(base, "w") as f:
            json.dump({"version": 1, "entries": rep["discrepancies"]}, f)
        d2 = self.cli("drill", "--store", f"local:{self.store}", "--generation", st["last_success_generation"],
                      "--target", os.path.join(self.tmp.name, "t2"), "--expect-digest", st["last_success_digest"],
                      "--expect-sha", self.sha, "--baseline", base,
                      "--baseline-sha256", hashlib.sha256(open(base, "rb").read()).hexdigest())
        self.assertEqual(json.loads(d2.stdout)["label"], "recovery-point")
        after = tree_digest(self.repo)
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        expected_new = {os.path.relpath(p, self.repo) for p in
                        (Paths(self.backend).status_for(f"local:{self.store}"),
                         os.path.join(self.backend, ".offsite_backup.lock"))}  # never the production record
        self.assertTrue(changed <= expected_new, changed)
        self.assertFalse(os.path.exists(os.path.join(self.backend, ".offsite_staging", st["last_success_generation"])))

    def test_e2e_dirty_tracked_source_refuses(self) -> None:
        with open(os.path.join(self.backend, "data", "module.py"), "a") as f:
            f.write("# local edit\n")
        b = self.cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(b.returncode, 2, b.stderr)
        self.assertIn("data/module.py", b.stderr)


class ModuleEntryPointTests(unittest.TestCase):
    """`python -m offsite_backup` must actually run main(). The e2e runs inject a test mutex through a wrapper, so
    this checks the real module entry point; `status` takes no lock, so it is safe on every platform."""

    def test_python_dash_m_runs_main(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        backend = build_backend_with_ledger(tmp.name)
        r = subprocess.run([sys.executable, "-m", "offsite_backup", "--backend-dir", backend, "status"],
                           cwd=BACKEND, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("stale", json.loads(r.stdout))


class TestLockIsolationTests(unittest.TestCase):
    """Root cause of a 2026-12-20 flake: concurrent test runs shared the production mutex and one saw
    skipped-overlap (exit 3). Test runs now use a session-local test mutex instead."""

    @unittest.skipUnless(sys.platform == "win32", "named mutex is Windows-only")
    def test_backup_succeeds_while_production_mutex_is_held(self) -> None:
        from offsite_backup.lock import BUSY, NamedMutexLock
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = os.path.join(tmp.name, "repo")
        os.makedirs(repo)
        backend = build_backend_with_ledger(repo)
        with open(os.path.join(backend, "requirements.txt"), "w") as f:
            f.write("boto3==1.42.83\n")
        with open(os.path.join(repo, ".gitignore"), "w") as f:
            f.write("backend/*.json\nbackend/trading.db*\nbackend/data/history/\nbackend/data/trade_history/\n"
                    "backend/data/models/\nbackend/data/__pycache__/\nbackend/offsite_backup_*\nbackend/.offsite*\n")
        git(repo, "init", "-q")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "fixture")
        held = NamedMutexLock()
        if held.acquire() == BUSY:
            self.skipTest("production mutex is in use by another process")
        try:
            b = run_cli(backend, "backup", "--store", "local:" + os.path.join(tmp.name, "store"))
        finally:
            held.release()
        self.assertEqual(b.returncode, 0, b.stderr)


class SourceIdentityTests(unittest.TestCase):
    """X-30: runtime data churn is not source dirtiness; tracked S members are still captured."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        self.backend = build_backend_with_ledger(self.repo)
        with open(os.path.join(self.backend, "requirements.txt"), "w") as f:
            f.write("boto3==1.42.83\n")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("readme\n")
        with open(os.path.join(self.repo, ".gitignore"), "w") as f:
            f.write("backend/learning.json\nbackend/trading.db*\nbackend/data/history/\nbackend/data/trade_history/\n"
                    "backend/data/models/\nbackend/data/__pycache__/\nbackend/data/sectors.json\n"
                    "backend/offsite_backup_*\nbackend/.offsite*\n")
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")  # tracks risk_assessment.json, data/agent_picks.json, data/scan_cache.json
        git(self.repo, "commit", "-q", "-m", "fixture")
        self.assertIn("backend/risk_assessment.json", git(self.repo, "ls-files"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def edit(self, rel: str, text: str) -> None:
        with open(os.path.join(self.repo, *rel.split("/")), "w") as f:
            f.write(text)

    def test_clean_checkout_not_dirty(self) -> None:
        from offsite_backup.backup import source_identity
        self.assertFalse(source_identity(self.repo).dirty)

    def test_runtime_only_changes_keep_source_clean(self) -> None:
        from offsite_backup.backup import source_identity
        self.edit("backend/risk_assessment.json", '{"trade_log": {"x": []}}')
        self.edit("backend/data/agent_picks.json", '{"picks": [1]}')
        self.edit("backend/data/scan_cache.json", '{"c": 2}')
        self.assertFalse(source_identity(self.repo).dirty)

    def test_genuine_source_edit_is_dirty(self) -> None:
        from offsite_backup.backup import source_identity
        for rel in ("README.md", "backend/data/module.py", "backend/requirements.txt"):
            git(self.repo, "checkout", "--", ".")
            self.edit(rel, "changed\n")
            self.assertTrue(source_identity(self.repo).dirty, rel)

    def test_rename_source_to_runtime_location_is_dirty(self) -> None:
        """X-36: moving a source module into a runtime-class folder removes it from its import location."""
        from offsite_backup.backup import source_identity
        git(self.repo, "mv", "-f", "backend/data/module.py", "backend/data/models/module.py")
        self.assertIn("R", git(self.repo, "status", "--porcelain", "--untracked-files=no"))
        self.assertTrue(source_identity(self.repo).dirty)

    def test_rename_runtime_to_source_location_is_dirty(self) -> None:
        from offsite_backup.backup import source_identity
        git(self.repo, "mv", "backend/risk_assessment.json", "backend/data/new_module.py")
        self.assertTrue(source_identity(self.repo).dirty)

    def test_rename_runtime_to_runtime_stays_clean(self) -> None:
        from offsite_backup.backup import source_identity
        git(self.repo, "mv", "-f", "backend/data/agent_picks.json", "backend/data/sectors.json")
        self.assertIn("R", git(self.repo, "status", "--porcelain", "--untracked-files=no"))
        self.assertFalse(source_identity(self.repo).dirty)

    def test_tracked_clean_state_member_is_captured(self) -> None:
        from offsite_backup.capture import enumerate_members
        members, unknown = enumerate_members(self.backend)  # real git: risk_assessment.json is tracked and clean
        self.assertEqual(members.get("risk_assessment.json"), "S")
        self.assertNotIn("data/module.py", members)  # T: tracked clean source not captured
        self.assertEqual(unknown, [])

    def test_runtime_changes_then_drill_is_not_failed(self) -> None:
        self.edit("backend/risk_assessment.json", '{"trade_log": {"x": []}, "regime_log": []}')
        store = os.path.join(self.tmp.name, "store")
        b = run_cli(self.backend, "backup", "--store", f"local:{store}")
        self.assertEqual(b.returncode, 0, b.stderr)
        with open(Paths(self.backend).status_for(f"local:{store}")) as f:  # that store's record
            st = json.load(f)
        d = run_cli(self.backend, "drill", "--store", f"local:{store}", "--generation",
                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "t"),
                    "--expect-digest", st["last_success_digest"], "--expect-sha", git(self.repo, "rev-parse", "HEAD"))
        rep = json.loads(d.stdout)
        self.assertIs(rep["tier1"]["R7_source_clean"], True)
        self.assertNotEqual(rep["label"], "failed")


class SourceChangesParserTests(unittest.TestCase):
    def test_parser(self) -> None:
        from offsite_backup.backup import source_changes
        z = "\0".join([" M backend/data/agent_picks.json", " M backend/risk_assessment.json",
                        " M backend/trading.db", " M backend/data/history/AAA.parquet", "M  backend/main.py",
                        "R  backend/new.py", "backend/old.py", " M README.md", "", "x"])
        self.assertEqual(source_changes(z), ["backend/main.py", "backend/new.py", "backend/old.py", "README.md"])
        self.assertEqual(source_changes(""), [])
        self.assertEqual(source_changes(" M backend/data/module.py"), ["backend/data/module.py"])
        self.assertEqual(source_changes("C  backend/x.py\0backend/y.py\0 M backend/learning.json"), ["backend/x.py"])

    def test_rename_evaluates_both_paths(self) -> None:
        """X-36: a rename removes its original path, so both sides are judged; a copy leaves the original intact."""
        from offsite_backup.backup import source_changes
        cases = {  # porcelain -z (destination first, then original) -> source changes
            "R  backend/data/models/module.py\0backend/data/module.py\0": ["backend/data/module.py"],  # source -> runtime
            "R  backend/data/new_module.py\0backend/risk_assessment.json\0": ["backend/data/new_module.py"],  # runtime -> source
            "R  backend/data/sectors.json\0backend/data/agent_picks.json\0": [],  # runtime -> runtime
            "R  backend/data/history/B.parquet\0backend/data/history/A.parquet\0": [],
            "RM backend/data/models/m.py\0backend/main.py\0": ["backend/main.py"],
            "C  backend/data/models/copy.py\0backend/data/module.py\0": [],  # copy: the source file is still in place
            "R  docs/x.md\0README.md\0": ["docs/x.md", "README.md"],
            # worktree-column renames (git shows " R" for intent-to-add renames): status is both columns
            " R backend/data/sectors.json\0backend/data/agent_picks.json\0": [],
            " R backend/data/models/module.py\0backend/data/module.py\0": ["backend/data/module.py"],
        }
        for z, expected in cases.items():
            self.assertEqual(source_changes(z), expected, z)


class BackupRound3GapTests(unittest.TestCase):
    """X-34 round 3 survivors in backup.py."""

    def test_git_status_failure_refuses_not_clean(self) -> None:
        from offsite_backup import backup as b

        def fake(argv, capture_output, check):
            if "status" in argv:
                if check:
                    raise subprocess.CalledProcessError(128, argv)
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal")
            return subprocess.CompletedProcess(argv, 0, b"a" * 40 + b"\n", b"")
        with mock.patch.object(b.subprocess, "run", fake):
            with self.assertRaises(b.SourceIdentityError):
                b.source_identity("C:/nowhere")

    def test_repo_without_commits_raises(self) -> None:
        """rev-parse HEAD fails on an unborn branch while git status succeeds: never build an identity."""
        from offsite_backup import backup as b
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, "backend"))
        with open(os.path.join(tmp.name, "backend", "requirements.txt"), "w") as f:
            f.write("boto3==1.42.83\n")  # everything else an identity needs is present
        git(tmp.name, "init", "-q")
        with self.assertRaises(b.SourceIdentityError):
            b.source_identity(tmp.name)

    def test_parser_short_entries_and_one_char_paths(self) -> None:
        from offsite_backup.backup import source_changes
        self.assertEqual(source_changes(" M a"), ["a"])
        self.assertEqual(source_changes("\0".join(["M  ", " M README.md"])), ["README.md"])

    def test_staging_cleanup_never_leaves_its_root(self) -> None:
        from offsite_backup.backup import _remove_run_dir
        with tempfile.TemporaryDirectory() as tmp:
            root, outside, inside = (os.path.join(tmp, n) for n in ("staging", "outside", os.path.join("staging", "run")))
            for d in (outside, inside):
                os.makedirs(d)
            _remove_run_dir(root, outside)
            _remove_run_dir(root, root)
            self.assertTrue(os.path.isdir(outside))
            self.assertTrue(os.path.isdir(root))
            _remove_run_dir(root, inside)
            self.assertFalse(os.path.exists(inside))


if __name__ == "__main__":
    unittest.main()
