"""X-33: the run deadline is checked inside every long step, and no manifest is published after it."""
import tests._isolation  # noqa: F401 - must precede any backend import
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from offsite_backup import __main__ as cli
from offsite_backup.capture import capture
from offsite_backup.db_snapshot import snapshot_db
from offsite_backup.lock import ACQUIRED
from offsite_backup.manifest import SourceIdentity
from offsite_backup.store import LocalDirStore, R2Store
from tests.offsite_backup_fixtures import build_backend_with_ledger
from tests.test_offsite_backup_capture import TRACKED

SRC = SourceIdentity("a" * 40, False, "b" * 64, "3.12.12")


class Deadline(Exception):
    pass


def raise_on_call(n):
    calls = [0]

    def check():
        calls[0] += 1
        if calls[0] >= n:
            raise Deadline(f"call {calls[0]}")
    return check, calls


class FakeLock:
    def acquire(self):
        return ACQUIRED

    def release(self):
        pass


class DeadlineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = build_backend_with_ledger(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_snapshot_checks_deadline_during_copy_and_aborts(self) -> None:
        big = os.path.join(self.tmp.name, "big.db")
        con = sqlite3.connect(big)
        con.execute("CREATE TABLE t (x BLOB)")
        con.executemany("INSERT INTO t VALUES (?)", [(b"x" * 4000,) for _ in range(2000)])
        con.commit()
        con.close()
        check, calls = raise_on_call(2)
        with self.assertRaises(Deadline):
            snapshot_db(big, os.path.join(self.tmp.name, "out.db"), check=check)
        self.assertEqual(calls[0], 2)
        ok_check, ok_calls = raise_on_call(10 ** 9)
        snapshot_db(big, os.path.join(self.tmp.name, "out2.db"), check=ok_check)
        self.assertGreater(ok_calls[0], 2)  # checked repeatedly while copying, not once

    def test_capture_checks_deadline_per_file(self) -> None:
        check, calls = raise_on_call(3)
        with self.assertRaises(Deadline):
            capture(self.backend, os.path.join(self.tmp.name, "stg"), "r1", tracked_clean=TRACKED, check=check)
        self.assertEqual(calls[0], 3)

    def test_publish_rechecks_just_before_manifest(self) -> None:
        from offsite_backup.backup import run_backup
        store = LocalDirStore(os.path.join(self.tmp.name, "store"))
        staging = os.path.join(self.tmp.name, "stg")
        os.makedirs(staging)
        # count checks in a clean run, then fail exactly on the last one (the pre-manifest check)
        total, counted = raise_on_call(10 ** 9)
        run_backup(self.backend, LocalDirStore(os.path.join(self.tmp.name, "probe")), staging, SRC,
                   tracked_clean=TRACKED, check=total)
        check, _ = raise_on_call(counted[0])
        with self.assertRaises(Deadline):
            run_backup(self.backend, store, staging, SRC, tracked_clean=TRACKED, check=check)
        self.assertEqual(list(store.list_keys("generations/")), [])
        probe = LocalDirStore(os.path.join(self.tmp.name, "probe"))
        # every object went up (so the failing check came after the last object) yet no generation exists
        self.assertEqual(set(store.list_keys("objects/")), set(probe.list_keys("objects/")))

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--backend-dir", self.backend, *argv], lock=FakeLock())
        return code, out.getvalue(), err.getvalue()

    def status(self):
        from offsite_backup.__main__ import Paths
        path = Paths(self.backend).status_for(f"local:{os.path.join(self.tmp.name, 'store')}")  # that store's record
        with open(path) as f:
            return json.load(f)

    def test_deadline_during_budget_listing_keeps_success(self) -> None:
        clock = [0.0]

        def slow_total(self_, prefix, check=None):
            clock[0] = 1e9  # the listing runs past the deadline
            check()
            return 0

        with mock.patch.object(cli, "source_identity", return_value=SRC), \
                mock.patch("offsite_backup.capture._tracked_clean", return_value=TRACKED), \
                mock.patch.object(cli.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(LocalDirStore, "total_bytes", slow_total):
            code, _, err = self.run_cli("backup", "--store", f"local:{os.path.join(self.tmp.name, 'store')}")
        self.assertEqual(code, 0, err)
        st = self.status()
        self.assertEqual(st["last_attempt_result"], "ok")
        self.assertIsNone(st["bucket_bytes"])
        self.assertIn("budget listing", st["budget_note"])

    def test_timeout_after_success_publishes_nothing_and_preserves_last_success(self) -> None:
        store = os.path.join(self.tmp.name, "store")
        with mock.patch.object(cli, "source_identity", return_value=SRC), \
                mock.patch("offsite_backup.capture._tracked_clean", return_value=TRACKED):
            self.assertEqual(self.run_cli("backup", "--store", f"local:{store}")[0], 0)
            good = self.status()["last_success_generation"]
            before = set(LocalDirStore(store).list_keys("generations/"))
            code, _, _ = self.run_cli("backup", "--store", f"local:{store}", "--timeout-seconds", "-1")
        self.assertEqual(code, 1)
        self.assertEqual(set(LocalDirStore(store).list_keys("generations/")), before)
        self.assertEqual(self.status()["last_success_generation"], good)

    def test_r2_client_has_network_timeouts(self) -> None:
        s = R2Store("https://acct.r2.cloudflarestorage.com", "bkt", "AKID", "secret-x")
        cfg = s.client.meta.config
        self.assertLessEqual(cfg.connect_timeout, 30)
        self.assertLessEqual(cfg.read_timeout, 120)


if __name__ == "__main__":
    unittest.main()
