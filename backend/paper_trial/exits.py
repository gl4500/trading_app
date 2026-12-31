"""Exit rules: the stop-bar fill rule, the P13 level, the Arm A proxy levels and
the MR signal exit. Pure functions; imports only the stdlib and paper_trial.*.

* Stop fill (positions entered before the session only; the caller checks):
  open <= level -> exit at the open; elif low <= level -> exit at the level;
  equality is a hit. Matches research/s1/e1_sim.py@562c0c33 (its fill is
  max(level, low), which equals the level whenever low <= level).
* P13 (Arm B): level = max(ref x (1 - HARD), hw x (1 - P13_TRAIL)); reason
  "hard" iff the hard level >= the trailing level (ties hard, as in the oracle),
  else "trail".
* Arm A proxy: level = ref x (1 - HARD), raised to
  ref + (1 - TRAIL_GIVEBACK) x peak_pnl / shares once peak_pnl >= TRAIL_MIN_PNL.
* ``close_update``: after a session's checks, hw = max(hw, close) and
  peak_pnl = max(peak_pnl, (close - ref) x shares), only for sessions after
  the entry session (the oracle skips the entry date).
* MR signal exit (live MeanReversionAgent SELL rules, evaluated at the close):
  z >= MR_SELL_Z, or PT_Z_LOW <= z <= PT_Z_HIGH and pnl_pct > PT_MIN_PNL.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from paper_trial.params import HARD, MR_SELL_Z, P13_TRAIL, TRAIL_GIVEBACK, TRAIL_MIN_PNL

if TYPE_CHECKING:
    from paper_trial.book import Position

# Profit-take band copied from agents/mean_reversion_agent.py (``-0.3 <= z <= 0.5``
# and ``pnl_pct > 0.01``); floats because the agent compares floats.
PT_Z_LOW = -0.3
PT_Z_HIGH = 0.5
PT_MIN_PNL = 0.01


@dataclass(frozen=True)
class Bar:
    session: date
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def stop_fill(level: Decimal, bar: Bar) -> Decimal | None:
    """Fill price of a stop at ``level`` on ``bar``, or None if not touched."""
    if bar.open <= level:
        return bar.open
    if bar.low <= level:
        return level
    return None


def p13_level(pos: Position) -> Decimal:
    return max(pos.ref * (1 - HARD), pos.hw * (1 - P13_TRAIL))


def p13_reason(pos: Position) -> str:
    """Which P13 level is active: "hard" (ties) or "trail"."""
    return "hard" if pos.ref * (1 - HARD) >= pos.hw * (1 - P13_TRAIL) else "trail"


def arm_a_level(pos: Position) -> Decimal:
    level = pos.ref * (1 - HARD)
    if pos.peak_pnl >= TRAIL_MIN_PNL:
        level = max(level, pos.ref + (1 - TRAIL_GIVEBACK) * pos.peak_pnl / pos.shares)
    return level


def close_update(pos: Position, session: date, close: Decimal) -> None:
    """Update hw and peak_pnl from a close after the entry session."""
    if session <= pos.entry_session:
        return
    pos.hw = max(pos.hw, close)
    pos.peak_pnl = max(pos.peak_pnl, (close - pos.ref) * pos.shares)


def mr_signal_exit(z: float, pnl_pct: float) -> bool:
    if z >= float(MR_SELL_Z):
        return True
    return PT_Z_LOW <= z <= PT_Z_HIGH and pnl_pct > PT_MIN_PNL
