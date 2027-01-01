"""Tests for paper_trial.engine: the per-session causal order for all 12 books and run_until catch-up.

Fixtures are scripted (no randomness, no network). Prices are flat or alternate 100/101 (AAA),
50/51 (BBB), 200/202 (CCC) by session index, SPY is flat 400, so every z-score that matters is
far from its threshold; the decisive z values were computed once with paper_trial.signals.zscore
and are quoted in the docstrings. Expected money values are hand computations written out in the
docstrings and re-derived in the test with plain Decimal arithmetic (never through Book or tax).

Case parameters (constraints.md): cost c = 0.0010 (base) / 0.0025 (stress) per side; ST rate
r = 0.37 (base) / 0.42 (adverse); qualified dividend 0.20 / 0.25; non-qualified 0.37 / 0.42.
Units after the t0 withdrawal = 900, so NAV = B / 900.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import copy
import shutil
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock

from paper_trial import calendar as cal
from paper_trial import engine, feed
from paper_trial import store as store_mod
from paper_trial.book import Book, Position
from tests.paper_trial_legacy_cases import LEGACY_CASES as CASES, legacy_case_patchers

D = Decimal
SYMS = ["AAA", "BBB", "CCC"]
ALL = SYMS + ["SPY"]
BASE = {"AAA": ("100", "101"), "BBB": ("50", "51"), "CCC": ("200", "202"), "SPY": ("400", "400")}
KEYS = [f"{a}:{c}" for a in ("A_mr_proxy", "B_mr_proxy_p13", "C_spy") for c in CASES]
AB_KEYS = [k for k in KEYS if not k.startswith("C_spy")]
C_KEYS = [k for k in KEYS if k.startswith("C_spy")]

T0 = date(2027, 1, 4)
WARM = cal.previous_sessions(T0, 30)
S = cal.sessions_between(T0, date(2027, 1, 11))  # 6 sessions: Jan 4, 5, 6, 7, 8, 11
TMP = Path(tempfile.gettempdir()) / "paper_trial_engine_tests"
_PATCHERS = legacy_case_patchers()


def setUpModule():
    for p in _PATCHERS:
        p.start()


def tearDownModule():
    for p in reversed(_PATCHERS):
        p.stop()


def bar(o, h=None, l=None, c=None, split="1", div="0") -> dict:
    h, l, c = h or o, l or o, c or o
    return {"open": D(o), "high": D(h), "low": D(l), "close": D(c), "split": D(split),
            "dividend": D(div)}


def world(start: date, end: date, over: dict | None = None) -> dict:
    """Baseline bars for ALL over the sessions in [start, end]; over maps (sym, date) -> bar | None."""
    w = {s: {} for s in ALL}
    for i, d in enumerate(cal.sessions_between(start, end)):
        for s in ALL:
            w[s][d] = bar(BASE[s][i % 2])
    for (s, d), b in (over or {}).items():
        if b is None:
            w[s].pop(d, None)
        else:
            w[s][d] = b
    return w


def snaps_of(w: dict, upto: date) -> dict:
    """Per-day snapshots (units_as_of = own session) for every world date <= upto."""
    dates = sorted({d for bars in w.values() for d in bars if d <= upto})
    return {d: {"session": d.isoformat(), "units_as_of": d.isoformat(), "meta": {},
                "bars": {s: dict(b[d]) for s, b in w.items() if d in b}} for d in dates}


def back(d: date, n: int) -> date:
    return cal.previous_sessions(d, n)[0]


def fwd(d: date, n: int) -> date:
    return cal.sessions_between(d + timedelta(days=1), d + timedelta(days=2 * n + 15))[n - 1]


class FakeFeed:
    """Vendor stand-in: bars of [start, end] with prices divided by later splits up to `end`
    (the observed yfinance convention); retrieved at end 22:00 UTC (units_as_of = end)."""

    def __init__(self, w: dict, splits: dict | None = None) -> None:
        self.w, self.splits, self.calls = w, splits or {}, []

    def fetch(self, symbols, start, end):
        self.calls.append((start, end))
        bars = {}
        for s in symbols:
            rows = {}
            for d, b in self.w.get(s, {}).items():
                if start <= d <= end:
                    k = D(1)
                    for t, r in self.splits.get(s, {}).items():
                        if d < t <= end:
                            k *= r
                    rows[d.isoformat()] = {**b, **{f: b[f] / k for f in ("open", "high", "low", "close")}}
            bars[s] = rows
        return {"request": {"symbols": list(symbols), "start": start.isoformat(), "end": end.isoformat(),
                            "auto_adjust": False, "actions": True},
                "retrieved_utc": f"{end.isoformat()}T22:00:00+00:00", "yfinance_version": "fake",
                "bars": bars}


def new_root() -> Path:
    root = TMP / uuid.uuid4().hex
    root.mkdir(parents=True)
    return root


def setup_root(w: dict, t0: date = T0, T: date | None = None, splits: dict | None = None) -> Path:
    """Warm-up: 30 sessions before t0 in one fetch, plus the init payload."""
    root = new_root()
    warm = cal.previous_sessions(t0, 30)
    raw = FakeFeed(w, splits).fetch(ALL, warm[0], warm[-1])
    for d in warm:
        feed.save_snapshot(root, feed.snapshot_for_session(raw, d))
    init = engine.make_init("test", t0, SYMS)
    if T is not None:
        init["T"] = T.isoformat()
    engine.save_init(root, init)
    return root


def state_at(prev: date, T: date | None = None) -> dict:
    """A payload as if `prev` had just been processed: default books, no orders."""
    st = engine.make_init("test", prev, SYMS)
    st["session"] = prev.isoformat()
    if T is not None:
        st["T"] = T.isoformat()
    for e in st["books"].values():
        e["orders"] = []
    return st


def new_book(key: str, buys=(), cash=None) -> Book:
    arm, case = key.split(":")
    b = Book(arm, case)
    b.withdraw()
    for sess, sym, n, px in buys:
        b.fill(sess, sym, "buy", n, D(px))
    if cash is not None:
        b.cash = D(cash)
    return b


def entry(sym: str, n: int | None, z: str | None) -> dict:
    return {"kind": "entry", "symbol": sym, "shares": n, "z": z}


def shares(payload: dict, key: str, sym: str) -> int:
    return sum(p["shares"] for p in payload["books"][key]["state"]["positions"] if p["symbol"] == sym)


def trades(payload: dict, key: str, session: date) -> list[dict]:
    return [t for t in payload["books"][key]["state"]["trades"] if t["session"] == session.isoformat()]


def incidents(payload: dict, kind: str) -> list[dict]:
    return [i for i in payload["incidents"] if i["kind"] == kind]


def session_files(root: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted((root / "sessions").iterdir())}


def data_files(root: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted((root / "data").iterdir())}


# Scripted week (S0..S5). AAA: S0 O100 L90 C90 (z = -4.156: entry, |z| >= 3 so sizing scale 1);
# S1 O91 L90.5 C90.5 (z = -2.811, held); S2 O90.5 H99 C99 (z = -0.133 in [-0.3, 0.5], PnL 8.8% > 1%:
# A profit-take exit); S3 flat 99; S4 O99 L85 C99 (B's P13 level 87.12 touched intraday); S5 flat 100.
# SPY: S0 O400 H401 C401, then flat 401. BBB/CCC alternate (z = +-0.975, never a signal).
WEEK = world(WARM[0], date(2027, 1, 29), {
    ("AAA", S[0]): bar("100", "100", "90", "90"),
    ("AAA", S[1]): bar("91", "91", "90.5", "90.5"),
    ("AAA", S[2]): bar("90.5", "99", "90.5", "99"),
    ("AAA", S[3]): bar("99"),
    ("AAA", S[4]): bar("99", "99", "85", "99"),
    ("AAA", S[5]): bar("100"),
    ("SPY", S[0]): bar("400", "401", "400", "401"),
    **{("SPY", d): bar("401") for d in S[1:]},
})


def expected_week(key: str) -> list[dict]:
    """Independent model of the scripted week (no Book/tax code).

    A/B: S0 sizing target = 90000 x 0.15 x 1 = 13500 -> floor(13500 / 90) = 150 shares; S1 buy at the
    S1 OPEN 91: basis p = 91(1 + c). Valuation: hold = n x close, C = hold x c,
    hypo = n(close(1 - c) - p), L = max(0, r(realized + hypo)), R = max(0, r x realized),
    B = cash + hold - C - L, NAV = B / 900.
    base_base: cash1 = 90000 - 150 x 91.091 = 76336.35. S1 (close 90.5): hypo < 0, L = 0,
    B = 76336.35 + 13575 - 13.575 = 89897.775. S2 (close 99): hypo = 150(98.901 - 91.091) = 1171.5,
    L = 0.37 x 1171.5 = 433.455, B = 76336.35 + 14850 - 14.85 - 433.455 = 90738.045.
    A S3: sells 150 at the S3 open 99 x 0.999 = 98.901 -> cash 91171.5, realized 1171.5,
    R = L = 433.455, B = 90738.045 (unchanged through S5).
    B S3 = S2 values; S4 intraday P13 trail stop at max(91 x 0.92, 99 x 0.88) = 87.12:
    proceeds 150 x 87.03288 = 13054.932, cash 89391.282, realized -608.718, R = L = 0, B = cash.
    C: S0 buy floor(90000 / 400.4) = 224 at the S0 open (base: cash 310.4; stress: 401 -> 224,
    cash 176); close 401 every session: base hypo = 224(400.599 - 400.4) = 44.576,
    L = 0.37 x 44.576 = 16.49312, B = 310.4 + 89824 - 89.824 - 16.49312 = 90028.08288.
    """
    arm, case = key.split(":")
    c, r = CASES[case].cost, CASES[case].st_rate
    zero = D(0)

    def val(cash, n, close, basis, realized):
        hold = n * close
        hypo = n * (close * (1 - c) - basis) if n else zero
        L = max(zero, r * (realized + hypo))
        B = cash + hold - hold * c - L
        return {"cash": cash, "shares": n, "R": max(zero, r * realized), "L": L, "B": B, "nav": B / D(900)}

    if arm == "C_spy":
        p = D(400) * (1 + c)
        n = int(D(90000) // p)
        return [val(D(90000) - n * p, n, D(401), p, zero)] * 6
    p = D(91) * (1 + c)
    cash1 = D(90000) - 150 * p
    out = [val(D(90000), 0, zero, zero, zero), val(cash1, 150, D("90.5"), p, zero),
           val(cash1, 150, D(99), p, zero)]
    if arm == "A_mr_proxy":
        px = D(99) * (1 - c)
        return out + [val(cash1 + 150 * px, 0, zero, zero, 150 * (px - p))] * 3
    px = D("87.12") * (1 - c)
    return out + [out[2]] + [val(cash1 + 150 * px, 0, zero, zero, 150 * (px - p))] * 2


class ScriptedWeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = setup_root(WEEK)
        cls.done = engine.run_until(cls.root, FakeFeed(WEEK), S[5])
        st = store_mod.SessionStore(cls.root)
        cls.p = [st.load(d) for d in S]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_scripted_week_exact_values(self):
        """All 12 books after each of the 6 sessions equal expected_week (see its docstring)."""
        self.assertEqual(self.done, S)
        for key in KEYS:
            exp = expected_week(key)
            sym = "SPY" if key.startswith("C_spy") else "AAA"
            for i, d in enumerate(S):
                v = self.p[i]["books"][key]["valuation"]
                with self.subTest(key=key, session=d):
                    for f in ("cash", "R", "L", "B", "nav"):
                        self.assertEqual(v[f], exp[i][f], f)
                    self.assertEqual(shares(self.p[i], key, sym), exp[i]["shares"])
        # spot values written out in expected_week's docstring (base_base)
        self.assertEqual(self.p[2]["books"]["A_mr_proxy:base_base"]["valuation"]["B"], D("90738.045"))
        self.assertEqual(self.p[4]["books"]["B_mr_proxy_p13:base_base"]["valuation"]["cash"], D("89391.282"))
        self.assertEqual(self.p[0]["books"]["C_spy:base_base"]["valuation"]["B"], D("90028.08288"))
        ev = self.p[4]["books"]["B_mr_proxy_p13:base_base"]["events"]
        self.assertEqual([(e["stage"], e["kind"], e["price"], e["reason"]) for e in ev],
                         [("intraday", "sell", D("87.12"), "stop_trail")])

    def test_fill_next_open_not_signal_close(self):
        """Signal at the S0 close (90) queues 150 shares; the fill is at the S1 OPEN 91, not 90."""
        for key in AB_KEYS:
            self.assertEqual(self.p[0]["books"][key]["orders"],
                             [entry("AAA", 150, repr(-4.1560470729681676))])
            self.assertEqual(trades(self.p[0], key, S[0]), [])
            c = CASES[key.split(":")[1]].cost
            t = trades(self.p[1], key, S[1])
            self.assertEqual([(x["side"], x["shares"], D(x["price"])) for x in t],
                             [("buy", "150", D(91) * (1 + c))])
            pos = self.p[1]["books"][key]["state"]["positions"][0]
            self.assertEqual(D(pos["ref"]), D(91))

    def test_cases_diverge_on_cash(self):
        """S1 cash: base 90000 - 150 x 91.091 = 76336.35, stress 90000 - 150 x 91.2275 = 76315.875
        (differ by 150 x 91 x 0.0015 = 20.475). S2 L: base 0.37 x 1171.5 = 433.455, adverse
        0.42 x 1171.5 = 492.03 with equal cash."""
        b = self.p[1]["books"]
        self.assertEqual(b["A_mr_proxy:base_base"]["valuation"]["cash"], D("76336.35"))
        self.assertEqual(b["A_mr_proxy:stress_base"]["valuation"]["cash"], D("76315.875"))
        b2 = self.p[2]["books"]
        self.assertEqual(b2["A_mr_proxy:base_adverse"]["valuation"]["cash"], D("76336.35"))
        self.assertEqual(b2["A_mr_proxy:base_base"]["valuation"]["L"], D("433.455"))
        self.assertEqual(b2["A_mr_proxy:base_adverse"]["valuation"]["L"], D("492.03"))

    def test_b_ignores_mr_signal_exit(self):
        """S2 close: A queues the profit-take exit (z -0.133, PnL 8.8%); B (P13 only) queues none
        and still holds 150 at the S3 close; A sold 150 at the S3 open 99 (reason signal)."""
        for case in CASES:
            self.assertEqual(self.p[2]["books"][f"A_mr_proxy:{case}"]["orders"],
                             [{"kind": "exit", "symbol": "AAA", "shares": 150, "z": repr(-0.13312848723211113)}])
            self.assertEqual(self.p[2]["books"][f"B_mr_proxy_p13:{case}"]["orders"], [])
            self.assertEqual(shares(self.p[3], f"B_mr_proxy_p13:{case}", "AAA"), 150)
            ev = self.p[3]["books"][f"A_mr_proxy:{case}"]["events"]
            self.assertEqual([(e["stage"], e["kind"], e["shares"], e["price"], e["reason"]) for e in ev],
                             [("open", "sell", 150, D(99), "signal")])

    def test_spy_bought_at_t0_open(self):
        """C buys 224 SPY at the t0 open 400 (not the close 401) in every case; A/B trade nothing at t0."""
        for key in C_KEYS:
            c = CASES[key.split(":")[1]].cost
            t = trades(self.p[0], key, S[0])
            self.assertEqual([(x["side"], x["shares"], D(x["price"])) for x in t],
                             [("buy", "224", D(400) * (1 + c))])
            self.assertEqual(self.p[0]["books"][key]["orders"], [])
        for key in AB_KEYS:
            self.assertEqual(trades(self.p[0], key, S[0]), [])
        self.assertEqual(self.p[0]["incidents"], [])


class OpenStageTests(unittest.TestCase):
    P = date(2027, 2, 1)

    def setUp(self):
        self.d = fwd(self.P, 1)

    def run_one(self, st, over):
        w = world(back(self.P, 30), self.P + timedelta(days=20), over)
        return engine.process_session(st, self.d, snaps_of(w, self.d))

    def test_split_before_stop_check(self):
        """BBB 2:1 split on d (prior close 50 or 51 -> /2 within 25% of the open 25.5: applied).
        B:base_base holds 10 @ ref 50: post-split 20 shares, ref 25, P13 level max(23, 22) = 23,
        low 24 -> no stop (the unsplit level 46 would have gap-stopped at the open). B:stress_base has
        a pending entry for 10 BBB: rescaled to 20 and filled at the open 25.5 (before any fill).
        After the close, hw = max(25, 25.5) = 25.5."""
        e = back(self.P, 5)
        st = state_at(self.P)
        st["books"]["B_mr_proxy_p13:base_base"]["state"] = new_book(
            "B_mr_proxy_p13:base_base", [(e, "BBB", 10, "50")]).to_dict()
        st["books"]["B_mr_proxy_p13:stress_base"]["orders"] = [entry("BBB", 10, "-2.0")]
        p = self.run_one(st, {("BBB", self.d): bar("25.5", "25.5", "24", "25.5", split="2")})
        pos = p["books"]["B_mr_proxy_p13:base_base"]["state"]["positions"]
        self.assertEqual([(x["shares"], D(x["ref"]), D(x["hw"])) for x in pos], [(20, D(25), D("25.5"))])
        self.assertEqual(trades(p, "B_mr_proxy_p13:base_base", self.d), [])
        bt = p["books"]["B_mr_proxy_p13:base_base"]["state"]["trades"]
        self.assertEqual((bt[0]["shares"], D(bt[0]["price"])), ("20", D("50.05") / 2))
        t = trades(p, "B_mr_proxy_p13:stress_base", self.d)
        self.assertEqual([(x["side"], x["shares"]) for x in t], [("buy", "20")])
        self.assertEqual(incidents(p, "split_check_failed"), [])

    def test_priority_and_shrink(self):
        """Entry cash 22522.5; CCC (z -3.0) fills 100 x 200.2 = 20020 first; BBB (z -2.0) gets the
        remaining 2502.5 -> floor(2502.5 / 50.05) = 50 of 100 requested. Cash ends at 0."""
        st = state_at(self.P)
        key = "A_mr_proxy:base_base"
        st["books"][key]["state"] = new_book(key, cash="22522.5").to_dict()
        st["books"][key]["orders"] = [entry("BBB", 100, "-2.0"), entry("CCC", 100, "-3.0")]
        p = self.run_one(st, {("BBB", self.d): bar("50"), ("CCC", self.d): bar("200")})
        ev = [(e["kind"], e["symbol"], e["shares"], e.get("requested")) for e in p["books"][key]["events"]]
        self.assertEqual(ev, [("buy", "CCC", 100, 100), ("buy", "BBB", 50, 100)])
        self.assertEqual(p["books"][key]["valuation"]["cash"], D(0))

    def test_gap_stop_funds_entry_touch_does_not(self):
        """Cash 0. AAA 100 @ ref 100 gaps to open 90 <= level 92: sold at 90 x 0.999 -> 8991.
        CCC entry 100 at open 200 (200.2 each): floor(8991 / 200.2) = 44 filled (8808.8).
        BBB 100 @ ref 50 touches its level 46 intraday (open 50, low 45): 100 x 45.954 = 4595.4 arrives
        after the open stage (with it the entry would have filled 67). Realized
        -1019 - 409.6 < 0 -> R = 0. End cash 8991 - 8808.8 + 4595.4 = 4777.6."""
        e = back(self.P, 5)
        key = "A_mr_proxy:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = new_book(key, [(e, "AAA", 100, "100"), (e, "BBB", 100, "50")],
                                             cash="0").to_dict()
        st["books"][key]["orders"] = [entry("CCC", 100, "-2.0")]
        p = self.run_one(st, {("AAA", self.d): bar("90"), ("BBB", self.d): bar("50", "50", "45", "50"),
                              ("CCC", self.d): bar("200")})
        ev = [(e["stage"], e["kind"], e["symbol"], e["shares"], e["price"]) for e in p["books"][key]["events"]]
        self.assertEqual(ev, [("open", "sell", "AAA", 100, D(90)), ("open", "buy", "CCC", 44, D(200)),
                              ("intraday", "sell", "BBB", 100, D(46))])
        self.assertEqual(p["books"][key]["valuation"]["cash"], D("4777.6"))
        self.assertEqual(p["books"][key]["valuation"]["R"], D(0))

    def test_missing_bar_order_unfilled_incident(self):
        """AAA and BBB have no bar on d. A:base_base's queued AAA entry is not filled (order_unfilled);
        its held 10 BBB are marked at the last stored close (stale_mark): holdings = 10 x close(P)."""
        e = back(self.P, 5)
        key = "A_mr_proxy:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = new_book(key, [(e, "BBB", 10, "50")]).to_dict()
        st["books"][key]["orders"] = [entry("AAA", 100, "-2.0")]
        w = world(back(self.P, 30), self.P + timedelta(days=20), {("AAA", self.d): None, ("BBB", self.d): None})
        p = engine.process_session(st, self.d, snaps_of(w, self.d))
        self.assertEqual(trades(p, key, self.d), [])
        self.assertEqual(p["books"][key]["valuation"]["holdings"], 10 * w["BBB"][self.P]["close"])
        self.assertEqual([(i["symbol"], i["books"]) for i in incidents(p, "order_unfilled")], [("AAA", [key])])
        self.assertEqual([(i["symbol"], i["books"]) for i in incidents(p, "stale_mark")], [("BBB", [key])])
        # R18: the data incident affects only the book holding (BBB) or ordering (AAA) the symbol
        self.assertEqual([(i["symbol"], i["books"]) for i in incidents(p, "missing_bar")],
                         [("AAA", [key]), ("BBB", [key])])
        for i in p["incidents"]:
            self.assertEqual(i["session"], self.d.isoformat())
            self.assertEqual(i["books"], [key])
        self.assertEqual(p["notes"], [])

    def test_gap_in_unheld_symbol_is_note_only(self):
        """R18: CCC has no bar on d1 and nobody holds or orders it: a non-invalidating data_gap note,
        no incident, no book marked. On d2 CCC crashes to 150 (would be a z <= -1.5 signal) but its
        25-session window still has the d1 hole: no CCC entry in any A/B book, another data_gap note
        (cause history_gap). AAA's normal signal on d2 still queues entries (positive control)."""
        d1, d2 = fwd(self.P, 1), fwd(self.P, 2)
        w = world(back(self.P, 30), self.P + timedelta(days=20),
                  {("CCC", d1): None, ("CCC", d2): bar("150"), ("AAA", d2): bar("90")})
        sn = snaps_of(w, d2)
        p1 = engine.process_session(state_at(self.P), d1, sn)
        self.assertEqual(p1["incidents"], [])
        self.assertEqual(p1["notes"], [{"session": d1.isoformat(), "symbol": "CCC", "kind": "data_gap",
                                        "cause": "missing_bar"}])
        p2 = engine.process_session(p1, d2, sn)
        self.assertEqual(p2["incidents"], [])
        self.assertEqual([(n["symbol"], n["cause"]) for n in p2["notes"]], [("CCC", "history_gap")])
        for key in AB_KEYS:
            self.assertEqual([o["symbol"] for o in p2["books"][key]["orders"]], ["AAA"])

    def test_entry_sizing_ignores_receivables(self):
        """R16: A:base_base holds 100 CCC (bought at 200.2: cash 69980) with a 2000 dividend receivable.
        d: AAA close 90 (z <= -3: scale 1), CCC close 200. total = cash + holdings = 69980 + 20000 =
        89980 (receivable excluded) -> target 13497; entry cash = 69980 - R (0.37 x 2000 = 740,
        non-qualified) = 69240, cap 65778 -> floor(13497 / 90) = 149 (with the receivable: 153)."""
        key = "A_mr_proxy:base_base"
        b = new_book(key, [(back(self.P, 5), "CCC", 100, "200")])
        b.dividend_ex(back(self.P, 2), "CCC", D(20), fwd(self.P, 20))
        st = state_at(self.P)
        st["books"][key]["state"] = b.to_dict()
        p = self.run_one(st, {("AAA", self.d): bar("90"), ("CCC", self.d): bar("200")})
        v = p["books"][key]["valuation"]
        self.assertEqual((v["cash"], v["receivables"], v["holdings"], v["R"]),
                         (D(69980), D(2000), D(20000), D(740)))
        self.assertEqual([(o["symbol"], o["shares"]) for o in p["books"][key]["orders"]], [("AAA", 149)])

    def test_stopped_book_liquidates_then_idles(self):
        """C:base_base holds 224 SPY (cash 310.4). d1 close 300: B = 310.4 + 67200 - 67.2 - 0 = 67443.2,
        NAV 74.94 -> DD_B 0.25 > 0.20: stopped, liquidate 224 queued. d2: sold at the open 310 ->
        cash 310.4 + 224 x 309.69 = 69680.96; nothing queued afterwards (d3 SPY dividend: not held).
        A:base_base (stopped flag set) queues nothing on the d2 AAA signal (close 90, z about -4);
        A:base_adverse (not stopped) does queue the entry."""
        d1, d2, d3 = fwd(self.P, 1), fwd(self.P, 2), fwd(self.P, 3)
        e = back(self.P, 5)
        st = state_at(self.P)
        st["books"]["C_spy:base_base"]["state"] = new_book("C_spy:base_base", [(e, "SPY", 224, "400")]).to_dict()
        st["books"]["A_mr_proxy:base_base"]["state"]["stopped"] = True
        w = world(back(self.P, 30), self.P + timedelta(days=20), {
            ("SPY", d1): bar("400", "400", "300", "300"), ("SPY", d2): bar("310"),
            ("SPY", d3): bar("310", div="1"), ("AAA", d2): bar("90")})
        sn = snaps_of(w, d3)
        p1 = engine.process_session(st, d1, sn)
        c1 = p1["books"]["C_spy:base_base"]
        self.assertEqual(c1["valuation"]["B"], D("67443.2"))
        self.assertTrue(c1["valuation"]["stopped"])
        self.assertEqual(c1["orders"], [{"kind": "liquidate", "symbol": "SPY", "shares": 224, "z": None}])
        p2 = engine.process_session(p1, d2, sn)
        c2 = p2["books"]["C_spy:base_base"]
        self.assertEqual(c2["valuation"]["cash"], D("69680.96"))
        self.assertEqual(c2["orders"], [])
        self.assertEqual(p2["books"]["A_mr_proxy:base_base"]["orders"], [])
        self.assertEqual([o["symbol"] for o in p2["books"]["A_mr_proxy:base_adverse"]["orders"]], ["AAA"])
        p3 = engine.process_session(p2, d3, sn)
        c3 = p3["books"]["C_spy:base_base"]
        self.assertEqual((c3["valuation"]["cash"], c3["valuation"]["receivables"], c3["orders"]),
                         (D("69680.96"), D(0), []))

    def test_c_reinvests_received_dividend(self):
        """C:base_base holds 224 SPY (cash 310.4) and a receivable of 224 x 2 = 448 due at d (ex-date
        29 sessions before P, shares bought 60 sessions before that). d: cash 758.4, order "SPY with all
        entry cash" queued. d+1 open 400: R = qualified 0.20 x 448 = 89.6 (held > 61 days in the
        window), entry cash 668.8 -> floor(668.8 / 400.4) = 1 share; cash 758.4 - 400.4 = 358."""
        d1, d2 = fwd(self.P, 1), fwd(self.P, 2)
        ex = back(self.P, 29)
        key = "C_spy:base_base"
        b = new_book(key, [(back(ex, 60), "SPY", 224, "400")])
        b.dividend_ex(ex, "SPY", D(2), d1)
        st = state_at(self.P)
        st["books"][key]["state"] = b.to_dict()
        w = world(back(self.P, 30), self.P + timedelta(days=20))
        sn = snaps_of(w, d2)
        p1 = engine.process_session(st, d1, sn)
        self.assertEqual(p1["books"][key]["valuation"]["cash"], D("758.4"))
        self.assertEqual(p1["books"][key]["orders"], [entry("SPY", None, None)])
        p2 = engine.process_session(p1, d2, sn)
        ev = [(e["kind"], e["shares"], e["price"]) for e in p2["books"][key]["events"]]
        self.assertEqual(ev, [("buy", 1, D(400))])
        self.assertEqual(p2["books"][key]["valuation"]["cash"], D(358))
        self.assertEqual(p2["books"][key]["orders"], [])

    def test_unresolved_split_freezes_until_applied(self):
        """R23: B:base_base holds 10 BBB @ ref 50 (level 46). d: BBB records a 2:1 split but opens at 10
        (prior close 50 / 2 = 25 vs 10: cross-check fails) -> split not applied, position frozen: no
        stop (the open 10 is far below 46), marked at the last good close 50 (holdings 500),
        incidents split_check_failed + frozen on that book only. d2: usable bar O25 L25 C25.5 and
        50 / 2 = 25 agrees with the open -> the pending 2:1 is applied at d2's open (20 shares,
        ref 25, level 23, no stop), hw = 25.5 after the close, holdings 20 x 25.5 = 510, no freeze."""
        d, d2 = fwd(self.P, 1), fwd(self.P, 2)
        key = "B_mr_proxy_p13:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = new_book(key, [(back(self.P, 5), "BBB", 10, "50")]).to_dict()
        w = world(back(self.P, 30), self.P + timedelta(days=20), {
            ("BBB", d): bar("10", split="2"), ("BBB", d2): bar("25", "25.5", "25", "25.5")})
        sn = snaps_of(w, d2)
        p1 = engine.process_session(st, d, sn)
        self.assertEqual(trades(p1, key, d), [])
        self.assertEqual(shares(p1, key, "BBB"), 10)
        self.assertEqual(p1["books"][key]["valuation"]["holdings"], D(500))
        for kind in ("split_check_failed", "frozen"):
            self.assertEqual([(i["symbol"], i["books"]) for i in incidents(p1, kind)], [("BBB", [key])])
        p2 = engine.process_session(p1, d2, sn)
        pos = p2["books"][key]["state"]["positions"]
        self.assertEqual([(x["shares"], D(x["ref"]), D(x["hw"])) for x in pos], [(20, D(25), D("25.5"))])
        self.assertEqual(trades(p2, key, d2), [])
        self.assertEqual(p2["books"][key]["valuation"]["holdings"], D(510))
        self.assertEqual(incidents(p2, "frozen"), [])

    def test_split_crosscheck_snapshot_is_hashed(self):
        """Minor 4: BBB has no bars for the 25 sessions before d (last bar at back(d, 26)); its 2:1 split
        at d is cross-checked against that old close (50 / 2 = 25 vs open 25.5: applied), so that
        snapshot is consumed and must appear in the session's snapshot hashes."""
        d = fwd(self.P, 1)
        old = back(d, 26)
        over = {("BBB", x): None for x in cal.sessions_between(old + timedelta(days=1), self.P)}
        over[("BBB", old)] = bar("50")
        over[("BBB", d)] = bar("25.5", split="2")
        w = world(back(self.P, 30), self.P + timedelta(days=20), over)
        p = engine.process_session(state_at(self.P), d, snaps_of(w, d))
        self.assertLess(old, cal.previous_sessions(d, 24)[0])
        self.assertIn(old.isoformat(), p["snapshots"])
        window = cal.previous_sessions(d, 24) + [d]
        self.assertEqual(sorted(p["snapshots"]), sorted([old.isoformat()] + [x.isoformat() for x in window]))
        self.assertEqual(incidents(p, "split_check_failed"), [])

    def test_rejects_skipped_session(self):
        st = state_at(self.P)
        w = world(back(self.P, 30), self.P + timedelta(days=20))
        with self.assertRaises(ValueError):
            engine.process_session(st, fwd(self.P, 2), snaps_of(w, fwd(self.P, 2)))


