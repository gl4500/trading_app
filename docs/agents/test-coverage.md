# trading_app — current test coverage

Mandatory reference for `AGENTS.md` (moved verbatim from `CLAUDE.md`, 2026-11-15). Update this
table in the same change that adds or retires a test module.

## Current Test Coverage

| Module | Test File | Status |
|---|---|---|
| `trading/portfolio.py` | `test_portfolio.py` | ✅ covered |
| `trading/risk_manager.py` | `test_risk_manager.py` | ✅ covered |
| `data/technicals.py` | `test_technicals.py` | ✅ covered |
| `data/policy_monitor.py` | `test_policy_monitor.py` | ✅ covered |
| `data/signal_aggregator.py` | `test_signal_aggregator.py` | ✅ covered |
| `data/finbert_scorer.py`, Transformers authorization/pipeline boundary (TB-R1..TB-R3) | `test_finbert_scorer.py`, `test_transformers_upgrade.py` | ✅ covered |
| `data/sentinel_sources.py` | `test_sentinel_sources.py` | ✅ covered |
| `data/learning_manager.py` | `test_learning_manager.py` | ✅ covered |
| `data/market_data.py` (cache) | `test_market_data_cache.py` | ✅ covered |
| `agents/ensemble_agent.py` | `test_ensemble_voting.py` | ✅ covered |
| `agents/momentum_agent.py` | `test_momentum_agent.py` | ✅ covered |
| `agents/agent_utils.py` | `test_agent_utils.py` | ✅ covered |
| `agents/base_agent.py` | `test_signals_and_drift.py` | ✅ covered |
| `database.py` | `test_database.py` | ✅ covered |
| `middleware.py` (auth exemption vs routed path, H01 / CVE-2026-48710) | `test_middleware.py` | ✅ covered |
| `offsite_backup/db_snapshot.py` | `test_offsite_backup_db_snapshot.py` (SA-1) | ✅ covered |
| `offsite_backup/store.py` | `test_offsite_backup_store.py` (SA-7, SA-8) | ✅ covered |
| `offsite_backup/capture.py` | `test_offsite_backup_capture.py` (SA-2..SA-5) | ✅ covered |
| `offsite_backup/manifest.py` | `test_offsite_backup_manifest.py` (SA-8, SA-10) | ✅ covered |
| `offsite_backup/publish.py` | `test_offsite_backup_publish.py` (SA-6..SA-8) | ✅ covered |
| `offsite_backup/_bootstrap.py` | `test_offsite_backup_bootstrap.py` (repo site-packages on `sys.path` for the scheduled task) | ✅ covered |
| `offsite_backup/labels.py` | `test_offsite_backup_labels.py` (SA-11) | ✅ covered |
| `offsite_backup/restore.py`, `backup.py` | `test_offsite_backup_restore.py` (SA-9..SA-11) | ✅ covered |
| `offsite_backup/lock.py` | `test_offsite_backup_lock.py` (SA-12; same-session only, cross-session = operator check) | ✅ covered |
| `offsite_backup/status.py`, `__main__.py` | `test_offsite_backup_cli.py` (SA-12) | ✅ covered |
| `offsite_backup` (connected workflow) | `test_offsite_backup_e2e.py` | ✅ covered |
| `offsite_backup` (run deadline, X-33) | `test_offsite_backup_deadline.py` | ✅ covered |
| `offsite_backup` (Hypothesis properties) | `test_offsite_backup_properties.py` (isolated tool venv only; skipped in runtime) | ✅ covered |
| `agents/mean_reversion_agent.py` | `test_mean_reversion_agent.py` | ✅ covered |
| `agents/tech_agent.py` | `test_tech_agent.py` | ✅ covered |
| `agents/claude_agent.py` | `test_claude_agent.py` | ✅ covered |
| `agents/gemini_agent.py` | `test_gemini_agent.py` | ✅ covered |
| `agents/sentiment_agent.py` | `test_sentiment_agent.py` | ✅ covered |
| `agents/scanner_agent.py` | `test_scanner_agent.py` | ✅ covered |
| `agents/scanner_portfolio_agent.py` | `test_scanner_portfolio_agent.py` | ✅ covered |
| `agents/xgb_reasoning_agent.py` | `test_xgb_reasoning_agent.py` | ✅ covered |
| `data/agent_performance_tracker.py` | `test_agent_performance_tracker.py` | ✅ covered |
| `agents/summary_agent.py` | `test_summary_agent.py` | ✅ covered |
| `agents/historical_trends_agent.py` | `test_historical_trends_agent.py` | ✅ covered |
| `data/stooq_client.py` | `test_stooq_client.py` | ✅ covered |
| `main.py` endpoints | `test_main_endpoints.py` | ✅ covered |
| security surface (headers, CORS, SQL, secrets) | `test_security.py` | ✅ covered |
| `scripts/hooks/pre-commit` step 2 (secret patterns) | `test_pre_commit_hook.py` | ✅ covered (skips without git + bash) |
| `backend/requirements.txt` dependency update 2027-01-01 (httpx ==0.29.0; curl-cffi >=0.18.0, since yfinance 1.9 needs >=0.17; yfinance >=1.9.0; matching wheels in `backend/packages/`, incl. certifi 2026.11.20 + cffi 2.1.1; time-limited `.snyk` acceptance of HTTPX-23352778 + CURLCFFI-23775794, expiry 2027-04-01, documented in docs/SECURITY.md) | `test_requirements_pins.py` | ✅ covered |
| `logging_setup.py` log dir (`TRADING_APP_LOG_DIR`) + `tests/__init__.py` test-session override | `test_log_dir_override.py` | ✅ covered |
| `data/regime_detector.py` | `test_regime_detector.py` | ✅ covered |
| `trading/portfolio.py` (Kelly sizing) | `test_portfolio.py::TestKellyFraction` | ✅ covered |
| `trading/portfolio.py` (Bayesian confidence) | `test_portfolio.py::TestBayesianConfidence` | ✅ covered |
| `data/cnn_model.py` (WFE) | `test_cnn_model.py::TestWalkForwardEfficiency` | ✅ covered |
| `data/cnn_model.py` (walk-forward CV) | `test_cnn_model.py::TestFitProducesWalkforwardMetrics`, `TestBuildTrainingWindowsReturnsTimestamps`, `TestTrainingHistoryRecordSchema` | ✅ covered |
| `data/xgboost_model.py` | `test_xgboost_model.py` | ✅ covered |
| `data/w3_model.py` | `test_w3_model.py` | ✅ covered |
| `data/signal_model.py` | `test_signal_model_selector.py` | ✅ covered |
| `data/cnn_evaluation.py` | `test_cnn_evaluation.py` | ✅ covered |
| CNN random-feature sanity (one-off) | `test_cnn_random_feature.py` | ⚠️ expected-failure diagnostic |
| `data/macro_history.py` + `data/history_backfill.py` (macro) | `test_macro_history.py` | ✅ covered |
| `data/tax_estimator.py` | `test_tax_estimator.py` | ✅ covered |
| `trading/alpaca_client.py` (get_filled_orders) | `test_tax_estimator.py` | ✅ covered |
| `data/news_service.py` (retry, circuit breaker, timeout) | `test_news_service.py` | ✅ covered |
| `paper_trial/params.py`, `paper_trial/paths.py`, `paper_trial/store.py` (atomic session store, hash chain, lock) | `test_paper_trial_store.py` | ✅ covered |
| `paper_trial/tax.py` (FIFO lots, wash sales, dividend rate, L and R) | `test_paper_trial_tax.py` | ✅ covered |
| `paper_trial/book.py` (fills, splits incl. cash in lieu, dividends, pure mark() vs once-per-session close() valuation C/L/R/B/NAV/DD, stop flag, pay_tax, persistence) | `test_paper_trial_book.py` | ✅ covered |
| `paper_trial/exits.py` (stop fill rule, P13 level and exit reason vs verbatim e1_sim oracle in `tests/fixtures/paper_trial/e1_sim_p13_oracle.py`, Arm A levels, MR signal exit) | `test_paper_trial_exits.py` | ✅ covered |
| `paper_trial/calendar.py` (NYSE holidays vs live `_nyse_holidays` 2026-2030, sessions, trial end) | `test_paper_trial_signals.py` | ✅ covered |
| `paper_trial/signals.py` (20-close z-score and z_trend vs `MeanReversionAgent._calculate_zscore`, entry sizing) | `test_paper_trial_signals.py` | ✅ covered |
| `paper_trial/feed.py` (yfinance parser to the observed convention, as-observed snapshots, split-normalized closes; real-source fixtures `yf_nvda_split.json`, `yf_spy_div.json`) | `test_paper_trial_feed.py` | ✅ covered |
| `paper_trial/engine.py` (session causal order for 12 books: corporate actions, open stage priority/shrink, gap vs intraday stops, close/stop rule/next-open orders, T-1 and T close stage with reconciliation, missing-data incidents, overlap units check, crash-safe idempotent catch-up) | `test_paper_trial_engine.py` | ✅ covered |
| `paper_trial/start_record.py` (start record: code/universe/init/warm-up snapshot hashes, params, design and P13 SHAs, Python and library versions, labels, exceptions, research assumptions; verified at every run) | `test_paper_trial_cli.py` | ✅ covered |
| `paper_trial/verdict.py` (integrity check: start record, session prefix, hash chain, snapshot hashes, byte-for-byte replay; verdict per case INVALID > RISK_FAIL > ECON_FAIL > INCONCLUSIVE > PASS, episodes/symbols/marked sessions, RUNNING before T) | `test_paper_trial_cli.py` | ✅ covered |
| `paper_trial/__main__.py` (CLI init/run/status/report/unlock; exit codes 0/1/2/3/4; last completed session; incident files) | `test_paper_trial_cli.py` | ✅ covered |
| `paper_trial/engine.py` final-review fixes (R33: a fetch retrieved on the date of a later, unstored session is not stored, DataUnavailable "rerun after 18:00 ET"; non-session-day retrieval stored; R34: a symbol with zero rows that had a bar in the stored overlap session is retryable, nothing stored) | `test_paper_trial_engine.py` (`FinalFixEngineTests`) | ✅ covered |
| `paper_trial/__main__.py`, `start_record.py` final-review fixes (reviewer's next-morning catch-up: exit 4, no snapshot/session/session incident, evening and Saturday reruns clean; zero-row symbol exit 4; R35 code hash over LF-normalised bytes; status survives the lock vanishing before it is read) | `test_paper_trial_cli.py` (`FinalFixCliTests`) | ✅ covered |
| `paper_trial/tax.py`, `book.py`, `engine.py` properties (Hypothesis, test-tools venv only; skipped with a printed reason without it: cash replays from session files, L/R >= 0, wash-sale loss conservation, split invariance of B, units 900, final reconciliation) | `test_paper_trial_properties.py` | ✅ covered |
| `paper_trial/tax.py` Codex PR137 R1 / ruling R37 (a net capital loss, realized or hypothetical, never offsets dividend tax: R = max(0, st x realized) + div_tax, L = max(0, max(0, st x (realized + hypo)) + div_tax - paid); qualified and non-qualified, base and adverse; book, engine T-close and e2e ledger fixtures recomputed by hand) | `test_paper_trial_tax.py` (`TestLossDoesNotOffsetDividendTax`), `test_paper_trial_book.py`, `test_paper_trial_engine.py`, `test_paper_trial_e2e.py` | ✅ covered |
| `paper_trial/verdict.py` Codex PR137 R2 / ruling R38 (CLI incident files: `integrity_refusal` and `run_failed` make every case INVALID for good, also after the cause is restored and integrity passes again; `data_unavailable` and `feed_error` listed only; unknown/unreadable kinds fail closed; every kind `__main__` writes is mapped; report names the invalidating files) | `test_paper_trial_cli.py` (`IncidentFileValidityTests`) | ✅ covered |
| `paper_trial` end to end (CLI init/run/run/report over a scripted full year: 30 symbols, split and reverse split, SPY dividends; FINAL, episodes, coverage, drawdown and verdict per case vs an independent ledger; each session committed once; nothing outside the temp root changed) | `test_paper_trial_e2e.py` | ✅ covered |
| `scripts/*.ps1` encoding (any tracked .ps1 with non-ASCII bytes starts with a UTF-8 BOM, so Windows PowerShell 5.1 does not misread UTF-8 punctuation; setup_fresh.ps1 failed to parse without it) | `test_ps1_encoding.py` | ✅ covered |
| `start_backend.ps1` + `scripts/backend_process_filter.ps1` (stop a previous backend only when the executable is this repo's runtime python running this checkout's absolute `backend\main.py` with no other arguments; relative `main.py` under the shared runtime is ambiguous and never stopped (X-45); another project's backend is never stopped; run in PowerShell against synthetic process records) | `test_start_backend_kill_filter.py` | ✅ covered |
| `backend/startup_guard.py` + `backend/main.py` `__main__` (bind config.HOST:config.PORT exclusively in the configured family BEFORE uvicorn's lifespan, refusing with a message and stopping nothing if the port is taken on any address of that family; uvicorn then runs on the pre-bound socket; replaces the old hard-coded `:8000` netstat/taskkill block) | `test_startup_guard.py` | ✅ covered |
