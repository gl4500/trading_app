"""End-to-end: a scripted full trial year through the CLI (init, run, run, report).

Nothing is random. 30 symbols S01..S30 (base price P_i = 20 + 2 i, i = 0..29) plus SPY, a 60-session
warm-up and the 252 sessions t0 = 2027-01-04 .. T = 2028-01-03 (trial index t = 0..251). Every
price below is P x a multiplier x a split unit factor:

  baseline   close = open = high = low = P x (1 if t is even else 1.01)   (z stays in (-1, 1))
  episode (i, j), j = 0..3, dip session k = 2 + 2 i + 60 j (one dip every other session, k <= 240):
    k    open 1.01P (the previous close) low 0.95P close 0.95P    -> z about -4.2: A and B queue an entry
    k+1  open 0.95P (entry fill)  high P  close P                -> z in the profit band, pnl 5.3%:
                                                                    A queues its signal exit
    k+2  open P (A sells here)  close 1.10P
    k+3  open 1.10P  close 1.20P
    k+4  open 1.20P  low P  close P   -> B's P13 trail level 0.88 x hw = 0.88 x 1.20P = 1.056P is
                                         touched intraday: B sells at 1.056P
  splits: S06 2:1 at t = 75 (B holds it: shares x 2, ref and hw / 2), S11 1:4 reverse at t = 145 (B
          holds it: shares / 4, the fractional residual is sold at that open as cash in lieu); later
          S06 prices are / 2, later S11 prices x 4 (the vendor rescales earlier bars by the fetch date).
  SPY: flat 400; ex-dividend 1.50 at t = 30, 90, 150, 210 (cash 30 sessions later, C reinvests at the
       next open).
Two runs: the first through t = 110 (2027-06-11), the second through T, so the second run's integrity
replay, the overlap units check and both split directions of the vendor convention are exercised.

Expected values are computed here independently: the z-scores with `statistics` (not pandas or
paper_trial.signals), and every fill, tax amount, valuation and FINAL by a small scenario ledger that
follows the written rules (constraints.md: sizing floor(min(0.15 x total, 0.95 x entry cash) / close)
since |z| >= 3, entry cash = cash - R, costs per side, ST tax on realized gains, P13 level
max(0.92 ref, 0.88 hw), dividend qualification by the 61-of-121-days rule, FINAL = cash after T's
close stage + receivables + 10,000). The ledger never calls Book, tax, engine or verdict code. The
design's own assumptions (every non-dip z > -1.5, dip z <= -3, A's exit z in the band, no stop other
than the designed one, nobody stopped) are asserted first, so a wrong design fails loudly instead of
comparing two wrong numbers.

Runtime: about 1-2 minutes (two runs, one integrity replay of 111 sessions, one of 252 in report).
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import contextlib
import io
import json
import os
import shutil
import statistics
import tempfile
import unittest
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from paper_trial import __main__ as cli
from paper_trial import calendar as cal
from paper_trial import store as store_mod

D = Decimal
ZERO = D(0)
NY = ZoneInfo("America/New_York")
BACKEND = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.gettempdir()) / "paper_trial_e2e_tests"

SYMS = [f"S{i + 1:02d}" for i in range(30)]
P = {s: D(20 + 2 * i) for i, s in enumerate(SYMS)}
INIT_DAY = date(2026, 12, 31)
T0 = date(2027, 1, 4)
T = date(2028, 1, 3)  # calendar.trial_end(T0) (ruling R11)
TS = cal.sessions_between(T0, T)
WARM = cal.previous_sessions(T0, 60)
N = len(TS)
MID = 110
SPLITS = {("S06", 75): D(2), ("S11", 145): D("0.25")}
DIPS = {2 + 2 * i + 60 * j: s for i, s in enumerate(SYMS) for j in range(4)}
SPY_EX = {30: D("1.50"), 90: D("1.50"), 150: D("1.50"), 210: D("1.50")}
SPY_PX = D(400)
LAG = 30
CASE = {  # constraints.md "Cases": cost per side, ST rate, qualified rate, non-qualified rate
    "base_base": (D("0.0010"), D("0.37"), D("0.20"), D("0.37")),
    "base_adverse": (D("0.0010"), D("0.42"), D("0.25"), D("0.42")),
    "stress_base": (D("0.0025"), D("0.37"), D("0.20"), D("0.37")),
    "stress_adverse": (D("0.0025"), D("0.42"), D("0.25"), D("0.42")),
}
UNITS = D(900)


# ---------------------------------------------------------------- the script

def episode(sym: str, t: int) -> tuple[int, int] | None:
    """(dip session, offset 0..4) if t is inside one of sym's episodes."""
    for off in range(5):
        if DIPS.get(t - off) == sym:
            return t - off, off
    return None


