"""Frozen trial parameters (constants only; no runtime config read)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D


@dataclass(frozen=True)
class Case:
    """One cost/tax scenario. Rates are fractions (0.0010 = 10 bp)."""

    cost: D
    st_rate: D
    qual_rate: D
    nonqual_rate: D


# Operator decision 2027-01-01: taxes are dropped; the trial is judged on profit after trading costs
# only ("drop taxes from both ... focus on the winning profit strategy"). The tax code path remains and
# is tested with non-zero rates (tests/paper_trial_legacy_cases.py); here every rate is zero.
CASES: dict[str, Case] = {
    "base": Case(D("0.0010"), D("0"), D("0"), D("0")),
    "stress": Case(D("0.0025"), D("0"), D("0"), D("0")),
}
ARMS: tuple[str, ...] = ("A_mr_proxy", "B_mr_proxy_p13", "C_spy")

START_CASH = D(100000)
WITHDRAWAL = D(10000)
UNITS0 = D(1000)
DD_LIMIT = D("0.20")
MR_PERIOD = D(20)
MR_MIN_ROWS = D(25)
MR_BUY_Z = D("-1.5")
MR_SELL_Z = D("1.5")
MR_POS = D("0.15")
HARD = D("0.08")
P13_TRAIL = D("0.12")
TRAIL_GIVEBACK = D("0.10")
TRAIL_MIN_PNL = D(100)
DIV_CASH_LAG = D(30)
MR_Z_FULL = D(3)           # |z| at which entry sizing reaches the full MR_POS fraction
ENTRY_CASH_CAP = D("0.95")  # one entry may use at most this fraction of entry cash
