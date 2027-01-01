"""Windows PowerShell 5.1 reads a .ps1 without a BOM in the ANSI code page, so UTF-8 punctuation such as an em
dash (bytes E2 80 94; 0x94 is a closing smart quote in cp1252) breaks parsing. Any tracked .ps1 containing
non-ASCII bytes must therefore start with a UTF-8 BOM."""
import tests._isolation  # noqa: F401  (must be first, see test_db_isolation)
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
BOM = b"\xef\xbb\xbf"


def ps1_files():
    out = subprocess.run(["git", "ls-files", "*.ps1"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return [REPO / p for p in out.split()]


def needs_bom_but_lacks_it(data: bytes) -> bool:
    body = data[len(BOM):] if data.startswith(BOM) else data
    return any(b > 0x7F for b in body) and not data.startswith(BOM)


class Ps1Encoding(unittest.TestCase):
    def test_rule_examples(self):
        self.assertFalse(needs_bom_but_lacks_it(b"Write-Host 'ascii'"))
        self.assertTrue(needs_bom_but_lacks_it("# STEP 2 — Node".encode("utf-8")))
        self.assertFalse(needs_bom_but_lacks_it(BOM + "# STEP 2 — Node".encode("utf-8")))

    def test_tracked_ps1_files_found(self):
        self.assertIn("setup_fresh.ps1", [p.name for p in ps1_files()])

    def test_non_ascii_ps1_have_utf8_bom(self):
        bad = [str(p.relative_to(REPO)) for p in ps1_files() if needs_bom_but_lacks_it(p.read_bytes())]
        self.assertEqual(bad, [], "non-ASCII .ps1 without UTF-8 BOM (PowerShell 5.1 misparses them)")


if __name__ == "__main__":
    unittest.main()
