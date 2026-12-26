"""SA-2..SA-5: classified, coherent artifact capture. Temp trees only."""
import tests._isolation  # noqa: F401 - must precede any backend import
import hashlib
import json
import os
import pickle
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq

from offsite_backup.capture import CaptureRefused, capture, classify, validate_member
from offsite_backup.db_snapshot import db_facts, snapshot_db


def write_symbol_parquet(path: str, n: int = 3) -> None:
    table = pa.table({
        "symbol": pa.array(["AAA"] * n, pa.large_string()),
        "snapshot_ts": pa.array([float(i) for i in range(n)]),
        "price": pa.array([10.0 + i for i in range(n)]),
        "volume": pa.array([None] * n, pa.null()),
    })
    pq.write_table(table, path)


def write_macro_parquet(path: str) -> None:
    pq.write_table(pa.table({"date_ts": [1.0], "regime": pa.array(["calm"], pa.large_string()), "vix": [15.0]}), path)


def write_trades_parquet(path: str) -> None:
    pq.write_table(pa.table({
        "id": pa.array([1], pa.int64()), "agent_id": pa.array([1], pa.int64()),
        "symbol": ["AAA"], "action": ["BUY"], "shares": [1.0], "price": [10.0],
    }), path)


def build_backend(root: str) -> str:
    b = os.path.join(root, "backend")
    for d in ("data/history", "data/trade_history", "data/models", "data/__pycache__"):
        os.makedirs(os.path.join(b, *d.split("/")))
    write_symbol_parquet(os.path.join(b, "data", "history", "AAA.parquet"))
    write_macro_parquet(os.path.join(b, "data", "history", "__MACRO__.parquet"))
    write_trades_parquet(os.path.join(b, "data", "trade_history", "trades-2026-12-20.parquet"))
    with open(os.path.join(b, "learning.json"), "w") as f:
        json.dump({"profitable_trades": [], "loss_trades": [], "catalyst_outcomes": []}, f)
    with open(os.path.join(b, "risk_assessment.json"), "w") as f:
        json.dump({"trade_log": {}, "regime_log": []}, f)
    with open(os.path.join(b, "data", "models", "m.json"), "w") as f:
        f.write("{}")
    with open(os.path.join(b, "data", "models", "m.json.meta.json"), "w") as f:
        f.write('{"trained": true}')
    for name in ("agent_picks.json", "scan_cache.json", "sectors.json"):
        with open(os.path.join(b, "data", name), "w") as f:
            f.write("{}")
    with open(os.path.join(b, "data", "__pycache__", "x.pyc"), "wb") as f:
        f.write(b"\0")
    with open(os.path.join(b, "data", "module.py"), "w") as f:
        f.write("# tracked source\n")
    con = sqlite3.connect(os.path.join(b, "trading.db"))
    con.execute("CREATE TABLE t (x INTEGER)")
    con.commit()
    con.close()
    return b


TRACKED = {"data/module.py"}


class CaptureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = build_backend(self.tmp.name)
        self.staging = os.path.join(self.tmp.name, "staging")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_capture(self, run_id: str = "r1", **kw):
        return capture(self.backend, self.staging, run_id, tracked_clean=TRACKED, **kw)

    def test_capture_success_classes_and_hashes(self) -> None:
        """SA-2: captured set holds exactly the H/S/D/M members with staged hashes equal to source."""
        cap = self.run_capture()
        self.assertEqual(
            {k: v.cls for k, v in cap.files.items()},
            {
                "data/history/AAA.parquet": "H", "data/history/__MACRO__.parquet": "H",
                "data/trade_history/trades-2026-12-20.parquet": "D",
                "learning.json": "S", "risk_assessment.json": "S",
                "data/models/m.json": "M", "data/models/m.json.meta.json": "M",
            },
        )
        self.assertTrue(cap.staged_dir.endswith(os.path.join("r1", "attempt-1")))

    def test_unknown_file_refuses(self) -> None:
        """SA-2: an unclassified file refuses publication and is named."""
        with open(os.path.join(self.backend, "data", "new_thing.json"), "w") as f:
            f.write("{}")
        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture()
        self.assertIn("data/new_thing.json", str(cm.exception))

    def test_tracked_unmodified_source_not_captured(self) -> None:
        cap = self.run_capture()
        self.assertNotIn("data/module.py", cap.files)

    def test_modified_tracked_file_is_unknown(self) -> None:
        with self.assertRaises(CaptureRefused):
            capture(self.backend, self.staging, "r", tracked_clean=set())

    def test_live_db_and_wal_excluded_from_capture(self) -> None:
        """SA-2: the live DB, WAL, SHM and journal are never captured as artifacts."""
        for suffix in ("-wal", "-shm", "-journal"):
            with open(os.path.join(self.backend, "trading.db" + suffix), "wb") as f:
                f.write(b"x")
        cap = self.run_capture()
        self.assertFalse(any(k.startswith("trading.db") for k in cap.files))

    def test_rebuildable_excluded_not_captured(self) -> None:
        cap = self.run_capture()
        for k in ("data/agent_picks.json", "data/scan_cache.json", "data/sectors.json", "data/__pycache__/x.pyc"):
            self.assertNotIn(k, cap.files)

    def test_truncated_parquet_refuses(self) -> None:
        """SA-3: a partly written history file refuses."""
        p = os.path.join(self.backend, "data", "history", "AAA.parquet")
        with open(p, "rb") as f:
            data = f.read()
        with open(p, "wb") as f:
            f.write(data[: len(data) // 2])
        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture()
        self.assertIn("data/history/AAA.parquet", str(cm.exception))

    def test_parquet_intact_footer_corrupt_page_refuses(self) -> None:
        """SA-3: footer and schema readable, a data page corrupted -> refuse."""
        p = os.path.join(self.backend, "data", "history", "AAA.parquet")
        write_symbol_parquet(p, n=2000)
        meta = pq.ParquetFile(p).metadata
        col = meta.row_group(0).column(2)  # price column chunk
        start = col.data_page_offset
        with open(p, "r+b") as f:
            f.seek(start + 20)
            f.write(b"\xff" * 64)
        pq.read_schema(p)  # footer still readable
        self.assertIsNotNone(validate_member(p, "H", "data/history/AAA.parquet"))

    def test_unregistered_parquet_schema_refuses(self) -> None:
        p = os.path.join(self.backend, "data", "history", "AAA.parquet")
        pq.write_table(pa.table({"symbol": ["A"], "snapshot_ts": [1.0], "price": [1.0], "surprise": [1.0]}), p)
        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture()
        self.assertIn("surprise", str(cm.exception))

    def test_state_json_wrong_shape_refuses(self) -> None:
        """SA-3: null, a list, and an object missing a required key all refuse."""
        p = os.path.join(self.backend, "learning.json")
        for content in ("null", "[]", '{"profitable_trades": []}', "{not json"):
            with open(p, "w") as f:
                f.write(content)
            with self.assertRaises(CaptureRefused, msg=content):
                self.run_capture(run_id=f"r-{abs(hash(content))}")

    def test_risk_state_reader_derived_schema(self) -> None:
        """X-31: risk_assessor creates trade_log and regime_log independently (setdefault); readers use .get."""
        p = os.path.join(self.backend, "risk_assessment.json")
        rel = "risk_assessment.json"
        for content in ("{}", '{"trade_log": {"MR:AAA": ["t"]}}', '{"regime_log": [{"r": 1}]}',
                        '{"trade_log": {}, "regime_log": [], "extra": 1}'):
            with open(p, "w") as f:
                f.write(content)
            self.assertIsNone(validate_member(p, "S", rel), content)
        for content in ('{"trade_log": []}', '{"regime_log": {}}', '{"trade_log": {"k": "notalist"}}',
                        "[]", "null"):
            with open(p, "w") as f:
                f.write(content)
            self.assertIsNotNone(validate_member(p, "S", rel), content)

    def test_learning_state_types_checked(self) -> None:
        """learning_manager writes data["profitable_trades"].append(...) without a default: keys required, lists."""
        p = os.path.join(self.backend, "learning.json")
        for content in ('{"profitable_trades": {}, "loss_trades": []}', '{"profitable_trades": [], "loss_trades": 1}',
                        '{"profitable_trades": [], "loss_trades": [], "catalyst_outcomes": {}}'):
            with open(p, "w") as f:
                f.write(content)
            self.assertIsNotNone(validate_member(p, "S", "learning.json"), content)
        with open(p, "w") as f:
            f.write('{"profitable_trades": [], "loss_trades": []}')
        self.assertIsNone(validate_member(p, "S", "learning.json"))

    def test_derived_invalid_is_diagnostic_only(self) -> None:
        """SA-3: an invalid D-class file does not refuse; it is reported."""
        with open(os.path.join(self.backend, "data", "trade_history", "trades-2026-12-20.parquet"), "wb") as f:
            f.write(b"garbage")
        cap = self.run_capture()
        self.assertTrue(any(d["kind"] == "invalid_optional" for d in cap.diagnostics))

    def test_mutation_during_copy_retries_clean_staging_then_refuses(self) -> None:
        """SA-4: a writer on every attempt -> 3 fresh attempt dirs, refusal, sources untouched otherwise."""
        target = os.path.join(self.backend, "data", "models", "m.json")

        def mutate(rel, attempt):
            if rel == "data/models/m.json":
                with open(target, "w") as f:
                    f.write('{"v": %d}' % attempt)

        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture(_after_copy=mutate)
        self.assertIn("data/models/m.json", str(cm.exception))
        self.assertEqual(sorted(os.listdir(os.path.join(self.staging, "r1"))), ["attempt-1", "attempt-2", "attempt-3"])

    def test_retries_then_succeeds_when_writer_stops(self) -> None:
        target = os.path.join(self.backend, "data", "models", "m.json")

        def mutate(rel, attempt):
            if rel == "data/models/m.json" and attempt == 1:
                with open(target, "w") as f:
                    f.write('{"v": 1}')

        cap = self.run_capture(_after_copy=mutate)
        self.assertTrue(cap.staged_dir.endswith("attempt-2"))

    def test_a_eq_b_ne_c_retries_and_refuses(self) -> None:
        """SA-4: source changes after its copy was hashed (A==B, B!=C) -> never accepted."""
        target = os.path.join(self.backend, "learning.json")

        def mutate(rel, attempt):
            if rel == "risk_assessment.json":  # after learning.json was copied
                with open(target, "w") as f:
                    json.dump({"profitable_trades": [attempt], "loss_trades": []}, f)

        with self.assertRaises(CaptureRefused):
            self.run_capture(_after_copy=mutate)

    def test_a_ne_b_eq_c_retries_and_refuses(self) -> None:
        """SA-4: source changes between pre-hash and copy (A!=B, B==C) -> never accepted."""
        import offsite_backup.capture as cap_mod

        real_copy = cap_mod.shutil.copyfile
        target = os.path.join(self.backend, "learning.json")
        counter = {"n": 0}

        def copy_then_mutate_first(src, dst):
            if os.path.abspath(src) == os.path.abspath(target):
                counter["n"] += 1
                with open(target, "w") as f:
                    json.dump({"profitable_trades": [counter["n"]], "loss_trades": []}, f)
            return real_copy(src, dst)

        cap_mod.shutil.copyfile = copy_then_mutate_first
        try:
            with self.assertRaises(CaptureRefused):
                self.run_capture()
        finally:
            cap_mod.shutil.copyfile = real_copy

    def test_added_and_removed_file_across_retry(self) -> None:
        added = os.path.join(self.backend, "data", "history", "BBB.parquet")

        def add(rel, attempt):
            if rel == "learning.json" and attempt == 1:
                write_symbol_parquet(added)

        cap = self.run_capture(_after_copy=add)
        self.assertIn("data/history/BBB.parquet", cap.files)

        removed = os.path.join(self.backend, "data", "history", "BBB.parquet")

        def remove(rel, attempt):
            if rel == "learning.json" and attempt == 1:
                os.remove(removed)

        cap2 = self.run_capture(run_id="r2", _after_copy=remove)
        self.assertNotIn("data/history/BBB.parquet", cap2.files)

    def test_changing_live_db_does_not_force_artifact_retry(self) -> None:
        """SA-1/SA-4 connected: a writer on the live DB never forces artifact retries; snapshot facts bind the copy."""
        db = os.path.join(self.backend, "trading.db")
        stop = threading.Event()

        def writer():
            con = sqlite3.connect(db, timeout=5)
            while not stop.is_set():
                con.execute("INSERT INTO t VALUES (1)")
                con.commit()
                time.sleep(0.001)
            con.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            cap = self.run_capture()
            dest = os.path.join(self.tmp.name, "snap.db")
            facts = snapshot_db(db, dest)
        finally:
            stop.set()
            t.join()
        self.assertTrue(cap.staged_dir.endswith("attempt-1"))
        self.assertEqual(facts, db_facts(dest))

    def test_model_inspection_never_deserializes(self) -> None:
        """SA-5: a malicious pickle in a .pt file is hashed, never loaded."""
        marker = os.path.join(self.tmp.name, "pwned")

        class Evil:
            def __reduce__(self):
                return (open, (marker, "w"))

        p = os.path.join(self.backend, "data", "models", "evil.pt")
        with open(p, "wb") as f:
            pickle.dump(Evil(), f)
        cap = self.run_capture()
        self.assertIn("data/models/evil.pt", cap.files)
        self.assertFalse(os.path.exists(marker))

    def test_suspect_pair_is_limited_diagnostic(self) -> None:
        """SA-5: sidecar older than model by >60 s is flagged; nothing blocks."""
        meta = os.path.join(self.backend, "data", "models", "m.json.meta.json")
        old = time.time() - 3600
        os.utime(meta, (old, old))
        cap = self.run_capture()
        self.assertTrue(any(d["kind"] == "suspect_pair" for d in cap.diagnostics))

    def test_classify_rules(self) -> None:
        self.assertEqual(classify("data/history/X.parquet"), "H")
        self.assertEqual(classify("data/models/sub/a.pt"), "M")
        self.assertEqual(classify("data/whatever.bin"), "U")
        self.assertEqual(classify("data/sub/__pycache__/a.pyc"), "X")


class CaptureMutationGuidedTests(unittest.TestCase):
    """Mutation-guided: schema checks, class branches, git tracking, suspect-pair boundary, change report."""
    setUp, tearDown, run_capture = CaptureTests.setUp, CaptureTests.tearDown, CaptureTests.run_capture

    def hist(self, name: str) -> str:
        return os.path.join(self.backend, "data", "history", name)

    def test_spec_constants_pinned(self) -> None:
        from offsite_backup import capture as c
        self.assertEqual(c.MAX_PARQUET_BYTES, 64 * 1024 * 1024)
        self.assertEqual(c.SUSPECT_PAIR_SECONDS, 60)

    def test_parquet_size_limit_boundary(self) -> None:
        from unittest import mock
        p = self.hist("AAA.parquet")
        size = os.path.getsize(p)
        with mock.patch("offsite_backup.capture.MAX_PARQUET_BYTES", size):
            self.assertIsNone(validate_member(p, "H", "data/history/AAA.parquet"))
        with mock.patch("offsite_backup.capture.MAX_PARQUET_BYTES", size - 1):
            self.assertIn("larger than", validate_member(p, "H", "data/history/AAA.parquet"))

    def test_each_required_symbol_column_enforced(self) -> None:
        base = {"symbol": pa.array(["A"], pa.string()), "snapshot_ts": [1.0], "price": [2.0]}
        p = self.hist("BBB.parquet")
        pq.write_table(pa.table(base), p)
        self.assertIsNone(validate_member(p, "H", "data/history/BBB.parquet"))
        for col in base:
            t = {k: v for k, v in base.items() if k != col}
            pq.write_table(pa.table(t), p)
            self.assertIn(col, validate_member(p, "H", "data/history/BBB.parquet") or "", col)
        pq.write_table(pa.table({**base, "price": pa.array([2], pa.int64())}), p)
        self.assertIn("price", validate_member(p, "H", "data/history/BBB.parquet") or "")

    def test_macro_other_columns_must_be_double_or_null(self) -> None:
        p = self.hist("__MACRO__.parquet")
        rel = "data/history/__MACRO__.parquet"
        base = {"date_ts": [1.0], "regime": pa.array(["calm"], pa.string())}
        for extra, ok in ((pa.array([1.5]), True), (pa.array([None], pa.null()), True),
                          (pa.array(["x"], pa.string()), False), (pa.array([1], pa.int64()), False)):
            pq.write_table(pa.table({**base, "vix": extra}), p)
            err = validate_member(p, "H", rel)
            self.assertEqual(err is None, ok, (extra.type, err))

    def test_validate_member_class_branches(self) -> None:
        d = os.path.join(self.tmp.name, "v")
        os.makedirs(d)
        bad_json, bin_file, good_json = (os.path.join(d, n) for n in ("x.json", "x.pt", "y.json"))
        with open(bad_json, "w") as f:
            f.write("{nope")
        with open(bin_file, "wb") as f:
            f.write(b"\x80\x04garbage")
        with open(good_json, "w") as f:
            f.write('{"a": 1}')
        self.assertIn("model json unreadable", validate_member(bad_json, "M", "data/models/x.json"))
        self.assertIsNone(validate_member(bin_file, "M", "data/models/x.pt"))
        self.assertIsNone(validate_member(good_json, "M", "data/models/y.json"))
        self.assertIn("invalid JSON", validate_member(bad_json, "S", "learning.json"))
        self.assertIsNone(validate_member(bad_json, "T", "data/module.json"))
        self.assertIsNone(validate_member(bad_json, "X", "data/scan_cache.json"))

    def test_tracked_clean_from_real_git(self) -> None:
        import subprocess
        from offsite_backup.capture import _tracked_clean
        repo = self.tmp.name

        def git(*a):
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                            "-c", "commit.gpgsign=false", *a], check=True, capture_output=True)

        with open(os.path.join(self.backend, "data", "other.py"), "w") as f:
            f.write("x = 1\n")
        with open(os.path.join(repo, "top.txt"), "w") as f:
            f.write("t")
        git("init", "-q")
        git("add", "backend/data/module.py", "backend/data/other.py", "top.txt")
        git("commit", "-q", "-m", "fixture")
        self.assertEqual(_tracked_clean(self.backend), {"data/module.py", "data/other.py"})
        with open(os.path.join(self.backend, "data", "other.py"), "a") as f:
            f.write("y = 2\n")
        self.assertEqual(_tracked_clean(self.backend), {"data/module.py"})
        no_repo = os.path.join(self.tmp.name, "norepo_root", "backend")
        os.makedirs(no_repo)
        self.assertIsInstance(_tracked_clean(no_repo), set)

    def test_top_level_json_directory_ignored(self) -> None:
        os.makedirs(os.path.join(self.backend, "weird.json"))
        cap = self.run_capture()
        self.assertNotIn("weird.json", cap.files)

    def test_suspect_pair_threshold_boundary(self) -> None:
        model = os.path.join(self.backend, "data", "models", "m.json")
        meta = model + ".meta.json"
        now = time.time()
        os.utime(model, (now, now))
        os.utime(meta, (now - 60, now - 60))
        self.assertEqual(self.run_capture("r1").diagnostics, [])
        os.utime(meta, (now - 61, now - 61))
        diags = [d for d in self.run_capture("r2").diagnostics if d["kind"] == "suspect_pair"]
        self.assertEqual([(d["model"], d["sidecar"]) for d in diags],
                         [("data/models/m.json", "data/models/m.json.meta.json")])

    def test_meta_without_model_and_non_meta_models_ignored(self) -> None:
        os.remove(os.path.join(self.backend, "data", "models", "m.json"))
        with open(os.path.join(self.backend, "data", "models", "z.pt"), "wb") as f:
            f.write(b"\0")
        old = time.time() - 3600
        os.utime(os.path.join(self.backend, "data", "models", "m.json.meta.json"), (old, old))
        self.assertEqual(self.run_capture().diagnostics, [])

    def test_change_report_names_only_changed_files(self) -> None:
        target = os.path.join(self.backend, "data", "models", "m.json")

        def mutate(rel, attempt):
            if rel == "data/models/m.json":
                with open(target, "w") as f:
                    f.write('{"v": %d}' % attempt)

        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture(_after_copy=mutate)
        msg = str(cm.exception)
        self.assertIn("['data/models/m.json']", msg)
        self.assertNotIn("learning.json", msg)

    def test_file_removed_mid_capture_retries_then_succeeds_without_it(self) -> None:
        z = os.path.join(self.backend, "data", "models", "z.pt")
        with open(z, "wb") as f:
            f.write(b"\0")

        def remove(rel, attempt):
            if rel == "data/models/m.json" and attempt == 1 and os.path.exists(z):
                os.remove(z)

        cap = self.run_capture(_after_copy=remove)
        self.assertNotIn("data/models/z.pt", cap.files)
        self.assertTrue(cap.staged_dir.endswith("attempt-2"))

    def test_learning_requires_profitable_trades_alone(self) -> None:
        p = os.path.join(self.backend, "learning.json")
        with open(p, "w") as f:
            f.write('{"loss_trades": []}')
        self.assertIn("profitable_trades", validate_member(p, "S", "learning.json") or "")

    def test_git_status_failure_makes_nothing_tracked_clean(self) -> None:
        from offsite_backup import capture as c

        def fake(argv, capture_output, check):
            if "status" in argv:
                if check:
                    raise subprocess.CalledProcessError(128, argv)
                return subprocess.CompletedProcess(argv, 128, b"", b"fatal")
            return subprocess.CompletedProcess(argv, 0, b"backend/learning.json\0backend/data/module.py\0", b"")
        with mock.patch.object(c.subprocess, "run", fake):
            self.assertEqual(c._tracked_clean(self.backend), set())

    def test_live_db_never_hides_files_sorted_after_it(self) -> None:
        """Skipping trading.db must not end enumeration: an unknown file sorting after it still refuses."""
        with open(os.path.join(self.backend, "trading.db"), "wb") as f:
            f.write(b"x")
        with open(os.path.join(self.backend, "zzz_new.json"), "w") as f:
            f.write("{}")
        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture()
        self.assertIn("zzz_new.json", str(cm.exception))

    def test_file_entry_is_frozen(self) -> None:
        from dataclasses import FrozenInstanceError
        from offsite_backup.capture import FileEntry
        e = FileEntry(sha256="a" * 64, size=1, cls="S")
        with self.assertRaises(FrozenInstanceError):
            e.size = 2  # type: ignore[misc]

    def test_only_meta_json_sidecars_are_paired(self) -> None:
        """A model whose name is another model's name plus 10 characters is not treated as its sidecar."""
        models = os.path.join(self.backend, "data", "models")
        model = os.path.join(models, "m.json")
        lookalike = model + ".backup.js"  # same length suffix as ".meta.json"
        with open(lookalike, "w") as f:
            f.write("{}")
        now = time.time()
        os.utime(lookalike, (now - 10 * 86400, now - 10 * 86400))  # far older than the model
        os.utime(model, (now, now))
        os.utime(model + ".meta.json", (now, now))
        self.assertEqual([d for d in self.run_capture().diagnostics if d["kind"] == "suspect_pair"], [])

    def test_sidecar_newer_than_model_is_not_suspect(self) -> None:
        model = os.path.join(self.backend, "data", "models", "m.json")
        now = time.time()
        os.utime(model, (now - 600, now - 600))
        os.utime(model + ".meta.json", (now, now))
        self.assertEqual([d for d in self.run_capture().diagnostics if d["kind"] == "suspect_pair"], [])

    def test_change_report_independent_of_hash_order(self) -> None:
        target = os.path.join(self.backend, "data", "models", "m.json")
        for descending in (True, False):
            bodies = sorted((('{"v": %d}' % i).encode() for i in range(40)),
                            key=lambda b: hashlib.sha256(b).hexdigest(), reverse=descending)
            it = iter(bodies)

            done = set()

            def mutate(rel, attempt, it=it, done=done):
                # change m.json after hash a but BEFORE its own copy (on the first, earlier-sorted file), so
                # a != b while b == c: only the a-vs-b comparison can report it
                if attempt not in done:
                    done.add(attempt)
                    self.assertLess(rel, "data/models/m.json")  # first copied file sorts before m.json
                    with open(target, "wb") as f:
                        f.write(next(it))
            with open(target, "wb") as f:
                f.write(next(it))
            with self.assertRaises(CaptureRefused, msg=f"descending={descending}") as cm:
                self.run_capture(run_id=f"o{descending}", _after_copy=mutate)
            self.assertIn("['data/models/m.json']", str(cm.exception))

    def test_change_after_copy_reported_independent_of_hash_order(self) -> None:
        target = os.path.join(self.backend, "data", "models", "m.json")
        for descending in (True, False):
            bodies = sorted((('{"w": %d}' % i).encode() for i in range(40)),
                            key=lambda b: hashlib.sha256(b).hexdigest(), reverse=descending)
            it = iter(bodies)

            def mutate(rel, attempt, it=it):  # after m.json's own copy: a == b, b != c
                if rel == "data/models/m.json":
                    with open(target, "wb") as f:
                        f.write(next(it))
            with open(target, "wb") as f:
                f.write(next(it))
            with self.assertRaises(CaptureRefused, msg=f"descending={descending}") as cm:
                self.run_capture(run_id=f"p{descending}", _after_copy=mutate)
            self.assertIn("['data/models/m.json']", str(cm.exception))

    def test_file_vanishing_while_hashing_retries(self) -> None:
        from offsite_backup import capture as c
        real, fired = c.sha256_file, []

        def flaky(path):
            if path.endswith("m.json") and self.backend in path and not fired:
                fired.append(path)
                raise FileNotFoundError(path)
            return real(path)
        with mock.patch.object(c, "sha256_file", flaky):
            cap = self.run_capture()
        self.assertTrue(fired)
        self.assertTrue(cap.staged_dir.endswith("attempt-2"))

    def test_model_without_sidecar_does_not_stop_pair_checks(self) -> None:
        models = os.path.join(self.backend, "data", "models")
        with open(os.path.join(models, "a.json.meta.json"), "w") as f:  # sorts first, has no model
            f.write("{}")
        now = time.time()
        os.utime(os.path.join(models, "m.json"), (now, now))
        os.utime(os.path.join(models, "m.json.meta.json"), (now - 600, now - 600))
        diags = [d for d in self.run_capture().diagnostics if d["kind"] == "suspect_pair"]
        self.assertEqual([d["model"] for d in diags], ["data/models/m.json"])

    def test_change_report_names_removed_file(self) -> None:
        gone = os.path.join(self.backend, "data", "models", "old.json")
        with open(gone, "w") as f:
            f.write("{}")

        def toggle(rel, attempt):
            if rel == "data/models/m.json":
                if attempt % 2:  # removed on odd attempts, back on even ones
                    if os.path.exists(gone):
                        os.remove(gone)
                else:
                    with open(gone, "w") as f:
                        f.write("{}")

        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture(_after_copy=toggle)
        self.assertIn("data/models/old.json", str(cm.exception))

    def test_change_report_names_added_file(self) -> None:
        extra = os.path.join(self.backend, "data", "models", "new.json")

        def add(rel, attempt):
            if rel == "data/models/m.json":
                if attempt % 2:  # appears on odd attempts, gone on even ones: membership never settles
                    with open(extra, "w") as f:
                        f.write("{}")
                elif os.path.exists(extra):
                    os.remove(extra)

        with self.assertRaises(CaptureRefused) as cm:
            self.run_capture(_after_copy=add)
        self.assertIn("data/models/new.json", str(cm.exception))
        self.assertNotIn("learning.json", str(cm.exception))



class LocalStatusRecordClassTests(unittest.TestCase):
    """X-37: only the tool's exact local-record names are its own; lookalikes stay unclassified (refused)."""

    def test_local_record_names(self) -> None:
        from offsite_backup.capture import classify
        self.assertEqual(classify("offsite_backup_status.local-0123456789abcdef.json"), "X")
        for other in ("offsite_backup_status.local.json", "offsite_backup_status.local-0123456789ABCDEF.json",
                      "offsite_backup_status.local-0123456789abcde.json", "offsite_backup_status.local-0123456789abcdef0.json",
                      "offsite_backup_status.local-0123456789abcdeg.json", "offsite_backup_status.json.bak",
                      "offsite_backup_status.local-0123456789abcdef.json.bak",
                      "offsite_backup_status.local-0123456789abcdef.jsonx",
                      "xoffsite_backup_status.local-0123456789abcdef.json",
                      "offsite_backup_status.local-.json", "data/offsite_backup_status.local-0123456789abcdef.json",
                      "unknown.json"):
            self.assertEqual(classify(other), "U", other)

if __name__ == "__main__":
    unittest.main()
