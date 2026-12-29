# MR / MR+P13 / SPY 12-Month Paper Trial Runner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A standalone daily runner that keeps 12 isolated paper books (3 arms x 4 cost/tax cases) for 12 months and produces the design v3 verdict.

**Architecture:** New package `backend/paper_trial/`, run once per NYSE session after the close (`python -m paper_trial run`). It never touches the live app, `trading.db` or the live agents' state: it reuses only Mean Reversion's pure z-score code, keeps its own append-only journal per trial, and fills orders at the next session's open from daily bars. Tax and valuation are recomputed from the full journal every session (pure functions), so there is no incremental tax state to drift.

**Tech Stack:** Python 3.12 (`runtime\python\python.exe`), stdlib `decimal`/`dataclasses`/`json`, pandas (already installed, for the z-score), yfinance (already in requirements) for daily bars and corporate actions, unittest via `backend/run_tests.py`.

**Spec:** `C:\Users\gl450\.coordination\trading_app\strategy_trial_design_claude_v3_20261228.md` (sha256 3df36d8c498a0e97abc1699cce649a6e0f55eb807f194c8ea8fbaa188c82ab68), approved by ta-codex (`strategy_trial_design_codex_review_v3_20261228.md`) and by the operator on 2026-12-28 with: drawdown gate = **option B (unitized NAV)**, DD_A reported only; tax = the assumed rates.

## Global Constraints

- Paper only. No broker order, no write to `backend/trading.db`, `backend/data/*.json`, or any live-app file; no import of `main`, `database`, `lifespan` or `loops.trading_loop`.
- Money in `decimal.Decimal`, quantized to 0.01 USD only for display; shares are whole numbers (live chassis cuts to whole shares).
- Starting cash 100,000 per book; one withdrawal of exactly 10,000 at t0 before any order; units 1,000 at NAV 100 before t0, so 900 units after it.
- Cases: cost 10 bp (base) or 25 bp (stress) per executed side, no other fees; tax base (ST 37%, qualified dividend 20%, non-qualified dividend 37%) or adverse (+5 pp: 42% / 25% / 42%).
- Tax: FIFO lots; every gain in a 12-month trial is short-term; net loss earns no benefit (L and R floored at 0); wash sale = same ticker, 30 days before/after a realized loss on an actual sale; disallowed loss added to the replacement lot's basis; hypothetical liquidation (for L_t) and the final liquidation are not wash-tested.
- Valuation per book at each session close: C_t = sum(shares x close x cost_rate); L_t = tax on (realized + dividends + hypothetical liquidation at close net of C_t) minus tax paid, floored at 0; R_t = tax on realized + dividends only, floored at 0; B_t = cash + sum(shares x close) - C_t - L_t; entry cash = cash - R_t; NAV_t = B_t / units; DD_B = 1 - NAV_t / max NAV (since t0); DD_A = 1 - B_t / max B (including B_0- = 100,000).
- Stop rule (every book): DD_B > 0.20 at a close -> book stops entries, liquidates all at the next open (cost applied), then holds cash.
- Verdict per case: INVALID > RISK_FAIL (B book stopped) > ECON_FAIL (FINAL_B < FINAL_A + 2,000 or FINAL_B <= FINAL_C) > INCONCLUSIVE (B: < 100 episodes incl. open, < 30 symbols, or < 200 marked sessions) > PASS. FINAL = B_T + 10,000. Overall verdict is the worst case verdict.
- Every test file starts with `import tests._isolation  # noqa: F401 - must precede any backend import`; tests never use the network (feeds are faked).
- Trial data lives in `backend/data/paper_trial/<trial_id>/` (added to `.gitignore`).

## Frozen trial definitions (decided here; Codex reviews them with the plan)

