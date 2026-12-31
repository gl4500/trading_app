"""Tests for paper_trial params, paths, atomic session store and lock."""
import tests._isolation  # noqa: F401 - must precede any backend import

import json
import os
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

from paper_trial import params, paths, store

D = Decimal


class TestParams(unittest.TestCase):
    def test_cases_values(self):
        self.assertEqual(params.CASES["stress_adverse"],
                         params.Case(D("0.0025"), D("0.42"), D("0.25"), D("0.42")))
        self.assertEqual(params.CASES["base_base"],
                         params.Case(D("0.0010"), D("0.37"), D("0.20"), D("0.37")))
        self.assertEqual(set(params.CASES),
                         {"base_base", "base_adverse", "stress_base", "stress_adverse"})
        self.assertEqual(params.ARMS, ("A_mr_proxy", "B_mr_proxy_p13", "C_spy"))

    def test_constants(self):
        self.assertEqual(params.START_CASH, D(100000))
        self.assertEqual(params.WITHDRAWAL, D(10000))
        self.assertEqual(params.UNITS0, D(1000))
        self.assertEqual(params.DD_LIMIT, D("0.20"))
        self.assertEqual(params.MR_BUY_Z, D("-1.5"))
        self.assertEqual(params.P13_TRAIL, D("0.12"))
        self.assertEqual(params.DIV_CASH_LAG, D(30))
        self.assertTrue(all(isinstance(v, Decimal) for v in (
            params.MR_PERIOD, params.MR_MIN_ROWS, params.MR_SELL_Z, params.MR_POS,
            params.HARD, params.TRAIL_GIVEBACK, params.TRAIL_MIN_PNL)))


