"""SA-8/SA-10 inputs: manifest identity, canonical form, validation."""
import tests._isolation  # noqa: F401 - must precede any backend import
import copy
import json
import random
import unittest
from datetime import datetime, timezone

from offsite_backup.capture import Capture, FileEntry
from offsite_backup.db_snapshot import DbFacts, TableFacts
from offsite_backup.manifest import (
    DEFAULT_POLICY,
    GENERATION_ID_RE,
    SourceIdentity,
    build_manifest,
    canonical_bytes,
    manifest_digest,
    new_generation_id,
    validate_manifest,
)

SECRET = "s3cr3t-value-never-in-manifest"


def sample_manifest() -> dict:
    facts = DbFacts(schema_sql={"t": "CREATE TABLE t(x)"}, schema_version=5,
                    tables={"t": TableFacts(rows=1, min_rowid=1, max_rowid=1, content_sha256="a" * 64)})
    cap = Capture(files={"learning.json": FileEntry("b" * 64, 10, "S"),
                         "data/history/AAA.parquet": FileEntry("c" * 64, 20, "H")})
    src = SourceIdentity(git_sha="d" * 40, dirty=False, requirements_sha256="e" * 64, python_version="3.12.12")
    return build_manifest(new_generation_id(datetime(2026, 12, 20, tzinfo=timezone.utc)), src, "f" * 64, 100,
                          facts, cap, DEFAULT_POLICY)


class ManifestTests(unittest.TestCase):
    def test_ids_unique_same_second(self) -> None:
        now = datetime(2026, 12, 20, 3, 4, 5, tzinfo=timezone.utc)
        ids = {new_generation_id(now) for _ in range(1000)}
        self.assertEqual(len(ids), 1000)
        self.assertTrue(all(GENERATION_ID_RE.match(i) and i.startswith("20261220T030405Z-") for i in ids))

    def test_valid_manifest_has_no_problems(self) -> None:
        self.assertEqual(validate_manifest(sample_manifest()), [])

    def test_no_secret_material(self) -> None:
        text = canonical_bytes(sample_manifest()).decode()
        self.assertNotIn("R2_", text)
        self.assertNotIn(SECRET, text)

    def test_canonical_stable(self) -> None:
        m = sample_manifest()
        self.assertEqual(canonical_bytes(m), canonical_bytes(copy.deepcopy(m)))
        self.assertTrue(canonical_bytes(m).endswith(b"\n"))
        self.assertEqual(len(manifest_digest(m)), 64)

    def test_validate_manifest_rejects_fixed_mutations(self) -> None:
        base = sample_manifest()
        cases = {
            "format": lambda m: m.__setitem__("format", 2),
            "gid": lambda m: m.__setitem__("generation_id", "x"),
            "sha": lambda m: m["source"].__setitem__("git_sha", "zz"),
            "dirty": lambda m: m["source"].__setitem__("dirty", "no"),
            "dbsha": lambda m: m["db"].__setitem__("sha256", "A" * 64),
            "boolsize": lambda m: m["db"].__setitem__("size", True),
            "abs": lambda m: m["artifacts"].__setitem__("/etc/x", {"sha256": "a" * 64, "size": 1, "class": "S"}),
            "drive": lambda m: m["artifacts"].__setitem__("C:/x", {"sha256": "a" * 64, "size": 1, "class": "S"}),
            "dotdot": lambda m: m["artifacts"].__setitem__("a/../../x", {"sha256": "a" * 64, "size": 1, "class": "S"}),
            "backslash": lambda m: m["artifacts"].__setitem__("a\\b", {"sha256": "a" * 64, "size": 1, "class": "S"}),
            "class": lambda m: m["artifacts"]["learning.json"].__setitem__("class", "X"),
            "neg": lambda m: m["artifacts"]["learning.json"].__setitem__("size", -1),
        }
        for name, mutate in cases.items():
            m = copy.deepcopy(base)
            mutate(m)
            self.assertTrue(validate_manifest(m), name)
        self.assertTrue(validate_manifest([]))

    def test_validate_manifest_rejects_random_path_mutations(self) -> None:
        """Supplementary seeded randomized cases (Hypothesis versions live in test_offsite_backup_properties)."""
        rng = random.Random(20261220)
        alphabet = ["a", "/", "\\", "..", ".", ":", "C:", "\0", ""]
        for _ in range(500):
            rel = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 6)))
            m = sample_manifest()
            m["artifacts"][rel] = {"sha256": "a" * 64, "size": 1, "class": "S"}
            bad = (rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel or "\0" in rel or not rel
                   or any(p in ("", ".", "..") for p in rel.split("/")))
            self.assertEqual(bool(validate_manifest(m)), bad, repr(rel))