class TerminalTests(unittest.TestCase):
    def test_terminal_session(self):
        """T = S1, so S0 = T-1: the AAA signal (z -4.156) queues NO entry. T: C base sells 224 SPY at the
        close 420 x 0.999 = 419.58 (kind final): proceeds 93985.92; realized 224 x 19.18 = 4296.32;
        tax 0.37 x 4296.32 = 1589.6384 paid; cash_after = 310.4 + 93985.92 - 1589.6384 = 92706.6816
        = B_T (310.4 + 94080 - 94.08 - 1589.6384); FINAL = 102706.6816. Nothing queued at T;
        run_until past T processes nothing further."""
        w = copy.deepcopy(WEEK)
        w["SPY"][S[0]] = bar("400")
        w["SPY"][S[1]] = bar("400", "420", "400", "420")
        root = setup_root(w, T=S[1])
        try:
            self.assertEqual(engine.run_until(root, FakeFeed(w), S[1]), [S[0], S[1]])
            st = store_mod.SessionStore(root)
            p0, p1 = st.load(S[0]), st.load(S[1])
            for key in AB_KEYS:
                self.assertEqual(p0["books"][key]["orders"], [])
            for key in KEYS:
                self.assertEqual(p1["books"][key]["orders"], [])
                self.assertTrue(p1["books"][key]["final"]["reconciled"])
            c = p1["books"]["C_spy:base_base"]
            self.assertEqual([(t["side"], t["shares"], D(t["price"]), t["kind"]) for t in trades(p1, "C_spy:base_base", S[1])],
                             [("sell", "224", D("419.58"), "final")])
            f = c["final"]
            self.assertEqual((f["tax_paid"], f["cash_after"], f["receivables"], f["B_T"], f["final"]),
                             (D("1589.6384"), D("92706.6816"), D(0), D("92706.6816"), D("102706.6816")))
            self.assertEqual(c["state"]["positions"], [])
            self.assertEqual(engine.run_until(root, FakeFeed(w), S[5]), [])
            self.assertEqual(sorted(session_files(root)), [f"{S[0]}.json", f"{S[1]}.json"])
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_near_terminal_dividend(self):
        """T = 2027-03-31; state at T-3. C:base_base holds 100 SPY bought at T-10 (400.4; cash 49960);
        SPY ex-dividend 2 at T-2 -> receivable 200 due 30 sessions later (after T). At T: sold at
        399.6 (realized -80); the dividend shares were held < 61 days -> non-qualified 0.37 x 200 = 74;
        tax = max(0, 0.37 x -80) + 74 = 74 (ruling R37: the loss does not offset dividend tax).
        cash_after = 49960 + 39960 - 74 = 89846; + 200 = 90046 = B_T (49960 + 200 + 40000 - 40 - 74);
        FINAL = 100046.
        C:base_adverse is stopped, holds nothing, and carries an earlier receivable of 100 (ex T-25,
        bought T-85 sessions, sold at T-3 at 401: realized 100 x (400.599 - 400.4) = 19.9; held > 61
        days in the window -> qualified 0.25 x 100 = 25): tax 0.42 x 19.9 + 25 = 33.358 paid at T;
        cash_after = 90019.9 - 33.358 = 89986.542; + 100 = 90086.542 = B_T; FINAL = 100086.542."""
        T = date(2027, 3, 31)
        s3, s2, s1 = back(T, 3), back(T, 2), back(T, 1)
        st = state_at(s3, T=T)
        st["books"]["C_spy:base_base"]["state"] = new_book("C_spy:base_base", [(back(T, 10), "SPY", 100, "400")]).to_dict()
        ex = back(T, 25)
        b = new_book("C_spy:base_adverse", [(back(ex, 60), "SPY", 100, "400")])
        b.dividend_ex(ex, "SPY", D(1), fwd(ex, 30))
        b.fill(s3, "SPY", "sell", 100, D(401))
        b.stopped = True
        st["books"]["C_spy:base_adverse"]["state"] = b.to_dict()
        w = world(back(s3, 30), T + timedelta(days=5), {("SPY", s2): bar("400", div="2")})
        sn = snaps_of(w, T)
        p = st
        for d in (s2, s1, T):
            p = engine.process_session(p, d, sn)
        f = p["books"]["C_spy:base_base"]["final"]
        self.assertEqual((f["tax_paid"], f["cash_after"], f["receivables"], f["B_T"], f["final"]),
                         (D(74), D(89846), D(200), D(90046), D(100046)))
        self.assertTrue(f["reconciled"])
        g = p["books"]["C_spy:base_adverse"]["final"]
        self.assertEqual((g["tax_paid"], g["cash_after"], g["receivables"], g["B_T"], g["final"]),
                         (D("33.358"), D("89986.542"), D(100), D("90086.542"), D("100086.542")))
        self.assertTrue(g["reconciled"])
        self.assertEqual(g["cash_after"] + g["receivables"], g["B_T"])


    def test_ab_position_sold_at_t_close(self):
        """Minor 5a: A:base_base holds 100 AAA (basis 100.1) and 100 BBB (basis 50.05), cash 74985, into
        T. T closes AAA 110, BBB 48 (no stops: levels 92 / 46). Close stage, kind "final" (never
        wash-tested), at close x 0.999: AAA 10989, BBB 4795.2; realized 979 - 209.8 = 769.2 (ST);
        tax 0.37 x 769.2 = 284.604 paid. cash_after = 74985 + 10989 + 4795.2 - 284.604 = 90484.596
        = B_T (74985 + 15800 - 15.8 - 284.604); FINAL 100484.596."""
        T = date(2027, 3, 31)
        prev = back(T, 1)
        key = "A_mr_proxy:base_base"
        st = state_at(prev, T=T)
        st["books"][key]["state"] = new_book(key, [(back(T, 10), "AAA", 100, "100"),
                                                   (back(T, 10), "BBB", 100, "50")]).to_dict()
        w = world(back(prev, 30), T + timedelta(days=5), {("AAA", T): bar("110"), ("BBB", T): bar("48")})
        p = engine.process_session(st, T, snaps_of(w, T))
        t = trades(p, key, T)
        self.assertEqual([(x["symbol"], x["side"], x["shares"], D(x["price"]), x["kind"]) for x in t],
                         [("AAA", "sell", "100", D("109.89"), "final"), ("BBB", "sell", "100", D("47.952"), "final")])
        f = p["books"][key]["final"]
        self.assertEqual((f["tax_paid"], f["cash_after"], f["receivables"], f["B_T"], f["final"]),
                         (D("284.604"), D("90484.596"), D(0), D("90484.596"), D("100484.596")))
        self.assertTrue(f["reconciled"])
        self.assertEqual(p["books"][key]["state"]["positions"], [])


