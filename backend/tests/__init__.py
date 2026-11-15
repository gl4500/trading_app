# tests package
#
# TA-LOG-DIR-20261128: point every log file the backend writes at a per-run temp dir, before any test module
# imports logging_setup / main / agents.scanner_agent, so test runs never append to the live backend/logs.
# Runs first under run_tests.py, `python -m unittest tests.<module>` and pytest. The dir is left for the OS
# temp cleanup: rotating handlers keep the files open until the interpreter exits.
import os as _os
import tempfile as _tempfile

_os.environ["TRADING_APP_LOG_DIR"] = _tempfile.mkdtemp(prefix="ta_test_logs_")

# Point every test run at a throwaway database before anything imports config.
# Several agent tests reach database.save_token_log / update_price_snapshot
# through real code paths; without this they wrote into the live
# backend/trading.db. Always overridden (never setdefault), so a DATABASE_URL in
# the shell or .env cannot aim the suite at real data.
import atexit
import os
import shutil
import tempfile

_TEST_DB_DIR = tempfile.mkdtemp(prefix="trading_app_tests_")
os.environ["DATABASE_URL"] = os.path.join(_TEST_DB_DIR, "trading.db")
atexit.register(shutil.rmtree, _TEST_DB_DIR, True)
