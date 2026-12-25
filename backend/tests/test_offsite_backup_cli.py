"""SA-12: CLI exit codes, status preservation, skip log, env key reporting. Local store, temp tree."""
import tests._isolation  # noqa: F401 - must precede any backend import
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
from offsite_backup.lock import ACQUIRED, BUSY, MUTEX_NAME, NamedMutexLock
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
        # fresh runtime strings, as real sys.argv values are (never the interned literals)
        args = ["".join(list(a)) for a in ("--backend-dir", self.backend, *argv)]
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(args, lock=lock or FakeLock())
        return code, out.getvalue(), err.getvalue()

    def status(self):
        """The record CLI tests write: they use a local store, so the local status file."""
        with open(cli.Paths(self.backend).status_for(f"local:{self.store}")) as f:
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
        write_status(cli.Paths(self.backend).status_for(f"local:{self.store}"), {"last_success_utc": "x"})
        before = self.status()
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", lock=FakeLock(BUSY))
        self.assertEqual(code, 3)
        self.assertEqual(self.status(), before)
        self.assertIn("skipped-overlap", err)

    def test_local_store_runs_never_touch_production_status(self) -> None:
        """Defect found 2026-12-22: the documented local-store lock check overwrote the R2 status record."""
        prod = os.path.join(self.backend, "offsite_backup_status.json")
        write_status(prod, {"last_success_generation": "r2-gen", "last_success_digest": "d" * 64})
        with open(prod, "rb") as f:
            before = f.read()
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 0, err)
        st = self.status()
        code, out, _ = self.run_cli("drill", "--store", f"local:{self.store}", "--generation",
                                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "t"),
                                    "--expect-digest", st["last_success_digest"], "--expect-sha", SRC.git_sha)
        self.assertEqual(code, 0, out)
        with open(prod, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(self.status()["last_drill_label"], "recovery-point")

    def test_status_file_per_store(self) -> None:
        paths = cli.Paths(self.backend)
        self.assertEqual(paths.status_for("r2"), os.path.join(self.backend, "offsite_backup_status.json"))
        local = paths.status_for(f"local:{self.store}")
        self.assertEqual(os.path.dirname(local), self.backend)
        self.assertRegex(os.path.basename(local), r"^offsite_backup_status\.local-[0-9a-f]{16}\.json$")

    def test_same_local_store_any_spelling_same_record(self) -> None:
        """X-37: one store, one record, whatever the spelling."""
        paths = cli.Paths(self.backend)
        rel = os.path.relpath(self.store)
        for spelling in (self.store, self.store + os.sep, rel, os.path.join(self.store, ".")):
            self.assertEqual(paths.status_for(f"local:{spelling}"), paths.status_for(f"local:{self.store}"), spelling)

    def test_distinct_local_stores_never_share_attributed_history(self) -> None:
        """X-37 counterexample: A succeeds, then B fails; B must not show A's success, digest or drill."""
        a, b = self.store, os.path.join(self.tmp.name, "store_b")
        self.assertEqual(self.run_cli("backup", "--store", f"local:{a}")[0], 0)
        st_a = self.status()
        self.assertEqual(st_a["store"], f"local:{cli.store_identity(f'local:{a}')[1]}")
        self.assertEqual(self.run_cli("drill", "--store", f"local:{a}", "--generation", st_a["last_success_generation"],
                                      "--target", os.path.join(self.tmp.name, "t"), "--expect-digest",
                                      st_a["last_success_digest"], "--expect-sha", SRC.git_sha)[0], 0)
        with mock.patch.object(cli, "run_backup", side_effect=OSError("disk")):
            self.assertEqual(self.run_cli("backup", "--store", f"local:{b}")[0], 1)
        st_b = json.loads(self.run_cli("status", "--store", f"local:{b}")[1])
        self.assertEqual(st_b["last_attempt_result"], "failed")
        for k in ("last_success_generation", "last_success_digest", "last_drill_label", "last_drill_generation"):
            self.assertNotIn(k, st_b)
        st_a2 = json.loads(self.run_cli("status", "--store", f"local:{a}")[1])
        self.assertEqual(st_a2["last_success_generation"], st_a["last_success_generation"])
        self.assertEqual(st_a2["last_drill_label"], "recovery-point")
        self.assertEqual(st_a2["last_attempt_result"], "ok")

    def test_invalid_store_selectors_refused_everywhere(self) -> None:
        for bad in ("s3", "R2", "local", "local:", "r2 ", "C:/backups"):
            code, out, err = self.run_cli("status", "--store", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(out, "", bad)
            self.assertIn("--store", err, bad)
            self.assertEqual(self.run_cli("backup", "--store", bad)[0], 1, bad)
            for cmd in (["drill", "--expect-digest", "d" * 64, "--expect-sha", SRC.git_sha], ["inspect"]):
                code, out, err = self.run_cli(cmd[0], "--store", bad, "--generation", "g",
                                              "--target", os.path.join(self.tmp.name, "t"), *cmd[1:])
                self.assertEqual(code, 1, (bad, cmd[0]))
                self.assertIn("--store", err)
        self.assertFalse(os.path.exists(os.path.join(self.backend, "offsite_backup_status.json")))
        self.assertEqual([n for n in os.listdir(self.backend) if n.startswith("offsite_backup_status")], [])

    def test_local_record_lookalikes_still_stop_publication(self) -> None:
        """X-39: the own-record exemption is exactly the tool's names; a copy of a record is an unknown file."""
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        record = os.path.basename(cli.Paths(self.backend).status_for(f"local:{self.store}"))
        for name in (record.replace(".json", "0.json"), record.replace("local-", "local-x"), "x" + record):
            path = os.path.join(self.backend, name)  # top-level *.json: a capture candidate, so it must be classified
            with open(path, "w") as f:
                f.write("{}")
            code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
            self.assertEqual(code, 2, name)
            self.assertIn(name, err)
            os.remove(path)
        # record + ".bak" is not *.json, so (as for offsite_backup_status.json.bak) it is not a top-level candidate at
        # all: never published and never classified. Copied under data/ it is a candidate, and it is unknown there.
        with open(os.path.join(self.backend, record + ".bak"), "w") as f:
            f.write("{}")
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        under_data = os.path.join(self.backend, "data", record + ".bak")
        with open(under_data, "w") as f:
            f.write("{}")
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 2)
        self.assertIn(record + ".bak", err)

    def test_status_command_reads_the_selected_store(self) -> None:
        write_status(os.path.join(self.backend, "offsite_backup_status.json"), {"last_success_generation": "r2-gen"})
        write_status(cli.Paths(self.backend).status_for(f"local:{self.store}"), {"last_success_generation": "loc"})
        self.assertEqual(json.loads(self.run_cli("status")[1])["last_success_generation"], "r2-gen")
        self.assertEqual(json.loads(self.run_cli("status", "--store", "r2")[1])["last_success_generation"], "r2-gen")
        self.assertEqual(json.loads(self.run_cli("status", "--store", f"local:{self.store}")[1])
                         ["last_success_generation"], "loc")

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
        with open(os.path.join(self.backend, "offsite_backup_status.json")) as f:  # an R2 run: the production record
            text = f.read()
        self.assertNotIn(SECRET, out + err + text)
        self.assertEqual(json.loads(text)["store"], "r2")  # the production record says it is the R2 store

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

    def test_three_consecutive_backups_with_real_status_files(self) -> None:
        """X-28: the tool's own status/skip/lock files never block the next run."""
        gens = []
        for _ in range(3):
            code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
            self.assertEqual(code, 0, err)
            gens.append(self.status()["last_success_generation"])
            self.assertIs(self.status()["stale"], False)  # the written record itself, not the status command
        self.assertEqual(len(set(gens)), 3)
        self.assertTrue(os.path.exists(cli.Paths(self.backend).status_for(f"local:{self.store}")))
        self.assertFalse(os.path.exists(os.path.join(self.backend, "offsite_backup_status.json")))

    def test_failed_first_then_corrected_then_success_preserves_status(self) -> None:
        bad = os.path.join(self.backend, "data", "unknown.bin")
        with open(bad, "wb") as f:
            f.write(b"x")
        code, _, _ = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 2)
        self.assertNotIn("last_success_generation", self.status())
        os.remove(bad)
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 0, err)
        first = self.status()["last_success_generation"]
        with open(bad, "wb") as f:
            f.write(b"x")
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 2)
        self.assertEqual(self.status()["last_success_generation"], first)
        os.remove(bad)
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        self.assertNotEqual(self.status()["last_success_generation"], first)

    def test_unrelated_unknown_top_level_json_still_refuses(self) -> None:
        self.run_cli("backup", "--store", f"local:{self.store}")
        with open(os.path.join(self.backend, "offsite_backup_status.json.bak"), "w") as f:
            f.write("{}")
        with open(os.path.join(self.backend, "surprise.json"), "w") as f:
            f.write("{}")
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 2)
        self.assertIn("surprise.json", err)

    def test_refused_drill_exit2_records_failed_drill(self) -> None:
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        st = self.status()
        code, _, err = self.run_cli("drill", "--store", f"local:{self.store}", "--generation",
                                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "t"),
                                    "--expect-digest", "0" * 64, "--expect-sha", SRC.git_sha)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["result"], "refused")
        st2 = self.status()
        self.assertEqual((st2["last_drill_label"], st2["last_drill_generation"]),
                         ("failed", st["last_success_generation"]))
        self.assertEqual(st2["last_success_generation"], st["last_success_generation"])

    def test_lock_unavailable_exit1_without_traceback(self) -> None:
        from offsite_backup.lock import LockUnavailable

        class BrokenLock(FakeLock):
            def acquire(self):
                raise LockUnavailable("no mutex")
        code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", lock=BrokenLock())
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(err), {"result": "lock_unavailable", "error": "no mutex"})
        self.assertFalse(os.path.exists(os.path.join(self.store)) and os.listdir(self.store))

    def test_budget_warning_threshold_is_8_gib_exclusive(self) -> None:
        from offsite_backup.store import LocalDirStore
        for total, warn in ((8 * 1024 ** 3, False), (8 * 1024 ** 3 + 1, True)):
            with mock.patch.object(LocalDirStore, "total_bytes", lambda self_, prefix, check=None, t=total: t):
                self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
            st = self.status()
            self.assertEqual((st["bucket_bytes"], st["budget_warning"]), (total, warn))

    def test_default_run_timeout_is_one_hour(self) -> None:
        self.assertEqual(cli.RUN_TIMEOUT_SECONDS, 3600)

    def owner(self):
        with open(os.path.join(self.backend, ".offsite_backup.lock")) as f:
            return json.load(f)

    def test_owner_file_records_abandoned_previous_owner(self) -> None:
        from offsite_backup.lock import ABANDONED
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}", lock=FakeLock(ABANDONED))[0], 0)
        self.assertIs(self.owner()["previous_owner_abandoned"], True)
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}", lock=FakeLock(ACQUIRED))[0], 0)
        self.assertIs(self.owner()["previous_owner_abandoned"], False)

    def test_deadline_is_exclusive_at_exactly_the_limit(self) -> None:
        with mock.patch.object(cli.time, "monotonic", return_value=100.0):
            code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", "--timeout-seconds", "0")
        self.assertEqual(code, 0, err)  # elapsed 0 is not past a 0 s limit

    def test_normal_backup_never_sleeps(self) -> None:
        with mock.patch.object(cli.time, "sleep") as slept:
            self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        slept.assert_not_called()

    def test_completed_failed_drill_exits_2(self) -> None:
        dirty = SourceIdentity(SRC.git_sha, True, SRC.requirements_sha256, SRC.python_version)
        with mock.patch.object(cli, "source_identity", return_value=dirty):
            self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        st = self.status()
        code, out, _ = self.run_cli("drill", "--store", f"local:{self.store}", "--generation",
                                    st["last_success_generation"], "--target", os.path.join(self.tmp.name, "t"),
                                    "--expect-digest", st["last_success_digest"], "--expect-sha", SRC.git_sha)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["label"], "failed")
        self.assertEqual(self.status()["last_drill_label"], "failed")

    def test_refused_inspect_does_not_touch_drill_status(self) -> None:
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        target = os.path.join(self.tmp.name, "busy")
        os.makedirs(target)
        with open(os.path.join(target, "keep.txt"), "w") as f:
            f.write("x")
        code, _, err = self.run_cli("inspect", "--store", f"local:{self.store}", "--generation",
                                    self.status()["last_success_generation"], "--target", target)
        self.assertEqual(code, 2, err)
        self.assertEqual(json.loads(err)["result"], "refused")
        self.assertNotIn("last_drill_label", self.status())

    def test_required_restore_arguments(self) -> None:
        base = ["--store", f"local:{self.store}", "--target", os.path.join(self.tmp.name, "t")]
        t = ["--target", os.path.join(self.tmp.name, "t")]
        for argv in ([], ["backup"], ["inspect", "--generation", "g", *t], ["drill", "--generation", "g", *t,
                     "--expect-digest", "d", "--expect-sha", "a"],
                     ["inspect", *base], ["inspect", "--store", f"local:{self.store}", "--generation", "g"],
                     ["drill", *base, "--generation", "g", "--expect-sha", "a"],
                     ["drill", *base, "--generation", "g", "--expect-digest", "d"]):
            with self.assertRaises(SystemExit, msg=argv) as cm, redirect_stderr(io.StringIO()):
                cli.main(["--backend-dir", self.backend, *argv], lock=FakeLock())
            self.assertEqual(cm.exception.code, 2)

    def test_status_works_while_a_backup_holds_the_lock(self) -> None:
        self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        busy = FakeLock(BUSY)
        code, out, _ = self.run_cli("status", "--store", f"local:{self.store}", lock=busy)
        self.assertEqual(code, 0)
        self.assertIn("last_success_generation", json.loads(out))

    def test_small_bucket_never_warns(self) -> None:
        from offsite_backup.store import LocalDirStore
        with mock.patch.object(LocalDirStore, "total_bytes", lambda self_, prefix, check=None: 1000):
            self.assertEqual(self.run_cli("backup", "--store", f"local:{self.store}")[0], 0)
        self.assertIs(self.status()["budget_warning"], False)

    def test_hold_lock_with_local_store_holds(self) -> None:
        with mock.patch.object(cli.time, "sleep") as slept:
            code, _, err = self.run_cli("backup", "--store", f"local:{self.store}", "--hold-lock-seconds", "2")
        self.assertEqual(code, 0, err)
        slept.assert_called_once_with(2)

    def test_r2_spec_reports_missing_keys_by_name_only(self) -> None:
        empty_repo = os.path.join(self.tmp.name, "norepo")  # no .env here; the real .env is never read
        os.makedirs(empty_repo)
        with self.assertRaises(KeyError) as cm:
            cli.make_store("".join(["r", "2"]), empty_repo)  # a runtime string, like argv: not the interned literal
        self.assertIn("R2_ENDPOINT", str(cm.exception))
        for bad in ("s3", "C:/backups", "R2", "local"):  # sorts after and before "r2"; a missing "local:" prefix
            with self.assertRaisesRegex(ValueError, "local:<dir> or r2", msg=bad):
                cli.make_store(bad, empty_repo)

    def test_unexpected_backup_error_exit1_records_type_only(self) -> None:
        with mock.patch.object(cli, "run_backup", side_effect=RuntimeError("boom secret-ish detail")):
            code, _, err = self.run_cli("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(err), {"result": "failed", "error": "RuntimeError"})
        self.assertEqual(self.status()["last_attempt_result"], "failed")

    def test_restore_os_error_exit1_json(self) -> None:
        code, _, err = self.run_cli("inspect", "--store", f"local:{self.store}", "--generation", "missing",
                                    "--target", os.path.join(self.tmp.name, "t"))
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(err)["result"], "failed")

    def test_stale_flag(self) -> None:
        now = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.assertTrue(is_stale({}, now))
        self.assertTrue(is_stale({"last_success_utc": "2026-12-19T00:00:00Z"}, now))
        self.assertFalse(is_stale({"last_success_utc": "2026-12-20T12:00:00Z"}, now))