def base_mult(t: int) -> Decimal:
    return D(1) if t % 2 == 0 else D("1.01")


def mults(sym: str, t: int) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """(open, high, low, close) multipliers of P, before split units; t < 0 is the warm-up."""
    ep = episode(sym, t) if t >= 0 else None
    if ep is None:
        m = base_mult(t)
        return m, m, m, m
    off = ep[1]
    return {
        0: (base_mult(t - 1), base_mult(t - 1), D("0.95"), D("0.95")),
        1: (D("0.95"), D(1), D("0.95"), D(1)),
        2: (D(1), D("1.10"), D(1), D("1.10")),
        3: (D("1.10"), D("1.20"), D("1.10"), D("1.20")),
        4: (D("1.20"), D("1.20"), D(1), base_mult(t)),
    }[off]


def unit(sym: str, t: int) -> Decimal:
    """Session-unit factor: 1 / ratio for every split of sym on or before t."""
    f = D(1)
    for (s, at), r in SPLITS.items():
        if s == sym and t >= at:
            f /= r
    return f


def session_bar(sym: str, t: int) -> dict:
    """The bar of trial index t (negative: warm-up) in that session's own units."""
    if sym == "SPY":
        return {"open": SPY_PX, "high": SPY_PX, "low": SPY_PX, "close": SPY_PX, "split": D(1),
                "dividend": SPY_EX.get(t, ZERO)}
    o, h, lo, c = (P[sym] * m * unit(sym, t) for m in mults(sym, t))
    return {"open": o, "high": h, "low": lo, "close": c, "split": SPLITS.get((sym, t), D(1)),
            "dividend": ZERO}


ALL_DAYS = WARM + TS
INDEX = {d: i - len(WARM) for i, d in enumerate(ALL_DAYS)}


class ScriptFeed:
    """Vendor stand-in following the observed yfinance convention: a bar of session d fetched with
    end date E is divided by every split ratio with d < split session <= E; retrieved at E 22:00 UTC
    (units_as_of = E)."""

    def __init__(self) -> None:
        self.calls: list[tuple[date, date]] = []

    def fetch(self, symbols, start, end):
        self.calls.append((start, end))
        bars = {}
        for s in symbols:
            rows = {}
            for d in ALL_DAYS:
                if not start <= d <= end:
                    continue
                t, b = INDEX[d], session_bar(s, INDEX[d])
                k = D(1)
                for (sym, at), r in SPLITS.items():
                    if sym == s and t < at <= INDEX.get(end, 10 ** 6):
                        k *= r
                rows[d.isoformat()] = {**b, **{f: b[f] / k for f in ("open", "high", "low", "close")}}
            bars[s] = rows
        return {"request": {"symbols": list(symbols), "start": start.isoformat(), "end": end.isoformat(),
                            "auto_adjust": False, "actions": True},
                "retrieved_utc": f"{end.isoformat()}T22:00:00+00:00", "yfinance_version": "script",
                "bars": bars}


# ---------------------------------------------------------------- independent expectations

def econ_close(sym: str, t: int) -> float:
    return float(P[sym] * mults(sym, t)[3])  # z is scale-free, so split units do not matter


def zscore(sym: str, t: int) -> float:
    """20-close z of the close at t: (x - mean) / sample stdev, computed with `statistics`."""
    w = [econ_close(sym, x) for x in range(t - 19, t + 1)]
    return (w[-1] - statistics.mean(w)) / statistics.stdev(w)


def days_held(acq: date, disposed: date | None, ex: date, as_of: date) -> int:
    """Days inside [ex - 60, ex + 60] held up to as_of (acquisition day excluded, disposal included)."""
    start = max(acq + timedelta(days=1), ex - timedelta(days=60))
    end = min(ex + timedelta(days=60), as_of, disposed or as_of)
    return max(0, (end - start).days + 1)