- **Arm A, current MR:** entries = MR BUY rule (`z <= -1.5`, not held); exits = MR's own SELL rules (`z >= +1.5`; profit-take `-0.3 <= z <= 0.5` and unrealized PnL > 1%) evaluated at the close and filled next open, plus the live chassis stops evaluated on each later session's bar: hard stop at `avg_cost x (1 - 0.08)` and trailing stop once peak unrealized PnL (on closes) >= 100 USD at `avg_cost + 0.90 x peak_pnl / shares`. Not reproduced (disclosed in the report): the Bayes exit (needs live belief inputs), quarter-Kelly cap, risk-manager limits, intraday minute checks.
- **Arm B, MR + P13:** same entries and sizing as A; exits = P13 only (`stop = max(entry x 0.92, highest post-entry close x 0.88)`), no MR signal exits, no chassis stops (matches the E1 screen definition on `research/s1-shadow-trial:research/s1/e1_sim.py`).
- **Arm C, SPY:** buy all entry cash in whole shares at t0's open; dividends credited on the ex-date and reinvested at the next open in whole shares.
- **Stop-bar fill rule (A's stops and P13):** for a position held before the session: if `open <= level` exit at open, elif `low <= level` exit at `level`; then the close updates the high-water mark. Sells fill at `price x (1 - cost)`, buys at `price x (1 + cost)`.
- **Sizing (A and B):** `target = (cash + marked holdings) x 0.15 x min(1, |z| / 3)`, capped at `0.95 x entry cash`; shares = floor(target / close). At fill, shrink to what entry cash affords; zero shares -> record `rejected_for_cash`.
- **Universe:** a frozen symbol file given to `init` (proposed: S&P 100 constituents on the init date, SPY excluded from A/B); its sha256 goes in the start record.
- **Calendar:** NYSE sessions = weekdays minus `loops.market_calendar._nyse_holidays(year)`. t0 = first session after `init`; T = last session strictly before t0's date plus one year.
- **Missing data:** a held symbol with no bar for a session -> mark at the last close, `stale_mark` incident; 3 consecutive stale sessions for one symbol -> validity incident (verdict INVALID unless the report shows a delisting liquidation at the last price).

## Review Focus

1. Split or dividend on a day a stop also triggers: action applied before stop checks, so levels are compared in post-split prices.
2. Runner not run for several sessions (PC off): `run` must catch up session by session in order, never skip, never double-process.
3. Pending entry larger than cash at the open after a gap down elsewhere: shrink or reject, never negative cash.
4. Loss sale followed by a re-buy of the same ticker within 30 days in a later session: the earlier realized loss is disallowed retroactively and L/R rise.
5. Runner code or universe changed after `init`: `run` refuses and records a validity incident instead of trading.

---

### Task 1: Trial parameters and journal types

**Files:**
- Create: `backend/paper_trial/__init__.py`, `backend/paper_trial/params.py`, `backend/paper_trial/journal.py`
- Modify: `.gitignore` (add `backend/data/paper_trial/`)
- Test: `backend/tests/test_paper_trial_journal.py`

**Interfaces:**
- Produces: `params.CASES: dict[str, Case]` with keys `"base_base","base_adverse","stress_base","stress_adverse"`; `Case(cost: Decimal, st_rate: Decimal, qual_rate: Decimal, nonqual_rate: Decimal)`; `params.ARMS = ("A_mr","B_mr_p13","C_spy")`; constants `START_CASH=Decimal("100000")`, `WITHDRAWAL=Decimal("10000")`, `UNITS0=Decimal("1000")`, `DD_LIMIT=Decimal("0.20")`, `MR_POS=Decimal("0.15")`, `HARD=Decimal("0.08")`, `P13_TRAIL=Decimal("0.12")`, `TRAIL_GIVEBACK=Decimal("0.10")`, `TRAIL_MIN_PNL=Decimal("100")`.
- Produces: `journal.Event` (frozen dataclass: `session: date, kind: str, data: dict`), `journal.Journal(path: Path)` with `append(event)`, `events() -> list[Event]`, `last_session() -> date | None`. Kinds: `withdrawal, fill, split, dividend, mark, stop, rejected_for_cash, incident, tax_payment`. Storage: one JSON object per line, Decimals as strings, fsync after each append.

- [ ] **Step 1: Write failing tests**: `test_cases_values` asserts `CASES["stress_adverse"] == Case(Decimal("0.0025"), Decimal("0.42"), Decimal("0.25"), Decimal("0.42"))` and `CASES["base_base"].cost == Decimal("0.0010")`; `test_journal_roundtrip` appends a `fill` event with `Decimal("101.23")` to a temp-dir journal, reopens it, and asserts the Decimal round-trips exactly and `last_session()` returns its date; `test_journal_append_only` asserts appending an event whose session is earlier than `last_session()` raises `ValueError`.
- [ ] **Step 2:** Run `cd backend && ..\runtime\python\python.exe -m unittest tests.test_paper_trial_journal -v` -> FAIL (module missing).
- [ ] **Step 3:** Implement the two modules as specified.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): parameters and append-only journal`.

### Task 2: Tax model

**Files:**
- Create: `backend/paper_trial/tax.py`
- Test: `backend/tests/test_paper_trial_tax.py`

**Interfaces:**
- Consumes: `Case`, `Event` (Task 1).
- Produces: `TaxResult(realized_net: Decimal, dividends_tax: Decimal, R: Decimal, L: Decimal, lots: dict[str, list[Lot]])`; `Lot(symbol, shares: int, basis_per_share: Decimal, acquired: date)`; `compute_tax(events: list[Event], case: Case, marks: dict[str, Decimal], as_of: date, tax_paid: Decimal) -> TaxResult`. Recomputes FIFO lots, wash-sale adjustments, R and L from scratch. A dividend is qualified once the shares on which it was paid have been held 61 days within the 121-day window starting 60 days before the ex-date; until then it is taxed at the non-qualified rate.

- [ ] **Step 1: Write failing tests** (base_base case, cost already inside fill prices):
  - `test_gain_then_terminal_loss_zeroes_L`: buy 100 X @100, sell @200 (realized +10,000, R = 3,700); buy 100 Y @200, mark Y @100 with C=0 -> `L == 0`, `R == Decimal("3700")`.
  - `test_reserve_release_on_later_loss`: realized +1,000 then realized -1,000 on another ticker -> `R == 0`.
  - `test_net_loss_no_benefit`: realized -5,000 only -> `R == 0` and `L == 0`.
  - `test_wash_sale_retroactive`: buy 10 X @100 (d1), sell @90 (d2, loss 100), buy 10 X @95 (d20) -> realized loss disallowed, new lot basis 105, `realized_net == 0`.
  - `test_wash_window_boundary`: same as above with the re-buy on d2 + 31 days -> loss allowed (`realized_net == -100`).
  - `test_tax_paid_reduces_L_once`: realized +10,000, `tax_paid=3700` -> `L == 0`.
  - `test_dividend_rate_switches_at_61_days`: 10 SPY held, dividend 50 at day 10 -> taxed 37%; same lot evaluated at day 70 -> taxed 20%.
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_tax -v` -> FAIL.
- [ ] **Step 3:** Implement `compute_tax` in `tax.py`.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): FIFO tax model with wash sales and total liability`.

### Task 3: Book state and valuation

**Files:**
- Create: `backend/paper_trial/book.py`
- Test: `backend/tests/test_paper_trial_book.py`

**Interfaces:**
- Consumes: `Journal`, `Event`, `Case`, `compute_tax` (Tasks 1-2).
- Produces: `Book(arm: str, case_key: str, journal: Journal)` with `withdraw(session)`, `fill(session, symbol, side: str, shares: int, raw_price: Decimal) -> int` (applies cost; for buys shrinks to entry cash, returns shares filled, records `rejected_for_cash` when 0), `apply_split(session, symbol, ratio: Decimal)`, `apply_dividend(session, symbol, per_share: Decimal)`, `positions() -> dict[str, Position]`, `valuation(session, closes: dict[str, Decimal]) -> Valuation`, `stopped: bool`. `Position(symbol, shares, avg_cost, entry_session, high_close, peak_pnl)`. `Valuation(cash, holdings, C, L, R, B, entry_cash, units, nav, dd_a, dd_b)`. `valuation` appends a `mark` event and sets `stopped`/appends `stop` when `dd_b > DD_LIMIT`.

- [ ] **Step 1: Write failing tests:**
  - `test_withdrawal_units`: new book, `withdraw(t0)` -> cash 90,000, units 900, nav 100, `dd_a == Decimal("0.1")`, `dd_b == 0`.
  - `test_high_water_example`: drive B through 90,000 -> 95,000 -> 90,000 (cash-only book, adjust via a fill at a gain/loss) -> final `dd_a == Decimal("0.1")`, `dd_b` equals `1 - Decimal(90)/Decimal(95)` to 1e-9.
  - `test_buy_shrinks_to_entry_cash`: entry cash 1,000, request 20 @100 (cost 10 bp) -> fills 9 shares; request at price 2,000 -> returns 0 and journals `rejected_for_cash`.
  - `test_costs_subtracted_once`: one holding 100 @ close 50, base cost -> `C == Decimal("5.00")` and `B == cash + 5000 - 5 - L`.
  - `test_split_rescales`: 10 shares avg 100, 2:1 split -> 20 shares avg 50, high_close halved.
  - `test_stop_flag`: nav falls 21% from its peak -> `stopped is True` and one `stop` event.
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_book -v` -> FAIL.
- [ ] **Step 3:** Implement `book.py`; all state is derived from the journal on load (a Book reopened from its journal has identical positions and valuation).
- [ ] **Step 4:** Same command -> PASS, plus `test_reopen_identical` (reopen the journal, compare `positions()` and last `valuation`).
- [ ] **Step 5:** Commit `feat(paper-trial): journal-backed paper book with B_t, NAV and drawdowns`.

