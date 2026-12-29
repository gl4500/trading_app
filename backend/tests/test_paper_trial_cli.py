"""Tests for paper_trial.start_record, paper_trial.verdict and the CLI (paper_trial.__main__).

No network: in-process CLI calls inject a scripted FakeFeed and a fixed clock through
``main(argv, feed=..., clock=...)``; subprocess calls set PAPER_TRIAL_OFFLINE=1, so any fetch would
raise instead of reaching the vendor (the refusal paths under test never fetch). Every trial root is
a fresh subdirectory of tempfile.gettempdir()/paper_trial_cli_tests.

Verdict tests use scripted session payloads (pure ``verdict.compute``); the reconciliation test runs
the real engine to a short T through the CLI.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import contextlib
import io
import json
import os
import shutil
import subprocess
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
from paper_trial import engine, feed, start_record, store, verdict
from paper_trial.params import CASES, WITHDRAWAL

D = Decimal
RUNTIME = r"C:\Users\gl450\trading_app\runtime\python\python.exe"
BACKEND = Path(__file__).resolve().parent.parent
PKG = BACKEND / "paper_trial"
TMP = Path(tempfile.gettempdir()) / "paper_trial_cli_tests"
NY = ZoneInfo("America/New_York")
SYMS = ["AAA", "BBB", "CCC"]
ALL = SYMS + ["SPY"]
BASE = {"AAA": ("100", "101"), "BBB": ("50", "51"), "CCC": ("200", "202"), "SPY": ("400", "400")}
KEYS = [f"{a}:{c}" for a in ("A_mr_proxy", "B_mr_proxy_p13", "C_spy") for c in CASES]
INIT_AT = datetime(2027, 1, 1, 12, 0, tzinfo=NY)  # a holiday: last completed session 2026-12-31
T0 = date(2027, 1, 4)
S = cal.sessions_between(T0, date(2027, 1, 11))  # Jan 4, 5, 6, 7, 8, 11


def at(d: date, hour: int = 19, minute: int = 0):
    return lambda: datetime(d.year, d.month, d.day, hour, minute, tzinfo=NY)


def bar(o: str) -> dict:
    return {"open": D(o), "high": D(o), "low": D(o), "close": D(o), "split": D(1), "dividend": D(0)}


def world(start: date, end: date) -> dict:
    w = {s: {} for s in ALL}
    for i, d in enumerate(cal.sessions_between(start, end)):
        for s in ALL:
            w[s][d] = bar(BASE[s][i % 2])
    return w


WORLD = world(cal.previous_sessions(T0, 70)[0], date(2027, 2, 26))


class FakeFeed:
    """Vendor stand-in: stored bars of [start, end], retrieved at end 22:00 UTC; `hide` drops dates."""

    def __init__(self, w: dict = WORLD, hide: tuple = ()) -> None:
        self.w, self.hide, self.calls = w, set(hide), []

    def fetch(self, symbols, start, end):
        self.calls.append((start, end))
        bars = {s: {d.isoformat(): dict(b) for d, b in self.w.get(s, {}).items()
                    if start <= d <= end and d not in self.hide} for s in symbols}
        return {"request": {"symbols": list(symbols), "start": start.isoformat(), "end": end.isoformat(),
                            "auto_adjust": False, "actions": True},
                "retrieved_utc": f"{end.isoformat()}T22:00:00+00:00", "yfinance_version": "fake",
                "bars": bars}


def run_cli(argv, feed_=None, clock=None) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, feed=feed_, clock=clock)
    return code, out.getvalue() + err.getvalue()


def run_sub(argv, cwd: Path = BACKEND, pythonpath: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = pythonpath or str(BACKEND.parent / "site-packages")
    env["PAPER_TRIAL_OFFLINE"] = "1"
    return subprocess.run([RUNTIME, "-m", "paper_trial", *argv], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def files_in(root: Path, sub: str) -> dict:
    d = root / sub
    return {p.name: p.read_bytes() for p in sorted(d.iterdir())} if d.is_dir() else {}


class _Roots(unittest.TestCase):
    def setUp(self):
        self.base = TMP / uuid.uuid4().hex
        self.base.mkdir(parents=True)
        self.universe = self.base / "universe.txt"
        self.universe.write_text("# test universe\nAAA\nBBB\n\nCCC\n", encoding="utf-8")
        self.root = self.base / "trial"

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def init(self) -> None:
        code, out = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                            FakeFeed(), lambda: INIT_AT)
        self.assertEqual(code, 0, out)

    def run_to(self, d: date, feed_=None) -> tuple[int, str]:
        return run_cli(["run", "--root", str(self.root)], feed_ or FakeFeed(), at(d))


class InitTests(_Roots):
    def test_init_queues_spy_and_withdraws(self):
        self.init()
        init = engine.load_init(self.root)
        self.assertEqual((init["t0"], init["T"], init["universe"]), ("2027-01-04", "2028-01-03", SYMS))
        for key in KEYS:
            st = init["books"][key]["state"]
            self.assertEqual((D(st["cash"]), D(st["units"]), st["withdrawn"]), (D(90000), D(900), True))
            want = [{"kind": "entry", "symbol": "SPY", "shares": None, "z": None}] if key.startswith("C_spy") else []
            self.assertEqual(init["books"][key]["orders"], want)
        warm = cal.previous_sessions(T0, 60)
        self.assertEqual(feed.stored_sessions(self.root), warm)
        self.assertFalse((self.root / "sessions").exists())
        rec = store.read(self.root / "start_record.json")
        self.assertEqual(set(rec["code"]), {p.name for p in PKG.glob("*.py")})
        for name, sha in rec["code"].items():
            self.assertEqual(sha, start_record.sha256_file(PKG / name))
        self.assertEqual(rec["universe"]["sha256"], start_record.sha256_file(self.universe))
        self.assertEqual(rec["universe"]["symbols"], SYMS)
        self.assertEqual(rec["init_sha256"], start_record.sha256_file(self.root / "init.json"))
        self.assertEqual(rec["design_sha256"], "3df36d8c498a0e97abc1699cce649a6e0f55eb807f194c8ea8fbaa188c82ab68")
        self.assertEqual(rec["p13_source_sha"], "562c0c3331439f4c9c6617f1c1bd3d4b9dd15cd5")
        self.assertEqual(set(rec["libraries"]), {"pandas", "numpy", "yfinance", "curl_cffi", "requests", "tzdata"})
        self.assertEqual((rec["t0"], rec["T"]), ("2027-01-04", "2028-01-03"))
        self.assertEqual(rec["labels"]["A_mr_proxy"], "MR daily proxy")
        self.assertIn("no Bayes exit", " ".join(rec["exceptions"]))
        self.assertEqual(len(rec["research_assumptions"]), 2)
        self.assertEqual(rec["params"]["WITHDRAWAL"], "10000")
        self.assertIn("head", rec["git"])
        self.assertEqual(sorted(rec["data"]), [d.isoformat() for d in warm])
        self.assertEqual(start_record.verify_start_record(self.root), [])
        before = tree(self.root)
        code, _ = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                          FakeFeed(), lambda: INIT_AT)
        self.assertEqual(code, 2)
        self.assertEqual(tree(self.root), before)

    def test_init_refuses_before_warmup_close_and_spy(self):
        """10:00 ET on session 2027-01-05: that session is not complete -> exit 1, nothing created.
        A universe containing SPY -> exit 1, nothing created."""
        code, _ = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                          FakeFeed(), at(date(2027, 1, 5), 10))
        self.assertEqual(code, 1)
        self.assertFalse(self.root.exists())
        self.universe.write_text("AAA\nSPY\n", encoding="utf-8")
        code, _ = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                          FakeFeed(), lambda: INIT_AT)
        self.assertEqual(code, 1)
        self.assertFalse(self.root.exists())

    def test_init_warmup_unavailable_exit_4(self):
        code, _ = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                          FakeFeed(hide={cal.previous_sessions(T0, 1)[0]}), lambda: INIT_AT)
        self.assertEqual(code, 4)
        self.assertFalse(self.root.exists())


class RunTests(_Roots):
    def test_last_completed_session(self):
        self.assertEqual(cli.last_completed(at(S[2], 17, 59)()), S[1])
        self.assertEqual(cli.last_completed(at(S[2], 18, 0)()), S[2])
        self.assertEqual(cli.last_completed(at(date(2027, 1, 9), 3)()), S[4])  # Saturday

    def test_run_processes_due_sessions_and_rechecks(self):
        self.init()
        code, out = self.run_to(S[2])
        self.assertEqual(code, 0, out)
        self.assertEqual(store.SessionStore(self.root).processed(), S[:3])
        code, out = run_cli(["run", "--root", str(self.root)], FakeFeed(), at(S[4], 17))  # S4 not due
        self.assertEqual(code, 0, out)
        self.assertEqual(store.SessionStore(self.root).processed(), S[:4])
        self.assertFalse((self.root / "incidents").exists())
        self.assertFalse((self.root / "lock").exists())
        code, out = run_cli(["status", "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["last_session"], S[3].isoformat())

    def test_run_data_unavailable_exit_4(self):
        self.init()
        self.run_to(S[0])
        before = files_in(self.root, "sessions")
        code, _ = self.run_to(S[2], FakeFeed(hide={S[1], S[2]}))
        self.assertEqual(code, 4)
        self.assertEqual(files_in(self.root, "sessions"), before)
        inc = list(files_in(self.root, "incidents").values())
        self.assertEqual(len(inc), 1)
        self.assertEqual(json.loads(inc[0])["kind"], "data_unavailable")

    def test_run_refuses_on_source_change(self):
        """The CLI runs from a byte-copy of the package; after one file of the copy changes, run exits 2,
        writes one new incident file naming it, and leaves the session files untouched."""
        self.init()
        self.assertEqual(self.run_to(S[1])[0], 0)
        copy = self.base / "code"
        shutil.copytree(PKG, copy / "paper_trial", ignore=shutil.ignore_patterns("__pycache__"))
        # Baseline (review 6 Minor 6): `report` from the unchanged copy runs the same integrity check and
        # never consults the clock or the feed, so its exit code is exactly 0 at any real date.
        ok = run_sub(["report", "--root", str(self.root)], cwd=copy,
                     pythonpath=str(copy) + os.pathsep + str(BACKEND.parent / "site-packages"))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertEqual(json.loads(ok.stdout)["integrity_problems"], [])
        self.assertFalse((self.root / "incidents").exists())
        with open(copy / "paper_trial" / "calendar.py", "a", encoding="utf-8") as fh:
            fh.write("# changed after init\n")
        before = files_in(self.root, "sessions")
        r = run_sub(["run", "--root", str(self.root)], cwd=copy,
                    pythonpath=str(copy) + os.pathsep + str(BACKEND.parent / "site-packages"))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(files_in(self.root, "sessions"), before)
        inc = list(files_in(self.root, "incidents").values())
        self.assertEqual(len(inc), 1)
        self.assertIn("calendar.py", inc[0].decode())
        self.assertFalse((self.root / "lock").exists())

    def _tamper_record(self, mutate) -> None:
        path = self.root / "start_record.json"
        rec = store.read(path)
        mutate(rec)
        store.write_atomic(path, rec)

    def test_run_refuses_on_library_version_change(self):
        """The installed pandas differs from the recorded one (record edited to an older version)."""
        self.init()
        self.run_to(S[0])
        self._tamper_record(lambda r: r["libraries"].__setitem__("pandas", "0.0.1"))
        before = files_in(self.root, "sessions")
        r = run_sub(["run", "--root", str(self.root)])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(files_in(self.root, "sessions"), before)
        inc = list(files_in(self.root, "incidents").values())
        self.assertEqual(len(inc), 1)
        self.assertIn("pandas", inc[0].decode())

    def test_universe_file_change_refused(self):
        self.init()
        self.universe.write_text("AAA\nBBB\nCCC\nDDD\n", encoding="utf-8")
        self.assertTrue(any("universe" in p for p in start_record.verify_start_record(self.root)))
        r = run_sub(["run", "--root", str(self.root)])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)

    def test_replay_detects_terminal_file_edit(self):
        self.init()
        self.run_to(S[2])
        path = self.root / "sessions" / f"{S[2].isoformat()}.json"
        p = store.read(path)
        p["books"]["B_mr_proxy_p13:base_base"]["valuation"]["B"] += 1
        store.write_atomic(path, p)
        self.assertEqual(store.SessionStore(self.root).verify_chain(), [])  # chain alone cannot see it
        before = files_in(self.root, "sessions")
        r = run_sub(["run", "--root", str(self.root)])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(files_in(self.root, "sessions"), before)
        inc = list(files_in(self.root, "incidents").values())
        self.assertEqual(len(inc), 1)
        self.assertIn(f"{S[2].isoformat()}: replay", inc[0].decode())

    def test_snapshot_tamper_detected(self):
        self.init()
        self.run_to(S[2])
        path = self.root / "data" / f"{S[1].isoformat()}.json"
        snap = store.read(path)
        snap["bars"]["AAA"]["close"] = D("99.5")
        store.write_atomic(path, snap)
        r = run_sub(["run", "--root", str(self.root)])
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        inc = list(files_in(self.root, "incidents").values())
        self.assertIn(f"snapshot {S[1].isoformat()}", inc[0].decode())

    def test_concurrent_run_exit_3(self):
        """Lock held by another process: exit 3 and no file in the root changes; unlock prints the lock
        contents, then removes it."""
        self.init()
        self.run_to(S[0])
        (self.root / "lock").write_text('{"pid": 424242, "started_utc": "2027-01-05T23:00:00+00:00"}',
                                        encoding="utf-8")
        before = tree(self.root)
        r = run_sub(["run", "--root", str(self.root)])
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertEqual(tree(self.root), before)
        code, out = run_cli(["unlock", "--root", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("424242", out)
        self.assertFalse((self.root / "lock").exists())

    def test_import_closure_clean(self):
        code = ("import json, sys, paper_trial, paper_trial.__main__, paper_trial.engine, "
                "paper_trial.verdict, paper_trial.start_record; print(json.dumps(sorted(sys.modules)))")
        env = dict(os.environ, PYTHONPATH=str(BACKEND.parent / "site-packages"))
        r = subprocess.run([RUNTIME, "-c", code], cwd=str(BACKEND), env=env, capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr)
        mods = json.loads(r.stdout)
        bad = [m for m in mods if m in ("config", "database", "main")
               or m.split(".")[0] in ("agents", "loops", "yfinance")]  # pandas: signals.py (z-score)
        self.assertEqual(bad, [])


# ---------------------------------------------------------------- scripted verdicts

SESS = cal.sessions_between(T0, date(2027, 12, 31))[:210]


def mini(specs: dict) -> tuple[dict, list[dict]]:
    """Scripted trial over SESS. specs: case -> {"finals": (A, B, C), "episodes": n, "stopped_b": bool,
    "incident": (arm, session index) | None, "reconciled": bool}. B's book holds one symbol per session
    for j < 200: S{min(j // 2, n - 1)} (n episodes, n symbols, 200 marked sessions); flat after."""
    init = {"t0": SESS[0].isoformat(), "T": SESS[-1].isoformat(), "universe": [],
            "books": {k: {"state": {"positions": []}} for k in KEYS}}
    payloads = []
    for j, d in enumerate(SESS):
        books, incidents = {}, []
        for case, sp in specs.items():
            for arm, short in (("A_mr_proxy", "A"), ("B_mr_proxy_p13", "B"), ("C_spy", "C")):
                key = f"{arm}:{case}"
                pos = []
                if short == "B" and j < 200:
                    pos = [{"symbol": f"S{min(j // 2, sp.get('episodes', 100) - 1):03d}"}]
                stopped = short == "B" and sp.get("stopped_b", False) and j >= 150
                fin = None
                if j == len(SESS) - 1:
                    f = D(sp["finals"]["ABC".index(short)])
                    fin = {"final": f, "B_T": f - WITHDRAWAL, "cash_after": f - WITHDRAWAL, "receivables": D(0),
                           "tax_paid": D(0), "reconciled": sp.get("reconciled", True)}
                books[key] = {"state": {"positions": pos, "stopped": stopped, "trades": []},
                              "valuation": {"B": D(90000), "dd_a": D(j) / 1000, "dd_b": D(j) / 2000,
                                            "stopped": stopped},
                              "final": fin, "frozen": {}}
                inc = sp.get("incident")
                if inc and inc[0] == short and inc[1] == j:
                    incidents.append({"session": d.isoformat(), "symbol": pos[0]["symbol"] if pos else "SPY",
                                      "kind": "stale_mark", "books": [key]})
        payloads.append({"session": d.isoformat(), "incidents": incidents,
                         "notes": [{"session": d.isoformat(), "symbol": "ZZZ", "kind": "data_gap",
                                    "cause": "missing_bar"}] if j == 3 else [],
                         "books": books})
    return init, payloads


PASS = {"finals": ("100000", "102000", "101999.99")}
RISK = {"finals": ("100000", "90000", "95000"), "episodes": 99, "stopped_b": True}
ECON_A = {"finals": ("100000", "101999.99", "90000")}
ECON_C = {"finals": ("100000", "102000", "102000"), "episodes": 99}
INCONC = {"finals": ("100000", "102000", "101999.99"), "episodes": 99}
INVALID = {"finals": ("100000", "102000", "101999.99"), "stopped_b": True, "incident": ("B", 5)}


class VerdictTests(unittest.TestCase):
    def test_verdict_exact_labels(self):
        """Six mini-trials (all four cases alike) -> exact label per case and overall; precedence:
        RISK_FAIL beats ECON and short coverage; ECON beats short coverage; INVALID beats RISK_FAIL; a
        data_gap note never invalidates. Mixed cases -> overall = worst."""
        for label, sp in (("PASS", PASS), ("RISK_FAIL", RISK), ("ECON_FAIL", ECON_A), ("ECON_FAIL", ECON_C),
                          ("INCONCLUSIVE", INCONC), ("INVALID", INVALID)):
            with self.subTest(label=label, spec=sp):
                v = verdict.compute(*mini({c: sp for c in CASES}), [])
                self.assertEqual(v["status"], "FINAL")
                self.assertEqual({c: v["cases"][c]["verdict"] for c in CASES}, {c: label for c in CASES})
                self.assertEqual(v["overall"], label)
        mixed = {"base_base": PASS, "base_adverse": INCONC, "stress_base": ECON_A, "stress_adverse": RISK}
        self.assertEqual(verdict.compute(*mini(mixed), [])["overall"], "RISK_FAIL")
        mixed["base_adverse"] = INVALID
        self.assertEqual(verdict.compute(*mini(mixed), [])["overall"], "INVALID")

    def test_verdict_figures(self):
        v = verdict.compute(*mini({c: PASS for c in CASES}), [])
        c = v["cases"]["base_base"]
        self.assertEqual((c["final_A"], c["final_B"], c["final_C"]), (D(100000), D(102000), D("101999.99")))
        self.assertEqual((c["episodes"], c["symbols"], c["marked_sessions"]), (100, 100, 200))
        self.assertEqual((c["incidents"], c["reconciled"]), (0, True))
        self.assertEqual(c["dd_b_max"]["B"], D(209) / 2000)
        self.assertEqual(c["dd_a_max"]["A"], D(209) / 1000)
        self.assertEqual(c["stopped"], {"A": False, "B": False, "C": False})
        self.assertEqual(v["notes"], 1)
        bad = verdict.compute(*mini({c: INVALID for c in CASES}), [])["cases"]["base_base"]
        self.assertEqual((bad["marked_sessions"], bad["incidents"], bad["stopped"]["B"]), (199, 1, True))
        short = verdict.compute(*mini({c: INCONC for c in CASES}), [])["cases"]["base_base"]
        self.assertEqual((short["episodes"], short["symbols"], short["marked_sessions"]), (99, 99, 200))

    def test_incident_on_any_book_reconciliation_and_integrity_invalidate(self):
        sp = dict(PASS, incident=("C", 7))
        self.assertEqual(verdict.compute(*mini({c: sp for c in CASES}), [])["overall"], "INVALID")
        sp = dict(PASS, reconciled=False)
        self.assertEqual(verdict.compute(*mini({c: sp for c in CASES}), [])["overall"], "INVALID")
        v = verdict.compute(*mini({c: PASS for c in CASES}), ["2027-01-04: replay mismatch"])
        self.assertEqual({c: v["cases"][c]["verdict"] for c in CASES}, {c: "INVALID" for c in CASES})

    def test_interim_is_running_not_a_verdict(self):
        init, payloads = mini({c: PASS for c in CASES})
        v = verdict.compute(init, payloads[:50], [])
        self.assertEqual((v["status"], v["overall"]), ("RUNNING", "RUNNING"))
        c = v["cases"]["base_base"]
        self.assertEqual((c["verdict"], c["final_B"], c["current_B"]), ("RUNNING", None, D(100000)))


class ReconcileTests(_Roots):
    def test_final_reconciles_exactly(self):
        """Real engine, T = S1 (init.json written with that T before the start record): before T the
        report is RUNNING; after T every book's cash_after + receivables == B_T exactly, FINAL =
        that + 10,000, and the verdict reports those finals with reconciled True."""
        self.root.mkdir()
        warm = cal.previous_sessions(T0, 60)
        raw = FakeFeed().fetch(ALL, warm[0], warm[-1])
        for d in warm:
            feed.save_snapshot(self.root, feed.snapshot_for_session(raw, d))
        init = engine.make_init("test", T0, SYMS)
        init["T"] = S[1].isoformat()
        engine.save_init(self.root, init)
        start_record.write_start_record(self.root, self.universe, T0)
        self.assertEqual(self.run_to(S[0])[0], 0)
        code, out = run_cli(["report", "--root", str(self.root)])
        self.assertEqual(code, 0, out)
        rep = json.loads(out)
        self.assertEqual(rep["overall"], "RUNNING")
        self.assertIn("MR daily proxy", out)
        self.assertEqual(len(rep["research_assumptions"]), 2)
        self.assertEqual(self.run_to(S[1])[0], 0)
        last = store.SessionStore(self.root).load(S[1])
        for key in KEYS:
            f = last["books"][key]["final"]
            self.assertEqual(f["cash_after"] + f["receivables"], f["B_T"], key)
            self.assertEqual(f["final"], f["B_T"] + WITHDRAWAL, key)
            self.assertTrue(f["reconciled"], key)
        v = verdict.verdict(self.root)
        self.assertEqual(v["status"], "FINAL")
        self.assertEqual(v["integrity_problems"], [])
        for case in CASES:
            c = v["cases"][case]
            self.assertTrue(c["reconciled"])
            for arm, short in (("A_mr_proxy", "A"), ("B_mr_proxy_p13", "B"), ("C_spy", "C")):
                self.assertEqual(c[f"final_{short}"], last["books"][f"{arm}:{case}"]["final"]["final"])
            self.assertEqual(c["verdict"], "ECON_FAIL")  # A and B never trade in 2 sessions: B < A + 2000
        code, out = run_cli(["report", "--root", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads(out)["overall"], "ECON_FAIL")


class RaisingFeed:
    def fetch(self, symbols, start, end):
        raise ConnectionError("vendor unreachable (scripted)")


class FixRoundTests(_Roots):
    """Review 6 fix round: Minors 1, 2, 4, 5 (Minor 6 is in test_run_refuses_on_source_change)."""

    def incidents(self) -> list[dict]:
        return [json.loads(b) for b in files_in(self.root, "incidents").values()]

    def test_report_lists_incident_files_without_changing_validity(self):
        self.init()
        self.run_to(S[0])
        self.assertEqual(self.run_to(S[1], FakeFeed(hide={S[1]}))[0], 4)  # one data_unavailable file
        code, out = run_cli(["report", "--root", str(self.root)])
        self.assertEqual(code, 0, out)
        rep = json.loads(out)
        inc = rep["incident_files"]
        self.assertEqual((inc["count"], inc["kinds"]), (1, {"data_unavailable": 1}))
        self.assertEqual(inc["files"], sorted(files_in(self.root, "incidents")))
        self.assertIn("operator", inc["note"])
        self.assertEqual(rep["integrity_problems"], [])
        self.assertEqual(rep["overall"], "RUNNING")
        clean = verdict.compute(engine.load_init(self.root), [store.SessionStore(self.root).load(S[0])], [])
        self.assertEqual(clean["incident_files"], {"count": 0, "kinds": {}, "files": [], "note": None})

    def test_refused_first_run_creates_no_sessions_dir(self):
        self.init()
        (self.root / "start_record.json").unlink()
        code, _ = self.run_to(S[0])
        self.assertEqual(code, 2)
        self.assertFalse((self.root / "sessions").exists())
        self.assertEqual(len(self.incidents()), 1)

    def test_feed_exception_in_run_exit_4(self):
        self.init()
        self.run_to(S[0])
        before = files_in(self.root, "sessions")
        code, out = self.run_to(S[1], RaisingFeed())
        self.assertEqual(code, 4, out)
        self.assertEqual(files_in(self.root, "sessions"), before)
        inc = self.incidents()
        self.assertEqual([i["kind"] for i in inc], ["feed_error"])
        self.assertIn("vendor unreachable", inc[0]["detail"])
        self.assertFalse((self.root / "lock").exists())

    def test_feed_exception_in_init_exit_4_then_retry(self):
        code, out = run_cli(["init", "--root", str(self.root), "--universe", str(self.universe)],
                            RaisingFeed(), lambda: INIT_AT)
        self.assertEqual(code, 4, out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["incidents"])
        self.assertEqual([i["kind"] for i in self.incidents()], ["feed_error"])
        self.init()  # a root holding only incidents/ may still be initialized
        self.assertEqual(start_record.verify_start_record(self.root), [])

    def test_corrupted_session_file_exit_2(self):
        """Malformed data raising outside ValueError/OSError: an invalid Decimal tag (InvalidOperation)
        and a non-dict JSON payload (AttributeError) -> incident file, exit 2, no traceback."""
        self.init()
        self.run_to(S[1])
        path = self.root / "sessions" / f"{S[1].isoformat()}.json"
        for n, body in enumerate((b'{"$dec":"not-a-number"}\n', b"[1, 2]\n"), start=1):
            with self.subTest(body=body):
                path.write_bytes(body)
                code, out = self.run_to(S[3])
                self.assertEqual(code, 2, out)
                self.assertEqual(len(self.incidents()), n)
                self.assertEqual(store.SessionStore(self.root).processed(), S[:2])
                self.assertFalse((self.root / "lock").exists())

    def test_lock_vanishing_after_lockheld_exit_3(self):
        self.init()
        with mock.patch.object(cli.Lock, "__enter__", side_effect=store.LockHeld("held")):
            code, out = self.run_to(S[0])
        self.assertEqual(code, 3)
        self.assertIn("vanished", out)
        self.assertFalse((self.root / "incidents").exists())

    def test_report_holds_lock_and_uses_one_session_list(self):
        self.init()
        self.run_to(S[1])
        (self.root / "lock").write_text('{"pid": 7}', encoding="utf-8")
        before = tree(self.root)
        code, out = run_cli(["report", "--root", str(self.root)])
        self.assertEqual(code, 3, out)
        self.assertEqual(tree(self.root), before)
        with self.assertRaises(store.LockHeld):
            verdict.verdict(self.root)
        (self.root / "lock").unlink()
        seen = []
        real = verdict.check_integrity

        def spy(root, done=None):
            seen.append(done)
            self.assertTrue((self.root / "lock").exists())  # report holds the lock while checking
            return real(root, done)

        with mock.patch.object(verdict, "check_integrity", spy), \
                mock.patch.object(verdict, "processed_sessions", wraps=verdict.processed_sessions) as ps:
            v = verdict.verdict(self.root)
        self.assertEqual(seen, [S[:2]])
        self.assertEqual(ps.call_count, 1)
        self.assertEqual(v["sessions_processed"], 2)
        self.assertFalse((self.root / "lock").exists())


if __name__ == "__main__":
    unittest.main()
