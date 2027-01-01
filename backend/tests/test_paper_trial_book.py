"""Tests for paper_trial.book: per-book state, fills, corporate actions, valuation.

All books use CASES["base_base"]: cost 10 bp per side, ST 0.37, qualified 0.20,
non-qualified 0.37. Sessions are plain dates (the Book is calendar-free).
Valuation formulas under test (constraints.md "Valuation"):
  C = sum(shares x close x cost); L, R from compute_tax with marks close x (1 - cost);
  B = cash + receivables + holdings - C - L; entry cash = cash - R; NAV = B / units;
  DD_B = 1 - NAV / max NAV since t0 (starts at 100); DD_A = 1 - B / max B (starts 100,000).
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import json
import unittest
from datetime import date, timedelta
from decimal import Decimal

from paper_trial.book import Book, Position
from paper_trial.exits import arm_a_level
from tests.paper_trial_legacy_cases import LEGACY_CASES as CASES, legacy_case_patchers
from paper_trial.tax import Trade, compute_tax

D = Decimal

_PATCHERS = legacy_case_patchers()


def setUpModule():
    for p in _PATCHERS:
        p.start()


def tearDownModule():
    for p in reversed(_PATCHERS):
        p.stop()
D0 = date(2026, 1, 5)
CASE = CASES["base_base"]


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def new_book(arm: str = "A_mr_proxy") -> Book:
    b = Book(arm, "base_base")
    b.withdraw()
    return b


def lots_of(book: Book, as_of: date, marks: dict):
    return compute_tax(book.trades, book.divs, CASE, marks, as_of, D(0))


class TestWithdrawalAndHighWater(unittest.TestCase):
    def test_withdrawal_units(self):
        """100,000 - 10,000 = cash 90,000; units 1,000 -> 900; NAV = 90,000/900 = 100;
        DD_A = 1 - 90,000/100,000 = 0.1; DD_B = 1 - 100/100 = 0."""
        v = new_book().close(day(0), {})
        self.assertEqual(v.cash, D(90000))
        self.assertEqual(v.units, D(900))
        self.assertEqual(v.B, D(90000))
        self.assertEqual(v.entry_cash, D(90000))
        self.assertEqual(v.nav, D(100))
        self.assertEqual(v.dd_a, D("0.1"))
        self.assertEqual(v.dd_b, D(0))
        self.assertFalse(v.stopped)

    def test_withdraw_only_once_and_before_any_order(self):
        b = new_book()
        with self.assertRaises(ValueError):
            b.withdraw()
        fresh = Book("A_mr_proxy", "base_base")
        with self.assertRaises(ValueError):
            fresh.fill(day(0), "X", "buy", 1, D(10))

    def test_high_water_example(self):
        """Cash is set directly (test-only) to move B 90,000 -> 95,000 -> 90,000.
        NAV 100 -> 105.55... -> 100. Last DD_A = 1 - 90,000/100,000 = 0.1 (max B is
        B_0- = 100,000); last DD_B = 1 - 100/(95,000/900) = 1 - 90/95."""
        b = new_book()
        b.close(day(0), {})
        b.cash = D(95000)
        v1 = b.close(day(1), {})
        self.assertEqual(v1.dd_b, D(0))
        self.assertEqual(v1.dd_a, D("0.05"))
        b.cash = D(90000)
        v2 = b.close(day(2), {})
        self.assertEqual(v2.dd_a, D("0.1"))
        self.assertAlmostEqual(float(v2.dd_b), 1 - 90 / 95, delta=1e-9)


class TestFills(unittest.TestCase):
    def test_buy_shrinks_and_rejects(self):
        """Buy 1,000 X @100: 100.1/share incl cost; floor(90,000/100.1) = 899
        (899 x 100.1 = 89,989.9); cash 10.1. Then Y @50 (50.05 > 10.1) -> 0, no position."""
        b = new_book()
        self.assertEqual(b.fill(day(1), "X", "buy", 1000, D(100)), 899)
        self.assertEqual(b.cash, D("10.1"))
        p = b.positions["X"]
        self.assertEqual((p.shares, p.ref, p.hw, p.peak_pnl), (899, D(100), D(100), D(0)))
        self.assertEqual(p.entry_session, day(1))
        self.assertEqual(b.fill(day(1), "Y", "buy", 1, D(50)), 0)
        self.assertNotIn("Y", b.positions)
        self.assertEqual(b.cash, D("10.1"))
        self.assertEqual(len(b.trades), 1)

    def test_buy_shrinks_to_entry_cash_after_reserve(self):
        """Buy 100 X @100 (cost 10,010; cash 79,990); sell 100 @200 (199.8 each, +19,980;
        cash 99,970). Realized 100 x (199.8 - 100.1) = 9,970; R = 0.37 x 9,970 = 3,688.9;
        entry cash 96,281.1; buy Y @100: floor(96,281.1/100.1) = 961
        (961 x 100.1 = 96,196.1; 962 x 100.1 = 96,296.2 > 96,281.1)."""
        b = new_book()
        b.fill(day(1), "X", "buy", 100, D(100))
        self.assertEqual(b.fill(day(2), "X", "sell", 100, D(200)), 100)
        self.assertEqual(b.cash, D(99970))
        self.assertNotIn("X", b.positions)
        self.assertEqual(b.fill(day(3), "Y", "buy", 1000, D(100)), 961)

    def test_sell_more_than_held_raises(self):
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(100))
        with self.assertRaises(ValueError):
            b.fill(day(2), "X", "sell", 11, D(100))

    def test_costs_once(self):
        """Buy 100 X @50: cash 90,000 - 100 x 50.05 = 84,995. Close 50: holdings 5,000,
        C = 100 x 50 x 0.001 = 5.00; hypo = 100 x (49.95 - 50.05) = -10 -> L 0;
        B = 84,995 + 5,000 - 5 - 0 = 89,990. Close 60: C 6.00, hypo = 100 x (59.94 - 50.05)
        = 989, L = 0.37 x 989 = 365.93; B = 84,995 + 6,000 - 6 - 365.93 = 90,623.07."""
        b = new_book()
        b.fill(day(1), "X", "buy", 100, D(50))
        v = b.close(day(1), {"X": D(50)})
        self.assertEqual(v.cash, D(84995))
        self.assertEqual(v.holdings, D(5000))
        self.assertEqual(v.C, D("5.00"))
        self.assertEqual(v.L, D(0))
        self.assertEqual(v.B, D(89990))
        v = b.close(day(2), {"X": D(60)})
        self.assertEqual(v.C, D("6.00"))
        self.assertEqual(v.L, D("365.93"))
        self.assertEqual(v.B, D("90623.07"))

    def test_buy_refused_when_stopped(self):
        b = new_book()
        b.stopped = True
        with self.assertRaises(ValueError):
            b.fill(day(1), "X", "buy", 1, D(10))


class TestSplits(unittest.TestCase):
    def test_split_rescales_ref_not_basis(self):
        """Buy 10 @100 (basis 100.1), sell 10 @90 (89.91; loss 10.19/sh, 101.9 total),
        rebuy 10 @95 (95.095 + wash 10.19 = 105.285/sh, total 1,052.85; ref 95).
        2:1 split: 20 sh, ref = hw = 47.5; lot basis 52.6425/sh, total still 1,052.85;
        realized stays 0 (loss fully disallowed, 20 x 5.095 = 101.9 after rescale)."""
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(100))
        b.fill(day(2), "X", "sell", 10, D(90))
        b.fill(day(3), "X", "buy", 10, D(95))
        before = lots_of(b, day(3), {"X": D(95)})
        self.assertEqual(before.realized_net, D(0))
        self.assertEqual([(lt.shares, lt.basis_per_share) for lt in before.lots],
                         [(D(10), D("105.285"))])
        b.split(day(4), "X", D(2), D(48))
        p = b.positions["X"]
        self.assertEqual((p.shares, p.ref, p.hw), (20, D("47.5"), D("47.5")))
        after = lots_of(b, day(4), {"X": D(48)})
        self.assertEqual(after.realized_net, D(0))
        self.assertEqual([(lt.shares, lt.basis_per_share) for lt in after.lots],
                         [(D(20), D("52.6425"))])
        self.assertEqual(after.lots[0].shares * after.lots[0].basis_per_share, D("1052.85"))
        self.assertNotEqual(p.ref, after.lots[0].basis_per_share)

    def test_split_keeps_total_peak_pnl(self):
        """10 sh ref 100 peak 200: level max(92, 100 + 0.9 x 200/10) = 118. After 2:1:
        20 sh ref 50 peak 200: max(46, 50 + 0.9 x 200/20) = 59 (threshold 100 still met)."""
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(100))
        b.positions["X"].peak_pnl = D(200)
        self.assertEqual(arm_a_level(b.positions["X"]), D(118))
        b.split(day(2), "X", D(2), D(55))
        p = b.positions["X"]
        self.assertEqual((p.shares, p.ref, p.peak_pnl), (20, D(50), D(200)))
        self.assertEqual(arm_a_level(p), D(59))

    def test_reverse_split_cash_in_lieu(self):
        """Buy 15 @10 (15 x 10.01 = 150.15; cash 89,849.85). 1:4 (ratio 0.25) at open 41:
        3.75 sh -> 3 whole, ref = hw = 40; 0.75 sold at 41 x 0.999 = 40.959 -> +30.71925,
        cash 89,880.56925. Tax history: buy 3.75 @ 40.04, sell 0.75 @ 40.959:
        realized 0.75 x 0.919 = 0.68925; remaining lot 3 sh @ 40.04."""
        b = new_book()
        b.fill(day(1), "X", "buy", 15, D(10))
        b.split(day(2), "X", D("0.25"), D(41))
        p = b.positions["X"]
        self.assertEqual((p.shares, p.ref, p.hw), (3, D(40), D(40)))
        self.assertEqual(b.cash, D("89880.56925"))
        self.assertEqual(b.trades[-1], Trade(day(2), "X", "sell", D("0.75"), D("40.959"), "real"))
        t = lots_of(b, day(2), {"X": D(41)})
        self.assertEqual(t.realized_net, D("0.68925"))
        self.assertEqual([(lt.shares, lt.basis_per_share) for lt in t.lots], [(D(3), D("40.04"))])

    def test_split_of_unheld_symbol_is_noop(self):
        b = new_book()
        b.split(day(1), "X", D(2), D(10))
        self.assertEqual(b.positions, {})
        self.assertEqual(b.trades, [])


class TestDividends(unittest.TestCase):
    def test_dividend_receivable_then_cash(self):
        """Buy 100 @50 (cash 84,995). Ex day(2) 0.50/sh -> receivable 50, due day(32).
        Day 2, close 50: div tax non-qualified 0.37 x 50 = 18.5 = R; hypo 100 x (49.95 - 50.05) = -10
        -> L = max(0, 0.37 x -10) + 18.5 = 18.5 (ruling R37: the loss does not offset dividend tax);
        B = 84,995 + 50 + 5,000 - 5 - 18.5 = 90,021.5;
        entry cash = 84,995 - 18.5 = 84,976.5. day(31): nothing due. day(32): +50 cash
        (85,045), receivable 0; held 31 days < 61 -> still non-qualified, L 18.5;
        B = 85,045 + 5,000 - 5 - 18.5 = 90,021.5; entry cash 85,045 - 18.5 = 85,026.5."""
        b = new_book()
        b.fill(day(1), "X", "buy", 100, D(50))
        b.dividend_ex(day(2), "X", D("0.50"), day(32))
        v = b.close(day(2), {"X": D(50)})
        self.assertEqual(v.receivables, D(50))
        self.assertEqual(v.R, D("18.5"))
        self.assertEqual(v.L, D("18.5"))
        self.assertEqual(v.B, D("90021.5"))
        self.assertEqual(v.entry_cash, D("84976.5"))
        self.assertEqual(b.dividend_cash(day(31)), D(0))
        self.assertEqual(b.dividend_cash(day(32)), D(50))
        v = b.close(day(32), {"X": D(50)})
        self.assertEqual((v.cash, v.receivables), (D(85045), D(0)))
        self.assertEqual(v.B, D("90021.5"))
        self.assertEqual(v.entry_cash, D("85026.5"))

    def test_dividend_on_unheld_symbol_is_noop(self):
        b = new_book()
        b.dividend_ex(day(2), "X", D("0.50"), day(32))
        self.assertEqual((b.divs, b.receivables), ([], []))


class TestStopFlag(unittest.TestCase):
    def test_stop_flag(self):
        """Cash set (test-only) to 71,100: NAV 79, DD_B = 1 - 79/100 = 0.21 > 0.20 ->
        stopped, and it stays stopped after recovery. 72,000: DD_B = 0.20, not > 0.20."""
        b = new_book()
        b.cash = D(71100)
        self.assertTrue(b.close(day(1), {}).stopped)
        b.cash = D(90000)
        self.assertTrue(b.close(day(2), {}).stopped)
        edge = new_book()
        edge.cash = D(72000)
        v = edge.close(day(1), {})
        self.assertEqual(v.dd_b, D("0.2"))
        self.assertFalse(v.stopped)


class TestPersistence(unittest.TestCase):
    def test_round_trip(self):
        b = new_book("B_mr_proxy_p13")
        b.fill(day(1), "X", "buy", 15, D(10))
        b.fill(day(1), "Y", "buy", 10, D(20))
        b.split(day(2), "X", D("0.25"), D(41))
        b.dividend_ex(day(3), "Y", D("0.25"), day(33))
        b.positions["Y"].peak_pnl = D("12.5")
        closes = {"X": D(41), "Y": D(21)}
        b.close(day(3), closes)
        b.pay_tax(day(3), D("1.5"))
        d = b.to_dict()
        again = Book.from_dict(json.loads(json.dumps(d)))
        self.assertEqual(again.to_dict(), d)
        self.assertEqual(again.mark(day(4), closes), b.mark(day(4), closes))
        self.assertIsInstance(again.positions["Y"], Position)
        self.assertEqual((again.last_close, again.tax_paid), (day(3), D("1.5")))
        with self.assertRaises(ValueError):
            again.close(day(3), closes)


class TestMarkAndClose(unittest.TestCase):
    def test_mark_is_pure_close_commits(self):
        """Buy 1,000 X @50: cash 90,000 - 1,000 x 50.05 = 39,950. Crash close 1:
        holdings 1,000, C 1, hypo negative -> L 0; B = 39,950 + 1,000 - 1 = 40,949;
        NAV 45.4989; DD_B = 1 - 40,949/90,000 = 0.545 > 0.20. mark() reports it but leaves
        stopped False and the highs at 100 / 100,000. mark() at close 100: L = 0.37 x
        1,000 x (99.9 - 50.05) = 18,444.5; B = 39,950 + 100,000 - 100 - 18,444.5 =
        121,405.5 > 100,000 -> reported DD_A 0, yet max_b stays 100,000. close() at the
        crash commits: stopped True; a second close() for the same session raises."""
        b = new_book()
        b.fill(day(1), "X", "buy", 1000, D(50))
        crash = {"X": D(1)}
        v = b.mark(day(1), crash)
        self.assertEqual(v.B, D(40949))
        self.assertAlmostEqual(float(v.dd_b), 1 - 40949 / 90000, delta=1e-12)
        self.assertFalse(v.stopped)
        self.assertFalse(b.stopped)
        up = b.mark(day(1), {"X": D(100)})
        self.assertEqual(up.B, D("121405.5"))
        self.assertEqual(up.dd_a, D(0))
        self.assertEqual((b.max_nav, b.max_b, b.last_close), (D(100), D(100000), None))
        c = b.close(day(1), crash)
        self.assertTrue(c.stopped)
        self.assertTrue(b.stopped)
        self.assertEqual(b.last_close, day(1))
        with self.assertRaises(ValueError):
            b.close(day(1), crash)
        with self.assertRaises(ValueError):
            b.close(day(0), crash)

    def test_close_commits_highs(self):
        """Cash set (test-only) to 95,000: close commits max_b 100,000 (unchanged, B_0-)
        and max_nav 95,000/900 = 105.5...; mark() would not."""
        b = new_book()
        b.cash = D(95000)
        b.mark(day(1), {})
        self.assertEqual(b.max_nav, D(100))
        b.close(day(1), {})
        self.assertEqual(b.max_nav, D(95000) / D(900))
        self.assertEqual(b.max_b, D(100000))


class TestPayTax(unittest.TestCase):
    def test_pay_tax_moves_cash_to_tax_paid(self):
        """Buy 100 X @50 (cash 84,995); close 60: L = 365.93, B = 90,623.07 (see
        test_costs_once). pay_tax(365.93): cash 84,629.07, tax_paid 365.93; mark at 60:
        L = max(0, 365.93 - 365.93) = 0, B = 84,629.07 + 6,000 - 6 - 0 = 90,623.07."""
        b = new_book()
        b.fill(day(1), "X", "buy", 100, D(50))
        v = b.close(day(2), {"X": D(60)})
        b.pay_tax(day(2), v.L)
        self.assertEqual((b.cash, b.tax_paid), (D("84629.07"), D("365.93")))
        after = b.mark(day(2), {"X": D(60)})
        self.assertEqual(after.L, D(0))
        self.assertEqual(after.B, v.B)
        self.assertEqual(after.B, D("90623.07"))

    def test_pay_tax_rejects_bad_amounts(self):
        b = new_book()
        for bad in (D("-0.01"), 1.5, D("NaN")):
            with self.subTest(amount=bad), self.assertRaises(ValueError):
                b.pay_tax(day(1), bad)
        self.assertEqual((b.cash, b.tax_paid), (D(90000), D(0)))
        b.pay_tax(day(1), D(0))
        self.assertEqual(b.tax_paid, D(0))


def rt(text: str) -> str:
    """The same text as a distinct runtime string object (session files are parsed, not literals)."""
    return "".join(list(text))


class TestMutationKills(unittest.TestCase):
    """Cosmic Ray survivors of book.py (task 7), each killed by an explicit hand-computed example."""

    def test_valuation_is_frozen(self):
        import dataclasses
        v = new_book().mark(day(1), {})
        with self.assertRaises(dataclasses.FrozenInstanceError):
            v.B = D(0)

    def test_unknown_case_rejected(self):
        with self.assertRaises(ValueError):
            Book("A_mr_proxy", "bogus")

    def test_price_and_share_validation(self):
        """Prices: 0, -1, NaN, float rejected; 0.5 accepted. Shares: -1, 0, True, 1.0 rejected for a
        buy and for a sell of a held symbol (no zero-share trade is recorded); 1 accepted."""
        b = new_book()
        for px in (D(0), D(-1), D("NaN"), 1.0):
            with self.subTest(px=px), self.assertRaises(ValueError):
                b.fill(day(1), "X", "buy", 1, px)
        for n in (-1, 0, True, 1.0):
            with self.subTest(n=n), self.assertRaises(ValueError):
                b.fill(day(1), "X", "buy", n, D(10))
        self.assertEqual(b.fill(day(1), "X", "buy", 1, D("0.5")), 1)
        for n in (-1, 0, True, 1.0):
            with self.subTest(sell=n), self.assertRaises(ValueError):
                b.fill(day(2), "X", "sell", n, D(10))
        self.assertEqual(len(b.trades), 1)

    def test_side_must_be_exactly_buy_or_sell(self):
        """"bogus" (sorts before "buy") and "zzz"/"hold" are rejected; runtime-built sides work."""
        b = new_book()
        self.assertEqual(b.fill(day(1), "X", rt("buy"), 2, D(10)), 2)
        for side in ("bogus", "zzz", "hold"):  # X is held, so a mistaken sell would succeed
            with self.subTest(side=side), self.assertRaises(ValueError):
                b.fill(day(2), "X", side, 1, D(10))
        self.assertEqual(b.positions["X"].shares, 2)
        self.assertEqual(b.fill(day(2), "X", rt("sell"), 2, D(10)), 2)

    def test_add_to_held_only_for_c_even_after_reload(self):
        """A (and a reloaded A) cannot add to a held symbol; a reloaded C can."""
        a = new_book("A_mr_proxy")
        a.fill(day(1), "X", "buy", 10, D(10))
        for book in (a, Book.from_dict(json.loads(json.dumps(a.to_dict())))):
            with self.assertRaises(ValueError):
                book.fill(day(2), "X", "buy", 1, D(10))
        c = new_book("C_spy")
        c.fill(day(1), "SPY", "buy", 10, D(100))
        c = Book.from_dict(json.loads(json.dumps(c.to_dict())))
        self.assertEqual(c.fill(day(2), "SPY", "buy", 30, D(120)), 30)

    def test_c_add_averages_ref(self):
        """C: 10 @ 100 then 30 @ 121 -> 40 sh, ref (1,000 + 3,630) / 40 = 115.75, hw max(100, 115.75)
        = 115.75; then 40 @ 115 with hw set to 130: ref (4,630 + 4,600) / 80 = 115.375, hw stays 130."""
        c = new_book("C_spy")
        c.fill(day(1), "SPY", "buy", 10, D(100))
        c.fill(day(2), "SPY", "buy", 30, D(121))
        p = c.positions["SPY"]
        self.assertEqual((p.shares, p.ref, p.hw), (40, D("115.75"), D("115.75")))
        p.hw = D(130)
        c.fill(day(3), "SPY", "buy", 40, D(115))
        self.assertEqual((p.shares, p.ref, p.hw), (80, D("115.375"), D(130)))

    def test_small_budget_and_no_budget(self):
        """Entry cash 0.5 buys 4 sh at 0.1 x 1.001 (0.1001 each); entry cash 0 buys nothing."""
        b = new_book()
        b.cash = D("0.5")
        self.assertEqual(b.fill(day(1), "X", "buy", 10, D("0.1")), 4)
        b.cash = D(0)
        self.assertEqual(b.fill(day(1), "Y", "buy", 10, D("0.1")), 0)
        self.assertNotIn("Y", b.positions)

    def test_partial_sell_keeps_the_rest(self):
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(10))
        self.assertEqual(b.fill(day(2), "X", "sell", 4, D(10)), 4)
        self.assertEqual(b.positions["X"].shares, 6)

    def test_split_touches_only_that_symbol(self):
        """Split XYZ 2:1 with "AAA" and "ZZZ" history and dividends: their trades and dividend shares
        are unchanged; XYZ's dividend entitlement doubles (10 -> 20); a runtime-built symbol matches
        (multi-character, because CPython shares one-character strings)."""
        b = new_book()
        for s in ("AAA", "XYZ", "ZZZ"):
            b.fill(day(1), s, "buy", 10, D(10))
            b.dividend_ex(day(2), s, D("0.1"), day(40))
        sym = rt("XYZ")
        self.assertIsNot(sym, "XYZ")
        b.split(day(3), sym, D(2), D(5))
        self.assertEqual({t.symbol: t.shares for t in b.trades}, {"AAA": 10, "XYZ": D(20), "ZZZ": 10})
        self.assertEqual({d.symbol: d.shares for d in b.divs}, {"AAA": 10, "XYZ": D(20), "ZZZ": 10})
        self.assertEqual(b.positions["XYZ"].shares, 20)

    def test_reverse_split_to_zero_or_one_whole_share(self):
        """3 sh at 1:4 -> 0.75: all sold as cash in lieu, position removed; 5 sh -> 1 whole + 0.25."""
        b = new_book()
        b.fill(day(1), "X", "buy", 3, D(10))
        b.fill(day(1), "Y", "buy", 5, D(10))
        b.split(day(2), "X", D("0.25"), D(40))
        b.split(day(2), "Y", D("0.25"), D(40))
        self.assertNotIn("X", b.positions)
        self.assertEqual(b.positions["Y"].shares, 1)
        self.assertEqual([(t.symbol, t.shares) for t in b.trades if t.side == "sell"],
                         [("X", D("0.75")), ("Y", D("0.25"))])

    def test_dividend_input_bounds(self):
        """per_share 0 and 0.5 accepted; -0.1, NaN, float rejected; due must be after the ex-date
        (an equal but distinct date object is still the same day)."""
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(10))
        b.dividend_ex(day(2), "X", D(0), day(30))
        b.dividend_ex(day(3), "X", D("0.5"), day(30))
        self.assertEqual([a for _, _, a in b.receivables], [D(0), D(5)])
        for bad in (D("-0.1"), D("NaN"), 0.5):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                b.dividend_ex(day(4), "X", bad, day(30))
        for due in (day(3), date(day(4).year, day(4).month, day(4).day)):
            with self.subTest(due=due), self.assertRaises(ValueError):
                b.dividend_ex(day(4), "X", D("0.1"), due)

    def test_overdue_receivable_collected_once(self):
        """A receivable due day 30 collected on day 35 (catch-up) is paid once."""
        b = new_book()
        b.fill(day(1), "X", "buy", 10, D(10))
        b.dividend_ex(day(2), "X", D(1), day(30))
        self.assertEqual(b.dividend_cash(day(35)), D(10))
        self.assertEqual(b.dividend_cash(day(36)), D(0))
        self.assertEqual(b.receivables, [])


if __name__ == "__main__":
    unittest.main()