class MutationKillTests(unittest.TestCase):
    """Targeted semantic mutants that survived the earlier tests (task 7): session shifts."""

    def test_entries_still_queued_at_t_minus_2(self):
        """T = S2, so S0 = T-2: the AAA signal (z -4.156) still queues the 150-share entry in every
        A/B book (only T-1's close queues none)."""
        root = setup_root(WEEK, T=S[2])
        try:
            engine.run_until(root, FakeFeed(WEEK), S[0])
            p0 = store_mod.SessionStore(root).load(S[0])
            for key in AB_KEYS:
                self.assertEqual([(o["kind"], o["symbol"], o["shares"]) for o in p0["books"][key]["orders"]],
                                 [("entry", "AAA", 150)], key)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_no_stop_in_the_entry_session(self):
        """AAA is bought at S1's open 91; S1's low 80 is below the hard level 91 x 0.92 = 83.72, but a
        position is never stopped in its entry session: every A/B book still holds 150 at S1's close."""
        w = copy.deepcopy(WEEK)
        w["AAA"][S[1]] = bar("91", "91", "80", "90.5")
        root = setup_root(w)
        try:
            engine.run_until(root, FakeFeed(w), S[1])
            p1 = store_mod.SessionStore(root).load(S[1])
            for key in AB_KEYS:
                self.assertEqual(shares(p1, key, "AAA"), 150, key)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_dividend_cash_due_30_sessions_after_ex(self):
        """SPY ex-dividend 0.5 (below one dollar) at S1: every C book records it, due exactly 30 sessions later."""
        w = copy.deepcopy(WEEK)
        w["SPY"][S[1]] = bar("401", div="0.5")
        root = setup_root(w)
        try:
            engine.run_until(root, FakeFeed(w), S[1])
            p1 = store_mod.SessionStore(root).load(S[1])
            due = fwd(S[1], 30).isoformat()
            for key in C_KEYS:
                ev = [e for e in p1["books"][key]["events"] if e["kind"] == "dividend_ex"]
                self.assertEqual([e["due"] for e in ev], [due], key)
                self.assertEqual([r["due"] for r in p1["books"][key]["state"]["receivables"]], [due], key)
        finally:
            shutil.rmtree(root, ignore_errors=True)


