"""A3 Task 15c-E: the reviewed 15c execution driver - ONE screening config's calibration session (t15c_prep.md
runbook steps 1-4 and 6, without any retry) and, separately, step 5 (derive_cap). Nothing else: no non-calibration
session, no batch other than batch_plan.json["calibration_batch"], no run_retry, no resolve_stop, no resume, no rerun,
no new root.

Location: research/s1/cr_tools/ (this file AND its tests), deliberately OUTSIDE every copy path of every config
(research/s1/*.py - top level only, auto-discovered -, research/s1/docs, research/s1/s1_tests - copied whole -, the
control / argfile). Nothing globs research/s1/cr_tools in, so the 21 pre-flight bindings and the 12 copied maps are
the same with these files present or absent (t15c_e evidence).

Harness (Codex X26 disposition, item 3/4; review m1): the driver imports NO harness module at import time. A
``--src-root`` inside a git checkout or worktree (a .git file or directory at it or at any parent up to the drive
root) is refused first - the retained archive must live outside every git tree. The CLI then imports cr_guard,
cr_reconcile, cr_coord, cr_launch and cr_preflight from <src_root>/research/s1/s1_tests (put first on sys.path)
after its t15c_prep_hashes.txt verifies, refuses if any of them is already imported, and refuses unless every
imported module's file is the src_root's file with the manifest's sha256. What the report states is exactly that:
the src_root realpath, the manifest sha256 and is_git_checkout (it does not otherwise identify "the archive" - that
the src_root IS the retained 30e72bb archive is an operator precondition). The library entry points (session /
derive_cap) refuse the same way; only the test-only ``_test_harness_anywhere`` / ``_test_allow_git_src_root``
(unreachable from the CLI) accept byte-identical modules imported from elsewhere / a src_root inside a git tree.

session (steps 1-4, 6):
 1. src_root: its research/s1/s1_evidence/a3/t15c_prep_hashes.txt must verify (sha256sum -c semantics, in Python);
    the harness is the --src-root's (above).
 2. config = cr_preflight.discover(src_root) screening config <module>[/<shard>]; cfg = config_from_toml;
    identity = config_identity (the cr.toml must render cfg); copy paths = copy_paths_for (runbook step 2).
 3. calibration: batch_plan.json must stay bound to inventory.json; the calibration ids are the EXTERNAL plan v2's
    (15c-P2 below), not batch_plan.json's first 24;
    write_manifests(<C>, [calibration_batch]) then run_manifest(..., exec_seam=policy_seam(real_exec(cfg)),
    config=identity, cfg=cfg, preflight_dir=<E>/preflight) in the fresh session root <C>/session-000 (<C> =
    <work_root>/<tag>, which must not exist).
 4. each screening survivor, in calibration order: run_completion over ALL of the module's completion shards, each
    with its own preflight_dir, pool.json, the inventory source pin, on the same session clock. A module with no
    completion shards and no pool.json (journal / locks / trial / stage: whole-module selectors, t15c_prep.md) has
    no completion stage; shards without pool.json, or pool.json without shards, refuse.
 6. a timeout STOPS the session and is reported (Codex X26 disposition item 1): no run_retry, no resolve, no resume
    and no completion retry here - a retry needs its own scoped ruling.
 Policy (Codex X26 disposition item 2): every exec seam is policy_seam(real_exec(cfg)). An item continues ONLY when
 its result is a dict whose reconciled label and guard_status are the same and are killed or survived, exec_status is
 exactly "ok", cleanup_verified is exactly True and raw_timeout is exactly False. Anything else - a missing,
 malformed or unexpected field or value, the canonical "not-installed" (its own halt reason), an alias such as
 "not_installed" (refused, never normalized) - halts BEFORE the next candidate: the raw result is persisted write-once
 as <job_dir>/policy_result.json first; a result run_batch's own _stop_reason already stops on (cleanup, exec status,
 timeout) is returned untouched, any other has only its exec_status set to "policy_halt:<reason>", so run_batch
 records the item's real result and label, quarantines its copy, keeps the rest pending and stops (an ordinary
 unresolved stop: resolve_stop resolves it, by a human). Labels are never changed.
 Stop rules: the session ends, with no further candidate, on any stop of the screening batch (policy halt,
 cleanup_uncertain, exec error / exception, timeout, fence refusal, drift ...), on any completion stop or fence
 refusal, on any coordinator exception, and when the src_root manifest no longer verifies after the session (C6).
 Every outcome writes report_<session>.json (write-once), an interrupt (KeyboardInterrupt / SystemExit, review m3)
 included - stop kind "interrupted", then re-raised: config id, the verified src_root, the harness import, the
 manifest check before and after, labels, completion merged labels, stops, wall times, fence data, the copied-file
 path budget, the pre-flight record shas, the policy and the protocol (C1-C7) - never an environment value.
 Runbook step 6's per-job ``cr-report`` and the a3/t15_cr_<module>.txt consolidation are NOT produced here (review
 n3): they are a manual step from the persisted per-job evidence (jobs/<id>/: session.sqlite, classification, guard
 output, policy_result.json) and the batch state.
 Path budget (review m5, re-review r1-m1): the deepest file of the COPIED TREE - <work>/<tag>/session-000/
 [completion/<job>/<shard>/]quarantine/<job>.<n>/<longest copied rel path> - must not exceed 250 characters; the
 report records it and the longest --work-root it allows. It does NOT bound the files a real job writes under its
 job dir (pytest basetemp, staging output: 167-172 characters below the job dir in the retained real pre-flights,
 absolute paths up to 378), so the host must have long paths enabled: the driver reads
 HKLM\\SYSTEM\\CurrentControlSet\\Control\\FileSystem\\LongPathsEnabled READ-ONLY (never writes it), refuses unless it
 is exactly 1, and records it in the report.
 Order (C1/C7): REPLACED by 15c-P3 (below) - every earlier screening config needs a verified lineage and an
 acceptance record under the same GO; the policy/1 latest-report / --review-ref rule is gone.

derive-cap (step 5): derive_cap on <session-000>/batch_000_state.json -> <C>/derived_cap.json, bound to the identity
the session recorded; only for a session with every calibration item done, no stop and no unresolved stop (C7); it
writes the record only (cap > 24 is never used here). 15c-P2: and only with at least one clean killed / survived
measurement (no cap from import errors alone). Fix round 2 (review M6): import-invalid candidates are NOT calibration
measurements - the cap comes from a write-once <C>/cap_measurements.json (the state minus those ids, bound to the
state's sha256) that records each excluded id with its item and diagnostic cost. Fix round 3: an id is excluded only
when its dg/disposition.json is present with the sha256 the session recorded (N4); the measurement set is re-checked
against the state sha it records (N5); and derive-cap REFUSES below the plan bound cap_min_measurements (24 =
batch_max, R1). RULED by Codex in review 1270dc4e: KEEP 24 - never lowered to 18 or to the measured count, no
automatic fallback; a config with fewer than 24 clean measurements finishes its diagnostic calibration but derives no
cap (a top-up design needs its own prospective IDs / budget and GO). validate_plan's 1..24 range is unchanged.

15c-P2 (Codex PROVENANCE_P_RULING, design P; Claude amendments A1-A4; policy POLICY_VERSION, report schema SCHEMA):
 * The calibration ids come from the EXTERNAL sampling plan (15c-P2: plans/sampling_v2.json by build_sampling_v2.py;
   15c-P3: plans/sampling_v2p2.json = PLAN_PATH; the CLI cannot choose another). validate_plan refuses on any binding
   mismatch: schema / version / algorithm revision, this driver's and the probe's raw-byte sha256 and the policy
   version, the AST classifier version + source sha256 (15c-P3: and the timeout-policy module pin), the bounds, the src_root manifest sha256 + entry count, every pre-flight
   record hash + the record-list sha256, the config's inventory raw + filtered sha256, its source, its kept count and
   order (== cr_coord.order_items), its strata counts / allocations, its calibration batch and eligible ids
   (RECOMPUTED with the pure functions below), the universe total and eligible total, and the predecessor halt
   root's file hashes; the work root must be the plan's planned root and never the predecessor root (no reuse).
 * Eligibility: only the plan's exact eligible ids of THIS config (import / definition-time stratum, screening).
   Runtime-stratum ids and every completion-stage error halt exactly as before.
 * P2 admission: before an eligible item's original CR execution starts, the parent session clock (session.json, the
   same clock run_batch uses) must leave admission_reservation_s() = 405 + 2 * (60 + 45 + 15) = 645 s, else a
   durable fence stop (policy_result.json, no CR call, no next candidate). Non-eligible items keep run_batch's 405 s.
   ACCEPTED as built by Codex in review 1270dc4e (checked after run_batch's copy, before the original CR starts).
 * Qualifying (qualify): the canonical error / error:collection result with exec ok, cleanup verified, no raw
   timeout, AND the trusted guard records bound to this job / attempt / sidecar (guard.json by the reviewed guard,
   one attempt dir, nodes.json by sha256, classification.json) showing selected == [] and phases == {} (no call, no
   internal error, the target never finished importing) with one consistent collection-error class. Fix round 5
   (Codex X27): AND every original collection error passes a conservative secondary rendered-trace VETO
   (rendered_origin): its `path:lineno: in <name>` lines parse unambiguously, the innermost names the target at a line
   inside the mutation's span, no other file follows the first target frame, an E line follows; gate re-applies it
   with the probe's exception class. The veto can only reject - never provenance. Fix round 6 (re-review 4): lines
   split on "\n" only (pytest's model), any other line separator halts (ambiguous_format), and a longrepr at the
   guard's cut (guard_longrepr_cap, derived from cr_guard's source by AST) halts (truncated). Else: halt as before
   (the reason says why it did not qualify).
 * The diagnosis pair (A3), each child through cr_guard.run_contained with the bound _env, a 60 s deadline and
   verified cleanup, on a fresh copy made with the original copy semantics (make_copy; the tree must be the original
   attempt's): child 1 imports the UNMUTATED target (cr_import_probe.py control) and must import clean with the
   pinned source identity - else HALT and child 2 never starts; child 2 (mutated) applies the exact MutationSpec
   through Cosmic Ray's pinned operator API inside the child, VALIDATES the pinned source identity and exactly one
   localized change inside the item's span BEFORE importing (fix round 1, A3 as amended: on failure it writes a
   structured refusal and never imports), persists that pre-import record, then imports. The parent independently
   re-verifies the persisted bytes / hashes / diff / span (localize, _check_preimport) and the structural gate
   (gate: innermost frame in the target at the mutation's actual AST context, exact column overlap, fail closed).
   Both children get the pinned sha256 and the protected paths (PROTECTED_PATHS, checked against the src_root's S1
   constants by AST) and run under the identical barrier - a cooperative child-local audit hook, NOT an OS sandbox;
   any refusal HALTS on its own recorded reason. The probe context matches the selected import path / env facts, not
   identical pytest initialization (PROBE_SCOPE). Pass: the item continues with write-once
   dg/disposition.json and driver_disposition import-invalid-candidate (NONKILL); label, guard_status and the raw CR
   outcome are unchanged. Any failure: HALT before the next candidate (policy_halt:diagnosis:<why>), records kept.
 * The report adds the plan summary, the probe sha256, the bounds and per-item / per-stratum accounting (screening
   CR seconds, diagnostic seconds, probe / no probe, the import-invalid candidates listed on their own).

15c-P3 (TIMEOUT_NONKILL policy/2; design v2 as amended by v3, Codex reviews 7c574a86 / 9f68eb98). The policy logic
lives in cr_timeout_policy.py (pure record validation + a thin hashing / write-once IO layer); this driver gathers the
facts from disk, calls it, and acts. POLICY_VERSION a3-t15cp2-policy/2, TIMEOUT_POLICY timeout-nonkill/1.
 * Two-stage GO (one stable go_ref): <COORD_ROOT>/s1_t15c_policy2_go/<go_ref>/stage_A.json authorizes only the
   bridge-legacy and waive-halt writes; stage_B.json authorizes sessions and binds the acceptance records it names.
   Both bind this driver's, the policy module's and the plan's sha256; no record names its own bytes.
 * bridge-legacy (D1): the ONE hard-coded legacy identity (tp.LEGACY_BRIDGES: s1_journal, policy/1) -> a write-once
   legacy_bridge.json; creation refuses an existing bridge, a later read-only check accepts the same valid one.
 * waive-halt (v2 §2): the ONE retained halt (tp.RETAINED_HALTS: s1_locks) -> a write-once halt_waiver.json; no
   resolution, no measurement, no survivor credit, never cap-eligible; it counts its one timeout event.
 * session --go-ref G: after run_batch stops on a SCREENING "timeout: <job>", the A1-A8 admission (tp.admit) over
   a snapshot of the evidence; a write-once adjudication/timeout_<batch>.json (refusals too, never with an invented
   event key); a recheck of every snapshot hash; resolve_stop by driver:timeout-nonkill/1 (the only resolve_stop
   call, _resolve_admitted); then ONE continuation batch of exactly pending_after (sample order minus every
   attempted id) on the same session clock, or - pending_after == [] - the terminal transition with no empty batch.
   At most 2 admitted per config, 4 events per sequence (D4 ledger over every config root). G7 completion runs the
   ordered, deduplicated survivor union. A completion-stage timeout, a refusal, or any other stop halts as before;
   without --go-ref no timeout is adjudicated.
 * Order (replaces C1/C7's latest-report check): every earlier config passes exactly one verified lineage (a
   policy/2 chain, the legacy bridge or the waiver) AND its reviewer acceptance record
   (<COORD_ROOT>/s1_t15c_policy2_acceptance/<go_ref>/<config>.json, bound to the actual report). No --review-ref, no
   mtime selection.
 * The report adds dispositions, continuations, screening_end, screening_label, final_label and accounting_v2
   (K / S / T / P / Q / N, import-invalid on its own, the censored score K/(K+S) or null "not_defined", K/N).
 * Fix round 3 (Codex exact-head review of d790204 R1-R3; rulings c33b0e84 R1-R4 + Plan binding):
   - Plan identity: the policy/2 plan is plans/sampling_v2p2.json (P2_PLAN_SCHEMA a3-t15cp3-sampling-v2p2/1, version
     2p2, rebound by build_sampling_v2p2.py: bindings only, the frozen selection byte-identical). It pins the
     driver, the probe, the classifier AND cr_timeout_policy.py (rel + sha256, plan_pin_problems), checked at plan
     validation, at both GO gates, at execution admission (A6) and at the predecessor-chain acceptance. The
     historical plans/sampling_v2.json (89457cfa...) stays at its original path; the legacy bridge points there.
   - Stage records (s1-t15c-go-stage/1) bind the canonical roots, the code / plan / inventory / source-manifest
     identities, the operations, config ids and bounds and two free-text references (recorded, never authority).
     Stage A: only the two named writes, zero sampled jobs. Stage B: stage A's record sha256, the bridge / waiver /
     acceptance hashes, the allowlisted configs in order. create_go_stage is write-once (library only, no CLI).
   - The event ledger: any missing / malformed identity, unknown source or non-list input is UNCERTAIN (HALT); the
     keyless count is diagnostic only. An attempt id counts only when verified (guard.json == classification).
   - Admission also verifies each earlier import-invalid done item's diagnosis lineage end to end and the state /
     policy_result.json semantic binding; the continuation time check refuses invalid clocks.

Round 12D (continuation D; spec task-15cP3-r12D-spec.md + Codex agreement c711e172, amendments 1-6):
 * Successor plan plans/sampling_v2p3.json (P3_PLAN_SCHEMA, rebound from the frozen G1 plan v2p2 04985158... by
   build_sampling_v2p3.py): plan_pin_problems also requires predecessor_plan {path, sha256} to resolve to those bytes
   in the plan's own directory and the two plans to differ only in SUCCESSOR_PLAN_TOP / SUCCESSOR_PLAN_NESTED.
 * Successor GO G2 (s1-t15c-go-stage/2): ONE hash-bound adoption edge to G1 (tp.G2_ADOPTION), re-verified on disk
   at every gate (G1 stage A / B bytes and /1 shape without adoption, adopted bridge / waiver / acceptances, the
   trial report / state, the G1 plan). Stage A: only retain-policy-halt for s1_trial, zero sampled jobs. Stage B:
   only the 9 configs after (s1_journal, s1_locks, s1_trial), binding stage A, the edge, the retention bytes, the
   adopted bridge / waiver and all three s1-t15c-acceptance/2 hashes; re-verified again just before any work.
 * retain-policy-halt: the write-once s1_trial/policy_halt_retention.json (tp.RETAINED_POLICY_HALTS; no timeout
   event, no resolution / retry / resume / cap / new result), recomputed twice (read drift refuses). s1_trial is
   never run again (session refuses it; no stage B may list it).
 * Order: under G2, the G1 bridge / waiver pass only through the edge naming their exact sha256, their G1 /1
   acceptances are re-validated as predecessor evidence, and s1_trial passes as lineage retained_policy_halt with
   its loss facts (19 observed, 5 unrun ids, no calibration, no cap) in order.earlier.

CLI (by path, with the testenv interpreter and -B; no PYTHONPATH needed - the harness comes from --src-root, which
must not be inside a git tree; use a short --work-root, see the path budget):
    cr_calibrate.py session --src-root R --work-root W --config <module>[/<shard>] [--go-ref GO]
    cr_calibrate.py bridge-legacy --config s1_journal --go-ref GO        (stage A; work root from the table)
    cr_calibrate.py waive-halt --config s1_locks --go-ref GO --operator-ref REF      (stage A)
    cr_calibrate.py retain-policy-halt --config s1_trial --go-ref G2          (G2 stage A; r12D)
    cr_calibrate.py derive-cap --session-root S --config <module>[/<shard>]
"""
import argparse
import ast
import datetime as _dt
import hashlib
import importlib
import inspect
import json
import os
import re
import sys
import time
import tokenize
import warnings
from pathlib import Path

import cr_timeout_policy as tp                 # 15c-P3: the policy/2 module (pure validation + thin IO); no harness

LONG_PATHS_KEY = r"SYSTEM\CurrentControlSet\Control\FileSystem"
LONG_PATHS_VALUE = "LongPathsEnabled"

SCHEMA = "a3-t15ce-session/3"                 # 15c-P2: the external plan v2 + the import-invalid diagnosis
EVID_REL = "research/s1/s1_evidence/cr_a3"
MANIFEST_REL = "research/s1/s1_evidence/a3/t15c_prep_hashes.txt"
HARNESS_REL = "research/s1/s1_tests"
HARNESS_MODULES = ("cr_guard", "cr_reconcile", "cr_coord", "cr_launch", "cr_preflight")

# ---- 15c-P2 (Codex PROVENANCE_P_RULING + Claude amendments A1-A4) -----------------------------------------------
# 15c-P3: policy/2 (TIMEOUT_NONKILL, separately versioned). A policy/1 report keeps its meaning: it can pass the
# progression check only through the one hash-bound legacy bridge (tp.LEGACY_BRIDGES).
POLICY_VERSION = tp.POLICY_VERSION                    # "a3-t15cp2-policy/2"
TIMEOUT_POLICY = tp.TIMEOUT_POLICY                    # "timeout-nonkill/1"
COORD_ROOT = Path("C:/Users/gl450/.coordination/trading_app")
GO_DIR = "s1_t15c_policy2_go"                         # <COORD_ROOT>/<GO_DIR>/<go_ref>/stage_<A|B>.json
ACCEPT_DIR = "s1_t15c_policy2_acceptance"             # <COORD_ROOT>/<ACCEPT_DIR>/<go_ref>/<config tag>.json
GO_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
# fix round 3 (review R2, Plan binding): policy/2 sessions read a DISTINCTLY identified prospective plan
# (plans/sampling_v2p2.json) that also pins the timeout-policy module; the historically referenced plan
# (plans/sampling_v2.json, schema a3-t15cp2-sampling/2, sha256 89457cfa...) stays immutable at its original path.
PLAN_SCHEMA = "a3-t15cp2-sampling/2"
P2_PLAN_SCHEMA = "a3-t15cp3-sampling-v2p2/1"          # the G1 plan (executed history, 04985158..., never rewritten)
P2_PLAN_VERSION = "2p2"
# r12D (R1, amendment 1): the successor plan plans/sampling_v2p3.json, REBOUND from the frozen v2p2 by
# build_sampling_v2p3.py. It may differ from its predecessor ONLY in the allowlist below; everything else (config
# order, samples, eligibility, roots, inventories, measurement floor, budgets, probe) is the predecessor's.
P3_PLAN_SCHEMA = "a3-t15cp3-sampling-v2p3/1"
P3_PLAN_VERSION = "2p3"
SUCCESSOR_PLAN_TOP = ("schema", "plan_version", "status", "rebinder", "predecessor_plan")
SUCCESSOR_PLAN_NESTED = {"driver": ("sha256",), "timeout_policy": ("sha256",)}
_PLAN_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}\.json")
ALGORITHM_REVISION = "two-strata-midpoint/1"
CLASSIFIER_VERSION = "body-position/1"
PROBE_SCHEMA = "a3-t15cp2-probe/2"           # fix round 1: pre-import validation + amended A2 barrier
# fix round 1 (A2 as amended): protected data the probe may not even READ - (path, source rel, constant name). The
# paths restate the S1 constants; protected_paths() checks them against the src_root source by AST (never imports).
PROTECTED_PATHS = (
    ("C:/Users/gl450/.coordination/trading_app/mailbox.sqlite3", "research/s1/s1_common.py", "MAILBOX"),
    ("C:/Users/gl450/.coordination/trading_app/s1_receipt_hmac.key", "research/s1/s1_receipt.py", "HMAC_KEY"),
    ("C:/Users/gl450/trading_app/backend/trading.db", "research/s1/s1_checkpoint.py", "LIVE_DB"),
)
PROBE_SCOPE = ("probe context matches the selected import path / environment facts of the guard's pytest child "
               "(conftest sys.path prefix order, cwd, bound env); NOT identical pytest initialization (no pytest, "
               "plugins, conftest pytest_configure, fixtures or original test-module import order); the probe loads "
               "sqlite3, ctypes and ctypes.wintypes (and Cosmic Ray) before the target in both modes, so the set of "
               "modules present before the import differs from collection (fix round 4, m4)")
TOOLS_DIR = Path(__file__).resolve().parent
PLAN_PATH = TOOLS_DIR / "plans" / "sampling_v2p3.json"           # r12D: the successor plan (G2); v2p2 is G1's
G1_PLAN_PATH = TOOLS_DIR / "plans" / "sampling_v2p2.json"        # the G1 plan, executed history, never rewritten
LEGACY_PLAN_PATH = TOOLS_DIR / "plans" / "sampling_v2.json"      # the historical plan, never rewritten
PROBE_PATH = TOOLS_DIR / "cr_import_probe.py"
POLICY_MODULE_REL = "research/s1/cr_tools/cr_timeout_policy.py"
POLICY_MODULE_PATH = TOOLS_DIR / "cr_timeout_policy.py"
DISPOSITION = "import-invalid-candidate"
CANON_ERROR = "label:error/error:collection"
SAMPLE_SIZE = 24
# The reviewed harness's budgets, restated so the plan builder never imports the harness; session() refuses unless
# the bound harness has exactly these values (cr_coord.fence_s(), BUDGETS).
SESSION_LENGTH_S = 10800
ORIGINAL_FENCE_S = 405.0                      # cr_coord.fence_s(): 300 + 45 + 45 + 15
CLEANUP_RESERVE_S = 45
PROBE_DEADLINE_S = 60                         # each diagnosis child (cr_guard.run_contained deadline)
DIAG_IO_MARGIN_S = 15                         # per child: fresh copy, hashing, record I/O
MAX_DIAG_CHILDREN = 2                         # 1 unmutated control + 1 mutated import, no retries
CAP_MIN_MEASUREMENTS = 24                     # R1: = BUDGETS["batch_max"]; KEEP 24, ruled by Codex review 1270dc4e
PROBE_PREFIX = ("research/s1/s1_tests", "research/s1", ".")     # A1: conftest inserts + the child's cwd


def diagnosis_child_s() -> float:
    return float(PROBE_DEADLINE_S + CLEANUP_RESERVE_S + DIAG_IO_MARGIN_S)


def diagnosis_reserve_s() -> float:
    """P2: what both diagnosis children may cost at most (2 * (60 + 45 + 15) = 240 s)."""
    return MAX_DIAG_CHILDREN * diagnosis_child_s()


def admission_reservation_s() -> float:
    """P2: an ELIGIBLE item starts only with at least the original fence plus both children left (645 s)."""
    return ORIGINAL_FENCE_S + diagnosis_reserve_s()


def continuation_reserve_s() -> float:
    """15c-P3 (ruling c33b0e84/R3): a continuation batch starts only with the admission reservation plus one more
    original fence left (645 + 405 = 1050 s): a conservative operational constraint, NOT the harness's single-item
    fence and not an empirical guarantee."""
    return admission_reservation_s() + ORIGINAL_FENCE_S


def expected_bounds() -> dict:
    return {"session_length_s": SESSION_LENGTH_S, "original_fence_s": ORIGINAL_FENCE_S,
            "probe_child_deadline_s": PROBE_DEADLINE_S, "cleanup_reserve_s": CLEANUP_RESERVE_S,
            "diag_io_margin_s": DIAG_IO_MARGIN_S, "max_children_per_item": MAX_DIAG_CHILDREN,
            "diagnosis_reserve_s": diagnosis_reserve_s(), "admission_reservation_s": admission_reservation_s(),
            "non_eligible_fence_s": ORIGINAL_FENCE_S,
            # R1: derive-cap refuses below this many clean killed / survived measurements; ruled KEEP 24 (Codex
            # review 1270dc4e, no fallback). validate_plan still accepts an int in 1..SAMPLE_SIZE (unchanged)
            "cap_min_measurements": CAP_MIN_MEASUREMENTS,
            "rule": "admission = original fence + max_children * (child deadline + cleanup reserve + IO margin); "
                    "same parent session clock; a proposed reservation, not a measured timing guarantee"}

# bound by load_harness (never at import time)
cr_coord = cr_preflight = cr_guard = cr_reconcile = cr_launch = None


class HarnessRefused(RuntimeError):
    """A refusal before the --src-root harness (and so its CoordError) is bound."""


def _refuse(msg: str):
    raise (cr_coord.CoordError if cr_coord is not None else HarnessRefused)(msg)


def _errors() -> tuple:
    return (HarnessRefused,) + ((cr_coord.CoordError,) if cr_coord is not None else ())


def _sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


# ------------------------------------------------------------------------------------------------ preconditions
def _manifest_entries(src_root: Path) -> dict:
    m = Path(src_root) / MANIFEST_REL
    if not m.is_file():
        _refuse(f"{m}: no t15c_prep_hashes.txt manifest under the src_root: refused")
    out, bad = {}, []
    for ln in m.read_text(encoding="utf-8").splitlines():
        if not ln.strip():
            continue
        h, sep, rel = ln.partition("  ")
        rel = rel[1:] if rel.startswith("*") else rel
        if not sep or len(h) != 64 or not rel:
            bad.append(f"malformed line {ln[:80]!r}")
            continue
        out[rel] = h
    if bad or not out:
        _refuse(f"src_root t15c_prep_hashes.txt does not verify ({len(bad)} problems, e.g. {bad[:3]}): refused")
    return out


def verify_manifest(src_root: Path) -> dict:
    """sha256sum -c semantics on <src_root>/research/s1/s1_evidence/a3/t15c_prep_hashes.txt: every line
    '<64 hex>  <relpath>' must name an existing file with that sha256. Any malformed line, missing or differing file
    refuses."""
    entries = _manifest_entries(src_root)
    bad = []
    for rel, h in entries.items():
        p = Path(src_root) / rel
        if not p.is_file():
            bad.append(f"{rel}: missing")
        elif _sha(p) != h:
            bad.append(f"{rel}: FAILED")
    if bad:
        _refuse(f"src_root t15c_prep_hashes.txt does not verify ({len(bad)} problems, e.g. {bad[:3]}): refused")
    return {"path": MANIFEST_REL, "sha256": _sha(Path(src_root) / MANIFEST_REL), "entries": len(entries),
            "verified": True}


def git_checkout_of(path) -> Path | None:
    """The nearest directory, from ``path`` up to the drive root, that holds a .git file or directory (a git checkout
    or worktree), or None."""
    p = Path(path).resolve()
    for d in (p, *p.parents):
        if (d / ".git").exists():
            return d
    return None


def _refuse_git(src_root, marker, allow: bool) -> None:
    if marker is not None and not allow:
        _refuse(f"--src-root {src_root} is inside a git checkout or worktree ({marker / '.git'}): refused - run from "
                f"the retained archive extracted outside every git tree (review m1)")


