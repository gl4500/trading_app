"""Pre-2027-01-02 cost/tax cases, kept as a test fixture.

The operator dropped taxes from the paper trial on 2027-01-01 ("drop taxes from both ... focus on the
winning profit strategy"), so production params.CASES now holds two zero-tax cost cases. The tax,
book and engine code paths still support non-zero rates; the hand-computed engine, tax and book tests
keep exercising them through these legacy cases (engine tests swap them into params.CASES and
engine.BOOK_KEYS for the duration of their module).
"""
from decimal import Decimal as D
from unittest import mock

from paper_trial import engine, params
from paper_trial.params import ARMS, Case

LEGACY_CASES: dict[str, Case] = {
    "base_base": Case(D("0.0010"), D("0.37"), D("0.20"), D("0.37")),
    "base_adverse": Case(D("0.0010"), D("0.42"), D("0.25"), D("0.42")),
    "stress_base": Case(D("0.0025"), D("0.37"), D("0.20"), D("0.37")),
    "stress_adverse": Case(D("0.0025"), D("0.42"), D("0.25"), D("0.42")),
}


def legacy_case_patchers() -> list:
    """Patchers that make the engine run the four legacy cases (start in setUpModule, stop in teardown)."""
    keys = tuple(f"{a}:{c}" for a in ARMS for c in LEGACY_CASES)
    return [mock.patch.dict(params.CASES, LEGACY_CASES, clear=True),
            mock.patch.object(engine, "BOOK_KEYS", keys)]
