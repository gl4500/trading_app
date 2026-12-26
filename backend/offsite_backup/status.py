"""Status file (written only by the lock owner) and append-only skip log (SA-12)."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from typing import Optional

STALE_AFTER = timedelta(hours=26)
HUNG_AFTER = timedelta(hours=2)
_PRESERVED = ("last_success_utc", "last_success_generation", "last_success_digest", "last_drill_utc",
              "last_drill_label", "last_drill_generation", "last_drill_baseline_sha256")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_status(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_status(path: str, update: dict) -> dict:
    """Merge ``update`` into the status file atomically. Call only while holding the lock."""
    current = read_status(path)
    merged = dict(current)
    merged.update(update)
    for key in _PRESERVED:  # a failed run never clears earlier success/drill records
        if key in current and merged.get(key) is None:
            merged[key] = current[key]
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix=".status-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, sort_keys=True)
    os.replace(tmp, path)
    return merged


def is_stale(status: dict, now: Optional[datetime] = None) -> bool:
    last = status.get("last_success_utc")
    if not last:
        return True
    dt = datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return (now or utc_now()) - dt > STALE_AFTER


def append_skip(path: str, reason: str, owner_started_utc: Optional[str], now: Optional[datetime] = None) -> dict:
    """Append-only record for runs that did not get the lock; never touches the status file."""
    now = now or utc_now()
    entry = {"utc": iso(now), "result": reason, "owner_started_utc": owner_started_utc}
    if owner_started_utc:
        started = datetime.strptime(owner_started_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        entry["hung_owner_suspected"] = now - started > HUNG_AFTER
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry
