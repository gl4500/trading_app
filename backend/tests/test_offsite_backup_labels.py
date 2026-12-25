"""SA-11: section L label table and Tier 2 classification."""
import tests._isolation  # noqa: F401 - must precede any backend import
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from offsite_backup.labels import (
    FAILED,
    INSPECTION_ONLY,
    RECOVERY_POINT,
    STRUCTURAL_RECOVERY,
    UNAVAILABLE,
    Discrepancy,
    baseline_matches,
    business_diagnostics,
    compute_label,
    to_discrepancies,
)
from tests.offsite_backup_fixtures import add_trade, make_ledger_db

OK = {"R1": True, "R2": True}
D1 = Discrepancy("cash", 1, None, "lag-explained", 100.0, 90.0)
D2 = Discrepancy("shares", 1, "BKNG", "split-candidate", 1.0, 25.0)


def entry(d: Discrepancy, **kw) -> dict:
    e = d.to_dict()
    e.update(kw)
    return e


class LabelTableTests(unittest.TestCase):
    def test_failed_tier1_with_baseline_match_stays_failed(self) -> None:
        self.assertEqual(compute_label("drill", True, {"R1": False, "R2": True}, [D1], [entry(D1)]), FAILED)

    def test_untrusted_is_failed(self) -> None:
        self.assertEqual(compute_label("drill", False, OK, [], None), FAILED)

    def test_inspection_never_recovery_point(self) -> None:
        self.assertEqual(compute_label("inspection", True, OK, [], None), INSPECTION_ONLY)
        self.assertEqual(compute_label("inspection", True, {"R1": True, "R6": UNAVAILABLE}, [], None),
                         INSPECTION_ONLY)

    def test_unavailable_in_drill_mode_is_not_structural(self) -> None:
        self.assertEqual(compute_label("drill", True, {"R1": True, "R6": UNAVAILABLE}, [], None), INSPECTION_ONLY)

    def test_inspection_with_structural_failure_is_failed(self) -> None:
        self.assertEqual(compute_label("inspection", True, {"R1": False, "R6": UNAVAILABLE}, [], None), FAILED)

    def test_drill_all_true_with_discrepancy_is_structural(self) -> None:
        self.assertEqual(compute_label("drill", True, OK, [D1], None), STRUCTURAL_RECOVERY)

    def test_drill_no_discrepancies_is_recovery_point(self) -> None:
        self.assertEqual(compute_label("drill", True, OK, [], None), RECOVERY_POINT)

    def test_exact_baseline_match_allows_recovery_point(self) -> None:
        self.assertEqual(compute_label("drill", True, OK, [D1, D2], [entry(D1), entry(D2)]), RECOVERY_POINT)

    def test_same_count_different_discrepancies_no_match(self) -> None:
        other = Discrepancy("shares", 2, "CRWD", "split-candidate", 4.0, 16.0)
        self.assertEqual(compute_label("drill", True, OK, [D1, D2], [entry(D1), entry(other)]), STRUCTURAL_RECOVERY)

    def test_baseline_cannot_conceal_new_discrepancy(self) -> None:
        new = Discrepancy("cash", 3, None, "unexplained", 1.0, 2.0)
        self.assertEqual(compute_label("drill", True, OK, [D1, new], [entry(D1)]), STRUCTURAL_RECOVERY)

    def test_baseline_value_outside_tolerance_no_match(self) -> None:
        self.assertEqual(compute_label("drill", True, OK, [D1], [entry(D1, observed=90.5, tolerance=0.1)]),
                         STRUCTURAL_RECOVERY)
        self.assertEqual(compute_label("drill", True, OK, [D1], [entry(D1, observed=90.05, tolerance=0.1)]),
                         RECOVERY_POINT)

    def test_heuristic_categories_never_earn_recovery_point_without_baseline(self) -> None:
        for cat in ("lag-explained", "split-candidate", "missing-performance"):
            d = Discrepancy("cash", 1, None, cat, 1.0, 2.0)
            self.assertEqual(compute_label("drill", True, OK, [d], None), STRUCTURAL_RECOVERY, cat)


class Tier2Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        make_ledger_db(self.db)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cats(self):
        return {(r["check"], r["agent_id"], r["symbol"]): r["category"] for r in business_diagnostics(self.db)}

    def test_consistent_ledger_matches(self) -> None:
        self.assertEqual(self.cats(), {("cash", 1, None): "match", ("cash", 2, None): "zero-trade-clean"})

    def test_zero_trade_agent_clean(self) -> None:
        self.assertEqual(self.cats()[("cash", 2, None)], "zero-trade-clean")

    def test_trade_before_performance_is_lag(self) -> None:
        add_trade(self.db, 1, "AAA", "SELL", 2, 12, "2026-12-03T10:00:00")
        c = self.cats()
        self.assertEqual(c[("cash", 1, None)], "lag-explained")
        self.assertEqual(c[("shares", 1, "AAA")], "lag-explained")

    def test_partial_position_persistence_classified(self) -> None:
        con = sqlite3.connect(self.db)
        con.execute("UPDATE portfolios SET shares = 5 WHERE agent_id = 1")
        con.commit()
        con.close()
        self.assertEqual(self.cats()[("shares", 1, "AAA")], "unexplained")

    def test_genuine_cash_inconsistency_unexplained(self) -> None:
        make_ledger_db(self.db, consistent=False)
        self.assertEqual(self.cats()[("cash", 1, None)], "unexplained")

    def test_nonfinite_value_unexplained(self) -> None:
        con = sqlite3.connect(self.db)
        con.execute("UPDATE performance SET cash = ? WHERE agent_id = 1", (float("inf"),))
        con.commit()
        con.close()
        self.assertEqual(self.cats()[("cash", 1, None)], "unexplained")

    def test_split_candidate_classified(self) -> None:
        con = sqlite3.connect(self.db)
        con.execute("UPDATE portfolios SET shares = 24 WHERE agent_id = 1")  # 4:1 of 6
        con.commit()
        con.close()
        self.assertEqual(self.cats()[("shares", 1, "AAA")], "split-candidate")

    def test_missing_performance(self) -> None:
        con = sqlite3.connect(self.db)
        con.execute("DELETE FROM performance")
        con.commit()
        con.close()
        self.assertEqual(self.cats()[("cash", 1, None)], "missing-performance")

    def test_to_discrepancies_excludes_match_and_clean(self) -> None:
        self.assertEqual(to_discrepancies(business_diagnostics(self.db)), [])


class HelperTests(unittest.TestCase):
    """Mutation-guided: boundaries and branches of the label helpers (Cosmic Ray survivors)."""

    def test_close_none_handling(self) -> None:
        from offsite_backup.labels import _close
        self.assertTrue(_close(None, None, 0.0))
        self.assertFalse(_close(None, 1.0, 10.0))
        self.assertFalse(_close(1.0, None, 10.0))
        self.assertTrue(_close(1.0, 1.5, 0.5))   # boundary is inclusive
        self.assertFalse(_close(1.0, 1.51, 0.5))
        self.assertFalse(_close(1.0, -1.0, 0.5))  # uses the difference, not a remainder

    def test_baseline_each_identity_field_must_match_exactly(self) -> None:
        from offsite_backup.labels import baseline_matches
        d = Discrepancy("shares", 2, "BBB", "split-candidate", 4.0, 16.0)
        self.assertTrue(baseline_matches(d, d.to_dict()))
        for field, lo, hi in (("check", "cash", "zzz"), ("agent_id", 1, 3), ("symbol", "AAA", "CCC"),
                              ("category", "lag-explained", "unexplained")):
            for bad in (lo, hi):
                self.assertFalse(baseline_matches(d, entry(d, **{field: bad})), (field, bad))

    def test_baseline_default_tolerance_is_tight(self) -> None:
        from offsite_backup.labels import baseline_matches
        d = Discrepancy("cash", 1, None, "lag-explained", 100.0, 90.0)
        self.assertTrue(baseline_matches(d, entry(d, observed=90.0 + 1e-10)))
        self.assertFalse(baseline_matches(d, entry(d, observed=90.0 + 1e-6)))
        self.assertFalse(baseline_matches(d, entry(d, expected=None)))

    def test_label_rejects_falsy_non_bool_and_unknown_mode(self) -> None:
        self.assertEqual(compute_label("drill", True, {"R1": 0}, [], None), INSPECTION_ONLY)
        self.assertEqual(compute_label("drill", True, {"R1": 1}, [], None), INSPECTION_ONLY)
        self.assertEqual(compute_label("zzz", True, OK, [], None), INSPECTION_ONLY)
        self.assertEqual(compute_label("a", True, OK, [], None), INSPECTION_ONLY)

    def test_finite(self) -> None:
        from offsite_backup.labels import _finite
        self.assertTrue(_finite(None, 1, 2.5))
        self.assertFalse(_finite(float("nan")))
        self.assertFalse(_finite(1.0, float("-inf")))
        self.assertFalse(_finite("1"))

    def test_replay_cutoff_skips_only_later_trades_and_continues(self) -> None:
        from offsite_backup.labels import _replay
        trades = [("A", "BUY", 1, 10, "t2"), ("A", "BUY", 1, 10, "t3"), ("A", "BUY", 1, 10, "t1")]
        cash, shares, ok = _replay(trades, "t2")
        self.assertEqual((cash, shares["A"], ok), (100000 - 20, 2, True))  # t2 == cutoff kept, t3 skipped, t1 kept

    def test_replay_nonfinite_flags_and_continues(self) -> None:
        from offsite_backup.labels import _replay
        cash, shares, ok = _replay([("A", "BUY", float("nan"), 10, "t1"), ("B", "BUY", 2, 5, "t2")], None)
        self.assertFalse(ok)
        self.assertEqual((cash, shares), (100000 - 10, {"B": 2}))

    def test_replay_actions_case_insensitive_and_others_ignored(self) -> None:
        from offsite_backup.labels import _replay
        cash, shares, _ = _replay([("A", "buy", 3, 10, "t"), ("A", "Sell", 1, 12, "t"), ("A", "HOLD", 5, 1, "t"),
                                   ("A", "CANCEL", 5, 1, "t"), ("A", None, 5, 1, "t")], None)
        self.assertEqual((cash, shares["A"]), (100000 - 30 + 12, 2))

    def test_split_ratio(self) -> None:
        from offsite_backup.labels import _is_split_ratio
        self.assertTrue(_is_split_ratio(6, 24))
        self.assertTrue(_is_split_ratio(24, 6))
        self.assertTrue(_is_split_ratio(10, 20))     # exactly 2:1 qualifies
        self.assertTrue(_is_split_ratio(-6, -24))
        self.assertFalse(_is_split_ratio(10, 15))    # 1.5 not a split
        self.assertFalse(_is_split_ratio(10, 10))
        self.assertFalse(_is_split_ratio(10, 25.5))  # 2.55 not integer
        self.assertFalse(_is_split_ratio(10, 30.001))  # 3.0001 off by more than tolerance
        self.assertTrue(_is_split_ratio(10, 30.000001))
        self.assertFalse(_is_split_ratio(0, 24))
        self.assertFalse(_is_split_ratio(24, 0))
        self.assertFalse(_is_split_ratio(1e-7, 5))

    def test_split_ratio_near_one_is_not_a_split(self) -> None:
        """X-34 (Codex job e11f6175): a ratio just above 1 is near an integer but is never a split."""
        from offsite_backup.labels import SHARE_TOL, _is_split_ratio
        self.assertGreater(abs(1000.0005 - 1000), SHARE_TOL)  # a real share discrepancy, not rounding noise
        self.assertFalse(_is_split_ratio(1000, 1000.0005))
        self.assertFalse(_is_split_ratio(1000.0005, 1000))

    def test_split_ratio_exact_lower_threshold_qualifies(self) -> None:
        """X-34 (Codex job 864a7c6c): r equal to the computed 2 - 1e-9 threshold is accepted (>=, not >)."""
        from offsite_backup.labels import _is_split_ratio
        r = 2 - 1e-9
        self.assertEqual(max(1, r) / min(1, r), r)  # division by 1 keeps the exact threshold value
        self.assertTrue(_is_split_ratio(1, r))

    def results(self, trades, perf, positions):
        from offsite_backup.labels import _agent_results
        return {(r["check"], r["symbol"]): r for r in _agent_results(7, trades, perf, positions)}

    def test_zero_trade_with_positions_unexplained(self) -> None:
        r = self.results([], None, {"A": 1.0})
        self.assertEqual(r[("cash", None)]["category"], "unexplained")
        self.assertEqual(self.results([], (100000.0, "t"), {})[("cash", None)]["category"], "zero-trade-clean")
        self.assertEqual(self.results([], (100000.02, "t"), {})[("cash", None)]["category"], "unexplained")
        self.assertEqual(self.results([], (100000.01, "t"), {})[("cash", None)]["category"], "zero-trade-clean")

    def test_cash_tolerance_and_expected_value(self) -> None:
        t = [("A", "BUY", 1, 10, "t1")]
        r = self.results(t, (99990.01, "t9"), {"A": 1})[("cash", None)]
        self.assertEqual((r["category"], r["expected"], r["observed"]), ("match", 99990.0, 99990.01))
        self.assertEqual(self.results(t, (99990.02, "t9"), {"A": 1})[("cash", None)]["category"], "unexplained")

    def test_nonfinite_perf_or_trades_unexplained_with_none_expected(self) -> None:
        r = self.results([("A", "BUY", float("inf"), 10, "t1")], (99990.0, "t9"), {})[("cash", None)]
        self.assertEqual((r["category"], r["expected"]), ("unexplained", None))
        r2 = self.results([("A", "BUY", 1, 10, "t1")], (float("nan"), "t9"), {"A": 1})[("cash", None)]
        self.assertEqual(r2["category"], "unexplained")

    def test_symbol_only_in_positions_or_only_in_trades(self) -> None:
        t = [("A", "BUY", 1, 10, "t1")]
        r = self.results(t, (99990.0, "t9"), {"A": 1, "Z": 3})
        self.assertEqual((r[("shares", "Z")]["expected"], r[("shares", "Z")]["observed"]), (0.0, 3))
        r2 = self.results(t, (99990.0, "t9"), {})
        self.assertEqual((r2[("shares", "A")]["expected"], r2[("shares", "A")]["observed"]), (1, 0.0))
        self.assertNotIn(("shares", "A"), r)  # matching symbol produces no row

    def test_share_tolerance_boundary_and_lag(self) -> None:
        t = [("A", "BUY", 5, 10, "t1"), ("A", "SELL", 2, 10, "t3")]
        self.assertNotIn(("shares", "A"), self.results(t, (99980.0, "t9"), {"A": 3 + 1e-7}))
        self.assertEqual(self.results(t, (99980.0, "t9"), {"A": 3.01})[("shares", "A")]["category"], "unexplained")
        lag = self.results(t, (99950.0, "t2"), {"A": 5})
        self.assertEqual(lag[("shares", "A")]["category"], "lag-explained")
        self.assertEqual(lag[("cash", None)]["category"], "lag-explained")
        self.assertEqual(self.results(t, (99950.0, "t2"), {"A": 5.01})[("shares", "A")]["category"], "unexplained")


class ShareToleranceExactBoundaryTests(unittest.TestCase):
    """X-34: pin <= (not <) at exactly SHARE_TOL, using a tolerance whose arithmetic is exact in binary."""

    def setUp(self) -> None:
        from offsite_backup import labels
        patcher = mock.patch.object(labels, "SHARE_TOL", 0.5)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.labels = labels

    def rows(self, perf, positions):
        t = [("A", "BUY", 5, 10, "t1"), ("A", "SELL", 2, 10, "t3")]
        return {(r["check"], r["symbol"]): r for r in self.labels._agent_results(1, t, perf, positions)}

    def test_match_inclusive_at_tolerance(self) -> None:
        self.assertNotIn(("shares", "A"), self.rows((99980.0, "t9"), {"A": 3.5}))   # |3-3.5| == 0.5
        self.assertIn(("shares", "A"), self.rows((99980.0, "t9"), {"A": 3.625}))    # 0.625 > 0.5

    def test_lag_inclusive_at_tolerance(self) -> None:
        self.assertEqual(self.rows((99950.0, "t2"), {"A": 5.5})[("shares", "A")]["category"], "lag-explained")
        self.assertEqual(self.rows((99950.0, "t2"), {"A": 5.625})[("shares", "A")]["category"], "unexplained")

    def test_split_ratio_ignores_values_below_tolerance(self) -> None:
        self.assertFalse(self.labels._is_split_ratio(0.25, 0.5))
        self.assertTrue(self.labels._is_split_ratio(0.5, 1.0))