def held(key: str, buys, hw=None, peak=None, cash=None) -> dict:
    """A book state dict holding `buys` (session, sym, n, price), optionally with hw / peak_pnl set.
    With `cash`, the running maxima restart at that cash (so a small book is not drawdown-stopped)."""
    b = new_book(key, buys, cash)
    if cash is not None:
        b.max_b, b.max_nav = D(cash), D(cash) / b.units
    for p in b.positions.values():
        if hw is not None:
            p.hw = D(hw)
        if peak is not None:
            p.peak_pnl = D(peak)
    return b.to_dict()


class EngineMutationKills(unittest.TestCase):
    """Cosmic Ray survivors of engine.py (task 7): each test pins one decision the earlier tests left
    open. P = 2027-02-01 (Mon), d = P + 1 session; baseline world from 30 sessions before P."""
    P = date(2027, 2, 1)

    def setUp(self):
        self.d = fwd(self.P, 1)
        self.e = back(self.P, 5)

    def world(self, over=None, start=None):
        return world(start or back(self.P, 30), self.P + timedelta(days=20), over)

    def run_d(self, st, over=None, start=None):
        w = self.world(over, start)
        return engine.process_session(st, self.d, snaps_of(w, self.d))

    @staticmethod
    def causes(p):
        return [(n["symbol"], n["cause"]) for n in p["notes"]]

    def test_arm_levels_and_stop_labels(self):
        """5 sh, ref 100, hw 110, peak 50 (< 100): A = hard 92 ("stop_hard"); B = P13 trail 110 x 0.88
        = 96.8 ("stop_trail"); C has no stop. 10 sh, peak 200: A trails at 100 + 0.9 x 200 / 10 = 118."""
        pos = Position("AAA", 5, D(100), D(110), D(50), self.e)
        self.assertEqual(engine._level("A_mr_proxy", pos), (D(92), "stop_hard"))
        self.assertEqual(engine._level("B_mr_proxy_p13", pos), (D("96.8"), "stop_trail"))
        self.assertIsNone(engine._level("C_spy", pos))
        self.assertEqual(engine._level("A_mr_proxy", Position("AAA", 10, D(100), D(120), D(200), self.e)),
                         (D(118), "stop_trail"))

    def test_arm_a_does_not_use_the_p13_trail(self):
        """A and B hold 5 AAA (ref 100, hw 110, peak 50). d: O99 L95 C97. B's P13 level 96.8 is
        touched intraday (sold at 96.8); A's level is the hard 92: still holds 5."""
        st = state_at(self.P)
        for key in ("A_mr_proxy:base_base", "B_mr_proxy_p13:base_base"):
            st["books"][key]["state"] = held(key, [(self.e, "AAA", 5, "100")], hw="110", peak="50")
        p = self.run_d(st, {("AAA", self.d): bar("99", "99", "95", "97")})
        self.assertEqual(shares(p, "A_mr_proxy:base_base", "AAA"), 5)
        self.assertEqual([(t["side"], D(t["price"])) for t in trades(p, "B_mr_proxy_p13:base_base", self.d)],
                         [("sell", D("96.8") * D("0.999"))])

    def test_open_equal_to_level_is_a_gap_stop(self):
        """B holds 10 AAA, ref = hw = 100: level 92. d opens exactly at 92 -> sold in the OPEN stage."""
        key = "B_mr_proxy_p13:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100")])
        p = self.run_d(st, {("AAA", self.d): bar("92", "92", "90", "91")})
        ev = [(x["stage"], x["kind"], x["price"], x["reason"]) for x in p["books"][key]["events"]]
        self.assertEqual(ev, [("open", "sell", D(92), "stop_hard")])

    def test_entry_z_at_threshold_and_share_count_boundaries(self):
        """z exactly -1.5 (= MR_BUY_Z) still signals (scale 0.5). A:stress_base cash 1400: target
        1400 x 0.15 x 0.5 = 105 -> AAA (close 100) 1 share, BBB (50) 2, CCC (200) 0 -> not queued."""
        key = "A_mr_proxy:stress_base"
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [], cash="1400")
        st["books"]["A_mr_proxy:base_adverse"]["state"] = held("A_mr_proxy:base_adverse", [(self.e, "AAA", 10, "100")])
        over = {("AAA", self.d): bar("100"), ("BBB", self.d): bar("50"), ("CCC", self.d): bar("200")}
        with mock.patch("paper_trial.signals.zscore", return_value=(-1.5, 0.0)):
            p = self.run_d(st, over)
        self.assertEqual([(o["symbol"], o["shares"]) for o in p["books"][key]["orders"]], [("AAA", 1), ("BBB", 2)])
        self.assertEqual([o["symbol"] for o in p["books"]["A_mr_proxy:base_base"]["orders"]], ["AAA", "BBB", "CCC"])
        # held AAA is skipped, the later symbols are still considered
        self.assertEqual([o["symbol"] for o in p["books"]["A_mr_proxy:base_adverse"]["orders"]], ["BBB", "CCC"])

    def test_arm_a_profit_take_needs_more_than_one_percent(self):
        """z 0.0 is in the profit-take band; A holds 10 AAA at ref 100. Close 100.5 (+0.5%) or 98: no
        exit; close 102 (+2%): exit order for 10. B never takes profit."""
        for close, want in (("100.5", []), ("98", []), ("102", [("exit", "AAA", 10)])):
            with self.subTest(close=close):
                st = state_at(self.P)
                for key in ("A_mr_proxy:base_base", "B_mr_proxy_p13:base_base"):
                    st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100")])
                with mock.patch("paper_trial.signals.zscore", return_value=(0.0, 0.0)):
                    p = self.run_d(st, {("AAA", self.d): bar(close)})
                got = [(o["kind"], o["symbol"], o["shares"]) for o in p["books"]["A_mr_proxy:base_base"]["orders"]]
                self.assertEqual(got, want)
                self.assertEqual(p["books"]["B_mr_proxy_p13:base_base"]["orders"], [])

    def test_c_rederives_only_when_one_share_is_affordable(self):
        """SPY close 400. Flat C books: cash 400.4 = 400 x 1.001 (base) -> SPY entry queued; 400.39
        (base cost) or 400.99 < 401 (stress cost) -> nothing. C:stress_adverse holds 100 SPY and
        collects a 0.50 receivable at d -> reinvest order although not flat."""
        st = state_at(self.P)
        for key, cash in (("C_spy:base_base", "400.4"), ("C_spy:base_adverse", "400.39"),
                          ("C_spy:stress_base", "400.99")):
            st["books"][key]["state"] = held(key, [], cash=cash)
        key = "C_spy:stress_adverse"
        b = new_book(key, [(back(self.P, 40), "SPY", 100, "400")])
        b.dividend_ex(back(self.P, 10), "SPY", D("0.005"), self.d)
        st["books"][key]["state"] = b.to_dict()
        p = self.run_d(st)
        self.assertEqual(p["books"]["C_spy:base_base"]["orders"], [entry("SPY", None, None)])
        self.assertEqual(p["books"]["C_spy:base_adverse"]["orders"], [])
        self.assertEqual(p["books"]["C_spy:stress_base"]["orders"], [])
        self.assertEqual([e["amount"] for e in p["books"][key]["events"] if e["kind"] == "dividend_cash"], [D("0.5")])
        self.assertEqual(p["books"][key]["orders"], [entry("SPY", None, None)])

    def test_c_entry_shares_include_the_cost(self):
        """C:base_base, cash 800.5, queued "SPY with all entry cash"; open 400: floor(800.5 / 400.4) = 1
        requested and bought (without the cost it would be 2)."""
        key = "C_spy:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [], cash="800.5")
        st["books"][key]["orders"] = [entry("SPY", None, None)]
        p = self.run_d(st)
        ev = [(x["kind"], x["shares"], x["requested"], x["price"]) for x in p["books"][key]["events"]]
        self.assertEqual(ev, [("buy", 1, 1, D(400))])

    def test_window_and_consumed_snapshots(self):
        """The z window is the 25 sessions ending d: the payload hashes exactly those snapshots. CCC
        missing at the window's first session -> history_gap; missing one session earlier -> no note."""
        p = self.run_d(state_at(self.P))
        window = cal.previous_sessions(self.d, 24) + [self.d]
        self.assertEqual(p["format"], 1)
        self.assertEqual(sorted(p["snapshots"]), [x.isoformat() for x in window])
        self.assertEqual(self.causes(self.run_d(state_at(self.P), {("CCC", window[0]): None})), [("CCC", "history_gap")])
        self.assertEqual(self.causes(self.run_d(state_at(self.P), {("CCC", back(self.d, 25)): None})), [])

    def test_stale_mark_uses_the_last_stored_close_outside_the_window(self):
        """A holds 10 AAA. AAA's last bar is 31 sessions before d (close 97); none since. d: AAA frozen
        at 97 with ratio 1, holdings 970, and that old snapshot is among the hashed ones."""
        key = "A_mr_proxy:base_base"
        start = back(self.P, 35)
        last = back(self.d, 31)
        over = {("AAA", last): bar("97")}
        for x in cal.sessions_between(fwd(last, 1), self.d):
            over[("AAA", x)] = None
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [(back(self.P, 40), "AAA", 10, "100")])
        p = self.run_d(st, over, start)
        f = p["books"][key]["frozen"]["AAA"]
        self.assertEqual((D(f["last_close"]), D(f["ratio"])), (D(97), D(1)))
        self.assertEqual(p["books"][key]["valuation"]["holdings"], D(970))
        self.assertIn(last.isoformat(), p["snapshots"])
        self.assertNotIn(back(self.d, 32).isoformat(), p["snapshots"])

    def test_split_crosscheck_uses_the_previous_stored_close(self):
        """AAA closes 300 everywhere except P (100); d records 2:1 and opens 50 = 100 / 2: verified,
        no note (other sessions, including the later stored d+1 at 999, would fail the check), and only
        P beyond the window is hashed (P is inside it). A 1:2 reverse split opening 100 (expect 200)
        fails the check."""
        base = {("AAA", x): bar("300") for x in cal.sessions_between(back(self.P, 30), fwd(self.P, 2))}
        base[("AAA", self.P)] = bar("100")
        base[("AAA", fwd(self.P, 2))] = bar("999")
        window = cal.previous_sessions(self.d, 24) + [self.d]
        for split, opn, want in (("2", "50", []), ("0.5", "100", [("AAA", "split_check_failed")])):
            with self.subTest(split=split):
                w = self.world({**base, ("AAA", self.d): bar(opn, split=split)})
                p = engine.process_session(state_at(self.P), self.d, snaps_of(w, fwd(self.P, 2)))
                self.assertEqual(self.causes(p), want)
                self.assertEqual(sorted(p["snapshots"]), [x.isoformat() for x in window])

    def test_reverse_split_applied_to_holdings(self):
        """B holds 10 AAA @ 100; d records 1:2 and opens 200 (P close 100 x 2): 5 shares, ref 200."""
        key = "B_mr_proxy_p13:base_base"
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100")])
        p = self.run_d(st, {("AAA", self.P): bar("100"), ("AAA", self.d): bar("200", split="0.5")})
        pos = p["books"][key]["state"]["positions"]
        self.assertEqual([(x["shares"], D(x["ref"])) for x in pos], [(5, D(200))])
        self.assertEqual([e["ratio"] for e in p["books"][key]["events"] if e["kind"] == "split"], [D("0.5")])
        self.assertEqual(trades(p, key, self.d), [])

    def test_frozen_symbols_each_freeze_and_recover_without_a_split(self):
        """A holds 10 AAA and 10 BBB. d: both bars missing -> both frozen (ratio 1). d2: AAA still
        missing, BBB back -> only AAA frozen; BBB keeps 10 shares (no split applied)."""
        key = "A_mr_proxy:base_base"
        d2 = fwd(self.P, 2)
        st = state_at(self.P)
        st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100"), (self.e, "BBB", 10, "50")])
        w = self.world({("AAA", self.d): None, ("BBB", self.d): None, ("AAA", d2): None})
        sn = snaps_of(w, d2)
        p1 = engine.process_session(st, self.d, sn)
        self.assertEqual({s: D(f["ratio"]) for s, f in p1["books"][key]["frozen"].items()}, {"AAA": D(1), "BBB": D(1)})
        p2 = engine.process_session(p1, d2, sn)
        self.assertEqual(sorted(p2["books"][key]["frozen"]), ["AAA"])
        self.assertEqual((shares(p2, key, "AAA"), shares(p2, key, "BBB")), (10, 10))
        self.assertEqual([e for e in p2["books"][key]["events"] if e["kind"] == "split"], [])

    def test_exposure_matches_the_symbol_exactly(self):
        """BBB has no bar at d. Books hold or order only AAA or CCC -> BBB is a data_gap note, no incident."""
        st = state_at(self.P)
        st["books"]["A_mr_proxy:base_base"]["state"] = held("A_mr_proxy:base_base", [(self.e, "AAA", 10, "100")])
        st["books"]["B_mr_proxy_p13:base_base"]["state"] = held("B_mr_proxy_p13:base_base", [(self.e, "CCC", 10, "200")])
        st["books"]["A_mr_proxy:stress_base"]["orders"] = [entry("AAA", 1, "-2.0")]
        st["books"]["B_mr_proxy_p13:stress_base"]["orders"] = [entry("CCC", 1, "-2.0")]
        p = self.run_d(st, {("BBB", self.d): None})
        self.assertEqual(p["incidents"], [])
        self.assertEqual(self.causes(p), [("BBB", "missing_bar")])

    def test_split_rescales_only_that_symbols_orders(self):
        """A:base_base has entries for 10 AAA, 10 BBB (symbol string built at runtime), 10 CCC; BBB
        records 2:1 at d (P close 50, open 25): fills AAA 10, BBB 20, CCC 10."""
        key = "A_mr_proxy:base_base"
        st = state_at(self.P)
        st["books"][key]["orders"] = [entry("AAA", 10, "-2.0"), entry("".join(["B", "BB"]), 10, "-1.9"),
                                      entry("CCC", 10, "-1.8")]
        p = self.run_d(st, {("BBB", self.P): bar("50"), ("BBB", self.d): bar("25", split="2")})
        self.assertEqual([(t["symbol"], t["shares"]) for t in trades(p, key, self.d)],
                         [("AAA", "10"), ("BBB", "20"), ("CCC", "10")])

    def test_units_gap_when_the_next_stored_session_lacks_the_symbol(self):
        """d's snapshot is in units as of d+1 and d+1's snapshot has no AAA -> units_gap at d."""
        d1 = fwd(self.P, 2)
        sn = snaps_of(self.world(), d1)
        sn[self.d]["units_as_of"] = d1.isoformat()
        del sn[d1]["bars"]["AAA"]
        p = engine.process_session(state_at(self.P), self.d, sn)
        self.assertEqual(self.causes(p), [("AAA", "units_gap")])

    def test_process_session_rejects_out_of_order_sessions(self):
        sn = snaps_of(self.world(), fwd(self.P, 2))
        with self.assertRaises(ValueError):
            engine.process_session(state_at(self.P, T=self.P), self.d, sn)  # past T
        with self.assertRaises(ValueError):
            engine.process_session(state_at(self.P), self.P, sn)  # already processed

    def test_make_init_rejects_spy_and_an_empty_universe(self):
        for universe in (["AAA", "SPY"], []):
            with self.subTest(universe=universe), self.assertRaises(ValueError):
                engine.make_init("t", T0, universe)

    def test_overlap_check_reports_every_symbol_and_counts_only_splits(self):
        """Stored P (units P): AAA 100, BBB 50. Refetch at d+1: AAA missing at P; BBB at P 60 ->
        mismatch (both reported). BBB rescaled by a 2:1 (or 1:2) at d+1 -> 25 (or 100) is consistent."""
        k, d1 = self.P.isoformat(), fwd(self.P, 2)
        old = {"units_as_of": k, "bars": {"AAA": bar("100"), "BBB": bar("50")}}
        raw = {"retrieved_utc": f"{d1.isoformat()}T22:00:00+00:00", "bars": {"AAA": {}, "BBB": {k: bar("60")}}}
        c = engine._overlap_check(old, raw, self.P, ["AAA", "BBB"])
        self.assertEqual((c["missing"], c["mismatch"]), (["AAA"], ["BBB"]))
        for ratio, close in (("2", "25"), ("0.5", "100")):
            with self.subTest(ratio=ratio):
                raw = {"retrieved_utc": f"{d1.isoformat()}T22:00:00+00:00",
                       "bars": {"BBB": {k: bar(close), d1.isoformat(): bar(close, split=ratio)}}}
                c = engine._overlap_check(old, raw, self.P, ["BBB"])
                self.assertEqual((c["missing"], c["mismatch"]), ([], []))

    def test_overlap_check_stored_on_the_first_new_snapshot(self):
        root = setup_root(WEEK)
        try:
            engine.run_until(root, FakeFeed(WEEK), S[0])
            engine.run_until(root, FakeFeed(WEEK), S[2])
            self.assertEqual(feed.load_snapshot(root, S[1])["overlap_check"]["session"], S[0].isoformat())
            self.assertNotIn("overlap_check", feed.load_snapshot(root, S[2]))
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_pending_reverse_split_applied_on_recovery(self):
        """B holds 10 BBB @ 50. d: BBB records 1:2 but opens 10 (50 / 0.5 = 100 expected; closes 100):
        frozen with pending 0.5. d2 opens 100 -> pending 1:2 applied: 5 shares, ref 100. Variant: d2
        also records its own 2:1 and opens 50 (d's close 100 / 2 = 50, and 50 / (0.5 x 2) = 50 agree)
        -> 1:2 then 2:1: 10 shares, ref 50."""
        key = "B_mr_proxy_p13:base_base"
        d2 = fwd(self.P, 2)
        for d2bar, want in ((bar("100"), (5, D(100))), (bar("50", split="2"), (10, D(50)))):
            with self.subTest(d2=d2bar["split"]):
                st = state_at(self.P)
                st["books"][key]["state"] = held(key, [(self.e, "BBB", 10, "50")])
                w = self.world({("BBB", self.P): bar("50"), ("BBB", self.d): bar("10", "100", "10", "100", split="0.5"), ("BBB", d2): d2bar})
                sn = snaps_of(w, d2)
                p1 = engine.process_session(st, self.d, sn)
                self.assertEqual(D(p1["books"][key]["frozen"]["BBB"]["ratio"]), D("0.5"))
                p2 = engine.process_session(p1, d2, sn)
                self.assertEqual(p2["books"][key]["frozen"], {})
                pos = p2["books"][key]["state"]["positions"]
                self.assertEqual([(x["shares"], D(x["ref"])) for x in pos], [want])

    def test_c_entry_below_one_share_is_rejected_for_cash(self):
        """C:base_base, queued SPY entry, open 400: 0 requested, nothing filled, no crash, for entry
        cash 100; 0 (1 SPY 100 -> 300: realized 199.6, reserve R = 0.37 x 199.6 = 73.852, cash 73.852,
        1 SPY held); and -439.186 (1 SPY 100 -> 2100: realized 1997.8, R = 739.186, cash 300, 2 SPY
        held; Decimal // truncates, so only an entry cash below -400.4 would give a negative request)."""
        key = "C_spy:base_base"
        for cash, sell_px, n_held, reserve in (("100", None, 0, "0"), ("73.852", "300", 1, "73.852"),
                                               ("300", "2100", 2, "739.186")):
            with self.subTest(cash=cash):
                st = state_at(self.P)
                if sell_px is None:
                    st["books"][key]["state"] = held(key, [], cash=cash)
                else:
                    b = new_book(key)
                    b.fill(back(self.P, 9), "SPY", "buy", 1, D(100))
                    b.fill(back(self.P, 8), "SPY", "sell", 1, D(sell_px))
                    b.fill(back(self.P, 7), "SPY", "buy", n_held, D(400))
                    b.cash = D(cash)
                    self.assertEqual(b.entry_cash(self.d), D(cash) - D(reserve))
                    st["books"][key]["state"] = b.to_dict()
                st["books"][key]["orders"] = [entry("SPY", None, None)]
                p = self.run_d(st)
                ev = [(x["kind"], x["shares"], x["requested"]) for x in p["books"][key]["events"]]
                self.assertEqual(ev, [("rejected_for_cash", 0, 0)])

    def test_dividend_due_date_over_holidays(self):
        """_sessions_after(d, 30) is exactly the next 30 sessions for every 2027 session, including
        mid-December starts that span Christmas, New Year and MLK day."""
        for d in cal.sessions_between(date(2027, 1, 4), date(2027, 12, 31)):
            want = cal.sessions_between(d + timedelta(days=1), d + timedelta(days=120))[:30]
            self.assertEqual(engine._sessions_after(d, 30), want, d)

    def test_final_sale_continues_past_an_unfillable_position(self):
        """At T, A holds AAA (no bar at T: final_unfilled) and BBB: BBB is still sold at the close."""
        T = self.d
        key = "A_mr_proxy:base_base"
        st = state_at(self.P, T=T)
        st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100"), (self.e, "BBB", 10, "50")])
        p = self.run_d(st, {("AAA", T): None})
        self.assertEqual([(t["symbol"], t["kind"]) for t in trades(p, key, T)], [("BBB", "final")])
        self.assertEqual([i["symbol"] for i in incidents(p, "final_unfilled")], ["AAA"])

    def test_final_reconciliation_detects_a_wrong_tax_payment(self):
        """At T (tax L = 0.37 x 97.9 = 36.223) a payment 1 higher or 1 lower than L leaves cash +
        receivables = B_T -/+ 1: not reconciled either way."""
        T = self.d
        key = "A_mr_proxy:base_base"
        real = Book.pay_tax
        for delta in (1, -1):
            with self.subTest(delta=delta):
                st = state_at(self.P, T=T)
                st["books"][key]["state"] = held(key, [(self.e, "AAA", 10, "100")])
                with mock.patch.object(Book, "pay_tax", lambda b, s, amount: real(b, s, amount + delta if amount else amount)):
                    p = self.run_d(st, {("AAA", T): bar("110")})
                f = p["books"][key]["final"]
                self.assertEqual(f["tax_paid"], D("36.223"))
                self.assertEqual(f["cash_after"] + f["receivables"], f["B_T"] - delta)
                self.assertFalse(f["reconciled"])

    def test_run_removes_orphan_temp_files_first(self):
        root = setup_root(WEEK)
        try:
            engine.run_until(root, FakeFeed(WEEK), S[0])
            orphan = root / "sessions" / f".{S[3].isoformat()}.tmp"  # a session this run does not write
            orphan.write_text("partial", encoding="utf-8")
            self.assertEqual(engine.run_until(root, FakeFeed(WEEK), S[1]), [S[1]])
            self.assertFalse(orphan.exists())
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_stored_sessions_must_be_a_gap_free_prefix(self):
        """A missing middle session file, or a session file dated before t0, refuses the run."""
        for case in ("gap", "early"):
            with self.subTest(case=case):
                root = setup_root(WEEK)
                try:
                    engine.run_until(root, FakeFeed(WEEK), S[2])
                    sdir = root / "sessions"
                    if case == "gap":
                        (sdir / f"{S[1].isoformat()}.json").unlink()
                    else:
                        (sdir / f"{WARM[-1].isoformat()}.json").write_bytes((sdir / f"{S[0].isoformat()}.json").read_bytes())
                    with self.assertRaises(RuntimeError):
                        engine.run_until(root, FakeFeed(WEEK), S[4])
                finally:
                    shutil.rmtree(root, ignore_errors=True)


