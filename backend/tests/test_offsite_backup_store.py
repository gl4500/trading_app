"""Object store: content-addressed, conditional create, no delete/overwrite in request traces.

R2 tests use botocore's Stubber; no network and no credentials.
"""
import tests._isolation  # noqa: F401 - must precede any backend import
import io
import logging
import os
import tempfile
import unittest

from botocore.exceptions import ClientError
from botocore.stub import ANY, Stubber

from offsite_backup.store import LocalDirStore, R2Store, object_key

SECRET = "s3cr3t-value-never-logged-0123456789"


class LocalDirStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = LocalDirStore(os.path.join(self.tmp.name, "store"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _file(self, name: str, data: bytes) -> str:
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_put_if_absent_never_overwrites(self) -> None:
        """SA-7/SA-8 support: a second put with different bytes is refused and leaves the first bytes."""
        self.assertTrue(self.store.put_if_absent("k/a", self._file("one", b"first")))
        self.assertFalse(self.store.put_if_absent("k/a", self._file("two", b"second")))
        out = os.path.join(self.tmp.name, "out")
        self.store.get("k/a", out)
        with open(out, "rb") as f:
            self.assertEqual(f.read(), b"first")

    def test_list_and_total_bytes(self) -> None:
        self.store.put_if_absent("p/x", self._file("x", b"12345"))
        self.store.put_if_absent("p/y", self._file("y", b"67"))
        self.store.put_if_absent("q/z", self._file("z", b"8"))
        self.assertEqual(sorted(self.store.list_keys("p/")), ["p/x", "p/y"])
        self.assertEqual(self.store.total_bytes("p/"), 7)
        self.assertTrue(self.store.exists("q/z"))
        self.assertFalse(self.store.exists("q/nope"))

    def test_local_rejects_key_escaping_root(self) -> None:
        with self.assertRaises(ValueError):
            self.store.put_if_absent("../escape", self._file("e", b"x"))

    def test_local_rejects_keys_resolving_to_root(self) -> None:
        for key in ("", ".", "a/..", "./."):
            with self.assertRaises(ValueError, msg=key):
                self.store.exists(key)

    def test_temp_upload_file_skipped_without_hiding_siblings(self) -> None:
        self.store.put_if_absent("p/x", self._file("x", b"12345"))
        self.store.put_if_absent("p/y", self._file("y", b"67"))
        with open(os.path.join(self.store.root, "p", ".put-leftover"), "wb") as f:
            f.write(b"partial")
        self.assertEqual(sorted(self.store.list_keys("p/")), ["p/x", "p/y"])
        self.assertEqual(self.store.total_bytes("p/"), 7)

    def test_object_key_layout(self) -> None:
        h = "ab" + "0" * 62
        self.assertEqual(object_key(h), f"objects/sha256/ab/{h}")
        with self.assertRaises(ValueError):
            object_key("not-a-hash")


class R2StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = R2Store("https://acct.r2.cloudflarestorage.com", "bkt", "AKID", SECRET)
        self.ops: list = []
        self.store.client.meta.events.register(
            "before-call.s3.*", lambda model, **kw: self.ops.append(model.name)
        )
        self.stub = Stubber(self.store.client)
        self.src = os.path.join(self.tmp.name, "f")
        with open(self.src, "wb") as f:
            f.write(b"payload")

    def tearDown(self) -> None:
        self.stub.deactivate()
        self.tmp.cleanup()

    def test_r2_put_is_conditional(self) -> None:
        """SA-7/SA-8: PutObject always carries IfNoneMatch='*'; 412 maps to False."""
        self.stub.add_response("put_object", {}, {"Bucket": "bkt", "Key": "k", "Body": ANY, "IfNoneMatch": "*"})
        self.stub.add_client_error("put_object", service_error_code="PreconditionFailed", http_status_code=412,
                                   expected_params={"Bucket": "bkt", "Key": "k", "Body": ANY, "IfNoneMatch": "*"})
        with self.stub:
            self.assertTrue(self.store.put_if_absent("k", self.src))
            self.assertFalse(self.store.put_if_absent("k", self.src))

    def test_r2_other_put_error_raises(self) -> None:
        self.stub.add_client_error("put_object", service_error_code="AccessDenied", http_status_code=403)
        with self.stub, self.assertRaises(ClientError):
            self.store.put_if_absent("k", self.src)

    def test_r2_request_trace_has_only_put_get_head_list(self) -> None:
        """No delete or copy/overwrite operation is ever issued."""
        self.stub.add_response("put_object", {}, None)
        self.stub.add_response("head_object", {"ContentLength": 7}, None)
        self.stub.add_response("get_object", {"Body": io.BytesIO(b"payload")}, None)
        self.stub.add_response("list_objects_v2", {"Contents": [{"Key": "k", "Size": 7}], "IsTruncated": False}, None)
        with self.stub:
            self.store.put_if_absent("k", self.src)
            self.store.exists("k")
            self.store.get("k", os.path.join(self.tmp.name, "out"))
            list(self.store.list_keys(""))
        self.assertTrue(set(self.ops) <= {"PutObject", "GetObject", "HeadObject", "ListObjectsV2"}, self.ops)

    def test_list_keys_paginates(self) -> None:
        self.stub.add_response("list_objects_v2",
                               {"Contents": [{"Key": "a", "Size": 1}], "IsTruncated": True, "NextContinuationToken": "t"},
                               {"Bucket": "bkt", "Prefix": "p"})
        self.stub.add_response("list_objects_v2",
                               {"Contents": [{"Key": "b", "Size": 2}], "IsTruncated": False},
                               {"Bucket": "bkt", "Prefix": "p", "ContinuationToken": "t"})
        with self.stub:
            self.assertEqual(list(self.store.list_keys("p")), ["a", "b"])

    def test_exists_false_on_404(self) -> None:
        self.stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
        with self.stub:
            self.assertFalse(self.store.exists("nope"))

    def test_exists_true_when_head_succeeds(self) -> None:
        self.stub.add_response("head_object", {"ContentLength": 7}, {"Bucket": "bkt", "Key": "k"})
        with self.stub:
            self.assertIs(self.store.exists("k"), True)

    def test_exists_other_errors_raise(self) -> None:
        for code in (403, 500):
            self.stub.add_client_error("head_object", service_error_code=str(code), http_status_code=code)
            with self.stub, self.assertRaises(ClientError, msg=code):
                self.store.exists("k")

    def test_put_server_error_raises_not_exists(self) -> None:
        self.stub.add_client_error("put_object", service_error_code="InternalError", http_status_code=500)
        with self.stub, self.assertRaises(ClientError):
            self.store.put_if_absent("k", self.src)

    def test_total_bytes_sums_every_page(self) -> None:
        self.stub.add_response("list_objects_v2",
                               {"Contents": [{"Key": "a", "Size": 5}, {"Key": "c"}], "IsTruncated": True,
                                "NextContinuationToken": "t"}, {"Bucket": "bkt", "Prefix": ""})
        self.stub.add_response("list_objects_v2", {"Contents": [{"Key": "b", "Size": 7}], "IsTruncated": False},
                               {"Bucket": "bkt", "Prefix": "", "ContinuationToken": "t"})
        with self.stub:
            self.assertEqual(self.store.total_bytes(""), 12)

    def test_client_timeouts_and_retries_pinned(self) -> None:
        cfg = self.store.client.meta.config
        self.assertEqual((cfg.connect_timeout, cfg.read_timeout), (30, 120))
        self.assertEqual(cfg.retries, {"total_max_attempts": 4, "mode": "standard"})  # botocore: 3 retries = 4 attempts

    def test_secret_absent_from_logs_and_repr(self) -> None:
        with self.assertLogs(level=logging.DEBUG) as cm:
            logging.getLogger("offsite_backup").debug("probe")
            self.stub.add_response("put_object", {}, None)
            with self.stub:
                self.store.put_if_absent("k", self.src)
        self.assertNotIn(SECRET, "\n".join(cm.output))
        self.assertNotIn(SECRET, repr(self.store))
        self.assertNotIn(SECRET, str(vars(self.store)))


if __name__ == "__main__":
    unittest.main()
