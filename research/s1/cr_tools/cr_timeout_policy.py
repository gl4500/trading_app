"""A3 Task 15c-P3: TIMEOUT_NONKILL policy/2 for the 15c calibration driver (cr_calibrate.py).

Design: s1_timeout_nonkill_design_v2.md as amended by v3 (v3 overrides v2 where they conflict); Codex reviews 7c574a86
(D1-D4) and 9f68eb98 (binding clarifications: bridge re-verification, exact pending_after equality, two-stage GO,
missing-identity refusal, acceptance bound to the actual report, wiring tests, pure / IO separation).

Two layers (Codex 9f68eb98, D0):
 * PURE record validation (PURE_FUNCTIONS): strict JSON, the A1-A8 admission of one guard timeout, pending_after and
   the terminal decision, the D4 event ledger and bounds, the D1 legacy bridge and the v2 §2 retained-halt waiver
   predicates (creation AND read-only re-verification), the two-stage GO records, the D4 acceptance records, the
   lineage of a policy/2 chain (v2 §4 i + the v3 D2 crash table) and the v2 §7 / D3 accounting. They take parsed
   records and facts and return decisions or problem lists; they never touch the filesystem.
 * A thin IO layer (IO_FUNCTIONS): sha256 of a file, a strict JSON read, a write-once ("x") write.
The driver gathers facts from disk, calls these, and acts (resolve, next batch, report). The frozen harness and the
classifier are unchanged; a policy/1 report keeps its meaning (it can only pass through the one legacy bridge).

These checks catch mistakes and substitutions; records are cooperative, not cryptographic (D4).
"""
import hashlib
import json
import math
import re
from pathlib import Path

POLICY_VERSION = "a3-t15cp2-policy/2"
LEGACY_POLICY_VERSION = "a3-t15cp2-policy/1"
TIMEOUT_POLICY = "timeout-nonkill/1"
DISPOSITION_NONKILL = "timeout_nonkill"
IMPORT_INVALID = "import-invalid-candidate"            # cr_calibrate.DISPOSITION (15c-P2), restated

ADJ_SCHEMA = "s1-t15c-timeout-adjudication/1"
BRIDGE_SCHEMA = "s1-t15c-legacy-bridge/1"
WAIVER_SCHEMA = "s1-t15c-halt-waiver/1"
GO_SCHEMA = "s1-t15c-go-stage/1"
ACCEPT_SCHEMA = "s1-t15c-acceptance/1"

GUARD_DEADLINE_S = 240                                 # cr_guard / BUDGETS["guard_inner_deadline_s"]
ELAPSED_SLACK_S = 45                                   # A3: deadline <= elapsed <= deadline + 45
MAX_EVENTS = 4                                         # D4: per sequence (configs 2-12), s1_locks' event included
MAX_CFG_ADMITTED = 2                                   # v2 §5: per config (so at most 2 continuation batches)
STAGE_B_ACCEPTANCES = ("s1_journal", "s1_locks")       # 9f68eb98: stage B binds the config 1 + 2 acceptances

HEX32 = re.compile(r"[0-9a-f]{32}")
HEX64 = re.compile(r"[0-9a-f]{64}")
BATCH_ID = re.compile(r"[0-9]{3}")
CONFIG_ID = re.compile(r"[A-Za-z0-9_]+(?:/[A-Za-z0-9_.-]+)*")      # s1_journal, s1_x/a (a config id, never a path)
CANON_ERROR = "label:error/error:collection"                         # cr_calibrate.CANON_ERROR (15c-P2), restated
# fix round 3 (review R1): the only ledger source kinds; anything else makes the count uncertain
LEDGER_SOURCES = ("waiver", "adjudication", "unadjudicated", "interrupted")
TIMEOUT_REASON = re.compile(r"timeout: ([0-9a-f]{32})")
DEADLINE_ARG = re.compile(r"[0-9]+(?:\.[0-9]+)?")
# fix round 4 (Codex 75542098 R4): what an accepted chain's records must look like, restated from the frozen harness
COORD_SCHEMA = "a3-t15a-coord/1"                       # cr_coord.SCHEMA (batch states, manifests, completion records)
SPEC_KEYS = frozenset({"schema", "batch_index", "inventory_sha256", "items"})       # cr_coord.write_manifests
CONT_SPEC_KEYS = SPEC_KEYS | {"policy_version", "timeout_policy"}                   # cr_calibrate continuation manifest
CLEAN_PAIRS = (("killed", "killed"), ("survived", "survived"))                      # cr_reconcile._CLEAN_PAIRS
DONE_LABELS = ("killed", "survived")                   # a done screening item the policy let continue (+ import-invalid)

# D1: the ONE legacy bridge (design v3 table). Every value is recomputed from disk at write time and at every check.
LEGACY_BRIDGES = {
    "s1_journal": {
        "config_id": "s1_journal", "work_root": "C:/cr15c/w2",
        "report_rel": "s1_journal/report_session-000.json",
        "report_sha256": "7aaa845bbede38f0c06d845f7fcd335137600f6a2c351dae3f882b481dc203ce",
        "state_rel": "s1_journal/session-000/batch_000_state.json",
        "state_sha256": "803c7eb36d31bb745dec918f6ff07a6c71487b5ef51a366652d63a5416021f6d",
        "batch_spec_rel": "s1_journal/batch_000.json",
        "batch_spec_sha256": "94a627ac2f18a1034b1e368ef6bf63654fe166e28b3a93f5abb18025ea9497b5",
        "policy_version": LEGACY_POLICY_VERSION,
        "driver_sha256": "eefb7592b8b7bbc2e21bd3c14f202b1e8168abd9b79798ae193ffa669e060f25",
        "source_manifest_sha256": "819ca0fe9a42107d65d45dee9a75a8647dd340ff9932c1dea16b2763bc18f4bc",
        "src_root": "C:/cr15c/src",
        # fix round 3 (review R2): the historically referenced plan at its ORIGINAL path and blob (7ddcaf5)
        "plan_path": str(Path(__file__).resolve().parent / "plans" / "sampling_v2.json"),
        "plan_sha256": "89457cfac0f80560b5dd670318f6eb3de9210eb03df5c57f844032efa8a39d8c",
        "old_go_path": "C:/Users/gl450/.coordination/trading_app/t15cp2fix_00117de_review_20261117/"
                       "REVIEW_AND_V2_GO.txt",
        "old_go_sha256": "163e0233669b817749c912d370e2c52572f58e3e1c4931109f788569a9f056c6",
        "old_acceptance_path": "C:/Users/gl450/.coordination/trading_app/t15cv2_journal_review_20261120/REVIEW.txt",
        "old_acceptance_sha256": "7c9718a8d0d85a1de0675d365cfb218229a97efa1f9e663961fc34fa68a5fce4",
        "old_acceptance_reply": "a2a1c770",
        "sample": ["76e20878b41d4ddc8f0752d15eeee6d0", "f51973a248014d2195559791d0880a5a",
                   "8686c0c78d7a404e8e3f510848bf63d6", "464e47f7bc0f479fbc97656e412548c1",
                   "454f3b4a79254c19baf74f68e48d9859", "35ed4a618bc044b3b60e411f8fe32b6d",
                   "fec6f8ef4ee640258a318c1a35a9f62c", "8848d56d104c41f19d4e23c7330b3317",
                   "fe7272637cfa473b82b14516d089afae", "f91ffe42733b4de1af6383985faf82ee",
                   "f0f6d03f74f543bb9b3896abbd38d678", "3bc8ca4a6f5849608367ebdd3bcffdad",
                   "312f69cadeeb4599b8f97487bfa2cc66", "c866708a7f72457989f297b103d4bc7f",
                   "88c2e24428754a799daca7175e1cd3e3", "74fe9ccddd264b6286b6be7eda3bb6cb",
                   "92d833ce49a24d6d940883f4913a1c93", "625b1c2c8c0941fa84e5774d4874501e",
                   "78a5c322bcc34d458e07d6d1805f211d", "16cbe580bdd44bf2a94a167d86863a15",
                   "0707eb39aba94c8d86118994489cb20d", "ddf22e74ad3240c2915136d56b3c6f7a",
                   "78063d4a74614e0f8e8578ad6816b7ee", "22a47ce2b18749909a5de5882ff93358"],
        "grants": {"progression_only": True, "cap_eligible": False, "new_result": False},
    },
}

# v2 §2: the ONE retained halt (s1_locks, operator option 1 "go w/ one").
RETAINED_HALTS = {
    "s1_locks": {
        "config_id": "s1_locks", "work_root": "C:/cr15c/w2",
        "report_rel": "s1_locks/report_session-000.json",
        "report_sha256": "b5cf4576482f04a0be4d87f734daa9bacd1d61bc49ed309047bb9bfb08c7c0dc",
        "state_rel": "s1_locks/session-000/batch_000_state.json",
        "state_sha256": "4296a666042c4d0e71d96360a52a72126299b5a0c8499b2330bb60635c86fd09",
        "batch_id": "000", "job_id": "cbbe2311dcd24a479af1cb2b21244e53",
        "attempt_id": "6b38c4bb1e39425f8adaeefa0480a11b",
        "counts": {"K": 17, "S": 2, "T": 1, "P": 4, "Q": 1},
        "src_root": "C:/cr15c/src",           # fix round 3 (review R3): the stage A record binds this canonical root
    },
}
WAIVER_REFS = {"codex_rulings": ["2d0d63b3", "eb4339a7", "7c574a86", "9f68eb98"],
               "operator_decision": "2026-11-21 operator: \"go w/ one\" (option 1: s1_locks stays permanently halted "
                                    "with its partial result kept; configs 3-12 continue under the new timeout "
                                    "policy; progressing past s1_locks without its 4 unrun items is approved)"}

ACCEPTANCE_KEYS = frozenset({"schema", "reviewer", "config_id", "work_root", "report_path", "report_sha256",
                             "disposition", "source_manifest_sha256", "plan_sha256", "driver_sha256",
                             "policy_version", "go_ref", "decision_ref"})
DISPOSITIONS = ("accepted_clean", "accepted_censored", "accepted_retained_halt", "accepted_legacy_clean")
# fix round 3 (review R3, ruling c33b0e84/R1): the s1-t15c-go-stage/1 record binds the canonical roots, the exact
# driver / policy-module / plan bytes, the inventory and source-manifest identities, the explicit operations, config
# ids and bounds, and the reviewer decision / operator authorization references (free text: recorded, never authority)
GO_KEYS = frozenset({"schema", "go_ref", "stage", "roots", "driver_sha256", "timeout_policy_sha256", "plan_sha256",
                     "inventory_sha256", "source_manifest_sha256", "operations", "configs", "bounds",
                     "reviewer_decision_ref", "operator_authorization_ref"})
