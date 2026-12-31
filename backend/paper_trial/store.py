"""Atomic per-session file store with a sha256 hash chain, and an exclusive run lock.

Serialization convention: JSON with sort_keys, separators (",", ":"), a trailing
newline and UTF-8. A Decimal is written as the tagged object {"$dec": "<str>"} and
decoded back to Decimal on read, so Decimal("101.23") round-trips exactly (floats are
never used for money). Callers pass dates as ISO strings.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from paper_trial.paths import safe_path

_SESSION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
_TMP_RE = re.compile(r"^\.\d{4}-\d{2}-\d{2}\.tmp$")
_TAG = "$dec"


class SessionExists(RuntimeError):
    """A session file for that date already exists; history is never rewritten."""


class StoreIntegrityError(RuntimeError):
    """The sessions directory holds a file the store cannot interpret (caller records an incident)."""


class LockHeld(RuntimeError):
    """The run lock already exists (runner exits 3)."""


def _default(o):
    if isinstance(o, Decimal):
        return {_TAG: str(o)}
    raise TypeError(f"not serializable: {type(o).__name__}")


def _hook(d: dict):
    if len(d) == 1 and _TAG in d:
        return Decimal(d[_TAG])
    return d


def canonical_bytes(obj: dict) -> bytes:
    """The exact bytes write_atomic writes for obj (sorted keys, compact separators, ASCII, tagged
    Decimals, trailing newline); hash these to get the sha256 of a stored file."""
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, default=_default) + "\n").encode("utf-8")


def write_atomic(path: Path, obj: dict) -> None:
    """Write obj to `.<stem>.tmp` beside path, fsync, then os.replace onto path."""
    path = Path(path)
    tmp = path.with_name("." + path.stem + ".tmp")
    data = canonical_bytes(obj)
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def read(path: Path) -> dict:
    return json.loads(Path(path).read_bytes().decode("utf-8"), object_hook=_hook)


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class SessionStore:
    """One file per processed session: sessions/<YYYY-MM-DD>.json."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.dir = safe_path(self.root, "sessions")
        self.dir.mkdir(parents=True, exist_ok=True)

    def _file(self, d: date) -> Path:
        return safe_path(self.root, f"sessions/{d.isoformat()}.json")

    def processed(self) -> list[date]:
        out = []
        for p in self.dir.iterdir():
            if not _SESSION_RE.match(p.name):
                continue
            try:
                out.append(date.fromisoformat(p.stem))
            except ValueError as exc:
                raise StoreIntegrityError(f"invalid session file name: {p.name}") from exc
        return sorted(out)

    def load(self, d: date) -> dict:
        return read(self._file(d))

    def commit(self, d: date, payload: dict) -> None:
        """Add prev_sha256 (sha of the latest earlier session file, else None) and write atomically."""
        if self._file(d).exists():
            raise SessionExists(f"session already stored: {d.isoformat()}")
        earlier = [x for x in self.processed() if x < d]
        prev = _sha(self._file(earlier[-1])) if earlier else None
        write_atomic(self._file(d), {**payload, "prev_sha256": prev})

    def verify_chain(self) -> list[str]:
        """Return a list of problems (empty = intact). Edits to the last file need a replay to detect."""
        problems: list[str] = []
        prev_hash = None
        for d in self.processed():
            f = self._file(d)
            try:
                recorded = read(f).get("prev_sha256")
            except (ValueError, OSError) as exc:
                problems.append(f"{d}: unreadable ({exc})")
                prev_hash = _sha(f)
                continue
            if recorded != prev_hash:
                problems.append(f"{d}: prev_sha256 mismatch")
            prev_hash = _sha(f)
        return problems

    def remove_orphans(self) -> list[str]:
        """Remove leftover `.<date>.tmp` files by exact name; return the names removed."""
        removed = []
        for p in sorted(self.dir.iterdir()):
            if _TMP_RE.match(p.name):
                safe_path(self.root, f"sessions/{p.name}").unlink()
                removed.append(p.name)
        return removed


class Lock:
    """Exclusive run lock: root/lock created with O_CREAT|O_EXCL holding pid and start time."""

    def __init__(self, root: Path) -> None:
        self.path = safe_path(Path(root), "lock")
        self._held = False

    def __enter__(self) -> "Lock":
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise LockHeld(f"lock exists: {self.path}") from exc
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"pid": os.getpid(),
                           "started_utc": datetime.now(timezone.utc).isoformat()}, fh)
        except BaseException:
            self.path.unlink(missing_ok=True)
            raise
        self._held = True
        return self

    def __exit__(self, *exc) -> None:
        if self._held:
            self.path.unlink(missing_ok=True)
            self._held = False
