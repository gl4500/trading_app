"""Hypothesis property tests for paper_trial (tax, book, engine).

Hypothesis is a test-only tool. It is not installed in the runtime's site-packages; it lives in the
test-tools venv (C:/Users/gl450/.ta_test_tools/venv, Hypothesis 6.177.1). Run with
  PYTHONPATH="../site-packages;C:/Users/gl450/.ta_test_tools/venv/Lib/site-packages"
When Hypothesis is not importable (plain run_tests.py), every test here is skipped with a printed reason.

Settings for every property: max_examples=200, derandomize=True (replayable: the same examples on
every run), deadline=None, database=None (no .hypothesis/ directory is written).

Properties (task 7 brief, step 1):
  P1 replaying each book from its session files reproduces cash exactly: cash(d) = cash(d-1)
     - sum(buy shares x open x (1 + cost)) + sum(sell shares x price x (1 - cost)) + dividend cash
     - the tax paid at T, from the events and "final" block alone;
  P2 L >= 0 and R >= 0 (random trade lists with tax_paid, and every engine valuation);
  P3 total loss is conserved under wash sales: realized (wash-adjusted) - loss deferred in open
     lots' basis == realized of a plain FIFO replay without wash rules; after the final
     liquidation (never wash-tested) nothing is deferred and the two realized results are equal;
  P4 a split k with every mark divided by k leaves B (and L, R, holdings, C, NAV) unchanged;
  P5 units are 900 at every close after t0;
  P6 cash after T's close stage + receivables_T == B_T (checked from the numbers, not only the
     engine's "reconciled" flag).
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import unittest
from datetime import date, timedelta
from decimal import Decimal

from paper_trial import calendar as cal
from paper_trial import engine
from paper_trial.book import Book
from tests.paper_trial_legacy_cases import LEGACY_CASES as CASES, legacy_case_patchers
from paper_trial.tax import Div, Trade, compute_tax

try:
    from hypothesis import HealthCheck, given, settings
    from hypothesis import strategies as st
    HAVE_HYPOTHESIS = True
    SKIP_REASON = ""
except ImportError as exc:  # plain run_tests.py: the test-tools venv is not on the path
    HAVE_HYPOTHESIS = False
    SKIP_REASON = (f"hypothesis not importable ({exc}); run with PYTHONPATH including "
                   "C:/Users/gl450/.ta_test_tools/venv/Lib/site-packages")
    print(f"test_paper_trial_properties: SKIPPED - {SKIP_REASON}")

D = Decimal

_PATCHERS = legacy_case_patchers()


def setUpModule():
    for p in _PATCHERS:
        p.start()


def tearDownModule():
    for p in reversed(_PATCHERS):
        p.stop()
ZERO = D(0)
D0 = date(2026, 3, 2)
SYMS = ["AAA", "BBB", "CCC"]
T0 = date(2027, 1, 4)
WARM = cal.previous_sessions(T0, 25)
TRIAL = cal.sessions_between(T0, date(2027, 1, 20))  # first 12 trial sessions
BASE = {"AAA": (D(100), D(101)), "BBB": (D(50), D("50.5")), "CCC": (D(200), D(202))}
SPY_PX = D(400)
Q = D("0.0001")


def _cost(key: str) -> Decimal:
    return CASES[key.split(":")[1]].cost


def plain_fifo_realized(trades: list[Trade]) -> Decimal:
    """Realized result of a FIFO replay with no wash rule (independent of paper_trial.tax)."""
    lots: dict[str, list[list[Decimal]]] = {}
    realized = ZERO
    for t in trades:
        q = lots.setdefault(t.symbol, [])
        if t.side == "buy":
            q.append([D(t.shares), t.price_incl_cost])
            continue
        need = D(t.shares)
        while need:
            n = min(need, q[0][0])
            realized += n * (t.price_incl_cost - q[0][1])
            q[0][0] -= n
            need -= n
            if q[0][0] == 0:
                q.pop(0)
    return realized


if HAVE_HYPOTHESIS:
    PROP = settings(max_examples=200, derandomize=True, deadline=None, database=None)
    PROP_SLOW = settings(PROP, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])

    @st.composite
    def trade_lists(draw, symbols=("X", "Y")):
        """Buys/sells on strictly increasing dates (one trade per date, gaps 1..20 days), so a lot
        is identified by its acquisition date; sells never exceed holdings."""
        held = {s: 0 for s in symbols}
        out: list[Trade] = []
        day = D0
        for _ in range(draw(st.integers(1, 14))):
            day += timedelta(days=draw(st.integers(1, 20)))
            sym = draw(st.sampled_from(symbols))
            px = D(draw(st.integers(5000, 15000))) / 100
            if held[sym] and draw(st.booleans()):
                n = draw(st.integers(1, held[sym]))
                held[sym] -= n
                out.append(Trade(day, sym, "sell", n, px, "real"))
            else:
                n = draw(st.integers(1, 50))
                held[sym] += n
                out.append(Trade(day, sym, "buy", n, px, "real"))
        return out, day, held

    @st.composite
    def scenarios(draw):
        """A short scripted-by-Hypothesis trial: 25 warm-up sessions (alternating prices), then 3-8
        sessions where every symbol's open, low and close move by drawn factors (dips create
        entries, falls trigger stops), an optional forward split (ratio 2 or 4) of one symbol, and
        optional SPY / AAA dividends. Stored prices are in session units (units_as_of = session)."""
        n = draw(st.integers(3, 8))
        sessions = TRIAL[:n]
        split = draw(st.one_of(st.none(), st.tuples(st.sampled_from(SYMS), st.integers(1, n - 1),
                                                    st.sampled_from([D(2), D(4)]))))
        spy_div = draw(st.one_of(st.none(), st.integers(0, n - 1)))
        aaa_div = draw(st.one_of(st.none(), st.integers(1, n - 1)))
        snaps: dict = {}
        prev: dict = {}
        for i, d in enumerate(WARM):
            bars = {s: _bar(BASE[s][i % 2]) for s in SYMS}
            bars["SPY"] = _bar(SPY_PX)
            prev = {s: BASE[s][i % 2] for s in SYMS}
            snaps[d] = {"session": d.isoformat(), "units_as_of": d.isoformat(), "meta": {}, "bars": bars}
        units = {s: D(1) for s in SYMS}
        for i, d in enumerate(sessions):
            bars = {}
            for s in SYMS:
                ratio = D(1)
                if split is not None and split[0] == s and split[1] == i:
                    ratio = split[2]
                    units[s] = ratio
                    prev[s] = prev[s] / ratio
                o = (prev[s] * D(draw(st.sampled_from(["0.90", "0.97", "1.00", "1.03"])))).quantize(Q)
                c = (prev[s] * D(draw(st.sampled_from(["0.85", "0.92", "0.96", "1.00", "1.04", "1.10"])))
                     ).quantize(Q)
                lo = (min(o, c) * D(draw(st.sampled_from(["0.90", "0.95", "1.00"])))).quantize(Q)
                div = D("0.5") if (s == "AAA" and aaa_div == i and ratio == 1) else ZERO
                bars[s] = {"open": o, "high": max(o, c), "low": lo, "close": c, "split": ratio,
                           "dividend": div}
                prev[s] = c
            bars["SPY"] = _bar(SPY_PX, D("1.5") if spy_div == i else ZERO)
            snaps[d] = {"session": d.isoformat(), "units_as_of": d.isoformat(), "meta": {}, "bars": bars}
        return sessions, snaps

    def _run(sessions, snaps) -> list[dict]:
        state = engine.make_init("prop", T0, SYMS)
        state["T"] = sessions[-1].isoformat()
        out = []
        for d in sessions:
            state = engine.process_session(state, d, snaps)
            out.append(state)
        return out


def _bar(px: Decimal, div: Decimal = ZERO) -> dict:
    return {"open": px, "high": px, "low": px, "close": px, "split": D(1), "dividend": div}


@unittest.skipUnless(HAVE_HYPOTHESIS, SKIP_REASON)
class TaxProperties(unittest.TestCase):
    if HAVE_HYPOTHESIS:
        @PROP
        @given(trade_lists(), st.integers(0, 3000), st.integers(2000, 20000), st.sampled_from(sorted(CASES)))
        def test_L_and_R_never_negative(self, tl, paid, mark_cents, case):
            """P2: L >= 0 and R >= 0 for any trade list, mark and tax already paid."""
            trades, as_of, _ = tl
            marks = {"X": D(mark_cents) / 100, "Y": D(mark_cents) / 100}
            res = compute_tax(trades, [], CASES[case], marks, as_of, D(paid))
            self.assertGreaterEqual(res.L, 0)
            self.assertGreaterEqual(res.R, 0)

        @PROP
        @given(trade_lists(), st.integers(2000, 20000))
        def test_wash_sales_conserve_total_loss(self, tl, mark_cents):
            """P3: allowed + deferred-in-basis == raw. realized_wash - sum(open lots x (basis -
            purchase price)) == plain FIFO realized; after a final liquidation (kind "final", never
            wash-tested) no lot is left and realized_wash == plain FIFO realized."""
            trades, as_of, held = tl
            marks = {"X": D(mark_cents) / 100, "Y": D(mark_cents) / 100}
            res = compute_tax(trades, [], CASES["base_base"], marks, as_of, ZERO)
            bought = {(t.symbol, t.session): t.price_incl_cost for t in trades if t.side == "buy"}
            deferred = sum((lot.shares * (lot.basis_per_share - bought[(lot.symbol, lot.acquired)])
                            for lot in res.lots), ZERO)
            for lot in res.lots:
                self.assertGreaterEqual(lot.basis_per_share, bought[(lot.symbol, lot.acquired)])
            self.assertEqual(res.realized_net - deferred, plain_fifo_realized(trades))
            end = as_of + timedelta(days=1)
            final = trades + [Trade(end, s, "sell", n, marks[s], "final") for s, n in sorted(held.items()) if n]
            res2 = compute_tax(final, [], CASES["base_base"], marks, end, ZERO)
            self.assertEqual(res2.lots, ())
            self.assertEqual(res2.realized_net, plain_fifo_realized(final))


@unittest.skipUnless(HAVE_HYPOTHESIS, SKIP_REASON)
class BookProperties(unittest.TestCase):
    if HAVE_HYPOTHESIS:
        @PROP
        @given(st.lists(st.tuples(st.sampled_from(["X", "Y"]), st.integers(1, 3), st.integers(1000, 15000)),
                        min_size=1, max_size=6),
               st.sampled_from(["X", "Y"]),
               st.sampled_from([D(2), D(4), D(5), D(10), D("0.5"), D("0.25"), D("0.2"), D("0.1")]),
               st.booleans(), st.booleans(), st.integers(1000, 30000), st.sampled_from(sorted(CASES)))
        def test_split_with_marks_divided_leaves_B_unchanged(self, buys, sym, k, sell_one, div, close_c, case):
            """P4: split k of `sym` with its close divided by k: B, L, R, holdings, C, NAV equal.
            Share counts are multiples of 20, so no reverse split here leaves a residual."""
            book = Book("C_spy", case)  # C may add to a held symbol; sizing is not under test
            book.withdraw()
            for i, (s, lots20, cents) in enumerate(buys):
                got = book.fill(D0 + timedelta(days=i), s, "buy", 20 * lots20, D(cents) / 100)
                self.assertEqual(got, 20 * lots20)
            day = D0 + timedelta(days=len(buys))
            if sell_one and book.positions:
                s0 = sorted(book.positions)[0]
                book.fill(day, s0, "sell", 20, D(close_c) / 100)
            if div:
                for s in sorted(book.positions):
                    book.dividend_ex(day, s, D("0.75"), day + timedelta(days=40))
            closes = {s: D(close_c + 37 * j) / 100 for j, s in enumerate(sorted(book.positions))}
            before = book.mark(day, closes)
            book.split(day, sym, k, closes.get(sym, D(1)))
            after_closes = {s: (c / k if s == sym else c) for s, c in closes.items()}
            after = book.mark(day, after_closes)
            for f in ("B", "L", "R", "holdings", "C", "nav", "cash", "receivables", "entry_cash"):
                self.assertEqual(getattr(after, f), getattr(before, f), f)


@unittest.skipUnless(HAVE_HYPOTHESIS, SKIP_REASON)
class EngineProperties(unittest.TestCase):
    if HAVE_HYPOTHESIS:
        @PROP_SLOW
        @given(scenarios())
        def test_cash_replays_from_session_files(self, sc):
            """P1 (from the events of each session file and the T "final" block only)."""
            payloads = _run(*sc)
            prev_cash = {k: D(e["state"]["cash"]) for k, e in engine.make_init("prop", T0, SYMS)["books"].items()}
            for p in payloads:
                for key, e in p["books"].items():
                    c = _cost(key)
                    cash = prev_cash[key]
                    for ev in e["events"]:
                        if ev["kind"] == "buy":
                            cash -= ev["shares"] * (ev["price"] * (1 + c))
                        elif ev["kind"] == "sell":
                            cash += ev["shares"] * (ev["price"] * (1 - c))
                        elif ev["kind"] == "dividend_cash":
                            cash += ev["amount"]
                    if e["final"] is not None:
                        cash -= e["final"]["tax_paid"]
                    self.assertEqual(cash, D(e["state"]["cash"]), (p["session"], key))
                    prev_cash[key] = cash

        @PROP_SLOW
        @given(scenarios())
        def test_units_L_R_and_final_reconciliation(self, sc):
            """P2 (engine valuations), P5 (units 900 after t0) and P6 (cash_after + receivables == B_T)."""
            payloads = _run(*sc)
            for p in payloads:
                for key, e in p["books"].items():
                    v = e["valuation"]
                    self.assertEqual(D(e["state"]["units"]), D(900), key)
                    self.assertEqual(v["units"], D(900), key)
                    self.assertGreaterEqual(v["L"], 0, key)
                    self.assertGreaterEqual(v["R"], 0, key)
            last = payloads[-1]
            self.assertEqual([i for p in payloads for i in p["incidents"]], [])  # scenario stays clean
            for key, e in last["books"].items():
                f = e["final"]
                self.assertIsNotNone(f, key)
                self.assertEqual(e["state"]["positions"], [], key)
                self.assertEqual(f["cash_after"] + f["receivables"], e["valuation"]["B"], key)
                self.assertEqual(f["B_T"], e["valuation"]["B"], key)
                self.assertTrue(f["reconciled"], key)


@unittest.skipIf(HAVE_HYPOTHESIS, "hypothesis is importable: the properties above run")
class HypothesisMissing(unittest.TestCase):
    def test_properties_skipped(self):
        self.skipTest(SKIP_REASON)


if __name__ == "__main__":
    unittest.main()