class LabelsRound3GapTests(unittest.TestCase):
    """X-34 round 3 survivors in labels.py."""

    def test_zero_tolerance_is_valid(self) -> None:
        from offsite_backup.labels import valid_tolerance
        self.assertTrue(valid_tolerance(0))
        self.assertTrue(valid_tolerance(0.0))

    def test_discrepancy_is_immutable(self) -> None:
        import dataclasses
        with self.assertRaises(dataclasses.FrozenInstanceError):
            D1.observed = 1.0

    def test_unknown_actions_ignored_in_replay(self) -> None:
        from offsite_backup.labels import STARTING_CASH, _replay
        cash, held, finite = _replay([("A", "SHORT", 5, 10, "t1"), ("A", "SPLIT", 2, 1, "t2"), ("A", None, 1, 1, "t3")],
                                     None)
        self.assertEqual((cash, held, finite), (STARTING_CASH, {}, True))

    def test_split_ratio_edges(self) -> None:
        from offsite_backup import labels
        with mock.patch.object(labels, "SHARE_TOL", 0.5):
            self.assertTrue(labels._is_split_ratio(1.0, 0.5))      # smaller value exactly at tolerance is usable
        self.assertFalse(labels._is_split_ratio(1.0, -1.0))         # ratio 1 is not a split
        self.assertTrue(labels._is_split_ratio(1.0, 2.9999999))     # just under a whole ratio
        self.assertFalse(labels._is_split_ratio(1.0, 2.5))

    def test_expected_cash_rounded_to_6_places(self) -> None:
        from offsite_backup.labels import STARTING_CASH, _agent_results
        r = {(x["check"], x["symbol"]): x for x in _agent_results(1, [("A", "BUY", 1, 0.1234567891, "t1")],
                                                                    (1.0, "t9"), {"A": 1})}
        self.assertEqual(r[("cash", None)]["expected"], round(STARTING_CASH - 0.1234567891, 6))

    def test_symbol_bought_after_snapshot_is_lag_explained(self) -> None:
        from offsite_backup.labels import _agent_results
        r = {(x["check"], x["symbol"]): x for x in _agent_results(
            1, [("B", "BUY", 1, 10, "t1"), ("A", "BUY", 5, 10, "t3")], (99990.0, "t2"), {"B": 1})}
        self.assertEqual(r[("shares", "A")]["category"], "lag-explained")

    def test_baseline_schema_each_field_alone(self) -> None:
        from offsite_backup.labels import baseline_problems
        ok = {"check": "cash", "agent_id": 1, "symbol": None, "category": "lag-explained", "expected": None,
              "observed": 2.0}
        self.assertEqual(baseline_problems({"version": 1, "entries": [ok]}), [])
        self.assertEqual(baseline_problems({"version": 2, "entries": [{**ok, "symbol": "AAA", "expected": 1}]}), [])
        for k, v in (("check", 1), ("category", None), ("agent_id", "1"), ("agent_id", True), ("symbol", 5),
                     ("expected", float("nan")), ("observed", "2"), ("expected", True)):
            self.assertTrue(baseline_problems({"version": 1, "entries": [{**ok, k: v}]}), f"{k}={v!r}")

    def test_nonfinite_trade_never_matches_even_if_finite_rows_do(self) -> None:
        from offsite_backup.labels import STARTING_CASH, _agent_results
        r = {(x["check"], x["symbol"]): x for x in _agent_results(
            1, [("A", "BUY", float("inf"), 10, "t1")], (STARTING_CASH, "t9"), {})}
        self.assertEqual((r[("cash", None)]["category"], r[("cash", None)]["expected"]), ("unexplained", None))

    def test_baseline_match_with_large_agent_id(self) -> None:
        big = int("1000")  # outside CPython's small-int cache, as ids read from a file or DB are
        d = Discrepancy("cash", big, None, "lag-explained", 100.0, 90.0)
        self.assertTrue(baseline_matches(d, {**d.to_dict(), "agent_id": int("1000")}))

    def test_baseline_schema_reports_every_bad_entry(self) -> None:
        from offsite_backup.labels import baseline_problems
        ok = {"check": "cash", "agent_id": 1, "symbol": None, "category": "x", "expected": 1.0, "observed": 2.0}
        probs = baseline_problems({"version": 1, "entries": [{"check": "cash"}, {**ok, "tolerance": -1}]})
        self.assertTrue(any(p.startswith("entry 0") for p in probs), probs)
        self.assertTrue(any(p.startswith("entry 1") for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
