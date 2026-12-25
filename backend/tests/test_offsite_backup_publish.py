"""SA-6/SA-7/SA-8: verified publication, manifest last, no delete/overwrite."""
import tests._isolation  # noqa: F401 - must precede any backend import
import os
import tempfile
import unittest
from datetime import datetime, timezone

from offsite_backup.capture import Capture, FileEntry, sha256_file
from offsite_backup.db_snapshot import DbFacts, TableFacts
from offsite_backup.manifest import DEFAULT_POLICY, SourceIdentity, build_manifest, canonical_bytes, new_generation_id
from offsite_backup.publish import PublishRefused, manifest_key, publish_generation
from offsite_backup.store import LocalDirStore, object_key


class RecordingStore(LocalDirStore):
    """LocalDirStore that records calls and can fail on the Nth put."""

    def __init__(self, root, fail_on_put=None):
        super().__init__(root)
        self.calls = []
        self.fail_on_put = fail_on_put
        self.puts = 0

    def put_if_absent(self, key, src_path):
        self.puts += 1
        if self.fail_on_put is not None and self.puts == self.fail_on_put:
            raise ConnectionError("network down")
        self.calls.append(("put", key))
        return super().put_if_absent(key, src_path)

    def get(self, key, dest_path):
        self.calls.append(("get", key))
        return super().get(key, dest_path)


class PublishTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.staging = os.path.join(self.tmp.name, "staging")
        os.makedirs(os.path.join(self.staging, "data", "history"))
        self.files = {"learning.json": b'{"a":1}', "data/history/AAA.parquet": b"PAR1...PAR1",
                      "risk_assessment.json": b'{"b":2}'}
        for rel, data in self.files.items():
            with open(os.path.join(self.staging, *rel.split("/")), "wb") as f:
                f.write(data)
        self.db = os.path.join(self.tmp.name, "snap.db")
        with open(self.db, "wb") as f:
            f.write(b"SQLite format 3\0fake")
        self.manifest = self.make_manifest()
        self.store_root = os.path.join(self.tmp.name, "store")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_manifest(self) -> dict:
        cap = Capture(files={rel: FileEntry(sha256_file(os.path.join(self.staging, *rel.split("/"))), len(d),
                                            "H" if rel.endswith(".parquet") else "S")
                             for rel, d in self.files.items()})
        facts = DbFacts({}, 5, {"t": TableFacts(0, None, None, "0" * 64)})
        src = SourceIdentity("a" * 40, False, "b" * 64, "3.12.12")
        return build_manifest(new_generation_id(datetime.now(timezone.utc)), src, sha256_file(self.db),
                              os.path.getsize(self.db), facts, cap, DEFAULT_POLICY)

    def test_manifest_last_in_trace(self) -> None:
        """SA-8: the manifest put is the final put."""
        store = RecordingStore(self.store_root)
        res = publish_generation(store, self.staging, self.db, self.manifest)
        puts = [k for op, k in store.calls if op == "put"]
        self.assertEqual(puts[-1], manifest_key(self.manifest["generation_id"]))
        self.assertEqual(res.uploaded, 4)

    def test_failure_before_manifest_leaves_no_generation_and_rerun_reuses(self) -> None:
        """SA-8: a failure mid-upload leaves no generation; the rerun reuses uploaded objects."""
        with self.assertRaises(ConnectionError):
            publish_generation(RecordingStore(self.store_root, fail_on_put=3), self.staging, self.db, self.manifest)
        store = RecordingStore(self.store_root)
        self.assertEqual(list(store.list_keys("generations/")), [])
        res = publish_generation(store, self.staging, self.db, self.manifest)
        self.assertGreaterEqual(res.reused_verified, 2)
        self.assertTrue(store.exists(manifest_key(self.manifest["generation_id"])))

    def test_existing_object_wrong_bytes_refuses(self) -> None:
        """SA-7: the right key already holds wrong bytes -> refuse, never overwrite."""
        store = LocalDirStore(self.store_root)
        sha = self.manifest["artifacts"]["learning.json"]["sha256"]
        bad = os.path.join(self.tmp.name, "bad")
        with open(bad, "wb") as f:
            f.write(b"corrupt")
        store.put_if_absent(object_key(sha), bad)
        with self.assertRaises(PublishRefused):
            publish_generation(store, self.staging, self.db, self.manifest)
        out = os.path.join(self.tmp.name, "out")
        store.get(object_key(sha), out)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"corrupt")
        self.assertEqual(list(store.list_keys("generations/")), [])

    def test_staging_changed_after_manifest_refuses(self) -> None:
        """SA-6: staged bytes changed after the manifest was built -> refuse before any upload."""
        with open(os.path.join(self.staging, "learning.json"), "wb") as f:
            f.write(b'{"a":2}')
        store = RecordingStore(self.store_root)
        with self.assertRaises(PublishRefused):
            publish_generation(store, self.staging, self.db, self.manifest)
        self.assertEqual(store.calls, [])

    def test_corrupt_roundtrip_refuses(self) -> None:
        class CorruptingStore(LocalDirStore):
            def get(self, key, dest_path):
                super().get(key, dest_path)
                with open(dest_path, "ab") as f:
                    f.write(b"x")

        with self.assertRaises(PublishRefused):
            publish_generation(CorruptingStore(self.store_root), self.staging, self.db, self.manifest)

    def test_same_manifest_key_different_bytes_refuses(self) -> None:
        store = LocalDirStore(self.store_root)
        other = os.path.join(self.tmp.name, "other.json")
        with open(other, "wb") as f:
            f.write(b"{}\n")
        store.put_if_absent(manifest_key(self.manifest["generation_id"]), other)
        with self.assertRaises(PublishRefused):
            publish_generation(store, self.staging, self.db, self.manifest)

    def test_identical_manifest_republish_accepted(self) -> None:
        store = LocalDirStore(self.store_root)
        publish_generation(store, self.staging, self.db, self.manifest)
        res = publish_generation(store, self.staging, self.db, self.manifest)
        self.assertEqual(res.uploaded, 0)

    def test_no_delete_or_overwrite_in_trace(self) -> None:
        store = RecordingStore(self.store_root)
        publish_generation(store, self.staging, self.db, self.manifest)
        self.assertTrue({op for op, _ in store.calls} <= {"put", "get"})
        self.assertFalse(any(n.startswith(("delete", "remove", "copy")) for n in dir(store)))

    def test_unchanged_files_reused_across_generations(self) -> None:
        store = LocalDirStore(self.store_root)
        publish_generation(store, self.staging, self.db, self.manifest)
        m2 = self.make_manifest()
        res = publish_generation(store, self.staging, self.db, m2)
        self.assertEqual((res.uploaded, res.reused_verified), (0, 4))
        self.assertEqual(len(list(store.list_keys("generations/"))), 2)
        self.assertNotEqual(canonical_bytes(m2), canonical_bytes(self.manifest))


