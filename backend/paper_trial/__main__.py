"""Command line: ``python -m paper_trial init|run|status|report|unlock --root R``.

Exit codes: 0 ok; 1 usage or precondition error (bad arguments, root not allowed or missing, init
before the warm-up's last session closed, invalid universe); 2 integrity refusal (init on a non-empty
root; run when any integrity check fails, including malformed data of any exception type, or when
processing fails after integrity passed; report when integrity problems were found); 3 run lock held
(run, and report, which holds the lock while computing); 4 data unavailable (a due session, or a
warm-up session at init, has no published bars; or the feed raised during run or init; or a fetch
cannot be stored yet: retrieved on a later session's date, R33 "rerun after 18:00 ET", or a symbol
returned zero rows although it has a bar in the stored overlap session, R34). Exits 2 and 4
from run, and feed errors at init, write a new incidents/<utc>.json. `report` lists incidents/*.json
(count, kinds, names); kinds integrity_refusal and run_failed (and any unrecognized kind) make every
case INVALID for good, data_unavailable and feed_error do not (ruling R38, verdict.INCIDENT_INVALIDATES).

init --root R --universe FILE
  t0 = the first session strictly after the init date (America/New_York). The 60 sessions before t0
  are fetched in one request; the last of them must be complete (its close + 2 h passed), else exit 1.
  Nothing is written until the fetch succeeded: then the warm-up snapshots, init.json (12 books after
  the t0 withdrawal, C queues SPY with all entry cash) and the start record (with a byte copy of the
  universe file). The root must be absent or empty.
run --root R
  check_root; the run lock (held: exit 3, nothing written); orphan temp files removed by exact name;
  integrity (verdict.check_integrity: start record, session names and prefix, hash chain, snapshot
  hashes, full byte-for-byte replay); any problem -> a new incidents/<utc>.json and exit 2 with no
  session written. Then every due session through the last completed one is processed
  (engine.run_locked). A due session with no bars -> incidents/<utc>.json and exit 4.
  Last completed session: the latest session whose 16:00 close is at least 2 hours past (>= 18:00 ET).
status --root R   read-only summary (no replay).
report --root R   integrity check + verdict (RUNNING before T), labels, exceptions, assumptions.
unlock --root R   prints the lock file's contents, then removes that exact file.

Feed: the vendor feed (feed.YFinanceFeed) is built only after the integrity checks pass. Tests pass
``main(argv, feed=..., clock=...)``; with PAPER_TRIAL_OFFLINE=1 any fetch raises instead of reaching
the network (subprocess tests).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from paper_trial import calendar as cal
from paper_trial import engine
from paper_trial import feed as feed_mod
from paper_trial import start_record, verdict
from paper_trial.paths import check_root, safe_path
from paper_trial.store import Lock, LockHeld, SessionStore, write_atomic

EXIT_OK, EXIT_USAGE, EXIT_INTEGRITY, EXIT_LOCK, EXIT_DATA = 0, 1, 2, 3, 4
WARMUP = 60
NY = ZoneInfo("America/New_York")
DUE_AFTER = time(18, 0)  # 16:00 close + 2 h


class _OfflineFeed:
    def fetch(self, symbols, start, end):
        raise RuntimeError("PAPER_TRIAL_OFFLINE=1: network fetch refused")


class FeedFailure(RuntimeError):
    """The vendor feed raised (network, vendor or parsing error); the run maps it to exit 4."""


class _GuardedFeed:
    """Wraps a feed so any exception from fetch surfaces as FeedFailure, distinct from engine errors."""

    def __init__(self, inner) -> None:
        self._inner = inner

    def fetch(self, symbols, start, end):
        try:
            return self._inner.fetch(symbols, start, end)
        except Exception as exc:  # any vendor-side failure: data unavailable, not an integrity issue
            raise FeedFailure(f"{type(exc).__name__}: {exc}") from exc


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(EXIT_USAGE, f"{self.prog}: error: {message}\n")


def last_completed(now: datetime) -> date:
    """The latest session whose close is at least 2 hours past at `now` (aware datetime)."""
    local = now.astimezone(NY)
    d = local.date()
    if cal.is_session(d) and local.time() >= DUE_AFTER:
        return d
    return cal.previous_sessions(d, 1)[0]


def _now(clock) -> datetime:
    return clock() if clock is not None else datetime.now(timezone.utc)


def _feed(feed):
    if feed is not None:
        return feed
    if os.environ.get("PAPER_TRIAL_OFFLINE") == "1":
        return _OfflineFeed()
    return feed_mod.YFinanceFeed()


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, sort_keys=True, default=str))


def _incident(root: Path, body: dict) -> Path:
    """A new incidents/<utc>.json (never overwrites an earlier one)."""
    safe_path(root, "incidents").mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    n, path = 0, safe_path(root, f"incidents/{stamp}.json")
    while path.exists():
        n += 1
        path = safe_path(root, f"incidents/{stamp}-{n}.json")
    write_atomic(path, {**body, "utc": datetime.now(timezone.utc).isoformat()})
    return path


def _root(args) -> Path:
    return check_root(Path(args.root))


# ---------------------------------------------------------------- commands

def cmd_init(args, feed, clock) -> int:
    root = _root(args)
    if root.exists() and (not root.is_dir() or any(p.name != "incidents" for p in root.iterdir())):
        print(f"refused: {root} is not empty (init runs once, on an absent or empty root; a root holding "
              "only incidents/ is accepted; after a crashed init, inspect and clear the root by hand)",
              file=sys.stderr)
        return EXIT_INTEGRITY
    try:
        universe = start_record.parse_universe(Path(args.universe))
    except (OSError, ValueError) as exc:
        print(f"error: universe file: {exc}", file=sys.stderr)
        return EXIT_USAGE
    now = _now(clock)
    today = now.astimezone(NY).date()
    t0 = cal.sessions_between(today + timedelta(days=1), today + timedelta(days=15))[0]
    warm = cal.previous_sessions(t0, WARMUP)
    if warm[-1] > last_completed(now):
        print(f"refused: warm-up session {warm[-1]} is not complete; run init after 18:00 ET",
              file=sys.stderr)
        return EXIT_USAGE
    try:
        raw = _GuardedFeed(_feed(feed)).fetch(universe + [engine.SPY], warm[0], warm[-1])
        snaps = [feed_mod.snapshot_for_session(raw, d) for d in warm]
    except (FeedFailure, KeyError, TypeError, AttributeError, ValueError) as exc:
        root.mkdir(parents=True, exist_ok=True)
        path = _incident(root, {"kind": "feed_error", "stage": "init", "detail": str(exc)})
        print(f"feed error at init ({path.name}): {exc}; nothing else written", file=sys.stderr)
        return EXIT_DATA
    empty = [s["session"] for s in snaps if not s["bars"]]
    if empty:
        print(f"data unavailable: no bars for warm-up sessions {empty}; nothing written", file=sys.stderr)
        return EXIT_DATA
    root.mkdir(parents=True, exist_ok=True)
    for s in snaps:
        feed_mod.save_snapshot(root, s)
    trial_id = f"paper-trial-{t0.isoformat()}-{start_record.sha256_file(Path(args.universe))[:12]}"
    engine.save_init(root, engine.make_init(trial_id, t0, universe))
    rec = start_record.write_start_record(root, Path(args.universe), t0)
    _print({"trial_id": trial_id, "t0": rec["t0"], "T": rec["T"], "universe": len(universe),
            "warmup": [warm[0].isoformat(), warm[-1].isoformat()], "git": rec["git"],
            "research_assumptions": rec["research_assumptions"]})
    return EXIT_OK


def cmd_run(args, feed, clock) -> int:
    root = _root(args)
    if not root.is_dir():
        print(f"no trial at {root}", file=sys.stderr)
        return EXIT_USAGE
    lock = Lock(root)
    try:
        lock.__enter__()
    except LockHeld:
        print(_lock_message(root), file=sys.stderr)
        return EXIT_LOCK
    try:
        if safe_path(root, "sessions").is_dir():  # never create sessions/ before integrity passes
            SessionStore(root).remove_orphans()
        problems = verdict.check_integrity(root)
        if problems:
            path = _incident(root, {"kind": "integrity_refusal", "problems": problems})
            print(f"integrity refusal ({path.name}):\n  " + "\n  ".join(problems), file=sys.stderr)
            return EXIT_INTEGRITY
        today = last_completed(_now(clock))
        try:
            done = engine.run_locked(root, _GuardedFeed(_feed(feed)), today)
        except engine.DataUnavailable as exc:
            path = _incident(root, {"kind": "data_unavailable", "session": exc.session.isoformat(),
                                    "detail": str(exc)})
            print(f"data unavailable ({path.name}): {exc}", file=sys.stderr)
            return EXIT_DATA
        except FeedFailure as exc:
            path = _incident(root, {"kind": "feed_error", "stage": "run", "detail": str(exc)})
            print(f"feed error ({path.name}): {exc}", file=sys.stderr)
            return EXIT_DATA
        except Exception as exc:  # malformed data or an engine failure after integrity: fail closed
            path = _incident(root, {"kind": "run_failed", "detail": repr(exc)})
            print(f"run failed ({path.name}): {exc!r}", file=sys.stderr)
            return EXIT_INTEGRITY
        _print({"processed": [d.isoformat() for d in done], "through": today.isoformat()})
        return EXIT_OK
    finally:
        lock.__exit__(None, None, None)


def _lock_text(root: Path) -> str | None:
    """The lock file's contents, or None if there is none (also when it is released between a
    check and the read)."""
    try:
        return safe_path(root, "lock").read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


def _lock_message(root: Path) -> str:
    text = _lock_text(root)
    if text is None:
        return "lock was held when checked but vanished before it could be read; rerun"
    return f"lock held (another run, or a stale lock: `unlock` after checking): {text}"


def cmd_status(args, feed, clock) -> int:
    root = _root(args)
    try:
        init = engine.load_init(root)
    except OSError:
        print(f"no trial at {root}", file=sys.stderr)
        return EXIT_USAGE
    done = verdict.processed_sessions(root)
    inc = safe_path(root, "incidents")
    t0, T = date.fromisoformat(init["t0"]), date.fromisoformat(init["T"])
    rest = cal.sessions_between(t0, T)[len(done):]
    _print({"trial_id": init["trial_id"], "t0": init["t0"], "T": init["T"], "processed": len(done),
            "last_session": done[-1].isoformat() if done else None,
            "next_session": rest[0].isoformat() if rest else None,
            "lock": _lock_text(root),
            "incident_files": len(list(inc.glob("*.json"))) if inc.is_dir() else 0,
            "start_record": safe_path(root, start_record.REL).exists()})
    return EXIT_OK


def cmd_report(args, feed, clock) -> int:
    root = _root(args)
    if not safe_path(root, engine.INIT_REL).exists():
        print(f"no trial at {root}", file=sys.stderr)
        return EXIT_USAGE
    try:
        v = verdict.verdict(root)
    except LockHeld:
        print(_lock_message(root), file=sys.stderr)
        return EXIT_LOCK
    _print(v)
    return EXIT_INTEGRITY if v["integrity_problems"] else EXIT_OK


def cmd_unlock(args, feed, clock) -> int:
    root = _root(args)
    lock = safe_path(root, "lock")
    if not lock.exists():
        print("no lock")
        return EXIT_OK
    print(lock.read_text(encoding="utf-8", errors="replace"))
    lock.unlink()
    print(f"removed {lock}")
    return EXIT_OK


COMMANDS = {"init": cmd_init, "run": cmd_run, "status": cmd_status, "report": cmd_report,
            "unlock": cmd_unlock}


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="python -m paper_trial", description="12-month paper-trading trial runner (paper only)")
    sub = p.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in COMMANDS:
        s = sub.add_parser(name)
        s.add_argument("--root", required=True)
        if name == "init":
            s.add_argument("--universe", required=True)
    return p


def main(argv=None, *, feed=None, clock=None) -> int:
    args = _parser().parse_args(argv)
    try:
        _root(args)
    except ValueError as exc:  # root outside backend/data/paper_trial/ and the OS temp dir
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    return COMMANDS[args.command](args, feed, clock)


if __name__ == "__main__":
    sys.exit(main())
