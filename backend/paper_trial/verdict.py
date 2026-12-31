"""Trial integrity check and the verdict per case (design v3 section 5, sha256 3df36d8c...).

Per case (base_base, base_adverse, stress_base, stress_adverse), comparing that case's three books:
  1. FINAL(B) >= FINAL(A) + 2,000;  2. FINAL(B) > FINAL(C);  3. B's book never stopped;
  4. coverage of B's book: >= 100 episodes (still open at T included), >= 30 distinct symbols,
     >= 200 marked sessions.
FINAL = cash after T's close stage and tax + receivables + 10,000 (the engine's "final" block).
Precedence (per case, and overall = worst case): INVALID (integrity problem, any incident listing one
of the case's books, or a book not reconciled) > RISK_FAIL (B stopped; stands even with short
coverage) > ECON_FAIL (item 1 or 2) > INCONCLUSIVE (coverage short) > PASS. A and C stopping is
reported, not failing. Before T is processed the status is RUNNING with current figures, never a
verdict. Every incident counts as unresolved (no resolution record exists); data_gap notes are
reported and never invalidate.
CLI incident files (incidents/*.json, ruling R38): kinds integrity_refusal and run_failed make EVERY
case INVALID for good, even after the cause is restored, and the report names those files;
data_unavailable and feed_error (exit-4 retries) are listed only; any other kind (including "unknown"
and "unreadable") invalidates (fail-closed). There is no operator disposition.

Counting, from the session payloads of B's book:
  held(d)   = symbols in the book's positions at d's close; at T the close stage has already sold
              them, so held(T) also includes the symbols of T's "final" sales.
  episodes  = sum over sessions of |held(d) - held(previous session)| (entry from flat; an entry
              and a full exit of one symbol never fall in the same session: entries skip held
              symbols, and a position cannot be stopped in its entry session).
  symbols   = distinct symbols over those episode starts.
  marked    = sessions where held(d) minus the symbols with a stale_mark incident for the book at d,
              minus frozen symbols, is non-empty.
"""
from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal
from pathlib import Path

from paper_trial import calendar as cal
from paper_trial import engine, feed
from paper_trial.params import ARMS, CASES, WITHDRAWAL
from paper_trial.paths import safe_path
from paper_trial.start_record import EXCEPTIONS, LABELS, RESEARCH_ASSUMPTIONS, sha256_file, verify_start_record
from paper_trial.store import Lock, SessionStore, StoreIntegrityError, canonical_bytes, read

ORDER = ("PASS", "INCONCLUSIVE", "ECON_FAIL", "RISK_FAIL", "INVALID")  # worst last
ECON_MARGIN = Decimal(2000)
MIN_EPISODES, MIN_SYMBOLS, MIN_MARKED = 100, 30, 200
SHORT = dict(zip(("A", "B", "C"), ARMS))
# Every kind __main__._incident writes, mapped explicitly (ruling R38); a kind not listed invalidates.
INCIDENT_INVALIDATES: dict[str, bool] = {
    "integrity_refusal": True,   # any integrity mismatch: chain, snapshot, replay, start record, code, ...
    "run_failed": True,          # processing failed after integrity passed
    "data_unavailable": False,   # exit 4: a due session has no published bars yet; retry
    "feed_error": False,         # exit 4: the vendor feed raised (run or init); retry
}


def invalidating_files(files: list[dict]) -> list[str]:
    """Names of incident files whose kind invalidates every case (unknown kinds fail closed)."""
    return [f["file"] for f in files if INCIDENT_INVALIDATES.get(f["kind"], True)]


# ---------------------------------------------------------------- integrity

def processed_sessions(root: Path) -> list[date]:
    if not safe_path(root, "sessions").is_dir():
        return []
    return SessionStore(root).processed()


def check_integrity(root: Path, done: list[date] | None = None) -> list[str]:
    """Problems (empty = intact), in order: init.json readable; start record verifies; session names
    valid and a gap-free prefix from t0; hash chain; every consumed-snapshot sha256 recorded in a
    session file matches the stored snapshot; a full replay from init.json and the stored snapshots
    reproduces every session file byte for byte (catches an edited final file). Read-only.
    `done`: the caller's session list (verdict lists sessions once); None = list them here.
    Any exception while checking (malformed data of any type: InvalidOperation, AttributeError on a
    non-dict payload, ...) is recorded as a problem, never raised and never a pass."""
    problems: list[str] = []
    try:
        _check(Path(root), done, problems)
    except Exception as exc:  # fail closed: an uncheckable trial is an integrity problem
        problems.append(f"integrity check failed: {exc!r}")
    return problems