class StatusRound3GapTests(unittest.TestCase):
    """X-34 round 3 survivors in status.py."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "s.json")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_thresholds_pinned(self) -> None:
        from offsite_backup import status
        self.assertEqual((status.STALE_AFTER, status.HUNG_AFTER), (timedelta(hours=26), timedelta(hours=2)))

    def test_stale_exclusive_at_26_hours(self) -> None:
        t = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        st = {"last_success_utc": "2026-12-20T00:00:00Z"}
        self.assertFalse(is_stale(st, t + timedelta(hours=26)))
        self.assertTrue(is_stale(st, t + timedelta(hours=26, seconds=1)))

    def test_hung_exclusive_at_2_hours(self) -> None:
        t = datetime(2026, 12, 20, 0, 0, tzinfo=timezone.utc)
        log = os.path.join(self.tmp.name, "skips.log")
        self.assertFalse(append_skip(log, "skipped-overlap", "2026-12-20T00:00:00Z", t + timedelta(hours=2))
                         ["hung_owner_suspected"])
        self.assertTrue(append_skip(log, "skipped-overlap", "2026-12-20T00:00:00Z", t + timedelta(hours=2, seconds=1))
                        ["hung_owner_suspected"])

    def test_explicit_none_never_clears_preserved_records(self) -> None:
        write_status(self.path, {"last_success_generation": "g1", "last_drill_label": "recovery-point"})
        merged = write_status(self.path, {"last_success_generation": None, "last_drill_label": None,
                                          "last_attempt_result": "failed"})
        self.assertEqual((merged["last_success_generation"], merged["last_drill_label"]), ("g1", "recovery-point"))
        with open(self.path) as f:
            self.assertEqual(json.load(f)["last_success_generation"], "g1")


class ProductionLockTests(unittest.TestCase):
    """X-35: the production CLI always takes the production mutex; no argument can substitute another one.
    Tests that need a private mutex inject it through main(lock=...) from test code, never through the CLI."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = build_backend_with_ledger(self.tmp.name)
        self.store = os.path.join(self.tmp.name, "store")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_main(self, *argv):
        made = []

        class Recorder(FakeLock):
            def __init__(self, *args, **kwargs):
                super().__init__()
                made.append((args, kwargs))
        err = io.StringIO()
        with mock.patch.object(cli, "NamedMutexLock", Recorder), redirect_stderr(err), redirect_stdout(io.StringIO()), \
                mock.patch.object(cli, "source_identity", return_value=SRC), \
                mock.patch("offsite_backup.capture._tracked_clean", return_value=TRACKED):
            code = cli.main(["--backend-dir", self.backend, *argv])
        return code, made, err.getvalue()

    def test_default_uses_production_mutex(self) -> None:
        code, made, _ = self.run_main("backup", "--store", f"local:{self.store}")
        self.assertEqual(code, 0)
        self.assertEqual(made, [((), {})])  # constructed with no name: the class default
        self.assertEqual(NamedMutexLock.__init__.__defaults__[0], MUTEX_NAME)

    def test_no_cli_option_can_substitute_the_mutex(self) -> None:
        for argv in (["--lock-name", "Local\\trading_app_offsite_backup_test_x", "backup", "--store", f"local:{self.store}"],
                     ["backup", "--lock-name", "Local\\x", "--store", f"local:{self.store}"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                cli.main(["--backend-dir", self.backend, *argv])
            self.assertEqual(cm.exception.code, 2, argv)  # argparse: unrecognized argument
        for action in cli.build_parser()._actions:
            self.assertNotIn("lock", " ".join(action.option_strings).replace("hold-lock-seconds", ""))

if __name__ == "__main__":
    unittest.main()