class TestPaths(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def test_safe_path_ok(self):
        p = paths.safe_path(self.root, "sessions/2027-01-04.json")
        self.assertEqual(p, (self.root / "sessions" / "2027-01-04.json").resolve())

    def test_safe_path_rejects_escape(self):
        with self.assertRaises(ValueError):
            paths.safe_path(self.root, "../x")
        with self.assertRaises(ValueError):
            paths.safe_path(self.root, str(Path(tempfile.gettempdir()) / "elsewhere"))

    def test_check_root_accepts_temp_and_data_dir(self):
        self.assertEqual(paths.check_root(self.root), self.root.resolve())
        backend = Path(paths.__file__).resolve().parent.parent
        ok = backend / "data" / "paper_trial" / "run1"
        self.assertEqual(paths.check_root(ok), ok.resolve())

    def test_check_root_rejects_repo_paths(self):
        backend = Path(paths.__file__).resolve().parent.parent
        for bad in (backend, backend / "data", backend / "paper_trial",
                    backend.parent, Path(backend / "data" / "paper_trial" / ".." / "x")):
            with self.assertRaises(ValueError, msg=str(bad)):
                paths.check_root(bad)


class TestRootStrict(unittest.TestCase):
    def test_check_root_rejects_base_dirs_themselves(self):
        for bad in (paths.DATA_BASE, Path(tempfile.gettempdir())):
            with self.assertRaises(ValueError, msg=str(bad)):
                paths.check_root(bad)


class StoreBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.s = store.SessionStore(self.root)


class TestStore(StoreBase):
    def test_commit_and_load(self):
        self.s.commit(date(2027, 1, 4), {"a": 1})
        self.assertEqual(self.s.processed(), [date(2027, 1, 4)])
        got = self.s.load(date(2027, 1, 4))
        self.assertEqual(got["a"], 1)
        self.assertIsNone(got["prev_sha256"])

    def test_commit_atomic_on_crash(self):
        self.s.commit(date(2027, 1, 4), {"a": 1})
        with mock.patch("paper_trial.store.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.s.commit(date(2027, 1, 5), {"a": 2})
        self.assertEqual(self.s.processed(), [date(2027, 1, 4)])
        self.assertFalse((self.root / "sessions" / "2027-01-05.json").exists())

    def test_chain_detects_edit(self):
        self.s.commit(date(2027, 1, 4), {"a": 1})
        self.s.commit(date(2027, 1, 5), {"a": 2})
        self.assertEqual(self.s.verify_chain(), [])
        f = self.root / "sessions" / "2027-01-04.json"
        f.write_text(f.read_text().replace('"a": 1', '"a": 9').replace('"a":1', '"a":9'),
                     encoding="utf-8")
        self.assertTrue(self.s.verify_chain())

    def test_orphan_temp_removed(self):
        self.s.commit(date(2027, 1, 4), {"a": 1})
        orphan = self.root / "sessions" / ".2027-01-05.tmp"
        orphan.write_text("partial", encoding="utf-8")
        self.assertEqual(self.s.processed(), [date(2027, 1, 4)])
        self.assertEqual(self.s.remove_orphans(), [".2027-01-05.tmp"])
        self.assertFalse(orphan.exists())
        self.assertTrue((self.root / "sessions" / "2027-01-04.json").exists())

    def test_commit_refuses_existing_session(self):
        self.s.commit(date(2027, 1, 4), {"a": 1})
        f = self.root / "sessions" / "2027-01-04.json"
        before = f.read_bytes()
        with self.assertRaises(store.SessionExists):
            self.s.commit(date(2027, 1, 4), {"a": 2})
        self.assertEqual(f.read_bytes(), before)

    def test_processed_invalid_date_name_raises_integrity_error(self):
        (self.root / "sessions" / "2027-13-45.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(store.StoreIntegrityError) as cm:
            self.s.processed()
        self.assertIn("2027-13-45.json", str(cm.exception))

    def test_decimal_roundtrip(self):
        self.s.commit(date(2027, 1, 4), {"px": D("101.23"), "n": [{"v": D("0.10")}]})
        got = self.s.load(date(2027, 1, 4))
        self.assertEqual(got["px"], D("101.23"))
        self.assertIsInstance(got["px"], Decimal)
        self.assertEqual(str(got["n"][0]["v"]), "0.10")

    def test_serialization_deterministic(self):
        p = self.root / "x.json"
        store.write_atomic(p, {"b": D("1.5"), "a": [1, 2]})
        raw = p.read_bytes()
        self.assertEqual(raw, b'{"a":[1,2],"b":{"$dec":"1.5"}}\n')
        self.assertEqual(store.read(p), {"a": [1, 2], "b": D("1.5")})

    def test_canonical_bytes_equal_written_file(self):
        """R20: canonical_bytes(obj) is exactly what write_atomic writes (also after a read round trip)."""
        obj = {"z": [D("0.10"), None, True], "a": {"k": "v", "n": 3}}
        p = self.root / "y.json"
        store.write_atomic(p, obj)
        self.assertEqual(store.canonical_bytes(obj), p.read_bytes())
        self.assertEqual(store.canonical_bytes(store.read(p)), p.read_bytes())
        self.assertEqual(store.canonical_bytes({"b": D("1.5"), "a": [1, 2]}),
                         b'{"a":[1,2],"b":{"$dec":"1.5"}}\n')


class TestLock(StoreBase):
    def test_lock_exclusive(self):
        with store.Lock(self.root):
            with self.assertRaises(store.LockHeld):
                with store.Lock(self.root):
                    pass
            self.assertTrue((self.root / "lock").exists())
        self.assertFalse((self.root / "lock").exists())
        with store.Lock(self.root):
            pass

    def test_lock_records_pid(self):
        with store.Lock(self.root):
            info = json.loads((self.root / "lock").read_text(encoding="utf-8"))
            self.assertEqual(info["pid"], os.getpid())
            self.assertIn("started_utc", info)

    def test_lock_body_write_failure_unlinks_lock(self):
        with mock.patch("paper_trial.store.json.dump", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                with store.Lock(self.root):
                    pass
        self.assertFalse((self.root / "lock").exists())
        with store.Lock(self.root):
            pass

    def test_failed_acquire_leaves_existing_lock(self):
        with store.Lock(self.root):
            try:
                with store.Lock(self.root):
                    pass
            except store.LockHeld:
                pass
            self.assertTrue((self.root / "lock").exists())


if __name__ == "__main__":
    unittest.main()
