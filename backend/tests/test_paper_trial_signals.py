"""Tests for paper_trial.calendar and paper_trial.signals.

Oracles (test-only imports): loops.market_calendar._nyse_holidays for the holiday set and
MeanReversionAgent()._calculate_zscore (real instance, period 20) for z and z_trend.
Constants (params.py): MR_POS 0.15, MR_Z_FULL 3, ENTRY_CASH_CAP 0.95, MR_MIN_ROWS 25.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import random
import unittest
from datetime import date, timedelta
from decimal import Decimal

import pandas as pd

from paper_trial import calendar as cal
from paper_trial.signals import entry_shares, zscore

D = Decimal


class CalendarTests(unittest.TestCase):
    def test_holidays_match_live_calendar(self):
        from loops.market_calendar import _nyse_holidays  # oracle, test only

        for year in range(2026, 2031):
            self.assertEqual(cal.holidays(year), _nyse_holidays(year), year)

    def test_is_session(self):
        self.assertFalse(cal.is_session(date(2026, 12, 25)))  # Christmas
        self.assertFalse(cal.is_session(date(2027, 1, 2)))    # Saturday
        self.assertFalse(cal.is_session(date(2027, 3, 26)))   # Good Friday 2027 (Easter Mar 28)
        self.assertTrue(cal.is_session(date(2027, 1, 4)))

    def test_sessions_between_inclusive(self):
        got = cal.sessions_between(date(2026, 12, 23), date(2026, 12, 29))
        self.assertEqual(got, [date(2026, 12, 23), date(2026, 12, 24),
                               date(2026, 12, 28), date(2026, 12, 29)])
        self.assertEqual(cal.sessions_between(date(2026, 12, 30), date(2026, 12, 29)), [])

    def test_previous_sessions(self):
        got = cal.previous_sessions(date(2026, 12, 28), 3)
        self.assertEqual(got, [date(2026, 12, 22), date(2026, 12, 23), date(2026, 12, 24)])

    def test_trial_end(self):
        # t0 + 1 year = 2028-01-04; the last session strictly before it is Mon 2028-01-03
        # (Jan 1 2028 is a Saturday and NYSE does not observe it on Fri 2027-12-31).
        self.assertEqual(cal.trial_end(date(2027, 1, 4)), date(2028, 1, 3))
        self.assertTrue(cal.is_session(date(2027, 12, 31)))
        # t0 on a plain date: strictly before 2027-09-15 is Tue 2027-09-14
        self.assertEqual(cal.trial_end(date(2026, 9, 15)), date(2027, 9, 14))

    def test_trial_end_feb29(self):
        # 2028-02-29 + 1 year -> 2029-02-28; last session strictly before is Tue 2029-02-27
        self.assertEqual(cal.trial_end(date(2028, 2, 29)), date(2029, 2, 27))


class ZscoreTests(unittest.TestCase):
    @staticmethod
    def _closes(n: int, seed: int = 7) -> list[Decimal]:
        rng = random.Random(seed)
        px, out = 100.0, []
        for _ in range(n):
            px *= 1 + rng.uniform(-0.03, 0.03)
            out.append(D(str(round(px, 4))))
        return out

    def test_zscore_matches_agent(self):
        from agents.mean_reversion_agent import MeanReversionAgent  # oracle, test only

        agent = MeanReversionAgent()
        for seed in (7, 8, 9):
            closes = self._closes(30, seed)
            ref = agent._calculate_zscore(pd.DataFrame({"close": [float(c) for c in closes]}))
            z, trend = zscore(closes)
            self.assertAlmostEqual(z, ref["z_score"], delta=1e-12)
            self.assertAlmostEqual(trend, ref["z_trend"], delta=1e-12)

    def test_zscore_short(self):
        self.assertIsNone(zscore(self._closes(24)))
        self.assertIsNotNone(zscore(self._closes(25)))

    def test_zscore_flat_is_none(self):
        self.assertIsNone(zscore([D(100)] * 30))


class EntrySharesTests(unittest.TestCase):
    def test_entry_shares(self):
        self.assertEqual(entry_shares(-3.0, D(100), D(100000), D(100000)), 150)
        self.assertEqual(entry_shares(-1.5, D(100), D(100000), D(100000)), 75)
        self.assertEqual(entry_shares(-5.0, D(100), D(100000), D(100000)), 150)  # |z|/3 capped at 1
        self.assertEqual(entry_shares(-3.0, D(100), D(100000), D(1000)), 9)      # 0.95 x 1000 / 100
        self.assertEqual(entry_shares(-3.0, D(100), D(100000), D(10000)), 95)    # 0.95 x 10000 / 100 exactly

    def test_entry_shares_nonpositive_cash(self):
        self.assertEqual(entry_shares(-3.0, D(100), D(100000), D(0)), 0)
        self.assertEqual(entry_shares(-3.0, D(100), D(100000), D(-5)), 0)


if __name__ == "__main__":
    unittest.main()