def ledger_ab(arm: str, case: str) -> dict:
    """Arms A and B: cash, positions, realized result and valuations, session by session."""
    c, st, _, _ = CASE[case]
    cash, realized, pos, orders = D(90000), ZERO, {}, []
    max_nav, dd_max, stopped = D(100), None, False
    prev_held, episodes, symbols, marked = set(), 0, set(), 0

    def sell(sym: str, raw: Decimal, n=None) -> None:
        nonlocal cash, realized
        p = pos[sym]
        n = p["shares"] if n is None else n
        px = raw * (1 - c)
        assert px > p["basis"], (sym, "design: every sale is a gain, so no wash sale applies")
        cash += n * px
        realized += n * (px - p["basis"])
        p["shares"] -= n
        if p["shares"] == 0:
            del pos[sym]

    def level(p: dict) -> Decimal:
        hard = p["ref"] * D("0.92")
        if arm == "B":
            return max(hard, p["hw"] * D("0.88"))
        if p["peak"] >= 100:
            return max(hard, p["ref"] + D("0.90") * p["peak"] / p["shares"])
        return hard

    for t in range(N):
        bars = {s: session_bar(s, t) for s in SYMS}
        for sym in sorted(pos):  # (1) corporate: splits of held symbols
            r = SPLITS.get((sym, t))
            if r is None:
                continue
            p = pos[sym]
            scaled = D(p["shares"]) * r
            whole = int(scaled)
            p["ref"], p["hw"], p["basis"] = p["ref"] / r, p["hw"] / r, p["basis"] / r
            p["shares"] = scaled
            if scaled - whole:
                sell(sym, bars[sym]["open"], scaled - whole)
            if sym in pos:
                p["shares"] = whole
        for sym in sorted(pos):  # (2) open stage: gap stops (the design has none), signal exits
            if pos[sym]["entry"] < t:
                assert bars[sym]["open"] > level(pos[sym]), ("design: no open-gap stop", sym, t)
        for kind, sym, n in orders:
            if kind == "exit" and sym in pos:
                sell(sym, bars[sym]["open"])
        for kind, sym, n in orders:
            if kind != "entry":
                continue
            raw = bars[sym]["open"]
            price = raw * (1 + c)
            budget = cash - max(ZERO, st * realized)
            got = min(n, int(budget // price)) if budget > 0 else 0
            if got > 0:
                cash -= got * price
                pos[sym] = {"shares": got, "ref": raw, "basis": price, "hw": raw, "peak": ZERO, "entry": t}
        for sym in sorted(pos):  # (3) intraday stops at the level
            p, b = pos[sym], bars[sym]
            if p["entry"] < t and b["low"] <= level(p):
                ep = episode(sym, t)
                assert arm == "B" and ep is not None and ep[1] == 4, ("design: only B's trail at k+4", sym, t)
                sell(sym, level(p))
        for sym, p in pos.items():  # (4) close: hw / peak after the entry session, valuation
            if t > p["entry"]:
                close = bars[sym]["close"]
                p["hw"] = max(p["hw"], close)
                p["peak"] = max(p["peak"], (close - p["ref"]) * p["shares"])
        held = set(pos)
        episodes += len(held - prev_held)
        symbols |= held - prev_held
        marked += bool(held)
        prev_held = held
        holdings = sum((p["shares"] * bars[s]["close"] for s, p in pos.items()), ZERO)
        costs = sum((p["shares"] * bars[s]["close"] * c for s, p in pos.items()), ZERO)
        hypo = sum((p["shares"] * (bars[s]["close"] * (1 - c) - p["basis"]) for s, p in pos.items()), ZERO)
        L = max(ZERO, st * (realized + hypo))
        R = max(ZERO, st * realized)
        B = cash + holdings - costs - L
        nav = B / UNITS
        dd = 1 - nav / max(max_nav, nav)
        dd_max = dd if dd_max is None else max(dd_max, dd)
        max_nav = max(max_nav, nav)
        stopped = stopped or dd > D("0.20")
        orders = []
        if t == N - 1:  # T: close stage (the design is flat by then), pay exactly L
            assert not pos
            final = cash - L + D(10000)
            break
        if arm == "A":
            for sym in sorted(pos):
                ep = episode(sym, t)
                assert ep is not None and ep[1] == 1, ("design: A holds only through k+1's close", sym, t)
                orders.append(("exit", sym, None))
        if t < N - 2 and t in DIPS:
            sym = DIPS[t]
            total, entry_cash = cash + holdings, cash - R
            target = min(total * D("0.15"), D("0.95") * entry_cash)
            orders.append(("entry", sym, int(target // bars[sym]["close"])))
    return {"final": final, "dd_b_max": dd_max, "stopped": stopped, "episodes": episodes,
            "symbols": len(symbols), "marked": marked}


def ledger_c(case: str) -> dict:
    """Arm C: SPY with all entry cash at t0's open; dividends receivable for 30 sessions, then
    reinvested at the next open; MOC sale at T; tax = ST on the (negative) realized result floored at
    0, plus the dividend tax by the qualification rule (ruling R37: a loss never offsets it)."""
    c, st, qual, nonq = CASE[case]
    buy_px, sell_px = SPY_PX * (1 + c), SPY_PX * (1 - c)
    cash, lots, divs, receivable = D(90000), [], [], {}

    def div_tax(as_of: date, disposed: date | None) -> Decimal:
        out = ZERO
        for ex, amount, entitled in divs:
            if ex > as_of:
                continue
            q = sum((n for acq, n in entitled if days_held(acq, disposed, ex, as_of) >= 61), ZERO)
            total = sum((n for _, n in entitled), ZERO)
            out += amount * (q * qual + (total - q) * nonq) / total
        return out

    def buy(d: date) -> None:
        nonlocal cash
        entry_cash = cash - max(ZERO, div_tax(d, None))
        n = int(entry_cash // buy_px) if entry_cash > 0 else 0
        if n > 0:
            cash -= n * buy_px
            lots.append((d, D(n)))

    reinvest = True
    for t, d in enumerate(TS):
        if t in receivable:
            cash += receivable.pop(t)
            reinvest_next = True
        else:
            reinvest_next = False
        if t in SPY_EX:
            shares = sum((n for _, n in lots), ZERO)
            divs.append((d, SPY_EX[t] * shares, list(lots)))
            receivable[t + LAG] = SPY_EX[t] * shares
        if reinvest:
            buy(d)
        reinvest = reinvest_next and t < N - 2
        if t < N - 1:
            continue
        shares = sum((n for _, n in lots), ZERO)
        realized = shares * sell_px - sum((n * buy_px for _, n in lots), ZERO)
        tax = max(ZERO, st * realized) + div_tax(d, d)  # R37: a capital loss never offsets dividend tax
        cash += shares * sell_px
        return {"final": cash - tax + sum(receivable.values(), ZERO) + D(10000), "shares": shares}
    raise AssertionError("unreachable")


def expected_verdict(a: dict, b: dict, c: dict) -> str:
    """Design v3 section 5 order: RISK_FAIL > ECON_FAIL > INCONCLUSIVE > PASS (no incident expected)."""
    if b["stopped"]:
        return "RISK_FAIL"
    if not (b["final"] >= a["final"] + 2000 and b["final"] > c["final"]):
        return "ECON_FAIL"
    if b["episodes"] < 100 or b["symbols"] < 30 or b["marked"] < 200:
        return "INCONCLUSIVE"
    return "PASS"


# ---------------------------------------------------------------- the test

def run_cli(argv, feed=None, clock=None) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, feed=feed, clock=clock)
    return code, out.getvalue(), err.getvalue()


def at(d: date, hour: int = 20):
    return lambda: datetime(d.year, d.month, d.day, hour, 0, tzinfo=NY)


def tree_stat(top: Path, skip: Path) -> dict:
    """(size, mtime_ns) of every file under backend/paper_trial/ and backend/tests/ (except __pycache__
    folders and skip): the code and test trees the runner could plausibly write to outside its root.
    The rest of backend/ (trading.db, logs/, data/ caches, learning.json, ...) is deliberately not
    compared: a live backend may rewrite it while this test runs in the main checkout."""
    out = {}
    for sub in (top / "paper_trial", top / "tests"):
        for dirpath, dirnames, filenames in os.walk(sub):
            dirnames[:] = [n for n in dirnames if n != "__pycache__" and Path(dirpath, n) != skip]
            for n in filenames:
                p = Path(dirpath, n)
                st = p.stat()
                out[str(p)] = (st.st_size, st.st_mtime_ns)
    return out


def cwd_names() -> set[str]:
    """Names directly in the process cwd: a stray file the runner writes there shows up as a new name
    (modification times are not compared, since live state files may sit in the cwd)."""
    return {p.name for p in Path.cwd().iterdir()}


class ScriptDesign(unittest.TestCase):
    """The scenario's assumptions, checked with the independent z-score before any comparison."""

    def test_calendar_and_z_design(self):
        self.assertEqual(cal.trial_end(T0), T)
        self.assertEqual(N, 252)
        self.assertLess(max(DIPS) + 4, N - 2)  # every episode ends before T-1
        self.assertEqual(len(DIPS), 120)
        for s in SYMS:
            for t in range(N - 2):
                z = zscore(s, t)
                if DIPS.get(t) == s:
                    self.assertLessEqual(z, -3.0, (s, t))  # entry, full size (|z| / 3 >= 1)
                else:
                    self.assertGreater(z, -1.4, (s, t))  # no other entry signal anywhere
                ep = episode(s, t)
                if ep is not None and ep[1] == 1:
                    self.assertTrue(-0.25 <= z <= 0.45, (s, t, z))  # A's profit-take band, pnl 5.3%


class FullYear(unittest.TestCase):
    def setUp(self):
        self.base = TMP / uuid.uuid4().hex
        self.base.mkdir(parents=True)
        self.root = self.base / "trial"
        self.universe = self.base / "universe.txt"
        self.universe.write_text("\n".join(SYMS) + "\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def test_full_year_scripted(self):
        before = tree_stat(BACKEND, self.base)
        names_before = cwd_names()
        feed = ScriptFeed()
        committed: list[date] = []
        real_commit = store_mod.SessionStore.commit

        def spy(store, session, payload):
            committed.append(session)
            return real_commit(store, session, payload)

        with mock.patch.object(store_mod.SessionStore, "commit", spy):
            code, out, err = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                                     feed, at(INIT_DAY))
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["t0"], T0.isoformat())
            code, out, err = run_cli(["run", "--root", str(self.root)], feed, at(TS[MID]))
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["processed"], [d.isoformat() for d in TS[:MID + 1]])
            code, out, err = run_cli(["run", "--root", str(self.root)], feed, at(T))
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["processed"], [d.isoformat() for d in TS[MID + 1:]])
        self.assertEqual(committed, TS)  # each session processed (committed) exactly once
        self.assertEqual(feed.calls, [(WARM[0], WARM[-1]), (WARM[-1], TS[MID]), (TS[MID], T)])

        code, out, err = run_cli(["report", "--root", str(self.root)], feed, at(T))
        self.assertEqual(code, 0, err)
        rep = json.loads(out)
        self.assertEqual(rep["status"], "FINAL")
        self.assertEqual(rep["integrity_problems"], [])
        self.assertEqual(rep["sessions_processed"], N)
        self.assertEqual(rep["notes"], 0)
        self.assertEqual(rep["incident_files"]["count"], 0)

        verdicts = {}
        for case in CASE:
            a, b, c = ledger_ab("A", case), ledger_ab("B", case), ledger_c(case)
            got = rep["cases"][case]
            with self.subTest(case=case):
                self.assertEqual(got["incidents"], 0)
                self.assertTrue(got["reconciled"])
                self.assertEqual(D(got["final_A"]), a["final"])
                self.assertEqual(D(got["final_B"]), b["final"])
                self.assertEqual(D(got["final_C"]), c["final"])
                self.assertEqual(got["episodes"], b["episodes"])
                self.assertEqual(got["episodes"], 120)
                self.assertEqual(got["symbols"], b["symbols"])
                self.assertEqual(got["symbols"], 30)
                self.assertEqual(got["marked_sessions"], b["marked"])
                self.assertEqual(got["marked_sessions"], 241)  # B holds at closes t = 3 .. 243
                self.assertEqual(got["stopped"], {"A": False, "B": False, "C": False})
                self.assertFalse(a["stopped"] or b["stopped"])
                self.assertEqual(D(got["dd_b_max"]["A"]), a["dd_b_max"])
                self.assertEqual(D(got["dd_b_max"]["B"]), b["dd_b_max"])
                verdicts[case] = expected_verdict(a, b, c)
                self.assertEqual(got["verdict"], verdicts[case])
        self.assertEqual(rep["overall"], max(verdicts.values(), key=("PASS", "INCONCLUSIVE", "ECON_FAIL",
                                                                      "RISK_FAIL", "INVALID").index))

        after = tree_stat(BACKEND, self.base)
        self.assertEqual(after, before)  # no runner-writable file outside the temp root changed
        self.assertEqual(cwd_names() - names_before, set())  # no new entry directly in the cwd
        self.assertFalse((BACKEND / "data" / "paper_trial").exists())


if __name__ == "__main__":
    unittest.main()