class ManifestMutationGuidedTests(unittest.TestCase):
    """Mutation-guided: spec constants and each validation condition on its own."""

    def test_spec_constants_pinned(self) -> None:
        from offsite_backup.manifest import MANIFEST_FORMAT
        self.assertEqual(MANIFEST_FORMAT, 3)
        self.assertEqual(DEFAULT_POLICY, {"rpo_hours": 24, "rto_hours": None, "retention": "keep-all",
                                          "bucket_lock": False, "budget_warning_bytes": 8 * 1024 ** 3})

    def test_canonical_bytes_are_ascii_sorted_compact(self) -> None:
        from offsite_backup.manifest import canonical_bytes
        self.assertEqual(canonical_bytes({"b": 1, "a": "\u00e9"}), b'{"a":"\\u00e9","b":1}\n')

    def bad(self, mutate) -> list:
        m = sample_manifest()
        mutate(m)
        return validate_manifest(m)

    def test_path_length_boundary(self) -> None:
        ok, long = "a" * 400, "a" * 401
        self.assertEqual(self.bad(lambda m: m["artifacts"].__setitem__(ok, m["artifacts"]["learning.json"])), [])
        self.assertTrue(self.bad(lambda m: m["artifacts"].__setitem__(long, m["artifacts"]["learning.json"])))

    def test_each_condition_alone(self) -> None:
        cases = {
            "format": lambda m: m.__setitem__("format", 2),
            "format_str": lambda m: m.__setitem__("format", "3"),
            "src_not_dict": lambda m: m.__setitem__("source", []),
            "sha_not_str": lambda m: m["source"].__setitem__("git_sha", 1),
            "sha_bad": lambda m: m["source"].__setitem__("git_sha", "z" * 40),
            "dirty_not_bool": lambda m: m["source"].__setitem__("dirty", 0),
            "db_not_dict": lambda m: m.__setitem__("db", []),
            "db_sha_not_str": lambda m: m["db"].__setitem__("sha256", None),
            "db_sha_bad": lambda m: m["db"].__setitem__("sha256", "g" * 64),
            "db_size_bool": lambda m: m["db"].__setitem__("size", True),
            "db_size_float": lambda m: m["db"].__setitem__("size", 1.0),
            "db_facts": lambda m: m["db"].__setitem__("facts", []),
            "art_not_dict": lambda m: m["artifacts"].__setitem__("learning.json", []),
            "art_sha_none": lambda m: m["artifacts"]["learning.json"].__setitem__("sha256", None),
            "art_sha_bad": lambda m: m["artifacts"]["learning.json"].__setitem__("sha256", "B" * 63),
            "art_size_bool": lambda m: m["artifacts"]["learning.json"].__setitem__("size", False),
            "art_size_neg": lambda m: m["artifacts"]["learning.json"].__setitem__("size", -1),
            "art_class": lambda m: m["artifacts"]["learning.json"].__setitem__("class", "Q"),
        }
        for name, mut in cases.items():
            self.assertTrue(self.bad(mut), name)
        self.assertEqual(self.bad(lambda m: m["artifacts"]["learning.json"].__setitem__("size", 0)), [])


class ManifestFormatWireTypeTests(unittest.TestCase):
    """X-34 (Codex job d28166d6): the wire contract for "format" is an exact JSON integer equal to MANIFEST_FORMAT."""

    def test_exact_integer_format_accepted(self) -> None:
        m = json.loads(json.dumps(sample_manifest()))  # as restore sees it: parsed from JSON
        self.assertEqual(m["format"], 3)
        self.assertEqual(validate_manifest(m), [])

    def test_non_integer_or_wrong_format_refused(self) -> None:
        for raw in ("3.0", "true", "false", '"3"', "4", "2", "null", "3.5", "1e0", "[3]"):
            m = json.loads(json.dumps(sample_manifest()))
            m["format"] = json.loads(raw)
            self.assertTrue(any("format" in p for p in validate_manifest(m)), raw)
        m = json.loads(json.dumps(sample_manifest()))
        del m["format"]
        self.assertTrue(any("format" in p for p in validate_manifest(m)))


class ManifestRound3GapTests(unittest.TestCase):
    def test_non_string_paths_rejected(self) -> None:
        from offsite_backup.manifest import _path_syntax_ok
        for bad in (5, None, b"data/x", ["a"]):
            self.assertFalse(_path_syntax_ok(bad), repr(bad))

    def test_source_identity_is_immutable(self) -> None:
        import dataclasses
        src = SourceIdentity("a" * 40, False, "b" * 64, "3.12.12")
        with self.assertRaises(dataclasses.FrozenInstanceError):
            src.dirty = True


if __name__ == "__main__":
    unittest.main()