def load_harness(src_root, *, fresh: bool, _test_harness_anywhere: bool = False,
                 _test_allow_git_src_root: bool = False) -> dict:
    """Bind cr_guard / cr_reconcile / cr_coord / cr_launch / cr_preflight. A src_root inside a git checkout or
    worktree is refused first (unless the test-only ``_test_allow_git_src_root``). ``fresh`` (the CLI): verify the
    src_root manifest, refuse if any of them is already imported, import them from <src_root>/research/s1/s1_tests
    (first on sys.path). Otherwise use the modules already imported (importing any missing one from the src_root).
    Either way, every module's file must carry the src_root manifest's sha256 for research/s1/s1_tests/<name>.py,
    and must BE the src_root's file unless ``_test_harness_anywhere`` (test-only; the CLI cannot pass it)."""
    global cr_coord, cr_preflight, cr_guard, cr_reconcile, cr_launch
    hdir = (Path(src_root) / HARNESS_REL).resolve()
    marker = git_checkout_of(src_root)
    if fresh:
        cr_coord = None                                   # refusals before the harness is bound are HarnessRefused
        _refuse_git(src_root, marker, _test_allow_git_src_root)
        verify_manifest(src_root)
        clash = sorted(m for m in HARNESS_MODULES if m in sys.modules)
        if clash:
            _refuse(f"harness module(s) {clash} are already imported; the driver imports the harness only from the "
                    f"--src-root ({hdir}): refused")
    added = str(hdir) not in sys.path and (fresh or any(m not in sys.modules for m in HARNESS_MODULES))
    if added:
        sys.path.insert(0, str(hdir))
    try:
        mods = {m: importlib.import_module(m) for m in HARNESS_MODULES}
    finally:
        if added and not fresh:                           # library use: leave sys.path as it was
            sys.path.remove(str(hdir))
    cr_coord, cr_preflight, cr_guard = mods["cr_coord"], mods["cr_preflight"], mods["cr_guard"]
    cr_reconcile, cr_launch = mods["cr_reconcile"], mods["cr_launch"]
    _refuse_git(src_root, marker, _test_allow_git_src_root)
    manifest = verify_manifest(src_root)
    entries = _manifest_entries(src_root)
    if tuple(sorted(cr_coord.HARNESS_FILES)) != tuple(sorted(f"{m}.py" for m in HARNESS_MODULES)):
        _refuse(f"the harness file set {cr_coord.HARNESS_FILES} is not the driver's {HARNESS_MODULES}: refused")
    if cr_preflight.EVID_REL != EVID_REL:
        _refuse(f"the harness evidence root {cr_preflight.EVID_REL} is not {EVID_REL}: refused")
    seen = {}
    for m, mod in mods.items():
        f = Path(mod.__file__).resolve()
        want = entries.get(f"{HARNESS_REL}/{m}.py")
        seen[m] = {"path": str(f), "sha256": _sha(f), "src_root": f.parent == hdir}
        if want is None or seen[m]["sha256"] != want:
            _refuse(f"harness module {m} ({f}) is not the bytes the --src-root's t15c_prep_hashes.txt approves: "
                    f"refused")
        if f.parent != hdir and not _test_harness_anywhere:
            _refuse(f"harness module {m} was imported from {f.parent}, not from the --src-root's {hdir}: run the "
                    f"driver by path (the CLI imports the harness from --src-root): refused")
    return {"dir": str(hdir), "modules": seen, "manifest": manifest,
            "pinned_to_src_root": all(v["src_root"] for v in seen.values()),
            "src_root_verified": {"realpath": str(Path(src_root).resolve()), "manifest_sha256": manifest["sha256"],
                                  "is_git_checkout": marker is not None,
                                  "git_marker": str(marker) if marker is not None else None}}


def _conf(src_root: Path, config: str) -> dict:
    rel = f"{EVID_REL}/{config.strip('/')}"
    module = config.strip("/").split("/")[0]
    hits = [c for c in cr_preflight.discover(src_root, modules=[module])
            if c["rel"] == rel and c["kind"] == "screening"]
    if len(hits) != 1:
        _refuse(f"{config} is not a screening config under {src_root}: only a screening config's calibration "
                f"session is driven here")
    return hits[0]


def _calibration(conf: dict) -> tuple:
    """The config's inventory (bound to its batch_plan.json, which stays unchanged at 30e72bb). 15c-P2: the
    calibration ids are NOT batch_plan.json's first 24 any more - they come from the external sampling plan v2
    (validate_plan), which session() checks against these same files."""
    d = conf["dir"]
    inv_p, plan = d / "inventory.json", json.loads((d / "batch_plan.json").read_text(encoding="utf-8"))
    inv = json.loads(inv_p.read_text(encoding="utf-8"))
    if plan.get("inventory_sha256") != _sha(inv_p):
        _refuse(f"{conf['rel']}: batch_plan.json is not bound to its inventory.json: refused")
    return inv_p, inv


def _shards(src_root: Path, module: str) -> tuple:
    specs = []
    for c in cr_preflight.discover(src_root, modules=[module]):
        if c["kind"] != "completion":
            continue
        cfg = cr_preflight.config_from_toml(c["dir"] / "cr.toml")
        specs.append({"name": c["dir"].name, "cfg": cfg, "copy_paths": cr_preflight.copy_paths_for(src_root, cfg),
                      "preflight_dir": c["dir"] / "preflight"})
    pool = Path(src_root) / EVID_REL / module / "completion" / "pool.json"
    if specs and not pool.is_file():
        _refuse(f"{module}: completion shards without pool.json: refused")
    if not specs and pool.exists():
        _refuse(f"{module}: pool.json without completion shards: refused")
    return specs, pool          # no specs: a whole-module selector (journal / locks / trial / stage), no completion


# ------------------------------------------------------------------- 15c-P2: strata, selection (sampling plan v2)
# Pure functions (no harness): the plan builder (build_sampling_v2.py) uses exactly these, and validate_plan
# recomputes the plan with them. Their source sha256 is bound into the plan (classifier.source_sha256).
def runtime_ranges(src: str) -> list:
    """Body-position classifier: every def's BODY (its first body statement's start to the def's end) and every
    lambda's body, as ((line, col), (end_line, end_col)) - inclusive."""
    out = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            b = n.body[0]
            out.append(((b.lineno, b.col_offset), (n.end_lineno, n.end_col_offset)))
        elif isinstance(n, ast.Lambda):
            b = n.body
            out.append(((b.lineno, b.col_offset), (b.end_lineno, b.end_col_offset)))
    return out


def stratum(start, ranges) -> str:
    """"runtime" iff the mutation START lies inside a def or lambda body; else "import" (import / definition time:
    module scope, class bodies, def headers, defaults, decorators, annotations)."""
    pos = (int(start[0]), int(start[1]))
    return "runtime" if any(a <= pos <= b for a, b in ranges) else "import"


