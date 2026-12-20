"""Restore a generation into an empty scratch directory and drill it (SA-9, SA-10, SA-11).

Never writes into the running app. Paths are validated before any write.
Drill mode needs both trust inputs (manifest digest and source SHA); without
either, the run is inspection-only and can never earn a higher label.
"""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .capture import sha256_file, validate_member
from .db_snapshot import db_facts, facts_to_dict
from .labels import baseline_problems, UNAVAILABLE, business_diagnostics, compute_label, to_discrepancies
from .manifest import manifest_digest, validate_manifest
from .publish import manifest_key
from .store import ObjectStore, object_key

_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
DB_NAME = "trading.db"
MODELS_DIR = "inspection_models"


class RestoreRefused(Exception):
    pass


@dataclass
class DrillReport:
    generation_id: str
    mode: str
    tier1: Dict[str, object]
    discrepancies: List[dict]
    baseline_sha256: Optional[str]
    label: str
    failures: List[str] = field(default_factory=list)
    diagnostics: List[dict] = field(default_factory=list)


def validate_member_path(rel: str, root: str) -> Optional[str]:
    """Return a problem string, or None if ``rel`` is safe to write under ``root``."""
    if not isinstance(rel, str) or not rel or "\0" in rel or "\\" in rel or ":" in rel:
        return f"unsafe path {rel!r}"
    if rel.startswith("/"):  # also covers "//" UNC-style roots
        return f"absolute path {rel!r}"
    parts = rel.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            return f"bad path segment in {rel!r}"
        stem = part.split(".")[0].lower()
        if stem in _RESERVED or part.endswith((" ", ".")):
            return f"reserved or trailing-dot name in {rel!r}"
    root_abs = os.path.abspath(root)
    dest = os.path.abspath(os.path.join(root_abs, *parts))
    if os.path.commonpath([dest, root_abs]) != root_abs:
        return f"path escapes target {rel!r}"
    return None


def _norm(rel: str) -> str:
    return unicodedata.normalize("NFC", rel).casefold()


def _is_link(path: str) -> bool:
    return os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def _load_manifest(store: ObjectStore, generation_id: str, scratch: str) -> dict:
    p = os.path.join(scratch, "manifest.json")
    store.get(manifest_key(generation_id), p)
    with open(p, "r", encoding="utf-8") as f:
        try:
            return json.load(f)
        except ValueError as e:
            raise RestoreRefused(f"manifest is not JSON: {e}") from e


def _prechecks(manifest: dict, generation_id: str, target_dir: str, expected_digest: Optional[str],
               expected_sha: Optional[str], include_models: bool) -> None:
    problems = validate_manifest(manifest)
    if problems:
        raise RestoreRefused("invalid manifest: " + "; ".join(problems))
    if manifest["generation_id"] != generation_id:
        raise RestoreRefused("manifest generation_id does not match the requested generation")
    if expected_digest is not None and manifest_digest(manifest) != expected_digest:
        raise RestoreRefused("manifest digest does not match the trusted digest")
    if expected_sha is not None and manifest["source"]["git_sha"] != expected_sha:
        raise RestoreRefused("manifest source SHA does not match the expected SHA")
    seen = {_norm(DB_NAME)}
    for rel, e in manifest["artifacts"].items():
        dest_rel = f"{MODELS_DIR}/{rel}" if e["class"] == "M" else rel
        problem = validate_member_path(dest_rel, target_dir)
        if problem:
            raise RestoreRefused(problem)
        if e["class"] == "M" and not include_models:
            continue
        key = _norm(dest_rel)
        if key in seen:
            raise RestoreRefused(f"duplicate destination after normalization: {rel!r}")
        seen.add(key)
    if os.path.exists(target_dir):
        if _is_link(target_dir) or not os.path.isdir(target_dir) or os.listdir(target_dir):
            raise RestoreRefused("target must be absent or an empty, non-link directory")


