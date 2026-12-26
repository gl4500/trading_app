"""Classified, coherent capture of recovery artifacts (SA-2, SA-3, SA-4, SA-5).

Every file under ``backend/data/`` and every ``backend/*.json`` gets a class
(section R of the Stage A plan). Unknown files refuse publication. The live
database and its WAL/SHM/journal are never copied here; class A is only the
online-backup destination produced by ``db_snapshot``.

Capture succeeds only when the pre-copy source hashes (A), the staged-copy
hashes (B) and the post-copy source hashes (C) are equal and the membership
is unchanged. Validators run on the staged copies. Models (class M) are
inspected without deserializing anything.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shutil
import subprocess  # nosec B404 - fixed git argv, no shell
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

MAX_CAPTURE_ATTEMPTS = 3
MAX_PARQUET_BYTES = 64 * 1024 * 1024
SUSPECT_PAIR_SECONDS = 60

LIVE_DB_FILES = ("trading.db", "trading.db-wal", "trading.db-shm", "trading.db-journal")

# First match wins. Paths are relative to backend/, forward slashes.
CLASS_RULES: Tuple[Tuple[str, str], ...] = (
    ("data/history/*.parquet", "H"),
    ("data/trade_history/*.parquet", "D"),
    ("data/models/*", "M"),
    ("learning.json", "S"),
    ("risk_assessment.json", "S"),
    ("data/agent_picks.json", "X"),
    ("data/scan_cache.json", "X"),
    ("data/sectors.json", "X"),
    ("offsite_backup_status.json", "X"),  # this tool's own status file (X-28); exact name only
    ("offsite_backup_status.local-" + "[0-9a-f]" * 16 + ".json", "X"),  # a local store's record (X-37): 16 hex only
    ("data/__pycache__/*", "X"),
    ("data/*/__pycache__/*", "X"),
)

_SYMBOL_REQUIRED = {"symbol": ("string", "large_string"), "snapshot_ts": ("double",), "price": ("double",)}
_SYMBOL_OPTIONAL = {
    "analyst_score", "earnings_score", "alpaca_score", "yahoo_score", "congress_score", "composite_score",
    "return_1d", "return_5d", "return_10d", "agent_consensus", "agent_agreement", "top_agent_correct",
    "iv_rv_score", "rv_20d", "rv_60d", "volume",
}
_MACRO_REQUIRED = {"date_ts": ("double",), "regime": ("string", "large_string")}
_TRADES_REQUIRED = {"id": ("int64",), "agent_id": ("int64",), "symbol": ("string", "large_string"),
                    "action": ("string", "large_string"), "shares": ("double",), "price": ("double",)}

# H/D schema registry: glob -> (required {column: allowed types}, optional columns or None for "any double/null")
SCHEMAS: Dict[str, Tuple[Dict[str, Tuple[str, ...]], Optional[set]]] = {
    "data/history/__MACRO__.parquet": (_MACRO_REQUIRED, None),
    "data/history/*.parquet": (_SYMBOL_REQUIRED, _SYMBOL_OPTIONAL),
    "data/trade_history/*.parquet": (_TRADES_REQUIRED, {"agent_name", "timestamp", "reasoning", "pnl"}),
}

# State schemas derived from the app's own readers/writers (X-31):
# - learning_manager writes data["profitable_trades"].append(...) / data["loss_trades"].append(...)
#   with no default, so those keys are required; catalyst_outcomes is setdefault -> optional.
# - risk_assessor creates trade_log and regime_log independently via setdefault and reads with
#   .get(..., default), so both are optional ({} is valid).
# Each entry: key -> (required, expected JSON type, element type for dict values or None).
STATE_SCHEMAS: Dict[str, Dict[str, Tuple[bool, type, Optional[type]]]] = {
    "learning.json": {"profitable_trades": (True, list, None), "loss_trades": (True, list, None),
                      "catalyst_outcomes": (False, list, None)},
    "risk_assessment.json": {"trade_log": (False, dict, list), "regime_log": (False, list, None)},
}


@dataclass(frozen=True)
class FileEntry:
    sha256: str
    size: int
    cls: str


@dataclass
class Capture:
    files: Dict[str, FileEntry]
    diagnostics: List[dict] = field(default_factory=list)
    staged_dir: str = ""


class CaptureRefused(Exception):
    def __init__(self, reasons: Sequence[str]) -> None:
        super().__init__("; ".join(reasons))
        self.reasons = list(reasons)


def classify(rel_path: str) -> str:
    """Return the section-R class of a path relative to backend/ (T is decided by git, not here)."""
    for pattern, cls in CLASS_RULES:  # fnmatch "*" also matches "/", so "data/models/*" covers subfolders
        if fnmatch.fnmatchcase(rel_path, pattern):
            return cls
    return "U"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _schema_for(rel_path: str):
    for pattern, schema in SCHEMAS.items():
        if fnmatch.fnmatchcase(rel_path, pattern):
            return schema
    return None


def _validate_parquet(abs_path: str, rel_path: str) -> Optional[str]:
    schema = _schema_for(rel_path)
    if schema is None:
        return f"{rel_path}: no registered parquet schema"
    if os.path.getsize(abs_path) > MAX_PARQUET_BYTES:
        return f"{rel_path}: larger than {MAX_PARQUET_BYTES} bytes"
    try:
        import pyarrow.parquet as pq

        table = pq.read_table(abs_path)  # full read of every row group and column
    except Exception as e:  # noqa: BLE001 - any read failure means unreadable data
        return f"{rel_path}: unreadable parquet ({type(e).__name__})"
    required, optional = schema
    types = {f.name: str(f.type) for f in table.schema if not f.name.startswith("__")}
    for col, allowed in required.items():
        if types.get(col) not in allowed:
            return f"{rel_path}: column {col} missing or type {types.get(col)}"
    for col, typ in types.items():
        if col in required:
            continue
        if optional is not None and col not in optional:
            return f"{rel_path}: unregistered column {col}"
        if optional is None and typ not in ("double", "null"):
            return f"{rel_path}: column {col} has unregistered type {typ}"
    return None


def _validate_state(abs_path: str, rel_path: str) -> Optional[str]:
    try:
        with open(abs_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return f"{rel_path}: invalid JSON ({type(e).__name__})"
    if not isinstance(data, dict):
        return f"{rel_path}: top level is {type(data).__name__}, expected object"
    schema = STATE_SCHEMAS.get(rel_path, {})
    missing = [k for k, (required, _t, _e) in schema.items() if required and k not in data]
    if missing:
        return f"{rel_path}: missing required keys {missing}"
    for key, (_required, typ, elem) in schema.items():
        if key not in data:
            continue
        if not isinstance(data[key], typ):
            return f"{rel_path}: {key} is {type(data[key]).__name__}, expected {typ.__name__}"
        if elem is not None and not all(isinstance(v, elem) for v in data[key].values()):
            return f"{rel_path}: {key} values must be {elem.__name__}"
    return None


def validate_member(abs_path: str, cls: str, rel_path: str = "") -> Optional[str]:
    """Validate one staged file for its class. Returns an error string or None. Never deserializes models."""
    rel = rel_path or os.path.basename(abs_path)
    if cls in ("H", "D"):
        return _validate_parquet(abs_path, rel)
    if cls == "S":
        return _validate_state(abs_path, rel)
    if cls == "M":
        if rel.endswith(".json"):
            try:
                with open(abs_path, "r", encoding="utf-8") as f:
                    json.loads(f.read())
            except (OSError, ValueError) as e:
                return f"{rel}: model json unreadable ({type(e).__name__})"
        return None  # binaries (.pt etc.) are hashed only, never loaded
    return None


def _tracked_clean(backend_dir: str) -> set:
    """Paths (relative to backend/) tracked by git and unmodified: class T, covered by source SHA."""
    repo = os.path.dirname(os.path.abspath(backend_dir))
    try:
        listed = subprocess.run(  # nosec B603 B607 - fixed argv
            ["git", "-C", repo, "ls-files", "-z", "--", "backend"], capture_output=True, check=True
        ).stdout.decode("utf-8").split("\0")
        dirty = subprocess.run(  # nosec B603 B607 - fixed argv
            ["git", "-C", repo, "status", "--porcelain", "-z", "--untracked-files=no", "--", "backend"],
            capture_output=True, check=True,
        ).stdout.decode("utf-8").split("\0")
    except (OSError, subprocess.CalledProcessError):
        return set()
    modified = {entry[3:] for entry in dirty if len(entry) > 3}
    return {p[len("backend/"):] for p in listed if p.startswith("backend/") and p not in modified}


def enumerate_members(backend_dir: str, tracked_clean: Optional[set] = None) -> Tuple[Dict[str, str], List[str]]:
    """Return ({rel_path: class} for captured files, [unknown paths]). Live DB, T and X are not captured."""
    tracked = _tracked_clean(backend_dir) if tracked_clean is None else tracked_clean
    candidates: List[str] = []
    for name in sorted(os.listdir(backend_dir)):
        if name.endswith(".json") and os.path.isfile(os.path.join(backend_dir, name)):
            candidates.append(name)
    data_dir = os.path.join(backend_dir, "data")
    for dirpath, _dirs, files in os.walk(data_dir):
        for name in files:
            candidates.append(os.path.relpath(os.path.join(dirpath, name), backend_dir).replace(os.sep, "/"))
    members: Dict[str, str] = {}
    unknown: List[str] = []
    for rel in sorted(candidates):
        if rel in LIVE_DB_FILES:
            continue
        cls = classify(rel)
        if cls == "X":
            continue
        if cls == "U":
            if rel in tracked:  # T: tracked, unmodified source only; known data classes are always captured (X-30)
                continue
            unknown.append(rel)
        else:
            members[rel] = cls
    return members, unknown


_VANISHED = ("vanished", -1)  # a source file removed mid-capture; never equal to a real (sha, size)


def _hash_sources(backend_dir: str, rels: Sequence[str]) -> Dict[str, Tuple[str, int]]:
    out = {}
    for rel in rels:
        p = os.path.join(backend_dir, *rel.split("/"))
        try:
            out[rel] = (sha256_file(p), os.path.getsize(p))
        except FileNotFoundError:
            out[rel] = _VANISHED
    return out


def _model_diagnostics(backend_dir: str, members: Dict[str, str]) -> List[dict]:
    diags = []
    for rel, cls in members.items():
        if cls != "M" or not rel.endswith(".meta.json"):
            continue
        model_rel = rel[: -len(".meta.json")]
        if model_rel not in members:
            continue
        meta_m = os.path.getmtime(os.path.join(backend_dir, *rel.split("/")))
        model_m = os.path.getmtime(os.path.join(backend_dir, *model_rel.split("/")))
        if meta_m < model_m - SUSPECT_PAIR_SECONDS:
            diags.append({"kind": "suspect_pair", "model": model_rel, "sidecar": rel,
                          "note": "limited timestamp diagnostic; models are never installed"})
    return diags


def capture(
    backend_dir: str,
    staging_root: str,
    run_id: str,
    *,
    tracked_clean: Optional[set] = None,
    _after_copy: Optional[Callable[[str, int], None]] = None,
    check: Optional[Callable[[], None]] = None,
) -> Capture:
    """Capture a coherent classified artifact set into ``staging_root/run_id/attempt-N``."""
    members, unknown = enumerate_members(backend_dir, tracked_clean)
    if unknown:
        raise CaptureRefused([f"unclassified file: {u}" for u in unknown])
    run_dir = os.path.join(staging_root, run_id)
    changed: List[str] = []
    for attempt in range(1, MAX_CAPTURE_ATTEMPTS + 1):
        attempt_dir = os.path.join(run_dir, f"attempt-{attempt}")
        if os.path.exists(attempt_dir):
            raise CaptureRefused([f"staging dir already exists: {attempt_dir}"])
        os.makedirs(attempt_dir)
        rels = sorted(members)
        a = _hash_sources(backend_dir, rels)
        b: Dict[str, Tuple[str, int]] = {}
        for rel in rels:
            if check is not None:  # X-33: deadline checked per file
                check()
            dest = os.path.join(attempt_dir, *rel.split("/"))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            try:
                shutil.copyfile(os.path.join(backend_dir, *rel.split("/")), dest)
                b[rel] = (sha256_file(dest), os.path.getsize(dest))
            except FileNotFoundError:  # removed mid-capture: a change, so retry rather than crash
                b[rel] = _VANISHED
            if _after_copy is not None:
                _after_copy(rel, attempt)
        members_after, unknown_after = enumerate_members(backend_dir, tracked_clean)
        if unknown_after:
            raise CaptureRefused([f"unclassified file: {u}" for u in unknown_after])
        same_membership = set(members_after) == set(members)
        c = _hash_sources(backend_dir, [r for r in rels if r in members_after])  # files still present
        if a == b and b == c and same_membership and _VANISHED not in b.values():
            files = {rel: FileEntry(sha256=a[rel][0], size=a[rel][1], cls=members[rel]) for rel in rels}
            errors, diags = [], []
            for rel in rels:
                err = validate_member(os.path.join(attempt_dir, *rel.split("/")), members[rel], rel)
                if err is None:
                    continue
                if members[rel] in ("H", "S"):
                    errors.append(err)
                else:
                    diags.append({"kind": "invalid_optional", "path": rel, "class": members[rel], "error": err})
            if errors:
                raise CaptureRefused(errors)
            diags.extend(_model_diagnostics(backend_dir, members))
            return Capture(files=files, diagnostics=diags, staged_dir=attempt_dir)
        changed = sorted(
            {r for r in rels if r in c and (a.get(r) != b.get(r) or b.get(r) != c.get(r))}
            | (set(members_after) ^ set(members))
        )
        members = members_after
    raise CaptureRefused([f"files changed during capture after {MAX_CAPTURE_ATTEMPTS} attempts: {changed}"])
