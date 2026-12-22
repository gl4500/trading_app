"""CLI: ``python -m offsite_backup backup|drill|inspect|status`` (run from backend/).

Exit codes: 0 ok, 2 refused, 3 skipped-overlap, 1 other failure.
Credentials come from the repo-root .env (the path config.py loads) and are
never printed; a missing key is reported by name only.
"""
from __future__ import annotations

import sys

from ._bootstrap import REPO_ROOT, ensure_site_packages

ensure_site_packages(REPO_ROOT, sys.path)  # before any import that needs the app's packages (scheduled task: no PYTHONPATH)

import argparse
import json
import os
import time
from dataclasses import asdict
from typing import List, Optional

from .backup import SourceIdentityError, run_backup, source_identity
from .capture import CaptureRefused
from .lock import ABANDONED, BUSY, LockUnavailable, NamedMutexLock
from .publish import PublishRefused
from .restore import RestoreRefused, restore
from .status import append_skip, is_stale, iso, read_status, utc_now, write_status
from .store import LocalDirStore, R2Store

EXIT_OK, EXIT_FAIL, EXIT_REFUSED, EXIT_OVERLAP = 0, 1, 2, 3
R2_KEYS = ("R2_ENDPOINT", "R2_BUCKET", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
RUN_TIMEOUT_SECONDS = 60 * 60


class RunTimeout(Exception):
    pass


STATUS_FILES = {"r2": "offsite_backup_status.json", "local": "offsite_backup_status.local.json"}


class Paths:
    def __init__(self, backend_dir: str) -> None:
        self.backend = os.path.abspath(backend_dir)
        self.repo = os.path.dirname(self.backend)
        self.status = os.path.join(self.backend, STATUS_FILES["r2"])  # production record (the nightly R2 run)
        self.skips = os.path.join(self.backend, "offsite_backup_skips.log")
        self.owner = os.path.join(self.backend, ".offsite_backup.lock")
        self.staging = os.path.join(self.backend, ".offsite_staging")

    def status_for(self, store_spec: str) -> str:
        """Each store keeps its own record: a local-store test run never rewrites the production (R2) status."""
        return os.path.join(self.backend, STATUS_FILES["local" if store_spec.startswith("local:") else "r2"])


def make_store(spec: str, repo_dir: str):
    if spec.startswith("local:"):
        return LocalDirStore(spec[len("local:"):])
    if spec != "r2":
        raise ValueError("--store must be local:<dir> or r2")
    from dotenv import dotenv_values

    env = dotenv_values(os.path.join(repo_dir, ".env"))
    missing = [k for k in R2_KEYS if not env.get(k)]
    if missing:
        raise KeyError("missing .env keys: " + ", ".join(missing))
    return R2Store(env["R2_ENDPOINT"], env["R2_BUCKET"], env["R2_ACCESS_KEY_ID"], env["R2_SECRET_ACCESS_KEY"])


def _owner_started(paths: Paths) -> Optional[str]:
    try:
        with open(paths.owner, "r", encoding="utf-8") as f:
            return json.load(f).get("start_utc")
    except (OSError, ValueError, AttributeError):
        return None  # diagnostic only; never used for ownership


def _write_owner(paths: Paths, abandoned: bool) -> None:
    with open(paths.owner, "w", encoding="utf-8") as f:
        json.dump({"pid": os.getpid(), "start_utc": iso(utc_now()), "previous_owner_abandoned": abandoned}, f)


def cmd_backup(args, paths: Paths, lock: NamedMutexLock) -> int:
    started = time.monotonic()
    timeout = args.timeout_seconds

    def check() -> None:
        if time.monotonic() - started > timeout:
            raise RunTimeout(f"run exceeded {timeout} s")

    attempt = {"last_attempt_utc": iso(utc_now())}
    status_path = paths.status_for(args.store)
    try:
        store = make_store(args.store, paths.repo)
        if args.hold_lock_seconds:
            if not args.store.startswith("local:"):
                raise ValueError("--hold-lock-seconds is only allowed with a local store")
            time.sleep(args.hold_lock_seconds)
        source = source_identity(paths.repo)
        os.makedirs(paths.staging, exist_ok=True)
        res = run_backup(paths.backend, store, paths.staging, source, check=check)
        try:  # post-publication budget listing: a deadline here never undoes the published generation
            bytes_total, budget_note = store.total_bytes("", check=check), None
        except RunTimeout:
            bytes_total, budget_note = None, "budget listing stopped at the run deadline"
        write_status(status_path, {**attempt, "last_attempt_result": "ok", "last_error": None,
                                    "last_success_utc": attempt["last_attempt_utc"],
                                    "last_success_generation": res.generation_id,
                                    "last_success_digest": res.manifest_digest,
                                    "last_success_source_sha": source.git_sha,
                                    "bucket_bytes": bytes_total, "budget_note": budget_note,
                                    "budget_warning": None if bytes_total is None else bytes_total > 8 * 1024 ** 3,
                                    "stale": False})
        print(json.dumps({"result": "ok", **asdict(res)}))
        return EXIT_OK
    except (CaptureRefused, PublishRefused) as e:
        result, code, err = "refused", EXIT_REFUSED, str(e)
    except (RunTimeout, SourceIdentityError, KeyError, ValueError, OSError) as e:
        result, code, err = "failed", EXIT_FAIL, f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001 - record any other failure, then fail
        result, code, err = "failed", EXIT_FAIL, f"{type(e).__name__}"
    merged = write_status(status_path, {**attempt, "last_attempt_result": result, "last_error": err})
    write_status(status_path, {"stale": is_stale(merged)})
    print(json.dumps({"result": result, "error": err}), file=sys.stderr)
    return code


def cmd_restore(args, paths: Paths, drill: bool) -> int:
    status_path = paths.status_for(args.store)
    try:
        store = make_store(args.store, paths.repo)
        rep = restore(store, args.generation, args.target,
                      expected_manifest_digest=args.expect_digest if drill else None,
                      expected_source_sha=args.expect_sha if drill else None,
                      baseline_path=getattr(args, "baseline", None), include_models=args.include_models,
                      expected_baseline_sha256=getattr(args, "baseline_sha256", None))
    except RestoreRefused as e:
        if drill:
            write_status(status_path, {"last_drill_utc": iso(utc_now()), "last_drill_label": "failed",
                                        "last_drill_generation": args.generation})
        print(json.dumps({"result": "refused", "label": "failed", "error": str(e)}), file=sys.stderr)
        return EXIT_REFUSED
    except (KeyError, ValueError, OSError) as e:
        print(json.dumps({"result": "failed", "error": f"{type(e).__name__}: {e}"}), file=sys.stderr)
        return EXIT_FAIL
    if drill:
        write_status(status_path, {"last_drill_utc": iso(utc_now()), "last_drill_label": rep.label,
                                    "last_drill_generation": rep.generation_id,
                                    "last_drill_baseline_sha256": rep.baseline_sha256})
    print(json.dumps(asdict(rep), default=str))
    return EXIT_OK if rep.label != "failed" else EXIT_REFUSED


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="offsite_backup")
    p.add_argument("--backend-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--store", required=True)
    b.add_argument("--hold-lock-seconds", type=int, default=0, help="test only; local store only")
    b.add_argument("--timeout-seconds", type=int, default=RUN_TIMEOUT_SECONDS)
    for name in ("drill", "inspect"):
        r = sub.add_parser(name)
        r.add_argument("--store", required=True)
        r.add_argument("--generation", required=True)
        r.add_argument("--target", required=True)
        r.add_argument("--include-models", action="store_true")
        if name == "drill":
            r.add_argument("--expect-digest", required=True)
            r.add_argument("--expect-sha", required=True)
            r.add_argument("--baseline")
            r.add_argument("--baseline-sha256", help="operator-approved sha256 of the baseline file")
    st = sub.add_parser("status")
    st.add_argument("--store", default="r2", help="which record to show: r2 (default, production) or local:<dir>")
    return p


def main(argv: Optional[List[str]] = None, lock: Optional[NamedMutexLock] = None) -> int:
    args = build_parser().parse_args(argv)
    paths = Paths(args.backend_dir)
    if args.cmd == "status":
        st = read_status(paths.status_for(args.store))
        st["stale"] = is_stale(st)
        print(json.dumps(st, indent=2, sort_keys=True))
        return EXIT_OK
    lock = lock if lock is not None else NamedMutexLock()  # production CLI: always the production mutex (X-35)
    try:
        state = lock.acquire()
    except LockUnavailable as e:
        print(json.dumps({"result": "lock_unavailable", "error": str(e)}), file=sys.stderr)
        return EXIT_FAIL
    if state == BUSY:
        entry = append_skip(paths.skips, "skipped-overlap", _owner_started(paths))
        print(json.dumps(entry), file=sys.stderr)
        return EXIT_OVERLAP
    try:
        _write_owner(paths, state == ABANDONED)
        if args.cmd == "backup":
            return cmd_backup(args, paths, lock)
        return cmd_restore(args, paths, drill=args.cmd == "drill")
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
