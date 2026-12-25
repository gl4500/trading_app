# tests package
#
# TA-LOG-DIR-20261128: point every log file the backend writes at a per-run temp dir, before any test module
# imports logging_setup / main / agents.scanner_agent, so test runs never append to the live backend/logs.
# Runs first under run_tests.py, `python -m unittest tests.<module>` and pytest. The dir is left for the OS
# temp cleanup: rotating handlers keep the files open until the interpreter exits.
import os as _os
import tempfile as _tempfile

_os.environ["TRADING_APP_LOG_DIR"] = _tempfile.mkdtemp(prefix="ta_test_logs_")

# The throwaway-database bootstrap lives in tests/_isolation.py so that every
# test module can import it directly (X-14): top-level discovery never imports
# this package, so each test_*.py repeats `import tests._isolation` first.
import tests._isolation  # noqa: F401
