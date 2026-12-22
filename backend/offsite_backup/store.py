"""Object stores for offsite backup: create-only, never delete or overwrite.

``ObjectStore`` deliberately has no delete method. ``R2Store`` issues only
PutObject (always conditional, ``If-None-Match: *``), GetObject, HeadObject and
ListObjectsV2; tests assert that trace.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from typing import Callable, Iterator, Optional, Protocol

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def object_key(sha256_hex: str) -> str:
    """Content-addressed key for an object with the given sha256."""
    if not _SHA256_RE.match(sha256_hex):
        raise ValueError("object_key needs a 64-char lowercase hex sha256")
    return f"objects/sha256/{sha256_hex[:2]}/{sha256_hex}"


class ObjectStore(Protocol):
    def exists(self, key: str) -> bool: ...
    def put_if_absent(self, key: str, src_path: str) -> bool: ...
    def get(self, key: str, dest_path: str) -> None: ...
    def list_keys(self, prefix: str) -> Iterator[str]: ...
    def total_bytes(self, prefix: str, check: Optional[Callable[[], None]] = None) -> int: ...


class LocalDirStore:
    """Filesystem store used by tests, local drills and the e2e workflow."""

    def __init__(self, root: str) -> None:
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)

    def _path(self, key: str) -> str:
        p = os.path.abspath(os.path.join(self.root, *key.split("/")))
        if os.path.commonpath([p, self.root]) != self.root or p == self.root:
            raise ValueError(f"key escapes store root: {key!r}")
        return p

    def exists(self, key: str) -> bool:
        return os.path.isfile(self._path(key))

    def put_if_absent(self, key: str, src_path: str) -> bool:
        dest = self._path(key)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix=".put-")
        try:
            with os.fdopen(fd, "wb") as out, open(src_path, "rb") as src:
                shutil.copyfileobj(src, out)
            try:
                os.link(tmp, dest)  # fails if dest exists: create-only
            except FileExistsError:
                return False
            return True
        finally:
            os.remove(tmp)

    def get(self, key: str, dest_path: str) -> None:
        shutil.copyfile(self._path(key), dest_path)

    def list_keys(self, prefix: str) -> Iterator[str]:
        for dirpath, _dirs, files in os.walk(self.root):
            for name in files:
                if name.startswith(".put-"):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, name), self.root).replace(os.sep, "/")
                if rel.startswith(prefix):
                    yield rel

    def total_bytes(self, prefix: str, check: Optional[Callable[[], None]] = None) -> int:
        total = 0
        for k in self.list_keys(prefix):
            if check is not None:
                check()
            total += os.path.getsize(self._path(k))
        return total


CONNECT_TIMEOUT_S = 30  # X-33: every R2 call is bounded; no call can hold the lock indefinitely
READ_TIMEOUT_S = 120


class R2Store:
    """Cloudflare R2 through its S3 API. Credentials are passed to boto3 and not kept on self."""

    def __init__(self, endpoint: str, bucket: str, access_key_id: str, secret_access_key: str) -> None:
        import boto3  # local: only needed for remote runs
        from botocore.config import Config

        self.bucket = bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name="auto",
            config=Config(retries={"max_attempts": 3, "mode": "standard"},
                          connect_timeout=CONNECT_TIMEOUT_S, read_timeout=READ_TIMEOUT_S),
        )

    def __repr__(self) -> str:
        return f"R2Store(bucket={self.bucket!r})"

    def exists(self, key: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return False
            raise

    def put_if_absent(self, key: str, src_path: str) -> bool:
        from botocore.exceptions import ClientError

        with open(src_path, "rb") as body:
            try:
                self.client.put_object(Bucket=self.bucket, Key=key, Body=body, IfNoneMatch="*")
                return True
            except ClientError as e:
                if e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 412:
                    return False
                raise

    def get(self, key: str, dest_path: str) -> None:
        resp = self.client.get_object(Bucket=self.bucket, Key=key)
        with open(dest_path, "wb") as out:
            shutil.copyfileobj(resp["Body"], out)

    def _pages(self, prefix: str, check: Optional[Callable[[], None]] = None) -> Iterator[dict]:
        kwargs = {"Bucket": self.bucket, "Prefix": prefix}
        while True:
            if check is not None:  # X-33: deadline checked per listing page
                check()
            page = self.client.list_objects_v2(**kwargs)
            for item in page.get("Contents", []):
                yield item
            if not page.get("IsTruncated"):
                return
            kwargs["ContinuationToken"] = page["NextContinuationToken"]

    def list_keys(self, prefix: str) -> Iterator[str]:
        for item in self._pages(prefix):
            yield item["Key"]

    def total_bytes(self, prefix: str, check: Optional[Callable[[], None]] = None) -> int:
        total = 0
        for item in self._pages(prefix, check=check):
            total += int(item.get("Size", 0))
        return total
