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
from paper_trial.start_record import EXCEPTIONS, LABELS, RESEARCH_ASSUMPTIONS, verify_start_record
from paper_trial.store import SessionStore, StoreIntegrityError, canonical_bytes, read

ORDER = ("PASS", "INCONCLUSIVE", "ECON_FAIL", "RISK_FAIL", "INVALID")  # worst last
ECON_MARGIN = Decimal(2000)
MIN_EPISODES, MIN_SYMBOLS, MIN_MARKED = 100, 30, 200
SHORT = dict(zip(("A", "B", "C"), ARMS))


# ---------------------------------------------------------------- integrity

def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def processed_sessions(root: Path) -> list[date]:
    if not safe_path(root, "sessions").is_dir():
        return []
    return SessionStore(root).processed()


def check_integrity(root: Path) -> list[str]:
    """Problems (empty = intact), in order: init.json readable; start record verifies; session names
    valid and a gap-free prefix from t0; hash chain; every consumed-snapshot sha256 recorded in a
    session file matches the stored snapshot; a full replay from init.json and the stored snapshots
    reproduces every session file byte for byte (catches an edited final file). Read-only."""
    root = Path(root)
    try:
        init = engine.load_init(root)
    except (OSError, ValueError) as exc:
        return [f"init.json unreadable: {exc!r}"]
    problems = list(verify_start_record(root))
    try:
        done = processed_sessions(root)
    except StoreIntegrityError as exc:
        return problems + [f"sessions: {exc}"]
    t0, T = date.fromisoformat(init["t0"]), date.fromisoformat(init["T"])
    if done != cal.sessions_between(t0, T)[:len(done)]:
        return problems + ["stored sessions are not a gap-free prefix of the trial"]
    if not done:
        return problems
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
            if not snap.is_file() or _sha(snap) != sha:
                problems.append(f"snapshot {s} hash mismatch (recorded by session {d.isoformat()})")
    problems += _replay(root, init, done, files)
    return problems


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


def _case(case: str, init: dict, payloads: list[dict], problems: list[str], final: bool) -> dict:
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
    if problems or incidents or not out["reconciled"]:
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


def compute(init: dict, payloads: list[dict], problems: list[str]) -> dict:
    """Pure: init payload + session payloads (in order) + integrity problems -> report dict."""
    final = bool(payloads) and payloads[-1]["session"] == init["T"]
    cases = {c: _case(c, init, payloads, problems, final) for c in CASES}
    overall = max((cases[c]["verdict"] for c in CASES), key=ORDER.index) if final else "RUNNING"
    return {"status": "FINAL" if final else "RUNNING", "t0": init["t0"], "T": init["T"],
            "sessions_processed": len(payloads),
            "last_session": payloads[-1]["session"] if payloads else None,
            "integrity_problems": list(problems), "cases": cases, "overall": overall,
            "notes": sum(len(p.get("notes", [])) for p in payloads),
            "labels": dict(LABELS), "exceptions": list(EXCEPTIONS),
            "research_assumptions": list(RESEARCH_ASSUMPTIONS)}


def verdict(root: Path) -> dict:
    """Integrity check + compute over the stored trial (read-only)."""
    root = Path(root)
    problems = check_integrity(root)
    init = engine.load_init(root)
    try:
        done = processed_sessions(root)
        payloads = [SessionStore(root).load(d) for d in done]
    except (StoreIntegrityError, OSError, ValueError) as exc:
        problems, payloads = problems + [f"sessions unreadable: {exc!r}"], []
    return compute(init, payloads, problems)