### Task 4: Exit rules

**Files:**
- Create: `backend/paper_trial/exits.py`
- Test: `backend/tests/test_paper_trial_exits.py`

**Interfaces:**
- Consumes: `Position` (Task 3).
- Produces: `Bar(session: date, open, high, low, close: Decimal)`; `stop_fill(level: Decimal, bar: Bar) -> Decimal | None` (open if open <= level, else level if low <= level, else None); `p13_level(pos: Position) -> Decimal` = `max(avg_cost x 0.92, high_close x 0.88)`; `arm_a_level(pos: Position) -> Decimal` = max of hard `avg_cost x 0.92` and, when `peak_pnl >= 100`, `avg_cost + 0.90 x peak_pnl / shares`; `mr_signal_exit(z: float, pnl_pct: float) -> bool` (True when `z >= 1.5` or (`-0.3 <= z <= 0.5` and `pnl_pct > 0.01`)).

- [ ] **Step 1: Write failing tests:** `test_gap_through_stop_fills_open` (level 92, open 90 -> 90); `test_intraday_touch_fills_level` (open 95, low 91 -> 92); `test_no_touch` (low 93 -> None); `test_p13_trail_dominates` (avg 100, high_close 120 -> level 105.6); `test_arm_a_trailing_needs_100_pnl` (10 shares avg 100, peak_pnl 99 -> level 92; peak_pnl 200 -> level 118); `test_mr_signal_exit_bounds` (z 1.5 True; z 0.4 with pnl 0.02 True; z 0.4 with pnl 0.005 False; z -0.31 with pnl 0.05 False).
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_exits -v` -> FAIL.
- [ ] **Step 3:** Implement `exits.py`.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): P13 and current-MR exit rules on daily bars`.