def _load_baseline(path: Optional[str], expected_sha256: Optional[str]):
    """X-32: a baseline is used only if its digest equals the operator-approved digest and it is valid."""
    if not path:
        return None, None
    if not expected_sha256:
        raise RestoreRefused("a baseline needs its approved sha256 (--baseline-sha256)")
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise RestoreRefused("baseline digest does not match the approved digest")
    try:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
    except ValueError as e:
        raise RestoreRefused(f"baseline is not JSON: {e}") from e
    problems = baseline_problems(obj)
    if problems:
        raise RestoreRefused("invalid baseline: " + "; ".join(problems))
    return obj["entries"], actual


def _fetch(store: ObjectStore, sha: str, size: int, dest: str) -> bool:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    store.get(object_key(sha), dest)
    return os.path.getsize(dest) == size and sha256_file(dest) == sha


def restore(store: ObjectStore, generation_id: str, target_dir: str, *, expected_manifest_digest: Optional[str],
            expected_source_sha: Optional[str], baseline_path: Optional[str] = None,
            include_models: bool = False, expected_baseline_sha256: Optional[str] = None) -> DrillReport:
    with tempfile.TemporaryDirectory(prefix="offsite-restore-") as scratch:
        manifest = _load_manifest(store, generation_id, scratch)
    _prechecks(manifest, generation_id, target_dir, expected_manifest_digest, expected_source_sha, include_models)
    baseline, baseline_sha = _load_baseline(baseline_path, expected_baseline_sha256)  # before any write
    mode = "drill" if expected_manifest_digest is not None and expected_source_sha is not None else "inspection"
    os.makedirs(target_dir, exist_ok=True)
    failures: List[str] = []
    tier1: Dict[str, object] = {}

    db_dest = os.path.join(target_dir, DB_NAME)
    bytes_ok = _fetch(store, manifest["db"]["sha256"], manifest["db"]["size"], db_dest)
    for rel, e in sorted(manifest["artifacts"].items()):
        if e["class"] == "M" and not include_models:
            continue
        dest_rel = f"{MODELS_DIR}/{rel}" if e["class"] == "M" else rel
        if not _fetch(store, e["sha256"], e["size"], os.path.join(target_dir, *dest_rel.split("/"))):
            bytes_ok = False
            failures.append(f"object bytes mismatch: {rel}")
    tier1["R1_bytes"] = bytes_ok

    try:
        con = sqlite3.connect("file:" + db_dest.replace("\\", "/") + "?mode=ro", uri=True)
        try:
            tier1["R2_integrity"] = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            tier1["R3_foreign_keys"] = con.execute("PRAGMA foreign_key_check").fetchall() == []
        finally:
            con.close()
        tier1["R4_facts"] = facts_to_dict(db_facts(db_dest)) == manifest["db"]["facts"]
    except sqlite3.DatabaseError as e:
        failures.append(f"database unreadable: {e}")
        tier1.update({"R2_integrity": False, "R3_foreign_keys": False, "R4_facts": False})

    required_ok, diags = True, []
    for rel, e in sorted(manifest["artifacts"].items()):
        if e["class"] not in ("H", "S", "D"):
            continue
        err = validate_member(os.path.join(target_dir, *rel.split("/")), e["class"], rel)
        if err and e["class"] in ("H", "S"):
            required_ok = False
            failures.append(err)
        elif err:
            diags.append({"kind": "invalid_optional", "path": rel, "error": err})
    tier1["R5_validators"] = required_ok
    tier1["R6_source_sha"] = True if expected_source_sha is not None else UNAVAILABLE
    tier1["R6b_manifest_digest"] = True if expected_manifest_digest is not None else UNAVAILABLE
    tier1["R7_source_clean"] = manifest["source"]["dirty"] is False

    results: List[dict] = []
    if tier1.get("R2_integrity") is True:
        results = business_diagnostics(db_dest)
    discrepancies = to_discrepancies(results)
    label = compute_label(mode, True, tier1, discrepancies, baseline)
    return DrillReport(generation_id, mode, tier1, [d.to_dict() for d in discrepancies], baseline_sha, label,
                       failures, diags)