def _check(root: Path, done: list[date] | None, problems: list[str]) -> None:
    try:
        init = engine.load_init(root)
    except (OSError, ValueError) as exc:
        problems.append(f"init.json unreadable: {exc!r}")
        return
    problems += verify_start_record(root)
    if done is None:
        try:
            done = processed_sessions(root)
        except StoreIntegrityError as exc:
            problems.append(f"sessions: {exc}")
            return
    t0, T = date.fromisoformat(init["t0"]), date.fromisoformat(init["T"])
    if done != cal.sessions_between(t0, T)[:len(done)]:
        problems.append("stored sessions are not a gap-free prefix of the trial")
        return
    if not done:
        return
    store = SessionStore(root)
    problems += store.verify_chain()
    files = {d: safe_path(root, f"sessions/{d.isoformat()}.json") for d in done}
    for d in done:
        try:
            recorded = read(files[d]).get("snapshots", {})
        except (OSError, ValueError):
            continue  # reported by verify_chain
        for s, sha in sorted(recorded.items()):
            snap = safe_path(root, f"data/{s}.json")
            if not snap.is_file() or sha256_file(snap) != sha:
                problems.append(f"snapshot {s} hash mismatch (recorded by session {d.isoformat()})")
    problems += _replay(root, init, done, files)


def _replay(root: Path, init: dict, done: list[date], files: dict) -> list[str]:
    try:
        snaps = {x: feed.load_snapshot(root, x) for x in feed.stored_sessions(root)}
    except (OSError, ValueError) as exc:
        return [f"replay: snapshots unreadable: {exc!r}"]
    state, prev = init, None
    for d in done:
        actual = files[d].read_bytes()
        try:
            payload = engine.process_session(state, d, snaps)
            expected = canonical_bytes({**payload, "prev_sha256": prev})
        except Exception as exc:  # any failure to recompute is an integrity problem, never a pass
            return [f"{d.isoformat()}: replay failed: {exc!r}"]
        if expected != actual:
            return [f"{d.isoformat()}: replay does not reproduce the stored session file"]
        state, prev = read(files[d]), hashlib.sha256(actual).hexdigest()
    return []


# ---------------------------------------------------------------- verdict

def _held(entry: dict, session: str, is_t: bool) -> set[str]:
    held = {p["symbol"] for p in entry["state"]["positions"]}
    if is_t:
        held |= {t["symbol"] for t in entry["state"].get("trades", [])
                 if t["session"] == session and t["kind"] == "final"}
    return held


def _coverage(init: dict, payloads: list[dict], key: str, T: str) -> tuple[int, int, int]:
    prev = {p["symbol"] for p in init["books"][key]["state"]["positions"]}
    episodes, symbols, marked = 0, set(), 0
    for p in payloads:
        entry = p["books"][key]
        held = _held(entry, p["session"], p["session"] == T)
        new = held - prev
        episodes += len(new)
        symbols |= new
        stale = {i["symbol"] for i in p.get("incidents", []) if i["kind"] == "stale_mark" and key in i["books"]}
        if held - stale - set(entry.get("frozen", {})):
            marked += 1
        prev = held
    return episodes, len(symbols), marked


def _case(case: str, init: dict, payloads: list[dict], problems: list[str], final: bool,
          invalidating: list[str]) -> dict:
    keys = {s: f"{arm}:{case}" for s, arm in SHORT.items()}
    T = init["T"]
    vals = {s: [p["books"][k]["valuation"] for p in payloads] for s, k in keys.items()}
    incidents = [i for p in payloads for i in p.get("incidents", []) if set(i["books"]) & set(keys.values())]
    kinds: dict[str, int] = {}
    for i in incidents:
        kinds[i["kind"]] = kinds.get(i["kind"], 0) + 1
    episodes, symbols, marked = _coverage(init, payloads, keys["B"], T)
    out = {
        "dd_b_max": {s: max((v["dd_b"] for v in vals[s]), default=None) for s in keys},
        "dd_a_max": {s: max((v["dd_a"] for v in vals[s]), default=None) for s in keys},
        "stopped": {s: any(v["stopped"] for v in vals[s]) for s in keys},
        "episodes": episodes, "symbols": symbols, "marked_sessions": marked,
        "incidents": len(incidents), "incident_kinds": kinds,
        "invalidating_incident_files": list(invalidating),
    }
    for s in keys:
        out[f"current_{s}"] = vals[s][-1]["B"] + WITHDRAWAL if vals[s] else None
        out[f"final_{s}"] = None
    out["reconciled"] = None
    if not final:
        out["verdict"] = "RUNNING"
        return out
    fin = {s: payloads[-1]["books"][k]["final"] for s, k in keys.items()}
    for s in keys:
        out[f"final_{s}"] = fin[s]["final"]
    out["reconciled"] = all(f["reconciled"] for f in fin.values())
    econ_a = fin["B"]["final"] >= fin["A"]["final"] + ECON_MARGIN
    econ_c = fin["B"]["final"] > fin["C"]["final"]
    covered = episodes >= MIN_EPISODES and symbols >= MIN_SYMBOLS and marked >= MIN_MARKED
    out["checks"] = {"B_ge_A_plus_2000": econ_a, "B_gt_C": econ_c, "B_not_stopped": not out["stopped"]["B"],
                     "coverage": covered}
    if problems or incidents or invalidating or not out["reconciled"]:
        out["verdict"] = "INVALID"
    elif out["stopped"]["B"]:
        out["verdict"] = "RISK_FAIL"
    elif not (econ_a and econ_c):
        out["verdict"] = "ECON_FAIL"
    elif not covered:
        out["verdict"] = "INCONCLUSIVE"
    else:
        out["verdict"] = "PASS"
    return out


