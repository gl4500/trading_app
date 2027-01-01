"""start_backend.ps1 stops a previous backend before starting a new one. It must stop only this app's own
backend (this repo's runtime python running main.py), never another project's `python main.py` such as a
different app's backend on another port. The selection lives in scripts/backend_process_filter.ps1 so it can
be exercised here against synthetic process records, without touching real processes."""
import tests._isolation  # noqa: F401  (must be first, see test_db_isolation)
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FILTER = REPO / "scripts" / "backend_process_filter.ps1"
START = REPO / "start_backend.ps1"
OWN_PY = r"C:\app\runtime\python\python.exe"
SHELL = shutil.which("pwsh") or shutil.which("powershell")


def select_ids(processes: list[dict], python_path: str = OWN_PY) -> list[int]:
    """Run Select-OwnBackendProcess on synthetic records and return the selected ProcessIds."""
    script = (
        f". '{FILTER}'; "
        # Parentheses force enumeration: Windows PowerShell 5.1's ConvertFrom-Json emits a JSON array as
        # ONE object, which would make multi-record cases pass vacuously.
        "$procs = @((ConvertFrom-Json $env:TA_FAKE_PROCS)); "
        "if ($procs.Count -ne [int]$env:TA_FAKE_COUNT) { throw \"harness saw $($procs.Count) records\" }; "
        "Select-OwnBackendProcess -Processes $procs -PythonPath $env:TA_OWN_PY | "
        "ForEach-Object { $_.ProcessId }"
    )
    env = dict(os.environ, TA_FAKE_PROCS=json.dumps(processes), TA_FAKE_COUNT=str(len(processes)),
               TA_OWN_PY=python_path)
    out = subprocess.run([SHELL, "-NoProfile", "-NonInteractive", "-Command", script],
                         capture_output=True, text=True, env=env, timeout=60)
    if out.returncode != 0:
        raise AssertionError(f"PowerShell failed: {out.stderr}")
    return [int(x) for x in out.stdout.split()]


def proc(pid: int, exe, cmd) -> dict:
    return {"ProcessId": pid, "ExecutablePath": exe, "CommandLine": cmd}


@unittest.skipUnless(SHELL, "no PowerShell available")
class SelectOwnBackendProcess(unittest.TestCase):
    def test_selects_own_runtime_running_main_py(self):
        self.assertEqual(select_ids([proc(1, OWN_PY, f'"{OWN_PY}" main.py')]), [1])

    def test_path_comparison_ignores_case(self):
        self.assertEqual(select_ids([proc(2, OWN_PY.upper(), f"{OWN_PY.lower()} main.py")]), [2])

    def test_ignores_other_projects_main_py(self):
        other = r"C:\other_app\.venv\Scripts\python.exe"
        self.assertEqual(select_ids([proc(3, other, f'"{other}" main.py')]), [])

    def test_ignores_own_runtime_running_other_scripts(self):
        procs = [proc(4, OWN_PY, f'"{OWN_PY}" run_tests.py'),
                 proc(5, OWN_PY, f'"{OWN_PY}" tools\\not_main.py'),
                 proc(6, OWN_PY, f'"{OWN_PY}" C:\\x\\mailbox.py --role claude inbox'),
                 proc(7, OWN_PY, f'"{OWN_PY}" -m paper_trial run --root main.py')]
        self.assertEqual(select_ids(procs), [])

    def test_ignores_records_without_executable_path(self):
        # Win32_Process leaves ExecutablePath empty for processes the caller cannot inspect.
        self.assertEqual(select_ids([proc(8, None, "python main.py"), proc(9, None, None)]), [])

    def test_mixed_list_selects_only_own_backend(self):
        other = r"C:\other_app\.venv\Scripts\python.exe"
        procs = [proc(10, other, "python main.py"), proc(11, OWN_PY, f'"{OWN_PY}" main.py'),
                 proc(12, OWN_PY, f'"{OWN_PY}" run_tests.py')]
        self.assertEqual(select_ids(procs), [11])


class StartBackendUsesFilter(unittest.TestCase):
    def test_start_backend_dot_sources_filter_and_drops_broad_match(self):
        text = START.read_text(encoding="utf-8-sig")
        self.assertIn("backend_process_filter.ps1", text)
        self.assertIn("Select-OwnBackendProcess", text)
        self.assertNotIn('-like "*main.py*"', text)


if __name__ == "__main__":
    unittest.main()
