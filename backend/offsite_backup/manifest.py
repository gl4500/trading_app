"""Generation manifest: identity, DB facts, classified artifacts, policy (SA-8, SA-10).

The manifest holds no secret material. Its canonical bytes (sorted keys, UTF-8,
newline-terminated) are what is published and what the trusted digest covers.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import List

from .capture import Capture
from .db_snapshot import DbFacts, facts_to_dict

MANIFEST_FORMAT = 3
GENERATION_ID_RE = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{12}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
CLASSES = {"H", "S", "D", "M"}
DEFAULT_POLICY = {"rpo_hours": 24, "rto_hours": None, "retention": "keep-all", "bucket_lock": False,
                  "budget_warning_bytes": 8 * 1024 ** 3}


@dataclass(frozen=True)
class SourceIdentity:
    git_sha: str
    dirty: bool
    requirements_sha256: str
    python_version: str


def new_generation_id(now_utc: datetime) -> str:
    return now_utc.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:12]


def build_manifest(generation_id: str, source: SourceIdentity, db_sha256: str, db_size: int,
                   db_facts: DbFacts, capture: Capture, policy: dict) -> dict:
    return {
        "format": MANIFEST_FORMAT,
        "generation_id": generation_id,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": asdict(source),
        "db": {"sha256": db_sha256, "size": db_size, "facts": facts_to_dict(db_facts)},
        "artifacts": {rel: {"sha256": e.sha256, "size": e.size, "class": e.cls}
                      for rel, e in sorted(capture.files.items())},
        "diagnostics": capture.diagnostics,
        "policy": dict(policy),
        "limits": ["env and non-secret runtime config not captured", "models retained unverified, never installed",
                   "trusted digest relies on local status and ledger record, no signing key"],
    }


def canonical_bytes(m: dict) -> bytes:
    return (json.dumps(m, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode("utf-8")


def manifest_digest(m: dict) -> str:
    import hashlib

    return hashlib.sha256(canonical_bytes(m)).hexdigest()


def _path_syntax_ok(rel: object) -> bool:
    if not isinstance(rel, str) or not rel or len(rel) > 400:
        return False
    if rel.startswith(("/", "\\")) or "\\" in rel or ":" in rel or "\0" in rel:
        return False
    return all(part not in ("", ".", "..") for part in rel.split("/"))


def validate_manifest(m: object) -> List[str]:
    """Return a list of problems; empty means structurally valid."""
    if not isinstance(m, dict):
        return ["manifest is not an object"]
    errs: List[str] = []
    fmt = m.get("format")
    if type(fmt) is not int or fmt != MANIFEST_FORMAT:  # exact JSON integer: no float 3.0, bool or string (X-34)
        errs.append(f"unsupported format {fmt!r}")
    gid = m.get("generation_id")
    if not isinstance(gid, str) or not GENERATION_ID_RE.match(gid):
        errs.append("bad generation_id")
    src = m.get("source")
    if not isinstance(src, dict) or not isinstance(src.get("git_sha"), str) or not GIT_SHA_RE.match(src["git_sha"]) \
            or not isinstance(src.get("dirty"), bool):
        errs.append("bad source identity")
    db = m.get("db")
    if not isinstance(db, dict) or not isinstance(db.get("sha256"), str) or not SHA256_RE.match(db["sha256"]) \
            or type(db.get("size")) is not int or not isinstance(db.get("facts"), dict):
        errs.append("bad db entry")
    arts = m.get("artifacts")
    if not isinstance(arts, dict):
        errs.append("artifacts is not an object")
    else:
        for rel, e in arts.items():
            if not _path_syntax_ok(rel):
                errs.append(f"bad artifact path {rel!r}")
            elif not isinstance(e, dict) or not isinstance(e.get("sha256"), str) or not SHA256_RE.match(e["sha256"]) \
                    or type(e.get("size")) is not int or e["size"] < 0 or e.get("class") not in CLASSES:
                errs.append(f"bad artifact entry {rel!r}")
    return errs