def incident_files(root: Path) -> list[dict]:
    """[{"file", "kind"}] for every incidents/*.json (kind "unreadable" if it cannot be parsed)."""
    folder = safe_path(Path(root), "incidents")
    out = []
    for p in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            body = read(p)
            kind = body.get("kind", "unknown") if isinstance(body, dict) else "unreadable"
        except Exception:  # an unparsable incident file is still listed
            kind = "unreadable"
        out.append({"file": p.name, "kind": kind})
    return out


def _incident_summary(files: list[dict]) -> dict:
    kinds: dict[str, int] = {}
    for f in files:
        kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
    bad = invalidating_files(files)
    note = None
    if bad:
        note = (f"{len(bad)} incident file(s) record an integrity refusal, a run failure or an unrecognized "
                f"event ({', '.join(bad)}): every case is INVALID for good, even if the cause was reverted "
                "(ruling R38).")
    elif files:
        note = (f"{len(files)} incident file(s) record only unavailable data or feed errors (exit-4 retries); "
                "they do not change the verdict.")
    return {"count": len(files), "kinds": kinds, "files": [f["file"] for f in files], "invalidating": bad,
            "note": note}


def compute(init: dict, payloads: list[dict], problems: list[str],
            incidents_on_disk: list[dict] | None = None) -> dict:
    """Pure: init payload + session payloads (in order) + integrity problems (+ the incidents/*.json
    listing: integrity_refusal, run_failed and unknown kinds invalidate every case) -> report dict."""
    final = bool(payloads) and payloads[-1]["session"] == init["T"]
    bad = invalidating_files(incidents_on_disk or [])
    cases = {c: _case(c, init, payloads, problems, final, bad) for c in CASES}
    overall = max((cases[c]["verdict"] for c in CASES), key=ORDER.index) if final else "RUNNING"
    return {"status": "FINAL" if final else "RUNNING", "t0": init["t0"], "T": init["T"],
            "sessions_processed": len(payloads),
            "last_session": payloads[-1]["session"] if payloads else None,
            "integrity_problems": list(problems), "cases": cases, "overall": overall,
            "notes": sum(len(p.get("notes", [])) for p in payloads),
            "incident_files": _incident_summary(incidents_on_disk or []),
            "labels": dict(LABELS), "exceptions": list(EXCEPTIONS),
            "research_assumptions": list(RESEARCH_ASSUMPTIONS)}


def verdict(root: Path) -> dict:
    """Integrity check + compute over the stored trial, holding the run lock (raises LockHeld while a
    run holds it) and using one session list for both the check and the payloads. Writes nothing but
    the transient lock file."""
    root = Path(root)
    with Lock(root):
        init = engine.load_init(root)
        listed = incident_files(root)
        try:
            done = processed_sessions(root)
            payloads = [SessionStore(root).load(d) for d in done]
        except Exception as exc:  # malformed session data: reported, never a crash
            problems = check_integrity(root) + [f"sessions unreadable: {exc!r}"]
            return compute(init, [], problems, listed)
        problems = check_integrity(root, done)
        try:
            return compute(init, payloads, problems, listed)
        except Exception as exc:  # payloads that fail integrity may not even be computable
            return compute(init, [], problems + [f"payloads not computable: {exc!r}"], listed)
