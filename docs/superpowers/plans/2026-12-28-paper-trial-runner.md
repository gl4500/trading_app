# MR Daily Proxy / MR Daily Proxy + P13 / SPY — 12-Month Paper Trial Runner Implementation Plan (v3)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A standalone daily runner that keeps 12 isolated paper books (3 arms x 4 cost/tax cases) for 12 months and produces the design v3 verdict.

**Architecture:** New package `backend/paper_trial/`, run once per NYSE session after the close (`python -m paper_trial run`). Its runtime import closure is the package itself plus stdlib, pandas and yfinance: no live-app module is imported at runtime (live code is used only as a test oracle). Each processed session is one atomically written file holding all 12 books' events and next-session orders, built only from immutable, as-observed data snapshots stored under the trial root, so a crash or a catch-up replays to exactly the same result.

**Tech Stack:** Python 3.12 (`C:\Users\gl450\trading_app\runtime\python\python.exe`), stdlib `decimal`/`dataclasses`/`json`/`os`, pandas, yfinance (installed: `site-packages`), unittest via `backend/run_tests.py`; Hypothesis 6.177.1 and Cosmic Ray 8.9.0 from `C:\Users\gl450\.ta_test_tools\venv\Lib\site-packages` (test-only, never imported at runtime).

**Spec:** `C:\Users\gl450\.coordination\trading_app\strategy_trial_design_claude_v3_20261228.md` (sha256 3df36d8c498a0e97abc1699cce649a6e0f55eb807f194c8ea8fbaa188c82ab68). Operator decisions 2026-12-28: drawdown gate = option B (unitized NAV), DD_A reported; assumed tax rates; **the Mean Reversion arms are a daily-bar proxy, labeled as such** ("Daily copy", chosen over running the live agent). v1 of this plan: commit b14097649bc191a35070889907544623116d43e9; ta-codex review `paper_trial_plan_codex_review_b140976_20261228.md` (P1-P6). v2: commit cddb137ea60b5a2354f8a3bdaad744c88177df74; review `paper_trial_plan_codex_review_cddb137_20261228.md` (P7-P9). All addressed below.

**Research assumptions needing operator disposition before init** (listed in every report): (1) the MR arms are a daily-bar proxy (operator-approved 2026-12-29); (2) dividend cash becomes spendable a fixed 30 sessions after the ex-date, a research cash-availability assumption, not a verified pay-date bound (the source has no pay date).

## Global Constraints

- Paper only. No broker call; no write outside the trial root; at runtime no import of any `backend` module outside `paper_trial` (enforced by a test that imports the package in a clean subprocess and inspects `sys.modules`).
- Trial root must resolve under `backend/data/paper_trial/` (gitignored) or the OS temp dir; every write goes through `paths.safe_path(root, rel)`, which raises if the resolved path leaves the root.
- Money in `decimal.Decimal`; whole shares only.
- Starting cash 100,000 per book; one withdrawal of 10,000 at t0 before any order; units 1,000 at NAV 100 before t0, 900 after.
- Cases: cost 10 bp (base) / 25 bp (stress) per executed side, no other fees; tax base (ST 37%, qualified dividend 20%, non-qualified dividend 37%) / adverse (+5 pp: 42% / 25% / 42%).
- Tax: FIFO lots; every gain is short-term; L and R floored at 0 (no loss benefit); wash sale = same ticker, replacement shares bought 30 days before or after a realized loss on an actual sale, matched FIFO share-for-share (partial match disallows proportionally); disallowed loss moves into the replacement lot's tax basis only; hypothetical liquidation (L_t) and the final liquidation are not wash-tested.
- Valuation per book at each close: C_t = sum(shares x close x cost); L_t = tax on (realized + dividends + hypothetical liquidation at close net of C_t) - tax paid, floored at 0; R_t = tax on realized + dividends, floored at 0; B_t = cash + dividend receivables + sum(shares x close) - C_t - L_t; entry cash = cash - R_t; NAV_t = B_t / units; DD_B = 1 - NAV_t / max NAV since t0 (the gate); DD_A = 1 - B_t / max B including B_0- = 100,000 (reported).
- Stop rule (every book): DD_B > 0.20 at a close -> no new entries; liquidate all at the next open; then cash only.
- Verdict per case: INVALID > RISK_FAIL > ECON_FAIL > INCONCLUSIVE > PASS (design 5); any unresolved validity incident affecting a case's books makes that case INVALID; overall = worst case.
- Tests: every test file starts with `import tests._isolation  # noqa: F401 - must precede any backend import`; no network (feeds faked; one committed real-source fixture); run with the absolute runtime path from the worktree's `backend\` with a read-only `site-packages` junction (`mklink /J`, removed with `rmdir` on that exact path); `docs/agents/test-coverage.md` updated in the same commit as each new test module.

