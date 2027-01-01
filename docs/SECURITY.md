# Security Architecture

This document describes the security controls in place for the AI Trading App,
covering the pre-commit gate, static analysis, runtime hardening, and test coverage.

## HTTPX and curl-cffi finite exceptions (2027-01-01)

On 2027-01-01 the operator asked for the latest versions: httpx 0.29.0, curl-cffi 0.18.0 and yfinance 1.9.0 (PR #140). Snyk still reports two findings on those releases, and neither has a published fix. The operator approved a **time-limited risk acceptance**. It is **not a fix**.

| Snyk ID | CVE | Fixed version | Why accepted (bounded use) |
|---|---|---|---|
| HTTPX-23352778 (HIGH) | CVE-2026-142228, decompression amplification in the response decoders | none published (fix merged upstream, unreleased) | Every app httpx call targets a fixed host defined in code: FRED, Massive, CNBC/Reuters/Yahoo RSS, SEC, Stooq, localhost. No user-supplied URLs. Residual risk: memory exhaustion (availability) if one of those hosts is malicious or compromised. |
| CURLCFFI-23775794 (CRITICAL) | CVE-2026-144579, SSRF through `is_internal_ip()` in `allow_redirects="safe"` mode | none | The app never calls curl-cffi directly. Its only user, yfinance 1.9.0, does not use the flawed `"safe"` guard, but it passes `allow_redirects=True`, which has no internal-address filtering at all. The code fixes only the **initial** Yahoo URLs. Redirects are server-controlled, and so is the consent-form action, which `_accept_consent_form` posts to without host validation. **Residual exposure is retained:** requests to loopback/private-network destinations if a Yahoo response or redirect is malicious or compromised. No mitigation is implemented. |

- **Expiry:** **2027-04-01T00:00:00.000Z**, 90 calendar days from the decision. It does not renew automatically.
- **Review:** due **2027-03-30**, or earlier if either package releases a fix, or if the app starts passing a user-supplied URL to httpx or calling curl-cffi with `allow_redirects="safe"`, or if a redirect/destination guard is added (finding R1/X-44).
- **Test:** `backend/tests/test_requirements_pins.py` (`SnykRiskAcceptanceTest`) checks both entries, their expiry and this section.

## Transformers upgrade and finite exceptions (2026-12-24, Track B)

`backend/requirements.txt` now declares **transformers==5.27.1**, with an exact
validated dependency closure for Hugging Face Hub 2.8.0, tokenizers 0.23.3,
safetensors 0.8.0 and the required transport/kernel helpers. The new `httpx2`
and `httpcore2` packages are separate from the existing `httpx==0.27.0` pin.
HTTPX, curl-cffi and NumPy drift remains a separate task; their shared packages
are not repaired by this repository change. IDNA is pinned to 3.22 to satisfy
the new transport's dependency floor.

**Fixes.** The selected release covers CVE-2026-80047
(SNYK-PYTHON-TRANSFORMERS-19500670, R01; fixed since 5.17.0), so R01's ignore
is removed. It also covers CVE-2026-75104 checkpoint-index traversal (fixed
since 5.25.0); the older minimum R01 fix alone would not cover that issue.
The security regression exercises the actual generation loader with cache and
network side effects stubbed: declined trust must reject before remote code is
cached. The old 5.6.2 fails this ordering check; the replacement passes. The
explicit-trust control remains functional without executing downloaded code.

**Finite risk acceptance, not a fix.** The operator authorized renewal of only
the seven no-fix Transformers exceptions on 2026-12-24:
SNYK-PYTHON-TRANSFORMERS-14560695, -14563374, -14564275, -14564363,
-14564364, -14564365 and -14564366. Their expiry is
**2027-03-24T00:00:00.000Z**, 90 calendar days from the decision date;
the next advisory/reachability review is due **2027-03-22**. Each policy entry
records its non-use rationale. No Starlette exception or unrelated ignore is
renewed here, and the expiry does not renew automatically.

The reviewed app loads the constant, third-party `ProsusAI/finbert` BERT
text-classification pipeline; it does not invoke the affected converter paths
or accept user-selected checkpoints/repositories. This is bounded static
non-use, not a claim of safety for arbitrary files. The model name is not an
immutable model revision. Reassess if advisories, models or loading paths change.

**Compatibility evidence.** Offline tests use the real replacement pipeline
over a tiny local CPU BERT/tokenizer fixture, plus existing scorer and fallback
contracts and generated aggregation boundaries. They do not download FinBERT
weights or certify pretrained sentiment accuracy. The validation overlay uses
the existing shared Torch and numerical packages; that is distinct from a fresh
installation. CI deliberately omits Torch, so its four Torch-dependent upgrade
cases explicitly skip when Torch is absent; a present but broken installation
still errors. The real security/pipeline coverage comes from the bundled-runtime
run, and generated properties use the separate isolated Hypothesis tools.
Exact package/artifact and module-path evidence accompanies the
review record. SCA and Snyk Code results must identify their actual checked SHA
and scope; the accepted no-fix HTTPX/curl-cffi residual findings are not a clean
scan or coverage of skipped/below-threshold inputs.

**Offline cache gap.** The committed `backend/packages/` cache has no Hugging
Face wheel closure; this change leaves that practice unchanged. Private staged
wheels support isolated validation, but the checked-in project cannot promise
a fully offline fresh Hugging Face installation. Fresh setup needs network
access for these packages. No model weights are added to the cache.

**Install state.** These are repository declarations, not a shared-runtime
installation or backend restart. The shared environment still contains the
previous Transformers 5.6.2 installation until the separately controlled
post-merge installation. Operator merge/restart authority is unchanged.
Earlier dated exception reviews below are historical; the policy and dates in
this section supersede their R01/seven-entry acceptance descriptions.

## Temporary Transformers exception: SNYK-PYTHON-TRANSFORMERS-19500670

**Requirement:** REQ-TRANSFORMERS-19500670. Recorded 2026-10-17. Implementer:
Codex; reviewer: Claude. Follow-up owners: **Claude/Codex**. The first review
(due 2026-11-09) was done on **2026-11-07**; see
"Review 2026-11-07" below. The second review was done on **2026-11-28**; see
"Snyk exception review 2026-11-28 (all 13 entries)" below. The exception now
expires **2026-12-31 at 00:00 UTC** (operator decision 2026-11-28), and the
next recheck is due **2026-12-21**. Renewal requires a new
advisory/reachability assessment and peer review.

## Snyk exception review 2026-11-28 (all 13 entries)

Author: Claude. Independent review: Codex (mailbox c7d0f4ff,
CONDITIONAL_CONSENSUS on offering the renewal; record
`.coordination/trading_app/snyk_exceptions_codex_review_20261128.md`).
Operator decision 2026-11-28: renew all 13 entries in `backend/.snyk` to
**2026-12-31T00:00Z**, recheck due **2026-12-21**. This is a dated risk
acceptance, not a fix. No package, runtime or behavior change.

**Scan evidence.** Scheduled Snyk run 45227645551 (2026-11-23, main 89e155c):
backend SCA completed at the HIGH threshold, 86 dependencies, 13 HIGH issues,
all 13 ignored by this policy; frontend 44 dependencies, 0 issues. That is
not evidence of zero vulnerabilities: below-HIGH findings, torch (excluded from
the scan input) and frontend dev dependencies are not covered.

**Installed (package metadata, repo-root `site-packages/`):** transformers
5.6.2, fastapi 0.115.0, starlette 0.38.6. FastAPI 0.115.0 requires
`starlette>=0.37.2,<0.39.0`. These are installed versions; the versions loaded
by a running backend were not observed.

**Advisory status, re-checked 2026-11-28 (Snyk advisory pages; OSV API):**

| Snyk ID | CVE | Fixed version | Note |
|---|---|---|---|
| TRANSFORMERS-19500670 | CVE-2026-80047 | none | range `[4.49.0,)` |
| TRANSFORMERS-14560695, -14563374, -14564275, -14564363, -14564364, -14564365, -14564366 | see the seven-advisory table below | none | unchanged since 2026-11-07 |
| STARLETTE-8186175 | CVE-2024-47874 (multipart DoS) | 0.40.0 | earlier reason "fixed only in >=1.x" was wrong |
| STARLETTE-13733964 | CVE-2025-62727 (ReDoS) | 0.49.1 | earlier reason "fixed only in >=1.x" was wrong |
| STARLETTE-17342498 | CVE-2026-48818 (StaticFiles UNC SSRF) | 1.1.0 | |
| STARLETTE-17342515 | CVE-2026-54283 (request.form limits) | 1.3.1 | |
| STARLETTE-17342519 | CVE-2026-54282 (request.url authority) | 1.3.0 | |

All five starlette fixes are outside FastAPI 0.115.0's starlette range, so each
needs a separately tested FastAPI change. The target version is to be named
only after validation (open action TA-deps-upgrade-20261128).

**Reachability (static, origin/main 89e155c, tests excluded).** No
`StaticFiles`/`FileResponse`, `HTTPEndpoint`, form/multipart/upload parsing,
`save_pretrained` or custom-generation calls in `backend/`. `request.url.path`
**is** used in `backend/middleware.py:66,84,88`, including path-based
authentication exemptions; no hostname/netloc decision was found. An exploit
via 17342519 is not established, and ASGI/transitive behavior is unverified.
`HOST` defaults to `127.0.0.1` but can be set from the environment; the actual
bind, forwarding and exposure were not inspected. This supports limited static
non-use, not universal unreachability.

**Known but not ignored (no new ignores added):**
- SNYK-PYTHON-TRANSFORMERS-18965959 / CVE-2026-75104 (`from_pretrained`
  checkpoint-index traversal), MEDIUM 5.1, no released fix; below the HIGH gate.
- GHSA-xrqw-3rrv-vx5w / CVE-2026-9856 (`save_pretrained` path traversal),
  fixed in transformers 5.10.0. It affects the installed 5.6.2 by version; CI
  scans the newest release, so it can't see it. No `save_pretrained` call in
  the app.

**Effect of expiry.** After 2026-12-31 the ignores stop applying to any Snyk
run: the weekly schedule, manual dispatches, and PRs that touch a dependency
manifest, this policy or the workflow. Snyk is not a required merge check.

**Residual objection (Codex, recorded):** this renewal suppresses five fixable
starlette findings for another month, based on an assumed local deployment. The
31-day period is the operator's choice, not a certified safe window.

This is a time-limited risk acceptance, **not a dependency upgrade or a fix to
Transformers**. There is no dependency, pin, runtime or application-behavior
change. The live runtime's **5.6.2 is affected and remains installed**. This
policy/document change requires **no package installation or backend restart**.

### Advisory evidence and decision

- [Snyk advisory](https://security.snyk.io/vuln/SNYK-PYTHON-TRANSFORMERS-19500670),
  checked 2026-10-17: affected versions **>=4.49.0**, with **no fixed version**
  reported. Thus both live 5.6.2 and the reported CI resolution 5.20.1 are in
  Snyk's affected range.
- [CERT/CC VU#456290](https://kb.cert.org/vuls/id/456290), revised 2026-09-22:
  discusses versions 4.49.0 through 5.8.1 and reports no vendor patch. That
  narrower documented range does not establish that later versions are fixed;
  the Snyk range governs this Snyk exception.
- The vulnerable custom-generation loader caches remote Python before checking
  consent. Declining remote-code trust is therefore not, by itself, a remedy
  for the unauthorized file write. Cached code execution still requires an
  execution path; this exception does not assert that the library is safe for
  arbitrary repositories or other applications sharing its cache.

The sole production Transformers import is
`backend/data/finbert_scorer.py`. Its pipeline is `text-classification`, with
the constant model name `ProsusAI/finbert`, CPU inference and no caller-supplied
repository. `backend/data/signal_aggregator.py` uses its headline scores and
falls back to keyword scoring when unavailable. The reviewed application does
not invoke `load_custom_generate` or request a custom-generation repository.
This is the bounded basis for accepting this advisory temporarily, not proof
against every transitive or future library path.

FinBERT loads **third-party pretrained weights**; it is not one of the app's
locally trained XGB/W3 models. Older Transformers exceptions in `backend/.snyk`
contained a broader locally-trained-model rationale, which was wrong. They were
corrected and reassessed one by one on 2026-11-07; see
"Transformers exceptions: seven no-fix advisories" below.

Downgrading below 4.49.0 would avoid this advisory's listed range but is not a
validated compatible or generally secure upgrade. Removing Transformers would
change live headline signals to their fallback. Neither is part of this
behavior-preserving policy change. Reassess the decision when a supported
fixed version becomes available, when the model/repository/task changes, or
when evidence changes about reachability. Review cached-module hygiene with
the operator if needed; this change does not inspect or clear the live cache.

### Scope and acceptance examples

The Snyk workflow (`.github/workflows/snyk.yml`: weekly, on demand, and on PRs to
`main` that touch a dependency manifest or `backend/.snyk`) invokes `snyk test`
from `backend/`, which reads `backend/.snyk`. An expired exception therefore
surfaces on the next weekly run, not on every push. Only the
new advisory ID receives an exception. The existing high-severity threshold,
other advisory entries/expiries, Bandit gate and frontend scan remain intact.
`backend/requirements.txt` and the offline wheel cache `backend/packages/`
are unchanged; no replacement wheels are needed for this policy change.

- Given the current backend dependency graph, when Snyk scans it before expiry,
  this advisory is accepted under the documented policy; other unaccepted high
  findings still fail the scan.
- Given the expiry has passed, when Snyk evaluates this policy, this exception
  no longer suppresses the finding. A green scan now is not a permanent waiver.
- Given the policy before this change, when comparing it with this change,
  exactly one advisory is added and every prior entry and expiry is identical.
- Given the existing scoring and mocked HTTP workflows, when the targeted
  FinBERT, signal-aggregator and backend security tests run in isolation,
  their behavior remains unchanged. Passing tests do not prove the upstream
  vulnerability fixed or make all model-loading paths safe.

Validation records accompany the PR: policy/YAML consistency, targeted test
output, CI-equivalent Bandit output, environment/source hashes and the PR's
own Snyk outcome. No new Python behavior is introduced, so behavioral
RED/GREEN, Hypothesis and Cosmic Ray are not applicable to this policy/document
edit. No source code, live database, runtime packages or live configuration
is modified during validation; model inference and external services are mocked.

### Review 2026-11-07

Reviewer: Claude. Codex sign-off on the PR head SHA is still pending, so this
review is not yet a peer-agreed outcome. All sources below were checked on
2026-11-07 without authentication.

**Advisories:**

- **Snyk:** the range is still `[4.49.0,)` and there is **no fixed version**.
  The CVE is CVE-2026-80047 (CWE-863). The CVSS 4.0 score is 7.1, with
  AV:N/AC:L/AT:N/PR:L/UI:N.
- **GitHub (GHSA-x9r9-c232-4q39):** affected 4.49.0 through 5.8.1, with **no
  patched version**. CVSS 3.1 AV:L/AC:L/PR:L/UI:N.
- **CERT/CC VU#456290:** last revised 2026-09-22. It covers 4.49.0 through
  5.8.1 and reports no vendor patch.

**Upstream code (not an advisory).** The public source of
`GenerationMixin.load_custom_generate` was compared across tags:

- From 5.8.1 through 5.16.0, `get_cached_module_file` (the cache write) runs
  before `resolve_trust_remote_code`.
- From **v5.17.0 (2026-09-09)** through v5.22.2 (2026-11-06, the latest on
  PyPI), the method first checks the file exists with `has_file`, then runs
  `resolve_trust_remote_code`, and only then calls `get_cached_module_file`.

This looks like the upstream remedy. No advisory recognizes it yet, and no one
has validated an upgrade with this app. The `[4.49.0,)` range would still flag
an upgraded package, so this exception would still be needed until Snyk
narrows the range.

**Installed versions (read only):**

- The live runtime imports from the repo `site-packages/`
  (`backend/main.py:7-12` and `start_backend.ps1:9,30`). There it has
  **transformers 5.6.2**, huggingface_hub 1.11.0, tokenizers 0.22.2 and
  safetensors 0.7.0.
- torch 2.6.0+cu124 is in `runtime/python/Lib/site-packages`.
- `backend/requirements.txt:21` declares `transformers>=4.40.0`. It is
  unpinned, so the Snyk workflow (`.github/workflows/snyk.yml:48-53`) installs and scans the
  newest release.
- The offline wheel cache `backend/packages/` holds **no** transformers wheel.

**Reachability in the installed 5.6.2:**

- The installed method has the vulnerable order: the write at
  `transformers/generation/utils.py:464` runs before the check at `:479`.
- That method is called only by:
  - `from_pretrained`, and only when `trust_remote_code` is truthy (`:424-427`);
  - `generate(custom_generate="<repo>")` (`:2241-2255`).
- The app reaches neither:
  - `backend/data/finbert_scorer.py:64-69` builds only a `text-classification`
    pipeline. It uses the constant model `ProsusAI/finbert` (`:36`), passes no
    `trust_remote_code`, and runs on CPU.
  - The checkpoint is `BertForSequenceClassification`, which inherits only
    `BertPreTrainedModel` (`models/bert/modeling_bert.py:1076`). It has no
    `GenerationMixin`, so it has no `load_custom_generate` or `generate`.
  - The only caller is `backend/data/signal_aggregator.py:23,109`. It passes
    headline text only, never a repository name.
- A grep of `backend/`, `scripts/` and `rnd_pod/` found no other `transformers`
  or `huggingface_hub` import.
- The default `~/.cache/huggingface/modules` path was absent at inspection
  (2026-11-07). That does not establish that nothing was ever cached there,
  or that no alternate cache root is used; the renewal does not rely on it.

**Outcome:** **keep the exception**, with a corrected reason and a short
extension:

- The **expiry moves from 2026-11-16 to 2026-11-30**, matching the seven
  entries below so one review covers all eight.
- The **next review is due 2026-11-23**.

**Recommended separate change.** Upgrade Transformers to **>=5.17.0** (the
latest is 5.22.2) in its own tested PR. That PR must:

- refresh `site-packages/` and the pin together;
- verify that FinBERT scoring is unchanged;
- update the wheel and setup paths.

This PR does not upgrade anything. At the next review, decide one of:

- the upgrade has landed and Snyk has narrowed its range → remove the
  exception;
- the upgrade has landed but the range still flags it → renew, citing the
  upgrade;
- neither → renew only on new evidence.

---

## Transformers exceptions: seven no-fix advisories

Corrected and reassessed one by one on **2026-11-07** by Claude. Codex sign-off
on the PR head SHA is pending.

**Previous reason, wrong:** "the app loads only its own locally trained
models". In fact `backend/data/finbert_scorer.py:23,36,64-69` downloads and
loads the **third-party pretrained** `ProsusAI/finbert` weights from the
Hugging Face Hub:

- The model name is constant.
- There is no `revision` pin, so it uses the hub's `main`.
- There is no `trust_remote_code`.

The model is a BERT classifier (`model_type: bert`). The local HF cache holds
`pytorch_model.bin` at `main` and a bot `model.safetensors` under `refs/pr/29`.
The app leaves `use_safetensors` at its default. Because `main` has no
safetensors file, Transformers 5.6.2 therefore:

- loads `pytorch_model.bin` (`modeling_utils.py:684-689`);
- starts a background safetensors auto-conversion (`:701-714`).

That load goes through `torch.load(weights_only=True)`, which is gated on
torch>=2.6 (`modeling_utils.py:356-364`, `utils/import_utils.py:1355`). The
installed torch is 2.6.0. This is a pickle-based load, so it is a dependency on
torch's `weights_only` loader, not on safetensors.

**Advisories.** All seven are listed by Snyk as affecting **all versions**
(`[0,]`) with **no fixed version**. The original ZDI reports are dated
2025-12-18 (0-day advisories); Snyk lists them as disclosed 2025-12-23 and
published 2025-12-24, and the vendor rejected or closed each report. GitHub carries
them only as *unreviewed* GHSAs with no package mapping. Checked 2026-11-07:

| Snyk ID | CVE / ZDI | Title (component) | Snyk CVSS 4.0 vector |
|---|---|---|---|
| 14560695 | CVE-2025-14926 / ZDI-25-1147 | Code injection, SEW `convert_config` | AV:N/AC:L/AT:P/PR:N/UI:P, 7.7 |
| 14563374 | CVE-2025-14930 / ZDI-25-1145 | Deserialization, GLM4 weight parsing | AV:N/AC:L/AT:N/PR:N/UI:P, 8.7 |
| 14564275 | CVE-2025-14929 / ZDI-25-1144 | Deserialization, X-CLIP checkpoint conversion | AV:L/AC:L/AT:N/PR:N/UI:P, 8.5 |
| 14564363 | CVE-2025-14924 / ZDI-25-1141 | Deserialization, megatron_gpt2 checkpoints | AV:L/AC:L/AT:N/PR:N/UI:P, 8.5 |
| 14564364 | CVE-2025-14928 / ZDI-25-1146 | Code injection, HuBERT `convert_config` | AV:L/AC:L/AT:N/PR:N/UI:P, 8.5 |
| 14564365 | CVE-2025-14921 / ZDI-25-1149 | Deserialization, Transformer-XL model files | AV:L/AC:L/AT:N/PR:N/UI:P, 8.5 |
| 14564366 | CVE-2025-14927 / ZDI-25-1148 | Code injection, SEW-D `convert_config` | AV:L/AC:L/AT:N/PR:N/UI:P, 8.5 |

ZDI scores each one CVSS 3.0 7.8, AV:L/AC:L/PR:N/UI:R. In every case the user
must convert or open a malicious checkpoint or model file.

**Reachability in the installed 5.6.2:**

- **Conversion scripts.** The installed `site-packages/transformers` ships only
  two `convert_*.py` files, and both are tokenizer converters. The upstream
  repository has a SEW conversion script; the wheel does not. The installed
  `models/{sew,sew_d,hubert,x_clip,glm4}` directories contain only
  configuration, modeling and processing modules.
- **megatron_gpt2.** `models/megatron_gpt2` has only
  `checkpoint_reshaping_and_interoperability.py`. That is a CLI script the app
  never imports, and every `torch.load` in it passes `weights_only=True`
  (lines 280, 304, 345, 642).
- **Transformer-XL.** There is no `transfo_xl` model directory, and
  `models/deprecated` is empty apart from `__init__.py`.
- **App code.** The app never converts checkpoints. It never loads any SEW,
  SEW-D, HuBERT, X-CLIP, GLM4, Megatron or Transformer-XL model, and never
  takes a model path or name from input.

**Outcome for all seven:** **keep the exceptions**, with corrected, individual
reasons in `backend/.snyk`:

- There is no fixed version to upgrade to, and the vulnerable code is not
  reachable from the app as built.
- The **expiry is unchanged, 2026-11-30 at 00:00 UTC**, and was not extended.
- The **next review is due 2026-11-23**.

**Residual risk.** FinBERT trusts whatever the third-party `ProsusAI/finbert`
repository serves at `main`. Pinning a `revision` and requiring safetensors
would narrow that supply-chain trust, but it is a separate tested code change.

**What would change this decision:**

- a fixed version;
- a new model, task or loading path;
- any loading of user-supplied checkpoints.

---

## Pre-commit Security Gate

Every `git commit` runs `.git/hooks/pre-commit` (4 steps, automatic):

```
Step 1  Block staged .env files
         → git diff --cached detects .env before it reaches GitHub

Step 2  Secret pattern scan (staged files only)
         → Rejects Anthropic (sk-ant-*), OpenAI (sk-*), Google (AIzaSy*),
           AWS (AKIA*), Alpaca key patterns in .py/.ts/.js/.json/.yaml files

Step 3  Bandit SAST — medium+/medium+ severity, excludes tests/
         → Scans backend/ Python source for injection, XXE, bind-all,
           hardcoded passwords, insecure deserialization, and more
```

Total pre-commit time: < 10 seconds.

**Security test suite — run on-demand before every merge to main:**
```bat
run_security_tests.bat
```
`test_security.py` (25 tests) is intentionally excluded from the per-commit hook
because it loads PyTorch + the full FastAPI app (~1.2 GB, ~2-3 min startup time).

To bypass pre-commit in a genuine emergency only:
```bash
git commit --no-verify -m "emergency: ..."
```
Never use `--no-verify` for routine commits.

---

## SAST — Bandit

**Version:** 1.9.4 (installed in `site-packages/`)

**Findings resolved:**

| Rule | Description | Resolution |
|---|---|---|
| B104 | Bind to all interfaces (`0.0.0.0`) | Changed `config.py` HOST default to `127.0.0.1` |
| B314 | Unsafe XML parsing (XXE risk) | Replaced `xml.etree.ElementTree.fromstring` with `defusedxml` in `sentinel_sources.py` |
| B608 | SQL injection via f-string | Added `# nosec B608` on two lines in `database.py` where `where_clause` and `set_clause` are built from whitelisted literals, never user input |

**Suppressing a known-safe finding:**
```python
# nosec comment must be on the FLAGGED LINE (the f-string or call site, not the line above)
result = f"SELECT * FROM t {where_clause} LIMIT ?"  # nosec B608 - where_clause from literals only
```

**Run manually:**
```bash
cd backend
PYTHONPATH=../site-packages ../runtime/python/python.exe -m bandit \
    -r . -x ./tests/ --severity-level medium --confidence-level medium
```

---

## XXE Protection — defusedxml

`data/sentinel_sources.py` parses RSS/XML feeds from external sources (SEC EDGAR, CNBC).
All XML parsing uses `defusedxml.ElementTree.fromstring` to prevent:
- XML External Entity (XXE) injection
- Billion laughs / entity expansion DoS

**Version:** defusedxml 0.7.1 (installed in `site-packages/`)

Fallback path (if defusedxml is somehow missing):
```python
from xml.etree.ElementTree import fromstring as _xml_fromstring  # nosec B314
```

---

## FastAPI/Starlette upgrade 2026-12-24 (TA-deps-starlette-20261224)

Operator decision 2026-12-24: "upgrade to appropriate SW versions". Author: Claude. Reviewer: Codex.

**Change.** `backend/requirements.txt` moves from fastapi 0.115.0 (which pins starlette <0.39) to
**fastapi==0.168.4** and **starlette==1.11.2**. FastAPI 0.168.4 also needs `annotated-doc` and
`opentelemetry-api`. Their wheels are added to `backend/packages/` with the new fastapi/starlette
wheels, and the old two are removed. No application code changes were needed.

**What it fixes.** Seven Snyk findings and one advisory that Snyk did not report:

| Advisory | Fixed in | Was |
|---|---|---|
| STARLETTE-8186175 / CVE-2024-47874 (multipart) | 0.40.0 | `.snyk` exception, now removed |
| STARLETTE-13733964 / CVE-2025-62727 (Range ReDoS) | 0.49.1 | `.snyk` exception, now removed |
| STARLETTE-17342498 / CVE-2026-48818 (Windows StaticFiles) | 1.1.0 | `.snyk` exception, now removed |
| STARLETTE-17342519 / CVE-2026-54282 (URL authority) | 1.3.0 | `.snyk` exception, now removed |
| STARLETTE-17342515 / CVE-2026-54283 (form limits) | 1.3.1 | `.snyk` exception, now removed |
| STARLETTE-24583851 / CVE-2026-155725 (multipart charset) | 1.11.0 | open PR131 finding |
| STARLETTE-24633707 / CVE-2026-156195 (compound routes) | 1.11.2 | open PR131 finding |
| GHSA-86qp-5c8j-p5mr / CVE-2026-48710 (Host header poisons `request.url.path`) | 1.0.1 | not reported by the HIGH-threshold scan |

**CVE-2026-48710 (H01) applied to this app.** `backend/middleware.py` exempts
`request.url.path in _AUTH_EXEMPT` from authentication. On starlette 0.38.6, a Host header such
as `testserver/api/login?` made that path read `/api/login` while the router served the real
protected route. `backend/tests/test_middleware.py` reproduces this on an isolated test app.
On 0.38.6 all four poisoned hosts returned 200; on 1.11.2 all are rejected. It only mattered when
`APP_PASSWORD` is set, for clients able to send a raw Host header. Exposure depended on the bind
(`HOST`, default 127.0.0.1). The live app was not probed.

**Still open after this change.** SNYK-PYTHON-HTTPX-23352778 and SNYK-PYTHON-CURLCFFI-23775794
have no released fix. They stay visible, by operator decision 2026-12-24, and are handled with
the drift follow-up TA-deps-drift-20261224. The Transformers entries are Track B
(TA-deps-transformers-20261224).

**Install state.** This is a repository change. The live runtime keeps fastapi 0.115.0 /
starlette 0.38.6 until the merged requirements are installed into `site-packages/` and the
backend is restarted by the operator.

## Authentication

Session-based authentication is enforced when `APP_PASSWORD` and `SESSION_SECRET` are set in `.env`.

| Control | Detail |
|---|---|
| Password hashing | PBKDF2-HMAC-SHA256, 200,000 iterations, session secret as salt |
| Session cookies | httpOnly, SameSite=Lax; `Secure` flag set automatically when HTTPS certs are present |
| Session TTL | 24 hours; server-side revocation on logout |
| Rate limiting | 5 login attempts per IP per 5 minutes; HTTP 429 with `Retry-After` on breach |
| Timing attack prevention | `hmac.compare_digest` for constant-time password comparison |
| WebSocket auth | Session cookie validated before `accept()` — unauthenticated connections receive HTTP 403 |
| Exempt endpoints | `/api/login`, `/api/logout`, `/api/auth/check`, `/docs`, `/openapi.json`, `/redoc` |

To enable: add `APP_PASSWORD` and `SESSION_SECRET` to `.env`. Leave either blank to run without authentication (development/local use only).

Generate a session secret:
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

---

## Runtime Security Hardening

### API Server binding
- Default host: `127.0.0.1` (localhost only)
- To expose on LAN: set `HOST=0.0.0.0` in `.env` explicitly — never as a default

### HTTP Security Headers (applied by middleware in `main.py`)
| Header | Value |
|---|---|
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `X-XSS-Protection` | `1; mode=block` |
| `Referrer-Policy` | `strict-origin-when-cross-origin` |
| `Content-Security-Policy` | Applied on API routes; excluded from `/docs`, `/openapi.json` |

### CORS
- Only explicitly allowed origins are accepted
- Credentials (`withCredentials`) are not permitted
- Disallowed origins are not echoed in responses

### Error responses
- No tracebacks in API responses (never expose internal paths or stack frames)
- No API key patterns in status endpoints
- Generic 404 messages for unknown agent names

### SQL injection prevention
- All user-controlled values passed as parameterised query parameters
- `where_clause` and `set_clause` in `database.py` built from whitelisted field names only (never raw user input)
- Unknown filter field names are rejected with HTTP 400 before reaching the database

### Rate limiting
- In-memory rate limiter on API endpoints
- HTTP 429 returned when limit exceeded

---

## Secret Management

### Never committed
- `.env` is in `.gitignore` — contains all API keys (Alpaca, Anthropic, OpenAI, Gemini, Finnhub)
- Pre-commit hook blocks `.env` from being staged
- Pre-commit hook scans for real key patterns in all staged source files

### In code
- All keys loaded via `os.getenv()` in `config.py` — never hardcoded
- Placeholder strings (`"your-key-here"`, `""`) are used as defaults

---

## Dependency Security

### Recommended: monthly pip-audit scan
```bash
cd backend
PYTHONPATH=../site-packages ../runtime/python/python.exe -m pip_audit \
    --requirement requirements.txt
```
Install: `pip install pip-audit` into `site-packages/`

---

## DAST — OWASP ZAP (recommended pre-release)

For pre-release validation, run OWASP ZAP against the running backend:

1. Start backend: `start_backend.bat`
2. Run ZAP baseline scan:
   ```bash
   docker run --network host -t owasp/zap2docker-stable zap-baseline.py \
       -t http://127.0.0.1:8000 -r zap_report.html
   ```
3. Review `zap_report.html` for medium/high findings before merging to main

This is not automated in CI yet — run manually before significant releases.

---

## Security Test Coverage

`backend/tests/test_security.py` — 25 tests, runs in the pre-commit hook.

| Class | Coverage |
|---|---|
| `TestSecurityHeaders` | All 5 security headers, CSP scoping, 404 response headers |
| `TestCORSEnforcement` | Allowed/disallowed origins, credentials, methods |
| `TestErrorSanitization` | No traceback/path/key leaks in error responses |
| `TestSQLHardening` | Field whitelist, parameterisation, no raw SQL in signatures |
| `TestRateLimiting` | 429 enforcement, normal request pass-through |
| `TestSecretPatterns` | No hardcoded secrets in source, .env in .gitignore |
