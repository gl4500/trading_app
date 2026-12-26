"""Verified publication: objects first (each read back), manifest last (SA-6, SA-7, SA-8).

Nothing is deleted or overwritten. An existing object or manifest is accepted
only if its bytes are exactly the expected bytes; otherwise publication refuses.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from typing import Callable, Optional

from .capture import sha256_file
from .manifest import canonical_bytes, manifest_digest
from .store import ObjectStore, object_key


@dataclass(frozen=True)
class PublishResult:
    generation_id: str
    manifest_digest: str
    uploaded: int
    reused_verified: int


class PublishRefused(Exception):
    pass


def manifest_key(generation_id: str) -> str:
    return f"generations/{generation_id}/manifest.json"


def verify_object_bytes(store: ObjectStore, key: str, expected_sha256: str, expected_size: int,
                        scratch_dir: str) -> bool:
    fd, tmp = tempfile.mkstemp(dir=scratch_dir, prefix=".verify-")
    os.close(fd)
    try:
        store.get(key, tmp)
        return os.path.getsize(tmp) == expected_size and sha256_file(tmp) == expected_sha256
    finally:
        os.remove(tmp)


def _publish_object(store: ObjectStore, src: str, sha: str, size: int, scratch: str) -> bool:
    key = object_key(sha)
    created = store.put_if_absent(key, src)
    if not verify_object_bytes(store, key, sha, size, scratch):
        raise PublishRefused(f"stored bytes do not match {key}")
    return created


def publish_generation(store: ObjectStore, staging_dir: str, db_snapshot_path: str, manifest: dict,
                       check: Optional[Callable[[], None]] = None) -> PublishResult:
    entries = [(db_snapshot_path, manifest["db"]["sha256"], manifest["db"]["size"])]
    for rel, e in sorted(manifest["artifacts"].items()):
        entries.append((os.path.join(staging_dir, *rel.split("/")), e["sha256"], e["size"]))
    for path, sha, size in entries:  # SA-6: staged bytes must still match before any upload
        if not os.path.isfile(path) or os.path.getsize(path) != size or sha256_file(path) != sha:
            raise PublishRefused(f"staged file no longer matches manifest: {path}")
    scratch = tempfile.mkdtemp(prefix="offsite-verify-")
    try:
        uploaded = reused = 0
        for path, sha, size in entries:
            if check is not None:
                check()
            if _publish_object(store, path, sha, size, scratch):
                uploaded += 1
            else:
                reused += 1
        if check is not None:  # X-33: never publish the manifest after the deadline
            check()
        body = canonical_bytes(manifest)
        mpath = os.path.join(scratch, "manifest.json")
        with open(mpath, "wb") as f:
            f.write(body)
        mkey = manifest_key(manifest["generation_id"])
        store.put_if_absent(mkey, mpath)  # existing key accepted only if identical (checked next)
        if not verify_object_bytes(store, mkey, hashlib.sha256(body).hexdigest(), len(body), scratch):
            raise PublishRefused(f"manifest key holds different bytes: {mkey}")
        return PublishResult(manifest["generation_id"], manifest_digest(manifest), uploaded, reused)
    finally:
        for name in os.listdir(scratch):
            os.remove(os.path.join(scratch, name))
        os.rmdir(scratch)