## Frozen trial definitions (labels, sources, exceptions)

- **Arm labels:** `A_mr_proxy` ("MR daily proxy"), `B_mr_proxy_p13` ("MR daily proxy + P13 exit"), `C_spy`. Reports never call A "current MR".
- **Shared proxy entries (A and B):** z-score over a 20-close window (needs 25 closes), BUY when z <= -1.5 and not held; sizing `target = (cash + marked holdings) x 0.15 x min(1, |z|/3)`, capped at 0.95 x entry cash, shares = floor(target / close). Parameters are constants in `params.py` (copied from `config.py:342-344` and the agent source; an oracle test asserts equality with the live agent's method output, no runtime config read).
- **Arm A exits (proxy of the live stack):** MR SELL rules (z >= +1.5; profit-take -0.3 <= z <= 0.5 and unrealized PnL > 1%) at the close -> next open; hard stop at `ref x 0.92`; trailing stop once peak unrealized PnL on closes >= 100 USD at `ref + 0.90 x peak_pnl / shares`. **Documented exceptions vs live** (printed in every report): no Bayes exit, no quarter-Kelly cap, no RiskManager limits, stops checked on daily bars not every minute, whole-share sizing from the close, costs modeled (live has none).
- **Arm B exits:** P13 only, source `research/s1/e1_sim.py` at commit 562c0c3331439f4c9c6617f1c1bd3d4b9dd15cd5 (branch `research/s1-shadow-trial` head 27e3dcad), policy id `P13 = {"hard": 0.08, "trail": 0.12, "target": None, "time": None}`: `stop = max(ref x 0.92, hw x 0.88)`, hw starts at ref and updates from each later close.
- **Strategy reference price `ref`:** the raw execution price of the entry fill (open price, before cost); split-rescaled; never touched by cost, tax basis or wash adjustments. Tax basis = fill price including cost (+ wash adjustments). Profit-take PnL and trailing peak PnL use `ref`.
- **Stop-bar fill rule:** positions entered before the session only: open <= level -> exit at open; elif low <= level -> exit at level; then hw/peak update from the close. Sells at price x (1 - cost), buys at price x (1 + cost).
- **Arm C:** buy order queued at init, filled at t0's open with all entry cash; dividends reinvested at the first open after cash is received.
- **Causal order within a book and session (one contract, used by the engine):** (1) corporate actions; (2) **open stage**, all at the open price: queued liquidations, open-gap stop exits (positions with open <= level), queued signal exits, then queued entries sorted by z ascending, ties by symbol, each against the entry cash left after stage (2)'s sells, shrinking to affordable shares, zero -> `rejected_for_cash`; (3) **intraday stage:** stop touches (low <= level < open) exit at the level; their proceeds cannot fund that session's entries; (4) close: hw/peak updates, valuation, stop rule, next-open orders.
- **Universe:** frozen symbol file passed to `init` (proposed S&P 100 constituents on the init date; SPY excluded from A/B); its sha256 in the start record.
- **Calendar:** own holiday function in `paper_trial/calendar.py`, oracle-tested against `loops.market_calendar._nyse_holidays` for 2026-2030. t0 = first session after init; T = last session strictly before `t0 + 1 year` (Feb 29 -> Feb 28).
- **Final session:** no entries are queued at T-1's close (exits still are). Session T runs stages (1)-(3) with no entries, then a **close stage**: every remaining position is sold at T's official close x (1 - cost) (MOC, decided before T), the tax due (including tax accrued on outstanding dividend receivables) is paid, and nothing is queued after T. No fill ever happens after T.
- **Final wealth and reconciliation:** FINAL = cash after the close stage and tax payment + outstanding dividend receivables at face value (their tax already paid) + 10,000. Reconciliation identity checked exactly: cash_after + receivables_T == B_T (B_T valued at T's closes and costs before the close stage). No invented cash payment, no dropped receivable, no extension of the scored window.

## Market data contract (P2)

- **Source fixture first:** Task 4 captures, once and with the operator-visible network call recorded in the PR, a real `yf.Ticker(s).history(start, end, auto_adjust=False, actions=True)` response for NVDA 2024-05-20..2024-06-21 (10:1 split 2024-06-10) and SPY 2024-03-01..2024-04-30 (ex-dividend 2024-03-15), committed under `backend/tests/fixtures/paper_trial/` with retrieval time and yfinance version. The fixture test records the observed convention (whether pre-split OHLC is already rescaled; whether dividends adjust prices) as asserted facts; the parser is written to that observed convention.
- **As-observed snapshots:** each `run` fetches only the sessions not yet stored and writes `data/<session>.json` atomically (symbol -> OHLC, split ratio, dividend, plus request params, retrieval UTC time, yfinance version). A stored snapshot is never refetched or rewritten. Decisions read only snapshots; the z-score history is the stored closes normalized by the splits recorded since then (divide earlier closes by the cumulative ratio), so a vendor's later rescaling of history cannot change past or future decisions. Warm-up: init stores the 60 sessions before t0 as one snapshot set.
- **Split check:** a split is applied only if the snapshot's split ratio and the open/prior-close ratio agree within 25%; otherwise a validity incident.
- **Splits on positions and orders:** shares x ratio; per-share price references `ref` and hw / ratio; total-dollar `peak_pnl` and the 100 USD activation threshold unchanged (10 shares, ref 100, peak 200 -> level 118; after 2:1: 20 shares, ref 50, peak 200 -> level 59); tax lots rescaled share-for-share with basis per share / ratio; pending orders' shares x ratio (floor). A reverse-split fractional residual is sold at the split session's open as cash in lieu (cost applied, a taxable sale), never dropped.
- **Dividends:** entitlement = shares held at the prior close, recorded on the ex-date as a receivable (counted in B_t, not in entry cash); cash arrives 30 sessions later (research assumption (2) above, operator disposition required). Tax accrues on the ex-date amount; qualification is decided from the actual holding (a position sold at T's close before completing 61 days in the window is non-qualified).
- **Missing data, fail-closed:** a pending order whose symbol has no bar at the open is not filled (incident); a held symbol without a close is marked at its last close with a `stale_mark` incident; any incident affecting a book stays on record and makes its case INVALID unless the report later shows it was a data error corrected by a stored snapshot fetched before the decision (never by a later refetch). No delisting/last-price liquidation shortcut.

## Persistence and crash safety (P3)

- One file per processed session: `sessions/<YYYY-MM-DD>.json`, containing for all 12 books that session's events, end-of-session valuation and the orders queued for the next open, plus a sha256 of the previous session file (hash chain). Written to `sessions/.<date>.tmp`, fsynced, then `os.replace` (atomic on NTFS). A session is processed iff its file exists; there is no other state file.
- Order of writes in a run: data snapshot (atomic) -> session file (atomic). A crash before the session replace leaves no partial session; the rerun recomputes the session from stored snapshots and gets byte-identical output.
- Single runner: `run` creates `lock` with `os.open(O_CREAT | O_EXCL)` holding pid and start time; if it exists, `run` exits 3 without touching anything; a stale lock is cleared only by the operator (`python -m paper_trial unlock --root R`, which prints the lock's contents first).
- Each session file records the sha256 of every data snapshot it consumed.
- Integrity check at every start: hash chain intact; snapshot hashes match; a full deterministic replay from snapshots reproduces every session file byte for byte (this catches an edited final file that has no successor); start record verifies (Task 6). Mismatches are written to `incidents/<utc>.json` (a new file, never editing history) and `run` exits 2. Orphan `sessions/.<date>.tmp` files from a crash are removed by exact name at the next start.

## Review Focus

1. Split or dividend on a day a stop also triggers: action applied before stop checks, levels compared in post-split prices.
2. PC off for several sessions: catch-up processes each session in order from snapshots, never skipping, never repeating.
3. Pending entry larger than entry cash after earlier fills that session: shrink or reject, never negative cash.
4. Loss sale followed by a re-buy within 30 days in a later session: the earlier loss is disallowed and L/R rise.
5. Runner code, a library version or the universe changed after init: `run` refuses, writes an incident file, trades nothing.

---

### Task 1: Parameters, paths, atomic session store and lock

**Files:** Create `backend/paper_trial/__init__.py`, `params.py`, `paths.py`, `store.py`; Modify `.gitignore` (add `backend/data/paper_trial/`), `docs/agents/test-coverage.md`; Test `backend/tests/test_paper_trial_store.py`.

**Interfaces:**
- Produces: `params.CASES: dict[str, Case]` keys `base_base, base_adverse, stress_base, stress_adverse`; `Case(cost, st_rate, qual_rate, nonqual_rate: Decimal)`; `params.ARMS = ("A_mr_proxy", "B_mr_proxy_p13", "C_spy")`; constants `START_CASH=100000, WITHDRAWAL=10000, UNITS0=1000, DD_LIMIT=0.20, MR_PERIOD=20, MR_MIN_ROWS=25, MR_BUY_Z=-1.5, MR_SELL_Z=1.5, MR_POS=0.15, HARD=0.08, P13_TRAIL=0.12, TRAIL_GIVEBACK=0.10, TRAIL_MIN_PNL=100, DIV_CASH_LAG=30` (Decimals).
- Produces: `paths.safe_path(root: Path, rel: str) -> Path`; `paths.check_root(root: Path) -> Path` (raises unless under `backend/data/paper_trial/` or `tempfile.gettempdir()`).
- Produces: `store.write_atomic(path: Path, obj: dict) -> None`; `store.read(path) -> dict`; `store.SessionStore(root)` with `processed() -> list[date]`, `load(d) -> dict`, `commit(d, payload: dict) -> None` (adds `prev_sha256`); `store.verify_chain() -> list[str]`; `store.Lock(root)` context manager (exit code 3 path raises `LockHeld`).

- [ ] **Step 1:** Create the modules with signatures only (`raise NotImplementedError`) so tests fail on behavior, not imports.
- [ ] **Step 2: Failing tests:** `test_cases_values` (`CASES["stress_adverse"] == Case(Decimal("0.0025"), Decimal("0.42"), Decimal("0.25"), Decimal("0.42"))`); `test_safe_path_rejects_escape` (`safe_path(root, "../x")` raises); `test_check_root_rejects_repo_paths` (`backend/` itself raises); `test_commit_atomic_on_crash` (patch `os.replace` to raise after the temp write: `processed()` unchanged, no `<date>.json`); `test_chain_detects_edit` (commit two sessions, edit the first file: `verify_chain()` non-empty); `test_orphan_temp_removed` (a leftover `.<date>.tmp` is removed by exact name and not treated as processed); `test_lock_exclusive` (second `Lock` raises `LockHeld`); `test_decimal_roundtrip` (`Decimal("101.23")` exact).
- [ ] **Step 3:** Run `cd backend && C:\Users\gl450\trading_app\runtime\python\python.exe -m unittest tests.test_paper_trial_store -v` -> assertion/NotImplemented FAILs.
- [ ] **Step 4:** Implement; same command -> PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): parameters, root containment, atomic session store, lock` (with the coverage-table row).

### Task 2: Tax model

**Files:** Create `backend/paper_trial/tax.py`; Test `backend/tests/test_paper_trial_tax.py`.

**Interfaces:**
- Produces: `Trade(session: date, symbol, side: "buy"|"sell", shares: int, price_incl_cost: Decimal, kind: "real"|"final")`; `Div(ex: date, symbol, amount: Decimal, shares: int)`; `Lot(symbol, shares, basis_per_share, acquired)`; `TaxResult(realized_net, div_tax, R, L, lots)`; `compute_tax(trades, divs, case, marks_net: dict[str, Decimal], as_of: date, tax_paid: Decimal) -> TaxResult` (recomputed from scratch; `marks_net` = per-share liquidation value after cost). Dividend qualified once the paid-on shares are held 61 days within the 121-day window starting 60 days before the ex-date.

- [ ] **Step 1:** Signature stubs.
- [ ] **Step 2: Failing tests** (base_base; hand-computed expectations in each test's docstring):
  - `test_gain_then_terminal_loss_zeroes_L`: X 100 @100 -> sell @200 (R = 3,700); hold Y 100 bought @200, marks_net Y = 100 -> `L == 0`, `R == 3700`.
  - `test_reserve_release`: +1,000 then -1,000 on another ticker -> `R == 0`.
  - `test_net_loss_no_benefit`: -5,000 -> `R == 0`, `L == 0`.
  - `test_wash_after_sale`: buy 10 X @100 d1, sell @90 d2, buy 10 @95 d20 -> disallowed 100, lot basis 105, `realized_net == 0`.
  - `test_wash_before_sale`: buy 10 @100 d1, buy 10 @95 d10, sell the first 10 @90 d15 -> loss 100 disallowed into the d10 lot (basis 105).
  - `test_wash_partial`: loss on 10 shares, replacement 4 shares -> 40 disallowed, 60 allowed.
  - `test_wash_replacement_already_sold`: replacement lot sold before evaluation -> its adjusted basis flows into that sale's result.
  - `test_wash_31_days_allowed`: re-buy at d2 + 31 days -> loss allowed.
  - `test_final_netting`: one `final` sale at a loss and one realized gain net; no wash test on the final sale.
  - `test_tax_paid_once`: realized +10,000, `tax_paid=3700` -> `L == 0`.
  - `test_dividend_rate_switch`: dividend 50 on 10 SPY held 10 days -> 18.50; held 70 days -> 10.00.
- [ ] **Step 3:** `... -m unittest tests.test_paper_trial_tax -v` -> FAIL.
- [ ] **Step 4:** Implement; PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): FIFO tax model with wash sales and total liability` (+ coverage row).

### Task 3: Book state, valuation and exits

**Files:** Create `backend/paper_trial/book.py`, `backend/paper_trial/exits.py`, `backend/tests/fixtures/paper_trial/e1_sim_p13_oracle.py` (verbatim copy of `simulate_lot` and helpers from e1_sim.py @562c0c33, header naming the source SHA); Test `backend/tests/test_paper_trial_book.py`, `backend/tests/test_paper_trial_exits.py`.

**Interfaces:**
- Consumes: Tasks 1-2.
- Produces: `Position(symbol, shares, ref, hw, peak_pnl, entry_session)`; `Book(arm, case_key)` pure state object with `withdraw()`, `fill(session, symbol, side, shares, raw_price) -> int`, `split(session, symbol, ratio)`, `dividend_ex(session, symbol, per_share)`, `dividend_cash(session)`, `valuation(session, closes) -> Valuation`, `to_dict()/from_dict()`; `Valuation(cash, receivables, holdings, C, L, R, B, entry_cash, units, nav, dd_a, dd_b, stopped)`.
- Produces: `Bar(session, open, high, low, close)`; `stop_fill(level, bar) -> Decimal | None`; `p13_level(pos) -> Decimal`; `arm_a_level(pos) -> Decimal`; `mr_signal_exit(z: float, pnl_pct: float) -> bool`.

- [ ] **Step 1:** Signature stubs.
- [ ] **Step 2: Failing tests:**
  - Book: `test_withdrawal_units` (cash 90,000, units 900, nav 100, dd_a 0.1, dd_b 0); `test_high_water_example` (B 90,000 -> 95,000 -> 90,000: dd_a 0.1, dd_b = 1 - 90/95 within 1e-9); `test_buy_shrinks_and_rejects`; `test_costs_once` (100 @50 base: C = 5.00); `test_split_rescales_ref_not_basis` (2:1: shares x2, ref and hw /2, tax basis per share /2, wash adjustment unchanged in total, tax basis changes never move ref); `test_split_keeps_total_peak_pnl` (10 shares ref 100 peak 200: `arm_a_level == 118`; after 2:1: 20 shares ref 50 peak 200, `arm_a_level == 59`, threshold still active); `test_reverse_split_cash_in_lieu` (15 shares 1:4 -> 3 shares + 3/4 share sold at open with cost); `test_dividend_receivable_then_cash` (in B on ex-date, in entry cash 30 sessions later); `test_stop_flag` (nav -21% from peak -> stopped).
  - Exits: `test_gap_fills_open` (level 92, open 90 -> 90); `test_touch_fills_level` (open 95, low 91 -> 92); `test_no_touch`; `test_p13_matches_e1_oracle` (12 scripted bar paths incl. gap, touch, trail, split: our exit session/price equal the oracle's `simulate_lot` with policy P13); `test_arm_a_trailing_threshold` (peak 99 -> 92; peak 200 on 10 shares -> 118); `test_mr_signal_exit_bounds` (z 1.5 T; z 0.4 pnl 0.02 T; z 0.4 pnl 0.005 F; z -0.31 pnl 0.05 F).
- [ ] **Step 3:** Run both modules -> FAIL.
- [ ] **Step 4:** Implement; PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): book state, valuation, P13 and proxy exits` (+ coverage rows).

### Task 4: Calendar, signals and data feed

**Files:** Create `backend/paper_trial/calendar.py`, `signals.py`, `feed.py`; fixtures `backend/tests/fixtures/paper_trial/yf_nvda_split.json`, `yf_spy_div.json` (captured once, see the contract); Test `backend/tests/test_paper_trial_feed.py`, `backend/tests/test_paper_trial_signals.py`.

**Interfaces:**
- Produces: `calendar.sessions_between(a, b) -> list[date]`, `calendar.trial_end(t0) -> date`; `signals.zscore(closes: list[Decimal]) -> tuple[float, float] | None`, `signals.entry_shares(z, close, total_value, entry_cash) -> int`; `feed.DailyFeed` protocol `fetch(symbols, start, end) -> dict` (raw snapshot form), `feed.YFinanceFeed`, `feed.snapshot_for_session(raw, d) -> dict`, `feed.normalized_closes(snapshots, symbol, upto: date, n: int) -> list[Decimal]`.

- [ ] **Step 1:** Stubs; capture the two fixtures (the only network access in this plan; recorded in the PR with retrieval time).
- [ ] **Step 2: Failing tests:** `test_holidays_match_live_calendar` (2026-2030 equal `loops.market_calendar._nyse_holidays`, test-only import); `test_trial_end` (2027-01-04 -> 2027-12-31); `test_fixture_split_convention` (asserts the observed fact about pre-split OHLC units in the NVDA fixture and that the parser yields one split 10.0 on 2024-06-10); `test_fixture_dividend` (one SPY dividend on 2024-03-15, prices not dividend-adjusted); `test_normalized_closes_ignore_vendor_rescale` (a later snapshot with rescaled history does not change `normalized_closes` for an earlier decision); `test_zscore_matches_agent` (30 closes: equal to `MeanReversionAgent()._calculate_zscore` z and z_trend, test-only import); `test_zscore_short` (24 -> None); `test_entry_shares` (z -3, close 100, totals 100,000 -> 150; z -1.5 -> 75; entry cash 1,000 -> 9).
- [ ] **Step 3:** Run both -> FAIL.
- [ ] **Step 4:** Implement; PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): calendar, z-score, yfinance snapshots with a real-source fixture` (+ coverage rows).

### Task 5: Session engine

**Files:** Create `backend/paper_trial/engine.py`; Test `backend/tests/test_paper_trial_engine.py`.

**Interfaces:**
- Consumes: Tasks 1-4.
- Produces: `process_session(state: dict, d: date, snaps: dict) -> dict` (pure: previous session payload + that session's snapshot -> new payload for all 12 books); `run_until(root: Path, feed: DailyFeed, today: date) -> list[date]` (fetch missing snapshots, then `process_session` + `commit` per session in order, stopping after T). Per book, per session, exactly the causal order in "Frozen trial definitions": (1) corporate actions (splits, cash in lieu, dividend ex/cash); (2) open stage (liquidations, open-gap stops, signal exits, then entries funded by remaining entry cash); (3) intraday stop touches; (4) close: hw/peak, valuation, stop rule, next-open orders (stopped -> liquidate all; A -> signal exits + entries; B -> entries; C -> reinvest received cash; at T-1 no entries); on T only, the close stage (MOC sale of everything, tax payment, nothing queued).

- [ ] **Step 1:** Stubs.
- [ ] **Step 2: Failing tests** (hand-computed 3-symbol scripted fixtures; expected cash, shares, L, NAV written in the test):
  - `test_scripted_week_exact_values`: 6 sessions, one entry, one A signal exit, one B P13 stop; asserts exact cash, shares, R, L, B and NAV per book after each session.
  - `test_fill_next_open_not_signal_close`; `test_split_before_stop_check`; `test_priority_and_shrink` (two entries, cash for one and a half: lower z fills fully, the other shrinks).
  - `test_gap_stop_funds_entry_touch_does_not`: insufficient starting cash, one queued entry, one position gapping through its stop at the open and one touching its stop intraday: the gap proceeds fund the entry at the open; the intraday proceeds arrive after it and do not.
  - `test_terminal_session`: no entries queued at T-1; T sells everything at the close with cost, pays tax, queues nothing; `run_until` past T processes nothing further.
  - `test_near_terminal_dividend`: SPY ex-date at T-2 (receivable at T) and a stopped book holding an earlier receivable: tax on both paid at T, `cash_after + receivables_T == B_T` exactly, FINAL includes the receivables; a dividend on shares sold at T before 61 days is taxed at the non-qualified rate.
  - `test_crash_recovery_equals_uninterrupted`: inject an exception (a) after the snapshot write, (b) inside `write_atomic` before replace, (c) after commit before lock release; rerun; final session files are byte-identical to an uninterrupted run.
  - `test_catch_up_order_and_idempotent`; `test_cases_diverge_on_cash`; `test_stopped_book_liquidates_then_idles`; `test_b_ignores_mr_signal_exit`; `test_spy_bought_at_t0_open`; `test_missing_bar_order_unfilled_incident`.
- [ ] **Step 3:** Run -> FAIL.
- [ ] **Step 4:** Implement; PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): session engine, fixed order, crash-safe catch-up` (+ coverage row).

### Task 6: Start record, verdict and CLI

**Files:** Create `backend/paper_trial/start_record.py`, `verdict.py`, `__main__.py`; Test `backend/tests/test_paper_trial_cli.py`.

**Interfaces:**
- Produces: `write_start_record(root, universe_file, t0) -> dict` with: git HEAD SHA (clean `backend/paper_trial/`), sha256 of every `paper_trial/*.py`, universe file, params dict, design sha256 3df36d8c..., P13 source SHA 562c0c33..., Python version, versions of pandas/numpy/yfinance/curl_cffi/requests via `importlib.metadata`, t0, T, labels and the exceptions list; `verify_start_record(root) -> list[str]`; `verdict(root) -> dict` (per case: final_A/B/C, dd_b_max, dd_a_max, stopped, episodes incl. open, symbols, marked_sessions, incidents, reconciled, verdict; overall). CLI `init --root --universe`, `run --root`, `status --root`, `report --root`, `unlock --root`. Exit codes: 0 ok, 2 integrity refusal, 3 lock held.

- [ ] **Step 1:** Stubs.
- [ ] **Step 2: Failing tests:** `test_init_queues_spy_and_withdraws`; `test_run_refuses_on_source_change` (exit 2, new incident file, session files untouched); `test_run_refuses_on_library_version_change`; `test_replay_detects_terminal_file_edit` (edit the last session file, which has no successor: exit 2); `test_snapshot_tamper_detected` (edit a consumed data snapshot: exit 2); `test_concurrent_run_exit_3` (lock held by another process: exit 3, nothing written); `test_import_closure_clean` (subprocess imports `paper_trial`; no `config`, `database`, `main`, `agents.*`, `loops.*` in `sys.modules`); `test_verdict_exact_labels` (six scripted mini-trials: PASS, RISK_FAIL, ECON_FAIL via A, ECON_FAIL via C, INCONCLUSIVE at 99 episodes, INVALID via a stale-mark incident; overall = worst); `test_final_reconciles_exactly` (cash after the close stage and tax payment + outstanding receivables == B_T).
- [ ] **Step 3:** Run -> FAIL.
- [ ] **Step 4:** Implement; PASS.
- [ ] **Step 5:** Commit `feat(paper-trial): start record, verdict and CLI` (+ coverage row).

### Task 7: Properties, end-to-end year, mutation, docs

**Files:** Test `backend/tests/test_paper_trial_properties.py`, `backend/tests/test_paper_trial_e2e.py`; Create `docs/paper_trial_runbook.md`; Modify `AGENTS.md` (one paragraph: package, isolation, commands), `docs/agents/test-coverage.md`.

- [ ] **Step 1: Hypothesis properties** (`settings(max_examples=200, derandomize=True, deadline=None)`; test skips with a printed reason if Hypothesis is not importable, run with `PYTHONPATH` including the test-tools venv): replaying a book from its session files reproduces cash exactly; `L >= 0` and `R >= 0`; total loss is conserved under wash sales (allowed + deferred-in-basis == raw loss); a split k with marks /k leaves B unchanged; units constant after t0; cash after the close stage + receivables_T == B_T.
- [ ] **Step 2: E2E** `test_full_year_scripted`: 30 symbols, 260 sessions of scripted (not random) OHLC with one split, one reverse split and SPY dividends, built so the expected per-case verdict, episode count and final values are computed independently in the test from closed-form scenario math; assert exact values, each session processed once, no file outside the temp root changed.
- [ ] **Step 3:** Full suite `cd backend && C:\Users\gl450\trading_app\runtime\python\python.exe run_tests.py` -> all pass; `tests.test_security` OK.
- [ ] **Step 4: Cosmic Ray** on `tax.py`, `book.py`, `exits.py`, `engine.py`, `verdict.py` (session-shift, cost doubling, reserve removal, threshold changes, split double-application and skipped-recovery operators included via its standard operator set plus the targeted cases above); record killed/survived/timeouts/exclusions in the PR; kill or disposition every survivor.
- [ ] **Step 5:** Runbook (init, daily run, catch-up, unlock, report, what the operator schedules); AGENTS.md paragraph; commit `test(paper-trial): properties, scripted year; docs`; push; PR; ta-codex exact-head review.

## Out of scope (separate authorization)
- t0 and `init` on the real universe (operator start date); scheduling the daily run (operator); backing up `backend/data/paper_trial/` offsite.