def allocate(n_imp: int, n_tot: int, size: int = SAMPLE_SIZE) -> tuple:
    """(import, runtime) sample sizes: proportional nearest integer (size*N_import + N//2) // N, at least 1 per
    non-empty stratum (so at most size-1 for either when both are non-empty), bounded by stratum capacity; a pool of
    at most ``size`` is taken whole."""
    n_run = n_tot - n_imp
    if n_imp == 0:
        return 0, min(size, n_tot)
    if n_run == 0:
        return min(size, n_tot), 0
    k = (size * n_imp + n_tot // 2) // n_tot
    k = max(1, min(k, size - 1, n_imp))
    r = min(size - k, n_run)
    return min(n_imp, size - r), r


def midpoints(seq: list, n: int) -> list:
    """Midpoint quantiles: seq[floor((2j+1) N / (2n))] for j = 0..n-1 (integer floor, no randomness)."""
    big_n = len(seq)
    return [seq[(2 * j + 1) * big_n // (2 * n)] for j in range(n)] if n else []


def select_calibration(kept_ids: list, strata: dict, size: int = SAMPLE_SIZE) -> tuple:
    """(calibration batch in original kept order, eligible = its import-stratum ids, allocation)."""
    imp = [j for j in kept_ids if strata[j] == "import"]
    run = [j for j in kept_ids if strata[j] == "runtime"]
    ki, kr = allocate(len(imp), len(kept_ids), size)
    chosen = set(midpoints(imp, ki)) | set(midpoints(run, kr))
    batch = [j for j in kept_ids if j in chosen]
    return batch, [j for j in batch if strata[j] == "import"], {"import": ki, "runtime": kr}


def kept_order_key(item: dict) -> tuple:
    """cr_coord.order_items' key without a priority (restated for the builder; session() cross-checks it)."""
    return (str(item["module_path"]).replace("\\", "/"), tuple(item["start"]), tuple(item["end"]), item["operator"],
            item["occurrence"], item["job_id"])


def classifier_source_sha256() -> str:
    src = "".join(inspect.getsource(f) for f in (runtime_ranges, stratum, allocate, midpoints, select_calibration,
                                                 kept_order_key))
    return hashlib.sha256(src.encode("utf-8")).hexdigest()


def read_source(path) -> str:
    """Decoded like Cosmic Ray's read_python_source (tokenize.open: PEP 263 encoding, universal newlines)."""
    with tokenize.open(str(path)) as fh:
        return fh.read()


def render_record_list(records: dict) -> bytes:
    """The a3/t15c_preflight_records_sha256.txt format ('<sha256> *<rel>' per line, LF), in the plan's order."""
    return "".join(f"{h} *{rel}\n" for rel, h in records.items()).encode("utf-8")


def _json_sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj).encode("utf-8")).hexdigest()


def config_strata(src_root: Path, conf_rel: str) -> dict:
    """Recompute one config's plan entry from its files (AST parse only)."""
    d = Path(src_root) / EVID_REL / conf_rel
    inv_p, filt_p = d / "inventory.json", d / "inventory_filtered.json"
    inv = json.loads(inv_p.read_text(encoding="utf-8"))
    kept = json.loads(filt_p.read_text(encoding="utf-8"))["kept"]
    ids = [i["job_id"] for i in kept]
    src_p = Path(src_root) / inv["module_rel"]
    ranges = runtime_ranges(read_source(src_p))
    strata = {i["job_id"]: stratum(i["start"], ranges) for i in kept}
    batch, eligible, alloc = select_calibration(ids, strata)
    return {"config": conf_rel, "inventory_sha256": _sha(inv_p), "filtered_sha256": _sha(filt_p),
            "module_rel": inv["module_rel"], "source_sha256": _sha(src_p), "kept_count": len(ids),
            "kept_order_sha256": _json_sha(ids),
            "kept_sorted_like_order_items": ids == [i["job_id"] for i in sorted(kept, key=kept_order_key)],
            "strata": {s: {"count": sum(1 for j in ids if strata[j] == s), "allocation": alloc[s]}
                       for s in ("import", "runtime")},
            "calibration_batch": batch, "eligible": eligible,
            "preflight": {p.relative_to(src_root).as_posix(): _sha(p) for p in sorted((d / "preflight").glob("*.json"))}}


def _plan_refuse(path, what: str):
    _refuse(f"sampling plan {path}: {what}: refused")


def _policy_module_sha() -> str:
    """The sha256 of the timeout-policy module this driver imported (ONE source for every boundary)."""
    return _sha(tp.__file__)


def policy_module_pin() -> dict:
    """Fix round 3 (Plan binding): what the policy/2 plan pins for cr_timeout_policy.py."""
    return {"rel": POLICY_MODULE_REL, "sha256": _policy_module_sha(), "version": TIMEOUT_POLICY,
            "policy_version": POLICY_VERSION}


def successor_diff_problems(new, old) -> list:
    """r12D (R1, amendment 1): the successor plan may differ from its predecessor ONLY in SUCCESSOR_PLAN_TOP and the
    nested SUCCESSOR_PLAN_NESTED keys; the predecessor must itself be a v2p2 plan (one hop, no chain)."""
    if not isinstance(new, dict) or not isinstance(old, dict):
        return ["the successor / predecessor plan is not a record"]
    out = []
    if old.get("schema") != P2_PLAN_SCHEMA or old.get("plan_version") != P2_PLAN_VERSION or "predecessor_plan" in old:
        out.append(f"the predecessor plan is not a {P2_PLAN_SCHEMA} plan (one hop)")
    for k in sorted(set(new) | set(old), key=str):
        if k in SUCCESSOR_PLAN_TOP:
            continue
        a, b = new.get(k), old.get(k)
        if k in SUCCESSOR_PLAN_NESTED:
            if not isinstance(a, dict) or not isinstance(b, dict):
                out.append(f"the successor plan changes {k}")
                continue
            a = {x: y for x, y in a.items() if x not in SUCCESSOR_PLAN_NESTED[k]}
            b = {x: y for x, y in b.items() if x not in SUCCESSOR_PLAN_NESTED[k]}
        if k not in new or k not in old or not tp._same(a, b):
            out.append(f"the successor plan changes {k} (only {list(SUCCESSOR_PLAN_TOP)} and "
                       f"{ {n: list(v) for n, v in SUCCESSOR_PLAN_NESTED.items()} } may differ)")
    return out


def _predecessor_plan_problems(plan: dict, plan_path) -> list:
    """r12D (R1): predecessor_plan is exactly {path, sha256}; path is a bare file name resolved in the plan's own
    directory (no separator, no escape); its bytes hash to the recorded sha256 and the plans differ only in the
    allowlist. Which predecessor (the G1 plan 04985158...) is bound at every G2 gate (go_stage2_problems)."""
    pp = plan.get("predecessor_plan")
    if not isinstance(pp, dict) or set(pp) != {"path", "sha256"} or not isinstance(pp.get("path"), str) or \
            not _PLAN_NAME.fullmatch(pp["path"]) or not isinstance(pp.get("sha256"), str) or \
            not tp.HEX64.fullmatch(pp["sha256"]):
        return [f"predecessor_plan {pp!r} is not exactly {{path: a sibling plan file name, sha256}}"]
    base = (Path(plan_path).resolve().parent if plan_path is not None else PLAN_PATH.resolve().parent)
    f = base / pp["path"]
    if f.resolve().parent != base or not f.is_file():
        return [f"predecessor_plan path {pp['path']!r} is not a file in the plan's directory {base}"]
    raw = f.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pp["sha256"]:
        return [f"the predecessor plan {f} is not the recorded bytes {pp['sha256']}"]
    try:
        old = tp.strict_loads(raw)
    except tp.StrictJSONError as exc:
        return [f"the predecessor plan {f} is not strict JSON: {exc}"]
    return successor_diff_problems(plan, old)


def plan_pin_problems(plan, plan_path=None, *, successor: bool = True) -> list:
    """Fix round 3 (review R2, Plan binding): the policy/2 plan identity and its code pins - driver, import probe,
    AST classifier AND the timeout-policy module (path + sha256) - against the bytes this process runs. Checked at
    plan validation, at both GO gates, at execution admission and at the predecessor-chain acceptance. r12D: the
    successor identity (P3_PLAN_SCHEMA / P3_PLAN_VERSION) and its predecessor_plan (``plan_path`` locates the plan's
    directory; default PLAN_PATH's). validate_plan passes ``successor=False`` and checks the predecessor diff LAST,
    after its own recomputation (so a binding mismatch is reported by its specific check first)."""
    if not isinstance(plan, dict):
        return ["the plan is not a record"]
    out = []
    if plan.get("schema") != P3_PLAN_SCHEMA or plan.get("plan_version") != P3_PLAN_VERSION:
        out.append(f"schema is not {P3_PLAN_SCHEMA} version {P3_PLAN_VERSION} (the successor plan identity)")
    drv = plan.get("driver") if isinstance(plan.get("driver"), dict) else {}
    if drv.get("sha256") != _sha(__file__):
        out.append("it binds another driver (driver sha256)")
    if drv.get("policy_version") != POLICY_VERSION or drv.get("schema") != SCHEMA:
        out.append(f"driver policy version / report schema is not {POLICY_VERSION} / {SCHEMA}")
    prb = plan.get("probe") if isinstance(plan.get("probe"), dict) else {}
    if not PROBE_PATH.is_file() or prb.get("sha256") != _sha(PROBE_PATH) or prb.get("schema") != PROBE_SCHEMA:
        out.append("it binds another import probe (probe sha256 / schema)")
    cls = plan.get("classifier") if isinstance(plan.get("classifier"), dict) else {}
    if cls.get("version") != CLASSIFIER_VERSION or cls.get("source_sha256") != classifier_source_sha256():
        out.append("the AST classifier version / source sha256 differs")
    if Path(tp.__file__).resolve() != POLICY_MODULE_PATH.resolve():
        out.append(f"the loaded timeout policy module {tp.__file__} is not {POLICY_MODULE_PATH}")
    if not tp._same(plan.get("timeout_policy"), policy_module_pin()):
        out.append("it binds another timeout policy module (timeout_policy rel / sha256 / version)")
    if successor:
        out += _successor_pin_problems(plan, plan_path)
    return out


def _successor_pin_problems(plan: dict, plan_path) -> list:
    try:
        return _predecessor_plan_problems(plan, plan_path)
    except (OSError, ValueError) as exc:
        return [f"the predecessor plan cannot be checked: {type(exc).__name__}: {exc}"]


def validate_plan(plan_path, src_root, config_id: str) -> tuple:
    """15c-P2: load the EXTERNAL sampling plan and refuse on any hash / binding mismatch (Codex ruling, plan-v2
    binding fields). Fix round 3: the policy/2 plan identity (P2_PLAN_SCHEMA / P2_PLAN_VERSION) and plan_pin_problems -
    driver, probe, classifier and the timeout-policy module. Returns (plan, its config entry, summary)."""
    p = Path(plan_path)
    if not p.is_file():
        _plan_refuse(p, "missing")
    raw = p.read_bytes()
    try:
        plan = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        _plan_refuse(p, f"unreadable ({exc})")
    if not isinstance(plan, dict) or plan.get("schema") != P3_PLAN_SCHEMA or plan.get("plan_version") != P3_PLAN_VERSION:
        _plan_refuse(p, f"schema is not {P3_PLAN_SCHEMA} version {P3_PLAN_VERSION}")
    if plan.get("algorithm_revision") != ALGORITHM_REVISION:
        _plan_refuse(p, f"algorithm revision is not {ALGORITHM_REVISION} (schema)")
    pins = plan_pin_problems(plan, p, successor=False)
    if pins:
        _plan_refuse(p, "; ".join(pins))
    bounds = dict(plan.get("bounds") or {})
    cmin = bounds.pop("cap_min_measurements", None)
    if type(cmin) is not int or not 1 <= cmin <= SAMPLE_SIZE:
        _plan_refuse(p, f"bounds: cap_min_measurements {cmin!r} is not an int in 1..{SAMPLE_SIZE}")
    if bounds != {k: v for k, v in expected_bounds().items() if k != "cap_min_measurements"}:
        _plan_refuse(p, f"bounds differ from the driver's {expected_bounds()}")
    src = plan.get("source") or {}
    man = src.get("manifest") or {}
    mp = Path(src_root) / MANIFEST_REL
    if man.get("sha256") != _sha(mp) or man.get("entries") != len(_manifest_entries(src_root)):
        _plan_refuse(p, "the source manifest sha256 / entry count differs from the src_root's")
    pre = src.get("preflight_records") or {}
    recs = pre.get("records")
    if not isinstance(recs, dict) or not recs or pre.get("count") != len(recs):
        _plan_refuse(p, "no pre-flight record set")
    bad = [r for r, h in recs.items() if not (Path(src_root) / r).is_file() or _sha(Path(src_root) / r) != h]
    if bad:
        _plan_refuse(p, f"pre-flight record(s) {bad[:3]} differ from the src_root's")
    if hashlib.sha256(render_record_list(recs)).hexdigest() != pre.get("list_sha256"):
        _plan_refuse(p, "the pre-flight record list sha256 does not match its records")
    pred = plan.get("predecessor") or {}
    files = pred.get("files")
    if (not pred.get("root") or not isinstance(files, dict) or not files or not pred.get("first_job")
            or not str(pred.get("disposition") or "").strip()):
        _plan_refuse(p, "no predecessor halt root / files / first job / no-reuse disposition")
    for rel, h in files.items():
        f = Path(pred["root"]) / rel
        if not f.is_file() or _sha(f) != h:
            _plan_refuse(p, f"predecessor file {rel} is not the recorded bytes")
    if not str(plan.get("planned_root") or "").strip():
        _plan_refuse(p, "no planned (fresh) root")
    configs = plan.get("configs")
    entries = [c for c in (configs or []) if isinstance(c, dict) and c.get("config") == config_id]
    if len(entries) != 1:
        _plan_refuse(p, f"config {config_id} is not in it exactly once")
    scope = plan.get("scope") or {}
    if (scope.get("all_in_scope") is not True or scope.get("configs") != len(configs)
            or scope.get("universe_kept_total") != sum(int(c.get("kept_count") or 0) for c in configs)):
        _plan_refuse(p, "the universe (all kept candidates in scope) does not add up")
    if plan.get("eligible_total") != sum(len(c.get("eligible") or []) for c in configs) or \
            plan.get("diagnostic_children_ceiling") != MAX_DIAG_CHILDREN * plan.get("eligible_total", -1):
        _plan_refuse(p, "the eligible total / diagnostic children ceiling does not add up")
    entry = entries[0]
    cur = config_strata(src_root, config_id)
    for k, what in (("inventory_sha256", "inventory.json"), ("filtered_sha256", "inventory_filtered.json"),
                    ("module_rel", "inventory module"), ("source_sha256", "source module"),
                    ("kept_count", "kept universe"), ("kept_order_sha256", "kept order")):
        if entry.get(k) != cur[k]:
            _plan_refuse(p, f"{config_id}: {what} ({k}) differs from the src_root's")
    order_ids = [i["job_id"] for i in cr_coord.order_items(json.loads(
        (Path(src_root) / EVID_REL / config_id / "inventory_filtered.json").read_text(encoding="utf-8"))["kept"])]
    if _json_sha(order_ids) != entry["kept_order_sha256"] or not cur["kept_sorted_like_order_items"]:
        _plan_refuse(p, f"{config_id}: the kept order is not cr_coord.order_items'")
    if entry.get("strata") != cur["strata"]:
        _plan_refuse(p, f"{config_id}: strata counts / allocations differ from the recomputed {cur['strata']}")
    if entry.get("calibration_batch") != cur["calibration_batch"]:
        _plan_refuse(p, f"{config_id}: the calibration batch is not the two-strata midpoint selection")
    if entry.get("eligible") != cur["eligible"]:
        _plan_refuse(p, f"{config_id}: the eligible ids are not the batch's import-stratum ids")
    if entry.get("preflight") != cur["preflight"] or any(recs.get(r) != h for r, h in cur["preflight"].items()):
        _plan_refuse(p, f"{config_id}: its pre-flight records are not the plan's pre-flight record set")
    succ = _successor_pin_problems(plan, p)                     # r12D (R1): the allowlisted diff, checked last
    if succ:
        _plan_refuse(p, "; ".join(succ))
    summary = {"path": str(p.resolve()), "sha256": hashlib.sha256(raw).hexdigest(), "schema": P3_PLAN_SCHEMA,
               "plan_version": P3_PLAN_VERSION, "timeout_policy": dict(plan["timeout_policy"]), "config": config_id,
               "predecessor_plan": plan.get("predecessor_plan"),
               "calibration_batch": entry["calibration_batch"], "eligible": entry["eligible"],
               "strata": entry["strata"], "planned_root": plan["planned_root"],
               "predecessor_root": pred["root"], "eligible_total": plan["eligible_total"]}
    return plan, entry, summary


def _check_roots(plan: dict, summary: dict, work_root: Path) -> None:
    """The planned fresh root only; never the predecessor halt root, its campaign root, or anything around them."""
    wr = Path(work_root).resolve()
    pr = Path(plan["predecessor"]["root"]).resolve()
    if wr == pr or wr == pr.parent or pr.is_relative_to(wr) or wr.is_relative_to(pr):
        _plan_refuse(summary["path"], f"work root {wr} would reuse the predecessor halt root {pr} (no-reuse "
                                      f"disposition)")
    if wr != Path(plan["planned_root"]).resolve():
        _plan_refuse(summary["path"], f"work root {wr} is not the plan's planned root {plan['planned_root']}")


def _check_harness_budgets() -> None:
    b = cr_coord.BUDGETS
    if (cr_coord.fence_s() != ORIGINAL_FENCE_S or b["cleanup_reserve_s"] != CLEANUP_RESERVE_S
            or b["session_length_s"] != SESSION_LENGTH_S):
        _refuse(f"the harness budgets (fence {cr_coord.fence_s()}, cleanup {b['cleanup_reserve_s']}, session "
                f"{b['session_length_s']}) are not the ones this driver's P2 reservation was computed from: refused")


def protected_paths(src_root) -> dict:
    """Fix round 1 (A2): the protected paths handed to every probe child. Where the src_root holds the S1 module that
    defines a constant, its module-level ``NAME = Path("...")`` (AST only) must equal the restated path, else
    refused."""
    verified = {}
    for path, rel, name in PROTECTED_PATHS:
        f = Path(src_root) / rel
        if not f.is_file():
            continue
        found = []
        for n in ast.parse(f.read_text(encoding="utf-8")).body:
            if (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                    and n.targets[0].id == name):
                v = n.value
                if (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "Path"
                        and len(v.args) == 1 and isinstance(v.args[0], ast.Constant)):
                    found.append(str(v.args[0].value))
                else:
                    found.append(None)
        if found != [path]:
            _refuse(f"protected path {name} in {rel} is {found}, not the driver's {path}: refused")
        verified[name] = True
    return {"paths": [p for p, _, _ in PROTECTED_PATHS], "verified_from_source": verified}


def cap_measurement_check(state: dict) -> str | None:
    """P5: no cap is derived from import errors alone. Import-invalid candidates are NOT measurements (fix round 2,
    review M6); every other item must be a clean killed / survived measurement, and there must be at least one."""
    labels = (state or {}).get("labels") or {}
    excluded = set(import_invalid_ids(state))
    measured = {j: v for j, v in labels.items() if j not in excluded}
    if not any(v in ("killed", "survived") for v in measured.values()):
        return "no clean killed / survived measurement: a cap is never derived from import errors alone"
    bad = sorted(j for j, v in measured.items() if v not in ("killed", "survived"))
    if bad:
        return f"non-clean measurement(s) {bad[:3]}"
    return None


def import_invalid_ids(state: dict) -> list:
    """The batch ids the session recorded as driver_disposition import-invalid-candidate (NONKILL)."""
    res = (state or {}).get("results") or {}
    return [j for j in ((state or {}).get("batch") or list(res)) if
            isinstance(res.get(j), dict) and res[j].get("driver_disposition") == DISPOSITION]


# ------------------------------------------------------------------- 15c-P2: lexical context, localization, gate
def _contains(n, pos) -> bool | None:
    if getattr(n, "lineno", None) is None or getattr(n, "end_lineno", None) is None:
        return None                                       # no position (arguments, comprehension ...): transparent
    return (n.lineno, n.col_offset) <= pos <= (n.end_lineno, n.end_col_offset)


def _search(node, pos, scope):
    for ch in ast.iter_child_nodes(node):
        for d in getattr(ch, "decorator_list", None) or ():
            if _contains(d, pos):                           # decorators sit before the def / class line
                return _in(d, pos, scope)
        c = _contains(ch, pos)
        if c is True:
            return _in(ch, pos, scope)
        if c is None:
            r = _search(ch, pos, scope)
            if r is not None:
                return r
    return None


def _in(n, pos, scope):
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if (n.body[0].lineno, n.body[0].col_offset) <= pos:
            return {"kind": "runtime"}
        return _search(n, pos, scope) or scope             # header: defaults / annotations in the ENCLOSING scope
    if isinstance(n, ast.Lambda):
        if _contains(n.body, pos):
            return {"kind": "runtime"}
        return _search(n, pos, scope) or scope
    if isinstance(n, ast.ClassDef):
        if (n.body[0].lineno, n.body[0].col_offset) <= pos:
            q = n.name if scope["kind"] == "module" else f"{scope['qualname']}.{n.name}"
            new = {"kind": "class", "qualname": q,
                   "firstlineno": min([d.lineno for d in n.decorator_list] + [n.lineno])}
            return _search(n, pos, new) or new
        return _search(n, pos, scope) or scope             # bases / keywords / decorators: the enclosing scope
    if isinstance(n, ast.GeneratorExp):
        first = n.generators[0].iter
        if _contains(first, pos):
            return _in(first, pos, scope)
        return {"kind": "generator"}                       # its own <genexpr> frame: never a passing context
    return _search(n, pos, scope) or scope


def mutation_context(src: str, start) -> dict:
    """The scope that EXECUTES the mutation site, from the actual AST: module, an exact class body (qualname and the
    class code's first line, decorators included), runtime (a def / lambda body) or generator. A def default,
    decorator or annotation executes in the ENCLOSING scope."""
    pos = (int(start[0]), int(start[1]))
    module = {"kind": "module", "qualname": "<module>", "firstlineno": 1}
    return _search(ast.parse(src), pos, module) or module


_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$")


def split_lines(text: str) -> list:
    """Lines with their endings, split ONLY on \\r\\n, \\r and \\n - Python's tokenizer / co_positions line model
    (review M3: str.splitlines also splits on \\x0b \\x0c \\x1c-\\x1e \\x85 \\u2028 \\u2029)."""
    return _LINE.findall(text)


def localize(pre: str, post: str, start, end) -> tuple:
    """One mutation, localized: the only change between the decoded pre and post sources lies inside the item's
    span [start, end) (single line) and adds no line. Returns (ok, info) - info["post_span"] is the span in the
    mutated source."""
    if pre == post:
        return False, {"why": "unchanged: no mutation installed"}
    lines = split_lines(pre)                                  # review M3: Python's line model
    (sl, sc), (el, ec) = (int(start[0]), int(start[1])), (int(end[0]), int(end[1]))
    if sl != el or not 1 <= sl <= len(lines) or not 0 <= sc < ec <= len(lines[sl - 1].rstrip("\r\n")):
        return False, {"why": f"span_invalid: {start}-{end}"}
    base = sum(len(x) for x in lines[:sl - 1])
    a, b = base + sc, base + ec
    n = min(len(pre), len(post))
    p = 0
    while p < n and pre[p] == post[p]:
        p += 1
    s = 0
    while s < n - p and pre[-1 - s] == post[-1 - s]:
        s += 1
    pre_end, post_end = len(pre) - s, len(post) - s
    info = {"pre_change": [p, pre_end], "pre_text": pre[p:pre_end], "post_text": post[p:post_end],
            "allowed": [a, b]}
    if not (a <= p and pre_end <= b):
        return False, dict(info, why="not_localized: the change is not inside the item's span (multiple, "
                                     "reformatted or unexplained change)")
    if any(c in info["post_text"] + info["pre_text"] for c in "\r\n"):
        return False, dict(info, why="newline: the change adds or removes a line")
    delta = len(post) - len(pre)
    if ec + delta <= sc:
        return False, dict(info, why="span_invalid: empty mutated span")
    return True, dict(info, post_span=[[sl, sc], [el, ec + delta]])


def _char_col(line_text: str, byte_col) -> int | None:
    """co_positions columns are UTF-8 byte offsets; spans are character columns."""
    if type(byte_col) is not int or byte_col < 0:
        return None
    raw = line_text.encode("utf-8")
    if byte_col > len(raw):
        return None
    try:
        return len(raw[:byte_col].decode("utf-8"))
    except UnicodeDecodeError:
        return None


_SYNTAX = ("SyntaxError", "IndentationError", "TabError")


def exception_name(exc: dict) -> str:
    return exc.get("qualname") if exc.get("module") == "builtins" else f"{exc.get('module')}.{exc.get('qualname')}"


def gate(rec, *, module_rel: str, pre_text: str, post_text: str, post_sha: str, start, end,
         collect_names, rendered_origins=None, copy_root=None) -> tuple:
    """P3: the structural gate on the mutated probe record. (True, info) only when the INNERMOST frame is the
    target file at the mutation site's actual lexical context, its instruction span overlaps the mutated span, every
    frame from the first target frame on is the target, no barrier refused anything and the original collection
    errors name the same exception class. Fix round 5 (X27): it re-applies qualify's secondary rendered-trace veto -
    one parsed origin per original collection error, each in the target at a line inside the span with the probe's
    exception class; missing / malformed origins HALT. Fail closed everywhere. r12: a builtins SyntaxError /
    IndentationError / TabError takes _syntax_gate instead of the frame checks; ``copy_root`` is the driver's own
    mutated copy root (<dg>/m) that the probe's syntax.filename must name."""
    info: dict = {}

    def no(code, detail=""):
        info["why"] = f"{code}: {detail}" if detail else code
        return False, info
    if not isinstance(rec, dict):
        return no("record_malformed")
    fr = (rec.get("exception") or {}).get("frames") if isinstance(rec.get("exception"), dict) else None
    info["frames_tail"] = fr[-3:] if isinstance(fr, list) else None
    bar = rec.get("barrier") or {}
    if bar.get("installed") is not True:
        return no("barrier_not_installed")
    if bar.get("refusals"):
        return no("barrier_refusal", json.dumps(bar["refusals"])[:300])
    exc = rec.get("exception")
    if rec.get("imported") is not False or not isinstance(exc, dict):
        return no("imported_clean", "the re-applied mutant raised nothing at import")
    frames = exc.get("frames")
    if not isinstance(frames, list) or not frames or not all(isinstance(f, dict) for f in frames):
        return no("frames_missing")
    info["exception"] = exception_name(exc)
    info["frames_tail"] = frames[-3:]
    if exc.get("module") == "builtins" and exc.get("qualname") in _SYNTAX:
        return _syntax_gate(rec, exc, frames, info, no, module_rel=module_rel, pre_text=pre_text,
                            post_text=post_text, post_sha=post_sha, start=start, end=end,
                            collect_names=collect_names, rendered_origins=rendered_origins, copy_root=copy_root)
    inner = frames[-1]
    info["innermost"] = {k: inner.get(k) for k in ("rel", "co_name", "co_qualname", "co_firstlineno", "co_flags",
                                                   "position", "positions_agree")}
    if inner.get("rel") != module_rel:
        return no("innermost_not_target", f"{inner.get('rel') or inner.get('filename')} {inner.get('co_qualname')}")
    first = next(i for i, f in enumerate(frames) if f.get("rel") == module_rel)
    if any(f.get("rel") != module_rel for f in frames[first:]):
        return no("dependency_frame", "a non-target frame between the target and the innermost frame")
    if inner.get("file_sha256") != post_sha:
        return no("file_sha_mismatch", "the innermost frame's file is not the mutated source")
    ctx = mutation_context(pre_text, start)
    info["context"] = ctx
    flags = inner.get("co_flags")
    if type(flags) is not int or flags & 0x3:
        return no("context_mismatch", "an optimized / new-locals (function) frame is never module or class code")
    if ctx["kind"] == "module":
        ok = inner.get("co_name") == "<module>" and inner.get("co_qualname") == "<module>"
    elif ctx["kind"] == "class":
        ok = (inner.get("co_qualname") == ctx["qualname"] and inner.get("co_name") == ctx["qualname"].split(".")[-1]
              and inner.get("co_firstlineno") == ctx["firstlineno"])
    else:
        ok = False
    if not ok:
        return no("context_mismatch", f"site context {ctx}, frame {inner.get('co_qualname')}")
    pos = inner.get("position")
    if (not isinstance(pos, list) or len(pos) != 4 or any(type(v) is not int for v in pos)
            or inner.get("positions_agree") is not True):
        return no("position_invalid", f"{pos} (agree={inner.get('positions_agree')})")
    lines = [x.rstrip("\r\n") for x in split_lines(post_text)]       # review M3: Python's line model
    ln, eln, bc, ebc = pos
    if not (1 <= ln <= eln <= len(lines)):
        return no("position_invalid", f"lines {ln}-{eln} out of range")
    c0, c1 = _char_col(lines[ln - 1], bc), _char_col(lines[eln - 1], ebc)
    if c0 is None or c1 is None or (ln, c0) >= (eln, c1):
        return no("position_invalid", f"columns {bc}-{ebc} out of range")
    ok_loc, loc = localize(pre_text, post_text, start, end)
    if not ok_loc:
        return no(loc["why"].split(":")[0], loc["why"])
    (ml, mc0), (_, mc1) = loc["post_span"]
    info["frame_span"], info["mutation_span"] = [[ln, c0], [eln, c1]], loc["post_span"]
    info["overlap"] = (ln, c0) < (ml, mc1) and (ml, mc0) < (eln, c1)
    if not info["overlap"]:
        return no("no_overlap", f"frame {info['frame_span']} vs mutation {loc['post_span']}")
    bad = _names_origins_veto(info, collect_names, rendered_origins, module_rel, start, end)
    if bad:
        return no(*bad)
    info["reasons"] = ["barriers installed, no refusal", "imported: False (exception at import)",
                       f"innermost frame is the target ({module_rel})", "no dependency frame after the target",
                       "innermost file sha256 == mutated source", f"lexical context {ctx} matches the frame code",
                       "positions valid (positions_agree is a consistency re-read of co_positions, not an "
                       "independent check; the tb_lasti // 2 mapping is verified by the toy tests)",
                       "frame span overlaps the mutated span",
                       f"original collection errors all name {info['exception']} (secondary text consistency)",
                       f"{VETO_NOTE}; origins {info['rendered_origins']}"]
    return True, info


def _names_origins_veto(info: dict, collect_names, rendered_origins, module_rel: str, start, end) -> tuple | None:
    """The collection-class consistency + fix round 5 (X27) rendered-origin veto, shared by the frame path and the
    r12 syntax path (unchanged checks). None when it passes (info["rendered_origins"] set), else (code, detail)."""
    names = list(collect_names or [])
    if not names or any(n != info["exception"] for n in names):
        return "collection_errors_inconsistent", f"original {names} vs probe {info['exception']}"
    origins = rendered_origins                             # fix round 5 (X27): the veto, re-applied here
    if not isinstance(origins, list) or not origins or len(origins) != len(names):
        return "rendered_veto", (f"{len(origins) if isinstance(origins, list) else None} parsed origins for "
                                 f"{len(names)} collection errors")
    target = _rel_norm(module_rel)
    for o in origins:
        line = o.get("line") if isinstance(o, dict) else None
        if (not isinstance(o, dict) or o.get("file") != target or type(line) is not int
                or not int(start[0]) <= line <= int(end[0]) or o.get("e_name") != info["exception"]):
            return "rendered_veto", f"origin {o!r} is not the target span with {info['exception']}"
    info["rendered_origins"] = [[o["file"], o["line"]] for o in origins]
    return None


# r12 (rule A, Codex ruling s1_p3_r12_design_codex_ruling.md) - paths and the coordinate contract.
#
# PATHS. A Windows drive-absolute path only: `X:\seg\seg...`, backslash separators, no forward slash, no '"', ':' after
# the drive, '*', '?', '<', '>', '|' or control character (so no \\?\ / UNC / device forms), no empty, '.' or '..'
# segment, no segment ending in ' ' or '.' (Windows would trim it and alias another name). Two paths are the same file
# only if they are textually equal after os.path.normcase (case folding). Nothing is resolved or rewritten to pass.
#
# COORDINATES (one convention, no conversion fallback; anything else HALTS):
# - lines are 1-based, in Python's line model (split_lines: \r\n, \r, \n), on the DECODED source; the driver's
#   post_text is read_source() (universal newlines), so a CRLF file and its LF text have the same line numbers;
# - a mutation span is [start, end) in ZERO-based, half-open CHARACTER columns (Cosmic Ray / parso positions);
# - SyntaxError.offset / end_offset are ONE-based CHARACTER columns on this interpreter for both compile(str) and the
#   import of the file's bytes (read-only check 2026-12-03, testenv python: a CRLF file `x = "éé"; def f(a, -, b): pass`
#   gave lineno 1 / offset 11 / end_offset 14 from compile(str), compile(bytes) AND importlib.import_module - a byte
#   offset would be 13); so the error columns are [offset - 1, end_offset - 1) in the same units as the span;
# - supported compiler coordinate shapes (exact, on this interpreter): end_lineno == lineno and end_offset > offset
#   (a column range, e.g. SyntaxError 'invalid syntax'), or end_lineno == lineno and end_offset in (0, -1) - CPython's
#   no-end-column values for tokenizer errors (observed: IndentationError 'unexpected indent' -1, TabError 0) - read
#   as the single column [offset - 1, offset); 1 <= offset <= len(line) + 1. Every other shape is unsupported: HALT;
# - the probe's syntax.lineno and syntax.offset (and end_lineno / end_offset if the record carries them) must EQUAL the
#   driver's own compile() result - never converted, never approximated.
_WIN_ABS = re.compile(r'^[A-Za-z]:\\[^"/:*?<>|\x00-\x1f]+$')
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_NO_END_COLUMN = (0, -1)


def _well_formed(path) -> bool:
    """r12: a Windows drive-absolute path in the one admitted form (see PATHS above). Never raises."""
    if not isinstance(path, str) or not _WIN_ABS.match(path):
        return False
    segs = path[3:].split("\\")
    return all(s and s not in (".", "..") and not s.endswith((" ", ".")) for s in segs)


def _same_file(path, root, module_rel) -> bool:
    """r12: True only when ``path`` is exactly <root>\\<module_rel> - both well formed, equal after os.path.normcase.
    No suffix / basename matching, no normalisation that could alias another file. Never raises."""
    try:
        if not isinstance(root, str) or not isinstance(module_rel, str) or not _rel_norm(module_rel):
            return False
        rel = _rel_norm(module_rel)
        if any(s in ("", ".", "..") for s in rel.split("/")):
            return False
        expected = root.rstrip("\\") + "\\" + rel.replace("/", "\\")
        return (_well_formed(path) and _well_formed(expected)
                and os.path.normcase(path) == os.path.normcase(expected))
    except Exception:                                      # noqa: BLE001 - fail closed, never raise
        return False


def job_copy_root(job_dir, job_id) -> str | None:
    """r12: the original job's copy root, <session root>/copies/<job> (cr_coord.run_batch: copies and jobs are siblings
    under the session root), derived from the job dir <session root>/jobs/<job>. None unless job_dir names exactly that
    job (one safe path segment) under a 'jobs' dir."""
    try:
        p = Path(job_dir)
        if (not isinstance(job_id, str) or not _SAFE_SEGMENT.match(job_id) or p.name != job_id
                or p.parent.name != "jobs"):
            return None
        return str(p.parent.parent / "copies" / job_id)
    except Exception:                                      # noqa: BLE001 - fail closed
        return None


def _probe_file_problem(filename, copy_root, module_rel: str, post_sha: str) -> str | None:
    """r12: None only when the probe's syntax.filename is EXACTLY the contained target file of the DRIVER's own mutated
    copy (``copy_root`` = <dg>/m, passed by Diagnoser - never the record's self-reported scratch_roots): textually
    <realpath(copy_root)>\\<module_rel> (the probe imports through realpath'd sys.path entries); realpath(filename) is
    filename itself (no symlink / junction anywhere on it) and inside realpath(copy_root); a regular file whose sha256
    is post_sha (the mutated bytes the driver hashed). Never raises."""
    try:
        if not isinstance(copy_root, str) or not copy_root:
            return "the driver's mutated copy root was not passed to the gate"
        root = os.path.realpath(copy_root)
        if not _same_file(filename, root, module_rel):
            return f"{str(filename)[:200]!r} is not <{root}>\\{module_rel}"
        real = os.path.realpath(filename)
        if os.path.normcase(real) != os.path.normcase(filename):
            return f"{filename!r} resolves elsewhere ({real!r}): a symlink / junction"
        if os.path.commonpath([os.path.normcase(real), os.path.normcase(root)]) != os.path.normcase(root):
            return "the file escapes the copy root"
        if not os.path.isfile(real) or os.path.islink(real):
            return "not a regular file"
        if _sha(real) != post_sha:
            return "the file's sha256 is not the mutated source's (post_sha)"
        return None
    except Exception as e:                                 # noqa: BLE001 - fail closed
        return f"unverifiable ({type(e).__name__})"


def _syntax_coordinates(got, post_text: str) -> tuple:
    """r12: the compiler error's columns under the coordinate contract above. (columns [c0, c1), None) or
    (None, why)."""
    ln, off, eln, eoff = got.lineno, got.offset, getattr(got, "end_lineno", None), getattr(got, "end_offset", None)
    lines = split_lines(post_text)
    if type(ln) is not int or not 1 <= ln <= len(lines):
        return None, f"lineno {ln!r} is not a line of the mutated source"
    width = len(lines[ln - 1].rstrip("\r\n"))
    if type(off) is not int or not 1 <= off <= width + 1:
        return None, f"offset {off!r} is not a 1-based column of line {ln} (width {width})"
    if type(eln) is not int or eln != ln or type(eoff) is not int:
        return None, f"end {eln!r}:{eoff!r} is not on line {ln}"
    if eoff > off:
        return (off - 1, eoff - 1), None
    if eoff in _NO_END_COLUMN:
        return (off - 1, off), None
    return None, f"end_offset {eoff} for offset {off} is not a supported shape"


def _syntax_snippet(post_text: str, ln: int) -> str:
    """The source line as traceback.format_exception_only renders it (``text.rstrip('\\n').lstrip(' \\n\\f')``)."""
    return split_lines(post_text)[ln - 1].rstrip("\r\n").lstrip(" \n\f")


def _syntax_gate(rec: dict, exc: dict, frames: list, info: dict, no, *, module_rel: str, pre_text: str,
                 post_text: str, post_sha: str, start, end, collect_names, rendered_origins, copy_root) -> tuple:
    """r12 (rule A): the location rule for EXACT builtins SyntaxError / IndentationError / TabError, replacing the frame
    checks (barrier installed, no refusal and imported False were already checked by gate). Primary evidence is the
    driver's own recomputation, no execution: compile(pre_text) succeeds; compile(post_text) raises the SAME builtin
    class, at a line inside the item's span, with supported coordinates (see COORDINATES) that overlap the localized
    post span. Probe record: syntax.filename is exactly the driver's own mutated copy of the target with sha256 ==
    post_sha (_probe_file_problem); syntax lineno / offset (and end_* if carried) EQUAL the recomputation; no frame is
    in the target. Then the class consistency + rendered veto as today, plus, per origin: line == the recomputed line
    and the rendered snippet == the mutated source line. Fail closed, never raises."""
    cls = exc.get("qualname")
    try:
        lo, hi = int(start[0]), int(end[0])
    except (TypeError, ValueError, IndexError, KeyError):
        return no("span_invalid", f"{start}-{end}")
    syn = exc.get("syntax")
    if not isinstance(syn, dict):
        return no("syntax_record", "no exception.syntax fields in the probe record")
    info["syntax_record"] = {k: syn.get(k) for k in ("filename", "lineno", "offset", "end_lineno", "end_offset")}
    if any(f.get("rel") == module_rel for f in frames):
        return no("syntax_target_frame", "a target frame exists: target code executed")
    if rec.get("module_rel") != module_rel:
        return no("syntax_filename", f"record module_rel {str(rec.get('module_rel'))[:100]!r} is not {module_rel}")
    why = _probe_file_problem(syn.get("filename"), copy_root, module_rel, post_sha)
    if why:
        return no("syntax_filename", why)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                compile(pre_text, module_rel, "exec", dont_inherit=True)
            except Exception as e:                         # noqa: BLE001 - any failure: the source is not valid
                return no("syntax_pre_invalid", f"the unmutated source does not compile ({type(e).__name__})")
            try:
                compile(post_text, module_rel, "exec", dont_inherit=True)
            except SyntaxError as e:
                got = e
            except Exception as e:                         # noqa: BLE001
                return no("syntax_post_other", f"the mutated source raised {type(e).__name__}, not {cls}")
            else:
                return no("syntax_post_compiles", "the mutated source compiles: not a syntax-class mutant")
    except Exception as e:                                 # noqa: BLE001 - fail closed
        return no("syntax_recompute", type(e).__name__)
    if type(got).__module__ != "builtins" or type(got).__qualname__ != cls:
        return no("syntax_class_mismatch", f"recomputed {type(got).__qualname__} vs probe {cls}")
    ln = got.lineno
    info["syntax_recomputed"] = {"class": type(got).__qualname__, "lineno": ln, "offset": got.offset,
                                 "end_lineno": getattr(got, "end_lineno", None),
                                 "end_offset": getattr(got, "end_offset", None)}
    if type(ln) is not int or not lo <= ln <= hi:
        return no("syntax_line_outside_span", f"recomputed line {ln} vs span lines {lo}-{hi}")
    cols, why = _syntax_coordinates(got, post_text)
    if cols is None:
        return no("syntax_coordinates_unsupported", why)
    rc = info["syntax_recomputed"]
    for k in ("lineno", "offset", "end_lineno", "end_offset"):
        if k in ("lineno", "offset") or k in syn:
            v = syn.get(k)
            if type(v) is not int or v != rc[k]:
                return no("syntax_lineno" if k == "lineno" else "syntax_offset",
                          f"probe {k} {v!r} vs recomputed {rc[k]!r}")
    ok_loc, loc = localize(pre_text, post_text, start, end)
    if not ok_loc:
        return no(loc["why"].split(":")[0], loc["why"])
    (ml, mc0), (_, mc1) = loc["post_span"]
    info["mutation_span"], info["error_columns"] = loc["post_span"], [ln, cols[0], cols[1]]
    info["overlap"] = ln == ml and cols[0] < mc1 and mc0 < cols[1]
    if not info["overlap"]:
        return no("syntax_no_overlap", f"error {ln}:[{cols[0]},{cols[1]}) vs mutation {loc['post_span']}")
    bad = _names_origins_veto(info, collect_names, rendered_origins, module_rel, start, end)
    if bad:
        return no(*bad)
    snippet = _syntax_snippet(post_text, ln)
    for o in rendered_origins:
        if o.get("line") != ln or o.get("snippet") != snippet:
            return no("rendered_veto", f"origin {o!r}: not line {ln} with the mutated source line")
    info["context"] = {"kind": "syntax", "class": cls}   # no executed frame: the disposition's context field
    info["reasons"] = ["barriers installed, no refusal", f"imported: False ({cls} at import)",
                       "pre_text compiles; post_text raises the same builtin class (driver recomputation, "
                       "no execution)",
                       f"recomputed {ln}:[{cols[0]},{cols[1]}) inside the span and overlapping the mutated span",
                       "probe syntax.filename is the driver's own mutated copy of the target (sha256 == post_sha); "
                       "probe lineno / offset == recomputed",
                       "no target frame (no target code executed)",
                       f"original collection errors all name {cls} (secondary text consistency)",
                       f"{VETO_NOTE}; origins {info['rendered_origins']} with the mutated source line"]
    return True, info


# ------------------------------------------------------------------- 15c-P2: qualification from TRUSTED records
_NODES_KEYS = {"attempt", "selected", "phases", "xfail", "collect_errors", "internal_error", "exitstatus",
               "call_exc", "imports"}
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_ELINE = re.compile(r"^E +([A-Za-z_][\w.]*)(?::|$)")


def _e_name(longrepr: str) -> str | None:
    """The exception name of the LAST 'E   Name: ...' line (rendered text: SECONDARY consistency evidence only)."""
    # fix round 6 (re-review 4, finding 1): pytest's line model - split on "\n" ONLY (str.splitlines also splits on
    # \r, \x0b, \x0c, \x1c-\x1e, \x85,  ,  , which pytest renders inside one E line)
    names = [m.group(1) for m in (_ELINE.match(ln) for ln in str(longrepr).split("\n")) if m]
    return names[-1] if names else None


# the str.splitlines separators other than "\n": present anywhere in a rendered longrepr -> ambiguous, HALT
_OTHER_SEPARATORS = ("\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", " ", " ")


def guard_longrepr_cap(guard_path=None) -> int | None:
    """Fix round 6 (finding 4): the guard keeps str(report.longrepr)[:N] for each collection error. cr_guard exposes
    no constant for N (it is a literal in the reviewed, read-only harness), so N is DERIVED from the guard's source by
    AST - never by import, never restated: exactly one ``str(<x>.longrepr)[:<int>]`` slice; anything else is None
    (the veto then halts). Default: the bound cr_guard's file."""
    if guard_path is None and cr_guard is None:
        return None                                        # no bound harness: not derivable (the veto halts)
    path = Path(guard_path if guard_path is not None else cr_guard.__file__)
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, SyntaxError):
        return None
    caps = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Slice) and n.slice.lower is None
                and n.slice.step is None and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
                and n.value.func.id == "str" and len(n.value.args) == 1 and not n.value.keywords
                and isinstance(n.value.args[0], ast.Attribute) and n.value.args[0].attr == "longrepr"):
            up = n.slice.upper
            caps.append(up.value if isinstance(up, ast.Constant) and type(up.value) is int else None)
    return caps[0] if len(caps) == 1 and caps[0] is not None and caps[0] > 0 else None


# fix round 5 (Codex X27): pytest's short-style location line `path:lineno: in <name>` (the format of the guard's
# collection reports), and its long-style `path:lineno: ExcName` - a second candidate format, never accepted
_LOC_IN = re.compile(r"^(?P<path>\S.*):(?P<line>[^:\s]*): in (?P<name>\S.*)$")
_LOC_LONG = re.compile(r"^(?P<path>\S.*):(?P<line>[0-9]+): (?P<msg>[A-Za-z_][\w.]*)$")
_DIGITS = re.compile(r"^[0-9]+$")
VETO_NOTE = ("secondary rendered-trace veto passed: per-error parsed (file, line) only; the rendered text can only "
             "reject - never provenance, the genuine contained mutated probe stays the primary evidence")


def _rel_norm(p) -> str:
    """A rendered path, normalised for an EXACT comparison: backslashes to '/', leading './' removed."""
    s = str(p).strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


# r12 (rule A): the ONE admitted rendering of a syntax-class collection error (pytest short style over
# traceback.format_exception_only, each exception line prefixed "E   "). With L = the innermost `path:N: in <name>`
# location line, the text after L must be EXACTLY, to the end of the text (split on "\n" only):
#   1. one source line of L:          4 spaces, then a non-space            (`    import s1_trial`)
#   2. one File line:                 `E     File "<path>", line <N>`       (E + 5 spaces; N a positive integer)
#   3. one snippet line:              `E       <code>`                      (E + 7 spaces; code non-empty, not starting
#                                                                            with ' ' or \f, never itself a File /
#                                                                            chaining / exception-class line)
#   4. at most one caret line:        `E       <spaces>^...^`               (E + 7 spaces, spaces, one or more '^')
#   5. one final line, the LAST line: `E   <Class>: <msg>`                  (E + 3 spaces; Class one of _SYNTAX)
# and no other line anywhere in the text may start with "E " or be a chaining line ("During handling of the above
# exception", "The above exception was the direct cause"). Anything else - a second File line, a missing location, a
# location line naming the target, extra / missing lines, another class, truncation (checked before) - HALTS.
_SYN_SRC = re.compile(r"^    \S.*$")
_SYN_FILE = re.compile(r'^E     File "(?P<path>[^"]+)", line (?P<line>[1-9][0-9]*)$')
_SYN_SNIP = re.compile(r"^E       (?P<code>[^ \f].*)$")
_SYN_CARET = re.compile(r"^E {7} *\^+$")
_SYN_FINAL = re.compile(r"^E   (?P<cls>SyntaxError|IndentationError|TabError): .*$")
_CHAINING = ("During handling of the above exception", "The above exception was the direct cause")


def _syntax_origin(lines: list, last: int, locs: list, target: str, lo: int, hi: int, copy_root, info: dict,
                   no) -> tuple:
    """r12 (rule A): the origin of a syntax-class collection error, from the one admitted rendering above. The File
    path must be exactly <the original job's copy root>\\<module_rel> (_same_file: well-formed drive path, no
    suffix/basename match), N inside the mutation's line span. Records file (the target rel), line, e_name and the
    rendered snippet (the gate compares it with the mutated source line). Secondary evidence: it can only reject."""
    if any(p == target for p, _, _ in locs):
        return no("target_location", "a location line names the target: not a syntax-class import failure")
    if not isinstance(copy_root, str) or not copy_root:
        return no("syntax_copy_root", "the job's copy root is not known: the File line cannot be bound")
    if any(ln.startswith(_CHAINING) for ln in lines):
        return no("syntax_chained", "a chained exception is rendered")
    tail = lines[last + 1:]
    e_outside = [i for i, ln in enumerate(lines[:last + 2]) if ln.startswith("E ")]
    if e_outside:
        return no("syntax_production", f"an E line before the syntax block (line {e_outside[0] + 1})")
    if len(tail) not in (4, 5):
        return no("syntax_production", f"{len(tail)} lines after the innermost location (4 or 5 admitted)")
    src, fl, snip, rest = tail[0], tail[1], tail[2], tail[3:]
    caret, final = (rest[0], rest[1]) if len(rest) == 2 else (None, rest[0])
    if not _SYN_SRC.match(src):
        return no("syntax_production", f"not the location's source line: {src[:120]!r}")
    m = _SYN_FILE.match(fl)
    if not m:
        return no("syntax_file_malformed" if fl.startswith("E ") else "syntax_file_missing", fl[:200])
    s = _SYN_SNIP.match(snip)
    if not s or s.group("code").startswith(('File "', "File '")) or _SYN_FINAL.match("E   " + s.group("code")) \
            or s.group("code").startswith(_CHAINING):
        return no("syntax_production", f"not an admitted snippet line: {snip[:120]!r}")
    if caret is not None and not _SYN_CARET.match(caret):
        return no("syntax_production", f"not a caret line: {caret[:120]!r}")
    f = _SYN_FINAL.match(final)
    if not f:
        return no("syntax_production", f"the last line is not 'E   <syntax class>: msg': {final[:120]!r}")
    path, line = m.group("path"), int(m.group("line"))
    info.update(rendered_file=path, line=line, e_name=f.group("cls"), snippet=s.group("code"))
    if not _same_file(path, copy_root, target):
        return no("syntax_file_not_target", f"{path[:200]} is not <{copy_root}>\\{target}")
    if not lo <= line <= hi:
        return no("line_outside_span", f"{target}:{line} vs span lines {lo}-{hi}")
    info["file"] = target
    return True, info


