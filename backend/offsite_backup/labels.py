"""Section L label table and Tier 2 business diagnostics (SA-11).

``compute_label`` is the single source of drill labels, used by the drill, the
CLI, status and the close criterion. Tier 2 only classifies; it never repairs
anything or rewrites history.
"""
from __future__ import annotations

import math
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Optional, Tuple

STARTING_CASH = 100000.0
CASH_TOL = 0.01
SHARE_TOL = 1e-6
UNAVAILABLE = "unavailable"

FAILED = "failed"
INSPECTION_ONLY = "inspection-only"
STRUCTURAL_RECOVERY = "structural-recovery"
RECOVERY_POINT = "recovery-point"

NON_DISCREPANCY = {"match", "zero-trade-clean"}


@dataclass(frozen=True)
class Discrepancy:
    check: str  # "cash" or "shares"
    agent_id: int
    symbol: Optional[str]
    category: str  # lag-explained | split-candidate | missing-performance | unexplained
    expected: Optional[float]
    observed: Optional[float]

    def to_dict(self) -> dict:
        return asdict(self)


def _close(a: Optional[float], b: Optional[float], tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


def valid_tolerance(t: object) -> bool:
    """A tolerance must be a real, finite, non-negative number (never a bool or string) - X-32."""
    return type(t) in (int, float) and math.isfinite(t) and t >= 0


def baseline_matches(d: Discrepancy, entry: dict) -> bool:
    """Full-identity match; values within the entry's tolerance (default exact to 1e-9)."""
    tol = entry.get("tolerance", 1e-9)
    if not valid_tolerance(tol):
        return False
    return (entry.get("check") == d.check and entry.get("agent_id") == d.agent_id
            and entry.get("symbol") == d.symbol and entry.get("category") == d.category
            and _close(entry.get("expected"), d.expected, tol) and _close(entry.get("observed"), d.observed, tol))


def compute_label(mode: str, trust_ok: bool, tier1: Dict[str, object],
                  discrepancies: List[Discrepancy], baseline: Optional[List[dict]]) -> str:
    """Section L, conjunctive. Tier 1 values are True, False or UNAVAILABLE."""
    if any(v is False for v in tier1.values()) or not trust_ok:
        return FAILED
    if any(v is not True for v in tier1.values()):
        return INSPECTION_ONLY  # anything unavailable (or malformed) never earns more
    if mode != "drill":
        return INSPECTION_ONLY
    unmatched = [d for d in discrepancies if not any(baseline_matches(d, e) for e in (baseline or []))]
    return RECOVERY_POINT if not unmatched else STRUCTURAL_RECOVERY


def _finite(*vals: Optional[float]) -> bool:
    return all(v is None or (isinstance(v, (int, float)) and math.isfinite(v)) for v in vals)


def _replay(trades: Iterable[Tuple], cutoff: Optional[str]) -> Tuple[float, Dict[str, float], bool]:
    cash, shares, finite = STARTING_CASH, defaultdict(float), True
    for symbol, action, qty, price, ts in trades:
        if cutoff is not None and ts > cutoff:
            continue
        if not _finite(qty, price):
            finite = False
            continue
        act = (action or "").upper()
        if act == "BUY":
            cash -= qty * price
            shares[symbol] += qty
        elif act == "SELL":
            cash += qty * price
            shares[symbol] -= qty
    return cash, dict(shares), finite


def _is_split_ratio(a: float, b: float) -> bool:
    if abs(a) < SHARE_TOL or abs(b) < SHARE_TOL:
        return False
    r = max(abs(a), abs(b)) / min(abs(a), abs(b))
    return r >= 2 - 1e-9 and abs(r - round(r)) < 1e-6


def business_diagnostics(db_path: str) -> List[dict]:
    """Classify cash and share consistency per agent. Returns result dicts with a ``category``."""
    con = sqlite3.connect("file:" + db_path.replace("\\", "/") + "?mode=ro", uri=True)
    try:
        agents = [r[0] for r in con.execute("SELECT id FROM agents ORDER BY id")]
        results: List[dict] = []
        for aid in agents:
            trades = con.execute(
                "SELECT symbol, action, shares, price, timestamp FROM trades WHERE agent_id=? ORDER BY id", (aid,)
            ).fetchall()
            perf = con.execute(
                "SELECT cash, timestamp FROM performance WHERE agent_id=? ORDER BY id DESC LIMIT 1", (aid,)
            ).fetchone()
            positions = {s: q for s, q in con.execute("SELECT symbol, shares FROM portfolios WHERE agent_id=?", (aid,))}
            results.extend(_agent_results(aid, trades, perf, positions))
        return results
    finally:
        con.close()


def _agent_results(aid: int, trades: List[Tuple], perf: Optional[Tuple], positions: Dict[str, float]) -> List[dict]:
    out: List[dict] = []
    cash, held, finite = _replay(trades, None)
    perf_cash, perf_ts = (perf if perf else (None, None))
    if not trades:
        clean = perf is None or _close(perf_cash, STARTING_CASH, CASH_TOL)
        out.append({"check": "cash", "agent_id": aid, "symbol": None,
                    "category": "zero-trade-clean" if clean and not positions else "unexplained",
                    "expected": STARTING_CASH, "observed": perf_cash})
        return out
    if perf is None:
        cat = "missing-performance"
    elif not finite or not _finite(perf_cash):
        cat = "unexplained"
    elif _close(cash, perf_cash, CASH_TOL):
        cat = "match"
    elif _close(_replay(trades, perf_ts)[0], perf_cash, CASH_TOL):
        cat = "lag-explained"
    else:
        cat = "unexplained"
    out.append({"check": "cash", "agent_id": aid, "symbol": None, "category": cat,
                "expected": round(cash, 6) if finite else None, "observed": perf_cash})
    lag_held = _replay(trades, perf_ts)[1] if perf_ts else held
    for sym in sorted(set(held) | set(positions)):
        exp, obs = held.get(sym, 0.0), positions.get(sym, 0.0)
        if not _finite(exp, obs):
            cat = "unexplained"
        elif abs(exp - obs) <= SHARE_TOL:
            cat = "match"
        elif _is_split_ratio(exp, obs):
            cat = "split-candidate"
        elif abs(lag_held.get(sym, 0.0) - obs) <= SHARE_TOL:
            cat = "lag-explained"
        else:
            cat = "unexplained"
        if cat != "match":
            out.append({"check": "shares", "agent_id": aid, "symbol": sym, "category": cat,
                        "expected": exp, "observed": obs})
    return out


def to_discrepancies(results: List[dict]) -> List[Discrepancy]:
    return [Discrepancy(r["check"], r["agent_id"], r["symbol"], r["category"], r["expected"], r["observed"])
            for r in results if r["category"] not in NON_DISCREPANCY]


_ENTRY_FIELDS = ("check", "agent_id", "symbol", "category", "expected", "observed")


def baseline_problems(obj: object) -> List[str]:
    """Schema check for an operator-approved baseline file. Empty list means valid."""
    if not isinstance(obj, dict):
        return ["baseline is not an object"]
    errs: List[str] = []
    v = obj.get("version")
    if type(v) is not int or v < 1:
        errs.append("version must be an integer >= 1")
    entries = obj.get("entries")
    if not isinstance(entries, list):
        return errs + ["entries must be a list"]
    for i, e in enumerate(entries):
        if not isinstance(e, dict) or any(k not in e for k in _ENTRY_FIELDS):
            errs.append(f"entry {i}: missing fields")
            continue
        if not isinstance(e["check"], str) or not isinstance(e["category"], str) \
                or type(e["agent_id"]) is not int or not (e["symbol"] is None or isinstance(e["symbol"], str)):
            errs.append(f"entry {i}: bad identity field types")
        for k in ("expected", "observed"):
            if not (e[k] is None or (type(e[k]) in (int, float) and math.isfinite(e[k]))):
                errs.append(f"entry {i}: {k} must be a finite number or null")
        if "tolerance" in e and not valid_tolerance(e["tolerance"]):
            errs.append(f"entry {i}: tolerance must be a finite number >= 0")
    return errs
