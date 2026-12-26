"""The backup CLI finds the app's packages however it is launched (scheduled task: no PYTHONPATH)."""
import tests._isolation  # noqa: F401 - must precede any backend import
import os
import subprocess
import sys
import tempfile
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_SITE_PACKAGES = os.path.join(os.path.dirname(BACKEND), "site-packages")


class EnsureSitePackagesTests(unittest.TestCase):
    def test_adds_existing_site_packages_first(self) -> None:
        from offsite_backup._bootstrap import ensure_site_packages
        with tempfile.TemporaryDirectory() as root:
            sp = os.path.join(root, "site-packages")
            os.mkdir(sp)
            path = ["a", "b"]
            self.assertTrue(ensure_site_packages(root, path))
            self.assertEqual(path, [sp, "a", "b"])
            self.assertFalse(ensure_site_packages(root, path))  # never duplicated
            self.assertEqual(path, [sp, "a", "b"])

    def test_missing_site_packages_left_alone(self) -> None:
        from offsite_backup._bootstrap import ensure_site_packages
        with tempfile.TemporaryDirectory() as root:
            path = ["a"]
            self.assertFalse(ensure_site_packages(root, path))
            self.assertEqual(path, ["a"])

    def test_repo_root_is_two_levels_above_the_package(self) -> None:
        from offsite_backup import _bootstrap
        self.assertEqual(os.path.normcase(_bootstrap.REPO_ROOT), os.path.normcase(os.path.dirname(BACKEND)))


@unittest.skipUnless(os.path.isdir(REPO_SITE_PACKAGES), "needs the repo-root site-packages folder")
class CliEntryPointPathTests(unittest.TestCase):
    def test_cli_import_puts_site_packages_on_path_without_pythonpath(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        code = ("import os, sys, offsite_backup.__main__; "
                "print(os.path.normcase(os.path.realpath(sys.argv[1])) in "
                "[os.path.normcase(os.path.realpath(p)) for p in sys.path])")
        r = subprocess.run([sys.executable, "-c", code, REPO_SITE_PACKAGES], cwd=BACKEND, env=env,
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "True")


if __name__ == "__main__":
    unittest.main()