class RunUntilTests(unittest.TestCase):
    def test_unpublished_session_stores_and_commits_nothing(self):
        """R22: S2 not yet published (no bars at all): run_until(..., S2) raises DataUnavailable naming
        S2, commits no session and stores no snapshot from that fetch (only the warm-up remains).
        After S2 is published, a rerun equals an uninterrupted run byte for byte (C buys SPY at the t0
        open; the AAA entry is queued at S0)."""
        ref = self.track(setup_root(WEEK))
        engine.run_until(ref, FakeFeed(WEEK), S[2])
        lag = copy.deepcopy(WEEK)
        for s in ALL:
            del lag[s][S[2]]
        root = self.track(setup_root(WEEK))
        warm = data_files(root)
        with self.assertRaises(engine.DataUnavailable) as cm:
            engine.run_until(root, FakeFeed(lag), S[2])
        self.assertEqual(cm.exception.session, S[2])
        self.assertEqual(session_files(root), {})
        self.assertEqual(data_files(root), warm)
        self.assertFalse((root / "lock").exists())
        self.assertEqual(engine.run_until(root, FakeFeed(WEEK), S[2]), S[:3])
        self.assertEqual(session_files(root), session_files(ref))
        p0 = store_mod.SessionStore(root).load(S[0])
        self.assertEqual([x["side"] for x in trades(p0, "C_spy:base_base", S[0])], ["buy"])
        self.assertEqual([o["symbol"] for o in p0["books"]["A_mr_proxy:base_base"]["orders"]], ["AAA"])

    def test_unfilled_c_buy_is_requeued(self):
        """R24: SPY has no bar at t0: every C book's t0 buy is unfilled (order_unfilled + missing_bar on
        the C books, which had the order). At the S0 close C holds no SPY and 90000 buys >= 1 share at
        the last close, so "SPY with all entry cash" is queued again; S1 fills at the open 401:
        base floor(90000 / 401.401) = 224."""
        w = copy.deepcopy(WEEK)
        del w["SPY"][S[0]]
        root = self.track(setup_root(w))
        engine.run_until(root, FakeFeed(w), S[1])
        sto = store_mod.SessionStore(root)
        p0, p1 = sto.load(S[0]), sto.load(S[1])
        self.assertEqual([(i["symbol"], i["books"]) for i in incidents(p0, "order_unfilled")],
                         [("SPY", [k]) for k in C_KEYS])
        for k in C_KEYS:
            self.assertEqual(p0["books"][k]["orders"], [entry("SPY", None, None)])
        t = trades(p1, "C_spy:base_base", S[1])
        self.assertEqual([(x["side"], x["shares"], D(x["price"])) for x in t], [("buy", "224", D("401.401"))])

    def test_symbol_missing_from_overlap_refetch_is_reported(self):
        """Minor 3b: the overlap refetch lacks BBB (stored at the overlap session): a data_gap note with
        cause overlap_missing (nobody holds or orders BBB at t0), never silent."""
        root = self.track(setup_root(WEEK))
        w = copy.deepcopy(WEEK)
        del w["BBB"][WARM[-1]]
        engine.run_until(root, FakeFeed(w), S[0])
        p = store_mod.SessionStore(root).load(S[0])
        self.assertEqual(p["notes"], [{"session": WARM[-1].isoformat(), "symbol": "BBB", "kind": "data_gap",
                                       "cause": "overlap_missing"}])
        self.assertEqual(p["incidents"], [])

    def tearDown(self):
        for r in getattr(self, "roots", []):
            shutil.rmtree(r, ignore_errors=True)

    def track(self, root):
        self.roots = getattr(self, "roots", []) + [root]
        return root

    def test_crash_recovery_equals_uninterrupted(self):
        """Crashes (a) after the snapshot write, (b) inside write_atomic before os.replace of the S2
        session file, (c) after committing S3 before the lock is released; each rerun yields session
        and data files byte-identical to an uninterrupted run, and no lock is left behind."""
        ref = self.track(setup_root(WEEK))
        engine.run_until(ref, FakeFeed(WEEK), S[5])
        want_s, want_d = session_files(ref), data_files(ref)
        real_replace = store_mod.os.replace
        real_commit = store_mod.SessionStore.commit

        def bad_replace(src, dst):
            if Path(dst).parent.name == "sessions" and Path(dst).name == f"{S[2]}.json":
                raise OSError("injected before replace")
            return real_replace(src, dst)

        def bad_commit(self_, d, payload):
            real_commit(self_, d, payload)
            if d == S[3]:
                raise RuntimeError("injected after commit")

        crashes = [mock.patch.object(engine, "process_session", side_effect=RuntimeError("injected")),
                   mock.patch.object(store_mod.os, "replace", side_effect=bad_replace),
                   mock.patch.object(store_mod.SessionStore, "commit", bad_commit)]
        for i, patcher in enumerate(crashes):
            with self.subTest(crash=i):
                root = self.track(setup_root(WEEK))
                with patcher, self.assertRaises((RuntimeError, OSError)):
                    engine.run_until(root, FakeFeed(WEEK), S[5])
                self.assertFalse((root / "lock").exists())
                engine.run_until(root, FakeFeed(WEEK), S[5])
                self.assertEqual(session_files(root), want_s)
                self.assertEqual(data_files(root), want_d)

    def test_catch_up_order_and_idempotent(self):
        """Run to S2 -> [S0, S1, S2]; again -> [] (no fetch); to S5 -> [S3, S4, S5]. Fetches request the
        latest stored session as overlap. Books, orders, events, valuations and incidents equal a
        single run to S5; the hash chain verifies."""
        root = self.track(setup_root(WEEK))
        fd = FakeFeed(WEEK)
        self.assertEqual(engine.run_until(root, fd, S[2]), S[:3])
        self.assertEqual(engine.run_until(root, fd, S[2]), [])
        self.assertEqual(engine.run_until(root, fd, S[5]), S[3:])
        self.assertEqual(fd.calls, [(WARM[-1], S[2]), (S[2], S[5])])
        one = self.track(setup_root(WEEK))
        engine.run_until(one, FakeFeed(WEEK), S[5])
        a, b = store_mod.SessionStore(root), store_mod.SessionStore(one)
        self.assertEqual(a.processed(), S)
        self.assertEqual(a.verify_chain(), [])
        for d in S:
            pa, pb = a.load(d), b.load(d)
            self.assertEqual(pa["books"], pb["books"])
            self.assertEqual(pa["incidents"], pb["incidents"])

    def test_run_locked_under_callers_lock(self):
        """Task 6: run_locked is run_until's body for a caller already holding the lock: it processes
        the same sessions with byte-identical files and leaves the caller's lock in place."""
        ref = self.track(setup_root(WEEK))
        engine.run_until(ref, FakeFeed(WEEK), S[2])
        root = self.track(setup_root(WEEK))
        with store_mod.Lock(root):
            self.assertEqual(engine.run_locked(root, FakeFeed(WEEK), S[2]), S[:3])
            self.assertTrue((root / "lock").exists())
            with self.assertRaises(store_mod.LockHeld):
                engine.run_until(root, FakeFeed(WEEK), S[3])
        self.assertEqual(session_files(root), session_files(ref))

    def test_later_snapshots_do_not_change_result(self):
        """Deciding S0 from snapshots through S0 equals deciding it with later snapshots stored too,
        including an AAA 2:1 split at S2 (after S0's units_as_of): the payload is identical."""
        w = copy.deepcopy(WEEK)
        w["AAA"][S[2]] = bar("49.5", "49.5", "49.5", "49.5", split="2")
        init = engine.make_init("test", T0, SYMS)
        a = engine.process_session(init, S[0], snaps_of(w, S[0]))
        b = engine.process_session(init, S[0], snaps_of(w, S[3]))
        self.assertEqual(a, b)

    def test_split_session_retrieved_later(self):
        """A:base_base holds 10 BBB @ ref 50 (level 46). BBB 2:1 split at d; one catch-up fetch on d+1
        returns d-1 already rescaled (25/25.5). Processing d-1 must use d-1 units (x2 = 50/51: no stop;
        the raw 25 would gap-stop); at d the split is applied (20 shares, ref 25, level 23, open 25.5).
        Fail-closed variant: the split-session bar is missing -> d-1 has a units_gap incident for BBB
        and the position is not traded but marked at the last close."""
        p0 = date(2027, 2, 1)
        dm1, d, dp1 = fwd(p0, 1), fwd(p0, 2), fwd(p0, 3)
        base = world(back(p0, 30), p0 + timedelta(days=20), {("BBB", d): bar("25.5", split="2")})
        for k in base["BBB"]:
            if k > d:
                base["BBB"][k] = bar("25.5")
        splits = {"BBB": {d: D(2)}}
        for missing in (False, True):
            with self.subTest(missing=missing):
                w = copy.deepcopy(base)
                if missing:
                    del w["BBB"][d]
                root = self.track(setup_root(w, t0=p0, splits=splits))
                st = state_at(p0)
                st["books"]["A_mr_proxy:base_base"]["state"] = new_book(
                    "A_mr_proxy:base_base", [(back(p0, 5), "BBB", 10, "50")]).to_dict()
                raw = FakeFeed(w, splits).fetch(ALL, p0, p0)
                feed.save_snapshot(root, feed.snapshot_for_session(raw, p0))
                store_mod.SessionStore(root).commit(p0, st)
                engine.run_until(root, FakeFeed(w, splits), dp1)
                sto = store_mod.SessionStore(root)
                q, r = sto.load(dm1), sto.load(d)
                key = "A_mr_proxy:base_base"
                self.assertEqual(trades(q, key, dm1), [])
                if not missing:
                    self.assertEqual(shares(q, key, "BBB"), 10)
                    self.assertEqual(q["books"][key]["valuation"]["holdings"], 10 * w["BBB"][dm1]["close"])
                    pos = r["books"][key]["state"]["positions"]
                    self.assertEqual([(x["shares"], D(x["ref"])) for x in pos], [(20, D(25))])
                    self.assertEqual(incidents(q, "units_gap"), [])
                else:
                    self.assertEqual([(i["symbol"], i["session"]) for i in incidents(q, "units_gap")],
                                     [("BBB", dm1.isoformat())])
                    self.assertEqual(q["books"][key]["valuation"]["holdings"], 10 * w["BBB"][p0]["close"])
                    self.assertEqual([i["symbol"] for i in incidents(q, "stale_mark")], ["BBB"])
                    # R23: the split is never seen, so d+1's 25.5 (post-split) is not used: still 10
                    # shares marked at the last good pre-split close, frozen, no trade
                    s = sto.load(dp1)
                    self.assertEqual(trades(s, key, dp1), [])
                    self.assertEqual(s["books"][key]["valuation"]["holdings"], 10 * w["BBB"][p0]["close"])
                    self.assertEqual([(i["symbol"], i["books"]) for i in incidents(s, "frozen")], [("BBB", [key])])

    def test_overlap_units_mismatch_incident(self):
        """The first fetch refetches the last warm-up session; the vendor now reports AAA's close there
        as 120 instead of 101 and SPY's as 480 instead of 400 (> 0.5% off). SPY has a pending order in
        every C book at t0: units_mismatch incident (dated at the overlap session) on the C books.
        AAA is neither held nor ordered: a data_gap note only (R18). Processing continues."""
        root = self.track(setup_root(WEEK))
        w = copy.deepcopy(WEEK)
        w["AAA"][WARM[-1]] = bar("120")
        w["SPY"][WARM[-1]] = bar("480")
        engine.run_until(root, FakeFeed(w), S[0])
        p = store_mod.SessionStore(root).load(S[0])
        inc = incidents(p, "units_mismatch")
        self.assertEqual([(i["symbol"], i["session"], i["books"]) for i in inc],
                         [("SPY", WARM[-1].isoformat(), C_KEYS)])
        self.assertEqual(p["notes"], [{"session": WARM[-1].isoformat(), "symbol": "AAA", "kind": "data_gap",
                                       "cause": "units_mismatch"}])
        self.assertEqual(p["books"]["A_mr_proxy:base_base"]["orders"],
                         [entry("AAA", 150, repr(-4.1560470729681676))])


