"""Connected workflow: real CLI subprocess, real git identity, local store, backup -> drill.

The temp tree is its own git repo so source identity and class T are exercised for real.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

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
        return subprocess.run([sys.executable, "-m", "offsite_backup", "--backend-dir", self.backend, *argv],
                              cwd=BACKEND, capture_output=True, text=True, timeout=300)

    def test_e2e_backup_drill_local(self) -> None:
        add_trade(os.path.join(self.backend, "trading.db"), 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        before = tree_digest(self.repo)
        b = self.cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(b.returncode, 0, b.stderr)
        with open(os.path.join(self.backend, "offsite_backup_status.json")) as f:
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
                      "--expect-sha", self.sha, "--baseline", base)
        self.assertEqual(json.loads(d2.stdout)["label"], "recovery-point")
        after = tree_digest(self.repo)
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        expected_new = {os.path.join("backend", n) for n in
                        ("offsite_backup_status.json", ".offsite_backup.lock")}
        self.assertTrue(changed <= expected_new, changed)
        self.assertFalse(os.path.exists(os.path.join(self.backend, ".offsite_staging", st["last_success_generation"])))

    def test_e2e_dirty_tracked_source_refuses(self) -> None:
        with open(os.path.join(self.backend, "data", "module.py"), "a") as f:
            f.write("# local edit\n")
        b = self.cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(b.returncode, 2, b.stderr)
        self.assertIn("data/module.py", b.stderr)


if __name__ == "__main__":
    unittest.main()
