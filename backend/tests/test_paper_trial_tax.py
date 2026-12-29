"""Tests for paper_trial.tax: FIFO lots, wash sales, dividend rate, L and R.

All tests use CASES["base_base"]: ST 0.37, qualified 0.20, non-qualified 0.37.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import unittest
from datetime import date, timedelta
from decimal import Decimal

from paper_trial.params import CASES
from paper_trial.tax import Div, Trade, compute_tax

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


if __name__ == "__main__":
    unittest.main()
