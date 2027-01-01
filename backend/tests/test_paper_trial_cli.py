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
import sys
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
RUNTIME = sys.executable  # the interpreter running these tests (local runtime or CI python)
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


def _child_pythonpath(first: str | None = None) -> str:
    """PYTHONPATH for a child: ``first`` (or ../site-packages), then whatever the parent inherited.

    Locally the packages sit in ../site-packages; in CI they are installed in the interpreter and
    the inherited PYTHONPATH is empty. Keeping both makes the child import what the parent does.
    """
    parts = [first or str(BACKEND.parent / "site-packages"), os.environ.get("PYTHONPATH", "")]
    return os.pathsep.join(p for p in parts if p)


def run_sub(argv, cwd: Path = BACKEND, pythonpath: str | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = _child_pythonpath(pythonpath)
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
            self.assertEqual(sha, start_record.sha256_code(PKG / name))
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
        p["books"]["B_mr_proxy_p13:base"]["valuation"]["B"] += 1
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
        env = dict(os.environ, PYTHONPATH=_child_pythonpath())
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
        """Six mini-trials (both cases alike) -> exact label per case and overall; precedence:
        RISK_FAIL beats ECON and short coverage; ECON beats short coverage; INVALID beats RISK_FAIL; a
        data_gap note never invalidates. Mixed cases -> overall = worst."""
        for label, sp in (("PASS", PASS), ("RISK_FAIL", RISK), ("ECON_FAIL", ECON_A), ("ECON_FAIL", ECON_C),
                          ("INCONCLUSIVE", INCONC), ("INVALID", INVALID)):
            with self.subTest(label=label, spec=sp):
                v = verdict.compute(*mini({c: sp for c in CASES}), [])
                self.assertEqual(v["status"], "FINAL")
                self.assertEqual({c: v["cases"][c]["verdict"] for c in CASES}, {c: label for c in CASES})
                self.assertEqual(v["overall"], label)
        for a, b, worst in ((PASS, RISK, "RISK_FAIL"), (INCONC, ECON_A, "ECON_FAIL"), (PASS, INCONC, "INCONCLUSIVE")):
            self.assertEqual(verdict.compute(*mini({"base": a, "stress": b}), [])["overall"], worst)
        mixed = {"base": PASS, "stress": RISK}
        self.assertEqual(verdict.compute(*mini(mixed), [])["overall"], "RISK_FAIL")
        mixed["base"] = INVALID
        self.assertEqual(verdict.compute(*mini(mixed), [])["overall"], "INVALID")

    def test_verdict_figures(self):
        v = verdict.compute(*mini({c: PASS for c in CASES}), [])
        c = v["cases"]["base"]
        self.assertEqual((c["final_A"], c["final_B"], c["final_C"]), (D(100000), D(102000), D("101999.99")))
        self.assertEqual((c["episodes"], c["symbols"], c["marked_sessions"]), (100, 100, 200))
        self.assertEqual((c["incidents"], c["reconciled"]), (0, True))
        self.assertEqual(c["dd_b_max"]["B"], D(209) / 2000)
        self.assertEqual(c["dd_a_max"]["A"], D(209) / 1000)
        self.assertEqual(c["stopped"], {"A": False, "B": False, "C": False})
        self.assertEqual(v["notes"], 1)
        bad = verdict.compute(*mini({c: INVALID for c in CASES}), [])["cases"]["base"]
        self.assertEqual((bad["marked_sessions"], bad["incidents"], bad["stopped"]["B"]), (199, 1, True))
        short = verdict.compute(*mini({c: INCONC for c in CASES}), [])["cases"]["base"]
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
        c = v["cases"]["base"]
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
        self.assertEqual(inc["invalidating"], [])
        self.assertIn("exit-4", inc["note"])
        self.assertEqual(rep["integrity_problems"], [])
        self.assertEqual(rep["overall"], "RUNNING")
        clean = verdict.compute(engine.load_init(self.root), [store.SessionStore(self.root).load(S[0])], [])
        self.assertEqual(clean["incident_files"], {"count": 0, "kinds": {}, "files": [], "invalidating": [],
                                                   "note": None})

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


# ---------------------------------------------------------------- mutation kills (task 7)

def _rt(text: str) -> str:
    """The same text as a distinct runtime string object (payloads are parsed JSON, not literals)."""
    return "".join(list(text))


def cov_trial(n_marked=200, episodes=100, mod=30, finals=("100000", "102000", "101999.99"), stale_frozen=False,
              t_kind="final", other_incidents=False, stale_only=False):
    """Like mini(), but B holds over the LAST n_marked sessions of SESS, one symbol per two sessions
    (S{min(i // 2, episodes - 1) % mod}), and at T its position is gone with a kind "final" sale of
    that symbol in T's trades (the close stage), so held(T) comes only from the final-sale rule.
    stale_frozen: at the 5th held session the held symbol has a stale_mark incident and is frozen.
    t_kind: the kind of T's sale ("real", e.g. a stop at T, does not make the symbol held at T).
    stale_only: a stale_mark incident (no freeze) on the held symbol at the 5th held session.
    other_incidents: order_unfilled / units_mismatch incidents (kinds sorting before and after
    stale_mark) on the held symbol at the 5th / 6th held session: they do not unmark it.
    Kinds and the T session string are built at runtime, as in parsed session files."""
    T = SESS[-1].isoformat()
    init = {"t0": SESS[0].isoformat(), "T": T, "universe": [],
            "books": {k: {"state": {"positions": []}} for k in KEYS}}
    start = len(SESS) - n_marked
    payloads = []
    for j, d in enumerate(SESS):
        books, incidents = {}, []
        for key in KEYS:
            short = "ABC"[("A_mr_proxy", "B_mr_proxy_p13", "C_spy").index(key.split(":")[0])]
            pos, trades_, frozen = [], [], {}
            if short == "B" and j >= start:
                sym = f"S{min((j - start) // 2, episodes - 1) % mod:03d}"
                if d.isoformat() == T:
                    trades_ = [{"session": _rt(T), "symbol": sym, "kind": _rt(t_kind)}]
                else:
                    pos = [{"symbol": sym}]
                if stale_frozen and j - start == 4:
                    frozen = {sym: {}}
                    incidents.append({"session": d.isoformat(), "symbol": sym, "kind": _rt("stale_mark"), "books": [key]})
                if stale_only and j - start == 4:
                    incidents.append({"session": d.isoformat(), "symbol": sym, "kind": _rt("stale_mark"), "books": [key]})
                if other_incidents and j - start in (4, 5):
                    kind = "order_unfilled" if j - start == 4 else "units_mismatch"
                    incidents.append({"session": d.isoformat(), "symbol": sym, "kind": kind, "books": [key]})
            fin = None
            if d.isoformat() == T:
                f = D(finals["ABC".index(short)])
                fin = {"final": f, "reconciled": True}
            books[key] = {"state": {"positions": pos, "trades": trades_},
                          "valuation": {"B": D(90000) + j, "dd_a": D(0), "dd_b": D(0), "stopped": False},
                          "final": fin, "frozen": frozen}
        payloads.append({"session": d.isoformat(), "incidents": incidents, "notes": [], "books": books})
    return init, payloads


class VerdictMutationKills(unittest.TestCase):
    """Cosmic Ray survivors of verdict.py: exact thresholds, held(T) from final sales, RUNNING figures."""

    def cases(self, **kw):
        v = verdict.compute(*cov_trial(**kw), [])
        return v, v["cases"]["base"]

    def test_coverage_boundaries(self):
        """Exactly 100 episodes / 30 symbols / 200 marked: PASS; strictly above: PASS; one below in
        any one: INCONCLUSIVE. held(T) counts T's final sale (else marked would be 199)."""
        v, c = self.cases()
        self.assertEqual((c["episodes"], c["symbols"], c["marked_sessions"], c["verdict"]), (100, 30, 200, "PASS"))
        v, c = self.cases(n_marked=202, episodes=101, mod=31)
        self.assertEqual((c["episodes"], c["symbols"], c["marked_sessions"], c["verdict"]), (101, 31, 202, "PASS"))
        for kw, figures in (({"n_marked": 199}, (100, 30, 199)), ({"episodes": 99}, (99, 30, 200)),
                            ({"mod": 29}, (100, 29, 200))):
            with self.subTest(kw=kw):
                v, c = self.cases(**kw)
                self.assertEqual((c["episodes"], c["symbols"], c["marked_sessions"]), figures)
                self.assertEqual(c["verdict"], "INCONCLUSIVE")

    def test_econ_boundaries(self):
        """B = A + 2,000.01 (> C) passes; B < C fails (B > C is strict)."""
        self.assertEqual(self.cases(finals=("100000", "102000.01", "90000"))[1]["verdict"], "PASS")
        self.assertEqual(self.cases(finals=("100000", "102000", "102000.01"))[1]["verdict"], "ECON_FAIL")

    def test_stale_mark_alone_unmarks(self):
        v, c = self.cases(stale_only=True)
        self.assertEqual(c["marked_sessions"], 199)

    def test_other_incident_kinds_do_not_unmark(self):
        v, c = self.cases(other_incidents=True)
        self.assertEqual((c["marked_sessions"], c["incidents"], c["verdict"]), (200, 2, "INVALID"))

    def test_checks_reported(self):
        c = self.cases()[1]
        self.assertEqual(c["checks"], {"B_ge_A_plus_2000": True, "B_gt_C": True, "B_not_stopped": True,
                                      "coverage": True})

    def test_real_sale_at_t_does_not_count_as_held(self):
        v, c = self.cases(t_kind="real")
        self.assertEqual((c["episodes"], c["marked_sessions"]), (100, 199))

    def test_stale_and_frozen_symbol_is_not_marked(self):
        v, c = self.cases(stale_frozen=True)
        self.assertEqual(c["marked_sessions"], 199)

    def test_case_incident_kinds_are_counted(self):
        """Two stale_mark incidents on B:base -> that case counts {"stale_mark": 2}, INVALID."""
        init, payloads = cov_trial()
        for j in (3, 4):
            payloads[j]["incidents"].append({"session": payloads[j]["session"], "symbol": "S000",
                                             "kind": "stale_mark", "books": ["B_mr_proxy_p13:base"]})
        c = verdict.compute(init, payloads, [])["cases"]["base"]
        self.assertEqual((c["incidents"], c["incident_kinds"], c["verdict"]), (2, {"stale_mark": 2}, "INVALID"))

    def test_running_figures_and_incident_summary(self):
        """RUNNING after 2 sessions: current = last session's B + 10,000; last_session is the 2nd;
        two incident files of one kind count 2."""
        init, payloads = cov_trial()
        files = [{"file": "a.json", "kind": "integrity_refusal"}, {"file": "b.json", "kind": "integrity_refusal"}]
        v = verdict.compute(init, payloads[:2], [], files)
        self.assertEqual(v["last_session"], payloads[1]["session"])
        self.assertEqual(v["cases"]["base"]["current_B"], D(90001) + WITHDRAWAL)
        self.assertEqual(v["incident_files"]["kinds"], {"integrity_refusal": 2})


class IntegrityMutationKills(_Roots):
    """Cosmic Ray survivors of verdict.py's integrity path: which problem is reported, never a crash."""

    def test_session_list_must_be_a_gap_free_prefix(self):
        """A missing middle session file, or a session file dated before t0, is reported."""
        self.init()
        self.run_to(S[2])
        sdir = self.root / "sessions"
        early = sdir / f"{(S[0] - timedelta(days=3)).isoformat()}.json"
        early.write_bytes((sdir / f"{S[0].isoformat()}.json").read_bytes())
        self.assertIn("stored sessions are not a gap-free prefix of the trial", verdict.check_integrity(self.root))
        early.unlink()
        (sdir / f"{S[1].isoformat()}.json").unlink()
        self.assertIn("stored sessions are not a gap-free prefix of the trial", verdict.check_integrity(self.root))

    def test_replay_failure_and_truncated_file_are_reported(self):
        """A session file missing its last byte (sorting below the replayed bytes) does not reproduce;
        an exception while recomputing a session is reported as a replay failure of that session."""
        self.init()
        self.run_to(S[1])
        last = self.root / "sessions" / f"{S[1].isoformat()}.json"
        body = last.read_bytes()
        last.write_bytes(body[:-1])
        self.assertIn(f"{S[1].isoformat()}: replay does not reproduce the stored session file",
                      verdict.check_integrity(self.root))
        last.write_bytes(body)
        self.assertEqual(verdict.check_integrity(self.root), [])
        with mock.patch.object(engine, "process_session", side_effect=RuntimeError("boom")):
            problems = verdict.check_integrity(self.root)
        self.assertEqual(problems, [f"{S[0].isoformat()}: replay failed: RuntimeError('boom')"])

    def test_unparsable_incident_file_is_listed(self):
        self.init()
        (self.root / "incidents").mkdir()
        (self.root / "incidents" / "bad.json").write_bytes(b"{")
        self.assertEqual(verdict.incident_files(self.root), [{"file": "bad.json", "kind": "unreadable"}])

    def test_missing_init_is_reported_as_unreadable(self):
        self.root.mkdir(parents=True, exist_ok=True)
        problems = verdict.check_integrity(self.root)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("init.json unreadable"), problems)

    def test_invalid_session_name_is_a_sessions_problem(self):
        self.init()
        self.run_to(S[0])
        (self.root / "sessions" / "2027-13-45.json").write_text("{}", encoding="utf-8")
        problems = verdict.check_integrity(self.root)
        self.assertTrue(any(p.startswith("sessions: invalid session file name") for p in problems), problems)

    def test_snapshot_hash_checked_after_an_unreadable_session_and_in_both_orders(self):
        """A whitespace-only snapshot edit leaves the content (and so the replay) unchanged; only the
        recorded sha256 catches it, whether the new hash sorts above or below the recorded one, and
        also when an earlier session file is unreadable (the check continues past it)."""
        import hashlib
        self.init()
        self.run_to(S[2])
        path = self.root / "data" / f"{S[1].isoformat()}.json"
        original = path.read_bytes()
        recorded = hashlib.sha256(original).hexdigest()
        for want_greater in (True, False):
            k = 1
            while (hashlib.sha256(original + b" " * k).hexdigest() > recorded) != want_greater:
                k += 1
            path.write_bytes(original + b" " * k)
            with self.subTest(greater=want_greater):
                problems = verdict.check_integrity(self.root)
                self.assertIn(f"snapshot {S[1].isoformat()} hash mismatch (recorded by session {S[1].isoformat()})",
                              problems)
                self.assertFalse(any("replay" in p for p in problems), problems)
        (self.root / "sessions" / f"{S[0].isoformat()}.json").write_bytes(b"{")
        problems = verdict.check_integrity(self.root)
        self.assertTrue(any(p.startswith(f"snapshot {S[1].isoformat()} hash mismatch") for p in problems), problems)

    def test_unreadable_unrecorded_snapshot_is_a_replay_problem(self):
        self.init()
        self.run_to(S[1])
        (self.root / "data" / f"{S[4].isoformat()}.json").write_bytes(b"{")
        problems = verdict.check_integrity(self.root)
        self.assertTrue(any(p.startswith("replay: snapshots unreadable") for p in problems), problems)

    def test_report_survives_unreadable_and_uncomputable_sessions(self):
        """An unparsable session file -> "sessions unreadable"; a parsable payload without books ->
        "payloads not computable"; verdict() returns a report either way."""
        self.init()
        self.run_to(S[1])
        path = self.root / "sessions" / f"{S[1].isoformat()}.json"
        path.write_bytes(b"{")
        v = verdict.verdict(self.root)
        self.assertTrue(any(p.startswith("sessions unreadable") for p in v["integrity_problems"]), v)
        path.write_bytes(b'{"session": "%s"}\n' % S[1].isoformat().encode())
        v = verdict.verdict(self.root)
        self.assertTrue(any(p.startswith("payloads not computable") for p in v["integrity_problems"]), v)


