"""Tests for paper_trial.feed against the committed real-source yfinance fixtures.

Fixtures (captured once, 2026-12-29, yfinance 1.2.0, auto_adjust=False, actions=True):
yf_nvda_split.json (NVDA 2024-05-20..2024-06-21, 10:1 split 2024-06-10) and
yf_spy_div.json (SPY 2024-03-01..2024-04-30, ex-dividend 2024-03-15). No test touches the network.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import json
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd

from paper_trial import feed

D = Decimal
FIX = Path(__file__).resolve().parent / "fixtures" / "paper_trial"


def _fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def _raw(symbol: str, fx: dict) -> dict:
    return {"request": {"symbols": [symbol], "start": fx["request"]["start"], "end": fx["request"]["end"],
                        "auto_adjust": False, "actions": True},
            "retrieved_utc": fx["retrieved_utc"], "yfinance_version": fx["yfinance_version"],
            "bars": {symbol: feed.parse_rows(fx["rows"])}}


def _snap(d: date, bar: dict, units: date | None = None, symbol: str = "X") -> dict:
    return {"session": d.isoformat(), "units_as_of": (units or d).isoformat(), "meta": {},
            "bars": {symbol: bar}}


def _bar(c: str, split: str = "1", div: str = "0") -> dict:
    return {"open": D(c), "high": D(c), "low": D(c), "close": D(c), "split": D(split), "dividend": D(div)}


class FixtureConventionTests(unittest.TestCase):
    def test_fixture_split_convention(self):
        fx = _fixture("yf_nvda_split.json")
        self.assertEqual(fx["request"]["auto_adjust"], False)
        bars = feed.parse_rows(fx["rows"])
        # Observed: with auto_adjust=False the vendor ALREADY rescaled pre-split OHLC (about 95-122
        # per share, not about 950-1220): there is no 10x discontinuity at the split session.
        pre = [b for k, b in bars.items() if k < "2024-06-10"]
        self.assertTrue(pre)
        for b in pre:
            self.assertTrue(D(90) < b["close"] < D(130), b["close"])
        self.assertLess(abs(bars["2024-06-10"]["open"] / bars["2024-06-07"]["close"] - 1), D("0.25"))
        # the raw row still carries Adj Close, which differs from Close (dividend/split adjustment lives there)
        row = next(r for r in fx["rows"] if r["date"] == "2024-05-20")
        self.assertNotEqual(row["Close"], row["Adj Close"])
        splits = {k: b["split"] for k, b in bars.items() if b["split"] != 1}
        self.assertEqual(splits, {"2024-06-10": D(10)})

    def test_fixture_dividend(self):
        fx = _fixture("yf_spy_div.json")
        bars = feed.parse_rows(fx["rows"])
        divs = {k: b["dividend"] for k, b in bars.items() if b["dividend"] != 0}
        self.assertEqual(divs, {"2024-03-15": D("1.595")})
        # Prices are not dividend-adjusted: Close is the real unadjusted print; only Adj Close moves.
        self.assertEqual(bars["2024-03-15"]["close"], D("509.83"))
        row = next(r for r in fx["rows"] if r["date"] == "2024-03-15")
        self.assertLess(float(row["Adj Close"]), float(row["Close"]))
        self.assertTrue(all(b["split"] == 1 for b in bars.values()))

    def test_parse_skips_nan_bar(self):
        rows = [{"date": "2024-01-02", "Open": "nan", "High": "1.0", "Low": "1.0", "Close": "1.0",
                 "Dividends": "0.0", "Stock Splits": "0.0"},
                {"date": "2024-01-03", "Open": "1.0", "High": "1.0", "Low": "1.0", "Close": "1.0",
                 "Dividends": "0.0", "Stock Splits": "0.0"}]
        self.assertEqual(list(feed.parse_rows(rows)), ["2024-01-03"])


class YFinanceFeedTests(unittest.TestCase):
    def test_fetch_via_injected_ticker(self):
        fx = _fixture("yf_nvda_split.json")
        idx = pd.DatetimeIndex([r["index_repr"] for r in fx["rows"]])
        cols = {c: [float(r[c]) for r in fx["rows"]] for c in fx["columns"]}
        frame = pd.DataFrame(cols, index=idx)
        calls = []

        class Tk:
            def __init__(self, sym):
                self.sym = sym

            def history(self, **kw):
                calls.append((self.sym, kw))
                return frame if self.sym == "NVDA" else frame.iloc[0:0]

        f = feed.YFinanceFeed(ticker_factory=Tk)
        raw = f.fetch(["NVDA", "NONE"], date(2024, 5, 20), date(2024, 6, 21))
        self.assertEqual(calls[0][1], {"start": "2024-05-20", "end": "2024-06-22",
                                       "auto_adjust": False, "actions": True})
        self.assertEqual(raw["request"]["end"], "2024-06-21")
        self.assertEqual(raw["bars"]["NONE"], {})
        self.assertEqual(raw["bars"]["NVDA"], feed.parse_rows(fx["rows"]))
        self.assertIn("retrieved_utc", raw)
        self.assertIn("yfinance_version", raw)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="pt_feed_"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_snapshot_for_session(self):
        raw = _raw("NVDA", _fixture("yf_nvda_split.json"))
        raw["bars"]["ABC"] = {}
        snap = feed.snapshot_for_session(raw, date(2024, 6, 10))
        self.assertEqual(snap["session"], "2024-06-10")
        self.assertEqual(set(snap["bars"]), {"NVDA"})
        self.assertEqual(snap["bars"]["NVDA"]["split"], D(10))
        self.assertEqual(snap["meta"]["yfinance_version"], raw["yfinance_version"])
        self.assertEqual(snap["meta"]["retrieved_utc"], raw["retrieved_utc"])
        self.assertEqual(snap["meta"]["request"]["end"], raw["request"]["end"])
        # fixture retrieved 2026-12-29T04:37Z = 23:37 ET on 2026-12-28
        self.assertEqual(snap["units_as_of"], "2026-12-28")

    def test_units_as_of_is_exchange_date(self):
        f = feed.units_as_of
        self.assertEqual(f("2024-06-10T21:00:00+00:00"), date(2024, 6, 10))   # 17:00 ET
        self.assertEqual(f("2024-06-11T01:00:00+00:00"), date(2024, 6, 10))   # 21:00 ET still the 10th
        self.assertEqual(f("2024-06-11T05:00:00+00:00"), date(2024, 6, 11))   # 01:00 ET

    def test_save_load_and_never_rewritten(self):
        raw = _raw("SPY", _fixture("yf_spy_div.json"))
        snap = feed.snapshot_for_session(raw, date(2024, 3, 15))
        path = feed.save_snapshot(self.root, snap)
        self.assertEqual(path, (self.root / "data" / "2024-03-15.json").resolve())
        self.assertEqual(feed.load_snapshot(self.root, date(2024, 3, 15)), snap)
        before = path.read_bytes()
        with self.assertRaises(feed.SnapshotExists):
            feed.save_snapshot(self.root, snap)
        self.assertEqual(path.read_bytes(), before)
        feed.save_snapshot(self.root, feed.snapshot_for_session(raw, date(2024, 3, 14)))
        self.assertEqual(feed.stored_sessions(self.root), [date(2024, 3, 14), date(2024, 3, 15)])


class NormalizedClosesTests(unittest.TestCase):
    @staticmethod
    def _snaps() -> dict:
        # as observed on the day: pre-split closes in old units, split session in new units
        days = [date(2024, 6, 5), date(2024, 6, 6), date(2024, 6, 7), date(2024, 6, 10), date(2024, 6, 11)]
        bars = [_bar("1200"), _bar("1210"), _bar("1220"), _bar("122", split="10"), _bar("123")]
        return {d: _snap(d, b) for d, b in zip(days, bars)}  # each retrieved on its own session

    def test_divides_by_splits_recorded_after_each_close(self):
        s = self._snaps()
        self.assertEqual(feed.normalized_closes(s, "X", date(2024, 6, 11), 5),
                         [D("120"), D("121"), D("122"), D("122"), D("123")])
        # upto before the split: nothing to divide
        self.assertEqual(feed.normalized_closes(s, "X", date(2024, 6, 7), 2), [D("1210"), D("1220")])

    def test_last_n_and_missing_symbol(self):
        s = self._snaps()
        self.assertEqual(feed.normalized_closes(s, "X", date(2024, 6, 11), 2), [D("122"), D("123")])
        self.assertEqual(feed.normalized_closes(s, "Y", date(2024, 6, 11), 5), [])

    def test_normalized_closes_ignore_vendor_rescale(self):
        s = self._snaps()
        before = feed.normalized_closes(s, "X", date(2024, 6, 7), 3)
        # A later fetch where the vendor has rescaled history: snapshot_for_session keeps only the
        # requested session's bar, so the rescaled earlier rows never enter a stored snapshot.
        later_raw = {"request": {}, "retrieved_utc": "2024-06-12T21:00:00+00:00", "yfinance_version": "v",
                     "bars": {"X": {"2024-06-07": _bar("122"), "2024-06-12": _bar("124")}}}
        later = feed.snapshot_for_session(later_raw, date(2024, 6, 12))
        self.assertEqual(later["bars"]["X"]["close"], D("124"))
        s2 = {**s, date(2024, 6, 12): later}
        self.assertEqual(feed.normalized_closes(s2, "X", date(2024, 6, 7), 3), before)
        self.assertEqual(feed.normalized_closes(s2, "X", date(2024, 6, 12), 4),
                         [D("121"), D("122"), D("122"), D("123")][1:] + [D("124")])


def _fixture_series() -> dict[str, Decimal]:
    return {k: b["close"] for k, b in feed.parse_rows(_fixture("yf_nvda_split.json")["rows"]).items()}


class PostSplitFetchTests(unittest.TestCase):
    """R12: a stored close is divided only by splits later than its snapshot's units_as_of."""

    def test_one_post_split_fetch_is_continuous(self):
        raw = _raw("NVDA", _fixture("yf_nvda_split.json"))
        snaps = {date.fromisoformat(k): feed.snapshot_for_session(raw, date.fromisoformat(k))
                 for k in raw["bars"]["NVDA"]}
        out = feed.normalized_closes(snaps, "NVDA", date(2024, 6, 21), 40)
        self.assertEqual(len(out), 23)
        self.assertEqual(out, [_fixture_series()[k] for k in sorted(_fixture_series())])
        for a, b in zip(out, out[1:]):
            self.assertLess(abs(a / b - 1), D("0.15"), (a, b))

    def test_mixed_per_day_old_units_and_post_split_fetched(self):
        series = _fixture_series()
        raw = _raw("NVDA", _fixture("yf_nvda_split.json"))
        snaps = {}
        for k in sorted(series):
            d = date.fromisoformat(k)
            if k <= "2024-06-04":     # post-split fetch (one catch-up call): already rescaled
                snaps[d] = feed.snapshot_for_session(raw, d)
            elif k < "2024-06-10":    # fetched per day before the split: old units (x10)
                b = {**raw["bars"]["NVDA"][k], "close": series[k] * 10}
                snaps[d] = _snap(d, b, symbol="NVDA")
            else:                     # split day onward, fetched per day: new units
                snaps[d] = _snap(d, raw["bars"]["NVDA"][k], symbol="NVDA")
        out = feed.normalized_closes(snaps, "NVDA", date(2024, 6, 21), 40)
        self.assertEqual(out, [series[k] for k in sorted(series)])

    def test_check_units(self):
        d, u = date(2024, 6, 7), date(2024, 6, 7)
        splits = {date(2024, 6, 10): D(10)}
        # stored in old units, refetched after the split: expected stored / 10
        self.assertTrue(feed.check_units(d, D("1220"), u, D("122.1"), date(2024, 6, 12), splits))
        self.assertFalse(feed.check_units(d, D("1220"), u, D("1220"), date(2024, 6, 12), splits))
        # refetched before the split took effect: no division
        self.assertTrue(feed.check_units(d, D("1220"), u, D("1220"), date(2024, 6, 7), splits))
        self.assertFalse(feed.check_units(d, D("1220"), u, D("122"), date(2024, 6, 7), splits))
        # stored after the split (units_as_of on/after it): split no longer applies
        self.assertTrue(feed.check_units(d, D("122"), date(2024, 6, 11), D("122"), date(2024, 6, 12), splits))
        # a second split between retrievals compounds
        two = {date(2024, 6, 10): D(10), date(2024, 6, 11): D(2)}
        self.assertTrue(feed.check_units(d, D("1220"), u, D("61"), date(2024, 6, 12), two))
        # tolerance is 0.5%
        self.assertTrue(feed.check_units(d, D("100"), u, D("100.4"), date(2024, 6, 8), {}))
        self.assertFalse(feed.check_units(d, D("100"), u, D("100.6"), date(2024, 6, 8), {}))

    def test_split_crosscheck_nvda(self):
        series, raw = _fixture_series(), _raw("NVDA", _fixture("yf_nvda_split.json"))
        op = raw["bars"]["NVDA"]["2024-06-10"]["open"]
        sday = date(2024, 6, 10)
        # per-day prior snapshot, old units (units_as_of before the split)
        self.assertTrue(feed.split_crosscheck(series["2024-06-07"] * 10, date(2024, 6, 7), sday, D(10), op))
        # prior fetched post-split (already rescaled; units_as_of on/after the split)
        self.assertTrue(feed.split_crosscheck(series["2024-06-07"], date(2026, 12, 28), sday, D(10), op))
        # a recorded ratio of 2 against a real 10x move fails
        self.assertFalse(feed.split_crosscheck(series["2024-06-07"] * 10, date(2024, 6, 7), sday, D(2), op))
        # post-split-fetched prior: already in the open's units, ratio not re-applied; a unit mismatch
        # (prior still in old units but labelled as retrieved after the split) is caught
        self.assertTrue(feed.split_crosscheck(series["2024-06-07"], date(2026, 12, 28), sday, D(2), op))
        self.assertFalse(feed.split_crosscheck(series["2024-06-07"] * 10, date(2026, 12, 28), sday, D(10), op))

    def test_split_crosscheck_tolerance_is_25_percent(self):
        """Prior 100 (pre-split units), 2:1 -> 50 expected: open 40 gives 50 / 40 - 1 = 0.25 exactly
        (accepted); open 38.5 gives 0.2987 (refused)."""
        pre, sday = date(2027, 1, 4), date(2027, 1, 5)
        self.assertTrue(feed.split_crosscheck(D(100), pre, sday, D(2), D(40)))
        self.assertFalse(feed.split_crosscheck(D(100), pre, sday, D(2), D("38.5")))

    def test_nan_split_is_no_split(self):
        rows = [{"date": "2024-01-03", "Open": "1.0", "High": "1.0", "Low": "1.0", "Close": "1.0",
                 "Dividends": "nan", "Stock Splits": "nan"}]
        bar = feed.parse_rows(rows)["2024-01-03"]
        self.assertEqual(bar["split"], D(1))
        self.assertEqual(bar["dividend"], D(0))