def rendered_origin(longrepr: str, module_rel: str, start, end, *, cap=None, copy_root=None) -> tuple:
    """Fix round 5 (X27): the conservative per-error VETO on one original collection error's rendered longrepr.
    (True, origin) only when its `path:lineno: in <name>` location lines parse unambiguously, the innermost (last) one
    names the target (exact relative path after normalisation) at a line inside the mutation's line span, no line
    after the first target frame names another file, and an E line follows the innermost location. Anything else -
    no location line, more than one candidate format, an unparseable line number, a missing E line, an innermost
    frame outside the target - is (False, info) with a fixed code: the item HALTS. Secondary evidence: it can only
    reject, never establish origin. Fix round 6 (re-review 4): lines are split on "\n" ONLY (pytest's model) and any
    other str.splitlines separator HALTS as ambiguous_format (finding 1); a longrepr at or above the guard's cut
    (``cap``, default guard_longrepr_cap(); None - not derivable - halts) HALTS as truncated (finding 4)."""
    target = _rel_norm(module_rel)
    info: dict = {"file": None, "line": None}

    def no(code, detail=""):
        info["why"] = f"{code}: {detail}" if detail else code
        return False, info
    try:
        lo, hi = int(start[0]), int(end[0])
    except (TypeError, ValueError, IndexError, KeyError):
        return no("span_invalid", f"{start}-{end}")
    text = str(longrepr)
    cap = guard_longrepr_cap() if cap is None else cap
    if type(cap) is not int or cap <= 0:
        return no("truncated", "the guard's longrepr cap is not derivable")
    if len(text) >= cap:
        return no("truncated", f"{len(text)} characters >= the guard's cap {cap}: a later frame may be lost")
    other = sorted({repr(c) for c in _OTHER_SEPARATORS if c in text})
    if other:
        return no("ambiguous_format", f"line separator(s) {', '.join(other)} besides \\n")
    lines = text.split("\n")
    locs, long_style, bad, last = [], 0, [], -1
    for i, ln in enumerate(lines):
        if not ln or ln[0].isspace() or ln.startswith("E "):
            continue
        m = _LOC_IN.match(ln)
        if m:
            if not _DIGITS.match(m.group("line")):
                bad.append(ln[:120])
                continue
            locs.append((_rel_norm(m.group("path")), int(m.group("line")), m.group("name")))
            last = i
        elif _LOC_LONG.match(ln):
            long_style += 1
    info["frames"] = [[p, n] for p, n, _ in locs]
    if bad:
        return no("unparseable_location", bad[0])
    if locs and long_style:
        return no("ambiguous_format", "both 'path:N: in <name>' and 'path:N: Name' location lines")
    if not locs:
        return no("no_location_line", "no parseable 'path:lineno: in <name>' line")
    e_names = [m.group(1) for m in (_ELINE.match(ln) for ln in lines[last + 1:]) if m]
    if not e_names:
        return no("e_line_missing", "no E line after the innermost location")
    path, line, _name = locs[-1]
    info.update(file=path, line=line, e_name=e_names[-1])
    if e_names[-1] in _SYNTAX:                             # r12: the syntax-class File-line rule (rule A)
        info.update(file=None, line=None)
        return _syntax_origin(lines, last, locs, target, lo, hi, copy_root, info, no)
    if path != target:
        return no("innermost_not_target", f"{path}:{line}")
    if not lo <= line <= hi:
        return no("line_outside_span", f"{path}:{line} vs span lines {lo}-{hi}")
    first = next(i for i, (p, _, _) in enumerate(locs) if p == target)
    if any(p != target for p, _, _ in locs[first:]):
        return no("dependency_after_target", "another file after the first target frame")
    return True, info