class PublishEqualSizeTests(unittest.TestCase):
    """Mutation-guided: size and hash are each checked on their own."""
    setUp, tearDown, make_manifest = PublishTests.setUp, PublishTests.tearDown, PublishTests.make_manifest

    def test_same_size_staged_change_refused(self) -> None:
        with open(os.path.join(self.staging, "learning.json"), "wb") as f:
            f.write(b'{"a":2}')  # same length, different bytes
        with self.assertRaises(PublishRefused):
            publish_generation(RecordingStore(self.store_root), self.staging, self.db, self.manifest)

    def test_size_only_change_refused(self) -> None:
        m = self.make_manifest()
        m["artifacts"]["learning.json"]["size"] += 1  # hash still right, size wrong
        with self.assertRaises(PublishRefused):
            publish_generation(RecordingStore(self.store_root), self.staging, self.db, m)

    def test_existing_object_same_size_wrong_bytes_refused(self) -> None:
        store = RecordingStore(self.store_root)
        sha = self.manifest["artifacts"]["learning.json"]["sha256"]
        bad = os.path.join(self.tmp.name, "bad")
        with open(bad, "wb") as f:
            f.write(b'{"a":9}')
        store.put_if_absent(object_key(sha), bad)
        with self.assertRaises(PublishRefused):
            publish_generation(store, self.staging, self.db, self.manifest)

    def test_existing_object_right_prefix_wrong_size_refused(self) -> None:
        store = RecordingStore(self.store_root)
        sha = self.manifest["artifacts"]["learning.json"]["sha256"]
        bad = os.path.join(self.tmp.name, "bad")
        with open(bad, "wb") as f:
            f.write(b'{"a":1}  ')
        store.put_if_absent(object_key(sha), bad)
        with self.assertRaises(PublishRefused):
            publish_generation(store, self.staging, self.db, self.manifest)


class PublishShaOrderTests(unittest.TestCase):
    """X-34 round 3: wrong same-size bytes refuse whether their sha sorts above or below the expected sha."""
    setUp, tearDown, make_manifest = PublishTests.setUp, PublishTests.tearDown, PublishTests.make_manifest

    def variants(self):
        """Same-length learning.json bodies whose sha256 sorts above and below the manifest's."""
        import hashlib
        want = self.manifest["artifacts"]["learning.json"]["sha256"]
        found = {}
        for ch in "0123456789bcdefghijklmnopqrstuvwxyz":
            body = ('{"' + ch + '":1}').encode()
            h = hashlib.sha256(body).hexdigest()
            if h != want:
                found.setdefault(h > want, body)
        self.assertEqual(len(found), 2)
        return found

    def test_staged_change_refused_either_order(self) -> None:
        for above, body in self.variants().items():
            with open(os.path.join(self.staging, "learning.json"), "wb") as f:
                f.write(body)
            store = RecordingStore(self.store_root + str(above))
            with self.assertRaisesRegex(PublishRefused, "no longer matches", msg=f"above={above}"):
                publish_generation(store, self.staging, self.db, self.manifest)
            self.assertEqual(store.puts, 0)  # SA-6: refused before any upload

    def test_existing_object_wrong_bytes_refused_either_order(self) -> None:
        sha = self.manifest["artifacts"]["learning.json"]["sha256"]
        for above, body in self.variants().items():
            store = RecordingStore(self.store_root + str(above))
            bad = os.path.join(self.tmp.name, f"bad{above}")
            with open(bad, "wb") as f:
                f.write(body)
            store.put_if_absent(object_key(sha), bad)
            with self.assertRaises(PublishRefused, msg=f"above={above}"):
                publish_generation(store, self.staging, self.db, self.manifest)

    def test_missing_staged_file_refused(self) -> None:
        os.remove(os.path.join(self.staging, "risk_assessment.json"))
        store = RecordingStore(self.store_root)
        with self.assertRaisesRegex(PublishRefused, "no longer matches"):
            publish_generation(store, self.staging, self.db, self.manifest)
        self.assertEqual(store.puts, 0)

    def test_publish_result_is_immutable(self) -> None:
        import dataclasses
        res = publish_generation(RecordingStore(self.store_root), self.staging, self.db, self.manifest)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            res.uploaded = 0


if __name__ == "__main__":
    unittest.main()
