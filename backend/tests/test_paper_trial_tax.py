"""Tests for paper_trial.tax: FIFO lots, wash sales, dividend rate, L and R.

All tests use CASES["base_base"]: ST 0.37, qualified 0.20, non-qualified 0.37.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import unittest
from datetime import date, timedelta
from decimal import Decimal

from tests.paper_trial_legacy_cases import LEGACY_CASES as CASES
from paper_trial.tax import Div, Lot, Trade, compute_tax

D = Decimal
CASE = CASES["base_base"]
D0 = date(2026, 1, 5)


def day(n: int) -> date:
    return D0 + timedelta(days=n)


def buy(n, sym, shares, px):
    return Trade(day(n), sym, "buy", shares, D(px), "real")


def sell(n, sym, shares, px, kind="real"):
    return Trade(day(n), sym, "sell", shares, D(px), kind)


def run(trades, divs=(), marks=None, as_of=None, paid="0"):
    default = {"X": D(100), "Y": D(100), "SPY": D(100)}  # only L reads these
    return compute_tax(
        list(trades), list(divs), CASE, marks or default, as_of or day(400), D(paid)
    )


class TestLiability(unittest.TestCase):
    def test_gain_then_terminal_loss_zeroes_L(self):
        """X 100 sh bought 100, sold 200: gain 100*100 = 10,000; R = 10,000*0.37
        = 3,700. Y 100 sh bought 200, marks 100: hypothetical loss
        100*(100-200) = -10,000. Realized+hypo = 0 -> tax 0 -> L = 0."""
        r = run(
            [buy(0, "X", 100, 100), sell(1, "X", 100, 200), buy(2, "Y", 100, 200)],
            marks={"Y": D(100)},
        )
        self.assertEqual(r.realized_net, D(10000))
        self.assertEqual(r.R, D(3700))
        self.assertEqual(r.L, D(0))

    def test_reserve_release(self):
        """+1,000 on X and -1,000 on Y: realized 0 -> R = max(0, 0.37*0) = 0."""
        r = run(
            [
                buy(0, "X", 10, 100), sell(1, "X", 10, 200),
                buy(2, "Y", 10, 200), sell(3, "Y", 10, 100),
            ]
        )
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.R, D(0))

    def test_net_loss_no_benefit(self):
        """Buy 50@200, sell 50@100: realized 50*(100-200) = -5,000; tax would
        be 0.37*-5,000 = -1,850, floored: R = 0 and L = 0."""
        r = run([buy(0, "Y", 50, 200), sell(1, "Y", 50, 100)])
        self.assertEqual(r.realized_net, D(-5000))
        self.assertEqual(r.R, D(0))
        self.assertEqual(r.L, D(0))

    def test_tax_paid_once(self):
        """Realized +10,000 (buy 100@100, sell @200): tax 3,700; tax_paid 3,700
        -> L = max(0, 3,700 - 3,700) = 0."""
        r = run(
            [buy(0, "X", 100, 100), sell(1, "X", 100, 200)], paid="3700"
        )
        self.assertEqual(r.L, D(0))

    def test_L_open_gain_less_paid(self):
        """Open 10 sh bought 100, marks 150: hypo +500 -> tax 185; paid 85
        -> L = 100."""
        r = run([buy(0, "X", 10, 100)], marks={"X": D(150)}, paid="85")
        self.assertEqual(r.L, D(100))

    def test_missing_mark_fails(self):
        with self.assertRaises(ValueError):
            compute_tax([buy(0, "X", 10, 100)], [], CASE, {}, day(5), D(0))

    def test_oversell_fails(self):
        with self.assertRaises(ValueError):
            run([buy(0, "X", 10, 100), sell(1, "X", 11, 100)])

    def test_fifo_order(self):
        """Lots 10@100 (d0) and 10@120 (d1); sell 10@130 takes the first:
        gain 10*30 = 300; remaining lot basis 120."""
        r = run([buy(0, "X", 10, 100), buy(1, "X", 10, 120), sell(2, "X", 10, 130)])
        self.assertEqual(r.realized_net, D(300))
        self.assertEqual(len(r.lots), 1)
        self.assertEqual(r.lots[0].basis_per_share, D(120))


class TestWash(unittest.TestCase):
    def test_wash_after_sale(self):
        """Loss 10*(100-90) = 100 on d2; replacement 10@95 on d20 (within 30
        days): disallowed 100, basis 95 + 100/10 = 105, realized -100+100 = 0."""
        r = run([buy(1, "X", 10, 100), sell(2, "X", 10, 90), buy(20, "X", 10, 95)])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(len(r.lots), 1)
        self.assertEqual(r.lots[0].basis_per_share, D(105))
        self.assertEqual(r.lots[0].shares, 10)

    def test_wash_before_sale(self):
        """buy 10@100 d1, buy 10@95 d10, sell first 10@90 d15: loss 100, the
        d10 lot (15-10=5 days before) is the replacement: basis 105,
        realized 0."""
        r = run([buy(1, "X", 10, 100), buy(10, "X", 10, 95), sell(15, "X", 10, 90)])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots[0].basis_per_share, D(105))

    def test_wash_partial(self):
        """Loss 100 on 10 shares (10/share); replacement only 4 shares:
        disallowed 4*10 = 40, allowed 60 -> realized -60; the 4 shares carry
        basis 95+10 = 105."""
        r = run([buy(1, "X", 10, 100), sell(2, "X", 10, 90), buy(20, "X", 4, 95)])
        self.assertEqual(r.realized_net, D(-60))
        self.assertEqual(sum(lot.shares for lot in r.lots), 4)
        self.assertEqual(r.lots[0].basis_per_share, D(105))

    def test_wash_replacement_already_sold(self):
        """Loss 100 on d2 disallowed into the d20 lot (basis 105); that lot sold
        d25 @110: gain 10*(110-105) = 50; realized = -100+100+50 = 50."""
        r = run(
            [
                buy(1, "X", 10, 100), sell(2, "X", 10, 90),
                buy(20, "X", 10, 95), sell(25, "X", 10, 110),
            ]
        )
        self.assertEqual(r.realized_net, D(50))
        self.assertEqual(r.lots, ())

    def test_wash_31_days_allowed(self):
        """Re-buy at d2 + 31 days is outside the 30-day window: loss 100
        allowed, realized -100, replacement basis stays 95."""
        r = run([buy(1, "X", 10, 100), sell(2, "X", 10, 90), buy(33, "X", 10, 95)])
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots[0].basis_per_share, D(95))

    def test_wash_30_days_disallowed(self):
        """Re-buy exactly 30 days after is inside the window."""
        r = run([buy(1, "X", 10, 100), sell(2, "X", 10, 90), buy(32, "X", 10, 95)])
        self.assertEqual(r.realized_net, D(0))

    def test_other_ticker_not_replacement(self):
        r = run([buy(1, "X", 10, 100), sell(2, "X", 10, 90), buy(5, "Y", 10, 95)],
                marks={"X": D(95), "Y": D(95)})
        self.assertEqual(r.realized_net, D(-100))

    def test_final_netting(self):
        """Real gain X: 10*(200-100) = 1,000. Final sale Y at a loss
        10*(100-200) = -1,000 with a re-buy of Y 5 days later is NOT wash
        tested: realized = 1,000 - 1,000 = 0."""
        r = run(
            [
                buy(0, "X", 10, 100), sell(1, "X", 10, 200),
                buy(2, "Y", 10, 200), sell(3, "Y", 10, 100, kind="final"),
                buy(8, "Y", 5, 100),
            ],
            marks={"Y": D(100)},
        )
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots[0].basis_per_share, D(100))

    def test_replacement_used_once(self):
        """Buy 20@100 d0 (more than 30 days before the sales, so the unsold
        shares are no replacements); sell 10@90 d40 (loss 100) and 10@90 d41
        (loss 100); one replacement lot 10@95 on d50. The lot replaces 10 shares once:
        disallowed 100 total, realized = -200 + 100 = -100, basis 105."""
        r = run(
            [
                buy(0, "X", 20, 100),
                sell(40, "X", 10, 90), sell(41, "X", 10, 90),
                buy(50, "X", 10, 95),
            ]
        )
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots[0].basis_per_share, D(105))


class TestWashSamePurchase(unittest.TestCase):
    def test_own_remainder_is_not_replacement(self):
        """Buy 20@100 d0, sell 10@90 d2: loss 10*(100-90) = 100. The 10 unsold
        shares come from the same purchase and are no replacement: realized
        -100, remaining 10 shares at basis 100."""
        r = run([buy(0, "X", 20, 100), sell(2, "X", 10, 90)])
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots[0].shares, 10)
        self.assertEqual(r.lots[0].basis_per_share, D(100))

    def test_later_purchase_still_replacement(self):
        """Buy 10@100 d0, buy 10@95 d5 (a different purchase), sell 10@90 d10:
        loss 100 disallowed into the d5 lot (basis 105); realized 0."""
        r = run([buy(0, "X", 10, 100), buy(5, "X", 10, 95), sell(10, "X", 10, 90)])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots[0].basis_per_share, D(105))


class TestInputValidation(unittest.TestCase):
    def _div_run(self, div):
        return run([buy(0, "SPY", 10, 100)], divs=[div], as_of=day(30))

    def test_div_zero_shares_rejected(self):
        with self.assertRaises(ValueError):
            self._div_run(Div(day(10), "SPY", D(50), 0))

    def test_div_negative_amount_rejected(self):
        with self.assertRaises(ValueError):
            self._div_run(Div(day(10), "SPY", D(-1), 10))

    def test_float_shares_rejected(self):
        with self.assertRaises(ValueError):
            run([Trade(day(0), "X", "buy", 1.5, D(100), "real")])

    def test_zero_decimal_shares_rejected(self):
        with self.assertRaises(ValueError):
            run([Trade(day(0), "X", "buy", D(0), D(100), "real")])

    def test_fractional_residual_sale(self):
        """Buy 15@40 (basis 600) then, split-adjusted 1:4 as the engine passes
        it: buy 3.75@160, sell 0.75@150 (cash in lieu). Realized
        0.75*(150-160) = -7.50 (the remainder is the same purchase, so no
        wash); remaining 3 shares x 160 = basis 480."""
        r = run(
            [
                Trade(day(0), "X", "buy", D("3.75"), D(160), "real"),
                Trade(day(5), "X", "sell", D("0.75"), D(150), "real"),
            ]
        )
        self.assertEqual(r.realized_net, D("-7.50"))
        self.assertEqual(r.lots[0].shares, D(3))
        self.assertEqual(r.lots[0].shares * r.lots[0].basis_per_share, D(480))


class TestDividends(unittest.TestCase):
    def _div(self, held_days):
        """Buy d0, sell at d0+held_days; ex d0+10; amount 50 on 10 shares."""
        trades = [buy(0, "SPY", 10, 100), sell(held_days, "SPY", 10, 100)]
        return run(
            trades, divs=[Div(day(10), "SPY", D(50), 10)], as_of=day(held_days)
        )

    def test_dividend_rate_switch(self):
        """Held 10 days (< 61): non-qualified 50*0.37 = 18.50. Held 70 days:
        days 1..70 all inside window [ex-60, ex+60] = [-50, 70] -> 70 >= 61:
        qualified 50*0.20 = 10.00."""
        self.assertEqual(self._div(10).div_tax, D("18.50"))
        self.assertEqual(self._div(70).div_tax, D("10.00"))

    def test_boundary_61_and_60(self):
        """Held 61 days qualifies (50*0.20 = 10); 60 days does not (18.50)."""
        self.assertEqual(self._div(61).div_tax, D("10.00"))
        self.assertEqual(self._div(60).div_tax, D("18.50"))

    def test_still_held_window_open_is_nonqualified(self):
        """Held 30 days at as_of, window open to ex+60 = d70: conservative
        non-qualified 18.50."""
        r = run([buy(0, "SPY", 10, 100)], divs=[Div(day(10), "SPY", D(50), 10)],
                marks={"SPY": D(100)}, as_of=day(30))
        self.assertEqual(r.div_tax, D("18.50"))

    def test_dividend_in_R_and_L(self):
        """No realized; dividend tax 18.50: R = 18.50; open lot at its basis ->
        L = 18.50 - paid 0 = 18.50."""
        r = run([buy(0, "SPY", 10, 100)], divs=[Div(day(10), "SPY", D(50), 10)],
                marks={"SPY": D(100)}, as_of=day(30))
        self.assertEqual(r.R, D("18.50"))
        self.assertEqual(r.L, D("18.50"))

    def test_mixed_lots_split_proportionally(self):
        """5 bought d0 and 5 bought d9; FIFO sale of 5 on d12 takes the d0 lot
        (12 days in window, non-qualified). The d9 lot is held d10..d70 = 61
        days in the window: qualified. Amount 100, ex d10: tax =
        100*(5*0.37 + 5*0.20)/10 = 28.50."""
        r = run(
            [buy(0, "SPY", 5, 100), buy(9, "SPY", 5, 100), sell(12, "SPY", 5, 100)],
            divs=[Div(day(10), "SPY", D(100), 10)], marks={"SPY": D(100)},
            as_of=day(100),
        )
        self.assertEqual(r.div_tax, D("28.50"))


def lot(sym, n, basis, acq_day):
    return Lot(sym, D(n), D(basis), day(acq_day))


def rt(text: str) -> str:
    """The same text as a distinct runtime string object (session files are parsed, not literals)."""
    return "".join(list(text))


class TestMutationKills(unittest.TestCase):
    """Cosmic Ray survivors of tax.py (task 7), each killed by an explicit hand-computed example."""

    def test_records_are_frozen(self):
        import dataclasses
        res = run([buy(0, "X", 10, "100")])
        for obj, field in ((buy(0, "X", 1, "1"), "shares"), (Div(day(0), "X", D(1), 1), "amount"),
                           (res.lots[0], "shares"), (res, "L")):
            with self.assertRaises(dataclasses.FrozenInstanceError):
                setattr(obj, field, D(0))

    def test_negative_shares_and_bad_side_or_kind_rejected(self):
        for t in (buy(0, "X", -5, "100"), Trade(day(0), "X", "short", 1, D(1), "real"),
                  Trade(day(0), "X", "buy", 1, D(1), "bogus")):
            with self.assertRaises(ValueError):
                run([t])

    def test_dividend_amount_bounds(self):
        """Amount 0 and 0.5 are valid; -0.5, NaN and a float are not."""
        held = [buy(0, "X", 10, "100")]
        self.assertEqual(run(held, [Div(day(5), "X", D(0), 10)], as_of=day(6)).div_tax, D(0))
        self.assertEqual(run(held, [Div(day(5), "X", D("0.5"), 10)], as_of=day(6)).div_tax, D("0.185"))
        for amount in (D("-0.5"), D("NaN"), 1.0):
            with self.assertRaises(ValueError):
                run(held, [Div(day(5), "X", amount, 10)], as_of=day(6))

    def test_replacement_bought_exactly_30_days_before(self):
        """Lot day 10 is 30 days before the day-40 loss sale of lot day 0 (loss 10/sh): a wash; the
        loss moves into lot day 10's basis (100 -> 110) and realized is 0."""
        r = run([buy(0, "X", 10, "100"), buy(10, "X", 10, "100"), sell(40, "X", 10, "90")])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots, (lot("X", 10, "110", 10),))

    def test_holding_31_days_before_is_not_a_replacement(self):
        """Lot day 9 is 31 days before the sale: allowed loss -100, basis unchanged."""
        r = run([buy(0, "X", 10, "100"), buy(9, "X", 10, "100"), sell(40, "X", 10, "90")])
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots, (lot("X", 10, "100", 9),))

    def test_partial_before_replacement_keeps_the_rest(self):
        """Lot day 5 (20 sh) replaces 10 loss shares: 10 sh at 110, 10 sh at 100 stay held."""
        r = run([buy(0, "X", 10, "100"), buy(5, "X", 20, "100"), sell(10, "X", 10, "90")])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots, (lot("X", 10, "100", 5), lot("X", 10, "110", 5)))

    def test_washed_before_lot_is_not_reused(self):
        """Two 5-share loss sales of lot day 0 (loss 10/sh): the first washes 5 sh of lot day 1, the
        second the other 5 (never the same 5 twice): lot day 1 = 10 sh at 110."""
        r = run([buy(0, "X", 10, "100"), buy(1, "X", 10, "100"), sell(10, "X", 5, "90"), sell(11, "X", 5, "90")])
        self.assertEqual(r.realized_net, D(0))
        self.assertEqual(r.lots, (lot("X", 10, "110", 1),))

    def test_after_replacement_lot_is_not_reused(self):
        """Sale 1 (day 10, 10 of 20 sh, loss 10/sh) washes into the day-12 buy (95 -> 105). Sale 2
        (day 20, the other 10 sh, loss 10/sh) finds no unwashed replacement: allowed -100."""
        r = run([buy(0, "X", 20, "100"), sell(10, "X", 10, "90"), buy(12, "X", 10, "95"), sell(20, "X", 10, "90")])
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots, (lot("X", 10, "105", 12),))

    def test_buy_right_after_the_sale_is_a_replacement(self):
        """Sale at list index 2; the X buy at index 3 (5 days later) replaces it: realized 0."""
        r = run([buy(0, "X", 10, "100"), buy(1, "Y", 1, "50"), sell(40, "X", 10, "90"), buy(45, "X", 10, "95")])
        self.assertEqual(r.realized_net, D(0))
        self.assertIn(lot("X", 10, "105", 45), r.lots)

    def test_replacement_scan_skips_other_tickers_and_compares_by_value(self):
        """A buy of "A" (sorts before "X") is never X's replacement; an X buy after an intervening
        other-ticker trade still is; symbols built at runtime match by equality."""
        r = run([buy(0, "X", 10, "100"), sell(10, "X", 10, "90"), buy(12, "A", 10, "50")],
                marks={"A": D(50)})
        self.assertEqual(r.realized_net, D(-100))
        self.assertEqual(r.lots, (lot("A", 10, "50", 12),))
        r = run([buy(0, "X", 10, "100"), sell(10, "X", 10, "90"), buy(11, "Y", 1, "50"), buy(12, "X", 10, "95")])
        self.assertEqual(r.realized_net, D(0))
        s1, s2 = rt("XY"), rt("XY")
        r = run([Trade(day(0), s1, "buy", 10, D(100)), Trade(day(10), s1, "sell", 10, D(90)),
                 Trade(day(12), s2, "buy", 10, D(95))], marks={"XY": D(95)})
        self.assertEqual(r.realized_net, D(0))

    def test_fully_claimed_buy_adds_no_empty_lot(self):
        """Both loss sales (10/sh, then 15/sh) look at the day-15 buy; the first claims all 10 sh,
        the second gets nothing (allowed -150): exactly one lot, 10 sh at 105."""
        r = run([buy(0, "X", 20, "100"), sell(10, "X", 10, "90"), sell(11, "X", 10, "85"), buy(15, "X", 10, "95")])
        self.assertEqual(r.realized_net, D(-150))
        self.assertEqual(r.lots, (lot("X", 10, "105", 15),))

    def test_single_share_replacement(self):
        """A 1-share buy after a 10-share loss (10/sh) replaces 1 share: realized -90, basis 105."""
        r = run([buy(0, "X", 10, "100"), sell(10, "X", 10, "90"), buy(12, "X", 1, "95")])
        self.assertEqual(r.realized_net, D(-90))
        self.assertEqual(r.lots, (lot("X", 1, "105", 12),))

    def test_zero_and_small_gains_and_losses(self):
        """Zero gain is not a loss (the later day-7 buy stays free to replace the day-10 loss);
        a 0.5/sh gain is recognised; a 0.5/sh loss is washed; a runtime-built kind "real" is real."""
        r = run([buy(0, "X", 20, "100"), sell(5, "X", 10, "100"), buy(7, "X", 10, "100"), sell(10, "X", 10, "90")])
        self.assertEqual(r.realized_net, D(0))
        r = run([buy(0, "X", 10, "100"), sell(5, "X", 10, "100.5"), buy(7, "X", 10, "100")])
        self.assertEqual(r.realized_net, D(5))
        r = run([buy(0, "X", 10, "100"), sell(5, "X", 10, "99.5"), buy(7, "X", 10, "100")])
        self.assertEqual(r.realized_net, D(0))
        r = run([buy(0, "X", 10, "100"), Trade(day(5), "X", "sell", 10, D(90), rt("real")), buy(7, "X", 10, "100")])
        self.assertEqual(r.realized_net, D(0))
        r = run([buy(0, "X", 10, "100"), sell(5, "X", 10, "90"), Trade(day(7), "X", rt("buy"), 10, D(100), "real")])
        self.assertEqual(r.realized_net, D(0))  # a runtime-built "buy" side is still a replacement

    def test_dividend_pieces_use_only_the_dividend_ticker(self):
        """XYZ bought day 69 (ex day 70), as of day 100: 31 days, non-qualified (0.37 x 10 = 3.70),
        even with older "AAA" and "ZZZ" lots that would qualify; a runtime-built symbol still matches
        (multi-character, because CPython shares one-character strings)."""
        trades = [buy(0, "AAA", 10, "10"), buy(0, "ZZZ", 10, "10"), buy(69, "XYZ", 10, "100")]
        marks = {"AAA": D(10), "ZZZ": D(10), "XYZ": D(100)}
        r = run(trades, [Div(day(70), "XYZ", D(10), 10)], marks=marks, as_of=day(100))
        self.assertEqual(r.div_tax, D("3.70"))
        sym = rt("XYZ")
        self.assertIsNot(sym, "XYZ")
        r = run(trades, [Div(day(70), sym, D(10), 10)], marks=marks, as_of=day(100))
        self.assertEqual(r.div_tax, D("3.70"))

    def test_partial_sale_after_ex_keeps_remaining_claim(self):
        """10 sh from day 0, ex day 70, 9 sold day 80, as of day 200: both pieces held >= 61 days in
        the window, so all 10 paid-on shares qualify: 10 x 0.20 = 2.00."""
        r = run([buy(0, "X", 10, "100"), sell(80, "X", 9, "100")], [Div(day(70), "X", D(10), 10)],
                as_of=day(200))
        self.assertEqual(r.div_tax, D("2.00"))

    def test_sale_after_an_emptied_lot(self):
        """Lots of 10 (day 0) and 10 (day 1), ex day 70 on 20 sh, sell 10 day 80 (empties lot 1),
        sell 5 day 81: every piece qualifies: 20 x 0.20 = 4.00."""
        r = run([buy(0, "X", 10, "100"), buy(1, "X", 10, "100"), sell(80, "X", 10, "100"), sell(81, "X", 5, "100")],
                [Div(day(70), "X", D(20), 20)], as_of=day(200))
        self.assertEqual(r.div_tax, D("4.00"))

    def test_62_days_in_window_qualify(self):
        """Bought day 0, ex day 61 (window day 1..121), sold day 62: 62 days -> qualified, 2.00."""
        r = run([buy(0, "X", 10, "100"), sell(62, "X", 10, "100")], [Div(day(61), "X", D(10), 10)],
                as_of=day(200))
        self.assertEqual(r.div_tax, D("2.00"))

    def test_dividend_after_as_of_is_ignored(self):
        r = run([buy(0, "X", 10, "100")], [Div(day(100), "X", D(10), 10)], as_of=day(50))
        self.assertEqual(r.div_tax, D(0))


