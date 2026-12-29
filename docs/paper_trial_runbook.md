# Paper trial runbook (`backend/paper_trial/`)

Operator procedure for the standalone 12-month paper-trading trial: three arms (A "MR daily proxy",
B "MR daily proxy + P13 exit", C "SPY buy and hold") x four cost/tax cases = 12 paper books. Paper
only: no broker call, no order leaves the machine. The runner never imports the live app
(`backend/agents`, `main`, `config`, the database): a test imports the package in a clean
subprocess and checks `sys.modules`.

Design: `C:\Users\gl450\.coordination\trading_app\strategy_trial_design_claude_v3_20261228.md`.
Plan: `docs/superpowers/plans/2026-12-28-paper-trial-runner.md`. Rulings cited below (R25, R26)
are the implementation rulings recorded in the PR description.

## What the operator decides (agents do not)

- **The start date.** `init` fixes t0 (the first session after the init date) and so the whole
  trial year. Running `init` on the real universe needs the operator's authorization.
- **The research assumptions below** need an operator disposition before `init`.
- **Scheduling.** No agent creates a Windows scheduled task, cron entry or any other timer for the
  trial. If the operator wants the daily run automated, the operator creates the task.
- **Unlocking** a stale lock, **removing** a crashed init's root, and whether an earlier integrity
  refusal invalidates the trial.
- **Offsite backup** of the trial root (out of scope here; the root is gitignored).

## Research assumptions needing operator disposition (printed in every report)

1. The MR arms are a daily-bar proxy (operator-approved 2026-12-29).
2. Dividend cash becomes spendable a fixed 30 sessions after the ex-date. This is a research
   cash-availability assumption, not a verified pay-date bound (the data source has no pay date).

Documented exceptions of arm A against the live MR stack (also printed in every report): arm A is a
proxy, never "current MR". It has no Bayes exit, no quarter-Kelly cap and no RiskManager limits;
stops are checked on daily bars, not every minute; sizing is whole shares from the close; costs are
modeled (live has none).

## Where the trial lives

The root must be a strict subdirectory of `backend/data/paper_trial/` (gitignored) or of the OS temp
directory; anything else exits 1. Use one root per trial, for example
`backend\data\paper_trial\trial-2027`. Inside it:

| Path | Written by | Notes |
|---|---|---|
| `init.json` | `init` | 12 books after the t0 withdrawal; C's buy of SPY queued for t0's open |
| `start_record.json`, universe copy | `init` | code, universe, init and warm-up hashes, parameters, versions; verified at every run |
| `data/<YYYY-MM-DD>.json` | `init`, `run` | one immutable as-observed snapshot per session, never refetched or rewritten |
| `sessions/<YYYY-MM-DD>.json` | `run` | one file per processed session, hash-chained; a session is processed iff its file exists |
| `incidents/<utc>.json` | `run`, `init` | a new file per refusal or failure; history is never edited |
| `lock` | `run`, `report` | pid and start time of the holder |

