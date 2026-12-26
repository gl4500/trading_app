# offsite_backup: Stage A offsite backup to Cloudflare R2

Action TA-cloudflare-hosting-20261220. Plan: `.coordination/trading_app/cloudflare_stage_a_backup_plan_v3.md` (85e7f8ed) plus addendum `cloudflare_stage_a_backup_plan_v3_addendum_c1c2.md` (71851167). The operator agreed to the recovery contract and the closure label on 2026-12-20.

It runs as **its own process**, never inside the trading loop. It reads the live database **read-only**, using the SQLite online backup API, and writes nothing into the running app.

## What is backed up (recovery contract)

| Class | Files | Guarantee |
|---|---|---|
| A | `trading.db`, copied with the online backup API | Checked: integrity check, foreign-key check, and same-snapshot facts (schema, row counts, rowid ranges, content hashes) |
| H | `data/history/*.parquet` | Checked: every row group and column is read in full, against a registered schema |
| S | `learning.json`, `risk_assessment.json` | Checked: a JSON object with the keys the app's readers need. Advisory state: it may be older than the DB. |
| D | `data/trade_history/*.parquet` | Optional, rebuildable from the DB, diagnostic only |
| M | `data/models/**` | **Retained for inspection, unverified, never installed.** Models come back by retraining. |
| T | git-tracked, unmodified source under `data/` | Covered by the source SHA, not copied |
| X | `agent_picks.json`, `scan_cache.json`, `sectors.json`, `__pycache__` | Rebuilt by the app, not copied |
| U | anything else | **The backup refuses** until the file is classified in reviewed code |

**Not backed up:** `.env` (secrets) and non-secret runtime configuration. Keep `.env` safe separately. The manifest records the source git SHA, a dirty flag, the requirements hash and the Python version.

## Commands (run from `backend\`)

```bat
C:\Users\gl450\trading_app\runtime\python\python.exe -m offsite_backup backup --store r2
C:\Users\gl450\trading_app\runtime\python\python.exe -m offsite_backup drill --store r2 --generation <id> --target <empty scratch dir> --expect-digest <digest> --expect-sha <git sha> [--baseline <file> --baseline-sha256 <approved sha256>] [--include-models]
C:\Users\gl450\trading_app\runtime\python\python.exe -m offsite_backup inspect --store r2 --generation <id> --target <empty scratch dir>
C:\Users\gl450\trading_app\runtime\python\python.exe -m offsite_backup status [--store r2|local:<dir>]
```

- **Exit codes:** 0 ok, 2 refused, 3 skipped-overlap (another run holds the lock), 1 any other failure.
- **No PYTHONPATH needed.** The CLI puts the repo-root `site-packages` on `sys.path` itself, as `main.py` does, so the scheduled task can run the command exactly as written (found 2026-12-22: without this it failed with `ModuleNotFoundError`).
- **`--store local:<dir>`** gives a local store, for testing.
- **One status record per store.** R2 runs write `offsite_backup_status.json` (the production record that `status` shows by default). Each local directory has its own record, `offsite_backup_status.local-<16 hex>.json`, keyed by the resolved directory and naming it in its `store` field; local runs never touch the production record (found 2026-12-22: the lock check below had overwritten it), and two directories never share one. `status --store local:<dir>` shows that directory's record. An unsupported `--store` value is refused (status exit 2, backup/drill exit 1) and writes nothing.
- **`--hold-lock-seconds`** is a test-only flag, allowed only with a local store. It exists for the cross-session check below.
- **No lock override on the command line (X-35).** The CLI always takes the production mutex. Automated end-to-end tests start the real CLI through a test-only wrapper that passes a session-local mutex to `main(lock=...)`, so concurrent test runs never contend; that seam is reachable only from Python test code.

## Labels (one table for drill, status and closure)

| Label | Meaning |
|---|---|
| `failed` | A refusal, or any structural check false |
| `inspection-only` | The structural checks pass, but the trusted digest or source SHA was not given |
| `structural-recovery` | A drill with a matching trusted digest and SHA, a clean source, and every structural check true. Business discrepancies are reported as unverified. |
| `recovery-point` | `structural-recovery`, with every business discrepancy matched exactly to an operator-approved baseline (or no discrepancies at all) |

- **The trusted digest** is `last_success_digest` from `offsite_backup_status.json`, as recorded in the ledger at publish time. There is no signing key: the trust rests on that local record.
- **Business diagnostics** are cash replay and net shares per symbol. They only classify; they never repair anything. Categories: `match`, `zero-trade-clean`, `lag-explained`, `split-candidate`, `missing-performance`, `unexplained`.
- **A baseline file** looks like `{"version": N, "entries": [<discrepancy dicts, optional "tolerance">]}`.
  - It is operator-approved, and its sha256 is recorded in the ledger.
  - A drill uses it **only** when `--baseline-sha256` matches the file's digest and the file passes schema validation. Otherwise the drill refuses (exit 2). Tolerances must be finite numbers ≥ 0.
  - Without a baseline, discrepancies keep the label at `structural-recovery`.
