"""TA-LOG-DIR-20261128: tests must not write to the live backend/logs directory.

logging_setup (error.log, errors_only.log, live.log, crash.log) and the scanner's
scanner_recs.jsonl resolve their directory from TRADING_APP_LOG_DIR, falling back to
backend/logs. tests/__init__.py points the override at a temp dir for the whole test session (it runs before
any test module under run_tests.py, `python -m unittest tests.<module>` and pytest).
"""
import tests._isolation  # noqa: F401 - must precede any backend import
import json
import os
import subprocess
import sys
import tempfile
import unittest

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_LIVE_LOG_DIR = os.path.join(_BACKEND_DIR, "logs")
_ENV = "TRADING_APP_LOG_DIR"


def _run(code: str, log_dir) -> dict:
    """Run `code` in a fresh interpreter from backend/ with the override set (or removed)."""
    env = {k: v for k, v in os.environ.items() if k != _ENV}
    # run_tests.py adds backend/ and site-packages to sys.path, not PYTHONPATH: hand the child the same path.
    env["PYTHONPATH"] = os.pathsep.join(os.path.abspath(p) for p in sys.path if p)
    if log_dir is not None:
        env[_ENV] = log_dir
    out = subprocess.run([sys.executable, "-c", code], cwd=_BACKEND_DIR, env=env,
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise AssertionError(f"child failed ({out.returncode}):\n{out.stderr}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def _snapshot(path: str):
    """Names, sizes and mtimes of every file under path (None if it does not exist)."""
    if not os.path.isdir(path):
        return None
    snap = {}
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            st = os.stat(full)
            snap[os.path.relpath(full, path)] = (st.st_size, st.st_mtime_ns)
    return snap


_PATHS = ("import json, logging_setup as ls; print(json.dumps({'dir': ls._LOG_DIR, 'paths': "
          "[ls._ERROR_LOG_PATH, ls._ERRORS_ONLY_LOG_PATH, ls._LIVE_LOG_PATH, ls._CRASH_LOG_PATH]}))")


class TestLogDirResolution(unittest.TestCase):

    def test_override_moves_every_log_path(self):
        with tempfile.TemporaryDirectory() as td:
            got = _run(_PATHS, td)
        self.assertEqual(os.path.normcase(got["dir"]), os.path.normcase(os.path.abspath(td)))
        for p in got["paths"]:
            self.assertEqual(os.path.normcase(os.path.dirname(p)), os.path.normcase(os.path.abspath(td)), p)

    def test_default_is_backend_logs(self):
        got = _run(_PATHS, None)
        self.assertEqual(os.path.normcase(got["dir"]), os.path.normcase(_LIVE_LOG_DIR))
        for p in got["paths"]:
            self.assertEqual(os.path.normcase(os.path.dirname(p)), os.path.normcase(_LIVE_LOG_DIR), p)

    def test_empty_override_falls_back_to_default(self):
        got = _run(_PATHS, "")
        self.assertEqual(os.path.normcase(got["dir"]), os.path.normcase(_LIVE_LOG_DIR))

    def test_relative_override_is_made_absolute(self):
        got = _run(_PATHS, "rel_logs_dir")
        self.assertTrue(os.path.isabs(got["dir"]), got["dir"])
        self.assertEqual(os.path.normcase(got["dir"]),
                         os.path.normcase(os.path.join(_BACKEND_DIR, "rel_logs_dir")))


class TestTestSessionUsesTempLogDir(unittest.TestCase):
    """tests/__init__.py must point the whole test session away from backend/logs."""

    def test_session_override_is_set(self):
        self.assertTrue(os.environ.get(_ENV), f"tests/__init__.py must set {_ENV}")
        self.assertNotEqual(os.path.normcase(os.path.abspath(os.environ[_ENV])),
                            os.path.normcase(_LIVE_LOG_DIR))

    def test_logging_setup_and_main_use_session_dir(self):
        import logging_setup
        import main
        self.assertIn(_ENV, os.environ, "tests/__init__.py must set the override")
        want = os.path.normcase(os.path.abspath(os.environ[_ENV]))
        self.assertEqual(os.path.normcase(logging_setup._LOG_DIR), want)
        self.assertEqual(os.path.normcase(main._LOG_DIR), want)
        self.assertEqual(os.path.normcase(os.path.dirname(main._CRASH_LOG_PATH)), want)

    def test_scanner_recs_log_uses_session_dir(self):
        from agents import scanner_agent
        self.assertIn(_ENV, os.environ, "tests/__init__.py must set the override")
        self.assertEqual(os.path.normcase(os.path.dirname(os.path.abspath(scanner_agent._SCANNER_RECS_LOG))),
                         os.path.normcase(os.path.abspath(os.environ[_ENV])))


def _run_in(code: str, cwd: str, log_dir: str) -> dict:
    """Like _run, but from an arbitrary cwd: backend/ is put on PYTHONPATH explicitly."""
    env = {k: v for k, v in os.environ.items() if k != _ENV}
    env[_ENV] = log_dir
    env["PYTHONPATH"] = os.pathsep.join([_BACKEND_DIR] + [os.path.abspath(p) for p in sys.path if p])
    out = subprocess.run([sys.executable, "-c", code], cwd=cwd, env=env,
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise AssertionError(f"child failed ({out.returncode}):\n{out.stderr}")
    return json.loads(out.stdout.strip().splitlines()[-1])


_TWO_IMPORTS = (
    "import json, os, sys\n"
    "import logging_setup as ls\n"
    "{between}\n"
    "from agents import scanner_agent as sa\n"
    "print(json.dumps({{'dir': ls._LOG_DIR, 'shared': ls.log_dir(), "
    "'paths': [ls._ERROR_LOG_PATH, ls._ERRORS_ONLY_LOG_PATH, ls._LIVE_LOG_PATH, ls._CRASH_LOG_PATH, "
    "os.path.abspath(sa._SCANNER_RECS_LOG)]}}))\n"
)


class TestOneSharedLogDirSnapshot(unittest.TestCase):
    """PR #129 review R1: all five log paths come from ONE import-time resolution (logging_setup's), so a
    cwd or environment change between the logging_setup import and the scanner import cannot split them.
    Changing TRADING_APP_LOG_DIR later needs a fresh process. Imports only: nothing writes a log file."""

    def _assert_all_in(self, got: dict, want: str) -> None:
        want = os.path.normcase(os.path.abspath(want))
        self.assertEqual(os.path.normcase(got["dir"]), want)
        self.assertEqual(os.path.normcase(got["shared"]), want)
        for p in got["paths"]:
            self.assertEqual(os.path.normcase(os.path.dirname(p)), want, p)

    def test_cwd_change_between_imports_keeps_one_directory(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            got = _run_in(_TWO_IMPORTS.format(between=f"os.chdir({b!r})"), a, "rel_logs")
            self._assert_all_in(got, os.path.join(a, "rel_logs"))
            self.assertFalse(os.path.exists(os.path.join(a, "rel_logs")))
            self.assertFalse(os.path.exists(os.path.join(b, "rel_logs")))

    def test_env_change_between_imports_keeps_one_directory(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second, \
                tempfile.TemporaryDirectory() as cwd:
            got = _run_in(_TWO_IMPORTS.format(between=f"os.environ[{_ENV!r}] = {second!r}"), cwd, first)
            self._assert_all_in(got, first)
            self.assertEqual(os.listdir(first), [])
            self.assertEqual(os.listdir(second), [])


class TestBackendLogsUntouched(unittest.TestCase):

    def test_install_and_write_leave_backend_logs_untouched(self):
        code = (
            "import json, logging, logging_setup as ls\n"
            "ls.install_logging()\n"
            "log = logging.getLogger('ta_log_dir_test')\n"
            "log.setLevel(logging.INFO)\n"
            "log.info('info line'); log.warning('warn line'); log.error('error line')\n"
            "ls._write_crash('crash line')\n"
            "from agents import scanner_agent as sa\n"
            "sa._append_scanner_recs_log('Claude', 'm', [{'symbol': 'AAPL'}], [])\n"
            "logging.shutdown()\n"
            "print(json.dumps({'ok': True}))\n"
        )
        before = _snapshot(_LIVE_LOG_DIR)
        with tempfile.TemporaryDirectory() as td:
            _run(code, td)
            written = sorted(os.listdir(td))
        self.assertEqual(_snapshot(_LIVE_LOG_DIR), before, "backend/logs changed")
        for name in ("crash.log", "error.log", "errors_only.log", "live.log", "scanner_recs.jsonl"):
            self.assertIn(name, written)


if __name__ == "__main__":
    unittest.main()