class TestLossDoesNotOffsetDividendTax(unittest.TestCase):
    """Ruling R37 (Codex PR137 R1, design v3 3.3): a net short-term loss gives no tax benefit, so the
    capital part floors at zero BEFORE the dividend tax is added:
      R = max(0, st x realized) + div_tax;  L = max(0, max(0, st x (realized + hypo)) + div_tax - paid).
    Fixture: X 10 sh bought day 0 at 100 (mark 100, hypo 0), dividend 100 on 10 sh, ex day 70, as of
    day 200: window day 10..130 = 121 days >= 61 -> qualified. Y: 10 sh at 200.
    Expected values below are hand-computed from the rates, never copied from compute_tax output."""

    RATES = {"base_base": (D("0.20"), D("0.37")), "base_adverse": (D("0.25"), D("0.42"))}

    def calc(self, case, trades, divs, marks, as_of=day(200), paid="0"):
        return compute_tax(list(trades), list(divs), CASES[case], marks, as_of, D(paid))

    def test_realized_loss_plus_qualified_dividend(self):
        """Codex example: realized -1,000 (Y 10 sh 200 -> 100) + 100 qualified dividends.
        Base: 0.20 x 100 = 20 (old formula: max(0, -370 + 20) = 0). Adverse: 0.25 x 100 = 25."""
        trades = [buy(0, "X", 10, 100), buy(1, "Y", 10, 200), sell(2, "Y", 10, 100)]
        divs = [Div(day(70), "X", D(100), 10)]
        for case, want in (("base_base", D(20)), ("base_adverse", D(25))):
            with self.subTest(case=case):
                r = self.calc(case, trades, divs, {"X": D(100)})
                self.assertEqual(r.realized_net, D(-1000))
                self.assertEqual(r.div_tax, want)
                self.assertEqual(r.R, want)
                self.assertEqual(r.L, want)
                self.assertEqual(self.calc(case, trades, divs, {"X": D(100)}, paid="5").L, want - 5)

    def test_hypothetical_loss_plus_qualified_dividend(self):
        """Realized 0; Y 10 sh bought 200 still open, marked 100 -> hypo -1,000. R = 0 + div_tax;
        L = max(0, st x -1,000) + div_tax = div_tax (old formula: L = max(0, -370 + 20) = 0)."""
        trades = [buy(0, "X", 10, 100), buy(1, "Y", 10, 200)]
        divs = [Div(day(70), "X", D(100), 10)]
        for case, want in (("base_base", D(20)), ("base_adverse", D(25))):
            with self.subTest(case=case):
                r = self.calc(case, trades, divs, {"X": D(100), "Y": D(100)})
                self.assertEqual(r.realized_net, D(0))
                self.assertEqual((r.R, r.L), (want, want))

    def test_loss_plus_nonqualified_dividend(self):
        """X bought day 69, ex day 70, as of day 100: 31 days < 61 -> non-qualified.
        Base 0.37 x 100 = 37; adverse 0.42 x 100 = 42; with realized -1,000 and with hypo -1,000."""
        divs = [Div(day(70), "X", D(100), 10)]
        realized = [buy(1, "Y", 10, 200), sell(2, "Y", 10, 100), buy(69, "X", 10, 100)]
        hypo = [buy(1, "Y", 10, 200), buy(69, "X", 10, 100)]
        for case, want in (("base_base", D(37)), ("base_adverse", D(42))):
            for name, trades in (("realized", realized), ("hypo", hypo)):
                with self.subTest(case=case, loss=name):
                    r = self.calc(case, trades, divs, {"X": D(100), "Y": D(100)}, as_of=day(100))
                    self.assertEqual(r.div_tax, want)
                    self.assertEqual((r.R, r.L), (want, want))

    def test_gain_still_adds_to_dividend_tax(self):
        """Control: realized +1,000 (Y 10 sh 100 -> 200) + 100 qualified: base 370 + 20 = 390."""
        trades = [buy(0, "X", 10, 100), buy(1, "Y", 10, 100), sell(2, "Y", 10, 200)]
        r = self.calc("base_base", trades, [Div(day(70), "X", D(100), 10)], {"X": D(100)})
        self.assertEqual((r.R, r.L), (D(390), D(390)))


if __name__ == "__main__":
    unittest.main()
