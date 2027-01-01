# Paper trial runbook (`backend/paper_trial/`)

Operator procedure for the standalone 12-month paper-trading trial: three arms (A "MR daily proxy",
B "MR daily proxy + P13 exit", C "SPY buy and hold") x two cost cases (10 / 25 bp per side; no tax since
the operator decision of 2027-01-01) = 6 paper books. Paper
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
- **Unlocking** a stale lock and **removing** a crashed init's root. (Whether an earlier integrity
  refusal or run failure invalidates the trial is not an operator decision: it always does, for
  every case; ruling R38, see "Incident files" under report.)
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

## What is frozen for the trial (ruling R36)

The start record pins, for the whole trial (t0 through T):

- the six recorded library versions: pandas, numpy, yfinance, curl_cffi, requests and tzdata
  (and the interpreter's Python version, which is recorded and verified the same way);
- the universe file: the source file named at `init`, while it exists at that path (its sha256 is
  recorded over the raw bytes, so even a line-ending change counts), and the copy in the root;
- the `backend\paper_trial\*.py` code (hashed over LF-normalised bytes, so a line-ending-only
  rewrite is not a change; ruling R35).

Any change to one of them makes every later `run` exit 2 (integrity refusal), permanently: there
is no re-baseline command or procedure, because one would weaken the integrity check the design
requires. In particular, upgrading yfinance mid-trial (often needed when Yahoo changes its API)
ends the trial's ability to run; not upgrading may leave it stalled at exit 4. The libraries live in
the live app's shared `site-packages`, so an upgrade made for the live app also ends the trial.

**Operator decision before `init`:** whether to run the trial from a dedicated, pinned interpreter
or environment used only by the trial, so that live-app upgrades cannot reach it. Creating one is
an install and needs operator authorization; no agent sets it up.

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

**Catch-up.** Missed days are caught up by the next `run` after 18:00 ET on a session day, or at
any time on a non-session day (weekend or holiday): it processes every due session in order, from
the stored snapshots, one file each. A catch-up run on a session day before 18:00 ET (for example
the morning after the PC was off at 18:00, or a missed scheduled task that fires on wake) exits 4
with "rerun after 18:00 ET" and stores nothing (ruling R33): a fetch retrieved on the date of a
later session may already be in that session's split units, which are not known until its own
snapshot is stored, and storing it would record a permanent validity incident on every held symbol.
Rerun that evening. A fetch retrieved after midnight ET on a session day (a run that crosses
midnight) is refused the same way. Rerunning
after a crash recomputes the same files (byte-identical once a fetch's snapshots were all stored).

**A symbol the vendor stops returning** (ruling R34). If a symbol that has a bar in the stored
overlap session (the last stored session before the ones being fetched) comes back with zero rows
for the whole request, `run` treats it as a feed failure: exit 4, nothing stored. yfinance hides
most per-ticker errors behind an empty result, so this is normally transient: rerun later. If it
persists over several runs (for example the symbol was delisted, renamed or halted), the trial
stalls at exit 4 by design; the runner has no way to drop the symbol. The operator decides, and
there is no clean resolution: changing the universe file or the code ends the trial's ability to
run (exit 2, see "What is frozen for the trial" below), and every validity incident invalidates
its case (R26) with no resolution path, so a later stored gap in a held symbol makes its cases
`INVALID`.

**Final session T.** No entries are queued at T-1's close. At T every remaining position is sold at
T's close (MOC), any tax due is paid (zero at the current no-tax rates) and nothing is queued; the session file carries each book's
"final" block (FINAL = cash after the close stage + dividend receivables + 10,000) and the
reconciliation `cash_after + receivables == B_T`.

### Exit codes (run, and the others where they apply)

| Code | Meaning | What to do |
|---|---|---|
| 0 | OK (run: printed the sessions processed) | Nothing. |
| 1 | Usage or precondition: bad arguments, root not allowed or missing, `init` before the warm-up closed, invalid universe | Fix the command or wait until after 18:00 ET. |
| 2 | Integrity refusal: `init` on a non-empty root; `run` when any integrity check fails (including malformed data of any kind) or when processing fails after integrity passed (`run_failed`, which includes a disk-full or other write failure mid-run); `report` when integrity problems were found | Read the new `incidents\<utc>.json` (run) or the printed problems. Do not edit or delete session or snapshot files. A write failure: free space and rerun (no partial session is ever committed). Either way the trial's verdict is already lost: an `integrity_refusal` or `run_failed` incident file makes every case `INVALID` for good, even if the cause is reverted (ruling R38). The trial can still be run to T for its figures. |
| 3 | Run lock held: another `run` or `report` is active, or a stale lock remains | Wait and retry. If no runner is alive (check the pid printed with the lock against the process list), use `unlock`. |
| 4 | Data unavailable: a due session (or an init warm-up session) has no published bars yet, or the feed raised (network, vendor), or the fetch cannot be stored yet: a catch-up on a session day before 18:00 ET (R33, message "rerun after 18:00 ET") or a symbol that returned zero rows although it has a bar in the stored overlap session (R34) | Rerun later (after 18:00 ET for R33); nothing from that fetch was stored. A day that never gets published, or a symbol that never comes back, stalls the trial visibly here (see "A symbol the vendor stops returning"). |

`run` exits 2 and 4 write a new `incidents\<utc>.json` (so does a feed error at init). Exit 2 files
(`integrity_refusal`, `run_failed`) invalidate every case permanently; exit-4 files (`data_unavailable`,
`feed_error`) do not (see "Incident files" under report).

### report

```bat
... -m paper_trial report --root data\paper_trial\trial-2027
```

Integrity check plus the verdict (JSON). Before T is processed the status is `RUNNING` with current
figures, never a verdict. After T, per case: `INVALID` > `RISK_FAIL` > `ECON_FAIL` > `INCONCLUSIVE`
> `PASS`, overall = worst case (checks: B >= A + 2,000; B > C; B never stopped; B's coverage >= 100
episodes, >= 30 symbols, >= 200 marked sessions). It also lists `incidents\*.json` (count, kinds,
names, and which of them invalidate), plus the labels, exceptions and research assumptions.

`report` takes the run lock while it computes, so it exits 3 while a run (or a stale lock) holds
it. It writes nothing except that transient lock file. Exit 2 if integrity problems were found.

**Every validity incident invalidates its case (ruling R26).** Any incident recorded in a session
file that lists one of a case's books makes that case `INVALID`. There is no resolution record and
no path to clear one: the design's exception (a data error corrected by a snapshot stored before the
decision) cannot occur, because snapshots are immutable and never refetched. A false `INVALID` is
reviewable by the operator, not repairable by the runner. Non-invalidating `data_gap` notes (a gap
in a symbol no book holds or has ordered) are counted in the report only.

**Incident files: integrity refusals and run failures invalidate every case for good (ruling
R38).** Any `incidents\*.json` of kind `integrity_refusal` (any integrity mismatch: hash chain,
snapshot hash, replay, start record, code, library or universe file) or `run_failed` makes every
case `INVALID`, even if the cause is later reverted and later runs pass the integrity check. The
report names the files (`incident_files.invalidating`, and `invalidating_incident_files` per case).
An unrecognized kind, or an incident file that cannot be read, also invalidates (fail-closed).
Exit-4 retries do not: `data_unavailable` and `feed_error` files are listed only. A lock held
(exit 3) writes no incident file. There is no operator disposition record: the history is never
edited, and a wrongly lost verdict (for example a benign disk-full crash) is reviewable by the
operator from that history, not repairable by the runner.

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
