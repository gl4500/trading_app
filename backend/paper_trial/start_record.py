"""Start record: the fingerprint of code, data, params and library versions, written once at init
(``<root>/start_record.json``, after init.json and the warm-up snapshots) and verified at every run.

Fields: format; created_utc; git {head: SHA or "unknown", paper_trial_clean: bool | None} (recorded
only: a later commit elsewhere in the repo does not fail verification, the code hashes do);
code {"<name>.py": sha256} for every backend/paper_trial/*.py, taken over LF-normalised bytes
(CRLF replaced by LF, R35: the hash identifies the code, not the checkout's line endings);
universe {source, sha256, symbols} (the file is copied byte for byte to <root>/universe.txt); init_sha256; data {session: sha256} of
every snapshot stored at init (the warm-up set); params (every constant of params.py, as strings);
design_sha256; p13_source_sha; python (platform.python_version()); libraries {name: version | None}
via importlib.metadata; t0; T; labels; exceptions (documented MR-proxy differences from live);
research_assumptions.

verify_start_record re-derives everything except created_utc and git and returns a list of
problems (empty = verified). Stdlib and paper_trial.* only; no library is imported to read its version.
"""
from __future__ import annotations

import hashlib
import importlib.metadata as md
import platform
import re
import shutil
import subprocess  # nosec B404 - fixed argv (git rev-parse / status), no shell, timeout
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path

from paper_trial import calendar as cal
from paper_trial import params
from paper_trial.paths import check_root, safe_path
from paper_trial.store import read, write_atomic

FORMAT = 1
REL = "start_record.json"
UNIVERSE_REL = "universe.txt"
PKG_DIR = Path(__file__).resolve().parent
DESIGN_SHA256 = "3df36d8c498a0e97abc1699cce649a6e0f55eb807f194c8ea8fbaa188c82ab68"
P13_SOURCE_SHA = "562c0c3331439f4c9c6617f1c1bd3d4b9dd15cd5"
LIBRARIES = ("pandas", "numpy", "yfinance", "curl_cffi", "requests", "tzdata")
LABELS = {"A_mr_proxy": "MR daily proxy", "B_mr_proxy_p13": "MR daily proxy + P13 exit", "C_spy": "SPY buy and hold"}
EXCEPTIONS = (
    "Arm A is a proxy of the live MR stack, not the current MR agent; documented differences from live:",
    "no Bayes exit",
    "no quarter-Kelly cap",
    "no RiskManager limits",
    "stops checked on daily bars, not every minute",
    "whole-share sizing from the close",
    "costs modeled (live has none)",
)
RESEARCH_ASSUMPTIONS = (
    "(1) The MR arms are a daily-bar proxy (operator-approved 2026-12-29).",
    "(2) Dividend cash becomes spendable a fixed 30 sessions after the ex-date: a research "
    "cash-availability assumption, not a verified pay-date bound (the source has no pay date).",
)
_SYMBOL = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def parse_universe(path: Path) -> list[str]:
    """One symbol per line; blank lines and '#' comments skipped; sorted, unique; SPY refused."""
    syms = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.split("#", 1)[0].strip()
        if not s:
            continue
        if not _SYMBOL.match(s):
            raise ValueError(f"invalid symbol in universe file: {s!r}")
        syms.append(s)
    out = sorted(set(syms))
    if not out or "SPY" in out:
        raise ValueError("universe must be non-empty and exclude SPY")
    return out


def sha256_code(path: Path) -> str:
    """sha256 of a source file with CRLF replaced by LF (R35)."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def code_hashes(pkg_dir: Path = PKG_DIR) -> dict[str, str]:
    return {p.name: sha256_code(p) for p in sorted(pkg_dir.glob("*.py"))}


def params_fingerprint() -> dict:
    out: dict = {}
    for name in dir(params):
        v = getattr(params, name)
        if not name.isupper() or isinstance(v, type):  # skip the Decimal alias D
            continue
        if name == "CASES":
            out[name] = {k: {f: str(x) for f, x in asdict(c).items()} for k, c in v.items()}
        elif isinstance(v, tuple):
            out[name] = list(v)
        else:
            out[name] = str(v)
    return out


def library_versions() -> dict:
    out = {}
    for name in LIBRARIES:
        try:
            out[name] = md.version(name)
        except md.PackageNotFoundError:
            out[name] = None
    return out


def _git(*args: str) -> str | None:
    exe = shutil.which("git")
    if exe is None:
        return None
    try:
        r = subprocess.run([exe, "-C", str(PKG_DIR), *args], capture_output=True, text=True,  # nosec B603
                           timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def git_state() -> dict:
    head = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--", ".")
    return {"head": head.strip() if head else "unknown",
            "paper_trial_clean": None if status is None else status.strip() == ""}


def _stored_data(root: Path) -> dict[str, str]:
    folder = safe_path(root, "data")
    if not folder.is_dir():
        return {}
    return {p.stem: sha256_file(p) for p in sorted(folder.iterdir())
            if re.match(r"^\d{4}-\d{2}-\d{2}\.json$", p.name)}


def _expected(root: Path, t0: date) -> dict:
    """Every field verify_start_record re-derives from the root and the running environment."""
    copy = safe_path(root, UNIVERSE_REL)
    return {
        "format": FORMAT, "code": code_hashes(), "init_sha256": sha256_file(safe_path(root, "init.json")),
        "params": params_fingerprint(), "design_sha256": DESIGN_SHA256, "p13_source_sha": P13_SOURCE_SHA,
        "python": platform.python_version(), "libraries": library_versions(),
        "t0": t0.isoformat(), "T": cal.trial_end(t0).isoformat(), "labels": dict(LABELS),
        "exceptions": list(EXCEPTIONS), "research_assumptions": list(RESEARCH_ASSUMPTIONS),
        "universe_copy_sha256": sha256_file(copy),
    }


def write_start_record(root: Path, universe_file: Path, t0: date) -> dict:
    """Copy the universe file into the root and write start_record.json (refuses to overwrite).
    T is taken from init.json (normally calendar.trial_end(t0))."""
    root = check_root(root)
    path = safe_path(root, REL)
    if path.exists():
        raise FileExistsError(f"start record already written: {path}")
    universe_file = Path(universe_file).resolve()
    symbols = parse_universe(universe_file)
    copy = safe_path(root, UNIVERSE_REL)
    if not copy.exists():
        copy.write_bytes(universe_file.read_bytes())
    init = read(safe_path(root, "init.json"))
    if init["universe"] != symbols or init["t0"] != t0.isoformat():
        raise ValueError("init.json does not match the universe file or t0")
    rec = _expected(root, t0)
    rec.update({"T": init["T"], "created_utc": datetime.now(timezone.utc).isoformat(), "git": git_state(),
                "universe": {"source": str(universe_file), "sha256": sha256_file(universe_file),
                             "symbols": symbols},
                "data": _stored_data(root)})
    write_atomic(path, rec)
    return rec


def verify_start_record(root: Path) -> list[str]:
    """Problems (empty = verified): code, universe (root copy, and the source file if still present),
    init.json, warm-up snapshots, params, constants, Python and library versions, t0/T, labels."""
    root = Path(root)
    path = safe_path(root, REL)
    if not path.exists():
        return ["start record missing"]
    try:
        rec = read(path)
        t0 = date.fromisoformat(rec["t0"])
        want = _expected(root, t0)
    except (OSError, ValueError, KeyError) as exc:
        return [f"start record unverifiable: {exc!r}"]
    problems = []
    want["T"] = rec.get("T")  # T may be shortened in tests; it is checked against init.json below
    for key, value in want.items():
        if key == "code":
            continue
        if key == "universe_copy_sha256":
            if value != rec.get("universe", {}).get("sha256"):
                problems.append("universe copy in the root differs from the recorded universe sha256")
            continue
        if rec.get(key) != value:
            problems.append(f"{key} changed: recorded {rec.get(key)!r}, now {value!r}")
    recorded = rec.get("code", {})
    for name in sorted(set(recorded) | set(want["code"])):
        if recorded.get(name) != want["code"].get(name):
            problems.append(f"code changed: paper_trial/{name}")
    src = Path(rec.get("universe", {}).get("source", ""))
    if src.is_file() and sha256_file(src) != rec["universe"]["sha256"]:
        problems.append(f"universe source file changed: {src}")
    init = read(safe_path(root, "init.json"))
    if (init["t0"], init["T"]) != (rec["t0"], rec["T"]):
        problems.append("t0/T differ between init.json and the start record")
    stored = _stored_data(root)
    for d, sha in sorted(rec.get("data", {}).items()):
        if stored.get(d) != sha:
            problems.append(f"snapshot {d} changed since init")
    return problems