def qualify(item: dict, result: dict, job_dir: Path, target: str) -> tuple:
    """(None, facts) when the item's collection error is a QUALIFYING one (P5 / RULING A2): the canonical
    error/error:collection result with exec ok, cleanup verified, no raw timeout, AND the trusted guard records
    bound to this job / attempt / sidecar show zero executed tests (nodes.json selected == [] and phases == {}, no
    call, no internal error, the target never finished importing) with consistent collection errors. Else
    (why, facts): the item halts exactly as today."""
    facts: dict = {}

    def no(why):
        return why, facts
    if policy_check(result) != CANON_ERROR:
        return no(f"reason {policy_check(result)} is not {CANON_ERROR}")
    raw = result.get("raw")
    if not isinstance(raw, dict) or raw.get("cr_timeout") is not False:
        return no("raw: no raw CR record or a raw timeout")
    gp = Path(job_dir) / "guard.json"
    try:
        side = json.loads(gp.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return no(f"guard.json: missing or malformed ({type(exc).__name__})")
    if not isinstance(side, dict) or side.get("schema") != "a3-t15a-guard/1":
        return no("guard.json: not a guard sidecar")
    facts["guard_sha256"] = _sha(gp)
    if side.get("job_id") != item.get("job_id"):
        return no(f"job_id: sidecar {side.get('job_id')!r} is not {item.get('job_id')!r}")
    if side.get("status") != "error:collection" or side.get("status") != result.get("guard_status"):
        return no(f"status: sidecar {side.get('status')!r}")
    if (side.get("cleanup") or {}).get("verified") is not True:
        return no("cleanup: the guard's own cleanup is not verified")
    if side.get("guard_sha256") != _sha(cr_guard.__file__):
        return no("guard_sha256: the sidecar was not written by the reviewed guard")
    att = side.get("attempt")
    if raw.get("guard_attempt") != att:
        return no(f"guard_attempt: raw {raw.get('guard_attempt')!r} is not the sidecar's attempt {att!r}")
    attempts = sorted(Path(job_dir).glob("attempt-*"))
    if (not isinstance(att, str) or not _HEX32.match(att) or [a.name for a in attempts] != [f"attempt-{att}"]
            or Path(str(side.get("attempt_dir") or "")).resolve() != (Path(job_dir) / f"attempt-{att}").resolve()):
        return no("attempt: not exactly one attempt dir bound to the sidecar's attempt")
    np_ = Path(job_dir) / f"attempt-{att}" / "nodes.json"
    if not np_.is_file():
        return no("nodes: no nodes.json record")
    if side.get("nodes_record_sha256") != _sha(np_):
        return no("nodes_record_sha256: nodes.json is not the record the sidecar bound")
    try:
        nodes = json.loads(np_.read_text(encoding="utf-8"))
    except ValueError:
        return no("nodes: nodes.json malformed")
    if not isinstance(nodes, dict) or set(nodes) != _NODES_KEYS:
        return no(f"keys: nodes.json keys {sorted(nodes) if isinstance(nodes, dict) else type(nodes).__name__}")
    if nodes["attempt"] != att:
        return no("attempt: nodes.json is from another attempt")
    if nodes["selected"] != [] or not isinstance(nodes["selected"], list):
        return no("selected: tests were selected")
    if nodes["phases"] != {} or not isinstance(nodes["phases"], dict):
        return no("phases: a runtest event exists (collection plus an actual call)")
    if nodes["call_exc"] != {} or not isinstance(nodes["call_exc"], dict):
        return no("call_exc: a call exception was recorded")
    if nodes["xfail"] != [] or not isinstance(nodes["xfail"], list):
        return no("xfail: not empty")
    if nodes["internal_error"] is not False:
        return no("internal_error: pytest internal error")
    if type(nodes["exitstatus"]) is not int or nodes["exitstatus"] != 2 or side.get("rc") != 2:
        return no(f"exitstatus: {nodes['exitstatus']!r} / rc {side.get('rc')!r} is not the collection-error 2")
    if not isinstance(nodes["imports"], dict) or nodes["imports"].get(target, "absent") is not None:
        return no("imports: the target finished importing (or was not tracked)")
    errs = nodes["collect_errors"]
    if (not isinstance(errs, list) or not errs
            or not all(isinstance(e, dict) and isinstance(e.get("nodeid"), str) and isinstance(e.get("longrepr"), str)
                       for e in errs)):
        return no("collect_errors: none or malformed")
    if side.get("collect_errors") != errs:
        return no("collect_errors: the sidecar's differ from nodes.json")
    cp = Path(job_dir) / "classification.json"
    try:
        cls = json.loads(cp.read_text(encoding="utf-8"))
        (row,) = cls["items"]
    except (OSError, ValueError, KeyError, TypeError):
        return no("classification: missing or malformed")
    if (row.get("job_id") != item.get("job_id") or row.get("sidecar_sha256") != facts["guard_sha256"]
            or row.get("sidecar_status") != "error:collection" or row.get("label") != "error"):
        return no("classification: not bound to this sidecar / job")
    names = [_e_name(e["longrepr"]) for e in errs]
    if any(n is None for n in names):
        return no("E-line: a collection error has no exception line")
    if len(set(names)) != 1:
        return no(f"mixed collection errors: {sorted(set(names))}")
    origins = []                                   # fix round 5 (X27): the secondary per-error veto, EVERY error
    cap = guard_longrepr_cap()                     # fix round 6: derived from the bound guard's source (AST)
    facts["guard_longrepr_cap"] = cap
    for e in errs:
        ok, o = rendered_origin(e["longrepr"], item.get("module_path", ""), item.get("start"), item.get("end"),
                                cap=cap if cap is not None else 0,
                                copy_root=job_copy_root(job_dir, item.get("job_id")))     # r12: syntax rule only
        origins.append(dict(o, nodeid=e["nodeid"]))
        if not ok:
            facts["rendered_veto"] = origins
            return no(f"rendered-trace veto: {e['nodeid']}: {o['why']}")
    facts.update(attempt=att, nodes_sha256=_sha(np_), collect_names=names, classification_sha256=_sha(cp),
                 collect_errors=len(errs),
                 rendered_origins=[{k: o.get(k) for k in ("nodeid", "file", "line", "e_name")
                                    + (("snippet",) if "snippet" in o else ())}       # r12: syntax origins only
                                   for o in origins],
                 rendered_veto=VETO_NOTE)
    return None, facts


# ------------------------------------------------------------------- 15c-P2: the diagnosis pair (A3)
class DiagnosisHalt(Exception):
    """A diagnostic failure: the item HALTS before the next original candidate."""

    def __init__(self, why: str, **facts):
        super().__init__(why)
        self.why, self.facts = why, facts


class Diagnoser:
    """Per screening session: eligibility (the plan's exact eligible ids), the P2 admission fence on the parent
    session clock, and the 2-child diagnosis (control, then mutated) through the reviewed cr_guard.run_contained."""

    def __init__(self, *, eligible, clock, session_root: Path, src_root: Path, copy_paths, cfg, pin: dict,
                 plan_summary: dict, probe_sha: str, runner=None, protected=None):
        self.eligible, self.clock, self.sroot = frozenset(eligible), clock, Path(session_root)
        self.src_root, self.copy_paths, self.cfg, self.pin = Path(src_root), list(copy_paths), cfg, dict(pin)
        self.plan, self.probe_sha = plan_summary, probe_sha
        self.protected = [str(p) for p in (protected if protected is not None
                                           else [p for p, _, _ in PROTECTED_PATHS])]
        self.runner = runner if runner is not None else cr_guard.run_contained
        self.log: dict = {}

    # -- the parent session clock (session.json, written by run_batch from the SAME clock): no fresh clock
    def remaining(self) -> float:
        """Seconds left; -inf (the fence halts) for an unreadable, non-finite, bool, non-numeric or reversed clock.
        Fix round 3 (coordinator, same weakness as _remaining): float() accepted NaN / numeric strings / bools, and a
        NaN never compares below the need, so it read as 'enough time'. Fix round 5 (R6): with the session's
        clock guard attached (``clock_guard``), the record must also be the original clock identity."""
        try:
            guard = getattr(self, "clock_guard", None)
            if guard is not None and guard.check():
                return float("-inf")
            started = json.loads((self.sroot / "session.json").read_text(encoding="utf-8"))["started"]
            now = self.clock()
        except Exception:                     # noqa: BLE001 - unreadable / raising clock: no admission
            return float("-inf")
        if not tp.is_finite(started) or not tp.is_finite(now) or now < started:
            return float("-inf")
        return float(SESSION_LENGTH_S) - (float(now) - float(started))

    def _need(self, what: str, need: float):
        left = self.remaining()
        if left < need:
            raise DiagnosisHalt(f"budget:{what}", remaining_s=left, needed_s=need)
        return left

    # -- the pair
    def diagnose(self, item: dict, job_dir: Path, facts: dict) -> dict:
        job, mod_rel = item["job_id"], cr_coord._posix(item["module_path"])
        if mod_rel != cr_coord._posix(self.cfg.module_rel):
            raise DiagnosisHalt("target:not_config_module")
        dg = Path(job_dir) / "dg"
        dg.mkdir()                                              # never reused
        spec = dg / "spec.json"
        _write_once(spec, {k: item[k] for k in ("job_id", "module_path", "operator", "operator_args", "occurrence",
                                                "start", "end")})
        pin = self.pin[mod_rel]
        pre_text = read_source(self.src_root / mod_rel)
        if _sha(self.src_root / mod_rel) != pin:
            raise DiagnosisHalt("source:src_root_not_pinned")
        tree_sha = self._tree_sha(job)
        times = {}
        self._need("control", diagnosis_reserve_s())
        t = time.monotonic()
        ctl, ctl_path = self._child("control", item, dg, spec, tree_sha, pin)
        times["control_s"] = round(time.monotonic() - t, 3)
        self._check_control(ctl, mod_rel, pin)
        ctl_sha = _sha(ctl_path)
        self._need("mutated", diagnosis_child_s())
        t = time.monotonic()
        mut, mut_path = self._child("mutated", item, dg, spec, tree_sha, pin)
        times["mutated_s"] = round(time.monotonic() - t, 3)
        post_file = dg / "m" / mod_rel
        post_sha = _sha(post_file)
        self._check_mutated(mut, ctl, mod_rel, pin, post_sha)
        post_text = read_source(post_file)
        if hashlib.sha256(post_text.encode("utf-8")).hexdigest() != (mut.get("mutation") or {}).get("post_text_sha256"):
            raise DiagnosisHalt("mutated:record_post_text", record=str(mut_path))
        ok, loc = localize(pre_text, post_text, item["start"], item["end"])          # independent parent re-check
        if not ok:
            raise DiagnosisHalt(f"not_localized:{loc['why'].split(':')[0]}", localize=loc, record=str(mut_path))
        pre_path = self._check_preimport(mut, mut_path, loc)
        passed, info = gate(mut, module_rel=mod_rel, pre_text=pre_text, post_text=post_text, post_sha=post_sha,
                            start=item["start"], end=item["end"], collect_names=facts.get("collect_names"),
                            rendered_origins=facts.get("rendered_origins"),
                            copy_root=str(dg / "m"))                 # r12: the driver's own mutated copy root
        if not passed:
            raise DiagnosisHalt(info["why"].split(":")[0], gate=info, frames_tail=info.get("frames_tail"),
                                record=str(mut_path))
        if _sha(ctl_path) != ctl_sha:
            raise DiagnosisHalt("control:record_changed")
        disp = {"driver_disposition": DISPOSITION, "policy_version": POLICY_VERSION, "job_id": job,
                "plan": {"path": self.plan["path"], "sha256": self.plan["sha256"]},
                "probe": {"path": str(PROBE_PATH), "sha256": self.probe_sha},
                "spec": {"path": str(spec), "sha256": _sha(spec)},
                "records": {"control": {"path": str(ctl_path), "sha256": ctl_sha},
                            "mutated_preimport": {"path": str(pre_path), "sha256": _sha(pre_path)},
                            "mutated": {"path": str(mut_path), "sha256": _sha(mut_path)}},
                "scope": PROBE_SCOPE,
                "barrier": {k: (mut.get("barrier") or {}).get(k) for k in ("claim", "protected", "installed_at")},
                "bootstrap": mut.get("bootstrap"),
                "qualification": facts, "context": info["context"], "gate": info,
                "localize": {k: loc[k] for k in ("post_span", "pre_text", "post_text")},
                "source": {"pre_sha256": pin, "post_sha256": post_sha},
                "canonical": {"label": "error", "guard_status": "error:collection", "raw_unchanged": True},
                "nonkill": True,
                "accounting": "NONKILL: not killed, not survived, not equivalent, never CR 'incompetent'; stays in "
                              "the full candidate universe; no new positive assertion coverage is claimed",
                "note": "probe-confirmed import-invalid candidate under the probe context - re-applied under probe "
                        "context (A4): Cosmic Ray never persisted the original attempt's mutated bytes, so the "
                        "probe's mutated sha256 is not compared byte-for-byte with the original attempt; not a proof "
                        "that every original collection failure has this one cause",
                "costs": times, "at": _now()}
        _write_once(dg / "disposition.json", disp)
        return disp

    def _tree_sha(self, job: str) -> str:
        for sp in sorted(self.sroot.glob("batch_*_state.json")):
            st = json.loads(sp.read_text(encoding="utf-8"))
            if job in (st.get("batch") or []):
                h = (st.get("copied_tree_sha256") or {}).get(job)
                if h:
                    return h
        raise DiagnosisHalt("source:no_recorded_tree")

    def _child(self, mode: str, item: dict, dg: Path, spec: Path, tree_sha: str, pin: str) -> tuple:
        copy = dg / ("c" if mode == "control" else "m")
        copied = cr_coord.make_copy(self.src_root, self.copy_paths, copy)        # the original copy semantics
        mod_rel = cr_coord._posix(item["module_path"])
        if copied.get(mod_rel) != pin or cr_coord.map_sha256(copied) != tree_sha:
            raise DiagnosisHalt(f"{mode}:copy_source")
        if _sha(PROBE_PATH) != self.probe_sha:
            raise DiagnosisHalt(f"{mode}:probe_changed")
        out = dg / f"{mode}.json"
        env = cr_coord._env(copy, self.cfg)                     # the bound child env (A1), no guard variables
        env["S1_HYPOTHESIS_ROOT"] = str(dg / f"{mode}_hypothesis")
        cmd = [str(self.cfg.python), "-B", str(PROBE_PATH), "--mode", mode, "--copy-root", str(copy),
               "--module-rel", mod_rel, "--target", self.cfg.target_module, "--spec", str(spec), "--scratch",
               str(dg), "--out", str(out), "--pin", pin]
        for rel in PROBE_PREFIX:
            cmd += ["--prefix", rel]
        for p in self.protected:                                # identical barrier in both modes (A2)
            cmd += ["--protected", p]
        try:
            run = self.runner(cmd, cwd=copy, env=env, stdout_path=dg / f"{mode}_stdout.txt",
                              stderr_path=dg / f"{mode}_stderr.txt", deadline_s=float(PROBE_DEADLINE_S),
                              cleanup_s=float(CLEANUP_RESERVE_S))
        except Exception as exc:                                # noqa: BLE001 - containment failure: halt
            raise DiagnosisHalt(f"{mode}:containment", error=f"{type(exc).__name__}: {exc}") from None
        _write_once(dg / f"{mode}_run.json", dict(run, cmd=cmd) if isinstance(run, dict) else {"run": repr(run)})
        if not isinstance(run, dict):
            raise DiagnosisHalt(f"{mode}:run_malformed")
        if run.get("timed_out") is not False:
            raise DiagnosisHalt(f"{mode}:timed_out")
        if (run.get("cleanup") or {}).get("verified") is not True:
            raise DiagnosisHalt(f"{mode}:cleanup_unverified")
        if run.get("rc") != 0:
            raise DiagnosisHalt(f"{mode}:rc_{run.get('rc')}")
        try:
            rec = json.loads(out.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise DiagnosisHalt(f"{mode}:record_unreadable", error=type(exc).__name__) from None
        want_prefix = [str((copy / r).resolve()) for r in PROBE_PREFIX]
        if (not isinstance(rec, dict) or rec.get("schema") != PROBE_SCHEMA or rec.get("mode") != mode
                or rec.get("probe_sha256") != self.probe_sha or rec.get("module_rel") != mod_rel
                or rec.get("target") != self.cfg.target_module or rec.get("spec_sha256") != _sha(spec)):
            raise DiagnosisHalt(f"{mode}:record_identity", record=str(out))
        bar, boot = rec.get("barrier") or {}, rec.get("bootstrap") or {}
        if (bar.get("installed") is not True or bar.get("installed_at") != "before_mutation_and_import"
                or sorted(bar.get("protected") or []) != sorted(self.protected)
                or boot.get("copy_modules_before_hook") != [] or boot.get("hook_installed_before_target") is not True):
            raise DiagnosisHalt(f"{mode}:barrier_context", record=str(out))
        if bar.get("refusals"):                                 # its own trusted reason, never a target origin
            raise DiagnosisHalt(f"{mode}:barrier_refusal", record=str(out),
                                refusals=[{k: r.get(k) for k in ("event", "reason")} for r in bar["refusals"]])
        if rec.get("stage") == "refused":                       # A3: refused BEFORE the target import
            reason = str((rec.get("refusal") or {}).get("reason") or "unknown")
            raise DiagnosisHalt(f"{mode}:refused:{reason}", record=str(out), refusal=rec.get("refusal"))
        if rec.get("stage_error") is not None:
            raise DiagnosisHalt(f"{mode}:probe_setup_error", record=str(out), error=rec.get("stage_error"))
        if (rec.get("stage") != "done" or rec.get("copy_modules_before_import") != []
                or rec.get("sys_path_prefix") != want_prefix or rec.get("pin") != pin):
            raise DiagnosisHalt(f"{mode}:record_context", record=str(out))
        return rec, out

    def _check_preimport(self, mut: dict, mut_path: Path, loc: dict) -> Path:
        """A3: the mutated child's persisted pre-import validation, re-verified by the parent: it exists, it
        validated ok, its hashes / diff / span are the final record's and the parent's own localize result."""
        p = mut_path.with_name(mut_path.stem + ".preimport.json")
        try:
            pre = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise DiagnosisHalt("mutated:preimport_unreadable", record=str(p)) from None
        v = pre.get("validation") or {}
        if (v.get("ok") is not True or pre.get("mutation") != mut.get("mutation")
                or pre.get("source") != {k: (mut.get("source") or {}).get(k) for k in ("pre_sha256", "pre_text_sha256")}
                or pre.get("spec_sha256") != mut.get("spec_sha256") or pre.get("pin") != mut.get("pin")
                or v != mut.get("validation") or v.get("post_span") != loc.get("post_span")):
            raise DiagnosisHalt("mutated:preimport_mismatch", record=str(p))
        return p

    def _check_control(self, rec: dict, mod_rel: str, pin: str) -> None:
        f = rec.get("imported_file") or {}
        src = rec.get("source") or {}
        if (rec.get("barrier") or {}).get("refusals"):
            raise DiagnosisHalt("control:barrier_refusal")
        if rec.get("imported") is not True:
            raise DiagnosisHalt("control:not_imported", exception=(rec.get("exception") or {}).get("qualname"))
        if f.get("rel") != mod_rel or f.get("sha256") != pin or src.get("pre_sha256") != pin \
                or src.get("unchanged") is not True:
            raise DiagnosisHalt("control:source_identity")

    def _check_mutated(self, rec: dict, ctl: dict, mod_rel: str, pin: str, post_sha: str) -> None:
        m = rec.get("mutation") or {}
        if (m.get("applied") is not True or m.get("cr_original_equals_pre") is not True
                or m.get("post_text_equals_cr_mutated") is not True):
            raise DiagnosisHalt("mutated:mutation_not_installed")
        if (rec.get("source") or {}).get("pre_sha256") != pin or m.get("post_sha256") != post_sha:
            raise DiagnosisHalt("mutated:source_identity")
        if (rec.get("modules_before_import") != ctl.get("modules_before_import")
                or sorted(rec.get("env_bound") or {}) != sorted(ctl.get("env_bound") or {})):
            raise DiagnosisHalt("mutated:context_differs_from_control")
        keys = ("events", "protected", "claim", "installed_at")
        if {k: (rec.get("barrier") or {}).get(k) for k in keys} != {k: (ctl.get("barrier") or {}).get(k) for k in keys}:
            raise DiagnosisHalt("mutated:barrier_differs_from_control")


# ------------------------------------------------------------------------------------- X26: the policy seam
CONTINUE_PAIRS = (("killed", "killed"), ("survived", "survived"))
REQUIRED_FIELDS = ("label", "guard_status", "exec_status", "cleanup_verified", "raw_timeout")
POLICY_DOC = {
    "continues_on": "a dict result whose (label, guard_status) is (killed, killed) or (survived, survived), with "
                    "exec_status exactly 'ok', cleanup_verified exactly True and raw_timeout exactly False",
    "halts_on": "anything else, before the next candidate: missing / malformed / unexpected fields or values, "
                "error, error:*, untested, crash, timeout, the canonical not-installed (own reason), aliases such as "
                "not_installed (refused, not normalized), label/guard disagreement, a non-dict or absent result",
    "mechanism": "the raw result is persisted write-once (<job_dir>/policy_result.json) first; a result run_batch's "
                 "own _stop_reason stops on is returned untouched, any other halting result has only exec_status set "
                 "to 'policy_halt:<reason>' (original kept in result['policy']); run_batch records the real result "
                 "and label, quarantines the copy, keeps the rest pending and stops - an ordinary unresolved stop",
    "no_retry": "timeouts stop; there is no run_retry, resume or completion retry in this driver; resolve_stop is "
                "called only for an admitted TIMEOUT_NONKILL screening timeout under a stage B GO (15c-P3)",
    "timeout_nonkill": "15c-P3 (" + TIMEOUT_POLICY + ", policy/2): under a stage B GO only, a SCREENING guard timeout "
                       "that passes A1-A8 (cr_timeout_policy.admit) gets a write-once adjudication record, a "
                       "snapshot recheck, a resolution (by driver:" + TIMEOUT_POLICY + ") and ONE continuation batch "
                       "of exactly pending_after (sample order minus every attempted id; no replacement, no top-up, "
                       "same session clock), or the terminal transition when pending_after == []. The raw label "
                       "stays timeout; timeout_nonkill is a disposition only. At most 2 admitted per config and 4 "
                       "events per sequence (s1_locks counted). A refusal, a completion-stage timeout or any other "
                       "stop halts as before.",
    "p2_import_invalid": "15c-P2 (" + POLICY_VERSION + "): the ONE narrow exception - an eligible screening id of the "
                         "external plan whose canonical error/error:collection result qualifies on trusted records "
                         "(zero selected nodes, no runtest event) continues only after a passing diagnosis pair "
                         "(unmutated control, then the mutated import, both contained, 60 s each) and the "
                         "structural gate, as driver_disposition import-invalid-candidate (NONKILL; canonical label, "
                         "guard and raw CR outcome unchanged). Every diagnostic failure, a runtime-stratum id and any "
                         "completion-stage error halt. Eligible items need 645 s left before CR starts.",
}


def _safe_repr(o) -> str:
    try:
        return repr(o)
    except Exception as exc:                  # noqa: BLE001 - a record must still be written
        return f"<unrepresentable {type(o).__name__}: {type(exc).__name__}>"


def _encode(obj) -> str:
    """JSON with repr for odd values; if that fails (e.g. a non-str key), JSON of the repr; if even that fails, plain
    text. Never empty."""
    try:
        return json.dumps(obj, indent=1, sort_keys=True, default=repr)
    except Exception as exc:                  # noqa: BLE001
        try:                                  # keep the record's own fields; repr only what does not encode
            if isinstance(obj, dict):
                return json.dumps({(k if isinstance(k, str) else _safe_repr(k)): (v if _jsonable(v) else _safe_repr(v))
                                   for k, v in obj.items()} | {"encode_error": f"{type(exc).__name__}: {exc}"},
                                  indent=1, sort_keys=True)
            return json.dumps({"unencodable": _safe_repr(obj), "encode_error": f"{type(exc).__name__}: {exc}"},
                              indent=1, sort_keys=True)
        except Exception:                     # noqa: BLE001
            return f"UNENCODABLE {_safe_repr(obj)}\n"


def _write_once(path: Path, obj) -> None:
    text = _encode(obj)                       # encoded BEFORE the file exists: never a 0-byte record (review m2)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(text)


def policy_check(result) -> str | None:
    """None when the item may continue; else the canonical halt reason. Field-aware and fail-closed."""
    if not isinstance(result, dict):
        return "malformed_result"
    try:
        json.dumps(result)
    except (TypeError, ValueError):
        return "unserialisable_result"
    for f in REQUIRED_FIELDS:
        if f not in result:
            return f"missing_field:{f}"
    label, guard = result["label"], result["guard_status"]
    if not isinstance(label, str):
        return "malformed_field:label"
    if guard is not None and not isinstance(guard, str):
        return "malformed_field:guard_status"
    if label not in cr_reconcile.LABELS:
        return f"unexpected_label:{label}"
    if result["exec_status"] != "ok":
        return f"exec_status:{result['exec_status']}"
    if result["cleanup_verified"] is not True:
        return f"cleanup_verified:{result['cleanup_verified']!r}"
    if result["raw_timeout"] is not False:
        return f"raw_timeout:{result['raw_timeout']!r}"
    if label == "not-installed":
        return "not-installed"
    if (label, guard) not in CONTINUE_PAIRS:
        return (f"label_guard_mismatch:{label}/{guard}" if label in ("killed", "survived")
                else f"label:{label}/{guard}")
    return None


def _decide(result) -> tuple:
    """(result for run_batch, halt reason or None). Labels and every field are kept; only exec_status changes, and
    only when run_batch would not stop on the result by itself."""
    reason = policy_check(result)
    if not isinstance(result, dict):
        return ({"label": None, "reason": "policy: missing or unparseable result", "guard_status": None,
                 "raw": None, "raw_timeout": False, "exec_status": f"policy_halt:{reason}",
                 "cleanup_verified": False,                # unknown cleanup: run_batch quarantines (cleanup_uncertain)
                 "policy": {"halt": True, "reason": reason, "original_exec_status": None}}, reason)
    if reason == "unserialisable_result":                # the state must stay JSON: values that are not, as repr
        base = {(k if isinstance(k, str) else _safe_repr(k)): (v if _jsonable(v) else _safe_repr(v))
                for k, v in result.items()}
    else:
        base = result
    out = dict(base)
    out["policy"] = {"halt": reason is not None, "reason": reason,
                     "original_exec_status": result.get("exec_status", "<missing>")}
    if reason is not None and cr_coord._stop_reason(base, True) is None:
        out["exec_status"] = f"policy_halt:{reason}"
    return out, reason


def _jsonable(v) -> bool:
    try:
        json.dumps(v)
        return True
    except (TypeError, ValueError):
        return False


def _halt_result(reason: str, original=None) -> dict:
    """A halting result for an item whose original CR execution never started (P2 admission fence)."""
    return {"label": None, "reason": f"policy: {reason}", "guard_status": None, "raw": None, "raw_timeout": False,
            "exec_status": f"policy_halt:{reason}", "cleanup_verified": True,       # nothing ran: nothing to clean
            "policy": {"halt": True, "reason": reason, "original_exec_status": original}}


def policy_seam(inner, diag: "Diagnoser | None" = None):
    """Codex X26: wrap an exec seam (real_exec(cfg) on the real path) so that any result the policy does not accept
    halts the batch BEFORE the next candidate (POLICY_DOC). The raw result is persisted write-once BEFORE the result
    is handed back. The wrapper keeps the inner seam's command tag (run_batch's seam/cfg check still applies), is
    never synthetic, and says what it is (cr_policy_wrapper, .inner) - it does not masquerade as a plain real_exec.

    15c-P2 (screening seams only, ``diag``): for an item among the plan's ELIGIBLE ids, (1) the admission fence -
    BEFORE the original CR execution starts, the parent session clock must leave admission_reservation_s() (645 s),
    else a durable fence stop with no CR call; (2) after CR, a canonical error/error:collection result that QUALIFIES
    (qualify) gets the diagnosis pair; it continues only when the gate passes, with write-once driver_disposition
    import-invalid-candidate (label, guard_status, raw CR outcome unchanged). Every other outcome halts as before."""
    def seam(item, copy_root, job_dir):
        rec = Path(job_dir) / "policy_result.json"
        job = item.get("job_id")
        eligible = diag is not None and job in diag.eligible
        entry = {"eligible": eligible, "probe": False, "cr_s": None, "diagnostic_s": 0.0} if diag else None
        if diag is not None:
            diag.log[job] = entry
        if eligible:
            left = diag.remaining()
            if left < admission_reservation_s():              # P2: before the original CR item can start
                reason = f"admission_fence:remaining={left}<{admission_reservation_s()}"
                _write_once(rec, {"job_id": job, "halt": True, "reason": reason, "remaining_s": left,
                                  "reservation_s": admission_reservation_s(), "cr_started": False,
                                  "policy_version": POLICY_VERSION})
                entry["halt"] = reason
                return _halt_result(reason)
        t_cr = time.monotonic()
        try:
            result = inner(item, copy_root, job_dir)
        except BaseException as exc:          # run_batch records exec_exception + quarantine; we keep the fact
            _write_once(rec, {"job_id": item.get("job_id"), "exception": f"{type(exc).__name__}: {exc}",
                              "halt": True, "reason": "inner_exception"})
            raise
        if entry is not None:
            entry["cr_s"] = round(time.monotonic() - t_cr, 3)
        try:
            out, reason = _decide(result)
        except BaseException as exc:          # the policy itself failed: the raw result is still kept, then halt
            _write_once(rec, {"job_id": item.get("job_id"),
                              "raw": result if isinstance(result, dict) else _safe_repr(result), "halt": True,
                              "reason": "policy_error", "policy_error": f"{type(exc).__name__}: {exc}"})
            raise
        extra = {}
        if diag is not None and reason == CANON_ERROR:
            out, reason, extra = _diagnosis_step(diag, item, result, out, reason, job_dir, rec, entry)
        _write_once(rec, {"job_id": item.get("job_id"), "raw": result if isinstance(result, dict) else repr(result),
                          "halt": reason is not None, "reason": reason, "returned_exec_status": out["exec_status"],
                          **extra})
        return out
    seam.inner, seam.cr_policy_wrapper, seam.synthetic = inner, True, False
    seam.cr_real_exec = bool(getattr(inner, "cr_real_exec", False))
    if getattr(inner, "test_command_sha256", None) is not None:
        seam.test_command_sha256 = inner.test_command_sha256
    return seam


def _diagnosis_step(diag: Diagnoser, item: dict, result: dict, out: dict, reason: str, job_dir, rec: Path,
                    entry: dict) -> tuple:
    """(out, reason, extra policy-record fields). Non-eligible / non-qualifying: unchanged (halts as today). A
    diagnostic failure: halt with exec_status policy_halt:diagnosis:<why> (labels untouched). An interrupt: the
    record is written, then re-raised."""
    job = item["job_id"]
    if job not in diag.eligible:
        return out, reason, {"diagnosis": {"qualifying": False, "why": "not an eligible screening id of the plan"}}
    why, facts = qualify(item, result, Path(job_dir), diag.cfg.target_module)
    if why is not None:
        extra = {"rendered_veto": facts["rendered_veto"]} if "rendered_veto" in facts else {}   # fix round 5 (X27)
        return out, reason, {"diagnosis": {"qualifying": False, "why": why, **extra}}
    entry["probe"] = True
    t = time.monotonic()
    try:
        diag.diagnose(item, Path(job_dir), facts)
    except BaseException as exc:              # noqa: BLE001 - every outcome but a pass is a halt or a re-raise
        if not isinstance(exc, Exception):    # interrupt: keep the fact write-once, then re-raise
            disp_p = Path(job_dir) / "dg" / "disposition.json"
            sup = ({"path": str(disp_p), "sha256": _sha(disp_p),
                    "note": "SUPERSEDED: the diagnosis was interrupted after this disposition was written; the item "
                            "halted and the disposition does not apply (review M8)"} if disp_p.is_file() else None)
            _write_once(rec, {"job_id": job, "raw": result, "halt": True, "reason": "diagnosis_interrupted",
                              "interrupt": f"{type(exc).__name__}: {exc}", "diagnosis": {"qualifying": True},
                              "superseded_disposition": sup})
            raise
        h = exc if isinstance(exc, DiagnosisHalt) else DiagnosisHalt(      # review M7: one structured halt record
            f"error:{type(exc).__name__}", error=f"{type(exc).__name__}: {exc}")
        entry["diagnostic_s"] = round(time.monotonic() - t, 3)
        new = f"diagnosis:{h.why}"
        _write_once(Path(job_dir) / "dg" / "diagnosis_halt.json" if (Path(job_dir) / "dg").is_dir()
                    else Path(job_dir) / "diagnosis_halt.json",
                    {"job_id": job, "why": h.why, "facts": h.facts, "frames_tail": h.facts.get("frames_tail"),
                     "qualification": facts, "policy_version": POLICY_VERSION, "at": _now()})
        entry["halt"] = new
        o = dict(out)
        o["policy"] = dict(out["policy"], reason=new, canonical_reason=reason)
        o["exec_status"] = f"policy_halt:{new}"
        return o, new, {"diagnosis": {"qualifying": True, "halt": h.why, **({"error": h.facts["error"]}
                                                                           if "error" in h.facts else {})}}
    entry["diagnostic_s"] = round(time.monotonic() - t, 3)
    entry["disposition"] = DISPOSITION
    o = dict(result)                          # every canonical field, label / guard_status / raw included, unchanged
    o["driver_disposition"] = DISPOSITION
    o["diagnosis"] = {"disposition": str(Path(job_dir) / "dg" / "disposition.json"),
                      "disposition_sha256": _sha(Path(job_dir) / "dg" / "disposition.json"),
                      "policy_version": POLICY_VERSION}
    o["policy"] = {"halt": False, "reason": None, "original_exec_status": result.get("exec_status"),
                   "canonical_reason": reason, "disposition": DISPOSITION}
    return o, None, {"diagnosis": {"qualifying": True, "disposition": DISPOSITION,
                                   "record": o["diagnosis"]["disposition"],
                                   "sha256": o["diagnosis"]["disposition_sha256"]}}


PROTOCOL = {
    "C1": "exact calibration ids: the EXTERNAL sampling plan v2's calibration_batch (two-strata midpoint rule, "
          "recomputed and verified against the inventories; 15c-P2), in order; one config per session; 15c-P3 "
          "(policy/2): every earlier config (discover order) must pass a verified lineage - a policy/2 chain, the "
          "legacy bridge or the retained-halt waiver - AND a reviewer acceptance record under the same stage B GO; "
          "no --review-ref, no mtime selection",
    "C2": "the CLI imports the harness from --src-root (not in a git tree; manifest-verified bytes, its path) and runs "
          "real_exec wrapped only by the explicit policy seam (command tag kept, never synthetic); the driver's own "
          "sha256 is in every report",
    "C3": "one session root per config (session-000), completion on the same session clock (run_completion "
          "session_root), run_batch's HARD fence (405 s) per candidate, and for a plan-eligible candidate the "
          "driver's earlier 645 s admission fence on the same clock (15c-P2); a fence refusal is reported, never "
          "resumed",
    "C4": "only screening survivors go to completion, over ALL the module's shards (full pool via run_completion); "
          "whole-module selectors have none; no completion retry",
    "C5": "stop on the first stop / timeout / cleanup uncertainty / drift / exception / policy halt; never "
          "run_retry, never resume, never rerun, never a new root; resolve_stop only for an admitted TIMEOUT_NONKILL "
          "screening timeout (15c-P3, policy/2)",
    "C6": "raw results persisted (run_batch job dirs + policy_result.json, write-once, before the halt), state / "
          "binding / pre-flight refs and measured item costs in the report, the src_root manifest verified before "
          "AND after the session",
    "C7": "one report per session; derive-cap only on a session with all its calibration items done, no stop and "
          "no unresolved stop; no non-calibration batch exists in this driver",
}


# ---------------------------------------------------------------------------------------------- stop analysis
def _kind(reason: str | None) -> str:
    r = str(reason or "")
    if r.startswith(("session_budget", "session_clock_invalid", "policy_halt:admission_fence",
                     "policy_halt:diagnosis:budget")):
        return "fence"                        # 15c-P2: the admission fence and the diagnosis budget are fences too
    if r.startswith("cleanup_uncertain"):
        return "cleanup_uncertain"
    if r.startswith("timeout"):
        return "timeout"
    if r.startswith("policy_halt"):
        return "policy_halt"
    if r.startswith(("exec_exception", "error")):
        return "error"
    return "unresolved_stop"


def _completion_stop(rec: dict) -> dict | None:
    if rec.get("refused"):                    # a shard state without the job's label: a fence refusal or an exception
        reason = rec["refused"][0].get("stop_reason")
        return {"kind": _kind(reason), "detail": f"completion shard not labelled: {rec['refused']}"}
    for a in rec.get("attempts", []):
        if a.get("stopped"):
            return {"kind": _kind(a.get("stop_reason")), "detail": f"completion stop {a.get('stop_reason')}"}
    if rec.get("pending_shards"):
        return {"kind": "unresolved_stop", "detail": f"completion pending {rec['pending_shards']}"}
    return None


def _state_view(st: dict, path: Path) -> dict:
    return {"state": str(path), "state_sha256": _sha(path) if path.is_file() else None,
            "labels": st.get("labels"), "stopped": st.get("stopped"), "stop_reason": st.get("stop_reason"),
            "done": st.get("done"), "pending": st.get("pending"), "item_s": st.get("item_s"),
            "fence_s": st.get("fence_s"), "io_margin_s": st.get("io_margin_s"),
            "session_started": st.get("session_started"), "session_root": st.get("session_root"),
            "preflight": st.get("preflight")}


def _accounting(rep: dict, entry: dict, diag, uncredited=()) -> dict:
    """P5: costs reported separately per stratum (import / runtime), probe or no probe, screening (CR) and
    diagnostic seconds; the import-invalid candidates listed on their own (NONKILL). Never raises. Fix round 6
    (R8): an ``uncredited`` id (session-clock-invalidated work) keeps its raw label / item_s as raw_label /
    raw_item_s, but its label and item_s are withheld (None) from every summary and clean timing measurement."""
    try:
        scr = rep.get("screening") or {}
        item_s, labels = scr.get("item_s") or {}, scr.get("labels") or {}
        elig = set(entry.get("eligible") or [])
        unc = set(uncredited or ())
        items = {}
        for j in rep.get("calibration_batch") or []:
            e = (diag.log if diag is not None else {}).get(j) or {}
            items[j] = {"stratum": "import" if j in elig else "runtime", "eligible": j in elig,
                        "probe": bool(e.get("probe")), "item_s": item_s.get(j), "cr_s": e.get("cr_s"),
                        "diagnostic_s": float(e.get("diagnostic_s") or 0.0), "label": labels.get(j),
                        "disposition": e.get("disposition"), "halt": e.get("halt"), "uncredited": None}
            if j in unc:
                items[j].update(uncredited="session_clock", raw_label=items[j]["label"],
                                raw_item_s=items[j]["item_s"], label=None, item_s=None)
        by = {}
        for s in ("import", "runtime"):
            xs = [v for v in items.values() if v["stratum"] == s]
            by[s] = {"ids": len(xs), "executed": sum(1 for v in xs if v["item_s"] is not None),
                     "probed": sum(1 for v in xs if v["probe"]),
                     "item_s_total": round(sum(v["item_s"] or 0.0 for v in xs), 3),
                     "item_s_max": max([v["item_s"] for v in xs if v["item_s"] is not None], default=None),
                     "diagnostic_s_total": round(sum(v["diagnostic_s"] for v in xs), 3)}
        return {"items": items, "by_stratum": by,
                "import_invalid_candidates": [j for j, v in items.items() if v["disposition"] == DISPOSITION],
                "nonkill": True,
                "note": "import-invalid candidates are NONKILL: not killed, not survived, not equivalent, never CR "
                        "'incompetent', never removed from the kept universe; item_s includes the diagnosis pair "
                        "(whole cost); no cap is derived from import errors alone"}
    except Exception as exc:                  # noqa: BLE001 - the report must still be written
        return {"error": f"{type(exc).__name__}: {exc}"}


def _completion_view(rec: dict, croot: Path) -> dict:
    recs = sorted(croot.glob("completion_record*.json"), key=lambda p: p.stat().st_mtime_ns)
    return {"label": rec.get("label"), "resolution": rec.get("resolution"),
            "pending_shards": rec.get("pending_shards"), "not_run": rec.get("not_run"),
            "refused": rec.get("refused"), "record": str(recs[-1]) if recs else None,
            "record_sha256": _sha(recs[-1]) if recs else None, "preflights": rec.get("preflights"),
            "attempts": [{k: a.get(k) for k in ("shard", "attempt_batch", "label", "guard_status", "exec_status",
                                                "stopped", "stop_reason", "state_sha256")} for a in
                         rec.get("attempts", [])]}


# ------------------------------------------------------------------------------------------------------ session
def session(src_root, work_root, config: str, *, clock=time.monotonic, go_ref: str | None = None,
            plan=PLAN_PATH, _test_exec_factory=None, _test_harness_anywhere: bool = False,
            _test_allow_git_src_root: bool = False, _test_long_paths_reader=None, _test_diag_runner=None,
            _test_protected=None, _test_coord_root=None, _test_stage_b_required=None,
            _test_legacy_bridges=None, _test_retained_halts=None, _test_policy_halts=None,
            _test_adoption=None) -> dict:
    """One calibration session. See the module docstring. ``_test_exec_factory``, ``_test_harness_anywhere``,
    ``_test_diag_runner`` and the ``_test_coord_root`` / ``_test_stage_b_required`` / ``_test_legacy_bridges`` /
    ``_test_retained_halts`` tables are TEST-ONLY (the CLI cannot pass them); the real path is real_exec with the
    --src-root harness and the diagnosis children through cr_guard.run_contained. ``plan`` is the external sampling
    plan v2 (the CLI always uses the reviewed PLAN_PATH); whatever file is given must pass validate_plan.

    15c-P3 (policy/2): ``go_ref`` names the campaign GO; its stage B record must bind this driver, the policy module,
    the plan and the acceptance records it names. Only with it may an admitted screening timeout continue. Without
    it a timeout halts as before and no earlier config can be passed (progression needs the GO's acceptances)."""
    t0 = time.monotonic()
    src_root, work_root = Path(src_root), Path(work_root)
    harness = load_harness(src_root, fresh=False, _test_harness_anywhere=_test_harness_anywhere,
                           _test_allow_git_src_root=_test_allow_git_src_root)
    base_factory = _test_exec_factory or cr_coord.real_exec
    diag_box: dict = {}
    tables = _tables(_test_legacy_bridges, _test_retained_halts, _test_policy_halts, _test_adoption)
    coord = Path(_test_coord_root) if _test_coord_root is not None else COORD_ROOT
    required = tp.STAGE_B_ACCEPTANCES if _test_stage_b_required is None else tuple(_test_stage_b_required)

    def factory(c):                          # X26: every seam is the policy seam over real_exec(c) (completion)
        return policy_seam(base_factory(c))

    def screen_factory(c):                   # 15c-P2: the screening seam also carries the diagnosis
        return policy_seam(base_factory(c), diag=diag_box["diag"])
    conf = _conf(src_root, config)
    cfg = cr_preflight.config_from_toml(conf["dir"] / "cr.toml")
    cfg_id = conf["rel"][len(EVID_REL) + 1:]
    if cfg_id in tables["policy_halts"]:          # r12D (R2): no new run, retry, resume or rerun of a retained halt
        _refuse(f"{cfg_id} is a retained policy halt (progression only): no session of it is ever run again")
    identity = cr_coord.config_identity(cfg, conf["dir"] / "cr.toml", config_id=cfg_id)
    cp = cr_preflight.copy_paths_for(src_root, cfg)
    inv_p, inv = _calibration(conf)
    items_by_id = {i["job_id"]: i for i in inv["items"]}
    pin = {inv["module_rel"]: inv["source_sha256"]}
    shards, pool = _shards(src_root, conf["module"])
    croot = work_root / _tag(cfg_id)
    budget = _path_budget(src_root, work_root, croot, items_by_id, cp, shards)
    host = _host_check(_test_long_paths_reader or _read_long_paths)
    _check_harness_budgets()
    plan_doc, entry, plan_sum = validate_plan(plan, src_root, cfg_id)              # 15c-P2: refuse on any mismatch
    stage = None
    if go_ref is not None:                                                         # 15c-P3: stage B binds the run
        stage = _check_stage(coord, go_ref, "B", "session", plan, required, work_root=work_root, src_root=src_root,
                             tables=tables, config=cfg_id)
    order = _check_order(src_root, work_root, conf, go_ref, coord=coord, plan_doc=plan_doc, plan_sum=plan_sum,
                         tables=tables, stage=stage)
    protected = protected_paths(src_root)                                          # fix round 1 (A2)
    if _test_protected is not None:                                                # TEST-ONLY synthetic fixtures
        protected = {"paths": [str(p) for p in _test_protected], "verified_from_source": {}, "test_fixtures": True}
    _check_roots(plan_doc, plan_sum, work_root)
    cal = list(entry["calibration_batch"])
    if not cal or len(cal) > SAMPLE_SIZE or any(j not in items_by_id for j in cal):
        _plan_refuse(plan_sum["path"], f"{cfg_id}: the calibration batch is empty, too long or not in the inventory")
    if croot.exists():
        _refuse(f"config root {croot} already exists: one fresh session root per session (no rerun, no retry, no "
                f"resume, no new root)")
    if stage is not None and stage.get("schema") == tp.GO_SCHEMA_V2:     # r12D (amendment 4): re-verified just
        again = _check_stage(coord, go_ref, "B", "session", plan, required, work_root=work_root,  # before any work
                             src_root=src_root, tables=tables, config=cfg_id)
        if not tp._same(again, stage):
            _refuse(f"GO {go_ref} stage B: the bindings changed between the gate and admission ({again} / {stage})")
    croot.mkdir(parents=True)
    sroot = croot / "session-000"
    probe_sha = _sha(PROBE_PATH)
    diag_box["diag"] = Diagnoser(eligible=entry["eligible"], clock=clock, session_root=sroot, src_root=src_root,
                                 copy_paths=cp, cfg=cfg, pin=pin, plan_summary=plan_sum, probe_sha=probe_sha,
                                 runner=_test_diag_runner, protected=protected["paths"])
    clock_guard = _ClockGuard(sroot)                   # fix round 5 (R6): the session clock's original identity
    diag_box["diag"].clock_guard = clock_guard
    rep = {"schema": SCHEMA, "kind": "calibration", "config_id": cfg_id, "src_root": str(src_root),
           "work_root": str(work_root), "config_root": str(croot), "session_root": str(sroot),
           "manifest": harness["manifest"], "src_root_verified": harness["src_root_verified"],
           "harness": {k: harness[k] for k in ("dir", "modules", "pinned_to_src_root")},
           "driver_sha256": _sha(__file__), "probe_sha256": probe_sha, "policy_version": POLICY_VERSION,
           "timeout_policy": {"version": TIMEOUT_POLICY, "module": str(Path(tp.__file__).resolve()),
                              "sha256": _policy_module_sha()},
           "go_ref": go_ref, "go_stage": stage, "inventory_sha256": _sha(inv_p),
           "plan": plan_sum, "bounds": expected_bounds(), "protected": protected, "probe_scope": PROBE_SCOPE,
           "identity": {k: identity[k] for k in ("config_id", "module_rel", "test_command_sha256", "cr_toml_sha256")},
           "calibration_batch": cal, "screening": None, "screening_batches": {}, "completions": {}, "stop": None,
           "continuations": [], "dispositions": {}, "screening_end": None, "screening_label": {}, "final_label": {},
           "accounting_v2": None, "session_clock": None,
           "uncredited": {"screening": {}, "completions": {}},     # fix round 6 (R8): clock-invalidated work
           "path_budget": budget, "host": host, "order": order,
           "policy": POLICY_DOC, "protocol": PROTOCOL,
           "completion_stage": (f"{len(shards)} shards: {[s['name'] for s in shards]}" if shards
                                else "none: whole-module selector"),
           "started_at": _now()}
    ctx = {"src_root": src_root, "work_root": work_root, "croot": croot, "sroot": sroot, "cfg_id": cfg_id,
           "sample": cal, "cp": cp, "identity": identity, "inv": inv, "inv_sha": _sha(inv_p), "go_ref": go_ref,
           "plan_sha": plan_sum["sha256"], "plan_path": Path(plan), "eligible": list(entry["eligible"]),
           "probe_sha": probe_sha, "clock": clock, "clock_guard": clock_guard}

    def clock_stop(where: str, bad: list) -> dict:
        return {"kind": "session_clock", "detail": f"session clock identity refused {where}: {bad} (the original "
                                                   f"10800 s parent clock is never reset; no further work)"}
    try:
        (man,) = cr_coord.write_manifests(croot, [cal], _sha(inv_p))
        admitted, n, call_items = [], 0, list(cal)
        while True:
            bid = f"{n:03d}"
            if n > 0:                                       # fix round 5 (R6): before a continuation batch starts
                bad = clock_guard.check()
                if bad:
                    rep["stop"] = clock_stop(f"before continuation batch {bid}", bad)
                    break
            try:
                st = cr_coord.run_manifest(man, inv_p, src_root=src_root, copy_paths=cp, work_root=sroot,
                                           exec_seam=screen_factory(cfg), clock=clock, config=identity, cfg=cfg,
                                           preflight_dir=conf["dir"] / "preflight")
            finally:
                _screening_views(rep, sroot, entry, diag_box["diag"])
            bad = clock_guard.check(run_started=[st.get("session_started")])     # R6: the start this batch used
            if bad:
                rep["stop"] = clock_stop(f"after batch {bid}", bad)
                _uncredit_batch(rep, sroot, bid, rep["stop"]["detail"], st=st, call_items=call_items)  # R8 / R8a
                _screening_views(rep, sroot, entry, diag_box["diag"])
                break
            rep["session_clock"] = clock_guard.view()      # the original clock identity this session ran on
            if not st.get("stopped"):
                rep["screening_end"] = {"kind": "complete"}
                break
            reason = st.get("stop_reason") or ""
            where = "calibration batch" if n == 0 else f"calibration continuation batch {bid}"
            if go_ref is None or not reason.startswith("timeout: "):
                rep["stop"] = {"kind": _kind(reason), "detail": f"{where} stopped: {reason}"}
                break
            if st.get("pending"):                           # v2 §5: a continuation needs its admission reservation
                left, need = _remaining(sroot, clock, clock_guard), continuation_reserve_s()
                if left is None or left < need:
                    rep["stop"] = {"kind": "fence", "detail": f"session_budget: a continuation batch needs {need} s "
                                                              f"of the session clock, {left} s left ({reason})"}
                    break
            out = _adjudicate(ctx, bid, admitted)
            if out.get("entry") is not None:
                rep["continuations"].append(out["entry"])
            if out["stop"] is not None:
                rep["stop"] = out["stop"]
                break
            rec = out["rec"]
            admitted.append(rec["job_id"])
            rep["dispositions"][rec["job_id"]] = tp.DISPOSITION_NONKILL
            if rec["terminal"] is True:                     # v3 D2: no empty batch, straight to completion
                rep["screening_end"] = {"kind": "terminal_timeout", "adjudication_sha256": out["sha"]}
                break
            n += 1
            man = _continuation_manifest(croot, n, rec["pending_after"], ctx["inv_sha"])
            call_items = list(rec["pending_after"])        # fix round 7 (R8a): this call's validated input
        labels = _merged(sroot, "labels")
        survivors = ([j for j in cal if labels.get(j) == "survived"] if shards else []) \
            if rep["stop"] is None else []                 # G7: the ordered, deduplicated survivor union
        for job in survivors:                 # a whole-module selector: the screening label is final (t15c_prep.md)
            bad = clock_guard.check()                       # fix round 5 (R6): before any completion work
            if bad:
                rep["stop"] = dict(clock_stop(f"before the completion of {job}", bad), job=job)
                break
            rec = cr_coord.run_completion(job, items_by_id, shards, pool_path=pool, src_root=src_root, work_root=sroot,
                                          exec_factory=factory, session_root=sroot, source_sha256=pin, clock=clock)
            view = _completion_view(rec, sroot / "completion" / job)
            view["credited"] = True
            rep["completions"][job] = view
            bad = clock_guard.check(run_started=_run_starts(sorted((sroot / "completion" / job).glob(
                "*/batch_*_state.json"))))
            if bad:                                         # R6: the start every completion shard state used
                rep["stop"] = dict(clock_stop(f"after the completion of {job}", bad), job=job)
                _uncredit_completion(rep, job, rep["stop"]["detail"])     # fix round 6 (R8): kept, never credited
                break
            stop = _completion_stop(rec)
            if stop:
                rep["stop"] = dict(stop, job=job)
                break
    except Exception as exc:                  # noqa: BLE001 - any coordinator exception ends the session, recorded
        rep["stop"] = {"kind": "exception", "detail": f"{type(exc).__name__}: {exc}"}
    except BaseException as exc:              # review m3: KeyboardInterrupt / SystemExit - report it, then re-raise
        rep["stop"] = {"kind": "interrupted", "detail": f"{type(exc).__name__}: {exc}"}
        try:
            _accounting_v2(rep, sroot, cal, shards)
            _finish(rep, croot, sroot, t0)
        except BaseException as fin:          # re-review r1-n1: never mask the interrupt; keep the failure as a note
            exc.add_note(f"interrupted-report write failed: {type(fin).__name__}: {fin}")
        raise
    _accounting_v2(rep, sroot, cal, shards)
    return _finish(rep, croot, sroot, t0)


# ---------------------------------------------------------------------- 15c-P3: policy/2 wiring (driver side)
_STATE_RE = re.compile(r"batch_([0-9]{3})_state\.json")
_RES_RE = re.compile(r"batch_([0-9]{3})_resolution\.json")
_ADJ_RE = re.compile(r"timeout_([0-9]{3})\.json")
_SPEC_RE = re.compile(r"batch_([0-9]{3})\.json")
JOB_FILES = ("guard.json", "classification.json", "policy_result.json", "cr_exec_run.json", "session.sqlite")


def _tag(cfg_id: str) -> str:
    return cfg_id.replace("/", "__")


def _tables(legacy=None, halts=None, policy_halts=None, adoption=None) -> dict:
    """The legacy-bridge, retained-halt and (r12D) retained-policy-halt identity tables and the reviewed G2 adoption
    edge: the module's hard-coded ones, or TEST-ONLY tables (unreachable from the CLI)."""
    return {"legacy": dict(tp.LEGACY_BRIDGES if legacy is None else legacy),
            "halts": dict(tp.RETAINED_HALTS if halts is None else halts),
            "policy_halts": dict(tp.RETAINED_POLICY_HALTS if policy_halts is None else policy_halts),
            "adoption": json.loads(json.dumps(tp.G2_ADOPTION if adoption is None else adoption))}


class _Capture:
    """Fix round 4 (Codex 75542098 R5): ONE byte capture per snapshot. Each evidence file is read once into bytes;
    its sha256 is of those bytes and every parse is a strict parse of the same buffer, so the facts a decision
    evaluates and the hashes it binds are of the same bytes. ``changed()`` compares the current bytes of every
    captured file (and the absence of every file seen absent) with the capture: any change after capture halts.
    It covers exactly the files read through it, nothing else (``entries()`` lists them)."""

    def __init__(self):
        self._raw, self._absent = {}, {}

    @staticmethod
    def _key(p) -> str:
        return str(Path(p).resolve())

    def read(self, p) -> bytes:
        k = self._key(p)
        if k not in self._raw:
            self._raw[k] = (Path(p), Path(p).read_bytes())
        return self._raw[k][1]

    def parse(self, p):
        return tp.strict_loads(self.read(p))

    def sha(self, p) -> str:
        return hashlib.sha256(self.read(p)).hexdigest()

    def is_file(self, p) -> bool:
        """An existence check that is itself part of the capture (a file that appears later is a change)."""
        if Path(p).is_file():
            return True
        self._absent.setdefault(self._key(p), Path(p))
        return False

    def entries(self) -> list:
        return [{"path": str(p), "sha256": hashlib.sha256(raw).hexdigest()} for _, (p, raw) in sorted(self._raw.items())]

    def changed(self) -> list:
        out = []
        for _, (p, raw) in sorted(self._raw.items()):
            try:
                if not p.is_file() or p.read_bytes() != raw:
                    out.append(str(p))
            except OSError:
                out.append(str(p))
        out += [f"{p} (appeared)" for _, p in sorted(self._absent.items()) if p.exists()]
        return out


def _states(sroot: Path, capture: "_Capture | None" = None) -> dict:
    """{batch id: parsed state} of a session root's screening batches (strict JSON; with ``capture``, parsed from
    the captured bytes - fix round 4, R5)."""
    out = {}
    for p in sorted(Path(sroot).glob("batch_*_state.json")):
        m = _STATE_RE.fullmatch(p.name)
        if m:
            out[m.group(1)] = _parse(p, capture)
    return out


def _parse(p, capture: "_Capture | None" = None):
    """A strict JSON read: from the capture's one buffer when one is given (fix round 4, R5)."""
    return capture.parse(p) if capture is not None else tp.read_strict(p)


def _merged(sroot: Path, key: str) -> dict:
    out = {}
    for s in _states(sroot).values():
        out.update(s.get(key) or {})
    return out


def _screening_views(rep: dict, sroot: Path, entry: dict, diag) -> None:
    sp = sroot / "batch_000_state.json"
    if sp.is_file():
        rep["screening"] = _state_view(json.loads(sp.read_text(encoding="utf-8")), sp)
    for p in sorted(sroot.glob("batch_*_state.json")):
        m = _STATE_RE.fullmatch(p.name)
        if m:
            rep["screening_batches"][m.group(1)] = _state_view(json.loads(p.read_text(encoding="utf-8")), p)
    merged = {"screening": {"item_s": {}, "labels": {}}, "calibration_batch": rep.get("calibration_batch")}
    for v in rep["screening_batches"].values():
        merged["screening"]["item_s"].update(v.get("item_s") or {})
        merged["screening"]["labels"].update(v.get("labels") or {})
    rep["accounting"] = _accounting(merged, entry, diag, uncredited=_uncredited_ids(rep))


UNCREDITED_LABEL = "uncredited:session_clock"           # fix round 6 (R8): a raw outcome withheld from all credit


def _invalid_membership(st, call_items) -> tuple:
    """Fix round 7 (Codex 87b0687 R8a): (job ids the clock check invalidates, source) from what the driver ALREADY
    holds - the state run_manifest returned (its attempted ids: labels / results / done / quarantined, in batch
    order) or else the validated call input (every item of the batch); never from a later best-effort re-read of the
    evidence, so a failed read can never empty the invalidation set. Unattempted members stay unattempted (P)."""
    items = [j for j in (call_items or []) if isinstance(j, str)]
    try:
        batch = st["batch"]
        att = set(st.get("labels") or {}) | set(st.get("results") or {}) | set(st.get("done") or []) | \
            set(st.get("quarantined") or [])
        if type(batch) is list and all(isinstance(j, str) for j in batch) and (not items or set(batch) <= set(items)):
            return [j for j in batch if j in att], "returned_state"
    except (TypeError, KeyError, AttributeError):
        pass
    return list(items), "call_input"


def _uncredit_batch(rep: dict, sroot: Path, bid: str, why: str, st=None, call_items=None) -> None:
    """Fix round 6 (Codex 9444a43 R8): the WHOLE output of batch ``bid`` is invalidated by the session clock check.
    Its raw evidence stays untouched on disk; the report records the batch, its state's bytes and every raw label it
    holds, and the accounting withholds all credit from them (never 'never attempted', never K / S / T / clean).
    Fix round 7 (R8a): the invalidated membership (``jobs``) comes from the returned state ``st`` / the call input
    (_invalid_membership), independently of this best-effort evidence re-read; a read failure is recorded
    (``state_sha256`` "unreadable: ...", empty ``raw_labels``) and never empties the exclusion. When no membership
    can be established at all, every sample id is withheld (``membership`` "unknown"), never an empty set."""
    jobs, source = _invalid_membership(st, call_items)
    if not jobs and not call_items and not isinstance(st, dict):
        jobs, source = list(rep.get("calibration_batch") or []), "unknown: the whole sample is withheld"
    p = Path(sroot) / f"batch_{bid}_state.json"
    try:
        raw = p.read_bytes()
        labels = dict(tp.strict_loads(raw).get("labels") or {})
        sha = hashlib.sha256(raw).hexdigest()
    except (OSError, tp.StrictJSONError, AttributeError) as exc:
        labels, sha = {}, f"unreadable: {type(exc).__name__}"
    rep["uncredited"]["screening"][bid] = {"by": "session_clock", "detail": why, "jobs": jobs, "membership": source,
                                           "state": str(p), "state_sha256": sha, "raw_labels": labels}


def _uncredit_completion(rep: dict, job: str, why: str) -> None:
    """Fix round 6 (R8): survivor ``job``'s completion is invalidated by the session clock check. The view and the
    record stay (raw outcome kept, ``credited`` False); its final label is withheld (uncompleted, never K / S)."""
    view = rep["completions"].get(job) or {}
    view["credited"] = False
    rep["uncredited"]["completions"][job] = {"by": "session_clock", "detail": why, "raw_label": view.get("label"),
                                             "record": view.get("record"),
                                             "record_sha256": view.get("record_sha256")}


def _uncredited_ids(rep: dict) -> set:
    """Every screening id whose raw outcome the session clock check invalidated (fix round 6, R8), from the DURABLE
    invalidated membership ``jobs`` (fix round 7, R8a) - never from the best-effort ``raw_labels`` evidence."""
    return {j for b in ((rep.get("uncredited") or {}).get("screening") or {}).values()
            for j in (b.get("jobs") or [])}


def _accounting_v2(rep: dict, sroot: Path, cal: list, shards) -> None:
    """v2 §7 / v3 D3, from the module (never raises: the report must still be written). Fix round 6 (R8): work the
    session clock check invalidated is never credited - its screening ids carry UNCREDITED_LABEL (a distinct raw-
    outcome-withheld disposition: not K / S / T, not 'never run' P), and an uncredited completion gives no final
    label (uncompleted, not S); the raw outcomes are kept in rep["uncredited"] and on disk."""
    try:
        states = _states(sroot) if Path(sroot).is_dir() else {}
        labels, quarantined, invalid = {}, [], []
        for s in states.values():
            labels.update(s.get("labels") or {})
            quarantined += list(s.get("quarantined") or [])
            invalid += import_invalid_ids(s)
        unc = _uncredited_ids(rep)
        labels.update({j: UNCREDITED_LABEL for j in unc})
        invalid = [j for j in invalid if j not in unc]
        unc_comp = set((rep.get("uncredited") or {}).get("completions") or {})
        final = {j: c.get("label") for j, c in rep.get("completions", {}).items()
                 if j not in unc_comp and c.get("credited") is not False}
        acc = tp.accounting(cal, labels, final, quarantined=quarantined, import_invalid=invalid, shards=bool(shards))
        rep["accounting_v2"] = acc
        rep["screening_label"], rep["final_label"] = acc["screening_label"], acc["final_label"]
        if isinstance(rep.get("accounting"), dict):           # fix round 1 (finding 4, v2 §7)
            rep["accounting"]["timing_censored"] = acc["T"] > 0
            rep["accounting"]["timing_note"] = (
                "censored: T > 0 - this timing summary is neither representative nor worst-case (v2 §7)"
                if acc["T"] > 0 else "no timeout: the timing summary is not censored")
    except Exception as exc:                  # noqa: BLE001
        rep["accounting_v2"] = {"error": f"{type(exc).__name__}: {exc}"}
        # round 11 (finding 4): an unaccounted session is never clean - a recorded stop (the CLI exits non-zero)
        if rep.get("stop") is None:
            rep["stop"] = {"kind": "accounting_error", "detail": f"accounting_v2 failed: {type(exc).__name__}: {exc}"}
        else:
            rep["stop"]["accounting_error"] = f"{type(exc).__name__}: {exc}"


_UNSET = object()
CLOCK_KEYS = frozenset({"schema", "started", "session_length_s"})     # cr_coord._session_start's record


class _ClockGuard:
    """Fix round 5 (Codex c5b5ca7 R6): the IDENTITY of the shared session clock record <session root>/session.json
    (written once by the frozen harness, cr_coord._session_start, which every later run_batch of the session -
    continuation batches, completion shards - re-reads for its start). A record is valid only if it strict-parses
    to exactly {schema, started, session_length_s} with the harness schema, this driver's SESSION_LENGTH_S and a
    finite start EQUAL to batch 000's persisted session_started (the start the harness actually used first). The
    first valid record seen is the ORIGINAL (its exact bytes); every later check requires those same bytes, and a
    run's persisted session_started must equal the original start. Absent / malformed / mismatched / non-finite /
    changed: problems (the caller halts). The driver never writes, resets or repairs the record.

    How the harness's own re-read is covered: the driver checks the record (bytes == original) immediately BEFORE
    every run_manifest / run_completion call, and immediately AFTER it checks that every batch state the call wrote
    persisted session_started == the original start (the harness records the start it used). A change in the
    window between the check and the harness's read is therefore detected right after the call: the session halts
    (no resolution, continuation or further completion), and that call's whole output is recorded as UNCREDITED
    (fix round 6, R8: raw outcomes kept, withheld from K / S / T, final labels and timings); within that one call the
    harness's own fences apply. This is fail-closed validation under the cooperative one-writer contract, not
    proof of authenticity."""

    def __init__(self, sroot):
        self.path = Path(sroot) / "session.json"
        self.state0 = Path(sroot) / "batch_000_state.json"
        self.origin, self.started = None, None

    def check(self, raw=None, *, started0=_UNSET, run_started=()) -> list:
        """Problems of the current (or given ``raw``) clock record; [] when it is the original identity."""
        try:
            raw = self.path.read_bytes() if raw is None else raw
        except OSError as exc:
            return [f"session clock {self.path} unreadable: {type(exc).__name__}"]
        try:
            rec = tp.strict_loads(raw)
        except tp.StrictJSONError as exc:
            return [f"session clock {self.path} is not strict JSON: {exc}"]
        if not isinstance(rec, dict) or set(rec) != CLOCK_KEYS:
            return [f"session clock {self.path} keys are not exactly {sorted(CLOCK_KEYS)}"]
        out = []
        if rec["schema"] != cr_coord.SCHEMA:
            out.append(f"session clock schema {rec['schema']!r}")
        if not tp.is_finite(rec["session_length_s"]) or rec["session_length_s"] != SESSION_LENGTH_S:
            out.append(f"session clock length {rec['session_length_s']!r} is not {SESSION_LENGTH_S}")
        if not tp.is_finite(rec["started"]):
            out.append(f"session clock start {rec['started']!r} is not finite")
        if started0 is _UNSET:
            try:
                started0 = tp.read_strict(self.state0).get("session_started")
            except (OSError, tp.StrictJSONError, AttributeError):
                started0 = None
        if not tp.is_finite(started0) or started0 != rec["started"]:
            out.append(f"session clock start {rec['started']!r} is not batch 000's original session_started "
                       f"{started0!r}")
        for s in run_started:
            if not tp.is_finite(s) or s != rec["started"]:
                out.append(f"a run used session_started {s!r}, not the original session clock start")
        if self.origin is None:
            if not out:
                self.origin, self.started = bytes(raw), rec["started"]
        elif bytes(raw) != self.origin:
            out.append(f"session clock {self.path} is not the original record (changed after it was first seen)")
        return out

    def view(self) -> dict | None:
        return None if self.origin is None else {"path": str(self.path), "started": self.started,
                                                 "sha256": hashlib.sha256(self.origin).hexdigest()}


def _run_starts(paths) -> list:
    """The persisted session_started of every batch state in ``paths`` (unreadable: None, which refuses)."""
    out = []
    for p in paths:
        try:
            out.append(tp.read_strict(p).get("session_started"))
        except (OSError, tp.StrictJSONError, AttributeError):
            out.append(None)
    return out


def _remaining(sroot: Path, clock, guard: "_ClockGuard | None" = None) -> float | None:
    """Seconds left on the session clock (session.json, the clock run_batch uses); None when invalid. Fix round 3
    (ruling c33b0e84/R3): a non-finite, bool or non-numeric clock or start, a clock that raises, or a reversed clock
    is invalid (no continuation) - a NaN never compares as 'enough time'. Fix round 5 (R6): with ``guard``, the
    record must also be the original clock identity (else None)."""
    try:
        if guard is not None and guard.check():
            return None
        started = tp.read_strict(Path(sroot) / "session.json")["started"]
        now = clock()
    except Exception:                         # noqa: BLE001 - unreadable / raising: no continuation
        return None
    if not tp.is_finite(started) or not tp.is_finite(now) or now < started:
        return None
    return float(SESSION_LENGTH_S) - (float(now) - float(started))


def _continuation_manifest(croot: Path, n: int, items: list, inventory_sha256: str) -> Path:
    """batch_<n>.json for continuation batch n (cr_coord's manifest shape), write-once."""
    p = Path(croot) / f"batch_{n:03d}.json"
    tp.write_once(p, {"schema": cr_coord.SCHEMA, "batch_index": n, "inventory_sha256": inventory_sha256,
                      "items": list(items), "policy_version": POLICY_VERSION, "timeout_policy": TIMEOUT_POLICY})
    return p


def _attempt_of(sroot: Path, job, capture: "_Capture | None" = None) -> str | None:
    """The VERIFIED attempt id of ``job`` (ruling c33b0e84/R4.3): classification.json's guard_attempt for this job,
    equal to guard.json's attempt for this job, with that attempt directory present. Anything missing or disagreeing:
    None (no identity: the event count is uncertain)."""
    try:
        jd = Path(sroot) / "jobs" / str(job)
        cl = _parse(jd / "classification.json", capture)
        it = cl["items"][0]
        a = it["raw"]["guard_attempt"]
        g = _parse(jd / "guard.json", capture)
        ok = (isinstance(a, str) and tp.HEX32.fullmatch(a) and it.get("job_id") == job and g.get("job_id") == job
              and g.get("attempt") == a and (jd / f"attempt-{a}").is_dir())
        return a if ok else None
    except Exception:                         # noqa: BLE001 - no identity: a keyless / attempt-less event
        return None


def ledger_from_disk(work_root, *, exclude, capture: "_Capture | None" = None) -> dict:
    """D4: the persisted event sources under EVERY config root of the work root - waivers, adjudications (admitted
    or refused), interrupted attempts and stopped timeouts without an adjudication or waiver - counted by
    tp.event_ledger. ``exclude`` (config_id, batch_id) is the candidate. Any unreadable record: uncertain."""
    sources = []
    try:
        roots = sorted(d for d in Path(work_root).iterdir() if d.is_dir()) if Path(work_root).is_dir() else []
        for croot in roots:
            waived = set()
            wp = croot / "halt_waiver.json"
            if wp.exists():
                w = _parse(wp, capture)
                sources.append({"source": "waiver", "key": w.get("event_key"), "disposition": "retained_halt",
                                "count": w.get("timeouts_counted"), "config_id": w.get("config_id"),
                                "batch_id": w.get("batch_id")})
                waived.add(w.get("batch_id"))
            for sroot in sorted(croot.glob("session-*")):
                adjudicated = set()
                ad = sroot / "adjudication"
                for p in sorted(ad.iterdir()) if ad.is_dir() else []:
                    m = _ADJ_RE.fullmatch(p.name)
                    if not m:
                        return {"uncertain": f"stray adjudication file {p}", "used": None, "admitted_by_config": {}}
                    a = _parse(p, capture)
                    if a.get("batch_id") != m.group(1):
                        return {"uncertain": f"{p} names batch {a.get('batch_id')}", "used": None,
                                "admitted_by_config": {}}
                    sources.append({"source": "adjudication", "key": a.get("event_key"), "disposition": a.get("result"),
                                    "config_id": a.get("config_id"), "batch_id": a.get("batch_id")})
                    adjudicated.add(m.group(1))
                for bid, s in _states(sroot, capture).items():
                    cfg = (s.get("config") or {}).get("config_id")
                    if exclude is not None and (cfg, bid) == tuple(exclude):
                        continue
                    m = tp.TIMEOUT_REASON.fullmatch(str(s.get("stop_reason")))
                    if s.get("stopped") and m and bid not in adjudicated and not (sroot.name == "session-000"
                                                                                  and bid in waived):
                        sources.append({"source": "unadjudicated", "disposition": "unadjudicated_timeout",
                                        "key": [cfg, bid, m.group(1), _attempt_of(sroot, m.group(1), capture)]})
                    elif not s.get("stopped") and s.get("pending"):
                        jobs = {p.name for p in (sroot / "jobs").iterdir()} if (sroot / "jobs").is_dir() else set()
                        att = set(s.get("results") or {}) | set(s.get("labels") or {}) | jobs
                        for j in [j for j in s.get("batch") or [] if j in att and j not in (s.get("done") or [])]:
                            sources.append({"source": "interrupted", "disposition": "interrupted",
                                            "key": [cfg, bid, j, _attempt_of(sroot, j, capture)]})
    except (OSError, ValueError, AttributeError, TypeError, KeyError) as exc:
        return {"uncertain": f"unreadable record: {type(exc).__name__}: {exc}", "used": None,
                "admitted_by_config": {}}
    return tp.event_ledger(sources)


def _binding(st: dict, job: str) -> dict:
    return {"config": st.get("config"), "harness_sha256": st.get("harness_sha256"), "copy_paths": st.get("copy_paths"),
            "copied_source_sha256": (st.get("copied_source_sha256") or {}).get(job),
            "copied_tree_sha256": (st.get("copied_tree_sha256") or {}).get(job), "preflight": st.get("preflight")}


def _snapshot(ctx: dict, bid: str, admitted: list) -> tuple:
    """v2 §3.3 step 1: read and hash every A1-A7 evidence file, recompute the binding and the ledger. Returns
    (evidence for tp.admit, {name: path} of the named evidence, the _Capture for the recheck).

    Fix round 4 (Codex 75542098 R5): every evidence file is read ONCE into the snapshot's _Capture; its hash and
    its parse come from that one buffer and every fact view below is derived from it. Captured (exactly): every
    batch state of this session; the timed-out job's guard.json, classification.json, policy_result.json,
    cr_exec_run.json and session.sqlite; the src_root hash manifest; the plan; the session clock record
    session.json (fix round 5, R6: bound by _ClockGuard to the original identity); and what the ledger and the
    import-invalid lineage read - waivers, adjudications and batch states under every config root of the work root,
    the guard / classification records behind each ledger key, and each earlier import-invalid item's disposition,
    spec, diagnosis records and policy_result.json. NOT captured: directory listings (job dirs, quarantine, attempt
    dirs, adjudication / resolution names), the copied source tree and harness files the binding recomputation
    hashes (verify_manifest and the harness checks cover those). The capture is fail-closed validation under the
    cooperative one-writer contract (any change after capture halts), not a transactional snapshot or proof of
    authenticity."""
    sroot, src_root = ctx["sroot"], ctx["src_root"]
    cap = _Capture()
    states = _states(sroot, cap)
    st = states.get(bid) or {}
    m = tp.TIMEOUT_REASON.fullmatch(str(st.get("stop_reason")))
    job = m.group(1) if m else None
    files = {"state": sroot / f"batch_{bid}_state.json", "manifest": Path(src_root) / MANIFEST_REL}
    cap.read(files["state"])
    cap.read(files["manifest"])
    if cap.is_file(sroot / "session.json"):        # fix round 5 (R6): the clock record is evidence too
        files["session"] = sroot / "session.json"
        cap.read(files["session"])
    rec = {"sha256": {}, "attempt_dirs": [], "attempt_dir_under_job": False}
    if job is not None:
        jd = sroot / "jobs" / job
        for name in JOB_FILES:
            p = jd / name
            if cap.is_file(p):
                files[name] = p
                rec["sha256"][name] = cap.sha(p)
                if name.endswith(".json"):
                    try:
                        rec[name[:-5]] = cap.parse(p)
                    except (OSError, tp.StrictJSONError) as exc:
                        rec[name[:-5]] = {"unreadable": str(exc)}
        rec["attempt_dirs"] = sorted(p.name for p in jd.iterdir() if p.is_dir() and p.name.startswith("attempt-")) \
            if jd.is_dir() else []
        try:
            ad = Path(str((rec.get("guard") or {}).get("attempt_dir"))).resolve()
            rec["attempt_dir_under_job"] = ad.parent == jd.resolve() and ad.is_dir()
        except (OSError, ValueError):
            rec["attempt_dir_under_job"] = False
    q = sroot / "quarantine"
    quarantine = sorted(p.name for p in q.iterdir()) if q.is_dir() else []
    q_ok = q.is_dir() and q.resolve().parent == sroot.resolve() and all(
        (q / n).resolve().parent == q.resolve() for n in quarantine)
    adj = sroot / "adjudication"
    adjs = []
    for p in sorted(adj.iterdir()) if adj.is_dir() else []:
        mm = _ADJ_RE.fullmatch(p.name)
        adjs.append(mm.group(1) if mm else f"stray:{p.name}")
    ress = [m2.group(1) for p in sorted(sroot.glob("batch_*_resolution.json")) for m2 in [_RES_RE.fullmatch(p.name)]
            if m2]
    try:
        verify_manifest(src_root)
        manifest_ok = True
    except _errors():
        manifest_ok = False
    cp = ctx["cp"]
    ident = json.loads(json.dumps(ctx["identity"], default=str))
    new = {"config": ident, "harness_sha256": cr_coord.harness_hashes(),
           "copy_paths": [cr_coord._posix(c) for c in cp], "copied_source_sha256": ctx["inv"]["source_sha256"],
           "copied_tree_sha256": cr_coord.map_sha256(cr_coord.copied_map(src_root, cp)),
           "preflight": st.get("preflight")}
    ev = {"config_id": ctx["cfg_id"], "batch_id": bid, "sample": list(ctx["sample"]), "states": states,
          "resolutions": ress, "adjudications": adjs,
          "job_dirs": sorted(p.name for p in (sroot / "jobs").iterdir()) if (sroot / "jobs").is_dir() else [],
          "quarantine": quarantine, "quarantine_under_session": q_ok, "job": rec,
          "binding_drift": cr_coord._binding_drift(_binding(st, job), new) if job else ["no job"],
          "manifest_verified": manifest_ok, "manifest_sha256": cap.sha(files["manifest"]),
          "diagnosis_halts": sorted(str(p.relative_to(sroot)) for p in sroot.rglob("diagnosis_halt.json")),
          "guard_deadline_s": cr_coord.BUDGETS["guard_inner_deadline_s"], "state_sha256": cap.sha(files["state"]),
          "earlier_admitted": list(admitted),
          "ledger": ledger_from_disk(ctx["work_root"], exclude=(ctx["cfg_id"], bid), capture=cap),
          # fix round 3: the plan pins at this admission boundary (Plan binding) and the end-to-end facts of every
          # earlier import-invalid done item of this batch (ruling c33b0e84/R4.1), with what they must bind
          "pin_problems": _admission_pin_problems(ctx, cap), "eligible": list(ctx.get("eligible") or []),
          "plan_sha256": ctx["plan_sha"], "probe_sha256": ctx.get("probe_sha"),
          "import_invalid": {j: _import_invalid_facts(sroot, j, cap) for j in (st.get("done") or [])
                             if (st.get("labels") or {}).get(j) == "error"},
          # fix round 5 (R6): the session clock record, captured with the rest, must be the original identity
          "clock_problems": ([] if not ctx.get("clock_guard") else
                             ["session clock record absent"] if "session" not in files else
                             ctx["clock_guard"].check(cap.read(files["session"]),
                                                      started0=(states.get("000") or {}).get("session_started")))}
    return ev, files, cap


def _admission_pin_problems(ctx: dict, capture: "_Capture | None" = None) -> list:
    """Fix round 3 (Plan binding): at execution admission the plan file must still be the validated bytes and its
    pins (driver / probe / classifier / timeout-policy module) must still hold for the running code. Fix round 4
    (R5): the hash and the parse are of one read (the snapshot's capture)."""
    try:
        p = Path(ctx["plan_path"])
        cap = capture if capture is not None else _Capture()
        if cap.sha(p) != ctx["plan_sha"]:
            return [f"the plan {p} is not the bytes validated at session start"]
        return plan_pin_problems(cap.parse(p), p)
    except Exception as exc:                  # noqa: BLE001 - unreadable plan: no admission
        return [f"the plan pins cannot be re-checked: {type(exc).__name__}: {exc}"]


def _import_invalid_facts(sroot: Path, job: str, capture: "_Capture | None" = None) -> dict:
    """Ruling c33b0e84/R4.1: the driver's recomputation of one earlier import-invalid done item's diagnosis lineage
    (paths contained in its job's dg directory, recomputed hashes, parsed records) for tp.import_invalid_problems.
    Never raises; a missing or unreadable part leaves its fact unset (the module refuses). Fix round 4 (R5): every
    record is hashed and parsed from ONE read (the snapshot's capture)."""
    cap = capture if capture is not None else _Capture()
    jd = Path(sroot) / "jobs" / str(job)
    dg = jd / "dg"
    f = {"disposition_path_ok": False, "disposition_sha256": None, "disposition": None, "spec": {}, "records": {},
         "policy_result": None, "diagnosis_halt": cap.is_file(dg / "diagnosis_halt.json") or
         cap.is_file(jd / "diagnosis_halt.json")}

    def inside(p) -> bool:
        try:
            return Path(str(p)).resolve().parent == dg.resolve() and Path(str(p)).is_file()
        except (OSError, ValueError):
            return False
    try:
        st = {}
        for s in _states(sroot, cap).values():
            if job in (s.get("done") or []):
                st = s
        res = (st.get("results") or {}).get(job) or {}
        named = Path(str((res.get("diagnosis") or {}).get("disposition")))
        dp = dg / "disposition.json"
        f["disposition_path_ok"] = dp.is_file() and inside(named) and named.resolve() == dp.resolve()
        if cap.is_file(dp):
            f["disposition_sha256"] = cap.sha(dp)
            f["disposition"] = cap.parse(dp)
        d = f["disposition"] if isinstance(f["disposition"], dict) else {}
        sp = (d.get("spec") or {}).get("path")
        f["spec"] = {"path_ok": inside(sp), "sha256": cap.sha(sp) if inside(sp) else None}
        for k in ("control", "mutated_preimport", "mutated"):
            rp = ((d.get("records") or {}).get(k) or {}).get("path")
            ok = inside(rp)
            f["records"][k] = {"path_ok": ok, "sha256": cap.sha(rp) if ok else None,
                               "body": cap.parse(rp) if ok else None}
        if cap.is_file(jd / "policy_result.json"):
            f["policy_result"] = cap.parse(jd / "policy_result.json")
    except Exception as exc:                  # noqa: BLE001 - the module refuses on what is missing
        f["error"] = f"{type(exc).__name__}: {exc}"
    return f


def _adjudicate(ctx: dict, bid: str, admitted: list) -> dict:
    """v2 §3.3 steps 1-4: snapshot, A1-A8 (the module decides), write-once adjudication (refusals too), recheck,
    resolve. Returns {"rec", "sha", "entry", "stop"}; any refusal or mismatch is a stop (no resolution).
    Fix round 4 (R5): the recheck compares the CURRENT bytes of every captured file with the snapshot's one capture
    (not a later hash pass), so a change at any time after capture - including between parse and the old final
    hash - halts with no resolution; the adjudication records the captured hashes (``snapshot``, ``captured``)."""
    sroot = ctx["sroot"]
    ev, files, cap = _snapshot(ctx, bid, admitted)
    if ev.get("clock_problems"):                    # fix round 5 (R6): no admission on a moved session clock
        return {"rec": None, "sha": None, "entry": None,
                "stop": {"kind": "session_clock", "detail": f"session clock identity refused at the snapshot of batch "
                                                            f"{bid}: {ev['clock_problems']}; not adjudicated, not resolved"}}
    rec = tp.admit(ev)
    full = dict(rec, policy_version=POLICY_VERSION, timeout_policy=TIMEOUT_POLICY,
                timeout_policy_sha256=_policy_module_sha(), driver_sha256=_sha(__file__), go_ref=ctx["go_ref"],
                stage="B", plan_sha256=ctx["plan_sha"], written_at=_now(),
                snapshot={k: {"path": str(p), "sha256": cap.sha(p)} for k, p in files.items()},
                captured=cap.entries())
    ap = sroot / "adjudication" / f"timeout_{bid}.json"
    sha = tp.write_once(ap, full)
    if rec.get("result") != "admitted":
        bad = sorted(k for k, v in (rec.get("checks") or {}).items() if not v.get("ok"))
        return {"rec": rec, "sha": sha, "entry": None,
                "stop": {"kind": "timeout", "detail": f"timeout adjudication refused ({bad}) for batch {bid}: "
                                                      f"{(ev['states'].get(bid) or {}).get('stop_reason')}",
                         "adjudication": str(ap), "adjudication_sha256": sha}}
    changed = [f"session clock record {p}" if Path(p.split(" (")[0]).name == "session.json" else p
               for p in cap.changed()]
    guard = ctx.get("clock_guard")
    if not changed and guard is not None:               # fix round 5 (R6): the clock identity, again, before resolving
        changed = [f"session clock: {p}" for p in guard.check()]
    if changed:                                     # step 3: never resolve on evidence that moved after capture
        return {"rec": rec, "sha": sha, "entry": None,
                "stop": {"kind": "timeout", "detail": f"timeout adjudication recheck failed for batch {bid}: "
                                                      f"{changed} changed after the snapshot; not resolved",
                         "adjudication": str(ap), "adjudication_sha256": sha}}
    res_p, res_sha = _resolve_admitted(sroot, bid, ctx["go_ref"], sha, ev["state_sha256"])
    entry = {"batch_id": bid, "job_id": rec["job_id"], "attempt_id": rec["attempt_id"],
             "adjudication": str(ap.relative_to(sroot)).replace("\\", "/"), "adjudication_sha256": sha,
             "resolution": res_p.name, "resolution_sha256": res_sha, "terminal": rec["terminal"],
             "pending_after": rec["pending_after"]}
    return {"rec": rec, "sha": sha, "entry": entry, "stop": None}


def _resolve_admitted(sroot: Path, bid: str, go_ref: str, adj_sha: str, state_sha: str) -> tuple:
    """v2 §3.3 step 4: the ONLY resolve_stop call in this driver - an admitted TIMEOUT_NONKILL screening stop.
    The resolution's state_sha256 must be the snapshot's."""
    p = cr_coord.resolve_stop(sroot, bid, by=f"driver:{TIMEOUT_POLICY} under GO {go_ref}",
                              note=f"adjudication sha256={adj_sha}")
    if tp.read_strict(p).get("state_sha256") != state_sha:
        _refuse(f"the resolution of batch {bid} is not bound to the snapshot's state bytes")
    return Path(p), _sha(p)


def _stage_path(coord: Path, go_ref: str, stage: str) -> Path:
    """The canonical stage record path <coord>/s1_t15c_policy2_go/<go_ref>/stage_<A|B>.json."""
    return Path(coord) / GO_DIR / go_ref / f"stage_{stage}.json"


def _stage_current(stage: str, coord: Path, plan_path: Path, plan_doc: dict, *, work_root, src_root, tables: dict,
                   required, config) -> dict:
    """Fix round 3 (review R3): the DRIVER's recomputation of every value a stage record binds (never read from the
    record): canonical roots, code / plan bytes, the plan's inventory map, the src_root manifest, the allowlisted
    configs, the bounds, and for stage B the bridge / waiver bytes of the bridged / waived configs."""
    def h(p):
        return _sha(p) if Path(p).is_file() else None
    configs = [c.get("config") for c in plan_doc.get("configs") or [] if isinstance(c, dict)]
    cur = {"roots": {"work_root": str(Path(work_root).resolve()), "src_root": str(Path(src_root).resolve()),
                     "coord_root": str(Path(coord).resolve())},
           "driver_sha256": _sha(__file__), "timeout_policy_sha256": _policy_module_sha(),
           "plan_sha256": _sha(plan_path),
           "inventory_sha256": {c.get("config"): c.get("inventory_sha256") for c in plan_doc.get("configs") or []
                                if isinstance(c, dict)},
           "source_manifest_sha256": h(Path(src_root) / MANIFEST_REL), "config": config}
    if stage == "A":
        cur.update(configs={"bridge-legacy": sorted(tables["legacy"]), "waive-halt": sorted(tables["halts"])},
                   bounds=dict(tp.STAGE_A_BOUNDS))
    else:
        req = list(required)
        wr = Path(work_root)
        cur.update(configs=configs[len(req):] if configs[:len(req)] == req else None,
                   bounds=tp.stage_b_bounds(continuation_reserve_s()),
                   bridge_sha256={c: h(wr / _tag(c) / "legacy_bridge.json") for c in req if c in tables["legacy"]},
                   waiver_sha256={c: h(wr / _tag(c) / "halt_waiver.json") for c in req if c in tables["halts"]})
    return cur


def _read_stage(coord: Path, go_ref: str, stage: str, action) -> tuple:
    """ONE read of a stage record (fix round 2, R1): (path, raw sha256, parsed record)."""
    p = _stage_path(coord, go_ref, stage)
    if not p.is_file():
        _refuse(f"GO {go_ref}: no stage {stage} record {p}: {action or 'stage B'} is not authorized")
    raw = p.read_bytes()
    try:
        rec = tp.strict_loads(raw)
    except tp.StrictJSONError as exc:
        _refuse(f"GO {go_ref} stage {stage} record {p} is not strict JSON: {exc}")
    return p, hashlib.sha256(raw).hexdigest(), rec


def _check_stage(coord: Path, go_ref, stage: str, action: str, plan, required, *, work_root, src_root,
                 tables: dict, config) -> dict:
    """The two-stage GO (Codex 9f68eb98; fix round 3, review R3 / ruling c33b0e84/R1):
    <coord>/<GO_DIR>/<go_ref>/stage_<stage>.json must authorize ``action`` for ``config`` and bind the canonical
    roots, this driver, the policy module, the plan (whose own pins must hold - Plan binding), its inventory map, the
    src_root manifest, the allowlisted configs and the bounds. Stage B also binds the bytes of the stage A record
    (which must itself validate as stage A), the bridge / waiver bytes and the acceptance records, whose hashes must
    recompute. Read-only: a stage record is never rewritten here."""
    if not isinstance(go_ref, str) or not GO_REF.fullmatch(go_ref):
        _refuse(f"GO reference {go_ref!r} is not a valid GO id")
    p, raw_sha, rec = _read_stage(coord, go_ref, stage, action)
    try:
        plan_doc = tp.read_strict(Path(plan))
    except (OSError, tp.StrictJSONError) as exc:
        _refuse(f"GO {go_ref} stage {stage}: the plan {plan} is unreadable: {exc}")
    pins = plan_pin_problems(plan_doc, plan)
    if pins:
        _refuse(f"GO {go_ref} stage {stage} refused: the plan's pins do not hold for the running code: {pins}")
    if isinstance(rec, dict) and rec.get("schema") == tp.GO_SCHEMA_V2:          # r12D: a successor (adopting) GO
        return _check_stage2(coord, go_ref, stage, action, plan, plan_doc, p, raw_sha, rec, work_root=work_root,
                             src_root=src_root, tables=tables, config=config)
    kw = dict(work_root=work_root, src_root=src_root, tables=tables, required=required)
    cur = _stage_current(stage, coord, Path(plan), plan_doc, config=config, **kw)
    out = {"go_ref": go_ref, "stage": stage, "record": str(p), "sha256": raw_sha}
    if stage == "B":
        pa, a_sha, rec_a = _read_stage(coord, go_ref, "A", None)
        bad_a = tp.go_stage_problems(rec_a, go_ref=go_ref, stage="A", action=None,
                                     current=_stage_current("A", coord, Path(plan), plan_doc, config=None, **kw),
                                     required_acceptances=tuple(required))
        if bad_a:
            _refuse(f"GO {go_ref} stage B refused: its stage A record {pa} does not validate: {bad_a}")
        cur["stage_a_sha256"] = a_sha
        out["stage_a_sha256"] = a_sha
    bad = tp.go_stage_problems(rec, go_ref=go_ref, stage=stage, action=action, current=cur,
                               required_acceptances=tuple(required))
    if isinstance(rec, dict) and isinstance(rec.get("configs"), list) and \
            set(map(str, rec["configs"])) & set(tables["policy_halts"]):           # r12D (R2): never run again
        bad = list(bad) + [f"stage B lists a retained policy halt {sorted(set(map(str, rec['configs'])) & set(tables['policy_halts']))}"]
    if bad:
        _refuse(f"GO {go_ref} stage {stage} refused: {bad}")
    if stage == "B":
        for cid, h in sorted(rec["acceptance_sha256"].items()):
            ap = Path(coord) / ACCEPT_DIR / go_ref / f"{_tag(cid)}.json"
            if not ap.is_file() or _sha(ap) != h:
                _refuse(f"GO {go_ref} stage B: the acceptance record of {cid} ({ap}) is not the bytes it binds")
    return out


def _hash_or_none(p) -> str | None:
    return _sha(p) if Path(p).is_file() else None


def _adoption_facts(coord: Path, work_root, tables: dict) -> dict:
    """r12D (R3, amendment 4): the driver's on-disk recomputation behind the ONE adoption edge, located from the
    REVIEWED edge table (never from a record): the predecessor stage A / B bytes (one read each: sha256 + strict
    parse), the predecessor GO and acceptance directory listings, the adopted bridge / waiver / acceptance bytes,
    the trial report / state bytes and the predecessor plan bytes. Read-only; missing or unreadable is None."""
    e = tables["adoption"]
    f = {"stage": {}, "go_dir_entries": None, "acceptance_dir_entries": None, "adopted": None, "trial": None,
         "plan_sha256": None}
    try:
        pred = e["predecessor_go_ref"]
        if not isinstance(pred, str) or not GO_REF.fullmatch(pred):
            return dict(f, error=f"predecessor go_ref {pred!r} is not a valid GO id")
        for st in ("A", "B"):
            sp = _stage_path(coord, pred, st)
            x = {"sha256": None, "record": None}
            if sp.is_file():
                raw = sp.read_bytes()
                x["sha256"] = hashlib.sha256(raw).hexdigest()
                try:
                    x["record"] = tp.strict_loads(raw)
                except tp.StrictJSONError as exc:
                    x["error"] = str(exc)
            f["stage"][st] = x
        gd, ad = Path(coord) / GO_DIR / pred, Path(coord) / ACCEPT_DIR / pred
        f["go_dir_entries"] = sorted(q.name for q in gd.iterdir()) if gd.is_dir() else None
        f["acceptance_dir_entries"] = sorted(q.name for q in ad.iterdir()) if ad.is_dir() else None
        wr = Path(work_root)
        adopted = e["adopted"]
        f["adopted"] = {"bridge": {c: _hash_or_none(wr / _tag(c) / "legacy_bridge.json") for c in adopted["bridge"]},
                        "waiver": {c: _hash_or_none(wr / _tag(c) / "halt_waiver.json") for c in adopted["waiver"]},
                        "acceptance": {c: _hash_or_none(ad / f"{_tag(c)}.json") for c in adopted["acceptance"]}}
        cid = e["trial"]["config_id"]
        ph = tables["policy_halts"].get(cid)
        if isinstance(ph, dict):
            f["trial"] = {"config_id": cid, "report_sha256": _hash_or_none(wr / ph["report_rel"]),
                          "state_sha256": _hash_or_none(wr / ph["state_rel"])}
        f["plan_sha256"] = _hash_or_none(TOOLS_DIR / e["predecessor_identities"]["plan_rel"])
    except (OSError, KeyError, TypeError, AttributeError) as exc:
        f["error"] = f"{type(exc).__name__}: {exc}"
    return f


def _stage2_current(stage: str, coord: Path, plan_path: Path, plan_doc: dict, *, work_root, src_root, tables: dict,
                    required, config, facts: dict) -> dict:
    """r12D: the driver's recomputation of everything an s1-t15c-go-stage/2 record binds (never read from it)."""
    cur = _stage_current(stage, coord, plan_path, plan_doc, work_root=work_root, src_root=src_root, tables=tables,
                         required=required, config=config)
    pp = plan_doc.get("predecessor_plan")
    cur.update(adoption=tables["adoption"], adoption_facts=facts, policy_halts=tables["policy_halts"],
               plan_predecessor_sha256=pp.get("sha256") if isinstance(pp, dict) else None)
    if stage == "A":
        cur.update(configs={"retain-policy-halt": sorted(tables["policy_halts"])}, bounds=dict(tp.STAGE_A_BOUNDS))
    else:
        cur["retention_sha256"] = {c: _hash_or_none(Path(work_root) / _tag(c) / tp.RETENTION_FILE)
                                   for c in tables["policy_halts"]}
    return cur


def _check_stage2(coord: Path, go_ref, stage: str, action, plan, plan_doc: dict, p: Path, raw_sha: str, rec: dict, *,
                  work_root, src_root, tables: dict, config) -> dict:
    """r12D (R3, amendments 3/4): the successor GO gate. The stage record must be s1-t15c-go-stage/2 with the ONE
    reviewed adoption edge, re-verified on disk (G1 stage A / B bytes and /1 shape, adopted outputs / acceptances,
    trial report / state, the G1 plan) at EVERY gate, plus every current-code check of /1. Stage B also needs a /2
    stage A (whose bytes it binds and whose edge it repeats), the retention bytes and the acceptance bytes of exactly
    the retained prefix (journal, locks, trial); it allows only the configs after that prefix. Read-only."""
    names = [c.get("config") for c in plan_doc.get("configs") or [] if isinstance(c, dict)]
    e = tables["adoption"]
    acc = ((e.get("adopted") or {}).get("acceptance") or {}) if isinstance(e, dict) else {}
    required = [c for c in names if c in acc or c in tables["policy_halts"]]
    facts = _adoption_facts(coord, work_root, tables)

    def cur_for(st, cfg):
        return _stage2_current(st, coord, Path(plan), plan_doc, work_root=work_root, src_root=src_root,
                               tables=tables, required=required, config=cfg, facts=facts)
    cur = cur_for(stage, config)
    out = {"go_ref": go_ref, "stage": stage, "record": str(p), "sha256": raw_sha, "schema": tp.GO_SCHEMA_V2}
    if stage == "B":
        pa, a_sha, rec_a = _read_stage(coord, go_ref, "A", None)
        bad_a = tp.go_stage2_problems(rec_a, go_ref=go_ref, stage="A", action=None, current=cur_for("A", None),
                                      required=required)
        if bad_a:
            _refuse(f"GO {go_ref} stage B refused: its stage A record {pa} does not validate: {bad_a}")
        cur.update(stage_a_sha256=a_sha, stage_a_adoption=rec_a.get("adoption") if isinstance(rec_a, dict) else None)
        out["stage_a_sha256"] = a_sha
    bad = tp.go_stage2_problems(rec, go_ref=go_ref, stage=stage, action=action, current=cur, required=required)
    if bad:
        _refuse(f"GO {go_ref} stage {stage} refused: {bad}")
    if stage == "B":
        for cid, h in sorted(rec["acceptance_sha256"].items()):
            ap = Path(coord) / ACCEPT_DIR / go_ref / f"{_tag(cid)}.json"
            if not ap.is_file() or _sha(ap) != h:
                _refuse(f"GO {go_ref} stage B: the acceptance record of {cid} ({ap}) is not the bytes it binds")
    out.update(adoption=json.loads(json.dumps(rec["adoption"])), required=list(required))
    return out


def create_go_stage(coord, rec: dict) -> Path:
    """Fix round 3 (ruling c33b0e84/R1): write-once creation of a stage record at its canonical path; creation
    REFUSES an existing destination (a change of scope or code needs a new reviewed go_ref, never an overwrite).
    Library-only, never a CLI subcommand, and it confers NO authority: it checks only that the record names a valid
    go_ref, stage and the schema; whether it authorizes anything is decided at every gate by _check_stage, and its
    free-text decision / authorization references are recorded, never treated as authority."""
    if not isinstance(rec, dict) or rec.get("schema") not in (tp.GO_SCHEMA, tp.GO_SCHEMA_V2) or \
            rec.get("stage") not in ("A", "B") or \
            not isinstance(rec.get("go_ref"), str) or not GO_REF.fullmatch(rec["go_ref"]):
        _refuse(f"create_go_stage: not an {tp.GO_SCHEMA} / {tp.GO_SCHEMA_V2} record with a valid go_ref / stage: "
                f"refused")
    p = _stage_path(Path(coord), rec["go_ref"], rec["stage"])
    if p.exists():
        _refuse(f"create_go_stage: {p} already exists: a stage record is write-once (new go_ref for new scope)")
    try:
        tp.write_once(p, rec)
    except FileExistsError:
        _refuse(f"create_go_stage: {p} already exists: a stage record is write-once")
    return p


def _report_facts(work_root: Path, croot: Path, rel: str = "report_session-000.json", base: Path | None = None) -> dict:
    """The report at <base or croot>/<rel>; its screening state must recompute AND lie in the config root
    (fix round 1, finding 10: croot, not the work root)."""
    rp = Path(base if base is not None else croot) / rel
    f = {"path": str(rp), "sha256": _sha(rp) if rp.is_file() else None, "report": None, "state_sha256_ok": False,
         "under_work_root": rp.resolve().is_relative_to(Path(work_root).resolve())}
    try:
        f["report"] = tp.read_strict(rp)
        scr = f["report"].get("screening") or {}
        sp = Path(str(scr.get("state")))
        f["state_sha256_ok"] = sp.is_file() and _sha(sp) == scr.get("state_sha256") and \
            sp.resolve().is_relative_to(Path(croot).resolve())
    except (OSError, tp.StrictJSONError, AttributeError) as exc:
        f["error"] = str(exc)
    return f


def _identity_view(src_root: Path, cid: str) -> dict | None:
    """The report-shaped identity of config ``cid`` recomputed from the src_root (cr.toml + test command)."""
    try:
        conf = _conf(Path(src_root), cid)
        cfg = cr_preflight.config_from_toml(conf["dir"] / "cr.toml")
        idn = cr_coord.config_identity(cfg, conf["dir"] / "cr.toml", config_id=cid)
        return json.loads(json.dumps({k: idn[k] for k in ("config_id", "module_rel", "test_command_sha256",
                                                          "cr_toml_sha256")}, default=str))
    except _errors() + (OSError, KeyError, ValueError):
        return None


def _chain_facts(src_root: Path, croot: Path, cid: str, sample: list, current: dict) -> dict:
    """Everything tp.chain_problems needs for one earlier policy/2 config, read from disk (no mtime, no glob-first).
    Fix round 4 (Codex 75542098): R5 - every record is read ONCE (a _Capture): the hashes bound and the facts parsed
    are of the same bytes; R4 - the batch specs are PARSED (items, inventory binding, not only their names), and each
    completion record named by the report is parsed and handed over with its binding facts (contained in its job's
    completion dir, the only record there, the bytes the report binds), plus the module's full shard set and the
    frozen pool's identity, so the module can recompute the clean full-pool outcome. Round 4b: also the lineage
    facts of every earlier import-invalid done item (_import_invalid_facts through the SAME capture)."""
    cap = _Capture()
    sroot = croot / "session-000"

    def parsed(p):
        try:
            return cap.parse(p)
        except (OSError, tp.StrictJSONError):
            return None
    reports = sorted(p.name for p in croot.glob("report_session-*.json"))
    rep = parsed(croot / reports[0]) if len(reports) == 1 else None
    states = _states(sroot, cap) if sroot.is_dir() else {}
    adjs, ress = {}, {}
    ad = sroot / "adjudication"
    for p in sorted(ad.iterdir()) if ad.is_dir() else []:
        m = _ADJ_RE.fullmatch(p.name)
        adjs[m.group(1) if m else f"stray:{p.name}"] = (parsed(p), cap.sha(p))
    for p in sorted(sroot.glob("batch_*_resolution.json")):
        m = _RES_RE.fullmatch(p.name)
        if m:
            ress[m.group(1)] = cap.parse(p)
    specs = {}
    for p in sorted(croot.glob("batch_*.json")):
        m = _SPEC_RE.fullmatch(p.name)
        if m:
            specs[m.group(1)] = parsed(p)
    comps = {}
    for j, c in ((rep or {}).get("completions") or {}).items():
        c = c if isinstance(c, dict) else {}
        rp, jd = Path(str(c.get("record"))), sroot / "completion" / str(j)
        f = {"path_ok": False, "sha256_ok": False, "only_record": False, "sha256": None, "record": None}
        try:
            f["path_ok"] = rp.is_file() and rp.resolve().parent == jd.resolve()
            if f["path_ok"]:
                f["sha256"] = cap.sha(rp)
                f["sha256_ok"] = f["sha256"] == c.get("record_sha256")
                f["record"] = parsed(rp)
                f["only_record"] = sorted(q.name for q in jd.glob("completion_record*.json")) == [rp.name]
        except (OSError, ValueError):
            pass
        comps[j] = f
    module = cid.split("/")[0]
    shard_specs, pool = _shards(src_root, module)
    try:
        pool_sha = cr_coord.pool_sha256(cr_coord.load_pool(pool)) if shard_specs else None
    except _errors() + (OSError, ValueError):
        pool_sha = None
    return {"report": rep, "reports": reports, "states": states, "adjudications": adjs, "resolutions": ress,
            "state_sha256": {b: cap.sha(sroot / f"batch_{b}_state.json") for b in states},
            "resolution_sha256": {b: cap.sha(sroot / f"batch_{b}_resolution.json") for b in ress},
            "batch_specs": specs, "completion_records": comps, "sample": list(sample), "current": current,
            "shards": bool(shard_specs), "completion_required": [s["name"] for s in shard_specs],
            "pool_sha256": pool_sha,
            # round 4b: every earlier import-invalid done item's lineage facts, through the SAME capture (R5)
            "import_invalid": {j: _import_invalid_facts(sroot, j, cap) for j in _import_invalid_done(states)}}


def _import_invalid_done(states: dict) -> list:
    """Round 4b: the done items of ``states`` that claim import-invalid (label error or the disposition string);
    each must then prove its lineage (tp.import_invalid_problems). Malformed parts are skipped here - the chain's
    exact partition checks refuse them."""
    out = []
    for s in states.values():
        if not isinstance(s, dict) or not isinstance(s.get("done"), list):
            continue
        labs = s.get("labels") if isinstance(s.get("labels"), dict) else {}
        res = s.get("results") if isinstance(s.get("results"), dict) else {}
        out += [j for j in s["done"] if isinstance(j, str) and (labs.get(j) == "error" or (
            isinstance(res.get(j), dict) and res[j].get("driver_disposition") == DISPOSITION))]
    return out


def _check_order(src_root: Path, work_root: Path, conf: dict, go_ref, *, coord: Path, plan_doc: dict,
                 plan_sum: dict, tables: dict, stage: dict | None = None) -> dict:
    """C1 / C7 under policy/2 (design v2 §4 as amended by v3 D1 / D4): one config at a time in discover order, and
    every earlier screening config must pass EXACTLY one verified lineage - (i) a policy/2 chain, (ii) the legacy
    bridge, (iii) the retained-halt waiver - AND the reviewer acceptance record for it under the current GO. The
    report and record files are named explicitly; nothing is chosen by modification time or a free-text reference.
    Fix rounds 4-5: the exact-coverage, completion, accounting-equality, import-invalid lineage, probe and
    captured-bytes checks are FAIL-CLOSED VALIDATION of cooperative records (any mismatch refuses), not proof of
    their authenticity."""
    mods = list(cr_preflight.MODULES) if conf["module"] in cr_preflight.MODULES else [conf["module"]]
    screens = [c for c in cr_preflight.discover(src_root, mods) if c["kind"] == "screening"]
    earlier = screens[:[c["rel"] for c in screens].index(conf["rel"])]
    status = {}
    plans = {c.get("config"): c for c in plan_doc.get("configs") or [] if isinstance(c, dict)}
    if earlier:                               # fix round 3 (Plan binding): the predecessor-chain acceptance boundary
        pins = plan_pin_problems(plan_doc, plan_sum["path"])
        if not Path(plan_sum["path"]).is_file() or _sha(plan_sum["path"]) != plan_sum["sha256"]:
            pins = pins + ["the plan file is not the bytes validated at session start"]
        if pins:
            _refuse(f"progression past {[c['rel'][len(EVID_REL) + 1:] for c in earlier]} refused: the plan's pins "
                    f"do not hold for the running code: {pins}")
    pinned_module = (plan_doc.get("timeout_policy") or {}).get("sha256")
    adoption = (stage or {}).get("adoption") if (stage or {}).get("schema") == tp.GO_SCHEMA_V2 else None
    for c in earlier:
        cid = c["rel"][len(EVID_REL) + 1:]
        croot = Path(work_root) / _tag(cid)
        if go_ref is None:
            _refuse(f"earlier config {cid} has no clean calibration report under {work_root} that this session can "
                    f"accept: policy/2 progression needs --go-ref (a stage B GO), a verified lineage and a reviewer "
                    f"acceptance record (design v2 §4, one config at a time, C1/C7)")
        legacy, halt = tables["legacy"].get(cid), tables["halts"].get(cid)
        phalt = tables["policy_halts"].get(cid)
        linked, want, pred, extra = None, ("accepted_clean", "accepted_censored"), None, {}
        if phalt is not None:                 # r12D (R2/R4/R5): the retained policy halt, only under the G2 edge
            if adoption is None:
                _refuse(f"earlier config {cid} is a retained policy halt: it passes only under a successor GO's "
                        f"validated adoption edge (s1-t15c-go-stage/2)")
            rp = croot / tp.RETENTION_FILE
            if not rp.is_file():
                _refuse(f"earlier config {cid}: no retention record {rp} (retain-policy-halt under G2 stage A first)")
            raw = rp.read_bytes()
            try:
                rrec = tp.strict_loads(raw)
            except tp.StrictJSONError as exc:
                _refuse(f"earlier config {cid}: retention record {rp} is not strict JSON: {exc}")
            r_sha = hashlib.sha256(raw).hexdigest()
            bad = tp.verify_policy_halt(rrec, _policy_halt_facts(work_root, phalt), phalt, go_ref=go_ref,
                                        stage_a_sha256=(stage or {}).get("stage_a_sha256"), adoption=adoption,
                                        allowed=tuple(tables["policy_halts"]))
            if bad:
                _refuse(f"earlier config {cid}: the retained policy halt does not verify: {bad}")
            linked, want = {"path": str(rp), "sha256": r_sha, "ok": True}, (tp.ACCEPTED_RETAINED_POLICY_HALT,)
            extra = {"retention": str(rp), "retention_sha256": r_sha, "loss": rrec["loss"],
                     "observed": rrec["observed"], "unrun_ids": rrec["unrun_ids"], "origin": rrec["origin"]}
            facts = _report_facts(work_root, croot, phalt["report_rel"], base=Path(work_root))
        elif legacy is not None:
            bp = croot / "legacy_bridge.json"
            if not bp.is_file():
                _refuse(f"earlier config {cid}: no legacy bridge {bp} (bridge-legacy under stage A first)")
            bad = tp.verify_bridge(tp.read_strict(bp), _bridge_facts(work_root, legacy), legacy, go_ref=go_ref,
                                   allowed=tuple(tables["legacy"]), adoption=adoption, rec_sha256=_sha(bp))
            if bad:
                _refuse(f"earlier config {cid}: the legacy bridge does not verify: {bad}")
            linked, want = {"path": str(bp), "sha256": _sha(bp), "ok": True}, ("accepted_legacy_clean",)
            facts = _report_facts(work_root, croot, legacy["report_rel"], base=Path(work_root))
        elif halt is not None:
            wp = croot / "halt_waiver.json"
            if not wp.is_file():
                _refuse(f"earlier config {cid}: no halt waiver {wp} (waive-halt under stage A first)")
            bad = tp.verify_waiver(tp.read_strict(wp), _waiver_facts(work_root, halt), halt, go_ref=go_ref,
                                   allowed=tuple(tables["halts"]), adoption=adoption, rec_sha256=_sha(wp))
            if bad:
                _refuse(f"earlier config {cid}: the halt waiver does not verify: {bad}")
            linked, want = {"path": str(wp), "sha256": _sha(wp), "ok": True}, ("accepted_retained_halt",)
            facts = _report_facts(work_root, croot, halt["report_rel"], base=Path(work_root))
        else:
            cur = {"policy_version": POLICY_VERSION, "go_ref": go_ref, "plan_sha256": plan_sum["sha256"],
                   "config_id": cid,
                   # fix round 1 (finding 2): the code and inputs the verified stage B record binds (_check_stage
                   # compared them with this driver / module / plan), the plan's inventory and the config identity
                   # fix round 3 (Plan binding): the module hash the plan PINS (equal to the running module's, by
                   # the pin check above)
                   "driver_sha256": _sha(__file__), "timeout_policy_sha256": pinned_module,
                   "inventory_sha256": (plans.get(cid) or {}).get("inventory_sha256"),
                   "manifest_sha256": _sha(Path(src_root) / MANIFEST_REL),
                   "stage_b_sha256": (stage or {}).get("sha256"), "identity": _identity_view(src_root, cid),
                   # round 4b (ruling c33b0e84/R4.1 at chain acceptance): what an earlier import-invalid done
                   # item's lineage must bind - the plan's eligible ids and the (plan-pinned) probe bytes
                   "eligible": list((plans.get(cid) or {}).get("eligible") or []), "probe_sha256": _sha(PROBE_PATH)}
            sample = (plans.get(cid) or {}).get("calibration_batch") or []
            cf = _chain_facts(src_root, croot, cid, sample, cur)
            bad = tp.chain_problems(cf)
            # fix round 5 (ruling, Codex c5b5ca7): a chain's diagnoses are bound to the CURRENT plan-pinned probe
            # (cur["probe_sha256"]), which is acceptable only because the plan pins were verified above and the
            # report's plan / driver / module identities are verified equal by chain_problems; a report that claims
            # another actual probe is probe drift and is refused, never silently relabelled.
            rep_probe = (cf.get("report") or {}).get("probe_sha256") if isinstance(cf.get("report"), dict) else None
            if rep_probe != cur["probe_sha256"]:
                bad = [f"the report's probe_sha256 {rep_probe} is not the current plan-pinned probe "
                       f"{cur['probe_sha256']} (probe drift)"] + list(bad)
            if bad:
                _refuse(f"earlier config {cid} has no clean calibration report chain under {work_root}: lineage "
                        f"refused: {bad[:4]}")
            facts = _report_facts(work_root, croot)
        ap = Path(coord) / ACCEPT_DIR / go_ref / f"{_tag(cid)}.json"
        if not ap.is_file():
            _refuse(f"earlier config {cid}: no acceptance record {ap} (a G9 reviewer acceptance under GO {go_ref})")
        try:
            acc = tp.read_strict(ap)
        except tp.StrictJSONError as exc:
            _refuse(f"earlier config {cid}: acceptance record {ap} is not strict JSON: {exc}")
        if adoption is not None and (legacy is not None or halt is not None):     # r12D: the adopted G1 record
            pred = _predecessor_acceptance(coord, adoption, cid, facts, work_root=work_root, linked=linked,
                                           want=want, tables=tables)
        bad = tp.acceptance_problems(acc, facts, file_config_id=cid, dir_go_id=ap.parent.name, current_go=go_ref,
                                     work_root=work_root, linked=linked, legacy_configs=tuple(tables["legacy"]),
                                     halt_configs=tuple(tables["halts"]), adoption=adoption, predecessor=pred,
                                     policy_halt_configs=tuple(tables["policy_halts"]))
        if not bad and acc.get("disposition") not in want:
            bad = [f"disposition {acc.get('disposition')} is not one of {list(want)} for this lineage"]
        if not bad and adoption is not None and (legacy or halt or phalt) and acc.get("schema") != tp.ACCEPT_SCHEMA_V2:
            bad = [f"an adopted / retained config needs an {tp.ACCEPT_SCHEMA_V2} acceptance"]
        if bad:
            _refuse(f"earlier config {cid}: acceptance record {ap} refused: {bad}")
        status[cid] = {"status": acc["disposition"], "acceptance": str(ap), "acceptance_sha256": _sha(ap),
                       "lineage": ("retained_policy_halt" if phalt else "legacy_bridge" if legacy else
                                   "retained_halt" if halt else "policy2_chain"), **extra}
        if pred is not None:
            status[cid]["adopted_acceptance_sha256"] = pred["acceptance_sha256"]
    return {"earlier": status, "go_ref": go_ref}


def _predecessor_acceptance(coord: Path, adoption: dict, cid: str, facts: dict, *, work_root, linked, want,
                            tables: dict) -> dict:
    """r12D (amendment 5): the adopted G1 /1 acceptance of ``cid``, re-hashed and re-validated as predecessor
    evidence (under ITS GO, bound to the same historical report and the same bridge / waiver) - never rewritten."""
    pg = adoption["predecessor_go_ref"]
    ap = Path(coord) / ACCEPT_DIR / pg / f"{_tag(cid)}.json"
    if not ap.is_file():
        return {"acceptance_sha256": None, "problems": [f"no predecessor acceptance {ap}"]}
    raw = ap.read_bytes()
    try:
        rec = tp.strict_loads(raw)
    except tp.StrictJSONError as exc:
        return {"acceptance_sha256": hashlib.sha256(raw).hexdigest(), "problems": [f"not strict JSON: {exc}"]}
    probs = [] if isinstance(rec, dict) and rec.get("schema") == tp.ACCEPT_SCHEMA else \
        [f"the predecessor acceptance is not an {tp.ACCEPT_SCHEMA} record"]
    probs += tp.acceptance_problems(rec, facts, file_config_id=cid, dir_go_id=ap.parent.name, current_go=pg,
                                    work_root=work_root, linked=linked, legacy_configs=tuple(tables["legacy"]),
                                    halt_configs=tuple(tables["halts"]))
    if isinstance(rec, dict) and rec.get("disposition") not in want:
        probs.append(f"the predecessor disposition {rec.get('disposition')} is not one of {list(want)}")
    return {"acceptance_sha256": hashlib.sha256(raw).hexdigest(), "problems": probs}


# --------------------------------------------------------------------- 15c-P3: stage A writes (bridge / waiver)
_ROOT_FILES = ("halt_waiver.json", "legacy_bridge.json", "derived_cap.json", "cap_measurements.json",
               tp.RETENTION_FILE)                                # r12D (R2): the retained policy-halt record


def _root_facts(work_root, idn: dict) -> tuple:
    wr = Path(work_root)
    croot = wr / _tag(idn["config_id"])
    canonical = (".." not in Path(str(work_root)).parts and wr.resolve() == Path(idn["work_root"]).resolve()
                 and croot.resolve() == wr.resolve() / _tag(idn["config_id"]))
    existing = [n for n in _ROOT_FILES if (croot / n).exists()]
    existing += sorted(str(p.relative_to(croot)).replace("\\", "/") for p in croot.glob("session-*/batch_*_resolution.json"))
    existing += [p.name for p in sorted(croot.glob("batch_*.json")) if p.name != "batch_000.json"]
    reports = sorted(p.name for p in croot.glob("report_session-*.json"))
    return wr, croot, canonical, existing, reports


def _bridge_facts(work_root, idn: dict) -> dict:
    """D1: every legacy-bridge fact recomputed from disk (bytes, strict JSON, the src_root manifest)."""
    wr, croot, canonical, existing, reports = _root_facts(work_root, idn)

    def h(p):
        return _sha(p) if Path(p).is_file() else None
    f = {"work_root": str(wr), "work_root_canonical": canonical, "existing": existing, "reports": reports,
         "sha256": {"report": h(wr / idn["report_rel"]), "state": h(wr / idn["state_rel"]),
                    "batch_spec": h(wr / idn["batch_spec_rel"]), "plan": h(idn["plan_path"]),
                    "old_go": h(idn["old_go_path"]), "old_acceptance": h(idn["old_acceptance_path"])},
         "report": None, "plan_sample": None, "plan_driver_sha256": None, "manifest_verified": False,
         "manifest_sha256": None}
    try:
        f["report"] = tp.read_strict(wr / idn["report_rel"])
        plan = tp.read_strict(Path(idn["plan_path"]))
        f["plan_sample"] = next((c.get("calibration_batch") for c in plan.get("configs") or []
                                 if c.get("config") == idn["config_id"]), None)
        f["plan_driver_sha256"] = (plan.get("driver") or {}).get("sha256")
    except (OSError, tp.StrictJSONError, AttributeError) as exc:
        f["error"] = str(exc)
    try:
        f["manifest_sha256"] = verify_manifest(Path(idn["src_root"]))["sha256"]
        f["manifest_verified"] = True
    except _errors():
        f["manifest_verified"] = False
    return f


def _waiver_facts(work_root, idn: dict) -> dict:
    wr, croot, canonical, existing, reports = _root_facts(work_root, idn)
    f = {"work_root_canonical": canonical, "existing": existing, "reports": reports,
         "sha256": {"report": _sha(wr / idn["report_rel"]) if (wr / idn["report_rel"]).is_file() else None,
                    "state": _sha(wr / idn["state_rel"]) if (wr / idn["state_rel"]).is_file() else None},
         "report": None, "state": None,
         "attempt_id": _attempt_of(croot / "session-000", idn.get("job_id"))}
    try:
        f["report"] = tp.read_strict(wr / idn["report_rel"])
        f["state"] = tp.read_strict(wr / idn["state_rel"])
    except (OSError, tp.StrictJSONError) as exc:
        f["error"] = str(exc)
    return f


def bridge_legacy(work_root, config: str, *, go_ref: str, plan=PLAN_PATH, _test_coord_root=None,
                  _test_legacy_bridges=None, _test_retained_halts=None) -> dict:
    """D1 (stage A): write <work_root>/<config>/legacy_bridge.json once, for the ONE hard-coded legacy identity,
    after every fact recomputes. Writes nothing else; never touches, reruns or relabels a config 1 file."""
    tables = _tables(_test_legacy_bridges, _test_retained_halts)
    idn = tables["legacy"].get(config)
    if idn is None:
        _refuse(f"{config} has no legacy bridge (only {sorted(tables['legacy'])}): refused")
    coord = Path(_test_coord_root) if _test_coord_root is not None else COORD_ROOT
    _check_stage(coord, go_ref, "A", "bridge-legacy", plan, (), work_root=work_root,
                 src_root=idn.get("src_root") or "", tables=tables, config=config)
    facts = _bridge_facts(work_root, idn)
    bad = tp.bridge_problems(facts, idn, allowed=tuple(tables["legacy"]))
    if bad:
        _refuse(f"legacy bridge for {config} refused: {bad}")
    rec = tp.bridge_record(facts, idn, go_ref=go_ref)
    tp.write_once(Path(work_root) / _tag(config) / "legacy_bridge.json", rec)
    return rec


def waive_halt(work_root, config: str, *, go_ref: str, operator_ref: str, plan=PLAN_PATH, _test_coord_root=None,
               _test_legacy_bridges=None, _test_retained_halts=None) -> dict:
    """v2 §2 (stage A): write <work_root>/<config>/halt_waiver.json once for the ONE retained halt. No resolution,
    no file touched, no measurement, no survivor credit, never cap-eligible."""
    tables = _tables(_test_legacy_bridges, _test_retained_halts)
    idn = tables["halts"].get(config)
    if idn is None:
        _refuse(f"{config} has no retained halt (only {sorted(tables['halts'])}): refused")
    if not isinstance(operator_ref, str) or not operator_ref.strip():
        _refuse("waive-halt needs the operator decision reference (--operator-ref)")
    coord = Path(_test_coord_root) if _test_coord_root is not None else COORD_ROOT
    _check_stage(coord, go_ref, "A", "waive-halt", plan, (), work_root=work_root,
                 src_root=idn.get("src_root") or "", tables=tables, config=config)
    facts = _waiver_facts(work_root, idn)
    bad = tp.waiver_problems(facts, idn, allowed=tuple(tables["halts"]))
    if bad:
        _refuse(f"halt waiver for {config} refused: {bad}")
    rec = tp.waiver_record(facts, idn, go_ref=go_ref, operator_ref=operator_ref)
    tp.write_once(Path(work_root) / _tag(config) / "halt_waiver.json", rec)
    return rec


def _policy_halt_facts(work_root, idn: dict) -> dict:
    """r12D (R2): every retained policy-halt fact recomputed from disk - each record read ONCE (its sha256 and its
    strict parse are of the same bytes), the config root's top-level entries and session-000's batch records
    (no resolution, no later batch), the halted job's attempt identity (guard.json == classification)."""
    wr, croot, canonical, existing, reports = _root_facts(work_root, idn)
    f = {"work_root": str(wr), "work_root_canonical": canonical, "existing": existing, "reports": reports,
         "entries": sorted(q.name for q in croot.iterdir()) if croot.is_dir() else None,
         "session_entries": sorted(q.name for q in (croot / "session-000").glob("batch_*")) if
         (croot / "session-000").is_dir() else None,
         "sha256": {}, "report": None, "state": None, "batch_spec": None,
         "attempt_id": _attempt_of(croot / "session-000", idn.get("job_id"))}
    for k, rel in (("report", idn["report_rel"]), ("state", idn["state_rel"]), ("batch_spec", idn["batch_spec_rel"])):
        q = wr / rel
        if not q.is_file():
            f["sha256"][k] = None
            continue
        raw = q.read_bytes()
        f["sha256"][k] = hashlib.sha256(raw).hexdigest()
        try:
            f[k] = tp.strict_loads(raw)
        except tp.StrictJSONError as exc:
            f.setdefault("error", {})[k] = str(exc)
    return f


def preview_policy_halt_retention(work_root, config: str, *, go_ref: str, plan=PLAN_PATH, _test_coord_root=None,
                                  _test_policy_halts=None, _test_adoption=None) -> dict:
    """r12D: the READ-ONLY preview of the one G2 stage A write: the stage A gate (adoption re-verified on disk),
    the recomputed facts, the problems and the exact record that would be written, and whether the destination is
    absent. Writes nothing; refuses (raises) wherever the write would."""
    tables = _tables(None, None, _test_policy_halts, _test_adoption)
    idn = tables["policy_halts"].get(config)
    if idn is None:
        _refuse(f"{config} has no retained policy halt (only {sorted(tables['policy_halts'])}): refused")
    coord = Path(_test_coord_root) if _test_coord_root is not None else COORD_ROOT
    stage = _check_stage(coord, go_ref, "A", "retain-policy-halt", plan, (), work_root=work_root,
                         src_root=idn.get("src_root") or "", tables=tables, config=config)
    if stage.get("schema") != tp.GO_SCHEMA_V2:
        _refuse(f"GO {go_ref}: retain-policy-halt needs an {tp.GO_SCHEMA_V2} stage A with the adoption edge")
    facts = _policy_halt_facts(work_root, idn)
    bad = tp.policy_halt_problems(facts, idn, allowed=tuple(tables["policy_halts"]), adoption=stage["adoption"])
    dest = Path(work_root) / _tag(config) / tp.RETENTION_FILE
    return {"stage": stage, "facts": facts, "problems": bad, "destination": str(dest),
            "destination_absent": not dest.exists(),
            "record": tp.policy_halt_record(facts, idn, go_ref=go_ref, stage_a_sha256=stage["sha256"])}


def retain_policy_halt(work_root, config: str, *, go_ref: str, plan=PLAN_PATH, _test_coord_root=None,
                       _test_policy_halts=None, _test_adoption=None) -> dict:
    """r12D (R2, G2 stage A): write <work_root>/<config>/policy_halt_retention.json ONCE for the one retained policy
    halt, after the stage A gate and every fact recompute; then everything is recomputed AGAIN immediately before
    the write and any change (read drift) refuses. Writes nothing else; no resolution, no rerun, no timeout event."""
    kw = dict(go_ref=go_ref, plan=plan, _test_coord_root=_test_coord_root, _test_policy_halts=_test_policy_halts,
              _test_adoption=_test_adoption)
    first = preview_policy_halt_retention(work_root, config, **kw)
    if first["problems"]:
        _refuse(f"retained policy halt for {config} refused: {first['problems']}")
    if not first["destination_absent"]:
        _refuse(f"{first['destination']} already exists: the retention record is write-once")
    again = preview_policy_halt_retention(work_root, config, **kw)
    if again["problems"] or not tp._same(again["record"], first["record"]) or \
            not tp._same(again["stage"], first["stage"]) or not tp._same(again["facts"], first["facts"]):
        _refuse(f"retained policy halt for {config} refused: the bindings changed between preview and write "
                f"(read drift) {again['problems']}")
    try:
        tp.write_once(Path(first["destination"]), first["record"])
    except FileExistsError:
        _refuse(f"{first['destination']} already exists: the retention record is write-once")
    return first["record"]


def _read_long_paths(_winreg=None):
    """HKLM\\...\\FileSystem\\LongPathsEnabled, opened READ-ONLY (KEY_READ); None when the value is absent. This
    driver never writes the registry. ``_winreg`` is for tests (a fake module); the real one is imported here."""
    w = _winreg if _winreg is not None else importlib.import_module("winreg")
    with w.OpenKey(w.HKEY_LOCAL_MACHINE, LONG_PATHS_KEY, 0, w.KEY_READ) as key:
        try:
            return w.QueryValueEx(key, LONG_PATHS_VALUE)[0]
        except FileNotFoundError:
            return None


def _host_check(reader) -> dict:
    """Re-review r1-m1: job-dir files outgrow any work-root budget, so long paths must be on. Fail closed."""
    try:
        value = reader()
    except Exception as exc:                  # noqa: BLE001 - unreadable is not 1
        value = f"unreadable ({type(exc).__name__}: {exc})"
    if type(value) is not int or value != 1:
        _refuse(f"host LongPathsEnabled is {value!r}, not 1: refused - real jobs write files far below their job "
                f"dir (absolute paths up to ~380 characters); enable long paths first")
    return {"long_paths_enabled": value, "registry": f"HKLM\\{LONG_PATHS_KEY}\\{LONG_PATHS_VALUE}"}


PATH_BUDGET = 250                             # review m5: the deepest copied FILE, not only the child's cwd


def _path_budget(src_root: Path, work_root: Path, croot: Path, job_ids, copy_paths, shards) -> dict:
    """The deepest file of the COPIED TREE (not the job dirs - see the module docstring): run_batch copies to
    <root>/copies/<job> and moves a stopped copy to <root>/quarantine/<job>[.<n>] (the deeper of the two), <root>
    being session-000 for screening and session-000/completion/<job>/<shard> for each completion shard; below it sits
    every copied file
    (cr_coord.copied_map of that config's copy paths). Refuse past PATH_BUDGET; report the longest --work-root."""
    j = "x" * max(len(str(x)) for x in job_ids)
    s0 = Path(croot).resolve() / "session-000"

    def longest(paths) -> int:
        return max(len(r) for r in cr_coord.copied_map(src_root, paths))
    deep = [len(str(s0 / "quarantine" / f"{j}.99")) + 1 + longest(copy_paths)]
    deep += [len(str(s0 / "completion" / j / s["name"] / "quarantine" / f"{j}.99")) + 1 + longest(s["copy_paths"])
             for s in shards]
    worst = max(deep)
    max_wr = PATH_BUDGET - (worst - len(str(Path(work_root).resolve())))
    if worst > PATH_BUDGET:
        _refuse(f"the work root is too long: the deepest copied file would sit at a {worst}-character path "
                f"(> {PATH_BUDGET}); use a --work-root of at most {max_wr} characters")
    return {"deepest_copied_file_chars": worst, "limit": PATH_BUDGET, "max_work_root_chars": max_wr,
            "measures": "copied tree only (quarantine/<job>.<n>/<copied rel path>); files a job writes under its "
                        "job dir go deeper and rely on LongPathsEnabled = 1 (host check)"}


def _finish(rep: dict, croot: Path, sroot: Path, t0: float) -> dict:
    try:                                      # C6: the source tree is re-verified after the session
        rep["manifest_after"] = verify_manifest(Path(rep["src_root"]))
    except _errors() as exc:
        rep["manifest_after"] = {"verified": False, "error": str(exc)}
        if rep.get("stop") is None:
            rep["stop"] = {"kind": "manifest_changed", "detail": str(exc)}
        else:
            rep["stop"]["manifest_changed"] = True
    rep["finished_at"], rep["wall_s"] = _now(), round(time.monotonic() - t0, 3)
    out = croot / f"report_{sroot.name}.json"
    with open(out, "x", encoding="utf-8") as fh:                     # write-once
        fh.write(json.dumps(rep, indent=1, sort_keys=True))
    return rep


# --------------------------------------------------------------------------------------------------- derive-cap
def derive_cap(session_root, config: str, *, _test_harness_anywhere: bool = False,
               _test_allow_git_src_root: bool = False) -> dict:
    """Runbook step 5: derive_cap on <session-000>/batch_000_state.json, bound to the identity the session recorded
    (its cr.toml must still render the config; the src_root manifest and its harness must still verify)."""
    sroot = Path(session_root)
    rep = json.loads((sroot.parent / f"report_{sroot.name}.json").read_text(encoding="utf-8"))
    load_harness(Path(rep["src_root"]), fresh=False, _test_harness_anywhere=_test_harness_anywhere,
                 _test_allow_git_src_root=_test_allow_git_src_root)
    state = sroot / "batch_000_state.json"
    s = json.loads(state.read_text(encoding="utf-8"))
    cid = (s.get("config") or {}).get("config_id")
    if cid != config.strip("/"):
        _refuse(f"session {sroot} is not a calibration session of {config} (it is {cid})")
    if (s.get("stopped") or s.get("pending") or len(s.get("done") or []) != len(s.get("batch") or [])
            or rep.get("stop") is not None or cr_coord.unresolved_stops(sroot)):        # C7
        _refuse(f"derive-cap needs a calibration session that ended without a stop, with every calibration item "
                f"done and no unresolved stop ({sroot})")
    why = cap_measurement_check(s)                                                         # 15c-P2 (P5)
    if why is not None:
        _refuse(f"derive-cap refused for {sroot}: {why}")
    cr_toml = Path(s["config"]["cr_toml"])
    cfg = cr_preflight.config_from_toml(cr_toml)
    identity = cr_coord.config_identity(cfg, cr_toml, config_id=cid)
    cmin = _cap_floor(rep)                                                                 # fix round 3 (R1)
    excluded = import_invalid_ids(s)
    results = s.get("results") or {}
    for j in excluded:                                                  # fix round 3 (N4): never on unverified records
        dp = sroot / "jobs" / j / "dg" / "disposition.json"
        want = ((results.get(j) or {}).get("diagnosis") or {}).get("disposition_sha256")
        if not dp.is_file() or not want or _sha(dp) != want:
            _refuse(f"derive-cap refused for {sroot}: the disposition record of excluded item {j} is missing or is not "
                    f"the bytes the session recorded")
    n_clean = len(s["batch"]) - len(excluded)
    if n_clean < cmin:
        _refuse(f"derive-cap refused for {sroot}: {n_clean} clean killed / survived measurements, fewer than the "
                f"plan's cap_min_measurements {cmin} (import-invalid candidates are not measurements)")
    if not excluded:
        return cr_coord.derive_cap(state, out=sroot.parent / "derived_cap.json", identity=identity, min_items=cmin)
    # fix round 2 (review M6, ruling P5): the import-invalid candidates are not calibration measurements. The cap is
    # derived from a write-once measurement set - the state minus those ids, bound to the state's bytes - that also
    # records each excluded id with its whole item cost and its diagnostic cost.
    measured = [j for j in s["batch"] if j not in excluded]
    ex = {}
    for j in excluded:
        dp = sroot / "jobs" / j / "dg" / "disposition.json"
        d = json.loads(dp.read_text(encoding="utf-8")) if dp.is_file() else {}
        costs = d.get("costs") or {}
        ex[j] = {"item_s": (s.get("item_s") or {}).get(j), "diagnostic_s": round(sum(costs.values()), 3),
                 "costs": costs, "disposition": str(dp), "disposition_sha256": _sha(dp) if dp.is_file() else None,
                 "label": (s.get("labels") or {}).get(j)}
    meas = dict(s, batch=measured, done=[j for j in (s.get("done") or []) if j not in excluded],
                item_s={j: v for j, v in (s.get("item_s") or {}).items() if j not in excluded},
                labels={j: v for j, v in (s.get("labels") or {}).items() if j not in excluded},
                results={j: v for j, v in (s.get("results") or {}).items() if j not in excluded},
                derived_from={"path": str(state), "sha256": _sha(state)}, excluded_import_invalid=ex,
                measurement_rule="import-invalid candidates (NONKILL) are excluded from the calibration measurements; "
                                 "the cap is floor((session - fence) / max measured item) over the rest")
    mp = sroot.parent / "cap_measurements.json"
    _write_once(mp, meas)
    check_cap_measurements(mp)                                                             # fix round 3 (N5)
    return cr_coord.derive_cap(mp, out=sroot.parent / "derived_cap.json", identity=identity, min_items=cmin)


def _cap_floor(rep: dict) -> int:
    """R1: the plan's cap_min_measurements, from the exact plan file the session recorded (path + sha256)."""
    pl = rep.get("plan") or {}
    p = Path(str(pl.get("path") or ""))
    if not p.is_file() or _sha(p) != pl.get("sha256"):
        _refuse(f"derive-cap refused: the session's sampling plan {p} is missing or not the recorded bytes")
    cmin = (json.loads(p.read_text(encoding="utf-8")).get("bounds") or {}).get("cap_min_measurements")
    if type(cmin) is not int or not 1 <= cmin <= SAMPLE_SIZE:
        _refuse(f"derive-cap refused: plan cap_min_measurements {cmin!r} is not an int in 1..{SAMPLE_SIZE}")
    return cmin


def check_cap_measurements(path) -> dict:
    """N5: a cap measurement set must still match the state bytes it records (derived_from path + sha256)."""
    m = json.loads(Path(path).read_text(encoding="utf-8"))
    src = m.get("derived_from") or {}
    sp = Path(str(src.get("path") or ""))
    if not sp.is_file() or _sha(sp) != src.get("sha256"):
        _refuse(f"{Path(path).name} does not match the calibration state it records ({sp}): refused")
    return m


# ---------------------------------------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cr_calibrate.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("session", help="one screening config's calibration session (runbook steps 1-4, 6; no retry)")
    a.add_argument("--src-root", required=True, type=Path)
    a.add_argument("--work-root", required=True, type=Path)
    a.add_argument("--config", required=True)
    a.add_argument("--go-ref", default=None,
                   help="15c-P3: the campaign GO whose stage B record authorizes this policy/2 session")
    b = sub.add_parser("bridge-legacy", help="15c-P3 (stage A): the one hash-bound legacy bridge (D1)")
    b.add_argument("--config", required=True)
    b.add_argument("--go-ref", required=True)
    w = sub.add_parser("waive-halt", help="15c-P3 (stage A): the one retained-halt waiver (v2 §2)")
    w.add_argument("--config", required=True)
    w.add_argument("--go-ref", required=True)
    w.add_argument("--operator-ref", required=True)
    r = sub.add_parser("retain-policy-halt", help="r12D (G2 stage A): the one retained policy-halt record (s1_trial)")
    r.add_argument("--config", required=True)
    r.add_argument("--go-ref", required=True)
    d = sub.add_parser("derive-cap", help="runbook step 5 on a finished calibration session")
    d.add_argument("--session-root", required=True, type=Path)
    d.add_argument("--config", required=True)
    args = ap.parse_args(argv)
    if args.cmd in ("bridge-legacy", "waive-halt"):     # the work root and src_root are the table's, never a CLI choice
        table = tp.LEGACY_BRIDGES if args.cmd == "bridge-legacy" else tp.RETAINED_HALTS
        idn = table.get(args.config)
        if idn is None:
            raise HarnessRefused(f"{args.config}: no {'legacy bridge' if args.cmd == 'bridge-legacy' else 'retained halt'}"
                                 f" (only {sorted(table)}): refused")
        load_harness(Path(tp.LEGACY_BRIDGES["s1_journal"]["src_root"]), fresh=True)
        if args.cmd == "bridge-legacy":
            rec = bridge_legacy(Path(idn["work_root"]), args.config, go_ref=args.go_ref)
        else:
            rec = waive_halt(Path(idn["work_root"]), args.config, go_ref=args.go_ref, operator_ref=args.operator_ref)
        print(json.dumps({"written": args.cmd, "config": args.config, "go_ref": rec.get("go_ref")}, sort_keys=True))
        return 0
    if args.cmd == "retain-policy-halt":            # r12D: the work root and src_root are the table's
        idn = tp.RETAINED_POLICY_HALTS.get(args.config)
        if idn is None:
            raise HarnessRefused(f"{args.config}: no retained policy halt (only {sorted(tp.RETAINED_POLICY_HALTS)}): "
                                 f"refused")
        load_harness(Path(idn["src_root"]), fresh=True)
        rec = retain_policy_halt(Path(idn["work_root"]), args.config, go_ref=args.go_ref)
        print(json.dumps({"written": args.cmd, "config": args.config, "go_ref": rec.get("go_ref")}, sort_keys=True))
        return 0
    if args.cmd == "session":
        load_harness(args.src_root, fresh=True)                       # the --src-root's harness, pinned
        rep = session(args.src_root, args.work_root, args.config, go_ref=args.go_ref)
        print(json.dumps({"stop": rep.get("stop"), "report": rep.get("config_root")}, sort_keys=True))
        return 0 if rep.get("stop") is None else 1
    src = json.loads((args.session_root.parent / f"report_{args.session_root.name}.json")
                     .read_text(encoding="utf-8"))["src_root"]
    load_harness(Path(src), fresh=True)
    rec = derive_cap(args.session_root, args.config)
    print(json.dumps({"derived_cap": rec.get("derived_cap"), "max_item_s": rec.get("max_item_s")}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
