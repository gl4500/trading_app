# Test-only oracle: VERBATIM copy of research/s1/e1_sim.py lines 1-122 (module docstring through
# _result) at commit 562c0c3331439f4c9c6617f1c1bd3d4b9dd15cd5 (branch research/s1-shadow-trial, head
# 27e3dcad). verbatim, test-only: do not edit the code below; regenerate with
#   git show 562c0c3331439f4c9c6617f1c1bd3d4b9dd15cd5:research/s1/e1_sim.py | head -122
"""E1 simulation core: one candidate exit policy applied to one fixed recorded entry lot on daily bars
(EXPERIMENTS_PREREG.md, E1-TIMING / E1-FILLS / E1-UNITS / E1-COSTS / E1-POLICIES).

Per eligible session (NY date strictly after the entry's NY date):
  active stop = max(hard level, trailing level)   (trailing level = highest completed post-entry close x (1 - trail))
  1. open <= stop -> exit at open;  open >= target -> exit at open
  2. low <= stop -> exit at stop;   high >= target -> exit at target;  both -> stop first;  equality is a hit
  3. time stop at the close of the Nth eligible session
  4. the close updates the trailing reference for the NEXT session
Reason "hard" when hard >= trail level (ties -> hard), else "trail". Numeric convention (EXACT): every input
number is read as the exact rational of its shortest round-trip decimal (x(110.0) = 110, x(0.1) = 1/10); levels,
split adjustments, trailing references, fills, costs, PnL and returns are exact rationals; floats appear only in
reported fields (correctly rounded from the exact value) and the descriptive bootstrap. Paired comparisons are
decided on exact values. A relative LEVEL_EPS of 1e-12 only RECOGNISES a touch; every fill is the exact open
(opening trigger) or the exact level clamped into [low, high]. A verified split on its effective session
(entry before it) multiplies shares and divides every price reference before that session's checks. A lot not
exited by its endpoint session is marked at that session's close (reason "endpoint"). A missing required bar
raises MissingBar - never treated as "no trigger".
"""
from datetime import datetime
from fractions import Fraction
from itertools import product
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
LEVEL_EPS = Fraction(1, 10**12)   # relative touch recognition only (equality hits); never moves a fill


def x(v) -> Fraction:
    """Exact rational of a reported number: its shortest round-trip decimal (floats), exact for int/Fraction."""
    if isinstance(v, Fraction):
        return v
    if isinstance(v, bool):
        raise TypeError("bool is not a number here")
    if isinstance(v, int):
        return Fraction(v)
    return Fraction(repr(float(v)))


def _at_or_below(price, level):
    return price <= level * (1 + LEVEL_EPS)


def _at_or_above(price, level):
    return price >= level * (1 - LEVEL_EPS)


class MissingBar(Exception):
    """A required session bar is absent: the agent's result is INCONCLUSIVE, never 'no trigger'."""


def ny_date(ts: datetime) -> str:
    return ts.astimezone(NY).date().isoformat()


def policy_family() -> list:
    fam = [{"id": "P00", "no_change": True}]
    for i, (hard, trail, target, time) in enumerate(product((0.05, 0.08), (0.08, 0.12), (None, 0.10), (None, 20)),
                                                    start=1):
        fam.append({"id": f"P{i:02d}", "hard": hard, "trail": trail, "target": target, "time": time})
    return fam


def simulate_lot(entry_ts, entry_px, qty, bars, splits, policy, endpoint_date):
    """bars: the required window - ordered sessions after the entry's NY date through endpoint_date, or just the
    endpoint session for an endpoint-day entry (None = missing bar).
    Returns exit_date, exit_px, reason, shares (split-adjusted), gross_proceeds, eligible_sessions."""
    entry_date = ny_date(entry_ts)
    split_on = {s["date"]: x(s["ratio"]) for s in splits if s["date"] > entry_date}
    shares, ref, hw = x(qty), x(entry_px), x(entry_px)
    hard, trail, target, time = policy.get("hard"), policy.get("trail"), policy.get("target"), policy.get("time")
    hard, trail, target = (None if v is None else x(v) for v in (hard, trail, target))
    eligible, last = 0, None
    for b in bars:
        if b is None:
            raise MissingBar(f"missing bar after {last['date'] if last else entry_date}")
        d = b["date"]
        if d > endpoint_date:
            break
        if d in split_on:
            ratio = split_on[d]
            shares, ref, hw = shares * ratio, ref / ratio, hw / ratio
        last = b
        if d <= entry_date:
            continue
        o, h, lo, c = x(b["o"]), x(b["h"]), x(b["l"]), x(b["c"])
        eligible += 1
        hard_lvl = ref * (1 - hard) if hard is not None else None
        trail_lvl = hw * (1 - trail) if trail is not None else None
        levels = [x for x in (hard_lvl, trail_lvl) if x is not None]
        stop = max(levels) if levels else None
        stop_reason = "hard" if (hard_lvl is not None and (trail_lvl is None or hard_lvl >= trail_lvl)) else "trail"
        tgt = ref * (1 + target) if target is not None else None
        exit_px = reason = None
        # Numeric convention: LEVEL_EPS only RECOGNISES a touch; every fill is an observed price or a level
        # clamped into the session's [low, high] - an opening trigger fills exactly at the open.
        if stop is not None and _at_or_below(o, stop):
            exit_px, reason = o, stop_reason
        elif tgt is not None and _at_or_above(o, tgt):
            exit_px, reason = o, "target"
        elif stop is not None and _at_or_below(lo, stop):
            exit_px, reason = max(stop, lo), stop_reason
        elif tgt is not None and _at_or_above(h, tgt):
            exit_px, reason = min(tgt, h), "target"
        elif time is not None and eligible == time:
            exit_px, reason = c, "time"
        if reason is not None:
            return _result(d, exit_px, reason, shares, eligible)
        hw = max(hw, c)
        if d == endpoint_date:
            break
    if last is None or last["date"] != endpoint_date:
        raise MissingBar(f"endpoint bar {endpoint_date} missing")
    return _result(last["date"], x(last["c"]), "endpoint", shares, eligible)


def _result(d, exit_px, reason, shares, eligible) -> dict:
    """Exact values under *_x; float fields are the correctly rounded exact values (reporting only)."""
    return {"exit_date": d, "exit_px": float(exit_px), "reason": reason, "shares": float(shares),
            "gross_proceeds": float(shares * exit_px), "eligible_sessions": eligible,
            "exit_px_x": exit_px, "shares_x": shares}

