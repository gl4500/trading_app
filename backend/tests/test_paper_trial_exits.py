"""Tests for paper_trial.exits: stop fill rule, P13 level, Arm A proxy levels, MR signal exit.

Constants (params.py): HARD 0.08, P13_TRAIL 0.12, TRAIL_GIVEBACK 0.10, TRAIL_MIN_PNL 100,
MR_SELL_Z 1.5. P13 level = max(ref x 0.92, hw x 0.88). Arm A level = max(ref x 0.92,
ref + 0.90 x peak_pnl / shares if peak_pnl >= 100).
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import unittest
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from fractions import Fraction
from zoneinfo import ZoneInfo

from paper_trial.book import Book, Position
from paper_trial.exits import (
    Bar, arm_a_level, close_update, mr_signal_exit, p13_level, p13_reason, stop_fill,
)
from tests.fixtures.paper_trial.e1_sim_p13_oracle import simulate_lot

D = Decimal
D0 = date(2026, 1, 5)
P13 = {"id": "P13", "hard": 0.08, "trail": 0.12, "target": None, "time": None}


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def bar(o, h, lo, c, n=1) -> Bar:
    return Bar(day(n), D(str(o)), D(str(h)), D(str(lo)), D(str(c)))


def pos(shares=10, ref=100, hw=None, peak=0) -> Position:
    return Position("X", shares, D(ref), D(ref if hw is None else hw), D(peak), D0)


class TestStopFill(unittest.TestCase):
    def test_gap_fills_open(self):
        """Level 92, open 90 <= 92 -> exit at the open, 90."""
        self.assertEqual(stop_fill(D(92), bar(90, 95, 88, 93)), D(90))

    def test_touch_fills_level(self):
        """Level 92, open 95 > 92, low 91 <= 92 -> exit at the level, 92."""
        self.assertEqual(stop_fill(D(92), bar(95, 96, 91, 94)), D(92))

    def test_equality_is_a_hit(self):
        """open == 92 -> 92 (opening trigger); low == 92 -> 92 (touch)."""
        self.assertEqual(stop_fill(D(92), bar(92, 95, 91, 94)), D(92))
        self.assertEqual(stop_fill(D(92), bar(98, 99, 92, 97)), D(92))

    def test_no_touch(self):
        """open 95, low 92.01 > 92 -> None."""
        self.assertIsNone(stop_fill(D(92), bar(95, 96, "92.01", 94)))


class TestLevels(unittest.TestCase):
    def test_p13_level(self):
        """ref 100 hw 100: max(92, 88) = 92; hw 115: max(92, 101.2) = 101.2."""
        self.assertEqual(p13_level(pos()), D(92))
        self.assertEqual(p13_level(pos(hw=115)), D("101.2"))

    def test_p13_reason(self):
        """ref 100: hw 100 -> hard 92 >= trail 88 -> "hard"; hw 115 -> 92 < 101.2 ->
        "trail"; ref 88 hw 92: hard 88 x 0.92 = 80.96 == trail 92 x 0.88 = 80.96
        -> "hard" (ties go to hard, as in the oracle)."""
        self.assertEqual(p13_reason(pos()), "hard")
        self.assertEqual(p13_reason(pos(hw=115)), "trail")
        self.assertEqual(p13_reason(pos(ref=88, hw=92)), "hard")

    def test_arm_a_trailing_threshold(self):
        """ref 100, 10 sh: peak 99 < 100 -> hard 92; peak 100 -> 100 + 0.9 x 10 = 109;
        peak 200 -> 100 + 0.9 x 20 = 118."""
        self.assertEqual(arm_a_level(pos(peak=99)), D(92))
        self.assertEqual(arm_a_level(pos(peak=100)), D(109))
        self.assertEqual(arm_a_level(pos(peak=200)), D(118))

    def test_close_update(self):
        """Entry-session close is ignored (hw and peak update from later closes only).
        Close 112 on 10 sh ref 100: hw 112, peak (112 - 100) x 10 = 120; a lower close 105
        leaves hw 112 and peak 120."""
        p = pos()
        close_update(p, D0, D(130))
        self.assertEqual((p.hw, p.peak_pnl), (D(100), D(0)))
        close_update(p, day(1), D(112))
        self.assertEqual((p.hw, p.peak_pnl), (D(112), D(120)))
        close_update(p, day(2), D(105))
        self.assertEqual((p.hw, p.peak_pnl), (D(112), D(120)))


class TestMrSignalExit(unittest.TestCase):
    def test_mr_signal_exit_bounds(self):
        """SELL if z >= 1.5, or -0.3 <= z <= 0.5 and pnl > 0.01."""
        self.assertTrue(mr_signal_exit(1.5, 0.0))
        self.assertTrue(mr_signal_exit(0.4, 0.02))
        self.assertFalse(mr_signal_exit(0.4, 0.005))
        self.assertFalse(mr_signal_exit(-0.31, 0.05))
        self.assertTrue(mr_signal_exit(-0.3, 0.02))
        self.assertTrue(mr_signal_exit(0.5, 0.02))
        self.assertFalse(mr_signal_exit(0.51, 0.02))
        self.assertFalse(mr_signal_exit(0.4, 0.01))

    def test_z_above_sell_threshold_exits_without_profit(self):
        """z 2.0 > 1.5 is a SELL even with pnl 0 (outside the profit-take band)."""
        self.assertTrue(mr_signal_exit(2.0, 0.0))
        self.assertTrue(mr_signal_exit(1.6, -0.05))


class TestMutationKills(unittest.TestCase):
    """Cosmic Ray survivors of exits.py (task 7), each killed by an explicit example."""

    def test_arm_a_trailing_level_is_exact_division(self):
        """ref 100, 10 sh, peak 105: 100 + 0.9 x 105 / 10 = 109.45 (not floor-divided to 109)."""
        self.assertEqual(arm_a_level(pos(peak=105)), D("109.45"))

    def test_close_below_ref_leaves_peak_at_zero(self):
        """ref 100, 10 sh, a later close 95: hw stays 100, peak stays 0 ((95 - 100) x 10 < 0)."""
        p = pos()
        close_update(p, day(1), D(95))
        self.assertEqual((p.hw, p.peak_pnl), (D(100), D(0)))

    def test_entry_session_skip_uses_date_equality(self):
        """An equal but distinct date object for the entry session is still skipped, and a close
        dated before the entry session never updates hw or peak."""
        p = pos()
        close_update(p, date(D0.year, D0.month, D0.day), D(130))
        close_update(p, day(-1), D(130))
        self.assertEqual((p.hw, p.peak_pnl), (D(100), D(0)))

    def test_bar_is_immutable(self):
        """Bars are frozen: a stop decision cannot alter the stored session bar."""
        import dataclasses
        b = bar(95, 96, 91, 94)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            b.low = D(1)


# 12 scripted paths: entry at the open of D0 at ENTRY_PX; bars are sessions day(1..n)
# as (open, high, low, close); splits map session index -> ratio. Expected (hand-computed):
PATHS = {
    # level 92; open 91 -> exit day1 @ 91
    "gap_hard": (100, [(91, 93, 90, 92)], {}),
    # open 99, low 91.5 -> exit day1 @ 92
    "touch_hard": (100, [(99, 100, "91.5", 95)], {}),
    # open == 92 -> day1 @ 92 (opening trigger)
    "open_equals_level": (100, [(92, 95, 91, 94)], {}),
    # low == 92 -> day1 @ 92
    "low_equals_level": (100, [(98, 99, 92, 97)], {}),
    # hw 115 after day3 -> level 101.2; day4 low 101 -> exit day4 @ 101.2
    "trail_touch": (100, [(101, 106, 100, 105), (105, 111, 104, 110),
                          (110, 116, 109, 115), (112, 113, 101, 102)], {}),
    # hw 120 -> level 105.6; day2 open 104 -> exit day2 @ 104
    "trail_gap": (100, [(101, 121, 100, 120), (104, 105, 103, 104)], {}),
    # 4-decimal prices, level stays 92, no exit -> endpoint day3 close 103.1415
    "no_exit_4dp": (100, [("100.1234", "101.5", "99.0001", "100.5678"),
                          ("100.6", "102.2222", "98.7654", "101.9999"),
                          ("101.5", "103.3333", "100.4321", "103.1415")], {}),
    # day2 uses hw 120 (level 105.6; low 113 no hit), then hw 130 -> level 114.4;
    # day3 low 114.4 -> exit day3 @ 114.4 (hw updates after the session's checks)
    "hw_after_checks": (100, [(101, 121, 100, 120), (121, 131, 113, 130),
                              (129, 130, "114.4", 120)], {}),
    # 2:1 on day1: ref 50 level 46; day1 low 47 no; day2 low 45.9 -> @ 46; 200 shares
    "split_2_1": (100, [(50, 51, 47, 49), (48, 49, "45.9", "46.5")], {1: D(2)}),
    # hw 120, then 2:1 on day2: hw 60, level max(46, 52.8); day3 low 52 -> @ 52.8
    "split_after_trail": (100, [(101, 121, 100, 120), (61, 62, 59, 60),
                                (59, "59.5", 52, 53)], {2: D(2)}),
    # 1:4 on day1: 25 shares, ref 400, level 368; low 367 -> @ 368
    "reverse_split_1_4": (100, [(395, 401, 367, 370)], {1: D("0.25")}),
    # 10:1 on day1: ref 10, level 9.2; open 9.1 -> @ 9.1 on the split session; 1,000 sh
    "split_10_1_gap": (100, [("9.1", "9.5", "9.0", "9.3")], {1: D(10)}),
}
# (exit day, price, shares, reason); reason "hard" iff ref x 0.92 >= hw x 0.88 (ties hard):
# hard x7, trail x4, endpoint x1.
EXPECTED = {
    "gap_hard": (1, "91", 100, "hard"), "touch_hard": (1, "92", 100, "hard"),
    "open_equals_level": (1, "92", 100, "hard"), "low_equals_level": (1, "92", 100, "hard"),
    "trail_touch": (4, "101.2", 100, "trail"), "trail_gap": (2, "104", 100, "trail"),
    "no_exit_4dp": (3, "103.1415", 100, "endpoint"),
    "hw_after_checks": (3, "114.4", 100, "trail"),
    "split_2_1": (2, "46", 200, "hard"), "split_after_trail": (3, "52.8", 200, "trail"),
    "reverse_split_1_4": (1, "368", 25, "hard"), "split_10_1_gap": (1, "9.1", 1000, "hard"),
}
QTY = 100


def run_ours(entry_px, rows, splits):
    """Drive Book + exits: split first, P13 check (stop_fill), then close update."""
    book = Book("B_mr_proxy_p13", "base")  # same 10 bp cost as the old base_base
    book.withdraw()
    assert book.fill(D0, "X", "buy", QTY, D(entry_px)) == QTY
    for i, (o, h, lo, c) in enumerate(rows, start=1):
        b = bar(o, h, lo, c, i)
        if i in splits:
            book.split(b.session, "X", splits[i], b.open)
        p = book.positions["X"]
        px = stop_fill(p13_level(p), b)
        if px is not None:
            return b.session, px, p.shares, p13_reason(p)
        close_update(p, b.session, b.close)
    return b.session, b.close, book.positions["X"].shares, "endpoint"


def run_oracle(entry_px, rows, splits):
    bars = [{"date": day(i).isoformat(), "o": D(str(o)), "h": D(str(h)),
             "l": D(str(lo)), "c": D(str(c))}
            for i, (o, h, lo, c) in enumerate(rows, start=1)]
    sp = [{"date": day(i).isoformat(), "ratio": Fraction(str(r))} for i, r in splits.items()]
    entry_ts = datetime.combine(D0, time(10, 0), ZoneInfo("America/New_York"))
    return simulate_lot(entry_ts, entry_px, QTY, bars, sp, P13, bars[-1]["date"])


class TestP13Oracle(unittest.TestCase):
    def test_p13_matches_e1_oracle(self):
        """Our exit session, exact price, shares and reason equal the verbatim research oracle
        (exact Fraction) and the hand-computed expectation, on all 12 paths."""
        self.assertEqual(len(PATHS), 12)
        for name, (px0, rows, splits) in PATHS.items():
            with self.subTest(path=name):
                session, px, shares, reason = run_ours(px0, rows, splits)
                ref = run_oracle(px0, rows, splits)
                self.assertEqual(session.isoformat(), ref["exit_date"])
                self.assertEqual(Fraction(str(px)), ref["exit_px_x"])
                self.assertEqual(Fraction(shares), ref["shares_x"])
                self.assertEqual(reason, ref["reason"])
                n, want_px, want_sh, want_reason = EXPECTED[name]
                self.assertEqual((session, px, shares, reason),
                                 (day(n), D(want_px), want_sh, want_reason))


if __name__ == "__main__":
    unittest.main()