class TimedFeed(FakeFeed):
    """FakeFeed with a scripted retrieval time (units_as_of = its New York date) and symbols that
    return zero rows for the whole request (`empty`), as yfinance does when it hides an error."""

    def __init__(self, w: dict, retrieved: str | None = None, empty: tuple = ()) -> None:
        super().__init__(w)
        self.retrieved, self.empty = retrieved, set(empty)

    def fetch(self, symbols, start, end):
        raw = super().fetch(symbols, start, end)
        if self.retrieved is not None:
            raw["retrieved_utc"] = self.retrieved
        for s in self.empty:
            raw["bars"][s] = {}
        return raw


class FinalFixEngineTests(unittest.TestCase):
    """Final-review fix wave: C-1 (R33) and I-1 (R34)."""

    def tearDown(self):
        for r in getattr(self, "roots", []):
            shutil.rmtree(r, ignore_errors=True)

    def track(self, root):
        self.roots = getattr(self, "roots", []) + [root]
        return root

    def test_next_morning_fetch_is_not_stored(self):
        """C-1 / R33: S1 fetched at 09:00 ET on S2 (14:00 UTC): units_as_of = S2, a later session with
        no stored snapshot, so the prices cannot be put into S1 units. Nothing is stored or committed;
        DataUnavailable names S1 and says to rerun after 18:00 ET. A rerun retrieved at 19:00 ET on S1
        (00:00 UTC on S2) processes S1 with the same incidents as an end-of-day run (none of kind
        units_gap)."""
        ref = self.track(setup_root(WEEK))
        engine.run_until(ref, FakeFeed(WEEK), S[1])
        root = self.track(setup_root(WEEK))
        engine.run_until(root, FakeFeed(WEEK), S[0])
        data, sess = data_files(root), session_files(root)
        with self.assertRaises(engine.DataUnavailable) as cm:
            engine.run_until(root, TimedFeed(WEEK, f"{S[2].isoformat()}T14:00:00+00:00"), S[1])
        self.assertEqual(cm.exception.session, S[1])
        self.assertIn("18:00 ET", str(cm.exception))
        self.assertEqual(data_files(root), data)
        self.assertEqual(session_files(root), sess)
        self.assertFalse((root / "lock").exists())
        self.assertEqual(engine.run_until(root, TimedFeed(WEEK, f"{S[2].isoformat()}T00:00:00+00:00"), S[1]),
                         [S[1]])
        p1 = store_mod.SessionStore(root).load(S[1])
        self.assertEqual(incidents(p1, "units_gap"), [])
        self.assertEqual(p1["incidents"], store_mod.SessionStore(ref).load(S[1])["incidents"])

    def test_non_session_day_retrieval_is_stored(self):
        """A fetch retrieved on a non-session day after the last due session (Saturday 2027-01-09,
        10:00 ET) leaves no session in between: stored and processed normally (S1..S4)."""
        root = self.track(setup_root(WEEK))
        engine.run_until(root, FakeFeed(WEEK), S[0])
        self.assertEqual(engine.run_until(root, TimedFeed(WEEK, "2027-01-09T15:00:00+00:00"), S[4]), S[1:5])
        for d in S[1:5]:
            self.assertEqual(incidents(store_mod.SessionStore(root).load(d), "units_gap"), [])

    def test_symbol_with_zero_rows_that_had_an_overlap_bar_is_retryable(self):
        """I-1 / R34: BBB has a bar in the stored overlap session (S0) but returns zero rows for the whole
        refetch [S0, S1] (a hidden vendor error): DataUnavailable, nothing stored or committed. A rerun
        with BBB back processes S1. A gap inside a non-empty response stays an R18 gap (no raise)."""
        root = self.track(setup_root(WEEK))
        engine.run_until(root, FakeFeed(WEEK), S[0])
        data, sess = data_files(root), session_files(root)
        with self.assertRaises(engine.DataUnavailable) as cm:
            engine.run_until(root, TimedFeed(WEEK, empty=("BBB",)), S[1])
        self.assertEqual(cm.exception.session, S[1])
        self.assertIn("BBB", str(cm.exception))
        self.assertEqual(data_files(root), data)
        self.assertEqual(session_files(root), sess)
        w = copy.deepcopy(WEEK)
        del w["BBB"][S[1]]
        self.assertEqual(engine.run_until(root, FakeFeed(w), S[1]), [S[1]])
        self.assertNotIn("BBB", feed.load_snapshot(root, S[1])["bars"])


if __name__ == "__main__":
    unittest.main()
