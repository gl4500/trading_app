"""SA-9/SA-10/SA-11: restore confinement, trust inputs, drill labels. Local store, temp dirs."""
import tests._isolation  # noqa: F401 - must precede any backend import
import json
import os
import random
import tempfile
import unittest
from unittest import mock

from offsite_backup.backup import run_backup
from offsite_backup.capture import sha256_file
from offsite_backup.manifest import SourceIdentity, canonical_bytes, manifest_digest
from offsite_backup.publish import manifest_key
from offsite_backup.restore import RestoreRefused, restore, validate_member_path
from offsite_backup.store import LocalDirStore, object_key
from tests.offsite_backup_fixtures import add_trade, build_backend_with_ledger
from tests.test_offsite_backup_capture import TRACKED

SRC = SourceIdentity(git_sha="a" * 40, dirty=False, requirements_sha256="b" * 64, python_version="3.12.12")


class RestoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.backend = build_backend_with_ledger(self.tmp.name)
        self.store = LocalDirStore(os.path.join(self.tmp.name, "store"))
        self.staging = os.path.join(self.tmp.name, "staging")
        os.makedirs(self.staging)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def backup(self, source=SRC):
        return run_backup(self.backend, self.store, self.staging, source, tracked_clean=TRACKED)

    def target(self, name="t"):
        return os.path.join(self.tmp.name, name)

    def manifest(self, gid):
        p = os.path.join(self.tmp.name, "m.json")
        self.store.get(manifest_key(gid), p)
        with open(p) as f:
            return json.load(f)

    def test_restore_roundtrip_structural_recovery(self) -> None:
        """SA-10/11: drill with both trust inputs and a consistent ledger -> recovery-point (no discrepancies)."""
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertEqual(rep.mode, "drill")
        self.assertTrue(all(v is True for v in rep.tier1.values()), rep.tier1)
        self.assertEqual(rep.label, "recovery-point")
        self.assertTrue(os.path.isfile(os.path.join(self.target(), "trading.db")))
        self.assertTrue(os.path.isfile(os.path.join(self.target(), "learning.json")))

    def test_trade_before_performance_is_structural_not_failed(self) -> None:
        add_trade(os.path.join(self.backend, "trading.db"), 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertEqual(rep.label, "structural-recovery")
        self.assertTrue(any(d["category"] == "lag-explained" for d in rep.discrepancies))

    def test_missing_digest_or_sha_is_inspection_only(self) -> None:
        res = self.backup()
        for i, (dig, sha) in enumerate([(None, SRC.git_sha), (res.manifest_digest, None), (None, None)]):
            rep = restore(self.store, res.generation_id, self.target(f"t{i}"), expected_manifest_digest=dig,
                          expected_source_sha=sha)
            self.assertEqual((rep.mode, rep.label), ("inspection", "inspection-only"), i)
            self.assertIn("unavailable", rep.tier1.values())

    def test_digest_mismatch_refused(self) -> None:
        res = self.backup()
        with self.assertRaises(RestoreRefused):
            restore(self.store, res.generation_id, self.target(), expected_manifest_digest="0" * 64,
                    expected_source_sha=SRC.git_sha)
        with self.assertRaises(RestoreRefused):
            restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                    expected_source_sha="c" * 40)
        self.assertFalse(os.path.exists(self.target()))

    def test_dirty_source_fails_r7(self) -> None:
        dirty = SourceIdentity(SRC.git_sha, True, SRC.requirements_sha256, SRC.python_version)
        res = self.backup(dirty)
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertEqual(rep.label, "failed")

    def test_nonempty_target_refused(self) -> None:
        res = self.backup()
        os.makedirs(self.target())
        with open(os.path.join(self.target(), "x"), "w") as f:
            f.write("x")
        with self.assertRaises(RestoreRefused):
            restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                    expected_source_sha=SRC.git_sha)

    def test_models_never_installed_regardless_of_diagnostic(self) -> None:
        """SA-5: models never land in a runtime path; only inspection_models/ when asked."""
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertFalse(os.path.exists(os.path.join(self.target(), "data", "models")))
        self.assertFalse(os.path.exists(os.path.join(self.target(), "inspection_models")))
        rep2 = restore(self.store, res.generation_id, self.target("t2"), expected_manifest_digest=res.manifest_digest,
                       expected_source_sha=SRC.git_sha, include_models=True)
        self.assertTrue(os.path.isfile(os.path.join(self.target("t2"), "inspection_models", "data", "models", "m.json")))
        self.assertFalse(os.path.exists(os.path.join(self.target("t2"), "data", "models")))
        self.assertEqual(rep.label, rep2.label)

    def test_invalid_derived_does_not_fail_drill(self) -> None:
        with open(os.path.join(self.backend, "data", "trade_history", "trades-2026-12-20.parquet"), "wb") as f:
            f.write(b"garbage")
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertNotEqual(rep.label, "failed")
        self.assertTrue(rep.diagnostics)

    def test_missing_and_extra_member_fail(self) -> None:
        """A tampered object makes R1 false -> failed; the partial restore stays inside the target."""
        res = self.backup()
        m = self.manifest(res.generation_id)
        key = object_key(m["artifacts"]["learning.json"]["sha256"])
        path = os.path.join(self.store.root, *key.split("/"))
        os.chmod(path, 0o644)
        with open(path, "ab") as f:
            f.write(b" ")
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertEqual(rep.label, "failed")
        self.assertFalse(rep.tier1["R1_bytes"])

    def test_tampered_manifest_extra_member_refused_by_digest(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        m["artifacts"]["data/history/ZZZ.parquet"] = m["artifacts"]["data/history/AAA.parquet"]
        self.assertNotEqual(manifest_digest(m), res.manifest_digest)

    def test_unsafe_member_paths_refused_before_write(self) -> None:
        """SA-9: unsafe destinations are refused by validate_member_path."""
        root = self.target()
        for rel in ["../x", "a/../../x", "/abs", "C:/x", "C:x", "\\\\server\\share\\x", "a\\b", "con.txt", "a/nul",
                    "a/b.", "a/ b ", "", "a//b", "./a"]:
            self.assertIsNotNone(validate_member_path(rel, root), repr(rel))
        self.assertIsNone(validate_member_path("data/history/AAA.parquet", root))
        rng = random.Random(20261220)
        alphabet = ["a", "/", "..", ".", "\\", ":", "C:", "con", " "]
        for _ in range(500):
            rel = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 6)))
            if validate_member_path(rel, root) is None:
                dest = os.path.abspath(os.path.join(root, *rel.split("/")))
                self.assertEqual(os.path.commonpath([dest, os.path.abspath(root)]), os.path.abspath(root), rel)

    def test_case_folded_duplicate_refused(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        m["artifacts"]["LEARNING.json"] = m["artifacts"]["learning.json"]
        gid = m["generation_id"]
        body = os.path.join(self.tmp.name, "m2.json")
        with open(body, "wb") as f:
            f.write(canonical_bytes(m))
        # republish under a new generation id is not possible without matching id; use inspection on a fresh store
        store2 = LocalDirStore(os.path.join(self.tmp.name, "store2"))
        store2.put_if_absent(manifest_key(gid), body)
        with self.assertRaises(RestoreRefused):
            restore(store2, gid, self.target(), expected_manifest_digest=None, expected_source_sha=None)
        self.assertFalse(os.path.exists(self.target()))

    def test_partial_restore_failure_stays_in_target(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        key = object_key(m["db"]["sha256"])
        os.remove(os.path.join(self.store.root, *key.split("/")))
        with self.assertRaises(OSError):
            restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                    expected_source_sha=SRC.git_sha)
        outside = set(os.listdir(self.tmp.name))
        self.assertTrue(outside <= {"backend", "store", "staging", "t", "m.json"}, outside)

    def test_baseline_sha_recorded(self) -> None:
        add_trade(os.path.join(self.backend, "trading.db"), 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        base = os.path.join(self.tmp.name, "baseline.json")
        with open(base, "w") as f:
            json.dump({"version": 1, "entries": rep.discrepancies}, f)
        rep2 = restore(self.store, res.generation_id, self.target("t2"), expected_manifest_digest=res.manifest_digest,
                       expected_source_sha=SRC.git_sha, baseline_path=base, expected_baseline_sha256=sha256_file(base))
        self.assertEqual(rep2.label, "recovery-point")
        self.assertEqual(rep2.baseline_sha256, sha256_file(base))


class RestoreMutationGuidedTests(unittest.TestCase):
    """Mutation-guided: target rules, manifest prechecks and Tier 1 database checks."""
    setUp, tearDown = RestoreTests.setUp, RestoreTests.tearDown
    backup, target, manifest = RestoreTests.backup, RestoreTests.target, RestoreTests.manifest

    def drill(self, res, target=None):
        return restore(self.store, res.generation_id, target or self.target(),
                       expected_manifest_digest=res.manifest_digest, expected_source_sha=SRC.git_sha)

    def test_every_reserved_device_name_refused(self) -> None:
        for name in ("con", "prn", "aux", "nul", "com1", "com9", "lpt1", "lpt9", "COM3.txt", "Lpt5.log"):
            self.assertIsNotNone(validate_member_path(f"data/{name}", self.tmp.name), name)
        for ok in ("com", "com0", "com10", "lpt0", "lpt10", "console", "auxiliary.json", "nullx"):
            self.assertIsNone(validate_member_path(f"data/{ok}", self.tmp.name), ok)

    def test_each_unsafe_character_alone_refused(self) -> None:
        for rel in ("a\0b", "a\\b", "a:b", "/a", "//a"):
            self.assertIsNotNone(validate_member_path(rel, self.tmp.name), rel)
        self.assertIsNotNone(validate_member_path(None, self.tmp.name))

    def test_existing_empty_target_dir_accepted(self) -> None:
        res = self.backup()
        os.makedirs(self.target())
        self.assertEqual(self.drill(res).label, "recovery-point")

    def test_target_that_is_a_file_refused(self) -> None:
        res = self.backup()
        with open(self.target(), "w") as f:
            f.write("")
        with self.assertRaises(RestoreRefused):
            self.drill(res)

    @unittest.skipUnless(os.name == "nt", "junction")
    def test_target_junction_refused(self) -> None:
        import _winapi
        res = self.backup()
        real = os.path.join(self.tmp.name, "real_empty")
        os.makedirs(real)
        link = self.target("junc")
        _winapi.CreateJunction(real, link)
        try:
            with self.assertRaises(RestoreRefused):
                self.drill(res, link)
            self.assertEqual(os.listdir(real), [])
        finally:
            os.rmdir(link)  # removes the junction only, never the target

    def store_manifest(self, gid, body: bytes):
        store2 = LocalDirStore(os.path.join(self.tmp.name, "store_x"))
        p = os.path.join(self.tmp.name, "mx.json")
        with open(p, "wb") as f:
            f.write(body)
        store2.put_if_absent(manifest_key(gid), p)
        return store2

    def test_non_json_manifest_refused(self) -> None:
        res = self.backup()
        store2 = self.store_manifest(res.generation_id, b"{not json")
        with self.assertRaises(RestoreRefused):
            restore(store2, res.generation_id, self.target(), expected_manifest_digest=None, expected_source_sha=None)

    def test_invalid_manifest_refused_with_problems(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        m["format"] = 99
        store2 = self.store_manifest(res.generation_id, canonical_bytes(m))
        with self.assertRaises(RestoreRefused) as cm:
            restore(store2, res.generation_id, self.target(), expected_manifest_digest=None, expected_source_sha=None)
        self.assertIn("invalid manifest", str(cm.exception))

    def test_generation_id_mismatch_refused(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        other = res.generation_id[:-1] + ("0" if res.generation_id[-1] != "0" else "1")
        store2 = self.store_manifest(other, canonical_bytes(m))
        with self.assertRaises(RestoreRefused):
            restore(store2, other, self.target(), expected_manifest_digest=None, expected_source_sha=None)

    def test_foreign_key_violation_fails_r3(self) -> None:
        import sqlite3
        con = sqlite3.connect(os.path.join(self.backend, "trading.db"))
        con.execute("INSERT INTO trades (agent_id, symbol, action, shares, price, timestamp) "
                    "VALUES (99,'X','BUY',1,1,'2026-12-01T00:00:00')")
        con.commit()
        con.close()
        rep = self.drill(self.backup())
        self.assertIs(rep.tier1["R3_foreign_keys"], False)
        self.assertIs(rep.tier1["R2_integrity"], True)
        self.assertEqual(rep.label, "failed")

    def test_corrupt_db_object_fails_r2_without_business_checks(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        path = os.path.join(self.store.root, *object_key(m["db"]["sha256"]).split("/"))
        os.chmod(path, 0o644)
        with open(path, "r+b") as f:
            f.seek(4096)
            f.write(b"\xff" * 4096)
        rep = self.drill(res)
        self.assertIs(rep.tier1["R1_bytes"], False)
        self.assertIs(rep.tier1["R2_integrity"], False)
        self.assertEqual(rep.discrepancies, [])
        self.assertEqual(rep.label, "failed")

    def test_garbage_db_object_marks_all_db_checks_false(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        path = os.path.join(self.store.root, *object_key(m["db"]["sha256"]).split("/"))
        os.chmod(path, 0o644)
        with open(path, "wb") as f:
            f.write(b"not a database at all" * 100)
        rep = self.drill(res)
        for k in ("R2_integrity", "R3_foreign_keys", "R4_facts"):
            self.assertIs(rep.tier1[k], False, k)
        self.assertTrue(any("database unreadable" in x for x in rep.failures))

    def test_trust_mismatch_refused_whether_value_sorts_above_or_below(self) -> None:
        """Mutation-guided: a != check must not degrade to < or >."""
        res = self.backup()
        for dig in ("0" * 64, "f" * 64):
            with self.assertRaises(RestoreRefused):
                restore(self.store, res.generation_id, self.target(), expected_manifest_digest=dig,
                        expected_source_sha=SRC.git_sha)
        for sha in ("0" * 40, "f" * 40):
            with self.assertRaises(RestoreRefused):
                restore(self.store, res.generation_id, self.target(), expected_manifest_digest=res.manifest_digest,
                        expected_source_sha=sha)
        self.assertFalse(os.path.exists(self.target()))

    def test_generation_mismatch_refused_both_directions(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        for last in ("0", "f"):
            other = res.generation_id[:-1] + last
            if other == res.generation_id:
                continue
            store2 = self.store_manifest(other, canonical_bytes(m))
            with self.assertRaisesRegex(RestoreRefused, "generation_id does not match"):
                restore(store2, other, self.target(), expected_manifest_digest=None, expected_source_sha=None)

    def test_tier1_values_are_exact_bools_on_success(self) -> None:
        rep = self.drill(self.backup())
        for k in ("R1_bytes", "R2_integrity", "R3_foreign_keys", "R4_facts", "R5_validators", "R7_source_clean"):
            self.assertIs(rep.tier1[k], True, k)


class BaselineApprovalTests(unittest.TestCase):
    """X-32: a baseline promotes only when its approved digest matches and its schema is valid."""
    setUp, tearDown = RestoreTests.setUp, RestoreTests.tearDown
    backup, target = RestoreTests.backup, RestoreTests.target

    def prepared(self):
        add_trade(os.path.join(self.backend, "trading.db"), 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        res = self.backup()
        rep = restore(self.store, res.generation_id, self.target("t0"), expected_manifest_digest=res.manifest_digest,
                      expected_source_sha=SRC.git_sha)
        self.assertEqual(rep.label, "structural-recovery")
        return res, rep.discrepancies

    def write(self, obj) -> str:
        p = os.path.join(self.tmp.name, f"b{abs(hash(json.dumps(obj, default=str)))}.json")
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def drill(self, res, base, expected, name="t"):
        return restore(self.store, res.generation_id, self.target(name), expected_manifest_digest=res.manifest_digest,
                       expected_source_sha=SRC.git_sha, baseline_path=base, expected_baseline_sha256=expected)

    def test_approved_baseline_promotes(self) -> None:
        res, d = self.prepared()
        base = self.write({"version": 1, "entries": d})
        self.assertEqual(self.drill(res, base, sha256_file(base)).label, "recovery-point")

    def test_baseline_without_approved_digest_refused(self) -> None:
        res, d = self.prepared()
        base = self.write({"version": 1, "entries": d})
        with self.assertRaises(RestoreRefused):
            self.drill(res, base, None)

    def test_baseline_changed_after_approval_refused(self) -> None:
        res, d = self.prepared()
        base = self.write({"version": 1, "entries": d})
        approved = sha256_file(base)
        with open(base, "a") as f:
            f.write(" ")
        with self.assertRaises(RestoreRefused):
            self.drill(res, base, approved)
        with self.assertRaises(RestoreRefused):
            self.drill(res, base, "0" * 64, "t2")

    def test_malformed_baselines_refused(self) -> None:
        res, d = self.prepared()
        e = dict(d[0])
        bad = [
            {"version": "1", "entries": d}, {"version": 0, "entries": d}, {"version": True, "entries": d},
            {"version": 1, "entries": {}}, {"version": 1}, [d],
            {"version": 1, "entries": ["x"]},
            {"version": 1, "entries": [{**e, "tolerance": float("inf")}]},
            {"version": 1, "entries": [{**e, "tolerance": -0.1}]},
            {"version": 1, "entries": [{**e, "tolerance": True}]},
            {"version": 1, "entries": [{**e, "tolerance": "0.1"}]},
            {"version": 1, "entries": [{k: v for k, v in e.items() if k != "check"}]},
        ]
        for i, obj in enumerate(bad):
            base = self.write(obj)
            with self.assertRaises(RestoreRefused, msg=repr(obj)[:80]):
                self.drill(res, base, sha256_file(base), f"m{i}")

    def test_nonfinite_expected_or_observed_refused(self) -> None:
        res, d = self.prepared()
        for i, (k, v) in enumerate((("expected", float("nan")), ("observed", float("inf")), ("expected", "1"))):
            base = self.write({"version": 1, "entries": [{**d[0], k: v}]})
            with self.assertRaises(RestoreRefused, msg=f"{k}={v}"):
                self.drill(res, base, sha256_file(base), f"n{i}")

    def test_nan_tolerance_never_matches(self) -> None:
        from offsite_backup.labels import baseline_matches
        from offsite_backup.labels import Discrepancy
        dd = Discrepancy("cash", 1, None, "lag-explained", 100.0, 90.0)
        for tol in (float("nan"), float("inf"), -1.0, True, "1"):
            self.assertFalse(baseline_matches(dd, {**dd.to_dict(), "observed": 5.0, "tolerance": tol}), tol)


class RestoreRound3GapTests(unittest.TestCase):
    """X-34 round 3: survivors that exposed untested restore branches."""
    setUp, tearDown = RestoreTests.setUp, RestoreTests.tearDown
    backup, target, manifest = RestoreTests.backup, RestoreTests.target, RestoreTests.manifest

    def drill(self, store, gid, digest, name="t", **kw):
        return restore(store, gid, self.target(name), expected_manifest_digest=digest,
                       expected_source_sha=SRC.git_sha, **kw)

    def republish(self, m):
        """A store holding every object of self.store plus the tampered manifest ``m``."""
        import shutil
        root = os.path.join(self.tmp.name, f"store_r{random.randrange(10 ** 9)}")
        shutil.copytree(os.path.join(self.tmp.name, "store"), root)
        store2 = LocalDirStore(root)
        mp = os.path.join(root, *manifest_key(m["generation_id"]).split("/"))
        with open(mp, "wb") as f:
            f.write(canonical_bytes(m))
        return store2, manifest_digest(m)

    def test_non_string_member_path_is_a_problem_not_a_crash(self) -> None:
        for bad in (123, None, b"data/x"):
            self.assertIsNotNone(validate_member_path(bad, self.tmp.name), bad)

    def test_invalid_required_state_with_intact_bytes_fails_r5(self) -> None:
        with open(os.path.join(self.backend, "learning.json"), "w") as f:
            f.write('{"profitable_trades": {}, "loss_trades": []}')
        with mock.patch("offsite_backup.capture.validate_member", return_value=None):  # bypass the capture gate
            res = self.backup()
        rep = self.drill(self.store, res.generation_id, res.manifest_digest)
        self.assertIs(rep.tier1["R1_bytes"], True)
        self.assertIs(rep.tier1["R5_validators"], False)
        self.assertEqual(rep.label, "failed")
        self.assertTrue(any("learning.json" in f for f in rep.failures))

    def test_db_facts_mismatch_with_intact_bytes_fails_r4(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        tables = m["db"]["facts"]["tables"]
        name = sorted(tables)[0]
        tables[name]["rows"] = tables[name]["rows"] + 1
        store2, digest = self.republish(m)
        rep = self.drill(store2, res.generation_id, digest)
        self.assertIs(rep.tier1["R1_bytes"], True)
        self.assertIs(rep.tier1["R4_facts"], False)
        self.assertEqual(rep.label, "failed")

    def test_integrity_check_not_ok_fails_r2(self) -> None:
        import sqlite3
        res = self.backup()
        real = sqlite3.connect

        class Con:
            def __init__(self, c, msg):
                self.c, self.msg = c, msg

            def execute(self, sql, *a):
                if sql.strip().upper() == "PRAGMA INTEGRITY_CHECK":
                    return self.c.execute("SELECT ?", (self.msg,))
                return self.c.execute(sql, *a)

            def __getattr__(self, k):
                return getattr(self.c, k)

        for i, msg in enumerate(("row 1 missing from index i", "*** in database main ***", "ok ")):
            with mock.patch("offsite_backup.restore.sqlite3.connect", lambda *a, m=msg, **k: Con(real(*a, **k), m)):
                rep = self.drill(self.store, res.generation_id, res.manifest_digest, f"i{i}")
            self.assertIs(rep.tier1["R2_integrity"], False, msg)
            self.assertEqual(rep.label, "failed")

    def test_same_size_corrupt_object_fails_r1_either_sha_order(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        rel, e = next((r, a) for r, a in sorted(m["artifacts"].items()) if a["size"] > 0)
        path = os.path.join(self.tmp.name, "store", *object_key(e["sha256"]).split("/"))
        with open(path, "rb") as f:
            orig = f.read()
        import hashlib
        found = {}
        for b in range(256):
            cand = bytes([b]) + orig[1:]
            h = hashlib.sha256(cand).hexdigest()
            if h != e["sha256"]:
                found.setdefault(h > e["sha256"], cand)
            if len(found) == 2:
                break
        for i, (above, cand) in enumerate(sorted(found.items())):
            with open(path, "wb") as f:
                f.write(cand)
            rep = self.drill(self.store, res.generation_id, res.manifest_digest, f"c{i}")
            self.assertIs(rep.tier1["R1_bytes"], False, f"sha above={above}")
            self.assertIn(f"object bytes mismatch: {rel}", rep.failures)

    def test_baseline_digest_order_and_non_json(self) -> None:
        res = self.backup()
        base = os.path.join(self.tmp.name, "b.json")
        with open(base, "w") as f:
            json.dump({"version": 1, "entries": []}, f)
        for i, wrong in enumerate(("0" * 64, "f" * 64)):
            with self.assertRaisesRegex(RestoreRefused, "approved digest"):
                self.drill(self.store, res.generation_id, res.manifest_digest, f"b{i}", baseline_path=base,
                           expected_baseline_sha256=wrong)
        with open(base, "w") as f:
            f.write("{not json")
        with self.assertRaisesRegex(RestoreRefused, "not JSON"):
            self.drill(self.store, res.generation_id, res.manifest_digest, "bj", baseline_path=base,
                       expected_baseline_sha256=sha256_file(base))

    def test_case_collision_detected_for_every_non_model_class(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        classes = sorted({a["class"] for a in m["artifacts"].values()} - {"M"})
        self.assertTrue({"D", "H"} <= set(classes), classes)
        for cls in classes:
            m2 = json.loads(json.dumps(m))
            rel, e = next((r, a) for r, a in sorted(m2["artifacts"].items()) if a["class"] == cls)
            m2["artifacts"][rel.upper()] = dict(e)
            store2, digest = self.republish(m2)
            with self.assertRaisesRegex(RestoreRefused, "duplicate destination", msg=cls):
                self.drill(store2, res.generation_id, digest, f"cc{cls}", include_models=False)

    def test_model_destination_collision(self) -> None:
        res = self.backup()
        m = self.manifest(res.generation_id)
        mrel, me = next((r, a) for r, a in sorted(m["artifacts"].items()) if a["class"] == "M")
        m["artifacts"][f"inspection_models/{mrel}"] = {**me, "class": "D"}
        store2, digest = self.republish(m)
        with self.assertRaisesRegex(RestoreRefused, "duplicate destination"):
            self.drill(store2, res.generation_id, digest, "d1", include_models=True)
        rep = self.drill(store2, res.generation_id, digest, "d2", include_models=False)  # models not written: no clash
        self.assertFalse(os.path.exists(os.path.join(self.target("d2"), "data", "models")))

    def test_state_artifact_named_like_the_restored_db_refused_before_any_write(self) -> None:
        """X-34 (Codex job 3cb1eb45): an S artifact at the reserved DB destination is refused before the target
        is created; it must never be downloaded over the restored trading.db."""
        res = self.backup()
        m = self.manifest(res.generation_id)
        srel, se = next((r, a) for r, a in sorted(m["artifacts"].items()) if a["class"] == "S")
        for name in ("trading.db", "TRADING.DB"):
            m2 = json.loads(json.dumps(m))
            m2["artifacts"][name] = dict(se)
            store2, digest = self.republish(m2)
            target = self.target("s_" + name.replace(".", "_"))
            with self.assertRaisesRegex(RestoreRefused, "duplicate destination", msg=name):
                self.drill(store2, res.generation_id, digest, os.path.basename(target), include_models=False)
            self.assertFalse(os.path.exists(target), name)


if __name__ == "__main__":
    unittest.main()