Run every command from the `backend\` folder of the checkout whose `paper_trial\*.py` files match
the start record, with the runtime interpreter. Any change to those files makes `run` refuse
(exit 2) for the rest of the trial; the code hashes are the binding check (git state is recorded for
information only).

```bat
cd C:\Users\gl450\trading_app\backend
set PYTHONPATH=..\site-packages
C:\Users\gl450\trading_app\runtime\python\python.exe -m paper_trial <command> --root data\paper_trial\trial-2027
```

## Commands

### init (once, operator-authorized)

```bat
... -m paper_trial init --root data\paper_trial\trial-2027 --universe <universe file>
```

- The universe file has one symbol per line (`#` comments and blank lines allowed); SPY is refused
  (it is arm C's only holding and never an A/B symbol). Its sha256 goes into the start record.
- t0 is the first session strictly after the init date (America/New_York); T is the last session
  strictly before t0 + 1 year.
- Run it after 18:00 ET: the 60 warm-up sessions before t0 are fetched in one request and the last
  of them must be complete, otherwise exit 1.
- The root must be absent or empty (a root holding only `incidents/` is accepted), otherwise exit 2.
- Nothing is written until the warm-up fetch succeeds. A feed error writes `incidents/<utc>.json`
  and exits 4; a warm-up with no bars exits 4 and writes nothing.

**Crashed init recovery** (init died after writing some files): check that the root has no
`sessions\` folder (`dir <root>`); if it has none, the trial never started, so remove exactly that
root folder (by its full path, never a pattern) and run `init` again. If `sessions\` exists, the
trial has started: do not remove anything; stop and decide.

### run (daily, after 18:00 ET)

```bat
... -m paper_trial run --root data\paper_trial\trial-2027
```

Processes every due session through the last completed one (the latest session whose 16:00 close
is at least 2 hours past). Order: take the lock; remove orphan `sessions\.<date>.tmp` files by exact
name; full integrity check (start record, session names and gap-free prefix, hash chain, snapshot
hashes, byte-for-byte replay of every session from `init.json` and the stored snapshots); fetch only
the sessions not yet stored (plus one stored overlap session, checked for the vendor's split units);
store snapshots; process and commit one session file per session. A late-trial run spends roughly
30-40 s on the replay (ruling R25).

**Catch-up.** Missed days need nothing special: the next `run` processes every due session in
order, from the stored snapshots, one file each. Rerunning after a crash recomputes the same files
(byte-identical once a fetch's snapshots were all stored).

**Final session T.** No entries are queued at T-1's close. At T every remaining position is sold at
T's close (MOC), the tax due is paid and nothing is queued; the session file carries each book's
"final" block (FINAL = cash after the close stage + dividend receivables + 10,000) and the
reconciliation `cash_after + receivables == B_T`.

### Exit codes (run, and the others where they apply)

| Code | Meaning | What to do |
|---|---|---|
| 0 | OK (run: printed the sessions processed) | Nothing. |
| 1 | Usage or precondition: bad arguments, root not allowed or missing, `init` before the warm-up closed, invalid universe | Fix the command or wait until after 18:00 ET. |
| 2 | Integrity refusal: `init` on a non-empty root; `run` when any integrity check fails (including malformed data of any kind) or when processing fails after integrity passed (`run_failed`, which includes a disk-full or other write failure mid-run); `report` when integrity problems were found | Read the new `incidents\<utc>.json` (run) or the printed problems. Do not edit or delete session or snapshot files. A write failure: free space and rerun (no partial session is ever committed). Anything else: stop and decide; whether a refusal invalidates the trial is the operator's call. |
| 3 | Run lock held: another `run` or `report` is active, or a stale lock remains | Wait and retry. If no runner is alive (check the pid printed with the lock against the process list), use `unlock`. |
| 4 | Data unavailable: a due session (or an init warm-up session) has no published bars yet, or the feed raised (network, vendor) | Rerun later; nothing from that fetch was stored. A day that never gets published stalls the trial visibly here. |

`run` exits 2 and 4 write a new `incidents\<utc>.json` (so does a feed error at init).

### report

```bat
... -m paper_trial report --root data\paper_trial\trial-2027
```

Integrity check plus the verdict (JSON). Before T is processed the status is `RUNNING` with current
figures, never a verdict. After T, per case: `INVALID` > `RISK_FAIL` > `ECON_FAIL` > `INCONCLUSIVE`
> `PASS`, overall = worst case (checks: B >= A + 2,000; B > C; B never stopped; B's coverage >= 100
episodes, >= 30 symbols, >= 200 marked sessions). It also lists `incidents\*.json` (count, kinds,
names) without changing the verdict, plus the labels, exceptions and research assumptions.

`report` takes the run lock while it computes, so it exits 3 while a run (or a stale lock) holds
it. It writes nothing except that transient lock file. Exit 2 if integrity problems were found.

**Every validity incident invalidates its case (ruling R26).** Any incident recorded in a session
file that lists one of a case's books makes that case `INVALID`. There is no resolution record and
no path to clear one: the design's exception (a data error corrected by a snapshot stored before the
decision) cannot occur, because snapshots are immutable and never refetched. A false `INVALID` is
reviewable by the operator, not repairable by the runner. Non-invalidating `data_gap` notes (a gap
in a symbol no book holds or has ordered) are counted in the report only.

### status

```bat
... -m paper_trial status --root data\paper_trial\trial-2027
```

Read-only summary without the replay: trial id, t0, T, sessions processed, last and next session,
the lock file's contents if one exists, the number of incident files, whether the start record
exists. It does not take the lock (so it also answers while a run is active) and changes nothing.

### unlock (operator only)

```bat
... -m paper_trial unlock --root data\paper_trial\trial-2027
```

Prints the lock file's contents (pid, start time), then removes that exact file. Use it only after
checking that the printed pid is not a running `paper_trial` process: removing the lock of a live
run lets a second runner interleave.

## What the operator schedules (if anything)

One daily `run` after 18:00 ET on session days (weekends and holidays are harmless: the run finds
nothing due and exits 0). Optional: a `report` after the run. Alert on any non-zero exit code. A
scheduled job must not run `unlock`, `init` or any cleanup.