- **"Clean source" (R7)** means no tracked *source* change.
  - Runtime data the app rewrites while running is not source: the S/X/H/D/M paths (`agent_picks.json`, `scan_cache.json`, `risk_assessment.json`, history, models) and the live DB.
  - Edits to code, config, `requirements.txt` or anything outside `backend/` mark the source dirty, and a drill of that generation is `failed`.

## Operator setup

1. **Credentials.** In the repo-root `.env`, set `R2_ENDPOINT`, `R2_BUCKET`, `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`. Use a token scoped to the `trading-app-data` bucket with Object Read & Write only.
   - A Read & Write token can also delete or replace objects. An R2 bucket lock is the protection against that, and it is the operator's choice.
   - The token exposed on 2026-12-20 must be rolled before the first remote run.
2. **Scheduler entry.** Same Windows account as any manual run.
   - Program: `C:\Users\gl450\trading_app\runtime\python\python.exe`
   - Arguments: `-m offsite_backup backup --store r2`
   - Start in: `C:\Users\gl450\trading_app\backend`
   - Trigger: daily at 02:30.
   - Settings: "Do not start a new instance"; "Stop the task if it runs longer than 1 hour".
3. **Cross-session lock check**, once, before relying on the schedule:
   1. Start `backup --store local:<scratch> --hold-lock-seconds 120` in a console.
   2. Meanwhile run `schtasks /run /tn <task>`.
   3. The scheduled run must exit 3 and append `skipped-overlap` to `offsite_backup_skips.log`.
   - Until this passes, cross-session exclusion is **unverified**. The unit tests cover the same session only.
4. **Drills.** Run a timed `drill` into an empty scratch dir monthly. Recovery time (RTO) is stated only from a measured drill.

## Time limit (what `--timeout-seconds` does and does not guarantee)

**Default: 1 h.** The deadline is checked at these points:
- after every SQLite backup step (256 pages);
- before every file copy in capture;
- before every object upload;
- **again just before the manifest is published**;
- on every page of the budget listing.

A run past its deadline publishes no generation, exits 1, and keeps the last success.

**Each R2 call is bounded by a 30 s connect timeout and a 120 s read timeout,** with up to 3 retries (4 attempts in all, botocore standard mode). So **one step can overrun the deadline**: one backup step, one file copy or one network call. A stalled call stops after its timeouts, up to about 4 × 150 s plus backoff. A slow transfer that keeps receiving data is **not** cut off by the read timeout, so one upload has no fixed bound. The limit is therefore not a hard kill.

**The outer containment is the scheduler's "Stop the task if it runs longer than 1 hour".** That only applies to scheduled runs. Manual runs rely on the checks above.

A deadline hit during the post-publication budget listing keeps the published success, and records `bucket_bytes: null` plus a `budget_note`.

## Offline install limitation

The offline wheel cache `backend/packages/` has **no boto3/botocore wheels**. A fresh offline install can run local-store backups but not `--store r2` until those wheels are added. This is a follow-up owned by ta-claude, and any download needs operator approval.

`boto3==1.42.83` is pinned exactly. Its dependencies (botocore, s3transfer, jmespath, urllib3) are resolved by ranges, so the dependency graph is not fully locked.

## Policy defaults

- RPO is 24 h.
- Retention is keep-all: nothing is ever deleted by this tool.
- A budget warning fires at 8 GB of bucket bytes, counted with paginated listing.
- R2 Standard costs $0.015/GB-month, rising to $0.0185 from 2027-03-15 for existing subscriptions.
- Any change to these is an operator decision.

## Files written

All of these are gitignored, under `backend\`:
- `offsite_backup_status.json`, the R2 record, written only by the lock owner. A failed run never clears the last success.
- `offsite_backup_status.local-<16 hex>.json`, one per local store directory (tests and the lock check), same rules.
- `offsite_backup_skips.log`, append-only.
- `.offsite_backup.lock`, diagnostic owner information only. Ownership is decided by the kernel mutex `Global\trading_app_offsite_backup`.
- `.offsite_staging\<generation>\`, removed after each run.

## Tests

- **Unit, integration and e2e tests** run with the bundled runtime: from `backend\`, `C:\Users\gl450\trading_app\runtime\python\python.exe run_tests.py`, inside an operator test window.
- **Hypothesis property tests and Cosmic Ray mutation testing** run from the isolated tool venv `C:\Users\gl450\.ta_test_tools\venv` (operator-authorized 2026-12-20: hypothesis 6.177.1, cosmic_ray 8.9.0).