### Task 5: Entry signals and sizing

**Files:**
- Create: `backend/paper_trial/signals.py`
- Test: `backend/tests/test_paper_trial_signals.py`

**Interfaces:**
- Consumes: `agents.mean_reversion_agent.MeanReversionAgent._calculate_zscore` (reused unchanged; requires >= 25 rows with a `close` column).
- Produces: `zscore(closes: list[Decimal]) -> tuple[float, float] | None` returning `(z, z_trend)` via one module-level `MeanReversionAgent()` instance; `entry_shares(z: float, close: Decimal, total_value: Decimal, entry_cash: Decimal) -> int` per the frozen sizing rule.

- [ ] **Step 1: Write failing tests:** `test_zscore_matches_agent` (a 30-close synthetic series: result equals the agent's `z_score`/`z_trend`); `test_zscore_short_series_none` (24 closes -> None); `test_entry_shares` (`z=-3`, close 100, total 100,000, entry cash 100,000 -> 150; `z=-1.5` -> 75; entry cash 1,000 -> 9); `test_agent_construction_is_offline` (patch `socket.socket.connect` to raise; constructing the module instance and calling `zscore` succeeds and no file under `backend/data/` changes).
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_signals -v` -> FAIL.
- [ ] **Step 3:** Implement `signals.py`.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): reuse MR z-score for entries and sizing`.

### Task 6: Daily data feed and session calendar

**Files:**
- Create: `backend/paper_trial/feed.py`
- Test: `backend/tests/test_paper_trial_feed.py`

**Interfaces:**
- Produces: `sessions_between(start: date, end: date) -> list[date]` (weekdays minus `loops.market_calendar._nyse_holidays`); `trial_end(t0: date) -> date` (last session strictly before `t0.replace(year=t0.year + 1)`; Feb 29 -> Feb 28); `DailyFeed` protocol: `bars(symbols: list[str], start: date, end: date) -> dict[str, list[Bar]]`, `actions(symbols, start, end) -> list[Action]`; `Action(session: date, symbol: str, kind: "split"|"dividend", value: Decimal)`; `YFinanceFeed` implementing it with `yf.Ticker(s).history(start, end + 1 day, auto_adjust=False, actions=True)` (raw OHLC; `Stock Splits` and `Dividends` columns become Actions; dividends dated on the ex-date).

- [ ] **Step 1: Write failing tests:** `test_sessions_skip_holidays` (2027-07-05 observed holiday absent; 2027-07-06 present); `test_trial_end` (`t0=2027-01-04` -> `2027-12-31`; `t0=2028-02-29` -> last session before `2029-02-28`); `test_yfinance_feed_parses` (patch `yf.Ticker` to return a fixture DataFrame with one split row 2.0 and one dividend 0.50: assert two Actions and raw OHLC Decimals); `test_yfinance_feed_no_network` (patched; `socket.socket.connect` raising is never hit).
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_feed -v` -> FAIL.
- [ ] **Step 3:** Implement `feed.py`.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): NYSE session calendar and yfinance daily feed`.

### Task 7: Session engine

**Files:**
- Create: `backend/paper_trial/engine.py`
- Test: `backend/tests/test_paper_trial_engine.py`

**Interfaces:**
- Consumes: Tasks 1-6.
- Produces: `Trial(root: Path)` loading 12 `Book`s from `root/<arm>__<case>.jsonl` plus `root/pending.json`; `run_session(trial: Trial, session: date, bars: dict[str, Bar], history: dict[str, list[Decimal]], actions: list[Action]) -> None`; `run_until(trial: Trial, feed: DailyFeed, today: date) -> list[date]` processing every unprocessed session up to the last completed one, in order. Event order inside `run_session`, per book: (1) apply that session's splits then dividends; (2) fill pending orders at the open (stopped books: only their liquidation orders); (3) stop checks for positions entered before this session (A: `arm_a_level`; B: `p13_level`); (4) update `high_close`/`peak_pnl` from the close; (5) `valuation` at the close (may set `stopped`); (6) queue next-open orders: stopped -> liquidate all; A -> MR signal exits and entries; B -> entries only; C -> SPY buy with entry cash at t0 and after dividends. A session already in a book's journal is skipped (idempotent).

- [ ] **Step 1: Write failing tests** (fake feed, 3 symbols, synthetic bars):
  - `test_order_fills_next_open_not_same_bar`: z <= -1.5 at session 26's close -> fill at session 27's open x 1.001, never at session 26's close.
  - `test_split_before_stop_check`: 2:1 split and a low that would trigger only in pre-split prices on the same session -> no exit.
  - `test_catch_up_in_order`: 5 unprocessed sessions -> `run_until` returns them in order; a second call returns `[]` and journals are unchanged.
  - `test_cases_diverge_on_cash`: identical signals, stress book ends with fewer shares than base book on a cash-constrained entry.
  - `test_stopped_book_liquidates_then_idles`: forced 21% NAV drop -> next open sells everything, later signals produce no fills.
  - `test_b_has_no_mr_signal_exit`: z rises to 1.6 -> A sells next open, B still holds.
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_engine -v` -> FAIL.
- [ ] **Step 3:** Implement `engine.py`.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): session engine with fixed event order and catch-up`.

### Task 8: Start record, verdict and CLI

**Files:**
- Create: `backend/paper_trial/start_record.py`, `backend/paper_trial/verdict.py`, `backend/paper_trial/__main__.py`
- Test: `backend/tests/test_paper_trial_cli.py`

**Interfaces:**
- Consumes: Tasks 1-7.
- Produces: `write_start_record(root: Path, universe_file: Path, t0: date) -> dict` (git HEAD SHA with a clean `backend/paper_trial/` tree required, sha256 of every `paper_trial/*.py`, of `agents/mean_reversion_agent.py`, of the universe file and of `params.py`; t0, T, design sha256 `3df36d8c...`, data source `yfinance raw`); `verify_start_record(root) -> list[str]` (empty when unchanged); `verdict(trial: Trial) -> dict` with per case `final_A/B/C`, `dd_a_max`, `dd_b_max`, `stopped`, `episodes` (entries from flat, open ones counted), `symbols`, `marked_sessions`, `reconciled` (final liquidation at T's close with cost equals `B_T` exactly) and `verdict` per the precedence; overall = worst. CLI: `python -m paper_trial init --root R --universe F`, `run --root R`, `status --root R`, `report --root R` (JSON to stdout). `run` refuses (exit 2, `incident` journaled) when `verify_start_record` is non-empty; after T it performs the final liquidation and `tax_payment` once.

- [ ] **Step 1: Write failing tests:** `test_init_writes_record_and_withdraws` (12 journals each start with `withdrawal`); `test_run_refuses_after_code_change` (modify a copied `paper_trial` file hash in the record -> exit code 2 and one `incident`); `test_verdict_precedence` (synthetic per-case summaries: B stopped + low coverage -> `RISK_FAIL`; B below A + 2,000 -> `ECON_FAIL`; 99 episodes -> `INCONCLUSIVE`; all good -> `PASS`; overall = worst); `test_final_reconciles` (after T, cash after liquidation and `tax_payment` equals the last `B_T`).
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_cli -v` -> FAIL.
- [ ] **Step 3:** Implement the three modules.
- [ ] **Step 4:** Same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): start record, verdict and CLI`.

### Task 9: End-to-end replay, docs, full suite

**Files:**
- Test: `backend/tests/test_paper_trial_e2e.py`
- Modify: `AGENTS.md` (architecture section: one paragraph on `backend/paper_trial/`, its isolation from the live app, and its run command)
- Create: `docs/paper_trial_runbook.md` (init, daily run, catch-up, report, what the operator schedules)
- Modify: `docs/agents/test-coverage.md` (one row per new `paper_trial` module -> its test file)

- [ ] **Step 1: Write the failing test** `test_full_year_synthetic`: a fake feed with 30 symbols and 260 sessions of seeded random-walk OHLC including one split and SPY dividends; `init` then `run_until` to past T; assert every book's journal has exactly the trial's sessions once, `verdict` returns one of the five labels for all four cases, every case `reconciled is True`, and no file outside the temp root changed.
- [ ] **Step 2:** Run `..\runtime\python\python.exe -m unittest tests.test_paper_trial_e2e -v` -> FAIL until wiring is complete, then fix wiring only.
- [ ] **Step 3:** Write the AGENTS.md paragraph and runbook.
- [ ] **Step 4:** Run the full suite `cd backend && ..\runtime\python\python.exe run_tests.py` -> all pass; `tests.test_security` -> OK.
- [ ] **Step 5:** Commit `test(paper-trial): end-to-end synthetic year; docs`, push, open the PR for ta-codex exact-head review. Mutation testing (Cosmic Ray) on `tax.py` and `book.py` runs before the review request; survivors are killed or dispositioned in the PR.

## Out of scope (separate authorization)
- Choosing t0 and running `init` on the real universe (operator start date).
- Scheduling the daily `run` (a Windows scheduled task needs operator approval).
- Including `backend/data/paper_trial/` in the offsite backup.