class TimedFeed(FakeFeed):
    """FakeFeed retrieved at a scripted time (as production: the clock of the run), and with symbols
    that return zero rows for the whole request (`empty`)."""

    def __init__(self, retrieved: str, empty: tuple = ()) -> None:
        super().__init__()
        self.retrieved, self.empty = retrieved, set(empty)

    def fetch(self, symbols, start, end):
        raw = super().fetch(symbols, start, end)
        raw["retrieved_utc"] = self.retrieved
        for s in self.empty:
            raw["bars"][s] = {}
        return raw


class FinalFixCliTests(_Roots):
    """Final-review fix wave: C-1 (R33), I-1 (R34), I-2 (R35), cmd_status lock race."""

    def session_incidents(self) -> list:
        sto = store.SessionStore(self.root)
        return [i for d in sto.processed() for i in sto.load(d)["incidents"]]

    def test_next_morning_catch_up_waits_for_evening(self):
        """The reviewer's C-1 scenario: init, run for 2027-01-04 at 19:00 ET (retrieved then); the next
        run is 2027-01-06 09:00 ET (retrieval 14:00 UTC) and catches up 2027-01-05. Exit 4, message
        "rerun after 18:00 ET", no snapshot or session file for 2027-01-05, no validity incident in any
        session (the exit-4 incidents file is a data_unavailable record, not a session incident). The
        same evening (19:00 ET) the run processes 01-05 and 01-06; a Saturday run then processes
        01-07 and 01-08; no session carries an incident."""
        self.init()
        code, out = run_cli(["run", "--root", str(self.root)], TimedFeed("2027-01-05T00:00:00+00:00"),
                            at(S[0], 19))
        self.assertEqual(code, 0, out)
        sessions_before = files_in(self.root, "sessions")
        code, out = run_cli(["run", "--root", str(self.root)], TimedFeed("2027-01-06T14:00:00+00:00"),
                            at(S[2], 9))
        self.assertEqual(code, 4, out)
        self.assertIn("rerun after 18:00 ET", out)
        self.assertNotIn(f"{S[1].isoformat()}.json", files_in(self.root, "data"))
        self.assertEqual(files_in(self.root, "sessions"), sessions_before)
        self.assertEqual(self.session_incidents(), [])
        self.assertEqual([json.loads(b)["kind"] for b in files_in(self.root, "incidents").values()],
                         ["data_unavailable"])
        code, out = run_cli(["run", "--root", str(self.root)], TimedFeed("2027-01-07T00:00:00+00:00"),
                            at(S[2], 19))
        self.assertEqual(code, 0, out)
        code, out = run_cli(["run", "--root", str(self.root)], TimedFeed("2027-01-09T15:00:00+00:00"),
                            at(date(2027, 1, 9), 10))
        self.assertEqual(code, 0, out)
        self.assertEqual(store.SessionStore(self.root).processed(), S[:5])
        self.assertEqual(self.session_incidents(), [])

    def test_symbol_with_zero_rows_is_retryable_exit_4(self):
        """I-1: BBB had a bar in the stored overlap session but returns zero rows -> exit 4, nothing
        stored or committed; the next run with BBB back processes the session."""
        self.init()
        self.assertEqual(self.run_to(S[0])[0], 0)
        data, sessions = files_in(self.root, "data"), files_in(self.root, "sessions")
        code, out = self.run_to(S[1], TimedFeed(f"{S[1].isoformat()}T22:00:00+00:00", empty=("BBB",)))
        self.assertEqual(code, 4, out)
        self.assertIn("BBB", out)
        self.assertEqual(files_in(self.root, "data"), data)
        self.assertEqual(files_in(self.root, "sessions"), sessions)
        self.assertEqual(self.run_to(S[1])[0], 0)
        self.assertEqual(store.SessionStore(self.root).processed(), S[:2])

    def test_code_hash_ignores_line_endings(self):
        """I-2 / R35: a CRLF copy and an LF copy of the same source hash equal (code hashes are taken over
        LF-normalised bytes); a content change still changes the hash."""
        lf = self.base / "lf" / "mod.py"
        crlf = self.base / "crlf" / "mod.py"
        for p in (lf, crlf):
            p.parent.mkdir()
        lf.write_bytes(b"x = 1\ny = 2\n")
        crlf.write_bytes(b"x = 1\r\ny = 2\r\n")
        self.assertEqual(start_record.code_hashes(lf.parent), start_record.code_hashes(crlf.parent))
        crlf.write_bytes(b"x = 1\r\ny = 3\r\n")
        self.assertNotEqual(start_record.code_hashes(lf.parent), start_record.code_hashes(crlf.parent))

    def test_status_survives_lock_vanishing(self):
        """The lock exists when status checks but is released before it is read: status still exits 0
        and reports no lock (like _lock_message, never a FileNotFoundError traceback)."""
        self.init()
        (self.root / "lock").write_text("pid 1", encoding="utf-8")
        real = Path.read_text

        def vanish(path, *a, **kw):
            if path.name == "lock":
                path.unlink(missing_ok=True)
                raise FileNotFoundError(str(path))
            return real(path, *a, **kw)

        with mock.patch.object(Path, "read_text", vanish):
            code, out = run_cli(["status", "--root", str(self.root)])
        self.assertEqual(code, 0, out)
        self.assertIsNone(json.loads(out)["lock"])