GO_STAGE_B_KEYS = frozenset({"stage_a_sha256", "bridge_sha256", "waiver_sha256", "acceptance_sha256"})
GO_OPERATIONS = {"A": ["bridge-legacy", "waive-halt"], "B": ["session"]}
GO_AUTHORIZES = GO_OPERATIONS                          # the pre-round-3 name, kept as an alias
GO_ROOTS = ("work_root", "src_root", "coord_root")
STAGE_A_BOUNDS = {"sampled_jobs": 0, "completions": 0}  # stage A: only the two named writes, zero sampled jobs


def stage_b_bounds(continuation_reserve_s) -> dict:
    """The bounds a stage B record binds: the D4 event limits, the A3 guard window and the driver's read-only
    continuation reserve (645 admission + 405 fence = 1050 s; ruling c33b0e84/R3)."""
    return {"max_events": MAX_EVENTS, "max_cfg_admitted": MAX_CFG_ADMITTED, "guard_deadline_s": GUARD_DEADLINE_S,
            "elapsed_slack_s": ELAPSED_SLACK_S, "continuation_reserve_s": float(continuation_reserve_s)}


# ============================================================================================ small pure helpers
class StrictJSONError(ValueError):
    """Duplicate keys, NaN / Infinity, non-UTF-8 (or a BOM) and malformed JSON are refused."""


def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise StrictJSONError(f"duplicate key {k!r}")
        out[k] = v
    return out


def _constant(name):
    raise StrictJSONError(f"non-finite number {name}")


def strict_loads(raw: bytes):
    """Strict JSON from bytes: UTF-8 (no BOM), no duplicate keys, no NaN / Infinity."""
    if not isinstance(raw, (bytes, bytearray)):
        raise StrictJSONError("strict JSON needs bytes")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise StrictJSONError("a UTF-8 BOM is refused")
    try:
        text = bytes(raw).decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise StrictJSONError(f"not UTF-8: {exc}") from None
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant)
    except StrictJSONError:
        raise
    except ValueError as exc:
        raise StrictJSONError(f"malformed JSON: {exc}") from None


def is_int(v) -> bool:
    return type(v) is int


