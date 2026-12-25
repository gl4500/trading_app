"""Regression tests for the tracked pre-commit hook's secret-pattern step (step 2).

TA-hook-secret-scan-20261128: the patterns used BRE ``\\{n,\\}`` repetition under
``grep -E``, where it matches a literal brace, so no real key format was ever
detected. These tests stage synthetic key-shaped strings (built at runtime, so
this file holds no key-like literal) in a throwaway git repo and run the hook.
"""
import tests._isolation  # noqa: F401 - must precede any backend import

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from typing import Optional

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_HOOK = os.path.join(_REPO_ROOT, "scripts", "hooks", "pre-commit")

# Synthetic, obviously fake values: a known prefix plus repeated filler.
_FAKE_KEYS = {
    "Anthropic API key": "sk-" + "ant-" + "A" * 25,
    "OpenAI API key": "sk-" + "B" * 24,
    "Google AI Studio key": "AIza" + "Sy" + "C" * 33,
    "AWS access key": "AK" + "IA" + "D" * 16,
    "Alpaca API key candidate": "PA" + "E" * 18 + "T" + "F" * 6,
}


def _find_bash() -> Optional[str]:
    """Return Git's bash on Windows (not the WSL launcher), else bash on PATH."""
    if sys.platform == "win32":
        git = shutil.which("git")
        if git:
            git_root = os.path.dirname(os.path.dirname(os.path.realpath(git)))
            candidate = os.path.join(git_root, "bin", "bash.exe")
            if os.path.isfile(candidate):
                return candidate
        return None
    return shutil.which("bash")


_BASH = _find_bash()


@unittest.skipUnless(_BASH and shutil.which("git") and os.path.isfile(_HOOK),
                     "needs git, bash and scripts/hooks/pre-commit")
class TestPreCommitSecretPatterns(unittest.TestCase):
    """Step 2 must block staged content that matches each real key format."""

    def setUp(self) -> None:
        self._tmp = tempfile.mkdtemp(prefix="hooktest_")
        self._git("init", "-q")
        self._git("config", "user.email", "hooktest@example.invalid")
        self._git("config", "user.name", "hooktest")

    def tearDown(self) -> None:
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self._tmp, check=True,
                       capture_output=True)

    def _stage(self, name: str, content: str) -> None:
        with open(os.path.join(self._tmp, name), "w", encoding="utf-8") as fh:
            fh.write(content)
        self._git("add", name)

    def _run_hook(self) -> subprocess.CompletedProcess:
        return subprocess.run([_BASH, _HOOK], cwd=self._tmp, capture_output=True,
                              text=True, timeout=60)

    def test_each_key_format_is_blocked(self) -> None:
        for label, value in _FAKE_KEYS.items():
            with self.subTest(label=label):
                self._stage("config.py", f'KEY = "{value}"\n')
                result = self._run_hook()
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("Possible secrets detected", result.stdout)
                self.assertIn(label, result.stdout)
                # The block message must not point at an allowlist this hook never reads.
                self.assertNotIn("_ALLOWLIST", result.stdout)
                self.assertIn("This hook has no allowlist", result.stdout)

    def test_clean_content_passes_secret_step(self) -> None:
        # Step 3 (Bandit) needs the real repo layout and fails here; only the
        # secret step's verdict is asserted.
        self._stage("config.py", 'KEY = os.environ["ANTHROPIC_API_KEY"]\n')
        result = self._run_hook()
        self.assertNotIn("Possible secrets detected", result.stdout)
        self.assertIn("No secret patterns detected", result.stdout)
        self.assertIn("Running Bandit", result.stdout)

    def test_brace_literal_is_not_treated_as_key(self) -> None:
        # The old BRE-under-ERE patterns matched this literal text instead of keys.
        # Built at runtime: the unfixed installed hook would block this literal.
        self._stage("config.py", 'X = "' + "sk-" + "ant-A" + "{20,}" + '"\n')
        result = self._run_hook()
        self.assertNotIn("Possible secrets detected", result.stdout)
        # Positive marker: the secret step actually ran and passed.
        self.assertIn("No secret patterns detected", result.stdout)
        self.assertIn("Running Bandit", result.stdout)


if __name__ == "__main__":
    unittest.main()