class IncidentFileValidityTests(_Roots):
    """Ruling R38 (Codex PR137 R2): CLI incident files of kind integrity_refusal or run_failed make
    EVERY case INVALID for good, even after the cause is restored; data_unavailable and feed_error
    (exit-4 retries) are listed only; any other kind (unknown, unreadable) invalidates (fail-closed).
    The report names the incident files that invalidated it. No operator disposition exists."""

    def final_pass(self, files):
        v = verdict.compute(*mini({c: PASS for c in CASES}), [], files)
        return v, {c: v["cases"][c]["verdict"] for c in CASES}

    def test_control_without_incident_files_passes(self):
        self.assertEqual(self.final_pass([])[0]["overall"], "PASS")

    def test_integrity_refusal_file_invalidates_every_case(self):
        files = [{"file": "20270105T230000Z.json", "kind": "integrity_refusal"}]
        v, cases = self.final_pass(files)
        self.assertEqual(cases, {c: "INVALID" for c in CASES})
        self.assertEqual(v["overall"], "INVALID")
        self.assertEqual(v["incident_files"]["invalidating"], ["20270105T230000Z.json"])
        for c in CASES:
            self.assertEqual(v["cases"][c]["invalidating_incident_files"], ["20270105T230000Z.json"])

    def test_run_failed_file_invalidates_every_case(self):
        v, cases = self.final_pass([{"file": "x.json", "kind": "run_failed"}])
        self.assertEqual(cases, {c: "INVALID" for c in CASES})
        self.assertEqual(v["incident_files"]["invalidating"], ["x.json"])

    def test_retryable_exit_4_files_do_not_invalidate(self):
        files = [{"file": "a.json", "kind": "data_unavailable"}, {"file": "b.json", "kind": "feed_error"}]
        v, cases = self.final_pass(files)
        self.assertEqual(cases, {c: "PASS" for c in CASES})
        self.assertEqual(v["incident_files"]["invalidating"], [])
        self.assertEqual(v["incident_files"]["count"], 2)
        self.assertEqual(v["cases"]["base"]["invalidating_incident_files"], [])

    def test_unknown_or_unreadable_kind_invalidates(self):
        for kind in ("something_new", "unknown", "unreadable"):
            with self.subTest(kind=kind):
                v, cases = self.final_pass([{"file": "a.json", "kind": "data_unavailable"},
                                            {"file": "z.json", "kind": kind}])
                self.assertEqual(cases, {c: "INVALID" for c in CASES})
                self.assertEqual(v["incident_files"]["invalidating"], ["z.json"])

    def test_every_kind_the_cli_writes_is_mapped(self):
        """Each kind string written by __main__._incident is in the explicit map (none relies on the
        fail-closed default)."""
        import re
        written = set(re.findall(r'_incident\(root, \{"kind": "([a-z_]+)"', (PKG / "__main__.py").read_text("utf-8")))
        self.assertEqual(written, {"feed_error", "integrity_refusal", "data_unavailable", "run_failed"})
        self.assertEqual(set(verdict.INCIDENT_INVALIDATES), written)
        self.assertEqual({k for k, inv in verdict.INCIDENT_INVALIDATES.items() if inv},
                         {"integrity_refusal", "run_failed"})

    def test_restored_integrity_refusal_still_invalidates_final_report(self):
        """Real engine, T = S1: a refusal (start record removed) is recorded, the start record is put
        back byte for byte, the trial runs to T with a clean integrity check, yet the report is INVALID
        in every case and names the refusal file (without it the verdict would be ECON_FAIL)."""
        self.root.mkdir()
        warm = cal.previous_sessions(T0, 60)
        raw = FakeFeed().fetch(ALL, warm[0], warm[-1])
        for d in warm:
            feed.save_snapshot(self.root, feed.snapshot_for_session(raw, d))
        init = engine.make_init("test", T0, SYMS)
        init["T"] = S[1].isoformat()
        engine.save_init(self.root, init)
        start_record.write_start_record(self.root, self.universe, T0)
        rec = self.root / "start_record.json"
        saved = rec.read_bytes()
        rec.unlink()
        self.assertEqual(self.run_to(S[0])[0], 2)
        rec.write_bytes(saved)
        self.assertEqual(self.run_to(S[1])[0], 0)
        refusal = sorted(files_in(self.root, "incidents"))
        self.assertEqual(len(refusal), 1)
        code, out = run_cli(["report", "--root", str(self.root)])
        rep = json.loads(out)
        self.assertEqual(rep["integrity_problems"], [])
        self.assertEqual(rep["status"], "FINAL")
        self.assertEqual({c: rep["cases"][c]["verdict"] for c in CASES}, {c: "INVALID" for c in CASES})
        self.assertEqual(rep["overall"], "INVALID")
        self.assertEqual(rep["incident_files"]["invalidating"], refusal)
        self.assertEqual(rep["incident_files"]["kinds"], {"integrity_refusal": 1})


if __name__ == "__main__":
    unittest.main()