def is_finite(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def _same(a, b) -> bool:
    """Exact record equality: canonical JSON, so True and 1 (or 1 and 1.0) never compare equal."""
    try:
        return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(b, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError):
        return False


def _norm(p) -> str:
    return str(p).replace("\\", "/").rstrip("/").lower() if p is not None else ""


class _Fail(Exception):
    pass


def _need(cond, why: str) -> None:
    if not cond:
        raise _Fail(why)


def _check(fn) -> dict:
    try:
        fn()
        return {"ok": True, "why": None}
    except _Fail as exc:
        return {"ok": False, "why": str(exc)}
    except Exception as exc:                  # noqa: BLE001 - a malformed record refuses, never raises
        return {"ok": False, "why": f"malformed record: {type(exc).__name__}: {exc}"}


def _attempted(state: dict, job_dirs=()) -> list:
    """Ids a batch state attempted (in its batch order): a result or label recorded, or a job directory."""
    seen = set(state.get("results") or {}) | set(state.get("labels") or {})
    return [j for j in state.get("batch") or [] if j in seen or j in set(job_dirs)] + \
        [j for j in sorted(seen) if j not in set(state.get("batch") or [])]


def _sorted_batches(states: dict) -> list:
    return sorted(states)


def _list_or_none(v):
    """A copy of a list, [] for an absent value (None), None (refused by the caller's check) for anything else."""
    return list(v) if isinstance(v, list) else [] if v is None else None


def pending_after(sample: list, states: dict) -> list:
    """D2: the plan's sample order minus every id with an attempt record in any of ``states``."""
    att = set()
    for s in states.values():
        att |= set((s or {}).get("results") or {}) | set((s or {}).get("labels") or {})
    return [j for j in sample if j not in att]


def terminal_consistent(rec) -> bool:
    """D2: terminal is a bool and true exactly when pending_after == []."""
    if not isinstance(rec, dict) or not isinstance(rec.get("pending_after"), list) or type(rec.get("terminal")) \
            is not bool:
        return False
    return rec["terminal"] is (rec["pending_after"] == [])


# ================================================================================================= A1-A8 admission
def _identity(ev: dict) -> tuple:
    """(job_id, attempt_id) or None for either; never invented (Codex 9f68eb98)."""
    job = att = None
    try:
        st = (ev.get("states") or {}).get(ev.get("batch_id"))
        m = TIMEOUT_REASON.fullmatch(str((st or {}).get("stop_reason")))
        job = m.group(1) if m else None
    except Exception:                         # noqa: BLE001
        job = None
    try:
        items = (ev.get("job") or {}).get("classification", {}).get("items")
        a = items[0]["raw"]["guard_attempt"] if isinstance(items, list) and items else None
        att = a if isinstance(a, str) and HEX32.fullmatch(a) else None
    except Exception:                         # noqa: BLE001
        att = None
    return job, att


def admit(ev: dict) -> dict:
    """The A1-A8 admission (design v2 §3.1 as amended by v3 D2 / D4) of the guard timeout that stopped batch
    ``ev["batch_id"]``. Pure: ``ev`` is the driver's snapshot (parsed records, hashes, directory listings, the
    recomputed binding drift and the event ledger without this candidate). Returns the decision with every check,
    the event key (None when the identity is missing), pending_after and terminal. Never raises."""
    ev = ev if isinstance(ev, dict) else {}
    bid = ev.get("batch_id")
    states = ev.get("states") if isinstance(ev.get("states"), dict) else {}
    st = states.get(bid) if isinstance(states.get(bid), dict) else None
    job_rec = ev.get("job") if isinstance(ev.get("job"), dict) else {}
    job, attempt = _identity(ev)
    cfg = ev.get("config_id")
    # round 11 (findings 1-2): malformed inputs are refused by A1 / A7, never raised here (absent means empty)
    sample = _list_or_none(ev.get("sample"))
    earlier_admitted = _list_or_none(ev.get("earlier_admitted"))
    order = _sorted_batches(states) if all(isinstance(b, str) for b in states) else None
    pend = None

    def a1():
        nonlocal pend
        _need(sample is not None, "the sample is not a list of job ids")
        _need(order is not None, "the batch state ids are not strings")
        _need(st is not None, "no batch state")
        _need(BATCH_ID.fullmatch(str(bid)) is not None, f"batch id {bid!r}")
        _need(st.get("stopped") is True, "the batch did not stop")
        _need(job is not None, f"stop_reason {st.get('stop_reason')!r} is not exactly 'timeout: <32-hex job id>'")
        batch = st.get("batch")
        _need(isinstance(batch, list) and len(set(batch)) == len(batch), "batch ids are not unique")
        _need(job in batch, "the timed-out job is not in this batch")
        done = st.get("done") or []
        _need(isinstance(done, list) and set(done) <= set(batch), "done ids outside the batch")
        attempted = _attempted(st, ev.get("job_dirs") or [])
        non_done = [j for j in attempted if j not in done]
        _need(non_done == [job], f"attempted and not done: {non_done} (exactly the timed-out job expected)")
        _need((st.get("labels") or {}).get(job) == "timeout", "the raw label of the job is not timeout")
        _need(st.get("quarantined") == [job], f"quarantined {st.get('quarantined')} is not [{job}]")
        _need(ev.get("quarantine_under_session") is True, "the quarantine is not under the session root")
        ii = ev.get("import_invalid") if isinstance(ev.get("import_invalid"), dict) else {}
        for j in done:
            lab = (st.get("labels") or {}).get(j)
            if lab in ("killed", "survived"):
                continue
            _need(lab == "error", f"done item {j} is labelled {lab!r}")
            # fix round 3 (ruling c33b0e84/R4.1): a disposition string alone is no evidence - the diagnosis lineage
            # of the earlier import-invalid done item must verify end to end
            bad = import_invalid_problems(j, (st.get("results") or {}).get(j), ii.get(j),
                                          eligible=ev.get("eligible"), plan_sha256=ev.get("plan_sha256"),
                                          probe_sha256=ev.get("probe_sha256"))
            _need(not bad, f"done item {j}: the import-invalid diagnosis lineage does not verify: {bad[:3]}")
        pending = st.get("pending")
        _need(isinstance(pending, list), "pending is not a list")
        for j in pending:
            _need(j not in set(ev.get("job_dirs") or []), f"pending {j} has a job directory")
            _need(j not in (st.get("results") or {}) and j not in (st.get("labels") or {}),
                  f"pending {j} has an attempt record")
        # every attempted id exactly once across states; each continuation batch is the earlier pending_after
        seen = {}
        for b in order:
            s = states[b]
            _need(isinstance(s, dict), f"state {b} is not a record")
            for j in set(s.get("results") or {}) | set(s.get("labels") or {}):
                _need(j not in seen, f"{j} attempted in batch {seen.get(j)} and {b}")
                seen[j] = b
        _need(order == [f"{n:03d}" for n in range(len(order))] and order[-1] == bid,
              f"batch states {order} are not 000..{bid}")
        for n, b in enumerate(order[1:], start=1):
            prev = {k: states[k] for k in order[:n]}
            _need(states[b].get("batch") == pending_after(sample, prev),
                  f"batch {b} is not exactly the earlier pending_after")
        pend = pending_after(sample, states)
        _need(pending == pend, f"pending {pending} != the sample minus every attempted id {pend}")

    def a2():
        pr = job_rec.get("policy_result")
        _need(isinstance(pr, dict) and pr.get("job_id") == job, "policy_result.json is not this job's")
        raw = pr.get("raw")
        _need(isinstance(raw, dict), "policy_result.json has no raw result")
        _need(raw.get("guard_status") == "timeout", f"guard_status {raw.get('guard_status')!r}")
        _need(raw.get("raw_timeout") is False, f"raw_timeout {raw.get('raw_timeout')!r} is not exactly False")
        _need(raw.get("exec_status") == "ok", f"exec_status {raw.get('exec_status')!r}")
        _need(raw.get("cleanup_verified") is True, f"cleanup_verified {raw.get('cleanup_verified')!r}")
        res = (st or {}).get("results", {}).get(job) or {}
        for k in ("label", "guard_status", "exec_status", "cleanup_verified", "raw_timeout"):
            _need(res.get(k) == raw.get(k) and type(res.get(k)) is type(raw.get(k)),
                  f"the state result {k} differs from policy_result.json")
        # fix round 3 (ruling c33b0e84/R4.2): the trusted job / attempt / result binding and SEMANTIC equivalence -
        # the state result is exactly the persisted raw result plus run_batch's policy view, not an echo of 5 fields
        pol = res.get("policy") if isinstance(res.get("policy"), dict) else {}
        _need(pr.get("halt") is True and pol.get("halt") is True, "the halt is not recorded in both records")
        _need(isinstance(pr.get("reason"), str) and pr.get("reason") == pol.get("reason"),
              f"policy_result.json reason {pr.get('reason')!r} is not the state's {pol.get('reason')!r}")
        _need(pol.get("original_exec_status") == raw.get("exec_status") and
              pr.get("returned_exec_status") == res.get("exec_status"), "the exec_status views disagree")
        _need(_same({k: v for k, v in res.items() if k != "policy"}, raw),
              "the state result is not the policy_result.json raw record")
        rr = raw.get("raw") if isinstance(raw.get("raw"), dict) else {}
        _need(attempt is not None and rr.get("guard_attempt") == attempt,
              "policy_result.json is not this attempt's record (guard_attempt)")

    def a3():
        g = job_rec.get("guard")
        _need(isinstance(g, dict), "guard.json is not a record")
        _need(g.get("job_id") == job and g.get("status") == "timeout", "guard.json is not this job's timeout")
        _need(attempt is not None and g.get("attempt") == attempt, "guard attempt != classification guard_attempt")
        _need(job_rec.get("attempt_dirs") == [f"attempt-{attempt}"], f"attempt dirs {job_rec.get('attempt_dirs')}")
        _need(job_rec.get("attempt_dir_under_job") is True, "attempt_dir does not resolve under the job directory")
        argv = g.get("argv")
        _need(isinstance(argv, list) and argv.count("--deadline") == 1, "no single --deadline in argv")
        i = argv.index("--deadline")
        _need(i + 1 < len(argv) and isinstance(argv[i + 1], str) and DEADLINE_ARG.fullmatch(argv[i + 1]),
              "the --deadline value is not a finite number")
        deadline = float(argv[i + 1])
        want = ev.get("guard_deadline_s", GUARD_DEADLINE_S)
        _need(is_finite(deadline) and deadline == want, f"deadline {deadline} != the budget {want}")
        _need(is_finite(g.get("deadline_s")) and g.get("deadline_s") == want, "guard deadline_s")
        e = g.get("elapsed_s")
        _need(is_finite(e) and deadline <= e <= deadline + ELAPSED_SLACK_S,
              f"elapsed {e!r} outside [{deadline}, {deadline + ELAPSED_SLACK_S}]")
        c = g.get("cleanup")
        _need(isinstance(c, dict), "guard cleanup is not a record")
        _need(c.get("verified") is True and c.get("terminated") is True, "guard cleanup not verified / terminated")
        _need(is_int(c.get("active_after")) and c.get("active_after") == 0, "guard active_after")
        _need(is_int(c.get("stray_after_exit")) and c.get("stray_after_exit") == 0, "guard stray_after_exit")
        _need(c.get("survivors") == [] and c.get("unheld_members") == [], "guard survivors / unheld members")
        _need(c.get("pid_list_overflow") is False, "guard pid_list_overflow")

    def a4():
        x = job_rec.get("cr_exec_run")
        _need(isinstance(x, dict) and isinstance(x.get("cleanup"), dict), "cr_exec_run.json is not a record")
        c = x["cleanup"]
        _need(c.get("verified") is True, "exec cleanup not verified")
        _need(is_int(c.get("active_after")) and c.get("active_after") == 0, "exec active_after")
        _need(c.get("survivors") == [], "exec survivors")
        _need(is_finite(x.get("elapsed_s")), f"exec elapsed {x.get('elapsed_s')!r}")

    def a5():
        cl = job_rec.get("classification")
        _need(isinstance(cl, dict) and isinstance(cl.get("items"), list) and len(cl["items"]) == 1,
              "classification.json does not hold exactly one item")
        it = cl["items"][0]
        _need(it.get("job_id") == job, "classification item is another job")
        _need(it.get("label") == "timeout" and it.get("sidecar_status") == "timeout", "classification label")
        sha = job_rec.get("sha256") or {}
        _need(it.get("sidecar_sha256") == sha.get("guard.json") and HEX64.fullmatch(str(sha.get("guard.json"))),
              "sidecar sha256 does not recompute")
        _need(cl.get("session_sha256") == sha.get("session.sqlite") and HEX64.fullmatch(
            str(sha.get("session.sqlite"))), "session sha256 does not recompute")
        _need(isinstance(it.get("raw"), dict) and it["raw"].get("cr_timeout") is False, "raw CR cr_timeout")

    def a6():
        _need(ev.get("binding_drift") == [], f"binding drift {ev.get('binding_drift')}")
        _need(ev.get("manifest_verified") is True, "the src_root manifest does not re-verify")
        # fix round 3 (Plan binding): the plan's driver / probe / classifier / timeout-policy-module pins, re-checked
        # by the driver at this admission boundary
        _need(ev.get("pin_problems") == [], f"plan pins: {ev.get('pin_problems')}")

    def a7():
        _need(earlier_admitted is not None, "the earlier admissions are not a list of job ids")
        _need(order is not None, "the batch state ids are not strings")
        for b in order:
            s = states[b]
            for j, r in (s.get("results") or {}).items():
                r = r if isinstance(r, dict) else {}
                _need(not str(r.get("exec_status") or "").startswith("policy_halt"), f"policy_halt on {j}")
                _need("exception" not in r, f"exec_exception on {j}")
            reason = str(s.get("stop_reason") or "")
            _need(not reason.startswith(("cleanup_uncertain", "source_not_restored", "exec_exception",
                                         "policy_halt")), f"batch {b} stopped on {reason}")
            _need(not (not s.get("stopped") and s.get("pending")), f"batch {b} was interrupted")
        _need(ev.get("diagnosis_halts") == [], f"diagnosis halt records {ev.get('diagnosis_halts')}")
        earlier = order[:-1]
        for n, b in enumerate(earlier):
            m = TIMEOUT_REASON.fullmatch(str(states[b].get("stop_reason")))
            _need(m is not None and n < len(earlier_admitted) and m.group(1) == earlier_admitted[n],
                  f"earlier batch {b} is not an admitted timeout")
        _need(sorted(ev.get("quarantine") or []) == sorted(earlier_admitted + [job]),
              f"quarantine {ev.get('quarantine')} holds more than the admitted timeouts")
        _need(sorted(ev.get("adjudications") or []) == earlier, f"stray adjudications {ev.get('adjudications')}")
        _need(sorted(ev.get("resolutions") or []) == earlier, f"stray resolutions {ev.get('resolutions')}")

    def a8():
        led = ev.get("ledger")
        _need(isinstance(led, dict) and led.get("uncertain") is None, f"event count uncertain: "
              f"{(led or {}).get('uncertain') if isinstance(led, dict) else led}")
        _need(job is not None and attempt is not None, "no valid event key: the count would be uncertain")
        _need(within_bounds(led, cfg), f"budget: {led.get('used')} events, {(led.get('admitted_by_config') or {})}")

    checks = {"A1": _check(a1), "A2": _check(a2), "A3": _check(a3), "A4": _check(a4), "A5": _check(a5),
              "A6": _check(a6), "A7": _check(a7), "A8": _check(a8)}
    ok = all(v["ok"] for v in checks.values())
    key = [cfg, bid, job, attempt] if job is not None and attempt is not None else None
    if pend is None:
        try:
            pend = pending_after(sample, states)
        except Exception:                     # noqa: BLE001
            pend = None
    led = ev.get("ledger") if isinstance(ev.get("ledger"), dict) else {}
    used = led.get("used") if is_int(led.get("used")) else None
    cfg_adm = (led.get("admitted_by_config") or {}).get(cfg, 0) if isinstance(led.get("admitted_by_config"),
                                                                              dict) else None
    sha = dict(job_rec.get("sha256") or {}) if isinstance(job_rec.get("sha256"), dict) else {}
    sha["state"] = ev.get("state_sha256")
    if ev.get("manifest_sha256") is not None:
        sha["manifest"] = ev.get("manifest_sha256")
    return {"schema": ADJ_SCHEMA, "result": "admitted" if ok else "refused", "checks": checks,
            "config_id": cfg, "batch_id": bid, "job_id": job, "attempt_id": attempt, "event_key": key,
            "raw_label": "timeout" if ((st or {}).get("labels") or {}).get(job) == "timeout" else None,
            "disposition": DISPOSITION_NONKILL if ok else None,
            "pending_after": pend if ok else pend, "terminal": (pend == []) if ok and pend is not None else False,
            "evidence_sha256": sha,
            "budget": {"used_before": used, "cfg_admitted_before": cfg_adm,
                       "used_after": (used + 1) if is_int(used) else None,
                       "cfg_admitted_after": (cfg_adm + 1) if ok and is_int(cfg_adm) else cfg_adm,
                       "max_events": MAX_EVENTS, "max_cfg_admitted": MAX_CFG_ADMITTED},
            "raw": {k: job_rec.get(k) for k in ("guard", "classification", "policy_result", "cr_exec_run")}}


# ========================================================================================== D4: the event ledger
def event_ledger(sources) -> dict:
    """D4: one event per (config_id, batch_id, job_id, attempt_id), whatever the number of sources that show it.
    Sources: waivers (count = timeouts_counted, exactly int 1), adjudications (admitted / refused), interrupted
    attempts and unadjudicated timeouts. A disagreeing duplicate, a fork (two adjudications for one batch), a
    missing / bool / wrong count, or a malformed key makes the count UNCERTAIN (the driver HALTs).

    Fix round 3 (review R1, ruling c33b0e84/R2): a source WITHOUT a complete, well-formed key (key None, or any of
    config / batch / job / attempt None or of the wrong type / format) makes the count UNCERTAIN - never "one known
    slot", since the number and the deduplication cannot be established. ``keyless`` stays as a diagnostic lower
    bound only: it never supplies capacity. A non-list ``sources``, a non-record source or an unknown source kind is
    uncertain too (never an empty authoritative ledger); only an explicit empty list is the authoritative zero."""
    events, keyless, uncertain = {}, 0, None
    forks = {}
    if not isinstance(sources, list):
        uncertain = f"the ledger sources are not a list ({type(sources).__name__})"
    for s in sources if isinstance(sources, list) else []:
        if not isinstance(s, dict):
            uncertain = uncertain or "a ledger source is not a record"
            continue
        src, key, disp = s.get("source"), s.get("key"), s.get("disposition")
        if src not in LEDGER_SOURCES:
            uncertain = uncertain or f"unknown ledger source kind {src!r}"
            continue
        if not isinstance(disp, str) or not disp:
            uncertain = uncertain or f"ledger source {src} has no disposition"
            continue
        if src == "waiver":
            if not is_int(s.get("count")) or s.get("count") != 1:
                uncertain = uncertain or f"waiver timeouts_counted {s.get('count')!r} is not exactly 1"
                continue
        why = event_key_problem(key)
        if why is not None:
            if key is None or (isinstance(key, list) and any(k is None for k in key)):
                keyless += 1                  # diagnostic, non-authoritative
            uncertain = uncertain or f"{src}: missing or invalid event identity ({why}): the count is uncertain"
            continue                          # round 11 (finding 5): its unvalidated ids are never hashed (no fork)
        t = tuple(key)
        if src == "adjudication":
            forks.setdefault((key[0], key[1]), []).append(t)
        if t in events and events[t] != disp:
            uncertain = uncertain or f"event {list(t)}: sources disagree ({events[t]} / {disp})"
        events.setdefault(t, disp)
    for fk, keys in forks.items():
        if len(keys) > 1:
            uncertain = uncertain or f"fork: {len(keys)} adjudications for config {fk[0]} batch {fk[1]}"
    adm = {}
    for t, disp in events.items():
        if disp == "admitted":
            adm[t[0]] = adm.get(t[0], 0) + 1
    return {"uncertain": uncertain, "events": [list(t) for t in events], "keyless": keyless,
            "used": len(events) + keyless, "admitted_by_config": adm,
            "keyless_note": "keyless is a diagnostic lower bound only; any keyless source makes the count uncertain"}


def event_key_problem(key) -> str | None:
    """None for a complete event key [config_id, batch_id, job_id, attempt_id] of the exact types / formats; else
    why not (fix round 3, review R1)."""
    if not isinstance(key, list) or len(key) != 4:
        return f"not a 4-element list: {key!r}"
    cfg, bid, job, att = key
    if not isinstance(cfg, str) or not CONFIG_ID.fullmatch(cfg):
        return f"config id {cfg!r}"
    if not isinstance(bid, str) or not BATCH_ID.fullmatch(bid):
        return f"batch id {bid!r}"
    if not isinstance(job, str) or not HEX32.fullmatch(job):
        return f"job id {job!r}"
    if not isinstance(att, str) or not HEX32.fullmatch(att):
        return f"attempt id {att!r}"
    return None


def within_bounds(led, config_id) -> bool:
    """D4: admit only if used + 1 <= MAX_EVENTS and cfg_admitted + 1 <= MAX_CFG_ADMITTED (the PROPOSED count after
    admission); an uncertain ledger or a missing / bool count refuses. Fix round 3 (review R1): False whenever the
    ledger is uncertain or carries any keyless source, however much nominal capacity is left."""
    if not isinstance(led, dict) or led.get("uncertain") is not None:
        return False
    kl = led.get("keyless", 0)
    if not is_int(kl) or kl != 0:
        return False
    used, by = led.get("used"), led.get("admitted_by_config")
    if not is_int(used) or not isinstance(by, dict):
        return False
    cfg = by.get(config_id, 0)
    if not is_int(cfg) or any(not is_int(v) for v in by.values()):
        return False
    return used + 1 <= MAX_EVENTS and cfg + 1 <= MAX_CFG_ADMITTED


# ============================================================================================ D1: legacy bridge
def bridge_problems(facts, identity, allowed=tuple(LEGACY_BRIDGES), *, verifying: bool = False) -> list:
    """D1: the facts recomputed from disk against the exact legacy identity. Creation refuses an existing bridge;
    read-only re-verification (``verifying``) accepts the bridge file itself (Codex 9f68eb98)."""
    out = []
    try:
        idn, f = identity, facts
        rep = f.get("report") or {}
        scr = rep.get("screening") or {}
        sha = f.get("sha256") or {}
        if idn.get("config_id") not in allowed:
            out.append(f"{idn.get('config_id')} has no legacy bridge (only {list(allowed)})")
        if rep.get("config_id") != idn.get("config_id"):
            out.append("the report is another config's")
        if f.get("work_root_canonical") is not True or _norm(f.get("work_root")) != _norm(idn.get("work_root")):
            out.append("the work root is not the canonical one")
        if "work_root" in rep and _norm(rep.get("work_root")) != _norm(idn.get("work_root")):
            out.append("the report names another work root")
        for k, ik in (("report", "report_sha256"), ("state", "state_sha256"), ("batch_spec", "batch_spec_sha256"),
                      ("plan", "plan_sha256"), ("old_go", "old_go_sha256"), ("old_acceptance", "old_acceptance_sha256")):
            if not HEX64.fullmatch(str(idn.get(ik))) or sha.get(k) != idn.get(ik):
                out.append(f"{k} sha256 {sha.get(k)} is not {idn.get(ik)}")
        if scr.get("state_sha256") != idn.get("state_sha256"):
            out.append("the report's state_sha256 is not the state's")
        if rep.get("stop") is not None or scr.get("stopped") is not False or scr.get("pending") != []:
            out.append("the report is not a clean stop-None session")
        if rep.get("review_ref") is not None:
            out.append("the report carries a review_ref")
        if rep.get("policy_version") != idn.get("policy_version") or idn.get("policy_version") != \
                LEGACY_POLICY_VERSION:
            out.append(f"policy {rep.get('policy_version')} is not the legacy {LEGACY_POLICY_VERSION}")
        if rep.get("driver_sha256") != idn.get("driver_sha256") or f.get("plan_driver_sha256") != \
                idn.get("driver_sha256"):
            out.append("the legacy driver identity differs")
        if (rep.get("plan") or {}).get("sha256") != idn.get("plan_sha256"):
            out.append("the report's plan is not the legacy plan")
        sample = idn.get("sample")
        if not isinstance(sample, list) or len(sample) != 24 or rep.get("calibration_batch") != sample or \
                f.get("plan_sample") != sample or (rep.get("plan") or {}).get("calibration_batch") != sample:
            out.append("the 24 sample ids are not the plan's, in order")
        if f.get("manifest_verified") is not True or f.get("manifest_sha256") != idn.get("source_manifest_sha256") \
                or (rep.get("manifest") or {}).get("sha256") != idn.get("source_manifest_sha256"):
            out.append("the source manifest does not re-verify")
        if f.get("reports") != ["report_session-000.json"]:
            out.append(f"reports {f.get('reports')}: exactly one is allowed")
        existing = list(f.get("existing") or [])
        if verifying:
            existing = [e for e in existing if e != "legacy_bridge.json"]
        if existing:
            out.append(f"existing {existing} in the config root (bridge / waiver / resolution / cap records)")
    except Exception as exc:                  # noqa: BLE001
        out.append(f"malformed facts: {type(exc).__name__}: {exc}")
    return out


def bridge_record(facts, identity, *, go_ref) -> dict:
    """The legacy bridge record (stage A write). Deterministic: no timestamp, no self hash."""
    return {"schema": BRIDGE_SCHEMA, "stage": "A", "go_ref": go_ref, "kind": "legacy_bridge",
            **{k: identity.get(k) for k in ("config_id", "work_root", "report_rel", "report_sha256", "state_rel",
                                            "state_sha256", "batch_spec_rel", "batch_spec_sha256", "policy_version",
                                            "plan_sha256", "driver_sha256", "source_manifest_sha256",
                                            "old_go_sha256", "old_acceptance_sha256", "sample")},
            "grants": {"progression_only": True, "cap_eligible": False, "new_result": False},
            "verified_sha256": dict(sorted((facts.get("sha256") or {}).items())),
            "note": "progression only: the policy/1 report keeps its bytes and meaning; no rerun, measurement, cap or "
                    "relabel (design v3 D1)"}


def verify_bridge(rec, facts, identity, *, go_ref, allowed=tuple(LEGACY_BRIDGES)) -> list:
    """D1 + 9f68eb98: a later read-only check ACCEPTS the same valid existing bridge."""
    out = bridge_problems(facts, identity, allowed, verifying=True)
    if not isinstance(rec, dict):
        return out + ["the bridge record is not a record"]
    if rec.get("go_ref") != go_ref:
        out.append(f"the bridge names GO {rec.get('go_ref')}, not {go_ref}")
    if not _same(rec, bridge_record(facts, identity, go_ref=rec.get("go_ref"))):
        out.append("the bridge record is not the one the identity and the current bytes give")
    return out


# ===================================================================================== v2 §2: retained-halt waiver
def _counts(state: dict) -> dict:
    lab = list((state.get("labels") or {}).values())
    return {"K": lab.count("killed"), "S": lab.count("survived"), "T": lab.count("timeout"),
            "P": len(state.get("pending") or []), "Q": len(state.get("quarantined") or [])}


def waiver_problems(facts, identity, allowed=tuple(RETAINED_HALTS), *, verifying: bool = False) -> list:
    out = []
    try:
        idn, f = identity, facts
        st, rep, sha = f.get("state") or {}, f.get("report") or {}, f.get("sha256") or {}
        if idn.get("config_id") not in allowed:
            out.append(f"{idn.get('config_id')} has no retained halt (only {list(allowed)})")
        if rep.get("config_id") != idn.get("config_id"):
            out.append("the report is another config's")
        if f.get("work_root_canonical") is not True:
            out.append("the work root is not the canonical one")
        for k in ("report", "state"):
            if not HEX64.fullmatch(str(idn.get(f"{k}_sha256"))) or sha.get(k) != idn.get(f"{k}_sha256"):
                out.append(f"{k} sha256 {sha.get(k)} is not {idn.get(f'{k}_sha256')}")
        m = TIMEOUT_REASON.fullmatch(str(st.get("stop_reason")))
        if st.get("stopped") is not True or m is None or m.group(1) != idn.get("job_id"):
            out.append(f"stop reason {st.get('stop_reason')!r} is not timeout: {idn.get('job_id')}")
        if (rep.get("stop") or {}).get("kind") != "timeout":
            out.append("the report's stop is not the timeout")
        if st.get("batch_id") != idn.get("batch_id"):
            out.append("another batch")
        if _counts(st) != idn.get("counts"):
            out.append(f"counts {_counts(st)} are not {idn.get('counts')}")
        if f.get("attempt_id") != idn.get("attempt_id"):
            out.append("the timed-out attempt is not the recorded one")
        if f.get("reports") != ["report_session-000.json"]:
            out.append(f"reports {f.get('reports')}: exactly one is allowed")
        existing = list(f.get("existing") or [])
        if verifying:
            existing = [e for e in existing if e != "halt_waiver.json"]
        if existing:
            out.append(f"existing {existing} (waiver / resolution / batch_001 / second report)")
    except Exception as exc:                  # noqa: BLE001
        out.append(f"malformed facts: {type(exc).__name__}: {exc}")
    return out


def waiver_record(facts, identity, *, go_ref, operator_ref) -> dict:
    st = facts.get("state") or {}
    return {"schema": WAIVER_SCHEMA, "stage": "A", "go_ref": go_ref, "operator_ref": operator_ref,
            **{k: identity.get(k) for k in ("config_id", "work_root", "report_rel", "report_sha256", "state_rel",
                                            "state_sha256", "batch_id", "job_id", "attempt_id", "counts")},
            "stop_reason": st.get("stop_reason"),
            "event_key": [identity.get("config_id"), identity.get("batch_id"), identity.get("job_id"),
                          identity.get("attempt_id")],
            "disposition": "retained_halt_waived_for_progression", "timeouts_counted": 1, **WAIVER_REFS,
            "grants": {"resolution": False, "survivor_credit": False, "cap_eligible": False,
                       "progression_only": True},
            "note": "no resolution, no file touched, no measurement, no survivor credit, never cap-eligible "
                    "(design v2 §2); the 2 survivors stay uncompleted screening survivors"}


def verify_waiver(rec, facts, identity, *, go_ref, allowed=tuple(RETAINED_HALTS)) -> list:
    out = waiver_problems(facts, identity, allowed, verifying=True)
    if not isinstance(rec, dict):
        return out + ["the waiver record is not a record"]
    if rec.get("go_ref") != go_ref:
        out.append(f"the waiver names GO {rec.get('go_ref')}, not {go_ref}")
    if not _same(rec, waiver_record(facts, identity, go_ref=rec.get("go_ref"), operator_ref=rec.get("operator_ref"))):
        out.append("the waiver record is not the one the identity and the current bytes give")
    return out


# ============================================================================================== two-stage GO
def _hex_map(m) -> bool:
    return isinstance(m, dict) and all(isinstance(k, str) and isinstance(v, str) and HEX64.fullmatch(v)
                                       for k, v in m.items())


def go_stage_problems(rec, *, go_ref, stage, action, current, required_acceptances=STAGE_B_ACCEPTANCES) -> list:
    """Codex 9f68eb98 + fix round 3 (review R3, ruling c33b0e84/R1): ONE stable go_ref, stage A and stage B named
    separately, schema s1-t15c-go-stage/1. Every bound value is compared with ``current``, the DRIVER's own
    recomputation at the gate (roots, code / plan bytes, plan inventory map, src_root manifest, the allowlisted
    configs, the bounds, and for stage B the actual stage A record bytes and bridge / waiver bytes) - a record never
    supplies its own comparison values.

     * Stage A: operations exactly [bridge-legacy, waive-halt]; configs {operation: [config ids]} exactly the
       identity tables' (the ONE legacy bridge, the ONE retained halt); bounds exactly zero sampled jobs and zero
       completions. ``action`` (when given) must be one of them, for ``current["config"]`` in its list.
     * Stage B: operations exactly [session]; configs exactly the plan's configs after the bridged / waived prefix,
       in order (configs 3-12 for the real plan); the session's ``current["config"]`` must be one of them; it binds
       stage A's record sha256 (another A record is refused), the bridge / waiver hashes and the acceptance hashes.
       Stage A never names stage B bytes; no record names its own bytes.

    The reviewer_decision_ref and operator_authorization_ref are FREE TEXT: they must be nonempty strings so that
    they are recorded, but their content is never authority and is never checked as evidence that a scoped operator
    authorization or a reviewer decision exists (ruling c33b0e84/R1: not authority)."""
    out = []
    if not isinstance(rec, dict):
        return ["the GO stage record is not a record"]
    cur = current if isinstance(current, dict) else {}
    try:
        keys = set(GO_KEYS) | (set(GO_STAGE_B_KEYS) if stage == "B" else set())
        if set(rec) != keys:
            out.append(f"GO stage keys {sorted(rec)} are not {sorted(keys)}")
        if rec.get("schema") != GO_SCHEMA:
            out.append("GO stage schema")
        if rec.get("go_ref") != go_ref or not isinstance(go_ref, str) or not go_ref:
            out.append(f"GO stage go_ref {rec.get('go_ref')!r} is not {go_ref!r}")
        if stage not in GO_OPERATIONS or rec.get("stage") != stage:
            out.append(f"the record is stage {rec.get('stage')!r}, not stage {stage}")
        ops = GO_OPERATIONS.get(stage)
        if rec.get("operations") != ops:
            out.append(f"stage {stage} allows exactly the operations {ops}")
        if action is not None and (action not in (rec.get("operations") or []) or action not in (ops or [])):
            out.append(f"stage {stage} does not authorize {action}")
        roots, croots = rec.get("roots"), cur.get("roots")
        if not isinstance(roots, dict) or set(roots) != set(GO_ROOTS) or not isinstance(croots, dict) or \
                any(not isinstance(croots.get(k), str) or not croots.get(k) or not isinstance(roots.get(k), str)
                    or _norm(roots.get(k)) != _norm(croots.get(k)) for k in GO_ROOTS):
            out.append(f"the GO binds other canonical roots {roots} (current {croots})")
        for k in ("driver_sha256", "timeout_policy_sha256", "plan_sha256", "source_manifest_sha256"):
            if not HEX64.fullmatch(str(rec.get(k))) or rec.get(k) != cur.get(k):
                out.append(f"the GO binds another {k}")
        inv = rec.get("inventory_sha256")
        if not _hex_map(inv) or not inv or not _same(inv, cur.get("inventory_sha256")):
            out.append("the GO binds another plan inventory identity (inventory_sha256)")
        for k in ("reviewer_decision_ref", "operator_authorization_ref"):
            if not isinstance(rec.get(k), str) or not rec.get(k).strip():
                out.append(f"no {k} (a free-text reference is recorded, never treated as authority)")
        cfgs = rec.get("configs")
        if stage == "A":
            if not _same(rec.get("bounds"), STAGE_A_BOUNDS) or not _same(cur.get("bounds"), STAGE_A_BOUNDS):
                out.append(f"stage A bounds must be exactly {STAGE_A_BOUNDS} (zero sampled jobs)")
            want = cur.get("configs")
            if not isinstance(cfgs, dict) or set(cfgs) != set(GO_OPERATIONS["A"]) or not isinstance(want, dict) or \
                    not _same(cfgs, want):
                out.append(f"stage A configs {cfgs} are not the named writes {want}")
            elif action is not None and cur.get("config") not in (cfgs.get(action) or []):
                out.append(f"stage A does not authorize {action} for {cur.get('config')!r}")
        elif stage == "B":
            want_b = stage_b_bounds((cur.get("bounds") or {}).get("continuation_reserve_s", float("nan"))) \
                if isinstance(cur.get("bounds"), dict) else None
            if want_b is None or not _same(rec.get("bounds"), cur.get("bounds")) or \
                    not _same(rec.get("bounds"), want_b):
                out.append(f"stage B bounds {rec.get('bounds')} are not {cur.get('bounds')}")
            want = cur.get("configs")
            if not isinstance(cfgs, list) or len(set(map(str, cfgs))) != len(cfgs) or not isinstance(want, list) or \
                    cfgs != want or set(cfgs) & set(required_acceptances):
                out.append(f"stage B configs {cfgs} are not the allowlist {want} (in order)")
            elif action is not None and cur.get("config") not in cfgs:
                out.append(f"stage B does not authorize a session of {cur.get('config')!r} (allowlist {cfgs})")
            sa = rec.get("stage_a_sha256")
            if not HEX64.fullmatch(str(sa)) or sa != cur.get("stage_a_sha256"):
                out.append("stage B binds another stage A record (stage_a_sha256)")
            for k in ("bridge_sha256", "waiver_sha256"):
                if not _hex_map(rec.get(k)) or not _same(rec.get(k), cur.get(k)) or \
                        not set(rec.get(k)) <= set(required_acceptances):
                    out.append(f"stage B binds other {k} {rec.get(k)} (current {cur.get(k)})")
            acc = rec.get("acceptance_sha256")
            if not isinstance(acc, dict) or set(acc) != set(required_acceptances) or not _hex_map(acc):
                out.append(f"stage B must bind the acceptance sha256 of exactly {list(required_acceptances)}")
    except Exception as exc:                  # noqa: BLE001 - a malformed record refuses, never raises
        out.append(f"malformed GO stage record: {type(exc).__name__}: {exc}")
    return out


# ============================================================ ruling c33b0e84/R4.1: prior import-invalid done items
def import_invalid_problems(job, res, facts, *, eligible, plan_sha256, probe_sha256) -> list:
    """Ruling c33b0e84/R4.1: an earlier done item labelled error passes an admission only when its import-invalid
    diagnosis lineage validates END TO END from the driver's recomputed ``facts`` (never from a status field or a
    disposition string alone): an eligible sampled id of the plan; the original raw label (error / error:collection)
    kept; the disposition record at its job's dg directory with the recomputed sha the state names, for this job,
    policy/1 or policy/2, NONKILL, bound to this session's plan and probe bytes; the matched control / mutated
    pre-import / mutated records and the spec with recomputed hashes (control imported with its source unchanged,
    the pre-import validation ok, the mutation applied); policy_result.json for this job not halted, naming that
    disposition, with the same raw result; and no diagnosis halt. It stays import_invalid (never K / S / T)."""
    out = []
    try:
        r = res if isinstance(res, dict) else None
        f = facts if isinstance(facts, dict) else None
        if r is None or not f or not isinstance(f.get("disposition"), dict):
            return [f"{job}: no verified diagnosis lineage (a disposition string alone is not evidence)"]
        if not isinstance(eligible, (list, tuple)) or job not in eligible:
            out.append(f"{job} is not an eligible screening id of the plan")
        if r.get("label") != "error" or r.get("guard_status") != "error:collection" or r.get("exec_status") != "ok":
            out.append("the original raw label is not error / error:collection")
        pol = r.get("policy") if isinstance(r.get("policy"), dict) else {}
        if r.get("driver_disposition") != IMPORT_INVALID or pol.get("canonical_reason") != CANON_ERROR or \
                pol.get("halt") is not False:
            out.append("the state result is not an admitted import-invalid candidate")
        dsha = f.get("disposition_sha256")
        if f.get("disposition_path_ok") is not True or not HEX64.fullmatch(str(dsha)) or \
                (r.get("diagnosis") or {}).get("disposition_sha256") != dsha:
            out.append("the disposition record is not the one the state names (path / recomputed sha256)")
        d = f["disposition"]
        if d.get("driver_disposition") != IMPORT_INVALID or d.get("job_id") != job or d.get("nonkill") is not True:
            out.append("the disposition is not this job's NONKILL import-invalid candidate")
        if d.get("policy_version") not in (POLICY_VERSION, LEGACY_POLICY_VERSION):
            out.append(f"the disposition's policy {d.get('policy_version')!r} is not a reviewed policy/1 or policy/2")
        # round 11 (finding 3): type-exact (canonical JSON), so raw_unchanged 1 is not True
        if not _same(d.get("canonical"), {"label": "error", "guard_status": "error:collection",
                                          "raw_unchanged": True}):
            out.append("the disposition does not keep the canonical label")
        if (d.get("plan") or {}).get("sha256") != plan_sha256 or not HEX64.fullmatch(str(plan_sha256)):
            out.append("the diagnosis is bound to another plan")
        if (d.get("probe") or {}).get("sha256") != probe_sha256 or not HEX64.fullmatch(str(probe_sha256)):
            out.append("the diagnosis is bound to another probe")
        sp = f.get("spec") or {}
        if sp.get("path_ok") is not True or (d.get("spec") or {}).get("sha256") != sp.get("sha256") or \
                not HEX64.fullmatch(str(sp.get("sha256"))):
            out.append("the diagnosis spec does not recompute")
        recs = f.get("records") if isinstance(f.get("records"), dict) else {}
        for k in ("control", "mutated_preimport", "mutated"):
            x = recs.get(k) if isinstance(recs.get(k), dict) else {}
            if x.get("path_ok") is not True or not HEX64.fullmatch(str(x.get("sha256"))) or \
                    ((d.get("records") or {}).get(k) or {}).get("sha256") != x.get("sha256"):
                out.append(f"the diagnosis {k} record does not recompute")
        body = {k: (recs.get(k) or {}).get("body") if isinstance(recs.get(k), dict) else None for k in recs}
        ctl, pre, mut = (body.get(k) if isinstance(body.get(k), dict) else {} for k in
                         ("control", "mutated_preimport", "mutated"))
        if ctl.get("imported") is not True or (ctl.get("source") or {}).get("unchanged") is not True:
            out.append("the unmutated control did not import with its source unchanged")
        if (pre.get("validation") or {}).get("ok") is not True:
            out.append("the mutated pre-import validation is not ok")
        if (mut.get("mutation") or {}).get("applied") is not True:
            out.append("the mutation was not applied in the mutated child")
        pr = f.get("policy_result") if isinstance(f.get("policy_result"), dict) else {}
        dg = pr.get("diagnosis") if isinstance(pr.get("diagnosis"), dict) else {}
        if pr.get("job_id") != job or pr.get("halt") is not False or pr.get("reason") is not None or \
                dg.get("disposition") != IMPORT_INVALID or dg.get("sha256") != dsha:
            out.append("policy_result.json does not record this job's admitted diagnosis")
        if not _same({k: v for k, v in r.items() if k not in ("driver_disposition", "diagnosis", "policy")},
                     pr.get("raw")):
            out.append("the state result is not policy_result.json's raw result")
        if f.get("diagnosis_halt") is not False:
            out.append("a diagnosis halt record exists for this job")
    except Exception as exc:                  # noqa: BLE001 - malformed facts refuse, never raise
        out.append(f"malformed import-invalid facts: {type(exc).__name__}: {exc}")
    return out


# ============================================================================================ D4: acceptance
def acceptance_problems(rec, facts, *, file_config_id, dir_go_id, current_go, work_root, linked=None,
                        legacy_configs=tuple(LEGACY_BRIDGES), halt_configs=tuple(RETAINED_HALTS)) -> list:
    """D4: the reviewer-owned acceptance record, bound to the ACTUAL report's identity (Codex 9f68eb98): its bytes
    (sha256), its own plan / driver / source / policy / config and its state sha (recomputed), not just the echoed
    metadata. Progression only; never a clean-completion or cap claim."""
    out = []
    if not isinstance(rec, dict):
        return ["the acceptance is not a record"]
    try:
        disp = rec.get("disposition")
        extra = {"accepted_legacy_clean": {"bridge_path", "bridge_sha256"},
                 "accepted_retained_halt": {"waiver_path", "waiver_sha256"}}.get(disp, set())
        if set(rec) != set(ACCEPTANCE_KEYS) | extra:
            out.append(f"acceptance keys {sorted(rec)} are not the exact schema")
        if rec.get("schema") != ACCEPT_SCHEMA or rec.get("reviewer") != "codex":
            out.append("acceptance schema / reviewer")
        if disp not in DISPOSITIONS:
            out.append(f"unknown disposition {disp!r}")
        if rec.get("config_id") != file_config_id:
            out.append("the file name's config id is not the record's")
        if not (rec.get("go_ref") == dir_go_id == current_go):
            out.append(f"acceptance go_ref {rec.get('go_ref')} / directory {dir_go_id} / current {current_go}")
        if _norm(rec.get("work_root")) != _norm(work_root):
            out.append("the acceptance names another work root")
        f = facts if isinstance(facts, dict) else {}
        rep = f.get("report") if isinstance(f.get("report"), dict) else {}
        if _norm(rec.get("report_path")) != _norm(f.get("path")) or f.get("under_work_root") is not True:
            out.append("report_path is not the config's report under the work root")
        if rec.get("report_sha256") != f.get("sha256") or not HEX64.fullmatch(str(f.get("sha256"))):
            out.append("report_sha256 does not recompute")
        if f.get("state_sha256_ok") is not True:
            out.append("the report's state sha256 does not recompute")
        if rep.get("config_id") != rec.get("config_id"):
            out.append("the report is another config's")
        for k, actual in (("policy_version", rep.get("policy_version")),
                          ("plan_sha256", (rep.get("plan") or {}).get("sha256")),
                          ("driver_sha256", rep.get("driver_sha256")),
                          ("source_manifest_sha256", (rep.get("manifest") or {}).get("sha256"))):
            if rec.get(k) != actual or actual is None:
                out.append(f"{k} {rec.get(k)} is not the report's {actual}")
        acc2 = rep.get("accounting_v2") if isinstance(rep.get("accounting_v2"), dict) else {}
        t = acc2.get("T")
        if disp in ("accepted_clean", "accepted_censored"):
            if rep.get("policy_version") != POLICY_VERSION or rep.get("stop") is not None:
                out.append(f"{disp} needs a policy/2 report with stop None")
            if rep.get("go_ref") != current_go:
                out.append("the report ran under another GO")
            if not is_int(t):
                out.append(f"the report's T {t!r} is not an int")
            elif disp == "accepted_clean" and t != 0:
                out.append("accepted_clean needs T == 0")
            elif disp == "accepted_censored" and (t < 1 or rep.get("cap") is not None):
                out.append("accepted_censored needs T >= 1 and no cap")
        elif disp == "accepted_legacy_clean":
            if rec.get("config_id") not in legacy_configs or rep.get("stop") is not None or \
                    rep.get("policy_version") != LEGACY_POLICY_VERSION:
                out.append("accepted_legacy_clean is only for the legacy bridge config's clean policy/1 report")
        elif disp == "accepted_retained_halt":
            if rec.get("config_id") not in halt_configs or (rep.get("stop") or {}).get("kind") != "timeout":
                out.append("accepted_retained_halt is only for the retained timeout halt")
        if extra:
            pk, sk = sorted(extra)                 # bridge_path, bridge_sha256 / waiver_path, waiver_sha256
            ln = linked if isinstance(linked, dict) else {}
            if ln.get("ok") is not True or _norm(ln.get("path")) != _norm(rec.get(pk)) or \
                    ln.get("sha256") != rec.get(sk) or not HEX64.fullmatch(str(rec.get(sk))):
                out.append(f"the {pk.split('_')[0]} does not pass or is not the one named")
    except Exception as exc:                  # noqa: BLE001
        out.append(f"malformed acceptance facts: {type(exc).__name__}: {exc}")
    return out


# ======================================================================== §4 i: lineage of a policy/2 config chain
def _ids_ok(xs) -> bool:
    """A duplicate-free JSON list of 32-hex job ids (exact types)."""
    return type(xs) is list and all(type(j) is str and HEX32.fullmatch(j) for j in xs) and len(set(xs)) == len(xs)


def _batch_problems(b: str, s, timeout_job) -> tuple:
    """Fix round 4 (R4): (problems, attempted ids in batch order) of ONE batch state, checked as run_batch writes it.
    ``timeout_job`` None: a complete batch - every item done, nothing pending or quarantined, not stopped. Otherwise
    the batch stopped on that guard timeout: done is the batch prefix before it, it alone is quarantined, the rest is
    pending. labels and results are exactly the attempted ids; every done item is a policy-continued kill / survivor
    (or an import-invalid error with its disposition); the timed-out item keeps the raw label timeout."""
    if not isinstance(s, dict):
        return [f"batch {b}: the state is not a record"], []
    out = []
    for name in ("batch", "done", "pending", "quarantined"):
        if not _ids_ok(s.get(name)):
            out.append(f"batch {b}: {name} is not a duplicate-free list of job ids")
    labels, results = s.get("labels"), s.get("results")
    if type(labels) is not dict or type(results) is not dict:
        out.append(f"batch {b}: labels / results are not records")
    if out:
        return out, []
    if s.get("schema") != COORD_SCHEMA or s.get("batch_id") != b:
        out.append(f"batch {b}: the state's schema / batch_id {s.get('schema')} / {s.get('batch_id')}")
    batch = s["batch"]
    if timeout_job is None:
        attempted, want = list(batch), (list(batch), [], [])
        if s.get("stopped") is not False or s.get("stop_reason") is not None:
            out.append(f"batch {b}: a complete batch must be stopped False with no stop_reason")
    elif timeout_job not in batch:
        return out + [f"batch {b}: the timed-out job {timeout_job} is not in the batch"], []
    else:
        k = batch.index(timeout_job)
        attempted, want = batch[:k + 1], (batch[:k], [timeout_job], batch[k + 1:])
        if s.get("stopped") is not True:
            out.append(f"batch {b}: a timeout stop must be stopped True")
    for name, w in zip(("done", "quarantined", "pending"), want):
        if s[name] != w:
            out.append(f"batch {b}: {name} is not the exact partition of the batch (expected {len(w)} ids in order)")
    if set(labels) != set(attempted) or set(results) != set(attempted):
        out.append(f"batch {b}: labels / results are not exactly the {len(attempted)} attempted ids")
    for j in attempted:
        r, lab = results.get(j), labels.get(j)
        if not isinstance(r, dict) or type(lab) is not str or r.get("label") != lab:
            out.append(f"batch {b}: {j}'s label is missing or is not its result's")
        elif j == timeout_job:
            if lab != "timeout":
                out.append(f"batch {b}: the timed-out {j} is labelled {lab!r}, not timeout")
        elif not isinstance(r.get("policy"), dict) or r["policy"].get("halt") is not False:
            out.append(f"batch {b}: done item {j} was not continued by the policy")
        elif lab not in DONE_LABELS and not (lab == "error" and r.get("driver_disposition") == IMPORT_INVALID):
            out.append(f"batch {b}: done item {j} has label {lab!r} (not a kill, a survivor or an import-invalid)")
    return out, attempted


def _spec_problems(b: str, sp, items, inventory_sha256) -> list:
    """Fix round 4 (R4): the PARSED batch manifest of batch ``b`` - batch 000 is cr_coord's manifest, later batches
    the driver's continuation manifests - is bound to its state's items and to the plan's inventory."""
    keys = SPEC_KEYS if b == "000" else CONT_SPEC_KEYS
    if not isinstance(sp, dict) or set(sp) != keys:
        return [f"batch {b}: the batch spec is not a parsed manifest with exactly the keys {sorted(keys)}"]
    out = []
    if sp["schema"] != COORD_SCHEMA or not is_int(sp["batch_index"]) or sp["batch_index"] != int(b):
        out.append(f"batch {b}: the spec's schema / batch_index")
    if inventory_sha256 is None or sp["inventory_sha256"] != inventory_sha256:
        out.append(f"batch {b}: the spec is bound to another inventory")
    if sp["items"] != items:
        out.append(f"batch {b}: the spec's items are not the batch the state ran")
    if b != "000" and (sp["policy_version"] != POLICY_VERSION or sp["timeout_policy"] != TIMEOUT_POLICY):
        out.append(f"batch {b}: the continuation spec is not policy/2's")
    return out


def _attempt_clean(a) -> bool:
    """cr_reconcile.attempt_clean, restated: an attempt counts only if guard-clean."""
    return (isinstance(a, dict) and a.get("stopped") is False and a.get("exec_status") == "ok"
            and a.get("cleanup_verified") is True and (a.get("label"), a.get("guard_status")) in CLEAN_PAIRS)


def _completion_problems(j: str, f, view, *, required, pool_sha256) -> list:
    """Fix round 4 (R4): survivor ``j``'s completion is a clean outcome over the FULL frozen pool - recomputed from
    the parsed record (the one named, bytes bound, contained), never a truthy flag or a non-null label: survived iff
    every required shard ran once, in order, guard-clean survived; killed iff the last attempt is a guard-clean kill,
    every attempt ran unstopped on the required shards in order and the rest were not run."""
    w = f"completion of {j}"
    if not isinstance(f, dict) or not f:
        return [f"survivors without a completion record: [{j!r}] ({w})"]
    if f.get("path_ok") is not True or f.get("sha256_ok") is not True or f.get("only_record") is not True:
        return [f"{w}: the record is not the single contained record whose bytes the report binds"]
    r = f.get("record")
    if not isinstance(r, dict):
        return [f"{w}: the record is not parseable"]
    out = []
    if r.get("schema") != COORD_SCHEMA or r.get("job_id") != j or r.get("screening_label") != "survived":
        out.append(f"{w}: the record is not this survivor's")
    if type(required) is not list or not required or r.get("required") != required:
        out.append(f"{w}: the record's shards {r.get('required')} are not the module's full shard set")
    if not isinstance(pool_sha256, str) or r.get("pool_sha256") != pool_sha256:
        out.append(f"{w}: the record is not over the frozen full pool")
    if r.get("refused") != [] or r.get("pending_shards") != []:
        out.append(f"{w}: refused or pending shards")
    atts = r.get("attempts")
    if type(atts) is not list or not atts or not all(isinstance(a, dict) for a in atts):
        return out + [f"{w}: no attempts"]
    shards = [a.get("shard") for a in atts]
    req = required if type(required) is list else []
    if _attempt_clean(atts[-1]) and atts[-1].get("label") == "killed":
        want = "killed"
        if shards != req[:len(atts)] or any(a.get("stopped") is not False for a in atts) or \
                r.get("not_run") != req[len(atts):]:
            out.append(f"{w}: a kill must end an unstopped in-order run with the remaining shards not run")
    elif all(_attempt_clean(a) and a.get("label") == "survived" for a in atts) and shards == req:
        want = "survived"
        if r.get("not_run") != []:
            out.append(f"{w}: a survivor ran every shard (not_run must be empty)")
    else:
        want = None
        out.append(f"{w}: the attempts are not a clean full-pool outcome (shards {shards})")
    if r.get("label") != want or r.get("resolution") != want:
        out.append(f"{w}: the recorded label {r.get('label')!r} is not the recomputed {want!r}")
    if not isinstance(view, dict) or view.get("label") != r.get("label"):
        out.append(f"{w}: the report's completion label is not the record's")
    return out


def chain_problems(c) -> list:
    """v2 §4 (i) + v3 D2: exactly one report, stop None, the current policy / GO / plan / config / sample; every
    continuation's adjudication (admitted, exact sha) and resolution (state sha) exist and are the batch's only ones,
    no orphans; batch states contiguous 000..n, each continuation batch exactly the earlier pending_after (recomputed
    independently), every attempted id once across states; the screening end is the last batch's (complete, or the
    terminal timeout with that adjudication's sha and no further batch); every survivor's completion record.

    Fix round 4 (Codex 75542098 R4): the lineage establishes EXACT sampled-work coverage. Batch 000's ordered items
    are the frozen sample; every batch spec is the PARSED manifest, bound to its state's items and the inventory;
    every batch's done / quarantined / pending partition and labels / results are exact (types, uniqueness, order);
    only sample ids appear, each attempted once, and every sample id is attempted (a valid terminal timeout is
    censored, not missing); every survivor's completion record is a recomputed clean full-pool outcome, and the
    report's accounting is the recomputation from the batch states. The hashes stay as an additional check."""
    out = []
    try:
        rep, cur = c.get("report"), c.get("current") or {}
        if c.get("reports") != ["report_session-000.json"] or not isinstance(rep, dict):
            return [f"reports {c.get('reports')}: exactly one parseable report is required (a fork or a crash)"]
        if rep.get("stop") is not None:
            out.append(f"the report stopped: {rep.get('stop')}")
        for k, ck in (("policy_version", "policy_version"), ("go_ref", "go_ref"), ("config_id", "config_id")):
            if rep.get(k) != cur.get(ck):
                out.append(f"report {k} {rep.get(k)} is not {cur.get(ck)}")
        if (rep.get("plan") or {}).get("sha256") != cur.get("plan_sha256"):
            out.append("the report's plan is not the current plan")
        sample = c.get("sample")
        if not _ids_ok(sample) or not sample:
            return out + ["the frozen sample is not a non-empty duplicate-free list of job ids"]
        if rep.get("calibration_batch") != sample:
            out.append("the report's sample is not the plan's")
        states, adjs, ress = c.get("states") or {}, c.get("adjudications") or {}, c.get("resolutions") or {}
        order = sorted(states)
        if not order or order != [f"{n:03d}" for n in range(len(order))]:
            return out + [f"batch states {order} are not contiguous from 000"]
        # fix round 4 (R4): the initial batch is exactly the frozen sample, in order
        if (states["000"] or {}).get("batch") != sample:
            out.append("batch 000's ordered items are not exactly the frozen sample")
        # fix round 4 (R4): every batch's exact partition, and coverage of the whole sample
        attempted_by, timeout_of = {}, {}
        for n, b in enumerate(order):
            s = states[b] if isinstance(states[b], dict) else {}
            m = TIMEOUT_REASON.fullmatch(str(s.get("stop_reason"))) if b in adjs else None
            timeout_of[b] = m.group(1) if m else None
            probs, attempted_by[b] = _batch_problems(b, states[b], timeout_of[b])
            out += probs
        # round 4b (ruling c33b0e84/R4.1 at predecessor-chain acceptance, not only at admission): every earlier
        # import-invalid done item passes the SAME end-to-end lineage validation as at admission, from the driver's
        # recomputed facts (eligible id of the plan, raw label, matched control / mutated records, binding hashes,
        # policy/1 or policy/2 NONKILL qualification, no diagnosis halt) - never a disposition string alone
        ii_facts = c.get("import_invalid") if isinstance(c.get("import_invalid"), dict) else {}
        for b in order:
            s = states[b] if isinstance(states[b], dict) else {}
            res, labs = s.get("results") or {}, s.get("labels") or {}
            for j in s.get("done") or []:
                r = res.get(j) if isinstance(res, dict) else None
                if (isinstance(labs, dict) and labs.get(j) == "error") or \
                        (isinstance(r, dict) and r.get("driver_disposition") == IMPORT_INVALID):
                    out += [f"batch {b}: import-invalid {j}: {p}" for p in import_invalid_problems(
                        j, r, ii_facts.get(j), eligible=cur.get("eligible"), plan_sha256=cur.get("plan_sha256"),
                        probe_sha256=cur.get("probe_sha256"))]
        everyone = [j for b in order for j in attempted_by[b]]
        listed = [j for b in order if isinstance(states[b], dict) and type(states[b].get("batch")) is list
                  for j in states[b]["batch"]]
        foreign = sorted({str(j) for j in listed if j not in set(sample)})
        if foreign:
            out.append(f"ids outside the frozen sample: {foreign}")
        twice = sorted({j for j in everyone if everyone.count(j) > 1})
        if twice:
            out.append(f"ids attempted more than once across batches: {twice}")
        missing = [j for j in sample if j not in set(everyone)]
        if missing:
            out.append(f"{len(missing)} sample ids never attempted (no complete accounting): {missing[:4]}")
        # fix round 4 (R4): the PARSED batch specs (not just their names) - items and inventory binding
        specs = c.get("batch_specs")
        if not isinstance(specs, dict) or sorted(specs) != order:
            out.append("batch specs and batch states differ (every batch needs its parsed spec)")
        else:
            for b in order:
                out += _spec_problems(b, specs[b], (states[b] or {}).get("batch"), cur.get("inventory_sha256"))
        cont = rep.get("continuations")
        if not isinstance(cont, list):
            return out + ["no continuations list"]
        cbids = [e.get("batch_id") for e in cont]
        if sorted(adjs) != sorted(cbids) or sorted(ress) != sorted(cbids) or len(set(cbids)) != len(cbids):
            out.append(f"adjudications {sorted(adjs)} / resolutions {sorted(ress)} / continuations {cbids}: an "
                       f"orphan or a missing link")
        # fix round 1 (finding 1): EVERY batch state and every resolution is bound to the accepted report's bytes
        views = rep.get("screening_batches") if isinstance(rep.get("screening_batches"), dict) else {}
        if sorted(views) != order:
            out.append(f"the report's screening_batches {sorted(views)} are not the batch states {order}")
        for b in order:
            h = (c.get("state_sha256") or {}).get(b)
            if not h or (views.get(b) or {}).get("state_sha256") != h:
                out.append(f"batch {b}: the state bytes are not the ones the report recorded (state_sha256)")
        for e in cont:
            h = (c.get("resolution_sha256") or {}).get(e.get("batch_id"))
            if not h or e.get("resolution_sha256") != h:
                out.append(f"continuation {e.get('batch_id')}: the resolution bytes are not the recorded "
                           f"resolution_sha256")
        # fix round 1 (finding 2): the report was produced by the code and inputs the current stage B binds
        for k, actual in (("driver_sha256", rep.get("driver_sha256")),
                          ("timeout_policy_sha256", (rep.get("timeout_policy") or {}).get("sha256")),
                          ("inventory_sha256", rep.get("inventory_sha256")),
                          ("manifest_sha256", (rep.get("manifest") or {}).get("sha256")),
                          ("stage_b_sha256", (rep.get("go_stage") or {}).get("sha256"))):
            if actual is None or actual != cur.get(k):
                out.append(f"the report's {k} {actual} is not the current stage B / plan value {cur.get(k)} "
                           f"(changed code or input returns for review)")
        ident = rep.get("identity") if isinstance(rep.get("identity"), dict) else None
        if ident is None or not _same(ident, cur.get("identity")):
            out.append("the report's config identity is not the current one")
        seen = {}
        for b in order:
            for j in set(states[b].get("results") or {}) | set(states[b].get("labels") or {}):
                if j in seen:
                    out.append(f"{j} attempted in batch {seen[j]} and {b}")
                seen[j] = b
        last_terminal = None
        for n, b in enumerate(order):
            s = states[b]
            if b in adjs:
                a, a_sha = adjs[b]
                entry = next((e for e in cont if e.get("batch_id") == b), {})
                if entry.get("adjudication_sha256") != a_sha:
                    out.append(f"continuation {b}: adjudication sha256 differs")
                if not isinstance(a, dict) or a.get("result") != "admitted":
                    out.append(f"batch {b}: the adjudication is not an admission")
                    continue
                if a.get("job_id") != timeout_of[b]:
                    out.append(f"batch {b}: the adjudication admits {a.get('job_id')}, not the batch's timeout")
                if not terminal_consistent(a):
                    out.append(f"batch {b}: terminal / pending_after inconsistent")
                want = pending_after(sample, {k: states[k] for k in order[:n + 1]})
                if a.get("pending_after") != want:
                    out.append(f"batch {b}: pending_after is not the sample minus every attempted id")
                if (ress.get(b) or {}).get("state_sha256") != (c.get("state_sha256") or {}).get(b):
                    out.append(f"batch {b}: the resolution is not bound to the state bytes")
                if not TIMEOUT_REASON.fullmatch(str(s.get("stop_reason"))):
                    out.append(f"batch {b}: adjudicated but not a timeout stop")
                if a.get("terminal") is True:
                    if n != len(order) - 1:
                        out.append(f"batch {b}: a terminal adjudication with a later batch")
                    last_terminal = a_sha
                elif n == len(order) - 1:
                    out.append(f"batch {b}: resolved with pending work and no next batch (a crash)")
                elif states[order[n + 1]].get("batch") != want:
                    out.append(f"batch {order[n + 1]} is not exactly the earlier pending_after")
            elif n != len(order) - 1 or s.get("stopped") or s.get("pending"):
                out.append(f"batch {b}: stopped or pending without an admitted adjudication")
        end = rep.get("screening_end") or {}
        if last_terminal is not None:
            if end != {"kind": "terminal_timeout", "adjudication_sha256": last_terminal}:
                out.append("screening_end does not name the terminal adjudication")
        elif end != {"kind": "complete"}:
            out.append(f"screening_end {end} is not complete")
        # fix round 4 (R4): survivor credit only from a recomputed clean full-pool completion outcome
        labels, quarantined, invalid = {}, [], []
        for b in order:
            labels.update(states[b].get("labels") or {})
            quarantined += list(states[b].get("quarantined") or [])
            res = states[b].get("results") or {}
            invalid += [j for j in states[b].get("batch") or [] if isinstance(res.get(j), dict)
                        and res[j].get("driver_disposition") == IMPORT_INVALID]
        surv = [j for j in sample if labels.get(j) == "survived"]
        comps = rep.get("completions")
        if not isinstance(comps, dict):
            out.append("the report has no completions record")
            comps = {}
        if c.get("shards"):
            if sorted(comps) != sorted(surv):
                out.append(f"completion of {sorted(set(comps) ^ set(surv))}: the report's completions are not "
                           f"exactly the screening survivors")
            for j in surv:
                out += _completion_problems(j, (c.get("completion_records") or {}).get(j), comps.get(j),
                                            required=c.get("completion_required"), pool_sha256=c.get("pool_sha256"))
        elif comps:
            out.append("a whole-module selector config has no completions; the report names some")
        # fix round 4 (R4): the report's accounting is the recomputation from the batch states and completions
        final = {j: (v or {}).get("label") if isinstance(v, dict) else None for j, v in comps.items()}
        acc = accounting(sample, labels, final, quarantined=quarantined, import_invalid=invalid,
                         shards=bool(c.get("shards")))
        if not _same(rep.get("accounting_v2"), acc):
            out.append("the report's accounting_v2 is not the recomputation from the batch states")
        if not _same(rep.get("screening_label"), acc["screening_label"]) or \
                not _same(rep.get("final_label"), acc["final_label"]):
            out.append("the report's screening_label / final_label are not the recomputation")
    except Exception as exc:                  # noqa: BLE001
        out.append(f"malformed chain: {type(exc).__name__}: {exc}")
    return out


# =========================================================================================== v2 §7 / D3 accounting
def accounting(sample, screening, final, *, quarantined, import_invalid, shards) -> dict:
    """K / S (final labels), T (raw timeouts), P (never run), Q (quarantined), N, import-invalid on its own; the
    censored conditional score K / (K + S) (null, "not_defined", when K + S == 0) and the whole-sample lower bound
    K / N. A survivor without a completed completion has final_label None ("uncompleted") and is not in S."""
    inv = set(import_invalid or [])
    fl = {}
    for j in sample:
        lab = (screening or {}).get(j)
        if j in inv:
            fl[j] = None
        elif lab == "killed":
            fl[j] = "killed"
        elif lab == "survived":
            got = (final or {}).get(j) if shards else "survived"
            fl[j] = got if got in ("killed", "survived") else None
        else:
            fl[j] = None
    k = sum(1 for v in fl.values() if v == "killed")
    s = sum(1 for v in fl.values() if v == "survived")
    n = len(sample)
    unc = [j for j in sample if (screening or {}).get(j) == "survived" and j not in inv and fl[j] is None]
    return {"K": k, "S": s, "T": sum(1 for j in sample if (screening or {}).get(j) == "timeout"),
            "P": sum(1 for j in sample if (screening or {}).get(j) is None),
            "Q": len(set(quarantined or [])), "N": n, "import_invalid": len(inv & set(sample)),
            "censored_score": (k / (k + s)) if k + s else None,
            "censored_score_status": "defined" if k + s else "not_defined",
            "censored_label": "censored: excludes T and P",
            "lower_bound": (k / n) if n else None, "lower_bound_label": "conservative whole-sample lower bound K/N",
            "final_label": fl, "screening_label": {j: (screening or {}).get(j) for j in sample},
            "uncompleted": unc,
            "note": "T is never a kill, a survivor, equivalent or complete; a config with T > 0 is screened with "
                    "censoring and has no cap (24 clean measurements, no fallback, no top-ups)"}


PURE_FUNCTIONS = ("strict_loads", "is_int", "is_finite", "pending_after", "terminal_consistent", "admit",
                  "event_ledger", "within_bounds", "bridge_problems", "bridge_record", "verify_bridge",
                  "waiver_problems", "waiver_record", "verify_waiver", "go_stage_problems", "acceptance_problems",
                  "chain_problems", "accounting", "event_key_problem", "stage_b_bounds", "import_invalid_problems")


# ================================================================================================ thin IO layer
def sha256_file(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_strict(path):
    """A strict JSON read (strict_loads over the file's bytes)."""
    return strict_loads(Path(path).read_bytes())


def write_once(path, obj) -> str:
    """Write-once ("x") JSON; the text is encoded before the file exists (never a 0-byte record). Returns sha256."""
    text = json.dumps(obj, indent=1, sort_keys=True, allow_nan=False)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "x", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


IO_FUNCTIONS = ("sha256_file", "read_strict", "write_once")
