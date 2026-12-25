"""Hypothesis property tests (SA-4, SA-9, SA-11). Run with the isolated tool venv:

    cd backend
    C:/Users/gl450/.ta_test_tools/venv/Scripts/python.exe -m unittest tests.test_offsite_backup_properties
(with PYTHONPATH=..\\site-packages). Skipped under the bundled runtime, where Hypothesis is not installed.
"""
import tests._isolation  # noqa: F401 - must precede any backend import
import os
import tempfile
import unittest

try:
    from hypothesis import given, settings
    from hypothesis import strategies as st
    HAVE_HYPOTHESIS = True
except ImportError:  # bundled runtime: no Hypothesis by design
    HAVE_HYPOTHESIS = False

from offsite_backup.labels import (
    FAILED,
    INSPECTION_ONLY,
    RECOVERY_POINT,
    STRUCTURAL_RECOVERY,
    UNAVAILABLE,
    Discrepancy,
    compute_label,
)
from offsite_backup.manifest import validate_manifest
from offsite_backup.restore import validate_member_path
from tests.test_offsite_backup_manifest import sample_manifest

ROOT = os.path.join(tempfile.gettempdir(), "offsite_prop_root")


@unittest.skipUnless(HAVE_HYPOTHESIS, "Hypothesis only in the isolated tool venv")
class PropertyTests(unittest.TestCase):
    if HAVE_HYPOTHESIS:
        path_text = st.lists(st.sampled_from(list("ab./\\:C ") + ["..", "con", "\0", "é", "É"]),
                             min_size=0, max_size=12).map("".join)

        @settings(max_examples=500, deadline=None)
        @given(path_text)
        def test_accepted_paths_stay_under_root(self, rel):
            """SA-9: any path validate_member_path accepts resolves inside the root."""
            if validate_member_path(rel, ROOT) is None:
                dest = os.path.abspath(os.path.join(ROOT, *rel.split("/")))
                self.assertEqual(os.path.commonpath([dest, os.path.abspath(ROOT)]), os.path.abspath(ROOT))
                self.assertNotIn("\\", rel)
                self.assertNotIn(":", rel)
                self.assertNotIn("..", rel.split("/"))

        @settings(max_examples=300, deadline=None)
        @given(path_text)
        def test_manifest_rejects_what_restore_would_refuse_syntactically(self, rel):
            m = sample_manifest()
            m["artifacts"][rel] = {"sha256": "a" * 64, "size": 1, "class": "S"}
            if rel.startswith("/") or "\\" in rel or ":" in rel or "\0" in rel or not rel \
                    or any(p in ("", ".", "..") for p in rel.split("/")):
                self.assertTrue(validate_manifest(m))

        tier1_vals = st.sampled_from([True, False, UNAVAILABLE])
        disc = st.builds(Discrepancy, st.sampled_from(["cash", "shares"]), st.integers(1, 4),
                         st.sampled_from([None, "AAA", "BKNG"]),
                         st.sampled_from(["lag-explained", "split-candidate", "missing-performance", "unexplained"]),
                         st.floats(-1e6, 1e6), st.floats(-1e6, 1e6))

        @settings(max_examples=500, deadline=None)
        @given(st.sampled_from(["drill", "inspection"]), st.booleans(),
               st.dictionaries(st.sampled_from(["R1", "R2", "R4", "R6"]), tier1_vals, min_size=1),
               st.lists(disc, max_size=4), st.booleans())
        def test_label_table_invariants(self, mode, trust_ok, tier1, discs, use_baseline):
            """SA-11: conjunctive section L invariants hold for every input."""
            baseline = [d.to_dict() for d in discs] if use_baseline else None
            label = compute_label(mode, trust_ok, tier1, discs, baseline)
            if any(v is False for v in tier1.values()) or not trust_ok:
                self.assertEqual(label, FAILED)
            elif mode != "drill" or any(v is not True for v in tier1.values()):
                self.assertEqual(label, INSPECTION_ONLY)
            elif discs and not use_baseline:
                self.assertEqual(label, STRUCTURAL_RECOVERY)
            else:
                self.assertEqual(label, RECOVERY_POINT)
            if label == RECOVERY_POINT:
                self.assertEqual(mode, "drill")
                self.assertTrue(all(v is True for v in tier1.values()))



if HAVE_HYPOTHESIS:
    _SEGMENT = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789_-", min_size=1, max_size=12)


@unittest.skipUnless(HAVE_HYPOTHESIS, "Hypothesis only in the isolated tool venv")
class StoreRecordProperties(unittest.TestCase):
    """X-37: store identity -> record. Distinct directories never share attributed history; one directory,
    however spelled, always maps to one record; the production record is never a local one."""

    def setUp(self) -> None:
        from offsite_backup.__main__ import Paths
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = Paths(os.path.join(self.tmp.name, "backend"))

    if HAVE_HYPOTHESIS:
        @settings(max_examples=200, deadline=None)
        @given(st.lists(_SEGMENT, min_size=1, max_size=3), st.lists(_SEGMENT, min_size=1, max_size=3))
        def test_distinct_dirs_distinct_records(self, a, b) -> None:
            da, db = os.path.join(self.tmp.name, *a), os.path.join(self.tmp.name, *b)
            same = os.path.normcase(os.path.realpath(da)) == os.path.normcase(os.path.realpath(db))
            ra, rb = self.paths.status_for(f"local:{da}"), self.paths.status_for(f"local:{db}")
            self.assertEqual(ra == rb, same)
            self.assertNotEqual(ra, self.paths.status_for("r2"))

        @settings(max_examples=100, deadline=None)
        @given(st.lists(_SEGMENT, min_size=1, max_size=3), st.sampled_from(["", os.sep, os.sep + ".", os.sep + "x" + os.sep + ".."]))
        def test_spellings_of_one_dir_share_a_record(self, segs, suffix) -> None:
            d = os.path.join(self.tmp.name, *segs)
            self.assertEqual(self.paths.status_for(f"local:{d}{suffix}"), self.paths.status_for(f"local:{d}"))

        @settings(max_examples=200, deadline=None)
        @given(st.text(max_size=20))
        def test_only_supported_selectors_get_a_record(self, spec) -> None:
            supported = spec == "r2" or (spec.startswith("local:") and len(spec) > len("local:"))
            try:
                self.paths.status_for(spec)
                ok = True
            except ValueError:
                ok = False
            except OSError:  # an unresolvable local path still names a local store
                ok = True
            self.assertEqual(ok, supported, repr(spec))

if __name__ == "__main__":
    unittest.main()
