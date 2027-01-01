import tests._isolation  # noqa: F401  (must be first)

"""Guards the 2027-01-01 dependency update: pins, yfinance/curl-cffi compatibility, offline wheels."""

import re
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REQ = BACKEND / "requirements.txt"
PACKAGES = BACKEND / "packages"


def _req_lines() -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in REQ.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        m = re.match(r"([A-Za-z0-9_.\-]+)\s*(.*)", line)
        if m:
            out[m.group(1).lower().replace("_", "-")] = m.group(2).strip()
    return out


class RequirementPinsTest(unittest.TestCase):
    def test_httpx_pinned_to_0_29_0(self) -> None:
        self.assertEqual(_req_lines()["httpx"], "==0.29.0")

    def test_curl_cffi_floor_meets_yfinance_1_9(self) -> None:
        # yfinance 1.9.0 requires curl_cffi>=0.17; the CVE-2026-33752 floor was 0.15.0.
        self.assertEqual(_req_lines()["curl-cffi"], ">=0.18.0")

    def test_yfinance_floor_1_9_0(self) -> None:
        self.assertEqual(_req_lines()["yfinance"], ">=1.9.0")

    def test_offline_wheels_present_for_updated_packages(self) -> None:
        names = {p.name for p in PACKAGES.iterdir()}
        for wheel in ("httpx-0.29.0-py3-none-any.whl",
                      "curl_cffi-0.18.0-cp310-abi3-win_amd64.whl",
                      "yfinance-1.9.0-py3-none-any.whl",
                      # curl_cffi 0.18.0 requires certifi>=2026.10.19 and cffi>=2.1.1
                      "certifi-2026.11.20-py3-none-any.whl",
                      "cffi-2.1.1-cp312-cp312-win_amd64.whl"):
            self.assertIn(wheel, names)


class SnykRiskAcceptanceTest(unittest.TestCase):
    """Operator 2027-01-01: time-limited acceptance of the two no-fix findings on the latest versions."""

    IDS = ("SNYK-PYTHON-HTTPX-23352778", "SNYK-PYTHON-CURLCFFI-23775794")
    EXPIRES = "2027-04-01T00:00:00.000Z"  # 90 calendar days from the 2027-01-01 decision

    def _block(self, snyk_id: str) -> str:
        text = (BACKEND / ".snyk").read_text(encoding="utf-8")
        m = re.search(rf"^  {re.escape(snyk_id)}:\n((?:    .*\n|      .*\n)+)", text, re.M)
        self.assertIsNotNone(m, f"{snyk_id} missing from backend/.snyk")
        return m.group(1)

    def test_each_finding_has_finite_expiry_and_reason(self) -> None:
        for snyk_id in self.IDS:
            block = self._block(snyk_id)
            self.assertIn(f"expires: {self.EXPIRES}", block)
            self.assertRegex(block, r"reason: \"[^\"]{80,}\"")

    def test_curl_cffi_reason_keeps_residual_ssrf_exposure(self) -> None:
        # Codex R1/X-44: fixed initial URLs do not bound final destinations (redirects and
        # yfinance's consent-form action are server-controlled, with no host validation).
        block = self._block("SNYK-PYTHON-CURLCFFI-23775794")
        for phrase in ("initial", "consent-form action", "loopback/private-network"):
            self.assertIn(phrase, block)

    def test_security_doc_records_the_acceptance(self) -> None:
        doc = (BACKEND.parent / "docs" / "SECURITY.md").read_text(encoding="utf-8")
        for snyk_id in self.IDS:
            self.assertIn(snyk_id.replace("SNYK-PYTHON-", ""), doc)
        self.assertIn("2027-04-01", doc)
        self.assertIn("loopback/private-network", doc)


if __name__ == "__main__":
    unittest.main()