class SessionUnitsTests(unittest.TestCase):
    """R15: every price used for session d is expressed in session-d units, in both directions."""

    @staticmethod
    def _catch_up_snaps() -> tuple[dict, dict]:
        series = _fixture_series()
        raw = _raw("NVDA", _fixture("yf_nvda_split.json"))
        catch = {**raw, "retrieved_utc": "2024-06-12T21:00:00+00:00"}
        snaps = {}
        for k in sorted(series):
            d = date.fromisoformat(k)
            if "2024-05-20" <= k <= "2024-06-05":   # fetched per day, old units
                b = {kk: (vv * 10 if kk in ("open", "high", "low", "close") else vv)
                     for kk, vv in raw["bars"]["NVDA"][k].items()}
                snaps[d] = _snap(d, b, symbol="NVDA")
            elif "2024-06-06" <= k <= "2024-06-11":  # one catch-up fetch on 06-12, post-split units
                snaps[d] = feed.snapshot_for_session(catch, d)
        return snaps, series

    def test_catch_up_across_split_decide_before_split(self):
        snaps, series = self._catch_up_snaps()
        keys = sorted(k for k in series if "2024-05-20" <= k <= "2024-06-06")
        out = feed.normalized_closes(snaps, "NVDA", date(2024, 6, 6), 40)
        self.assertEqual(out, [series[k] * 10 for k in keys])
        for a, b in zip(out, out[1:]):
            self.assertLess(abs(a / b - 1), D("0.15"))
        self.assertTrue(all(D(900) < c < D(1300) for c in out))

    def test_catch_up_across_split_decide_after_split(self):
        snaps, series = self._catch_up_snaps()
        keys = sorted(k for k in series if "2024-05-20" <= k <= "2024-06-11")
        out = feed.normalized_closes(snaps, "NVDA", date(2024, 6, 11), 40)
        self.assertEqual(out, [series[k] for k in keys])

    def test_bar_for_session_scales_back_to_old_units(self):
        snaps, series = self._catch_up_snaps()
        bar = feed.bar_for_session(snaps, "NVDA", date(2024, 6, 7))   # fetched post-split
        raw_bar = _raw("NVDA", _fixture("yf_nvda_split.json"))["bars"]["NVDA"]["2024-06-07"]
        for f in ("open", "high", "low", "close"):
            self.assertEqual(bar[f], raw_bar[f] * 10)
        self.assertEqual((bar["split"], bar["dividend"]), (raw_bar["split"], raw_bar["dividend"]))
        self.assertTrue(D(900) < bar["close"] < D(1300))
        # a per-day old-unit snapshot is returned unchanged; the split day itself is in new units
        self.assertEqual(feed.bar_for_session(snaps, "NVDA", date(2024, 6, 5))["close"], series["2024-06-05"] * 10)
        self.assertEqual(feed.bar_for_session(snaps, "NVDA", date(2024, 6, 10))["close"], series["2024-06-10"])

    def test_warm_up_fetched_after_split_decide_before_split(self):
        series = _fixture_series()
        raw = _raw("NVDA", _fixture("yf_nvda_split.json"))
        snaps = {date.fromisoformat(k): feed.snapshot_for_session(raw, date.fromisoformat(k))
                 for k in raw["bars"]["NVDA"]}
        self.assertEqual(len(snaps), 23)
        keys = sorted(k for k in series if k <= "2024-06-05")
        out = feed.normalized_closes(snaps, "NVDA", date(2024, 6, 5), 40)
        self.assertEqual(out, [series[k] * 10 for k in keys])

    def test_bar_for_session_missing(self):
        self.assertIsNone(feed.bar_for_session({}, "X", date(2024, 6, 7)))


if __name__ == "__main__":
    unittest.main()
