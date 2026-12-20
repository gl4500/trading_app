"""SA-12: CLI exit codes, status preservation, skip log, env key reporting. Local store, temp tree."""
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest import mock

from offsite_backup import __main__ as cli
from offsite_backup.lock import ACQUIRED, BUSY
from offsite_backup.manifest import SourceIdentity
from offsite_backup.status import append_skip, is_stale, write_status
from tests.offsite_backup_fixtures import build_backend_with_ledger
from tests.test_offsite_backup_capture import TRACKED

SRC = SourceIdentity("a" * 40, False, "b" * 64, "3.12.12")
SECRET = "s3cr3t-never-printed-987"


class FakeLock:
    def __init__(self, state=ACQUIRED):
        self.state, self.released = state, False

    def acquire(self):
        return self.state

    def release(self):
        self.released = True


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = build_backend_with_ledger(self.tmp.name)
        self.store = os.path.join(self.tmp.name, "store")
        self.patches = [
            mock.patch.object(cli, "source_identity", return_value=SRC),
            mock.patch("offsite_backup.capture._tracked_clean", return_value=TRACKED),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_cli(self, *argv, lock=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--backend-dir", self.backend, *argv], lock=lock or FakeLock())
        return code, out.getvalue(), err.getvalue()

    def status(self):
        with open(os.path.join(self.backend, "offsite_backup_status.json")) as f:
            return json.load(f)

    def test_cli_backup_then_drill_exit0(self) -> None:
        code, out, _ = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 0)
        st = self.status()
        code, out, _ = self.run_cli("drill", "--store", f"local:{self.store}", "--generation",
                                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "t"),
                                    "--expect-digest", st["last_success_digest"], "--expect-sha", SRC.git_sha)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.status()["last_drill_label"], "recovery-point")

    def test_failed_run_preserves_last_success(self) -> None:
        self.run_cli("backup", "--store", f"local:{self.store}")
        good = self.status()
        with open(os.path.join(self.backend, "data", "unknown.bin"), "wb") as f:
            f.write(b"x")
        code, _, _ = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 2)
        st = self.status()
        self.assertEqual(st["last_attempt_result"], "refused")
        self.assertEqual(st["last_success_generation"], good["last_success_generation"])
        self.assertEqual(st["last_success_digest"], good["last_success_digest"])

    def test_overlap_exits_3_and_status_untouched(self) -> None:
        write_status(os.path.join(self.backend, "offsite_backup_status.json"), {"last_success_utc": "x"})
        before = self.status()
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", lock=FakeLock(BUSY))
        self.assertEqual(code, 3)
        self.assertEqual(self.status(), before)
        self.assertIn("skipped-overlap", err)

    def test_old_live_owner_sets_hung_flag_in_skip_log(self) -> None:
        log = os.path.join(self.tmp.name, "skips.log")
        now = datetime(2026, 12, 21, 6, 0, tzinfo=timezone.utc)
        e = append_skip(log, "skipped-overlap", "2026-12-21T03:00:00Z", now=now)
        self.assertTrue(e["hung_owner_suspected"])
        e2 = append_skip(log, "skipped-overlap", "2026-12-21T05:30:00Z", now=now)
        self.assertFalse(e2["hung_owner_suspected"])
        with open(log) as f:
            self.assertEqual(len(f.readlines()), 2)

    def test_unparseable_owner_file_ignored(self) -> None:
        with open(os.path.join(self.backend, ".offsite_backup.lock"), "w") as f:
            f.write("{garbage")
        code, _, _ = self.run_cli("backup", "--store", f"local:{self.store}", lock=FakeLock(BUSY))
        self.assertEqual(code, 3)

    def test_missing_env_names_keys_only(self) -> None:
        repo = os.path.dirname(self.backend)
        with open(os.path.join(repo, ".env"), "w") as f:
            f.write(f"R2_BUCKET=bkt\nR2_SECRET_ACCESS_KEY={SECRET}\n")
        code, out, err = self.run_cli("backup", "--store", "r2")
        self.assertEqual(code, 1)
        self.assertIn("R2_ENDPOINT", err)
        self.assertIn("R2_ACCESS_KEY_ID", err)
        self.assertNotIn(SECRET, out + err + json.dumps(self.status()))

    def test_timeout_marks_failure(self) -> None:
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", "--timeout-seconds", "-1")
        self.assertEqual(code, 1)
        self.assertIn("RunTimeout", self.status()["last_error"])

    def test_hold_lock_rejected_for_r2(self) -> None:
        code, _, err = self.run_cli("backup", "--store", "r2", "--hold-lock-seconds", "1")
        self.assertEqual(code, 1)

    def test_lock_always_released(self) -> None:
        lk = FakeLock()
        self.run_cli("backup", "--store", f"local:{self.store}", lock=lk)
        self.assertTrue(lk.released)

    def test_inspect_is_inspection_only(self) -> None:
        self.run_cli("backup", "--store", f"local:{self.store}")
        st = self.status()
        code, out, _ = self.run_cli("inspect", "--store", f"local:{self.store}", "--generation",
                                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "i"))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["label"], "inspection-only")
        self.assertNotIn("last_drill_label", self.status())

    def test_stale_flag(self) -> None:
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.assertTrue(is_stale({}, now))
        self.assertTrue(is_stale({"last_success_utc": "2026-12-19T00:00:00Z"}, now))
        self.assertFalse(is_stale({"last_success_utc": "2026-12-20T12:00:00Z"}, now))


if __name__ == "__main__":
    unittest.main()
