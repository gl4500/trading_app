"""A3 Task 15c-P3: TIMEOUT_NONKILL policy/2 - the pure record validation of cr_timeout_policy.py (design v2 as amended
by v3, Codex reviews 7c574a86 / 9f68eb98).

SYNTHETIC DATA ONLY: every record here is built in memory, shaped like the retained cbbe2311 timeout job (guard.json,
classification.json, policy_result.json, cr_exec_run.json) and the s1_journal / s1_locks reports, but with made-up ids
and hashes. Nothing under C:/cr15c is read or written; no harness, no Cosmic Ray, no S1 module runs.

The expected values (admission, pending_after, budgets, accounting) are computed in the tests from the A1-A8 table and
the fixture labels, never by calling the code under test.
"""
import copy
import json
import math
import re

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st


def _mod():
    try:
        import cr_timeout_policy
    except ImportError:
        cr_timeout_policy = None
    assert cr_timeout_policy is not None, "the policy/2 module cr_timeout_policy exists"
    return cr_timeout_policy


def _fn(name):
    assert hasattr(_mod(), name), f"cr_timeout_policy.{name} exists"
    return getattr(_mod(), name)


def _need(rec, *keys):
    """RED is an assertion: the record exists with these keys (never a KeyError)."""
    assert isinstance(rec, dict) and all(k in rec for k in keys), (keys, rec)
    return rec


ACCT_KEYS = ("K", "S", "T", "P", "Q", "N", "import_invalid", "censored_score", "censored_score_status",
             "censored_label", "lower_bound", "final_label", "uncompleted")


def _acct(*a, **k):
    return _need(_fn("accounting")(*a, **k), *ACCT_KEYS)


# ------------------------------------------------------------------------------------------- synthetic fixtures
IDS = [f"{i:02d}" + "c" * 30 for i in range(24)]            # 24 synthetic 32-hex job ids, in sample order
JOB = IDS[19]                                              # the timed-out job (position 20 of 24, like cbbe2311)
ATTEMPT = "6" * 32
GUARD_SHA = "a" * 64
SQLITE_SHA = "b" * 64
CFG = "s1_x/a"
PLAN_SHA = "9" * 64
PROBE_SHA = "8" * 64


def _state(batch_id, batch, *, labels, timeout_job=None, pending=None):
    """A run_batch-shaped state: every id of ``batch`` before ``timeout_job`` done with ``labels``; ``timeout_job``
    attempted, quarantined and stopped on; the rest pending."""
    done, res, lab = [], {}, {}
    for j in batch:
        if j == timeout_job:
            break
        done.append(j)
        lab[j] = labels.get(j, "killed")
        res[j] = {"label": lab[j], "guard_status": lab[j], "exec_status": "ok", "cleanup_verified": True,
                  "raw_timeout": False, "policy": {"halt": False, "reason": None}}
    st_ = {"schema": "a3-t15a-coord/1", "batch_id": batch_id, "batch": list(batch), "done": done, "labels": lab,
           "results": res, "quarantined": [], "stopped": False, "stop_reason": None,
           "pending": [j for j in batch if j not in done]}
    if timeout_job is not None:
        lab[timeout_job] = "timeout"
        res[timeout_job] = {"label": "timeout", "guard_status": "timeout", "exec_status": "ok",
                            "cleanup_verified": True, "raw_timeout": False, "reason": "guard sidecar timeout",
                            "raw": {"cr_timeout": False, "guard_attempt": ATTEMPT, "test_outcome": "survived",
                                    "worker_outcome": "normal"}, "session_sha256": SQLITE_SHA,
                            "policy": {"halt": True, "reason": "label:timeout/timeout", "original_exec_status": "ok"}}
        st_["quarantined"] = [timeout_job]
        st_["stopped"], st_["stop_reason"] = True, f"timeout: {timeout_job}"
        st_["pending"] = [j for j in batch if j not in done and j != timeout_job]
    if pending is not None:
        st_["pending"] = pending
    return st_


def _job_records(job=JOB, attempt=ATTEMPT):
    guard = {"argv": ["--deadline", "240", "--target", "s1_x", "--control", "c.json", "-p", "conftest", "t.py"],
             "attempt": attempt, "attempt_dir": f"ATTEMPT_DIR/attempt-{attempt}", "status": "timeout",
             "job_id": job, "deadline_s": 240, "elapsed_s": 240.047,
             "cleanup": {"active_after": 0, "method": "win32-job-object", "pid_list_overflow": False,
                         "stray_after_exit": 0, "survivors": [], "terminated": True, "unheld_members": [],
                         "verified": True}}
    classification = {"schema": "a3-t15a-classification/1", "session": "S/session.sqlite",
                      "session_sha256": SQLITE_SHA,
                      "items": [{"job_id": job, "label": "timeout", "reason": "guard sidecar timeout",
                                 "sidecar_sha256": GUARD_SHA, "sidecar_status": "timeout",
                                 "raw": {"cr_timeout": False, "guard_attempt": attempt, "test_outcome": "survived",
                                         "worker_outcome": "normal"}}]}
    policy_result = {"halt": True, "job_id": job, "reason": "label:timeout/timeout", "returned_exec_status": "ok",
                     "raw": {"cleanup_verified": True, "exec_status": "ok", "guard_status": "timeout",
                             "label": "timeout", "raw_timeout": False, "reason": "guard sidecar timeout",
                             "raw": {"cr_timeout": False, "guard_attempt": attempt, "test_outcome": "survived",
                                     "worker_outcome": "normal"}, "session_sha256": SQLITE_SHA}}
    cr_exec_run = {"cleanup": {"active_after": 0, "pid_list_overflow": False, "stray_after_exit": 0, "survivors": [],
                               "terminated": False, "unheld_members": [], "verified": True},
                   "elapsed_s": 241.609, "rc": 0, "timed_out": False}
    return {"guard": guard, "classification": classification, "policy_result": policy_result,
            "cr_exec_run": cr_exec_run, "attempt_dirs": [f"attempt-{attempt}"], "attempt_dir_under_job": True,
            "sha256": {"guard.json": GUARD_SHA, "session.sqlite": SQLITE_SHA, "classification.json": "c" * 64,
                       "policy_result.json": "d" * 64, "cr_exec_run.json": "e" * 64}}


def evidence(*, labels=None):
    """The snapshot admit() sees for a cbbe2311-shaped timeout at sample position 20 (17K / 2S before it)."""
    labels = labels if labels is not None else {IDS[2]: "survived", IDS[12]: "survived"}
    state = _state("000", IDS, labels=labels, timeout_job=JOB)
    return {"config_id": CFG, "batch_id": "000", "sample": list(IDS), "states": {"000": state},
            "resolutions": [], "adjudications": [], "job_dirs": list(IDS[:20]), "quarantine": [JOB],
            "quarantine_under_session": True, "job": _job_records(), "binding_drift": [], "manifest_verified": True,
            "diagnosis_halts": [], "guard_deadline_s": 240, "state_sha256": "f" * 64,
            "ledger": {"uncertain": None, "events": [], "keyless": 0, "used": 0, "admitted_by_config": {}},
            # fix round 3: the plan pins re-checked at admission (Plan binding), and the facts of every earlier
            # import-invalid done item (ruling R4.1) with the plan's eligible ids and the bound plan / probe bytes
            "pin_problems": [], "eligible": [], "plan_sha256": PLAN_SHA, "probe_sha256": PROBE_SHA,
            "import_invalid": {}}


def failed(rec) -> set:
    return {k for k, v in (rec.get("checks") or {}).items() if not v.get("ok")}


CHECKS = {"A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8"}


def test_P3_a_cbbe2311_shaped_timeout_is_admitted_and_keeps_the_raw_label():
    rec = _fn("admit")(evidence())
    assert rec["result"] == "admitted" and set(rec["checks"]) == CHECKS and failed(rec) == set(), rec["checks"]
    assert rec["job_id"] == JOB and rec["attempt_id"] == ATTEMPT and rec["batch_id"] == "000"
    assert rec["event_key"] == [CFG, "000", JOB, ATTEMPT]
    assert rec["raw_label"] == "timeout" and rec["disposition"] == "timeout_nonkill"
    assert rec["pending_after"] == IDS[20:] and rec["terminal"] is False
    assert rec["evidence_sha256"]["guard.json"] == GUARD_SHA and rec["evidence_sha256"]["state"] == "f" * 64
    assert rec["raw"]["guard"]["elapsed_s"] == 240.047, "raw facts copied verbatim"


# --------------------------------------------------------------------------------------- A1-A8: one per field
def _set(ev, path, value):
    cur = ev
    keys = path.split(".")
    for k in keys[:-1]:
        cur = cur[int(k)] if isinstance(cur, list) else cur[k]
    last = keys[-1]
    if value is DELETE:
        del cur[last]
    elif isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


DELETE = object()
ST = "states.000"
G, C, PR, X = "job.guard", "job.classification", "job.policy_result", "job.cr_exec_run"

# (case, [(path, value)], the one failing check)
NEGATIVE = [
    ("reason_suffix_missing", [(f"{ST}.stop_reason", "timeout")], "A1+"),
    ("reason_suffix_wrong", [(f"{ST}.stop_reason", f"timeout: {IDS[0]}")], "A1+"),
    ("reason_extra_text", [(f"{ST}.stop_reason", f"timeout: {JOB} (x)")], "A1+"),
    ("reason_not_timeout", [(f"{ST}.stop_reason", f"cleanup_uncertain: {JOB}")], "A1+"),
    ("reason_upper_hex", [(f"{ST}.stop_reason", f"timeout: {JOB.upper()}")], "A1+"),
    ("not_stopped", [(f"{ST}.stopped", False)], "A1+"),     # also an interrupted batch (A7)
    ("two_non_done", [(f"{ST}.done", IDS[:18])], "A1"),
    ("non_quarantined", [(f"{ST}.quarantined", [])], "A1"),
    ("pending_with_job_dir", [("job_dirs", IDS[:21])], "A1"),
    ("pending_with_result", [(f"{ST}.results.{IDS[21]}", {"label": "killed"})], "A1"),
    ("done_not_kill_or_survive", [(f"{ST}.labels.{IDS[3]}", "error")], "A1"),
    ("quarantine_escape", [("quarantine_under_session", False)], "A1"),
    ("timeout_label_changed", [(f"{ST}.labels.{JOB}", "survived")], "A1"),
    ("pending_not_sample_minus_attempted", [(f"{ST}.pending", IDS[21:])], "A1"),
    ("pending_reordered", [(f"{ST}.pending", [IDS[21], IDS[20], IDS[22], IDS[23]])], "A1"),
    ("duplicate_batch_id", [(f"{ST}.batch", IDS[:23] + [IDS[0]])], "A1"),
    ("pr_guard_status", [(f"{PR}.raw.guard_status", "killed")], "A2"),
    ("pr_raw_timeout_true", [(f"{PR}.raw.raw_timeout", True)], "A2"),
    ("pr_raw_timeout_int", [(f"{PR}.raw.raw_timeout", 0)], "A2"),
    ("pr_exec_status", [(f"{PR}.raw.exec_status", "error:x")], "A2"),
    ("pr_cleanup_int", [(f"{PR}.raw.cleanup_verified", 1)], "A2"),
    ("pr_job", [(f"{PR}.job_id", IDS[0])], "A2"),
    ("g_attempt_mismatch", [(f"{G}.attempt", "7" * 32)], "A3"),
    ("g_attempt_dir_name", [("job.attempt_dirs", ["attempt-" + "7" * 32])], "A3"),
    ("g_two_attempt_dirs", [("job.attempt_dirs", [f"attempt-{ATTEMPT}", "attempt-" + "7" * 32])], "A3"),
    ("g_attempt_dir_escape", [("job.attempt_dir_under_job", False)], "A3"),
    ("g_deadline_other", [(f"{G}.argv.1", "300")], "A3"),
    ("g_deadline_inf", [(f"{G}.argv.1", "inf")], "A3"),
    ("g_deadline_nan", [(f"{G}.argv.1", "nan")], "A3"),
    ("g_deadline_missing", [(f"{G}.argv", ["--target", "s1_x"])], "A3"),
    ("g_deadline_s_bool", [(f"{G}.deadline_s", True)], "A3"),
    ("g_elapsed_below", [(f"{G}.elapsed_s", 239.999)], "A3"),
    ("g_elapsed_above", [(f"{G}.elapsed_s", 285.001)], "A3"),
    ("g_elapsed_nan", [(f"{G}.elapsed_s", float("nan"))], "A3"),
    ("g_elapsed_inf", [(f"{G}.elapsed_s", float("inf"))], "A3"),
    ("g_elapsed_negative", [(f"{G}.elapsed_s", -1.0)], "A3"),
    ("g_elapsed_bool", [(f"{G}.elapsed_s", True)], "A3"),
    ("g_elapsed_str", [(f"{G}.elapsed_s", "240.5")], "A3"),
    ("g_cleanup_unverified", [(f"{G}.cleanup.verified", False)], "A3"),
    ("g_not_terminated", [(f"{G}.cleanup.terminated", False)], "A3"),
    ("g_active_after", [(f"{G}.cleanup.active_after", 1)], "A3"),
    ("g_active_after_bool", [(f"{G}.cleanup.active_after", False)], "A3"),
    ("g_stray", [(f"{G}.cleanup.stray_after_exit", 2)], "A3"),
    ("g_survivors", [(f"{G}.cleanup.survivors", [123])], "A3"),
    ("g_unheld", [(f"{G}.cleanup.unheld_members", [5])], "A3"),
    ("g_overflow", [(f"{G}.cleanup.pid_list_overflow", True)], "A3"),
    ("g_overflow_int", [(f"{G}.cleanup.pid_list_overflow", 0)], "A3"),
    ("g_status", [(f"{G}.status", "killed")], "A3"),
    ("g_job", [(f"{G}.job_id", IDS[0])], "A3"),
    ("x_unverified", [(f"{X}.cleanup.verified", False)], "A4"),
    ("x_active_after", [(f"{X}.cleanup.active_after", 3)], "A4"),
    ("x_survivors", [(f"{X}.cleanup.survivors", [9])], "A4"),
    ("x_elapsed_nan", [(f"{X}.elapsed_s", float("nan"))], "A4"),
    ("x_elapsed_bool", [(f"{X}.elapsed_s", False)], "A4"),
    ("c_two_items", [(f"{C}.items", [_job_records()["classification"]["items"][0]] * 2)], "A5"),
    ("c_other_job", [(f"{C}.items.0.job_id", IDS[0])], "A5"),
    ("c_label", [(f"{C}.items.0.label", "survived")], "A5"),
    ("c_sidecar_status", [(f"{C}.items.0.sidecar_status", "error:collection")], "A5"),
    ("c_sidecar_sha", [(f"{C}.items.0.sidecar_sha256", "0" * 64)], "A5"),
    ("c_session_sha", [(f"{C}.session_sha256", "0" * 64)], "A5"),
    ("c_cr_timeout", [(f"{C}.items.0.raw.cr_timeout", True)], "A5"),
    ("c_cr_timeout_int", [(f"{C}.items.0.raw.cr_timeout", 0)], "A5"),
    ("binding_drift", [("binding_drift", ["copied_tree_sha256"])], "A6"),
    ("manifest_unverified", [("manifest_verified", False)], "A6"),
    ("policy_halt", [(f"{ST}.results.{IDS[4]}.exec_status", "policy_halt:label:error/error:collection")], "A7"),
    ("diagnosis_halt", [("diagnosis_halts", ["jobs/x/dg/diagnosis_halt.json"])], "A7"),
    ("exec_exception", [(f"{ST}.results.{IDS[5]}.exception", "OSError: x")], "A7"),
    ("other_quarantine", [("quarantine", [JOB, IDS[3]])], "A7"),
    ("stray_adjudication", [("adjudications", ["000"])], "A7"),
    ("stray_resolution", [("resolutions", ["000"])], "A7"),
    ("budget_uncertain", [("ledger.uncertain", "fork")], "A8"),
    ("budget_exhausted", [("ledger.used", 4)], "A8"),
    ("config_budget_exhausted", [("ledger.admitted_by_config", {CFG: 2})], "A8"),
]


@pytest.mark.parametrize("case,changes,check", NEGATIVE, ids=[c[0] for c in NEGATIVE])
def test_P3_each_admission_check_refuses_alone(case, changes, check):
    ev = evidence()
    for path, value in changes:
        _set(ev, path, value)
    before = copy.deepcopy(ev)
    rec = _fn("admit")(ev)
    if check.endswith("+"):          # the stop reason names the job: without it every job-relative check refuses too
        assert rec["result"] == "refused" and check[:-1] in failed(rec), (case, rec.get("checks"))
        assert not case.startswith("reason_") or rec["job_id"] != JOB, "the identity comes from the exact reason"
    else:
        assert rec["result"] == "refused" and failed(rec) == {check}, (case, rec.get("checks"))
    assert ev == before, "admit never changes its evidence"


PAIRED = [   # hand-mutant round: the state result and policy_result.json agree, and the value is still refused
    ("raw_timeout_int", "raw_timeout", 0), ("raw_timeout_none", "raw_timeout", None),
    ("cleanup_int", "cleanup_verified", 1), ("guard_status_killed", "guard_status", "killed"),
]


@pytest.mark.parametrize("case,field,value", PAIRED, ids=[p[0] for p in PAIRED])
def test_P3_A2_refuses_a_value_both_records_agree_on(case, field, value):
    ev = evidence()
    ev["job"]["policy_result"]["raw"][field] = value
    ev["states"]["000"]["results"][JOB][field] = value
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A2"}, rec["checks"]


def test_P3_A3_refuses_a_deadline_other_than_the_budget_even_when_argv_and_record_agree():
    ev = evidence()
    ev["job"]["guard"]["argv"][1] = "300"
    ev["job"]["guard"]["deadline_s"] = 300
    ev["job"]["guard"]["elapsed_s"] = 301.0
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A3"}, rec["checks"]
    ev = evidence()                              # argv alone differs; elapsed fits ITS window, not the budget's
    ev["job"]["guard"]["argv"][1] = "300"
    ev["job"]["guard"]["elapsed_s"] = 300.5
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A3"}, rec["checks"]


def test_P3_elapsed_on_both_window_edges_is_admitted():
    for v in (240, 240.0, 285, 285.0):
        ev = evidence()
        ev["job"]["guard"]["elapsed_s"] = v
        assert _fn("admit")(ev)["result"] == "admitted", v


def test_P3_a_missing_or_invalid_attempt_identity_refuses_without_an_event_key():
    """Codex 9f68eb98: missing identity refuses and halts; the refusal is recorded without inventing a key."""
    for mutate in (lambda ev: ev["job"]["classification"]["items"][0]["raw"].pop("guard_attempt"),
                   lambda ev: ev["job"]["classification"]["items"][0]["raw"].update(guard_attempt="xyz"),
                   lambda ev: ev["job"]["classification"]["items"][0]["raw"].update(guard_attempt=None),
                   lambda ev: ev["job"].update(classification=None)):
        ev = evidence()
        mutate(ev)
        rec = _fn("admit")(ev)
        assert rec["result"] == "refused" and rec["event_key"] is None and rec["attempt_id"] is None, rec
    ev = evidence()
    ev["states"]["000"]["stop_reason"] = "timeout: nothex"
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and rec["event_key"] is None and rec["job_id"] is None, rec


def test_P3_a_non_dict_record_refuses_and_never_raises():
    for key in ("guard", "policy_result", "cr_exec_run"):
        ev = evidence()
        ev["job"][key] = ["not", "a", "record"]
        assert _fn("admit")(ev)["result"] == "refused", key
    ev = evidence()
    ev["states"]["000"] = None
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and "A1" in failed(rec)


# ------------------------------------------------------------------------- pending_after: exact, D2 terminal
def test_P3_pending_after_is_the_sample_minus_every_attempted_id_exactly():
    """v3 D2 + 9f68eb98: EQUAL to the sample order minus attempted ids (not containment)."""
    rec = _need(_fn("admit")(evidence()), "pending_after", "terminal")
    expected = [j for j in IDS if j not in set(IDS[:20])]            # independent: attempted = first 20
    assert rec["pending_after"] == expected and rec["terminal"] is False


def test_P3_a_timeout_on_the_last_id_is_terminal_with_zero_pending():
    ev = evidence()
    last = IDS[23]
    ev["states"]["000"] = _state("000", IDS, labels={IDS[2]: "survived"}, timeout_job=last)
    ev["job"] = _job_records(job=last)
    ev["job_dirs"], ev["quarantine"] = list(IDS), [last]
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted" and rec["pending_after"] == [] and rec["terminal"] is True, rec["checks"]


def test_P3_a_continuation_batch_timeout_counts_every_earlier_batch_once():
    """Batch 001 ran the pending_after of batch 000; its timeout on the second-last id leaves one pending."""
    ev = evidence()
    b0 = ev["states"]["000"]
    b1 = _state("001", IDS[20:], labels={}, timeout_job=IDS[22])
    ev.update(batch_id="001", states={"000": b0, "001": b1}, resolutions=["000"], adjudications=["000"],
              job_dirs=list(IDS[:23]), quarantine=[JOB, IDS[22]], job=_job_records(job=IDS[22]),
              earlier_admitted=[JOB])
    ev["ledger"] = {"uncertain": None, "events": [[CFG, "000", JOB, ATTEMPT]], "used": 1,
                    "admitted_by_config": {CFG: 1}}
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted" and rec["pending_after"] == [IDS[23]] and rec["terminal"] is False, \
        rec["checks"]
    # an id attempted in two states is refused (every attempted id appears exactly once across states)
    ev2 = copy.deepcopy(ev)
    ev2["states"]["001"]["done"].insert(0, IDS[3])
    ev2["states"]["001"]["labels"][IDS[3]] = "killed"
    ev2["states"]["001"]["results"][IDS[3]] = {"label": "killed"}
    assert failed(_fn("admit")(ev2)) == {"A1"}
    # a continuation batch that is not exactly the earlier pending_after is refused
    ev3 = copy.deepcopy(ev)
    ev3["states"]["001"]["batch"] = [IDS[21], IDS[20], IDS[22], IDS[23]]
    assert failed(_fn("admit")(ev3)) == {"A1"}


def _three_batches():
    """000 timed out on JOB, 001 (IDS[20:]) timed out on IDS[21], 002 (IDS[22:]) times out on IDS[22]."""
    ev = evidence()
    b0 = ev["states"]["000"]
    b1 = _state("001", IDS[20:], labels={}, timeout_job=IDS[21])
    b2 = _state("002", IDS[22:], labels={}, timeout_job=IDS[22])
    ev.update(batch_id="002", states={"000": b0, "001": b1, "002": b2}, resolutions=["000", "001"],
              adjudications=["000", "001"], job_dirs=list(IDS[:23]), quarantine=[JOB, IDS[21], IDS[22]],
              job=_job_records(job=IDS[22]), earlier_admitted=[JOB, IDS[21]])
    ev["ledger"] = {"uncertain": None, "events": [], "used": 2, "admitted_by_config": {CFG: 1}}
    return ev


def test_P3_a_middle_earlier_state_with_a_duplicate_result_id_is_refused():
    """Fix round 1 (finding 5): kills the 'each id attempted once across states' mutant - a middle earlier state
    carries a result for an id batch 000 already attempted (pending_after already excludes it)."""
    ev = _three_batches()
    assert _fn("admit")(ev)["result"] == "admitted", _fn("admit")(ev)["checks"]
    ev["states"]["001"]["results"][IDS[3]] = {"label": "killed"}
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A1"}, rec["checks"]


def test_P3_terminal_and_pending_after_are_checked_together():
    ok = {"pending_after": [], "terminal": True}
    assert _fn("terminal_consistent")(ok) is True
    assert _fn("terminal_consistent")({"pending_after": [], "terminal": False}) is False
    assert _fn("terminal_consistent")({"pending_after": ["x"], "terminal": True}) is False
    assert _fn("terminal_consistent")({"pending_after": ["x"], "terminal": False}) is True
    assert _fn("terminal_consistent")({"pending_after": [], "terminal": 1}) is False
    assert _fn("terminal_consistent")({"terminal": True}) is False


# ------------------------------------------------------------------------------------------ strict JSON (D3)
def test_P3_strict_json_refuses_duplicates_nan_infinity_and_non_utf8():
    loads = _fn("strict_loads")
    err = _fn("StrictJSONError")
    assert loads(b'{"a": 1, "b": [1.5, null, true]}') == {"a": 1, "b": [1.5, None, True]}
    for bad in (b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": Infinity}', b'{"a": -Infinity}', b'\xff{"a": 1}',
                b'{"a": 1', b'', b'{"a": {"b": 1, "b": 1}}', b'\xef\xbb\xbf{"a": 1}'):
        with pytest.raises(err):
            loads(bad)


@settings(derandomize=True, database=None, max_examples=150)
@given(st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=5)
                    | st.floats(allow_nan=False, allow_infinity=False),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=4), c, max_size=3),
                    max_leaves=12))
@example(float("1e308"))
@example({"": None})
def test_P3_strict_json_round_trips_or_refuses(value):
    raw = json.dumps(value, allow_nan=False).encode("utf-8")
    assert _fn("strict_loads")(raw) == value


# --------------------------------------------------------------------- Hypothesis: oracle and identity (D3)
ELAPSED_LO, ELAPSED_HI = 240.0, 285.0


def _oracle_field_ok(name, v) -> bool:
    """An INDEPENDENT oracle of the A1-A8 table for the perturbed fields (written from the design text)."""
    def fin(x):
        return type(x) in (int, float) and math.isfinite(x)
    if name == "guard.elapsed_s":
        return fin(v) and ELAPSED_LO <= v <= ELAPSED_HI
    if name in ("pr.raw_timeout", "pr.overflow", "c.cr_timeout"):
        return v is False
    if name in ("pr.cleanup_verified", "g.verified", "g.terminated", "x.verified"):
        return v is True
    if name in ("g.active_after", "g.stray_after_exit", "x.active_after"):
        return type(v) is int and v == 0
    if name == "x.elapsed_s":
        return fin(v)
    if name == "g.deadline_arg":
        return v == "240"
    if name == "c.label":
        return v == "timeout"
    # fix round 1 (finding 9): A1 and A5-A7 fields, from the table text
    if name == "a1.reason":
        return v == f"timeout: {JOB}"                           # exactly 'timeout: <this 32-hex job id>'
    if name in ("a1.q_under", "a6.manifest"):
        return v is True
    if name in ("a6.drift", "a7.diag", "a7.stray_adj", "a7.stray_res"):
        return v == []
    if name == "a5.sidecar_status":
        return v == "timeout"
    if name == "a5.session_sha":
        return v == SQLITE_SHA
    if name == "a7.quarantine":
        return v == [JOB]
    raise AssertionError(name)


FIELDS = {
    "guard.elapsed_s": ("job.guard.elapsed_s", st.one_of(st.floats(min_value=200, max_value=330),
                                                         st.integers(200, 330), st.sampled_from(
                                                             [float("nan"), float("inf"), True, None, "250"]))),
    "pr.raw_timeout": (f"{PR}.raw.raw_timeout", st.sampled_from([False, True, 0, 1, None])),
    "pr.overflow": (f"{G}.cleanup.pid_list_overflow", st.sampled_from([False, True, 0, None])),
    "c.cr_timeout": (f"{C}.items.0.raw.cr_timeout", st.sampled_from([False, True, 0, "false"])),
    "pr.cleanup_verified": (f"{PR}.raw.cleanup_verified", st.sampled_from([True, False, 1, "true"])),
    "g.verified": (f"{G}.cleanup.verified", st.sampled_from([True, False, 1])),
    "g.terminated": (f"{G}.cleanup.terminated", st.sampled_from([True, False, 1])),
    "x.verified": (f"{X}.cleanup.verified", st.sampled_from([True, False, 1])),
    "g.active_after": (f"{G}.cleanup.active_after", st.sampled_from([0, 1, False, 0.0, None])),
    "g.stray_after_exit": (f"{G}.cleanup.stray_after_exit", st.sampled_from([0, 2, False, "0"])),
    "x.active_after": (f"{X}.cleanup.active_after", st.sampled_from([0, 1, False])),
    "x.elapsed_s": (f"{X}.elapsed_s", st.one_of(st.floats(0, 1000), st.sampled_from(
        [float("nan"), float("-inf"), True, None]))),
    "g.deadline_arg": (f"{G}.argv.1", st.sampled_from(["240", "300", "inf", "nan", "240.5", " 240"])),
    "c.label": (f"{C}.items.0.label", st.sampled_from(["timeout", "survived", "killed", "error"])),
    "a1.reason": (f"{ST}.stop_reason", st.sampled_from([f"timeout: {JOB}", "timeout", f"timeout: {JOB} ",
                                                        f"timeout: {JOB.upper()}", f"timeout:{JOB}",
                                                        f"cleanup_uncertain: {JOB}", f"timeout: {IDS[0]}"])),
    "a1.q_under": ("quarantine_under_session", st.sampled_from([True, False, 1, None])),
    "a6.manifest": ("manifest_verified", st.sampled_from([True, False, 1, "true"])),
    "a6.drift": ("binding_drift", st.sampled_from([[], ["env.X"], ["copied_tree_sha256"], None])),
    "a7.diag": ("diagnosis_halts", st.sampled_from([[], ["jobs/x/dg/diagnosis_halt.json"]])),
    "a7.stray_adj": ("adjudications", st.sampled_from([[], ["000"], ["stray:x.json"]])),
    "a7.stray_res": ("resolutions", st.sampled_from([[], ["000"]])),
    "a5.sidecar_status": (f"{C}.items.0.sidecar_status", st.sampled_from(["timeout", "error:collection", None])),
    "a5.session_sha": (f"{C}.session_sha256", st.sampled_from([SQLITE_SHA, "0" * 64, GUARD_SHA])),
    "a7.quarantine": ("quarantine", st.sampled_from([[JOB], [JOB, IDS[3]], [], [IDS[3]]])),
}


@st.composite
def perturbations(draw):
    names = draw(st.lists(st.sampled_from(sorted(FIELDS)), min_size=0, max_size=4, unique=True))
    return [(n, draw(FIELDS[n][1])) for n in names]


@settings(derandomize=True, database=None, max_examples=300, suppress_health_check=[HealthCheck.too_slow])
@given(perturbations())
@example([("guard.elapsed_s", 285.0)])
@example([("guard.elapsed_s", 285.0000001)])
@example([("g.active_after", False)])
@example([("g.active_after", 0.0)])
def test_P3_property_admission_equals_the_independent_oracle(changes):
    ev = evidence()
    for name, v in changes:
        _set(ev, FIELDS[name][0], v)
    want = all(_oracle_field_ok(n, v) for n, v in changes)
    rec = _fn("admit")(ev)
    assert (rec["result"] == "admitted") is want, (changes, rec.get("checks"))


@settings(derandomize=True, database=None, max_examples=150, suppress_health_check=[HealthCheck.too_slow])
@given(st.floats(min_value=ELAPSED_LO, max_value=ELAPSED_HI), st.integers(0, 23 - 4),
       st.sampled_from(["5" * 32, "9" * 32, "0123456789abcdef" * 2]))
@example(240.0, 19, ATTEMPT)
def test_P3_property_an_admitted_record_names_exactly_its_input_identity(elapsed, pos, attempt):
    """D3: when admitted, job id / attempt id / batch / evidence hashes are the input's (bytes may differ)."""
    job = IDS[pos]
    ev = evidence(labels={})
    ev["states"]["000"] = _state("000", IDS, labels={}, timeout_job=job)
    ev["job"] = _job_records(job=job, attempt=attempt)
    ev["states"]["000"]["results"][job]["raw"]["guard_attempt"] = attempt
    ev["job"]["guard"]["elapsed_s"] = elapsed
    ev["job_dirs"], ev["quarantine"] = list(IDS[:pos + 1]), [job]
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted", rec["checks"]
    assert (rec["job_id"], rec["attempt_id"], rec["batch_id"]) == (job, attempt, "000")
    assert rec["event_key"] == [CFG, "000", job, attempt]
    assert rec["evidence_sha256"]["guard.json"] == GUARD_SHA and rec["evidence_sha256"]["session.sqlite"] == SQLITE_SHA
    assert rec["pending_after"] == IDS[pos + 1:]


# ------------------------------------------------------------------------- D4: event ledger and the bounds
WAIVER_SRC = {"source": "waiver", "key": ["s1_locks", "000", "cb" * 16, "6b" * 16], "disposition": "retained_halt",
              "count": 1}


def _adj(cfg, bid, job, att, result="admitted"):
    return {"source": "adjudication", "key": [cfg, bid, job, att] if att else None, "disposition": result,
            "config_id": cfg, "batch_id": bid}


def test_P3_the_ledger_counts_one_event_per_key_across_sources():
    led = _fn("event_ledger")([WAIVER_SRC, dict(WAIVER_SRC), _adj("s1_a", "000", "1" * 32, "2" * 32)])
    assert led["uncertain"] is None and led["used"] == 2, led
    assert led["admitted_by_config"] == {"s1_a": 1}


def test_P3_inconsistent_duplicates_and_forks_make_the_count_uncertain():
    led = _fn("event_ledger")([WAIVER_SRC, dict(WAIVER_SRC, disposition="admitted")])
    assert led["uncertain"] is not None
    fork = [_adj("s1_a", "000", "1" * 32, "2" * 32), _adj("s1_a", "000", "3" * 32, "4" * 32)]
    assert _fn("event_ledger")(fork)["uncertain"] is not None, "two adjudications for one batch: a fork"


@pytest.mark.parametrize("count", [True, False, None, "1", 1.0, 2, 0])
def test_P3_a_bool_missing_or_wrong_count_field_is_uncertain(count):
    src = dict(WAIVER_SRC, count=count)
    assert _fn("event_ledger")([src])["uncertain"] is not None, count


def test_P3_keyless_refusals_and_interruptions_make_the_count_uncertain():
    """Fix round 3 (review R1, ruling c33b0e84/R2): amended - a keyless refusal or an attempt-less interruption no
    longer takes 'one known slot'; missing identity makes the count UNCERTAIN (HALT). The keyless count stays as a
    non-authoritative diagnostic."""
    srcs = [_adj("s1_a", "000", None, None, "refused"),
            {"source": "interrupted", "key": ["s1_b", "000", "5" * 32, None], "disposition": "interrupted"}]
    led = _fn("event_ledger")(srcs)
    assert led["uncertain"] is not None and led["keyless"] == 2, led
    assert _fn("within_bounds")(led, CFG) is False


@pytest.mark.parametrize("used,cfg_admitted,ok", [(3, 0, True), (3, 1, True), (4, 0, False), (3, 2, False),
                                                  (1, 1, True), (0, 0, True), (4, 2, False)])
def test_P3_bounds_are_checked_on_the_proposed_post_admission_count(used, cfg_admitted, ok):
    """D4: admit only if used + 1 <= 4 and cfg_admitted + 1 <= 2 (independent expectation in the table)."""
    led = {"uncertain": None, "used": used, "admitted_by_config": {CFG: cfg_admitted}}
    assert _fn("within_bounds")(led, CFG) is ok
    assert ok is (used + 1 <= 4 and cfg_admitted + 1 <= 2)


def test_P3_with_the_locks_event_three_more_admissions_then_the_fifth_is_refused():
    srcs = [WAIVER_SRC]
    for n, cfg in enumerate(("s1_c", "s1_d", "s1_e")):
        led = _fn("event_ledger")(srcs)
        assert _fn("within_bounds")(led, cfg) is True, n
        srcs.append(_adj(cfg, "000", f"{n + 1}" * 32, f"{n + 5}" * 32))
    led = _fn("event_ledger")(srcs)
    assert led["used"] == 4 and _fn("within_bounds")(led, "s1_f") is False, "a 5th event is refused"


@pytest.mark.parametrize("bad", [{"uncertain": None, "used": True, "admitted_by_config": {}},
                                 {"uncertain": None, "used": 1, "admitted_by_config": {CFG: True}},
                                 {"uncertain": None, "admitted_by_config": {}},
                                 {"uncertain": "x", "used": 0, "admitted_by_config": {}}])
def test_P3_bounds_refuse_bool_missing_or_uncertain_counts(bad):
    assert _fn("within_bounds")(bad, CFG) is False


# --------------------------------------------------------------------------------- D1: the legacy bridge
def _legacy_identity():
    return {"config_id": "s1_journal", "work_root": "W", "report_sha256": "1" * 64, "state_sha256": "2" * 64,
            "batch_spec_sha256": "3" * 64, "policy_version": "a3-t15cp2-policy/1", "plan_sha256": "4" * 64,
            "driver_sha256": "5" * 64, "source_manifest_sha256": "6" * 64, "old_go_sha256": "7" * 64,
            "old_acceptance_sha256": "8" * 64, "sample": list(IDS)}


def _legacy_facts():
    rep = {"stop": None, "review_ref": None, "policy_version": "a3-t15cp2-policy/1", "driver_sha256": "5" * 64,
           "config_id": "s1_journal", "work_root": "W", "calibration_batch": list(IDS),
           "plan": {"sha256": "4" * 64, "calibration_batch": list(IDS)},
           "manifest": {"sha256": "6" * 64},
           "screening": {"stopped": False, "pending": [], "state_sha256": "2" * 64}}
    return {"report": rep, "work_root": "W", "work_root_canonical": True,
            "sha256": {"report": "1" * 64, "state": "2" * 64, "batch_spec": "3" * 64, "plan": "4" * 64,
                       "old_go": "7" * 64, "old_acceptance": "8" * 64},
            "plan_sample": list(IDS), "plan_driver_sha256": "5" * 64, "manifest_verified": True,
            "manifest_sha256": "6" * 64, "reports": ["report_session-000.json"], "existing": []}


def test_P3_the_legacy_bridge_facts_pass_for_the_exact_identity():
    assert _fn("bridge_problems")(_legacy_facts(), _legacy_identity()) == []


BRIDGE_BAD = [
    ("report_sha", lambda f: f["sha256"].update(report="0" * 64)),
    ("state_sha", lambda f: f["sha256"].update(state="0" * 64)),
    ("report_state_sha", lambda f: f["report"]["screening"].update(state_sha256="0" * 64)),
    ("batch_spec", lambda f: f["sha256"].update(batch_spec="0" * 64)),
    ("plan", lambda f: f["sha256"].update(plan="0" * 64)),
    ("old_go", lambda f: f["sha256"].update(old_go="0" * 64)),
    ("old_acceptance", lambda f: f["sha256"].update(old_acceptance="0" * 64)),
    ("stop", lambda f: f["report"].update(stop={"kind": "timeout"})),
    ("stopped", lambda f: f["report"]["screening"].update(stopped=True)),
    ("pending", lambda f: f["report"]["screening"].update(pending=["x"])),
    ("review_ref", lambda f: f["report"].update(review_ref="r")),
    ("policy", lambda f: f["report"].update(policy_version="a3-t15cp2-policy/2")),
    ("driver", lambda f: f["report"].update(driver_sha256="0" * 64)),
    ("plan_driver", lambda f: f.update(plan_driver_sha256="0" * 64)),
    ("sample_order", lambda f: f["report"].update(calibration_batch=IDS[::-1])),
    ("plan_sample", lambda f: f.update(plan_sample=IDS[:23])),
    ("manifest", lambda f: f.update(manifest_verified=False)),
    ("manifest_sha", lambda f: f.update(manifest_sha256="0" * 64)),
    ("root", lambda f: f.update(work_root_canonical=False)),
    ("config", lambda f: f["report"].update(config_id="s1_locks")),
    ("second_report", lambda f: f.update(reports=["report_session-000.json", "report_session-001.json"])),
    ("waiver_exists", lambda f: f.update(existing=["halt_waiver.json"])),
    ("resolution_exists", lambda f: f.update(existing=["session-000/batch_000_resolution.json"])),
    ("derived_cap", lambda f: f.update(existing=["derived_cap.json"])),
    ("cap_measurements", lambda f: f.update(existing=["cap_measurements.json"])),
]


@pytest.mark.parametrize("case,mutate", BRIDGE_BAD, ids=[c[0] for c in BRIDGE_BAD])
def test_P3_the_legacy_bridge_refuses_any_difference(case, mutate):
    f = _legacy_facts()
    mutate(f)
    assert _fn("bridge_problems")(f, _legacy_identity()), case


def test_P3_the_legacy_bridge_refuses_any_config_but_s1_journal():
    ident = dict(_legacy_identity(), config_id="s1_locks")
    f = _legacy_facts()
    f["report"]["config_id"] = "s1_locks"
    assert _fn("bridge_problems")(f, ident), "only s1_journal has a legacy bridge"


def test_P3_the_hard_coded_legacy_bridge_is_exactly_design_v3_table():
    lb = _fn("LEGACY_BRIDGES")
    assert sorted(lb) == ["s1_journal"]
    b = lb["s1_journal"]
    assert b["config_id"] == "s1_journal" and b["work_root"] == "C:/cr15c/w2"
    assert b["report_sha256"] == "7aaa845bbede38f0c06d845f7fcd335137600f6a2c351dae3f882b481dc203ce"
    assert b["state_sha256"] == "803c7eb36d31bb745dec918f6ff07a6c71487b5ef51a366652d63a5416021f6d"
    assert b["batch_spec_sha256"] == "94a627ac2f18a1034b1e368ef6bf63654fe166e28b3a93f5abb18025ea9497b5"
    assert b["policy_version"] == "a3-t15cp2-policy/1"
    assert b["plan_sha256"] == "89457cfac0f80560b5dd670318f6eb3de9210eb03df5c57f844032efa8a39d8c"
    assert b["driver_sha256"] == "eefb7592b8b7bbc2e21bd3c14f202b1e8168abd9b79798ae193ffa669e060f25"
    assert b["source_manifest_sha256"] == "819ca0fe9a42107d65d45dee9a75a8647dd340ff9932c1dea16b2763bc18f4bc"
    assert b["old_go_sha256"] == "163e0233669b817749c912d370e2c52572f58e3e1c4931109f788569a9f056c6"
    assert b["old_acceptance_sha256"] == "7c9718a8d0d85a1de0675d365cfb218229a97efa1f9e663961fc34fa68a5fce4"
    assert len(b["sample"]) == 24 and b["grants"] == {"progression_only": True, "cap_eligible": False,
                                                      "new_result": False}


def test_P3_bridge_creation_refuses_an_existing_bridge_but_verification_accepts_it():
    """Codex 9f68eb98: creating refuses when one exists; later read-only checks ACCEPT the same valid bridge."""
    ident, f = _legacy_identity(), _legacy_facts()
    rec = _need(_fn("bridge_record")(f, ident, go_ref="GO-1"), "go_ref", "stage", "grants")
    assert rec["go_ref"] == "GO-1" and rec["stage"] == "A" and rec["grants"]["cap_eligible"] is False
    exists = dict(f, existing=["legacy_bridge.json"])
    assert _fn("bridge_problems")(exists, ident), "creation: an existing bridge is refused"
    assert _fn("verify_bridge")(rec, exists, ident, go_ref="GO-1") == [], "verification accepts the same bridge"
    assert _fn("verify_bridge")(rec, exists, ident, go_ref="GO-2"), "a foreign GO"
    assert _fn("verify_bridge")(dict(rec, report_sha256="0" * 64), exists, ident, go_ref="GO-1")
    changed = copy.deepcopy(exists)
    changed["sha256"]["report"] = "0" * 64
    assert _fn("verify_bridge")(rec, changed, ident, go_ref="GO-1"), "the bytes changed after the write"
    assert _fn("verify_bridge")(dict(rec, extra=1), exists, ident, go_ref="GO-1"), "exact key set"


# ---------------------------------------------------------------------------- v2 §2: the retained-halt waiver
def _halt_identity():
    return {"config_id": "s1_locks", "work_root": "W", "report_sha256": "1" * 64, "state_sha256": "2" * 64,
            "job_id": JOB, "attempt_id": ATTEMPT, "counts": {"K": 17, "S": 2, "T": 1, "P": 4, "Q": 1},
            "batch_id": "000"}


def _halt_facts():
    state = _state("000", IDS, labels={IDS[2]: "survived", IDS[12]: "survived"}, timeout_job=JOB)
    return {"work_root_canonical": True, "sha256": {"report": "1" * 64, "state": "2" * 64},
            "report": {"stop": {"kind": "timeout", "detail": f"calibration batch stopped: timeout: {JOB}"},
                       "config_id": "s1_locks"},
            "state": state, "attempt_id": ATTEMPT, "existing": [], "reports": ["report_session-000.json"]}


def test_P3_the_waiver_facts_pass_for_the_exact_retained_halt():
    assert _fn("waiver_problems")(_halt_facts(), _halt_identity()) == []


WAIVER_BAD = [
    ("report_sha", lambda f: f["sha256"].update(report="0" * 64)),
    ("state_sha", lambda f: f["sha256"].update(state="0" * 64)),
    ("reason", lambda f: f["state"].update(stop_reason=f"timeout: {IDS[0]}")),
    ("counts", lambda f: f["state"]["labels"].update({IDS[3]: "survived"})),
    ("attempt", lambda f: f.update(attempt_id="7" * 32)),
    ("waiver_exists", lambda f: f.update(existing=["halt_waiver.json"])),
    ("resolution_exists", lambda f: f.update(existing=["session-000/batch_000_resolution.json"])),
    ("batch_001", lambda f: f.update(existing=["batch_001.json"])),
    ("second_report", lambda f: f.update(reports=["report_session-000.json", "report_session-001.json"])),
    ("root", lambda f: f.update(work_root_canonical=False)),
]


@pytest.mark.parametrize("case,mutate", WAIVER_BAD, ids=[c[0] for c in WAIVER_BAD])
def test_P3_the_waiver_refuses_any_difference(case, mutate):
    f = _halt_facts()
    mutate(f)
    assert _fn("waiver_problems")(f, _halt_identity()), case


def test_P3_the_hard_coded_retained_halt_is_exactly_design_v2():
    rh = _fn("RETAINED_HALTS")
    assert sorted(rh) == ["s1_locks"]
    h = rh["s1_locks"]
    assert h["report_sha256"] == "b5cf4576482f04a0be4d87f734daa9bacd1d61bc49ed309047bb9bfb08c7c0dc"
    assert h["state_sha256"] == "4296a666042c4d0e71d96360a52a72126299b5a0c8499b2330bb60635c86fd09"
    assert h["job_id"] == "cbbe2311dcd24a479af1cb2b21244e53" and h["attempt_id"] == "6b38c4bb1e39425f8adaeefa0480a11b"
    assert h["counts"] == {"K": 17, "S": 2, "T": 1, "P": 4, "Q": 1} and h["work_root"] == "C:/cr15c/w2"


def test_P3_waiver_record_counts_one_timeout_and_verification_accepts_it():
    ident, f = _halt_identity(), _halt_facts()
    rec = _need(_fn("waiver_record")(f, ident, go_ref="GO-1", operator_ref="op-1"), "timeouts_counted", "disposition", "event_key", "stage")
    assert rec["timeouts_counted"] == 1 and rec["disposition"] == "retained_halt_waived_for_progression"
    assert rec["event_key"] == ["s1_locks", "000", JOB, ATTEMPT] and rec["stage"] == "A"
    exists = dict(f, existing=["halt_waiver.json"])
    assert _fn("verify_waiver")(rec, exists, ident, go_ref="GO-1") == []
    assert _fn("verify_waiver")(rec, exists, ident, go_ref="GO-2")
    assert _fn("verify_waiver")(rec, dict(exists, existing=["halt_waiver.json", "batch_001.json"]), ident,
                                go_ref="GO-1"), "a later batch_001 breaks the waiver"
    assert _fn("verify_waiver")(dict(rec, timeouts_counted=True), exists, ident, go_ref="GO-1")


# ------------------------------------------------------------------------------- two-stage GO (9f68eb98)
# Fix round 3 (review R3, ruling c33b0e84/R1): the stage record schema s1-t15c-go-stage/1 binds the canonical roots,
# the driver + policy-module hashes, the plan / inventory / source-manifest identities, the explicit operations,
# config ids and bounds, and the reviewer decision / operator authorization references (recorded, never authority).
# Stage B additionally binds stage A's record sha256 and the bridge / waiver / acceptance hashes.
ROOTS = {"work_root": "C:/cr15c/w2", "src_root": "C:/cr15c/src", "coord_root": "C:/coord"}
INV = {"s1_journal": "1" * 64, "s1_locks": "2" * 64, "s1_c": "3" * 64, "s1_d": "4" * 64}
B_BOUNDS = {"max_events": 4, "max_cfg_admitted": 2, "guard_deadline_s": 240, "elapsed_slack_s": 45,
            "continuation_reserve_s": 1050.0}
A_CONFIGS = {"bridge-legacy": ["s1_journal"], "waive-halt": ["s1_locks"]}
B_CONFIGS = ["s1_c", "s1_d"]


def _go(stage, **kw):
    rec = {"schema": "s1-t15c-go-stage/1", "go_ref": "GO-1", "stage": stage, "roots": dict(ROOTS),
           "driver_sha256": "d" * 64, "timeout_policy_sha256": "e" * 64, "plan_sha256": "f" * 64,
           "inventory_sha256": dict(INV), "source_manifest_sha256": "a" * 64,
           "reviewer_decision_ref": "codex-decision-1", "operator_authorization_ref": "operator-auth-1"}
    if stage == "A":
        rec.update(operations=["bridge-legacy", "waive-halt"], configs=copy.deepcopy(A_CONFIGS),
                   bounds={"sampled_jobs": 0, "completions": 0})
    else:
        rec.update(operations=["session"], configs=list(B_CONFIGS), bounds=dict(B_BOUNDS),
                   stage_a_sha256="5" * 64, bridge_sha256={"s1_journal": "6" * 64},
                   waiver_sha256={"s1_locks": "7" * 64},
                   acceptance_sha256={"s1_journal": "1" * 64, "s1_locks": "2" * 64})
    rec.update(kw)
    return rec


def _cur(stage, **kw):
    """What the driver recomputes at the gate (independent of the record under test)."""
    cur = {"roots": dict(ROOTS), "driver_sha256": "d" * 64, "timeout_policy_sha256": "e" * 64,
           "plan_sha256": "f" * 64, "inventory_sha256": dict(INV), "source_manifest_sha256": "a" * 64}
    if stage == "A":
        cur.update(configs=copy.deepcopy(A_CONFIGS), bounds={"sampled_jobs": 0, "completions": 0},
                   config="s1_journal")
    else:
        cur.update(configs=list(B_CONFIGS), bounds=dict(B_BOUNDS), config="s1_c", stage_a_sha256="5" * 64,
                   bridge_sha256={"s1_journal": "6" * 64}, waiver_sha256={"s1_locks": "7" * 64})
    cur.update(kw)
    return cur


def _stage(rec, stage, action, cur=None, go_ref="GO-1"):
    return _fn("go_stage_problems")(rec, go_ref=go_ref, stage=stage, action=action,
                                    current=cur if cur is not None else _cur(stage))


def test_P3_stage_A_allows_only_the_bridge_and_waiver_writes():
    assert _stage(_go("A"), "A", "bridge-legacy") == []
    assert _stage(_go("A"), "A", "waive-halt", _cur("A", config="s1_locks")) == []
    assert _stage(_go("A"), "A", "session"), "stage A never authorizes a session"
    assert _stage(_go("A", operations=["bridge-legacy", "waive-halt", "session"]), "A", "bridge-legacy"), \
        "stage A authorizes exactly the two writes"
    assert _stage(_go("B"), "A", "bridge-legacy", _cur("A")), "stage B is not stage A"


def test_P3_stage_B_binds_the_acceptance_hashes_and_the_same_campaign():
    assert _stage(_go("B"), "B", "session") == []
    assert _stage(_go("B"), "B", "session", go_ref="GO-2"), "one stable campaign go_ref"
    assert _stage(_go("B", acceptance_sha256={}), "B", "session")
    assert _stage(_go("B", acceptance_sha256={"s1_journal": "1" * 64, "s1_locks": "not-a-sha256"}), "B", "session"), \
        "each bound acceptance hash is a sha256"
    assert _stage(_go("B", acceptance_sha256={"s1_journal": "1" * 64, "s1_locks": True}), "B", "session")
    assert _stage(_go("B", acceptance_sha256={"s1_journal": "1" * 64}), "B", "session"), \
        "config 1 and config 2 acceptances are both bound"
    for k in ("driver_sha256", "timeout_policy_sha256", "plan_sha256", "source_manifest_sha256"):
        assert _stage(_go("B", **{k: "0" * 64}), "B", "session"), k
    assert _stage(dict(_go("B"), extra=1), "B", "session")
    assert _stage(_go("B", schema="x"), "B", "session")


def test_P3_no_record_refers_to_its_own_future_bytes():
    """9f68eb98: stage records carry no sha of themselves; stage A names nothing of stage B; acceptance records name
    the go_ref string only."""
    a = _go("A")
    assert not any(isinstance(v, str) and "stage_" in v for v in a.values())
    assert not any("stage_b" in k or "acceptance" in k for k in a), "stage A does not depend on stage B bytes"
    assert "go_sha256" not in _fn("ACCEPTANCE_KEYS") and "go_ref" in _fn("ACCEPTANCE_KEYS")


GO_A_BAD = [
    ("root_work", lambda r: r["roots"].update(work_root="C:/elsewhere")),
    ("root_src", lambda r: r["roots"].update(src_root="C:/elsewhere")),
    ("root_coord", lambda r: r["roots"].update(coord_root="C:/elsewhere")),
    ("root_missing", lambda r: r["roots"].pop("coord_root")),
    ("root_extra", lambda r: r["roots"].update(other="C:/x")),
    ("inventory_other", lambda r: r["inventory_sha256"].update(s1_c="0" * 64)),
    ("inventory_missing", lambda r: r["inventory_sha256"].pop("s1_d")),
    ("manifest_other", lambda r: r.update(source_manifest_sha256="0" * 64)),
    ("module_other", lambda r: r.update(timeout_policy_sha256="0" * 64)),
    ("sampled_jobs", lambda r: r.update(bounds={"sampled_jobs": 1, "completions": 0})),
    ("completions", lambda r: r.update(bounds={"sampled_jobs": 0, "completions": 1})),
    ("bounds_bool", lambda r: r.update(bounds={"sampled_jobs": False, "completions": 0})),
    ("config_outside", lambda r: r.update(configs={"bridge-legacy": ["s1_locks"], "waive-halt": ["s1_locks"]})),
    ("config_extra", lambda r: r.update(configs={"bridge-legacy": ["s1_journal", "s1_c"],
                                                 "waive-halt": ["s1_locks"]})),
    ("config_extra_op", lambda r: r["configs"].update(session=["s1_c"])),
    ("operations_order", lambda r: r.update(operations=["waive-halt", "bridge-legacy"])),
    ("reviewer_ref_empty", lambda r: r.update(reviewer_decision_ref="")),
    ("operator_ref_missing", lambda r: r.pop("operator_authorization_ref")),
    ("operator_ref_not_str", lambda r: r.update(operator_authorization_ref=["op"])),
    ("old_operator_ref_key", lambda r: r.update(operator_ref="op")),
]


@pytest.mark.parametrize("case,mutate", GO_A_BAD, ids=[c[0] for c in GO_A_BAD])
def test_R3_stage_A_refuses_any_scope_or_identity_difference_even_with_matching_code(case, mutate):
    """Review R3: roots / scope / inventory / manifest / bounds / refs are bound; driver + plan hashes still match."""
    rec = _go("A")
    mutate(rec)
    assert rec["driver_sha256"] == _cur("A")["driver_sha256"] and rec["plan_sha256"] == _cur("A")["plan_sha256"]
    assert _stage(rec, "A", "bridge-legacy"), case


def test_R3_stage_A_names_the_config_of_each_write():
    assert _stage(_go("A"), "A", "bridge-legacy", _cur("A", config="s1_locks")), "bridge-legacy is for s1_journal only"
    assert _stage(_go("A"), "A", "waive-halt", _cur("A", config="s1_journal")), "waive-halt is for s1_locks only"
    assert _stage(_go("A"), "A", "waive-halt", _cur("A", config="s1_locks")) == []


GO_B_BAD = [
    ("another_stage_A", lambda r: r.update(stage_a_sha256="0" * 64)),
    ("stage_A_not_sha", lambda r: r.update(stage_a_sha256="x")),
    ("root_work", lambda r: r["roots"].update(work_root="C:/elsewhere")),
    ("root_src", lambda r: r["roots"].update(src_root="C:/elsewhere")),
    ("root_coord", lambda r: r["roots"].update(coord_root="C:/elsewhere")),
    ("config_outside", lambda r: r.update(configs=["s1_c", "s1_d", "s1_e"])),
    ("config_order", lambda r: r.update(configs=["s1_d", "s1_c"])),
    ("config_bridged", lambda r: r.update(configs=["s1_journal", "s1_c", "s1_d"])),
    ("config_duplicate", lambda r: r.update(configs=["s1_c", "s1_c", "s1_d"])),
    ("config_missing", lambda r: r.update(configs=["s1_c"])),
    ("bridge_other", lambda r: r.update(bridge_sha256={"s1_journal": "0" * 64})),
    ("bridge_missing", lambda r: r.update(bridge_sha256={})),
    ("waiver_other", lambda r: r.update(waiver_sha256={"s1_locks": "0" * 64})),
    ("waiver_not_sha", lambda r: r.update(waiver_sha256={"s1_locks": None})),
    ("bounds_events", lambda r: r["bounds"].update(max_events=5)),
    ("bounds_cfg", lambda r: r["bounds"].update(max_cfg_admitted=3)),
    ("bounds_reserve", lambda r: r["bounds"].update(continuation_reserve_s=645.0)),
    ("bounds_missing", lambda r: r["bounds"].pop("guard_deadline_s")),
    ("inventory_other", lambda r: r["inventory_sha256"].update(s1_journal="0" * 64)),
    ("manifest_other", lambda r: r.update(source_manifest_sha256="0" * 64)),
    ("operations_extra", lambda r: r.update(operations=["session", "bridge-legacy"])),
    ("reviewer_ref_missing", lambda r: r.pop("reviewer_decision_ref")),
    ("operator_ref_empty", lambda r: r.update(operator_authorization_ref="")),
]


@pytest.mark.parametrize("case,mutate", GO_B_BAD, ids=[c[0] for c in GO_B_BAD])
def test_R3_stage_B_refuses_another_A_record_roots_or_scope_even_with_matching_code(case, mutate):
    """Review R3: stage B rejects another stage A record, mismatched roots, scope / configs outside the allowlist,
    bridge / waiver hashes, bounds, inventory or manifest - even when the code and plan hashes match."""
    rec = _go("B")
    mutate(rec)
    assert all(rec[k] == _cur("B")[k] for k in ("driver_sha256", "timeout_policy_sha256", "plan_sha256"))
    assert _stage(rec, "B", "session"), case


def test_R3_stage_B_runs_only_its_allowed_configs():
    assert _stage(_go("B"), "B", "session", _cur("B", config="s1_d")) == []
    for other in ("s1_journal", "s1_locks", "s1_e", None):
        assert _stage(_go("B"), "B", "session", _cur("B", config=other)), other


def test_R3_the_gate_refuses_when_its_own_recomputed_scope_is_missing():
    """The current values are the driver's recomputation; a record never supplies them."""
    for k in ("roots", "inventory_sha256", "stage_a_sha256", "configs", "bounds"):
        cur = _cur("B")
        cur.pop(k)
        assert _stage(_go("B"), "B", "session", cur), k


def test_R3_free_text_references_are_recorded_never_checked_as_authority():
    """Ruling c33b0e84/R1: a nonempty free-text ref is not evidence that scoped authorization was granted. The
    module only requires a nonempty string (recorded); it never treats its content as authority, so any content
    passes this structural check and the module's docstring says so (no invented check)."""
    for ref in ("x", "operator said maybe", "codex APPROVE (unverified)"):
        assert _stage(_go("A", operator_authorization_ref=ref, reviewer_decision_ref=ref), "A", "bridge-legacy") == []
    doc = _fn("go_stage_problems").__doc__ or ""
    assert "not authority" in doc or "never authority" in doc, doc


def test_R3_the_stage_bounds_restate_the_module_limits():
    b = _fn("stage_b_bounds")(1050.0)
    assert b == B_BOUNDS and _fn("STAGE_A_BOUNDS") == {"sampled_jobs": 0, "completions": 0}


# ------------------------------------------------------------------------------------- D4: acceptance records
def _acc(disposition="accepted_censored", **kw):
    rec = {"schema": "s1-t15c-acceptance/1", "reviewer": "codex", "config_id": "s1_c", "work_root": "W",
           "report_path": "W/s1_c/report_session-000.json", "report_sha256": "9" * 64,
           "disposition": disposition, "source_manifest_sha256": "m" * 64, "plan_sha256": "p" * 64,
           "driver_sha256": "d" * 64, "policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1",
           "decision_ref": "codex-msg-1"}
    rec.update(kw)
    return rec


def _report_facts(**kw):
    f = {"path": "W/s1_c/report_session-000.json", "sha256": "9" * 64, "under_work_root": True,
         "report": {"policy_version": "a3-t15cp2-policy/2", "plan": {"sha256": "p" * 64}, "driver_sha256": "d" * 64,
                    "manifest": {"sha256": "m" * 64}, "stop": None, "config_id": "s1_c", "go_ref": "GO-1",
                    "accounting_v2": {"T": 1}, "cap": None},
         "state_sha256_ok": True}
    f.update(kw)
    return f


def _ack(rec, facts=None, **kw):
    kw.setdefault("file_config_id", "s1_c")
    kw.setdefault("dir_go_id", "GO-1")
    kw.setdefault("current_go", "GO-1")
    kw.setdefault("work_root", "W")
    return _fn("acceptance_problems")(rec, facts or _report_facts(), **kw)


def test_P3_a_valid_censored_acceptance_passes():
    assert _ack(_acc()) == []


ACC_BAD = [
    ("schema", lambda r, f: r.update(schema="s1-t15c-acceptance/2")),
    ("reviewer", lambda r, f: r.update(reviewer="claude")),
    ("extra_key", lambda r, f: r.update(note="x")),
    ("missing_key", lambda r, f: r.pop("decision_ref")),
    ("report_sha", lambda r, f: f.update(sha256="0" * 64)),
    ("report_path", lambda r, f: r.update(report_path="W/s1_d/report_session-000.json")),
    ("outside_root", lambda r, f: f.update(under_work_root=False)),
    ("work_root", lambda r, f: r.update(work_root="OTHER")),
    ("file_config", lambda r, f: r.update(config_id="s1_d")),
    ("go_ref", lambda r, f: r.update(go_ref="GO-2")),
    ("actual_plan", lambda r, f: f["report"]["plan"].update(sha256="0" * 64)),
    ("actual_driver", lambda r, f: f["report"].update(driver_sha256="0" * 64)),
    ("actual_source", lambda r, f: f["report"]["manifest"].update(sha256="0" * 64)),
    ("actual_policy", lambda r, f: f["report"].update(policy_version="a3-t15cp2-policy/1")),
    ("actual_state", lambda r, f: f.update(state_sha256_ok=False)),
    ("actual_config", lambda r, f: f["report"].update(config_id="s1_d")),
    ("stopped", lambda r, f: f["report"].update(stop={"kind": "timeout"})),
    ("censored_without_T", lambda r, f: f["report"]["accounting_v2"].update(T=0)),
    ("censored_with_cap", lambda r, f: f["report"].update(cap={"derived_cap": 5})),
    ("unknown_disposition", lambda r, f: r.update(disposition="accepted")),
    ("bool_T", lambda r, f: f["report"]["accounting_v2"].update(T=True)),
]


@pytest.mark.parametrize("case,mutate", ACC_BAD, ids=[c[0] for c in ACC_BAD])
def test_P3_an_acceptance_record_is_refused_on_any_mismatch(case, mutate):
    r, f = _acc(), _report_facts()
    mutate(r, f)
    assert _ack(r, f), case


def test_P3_acceptance_binds_the_actual_report_not_the_echoed_metadata():
    """9f68eb98: a record that echoes matching metadata but whose report has another identity is refused."""
    r, f = _acc(), _report_facts()
    f["report"]["driver_sha256"] = "x" * 64          # the record still says d*64
    assert _ack(r, f)


def test_P3_clean_acceptance_needs_zero_timeouts_and_the_dir_go_must_be_the_current_go():
    f = _report_facts()
    f["report"]["accounting_v2"]["T"] = 0
    assert _ack(_acc("accepted_clean"), f) == []
    assert _ack(_acc("accepted_clean"), _report_facts()), "T >= 1 is not clean"
    assert _ack(_acc(), dir_go_id="GO-0"), "the directory's go id"
    assert _ack(_acc(), current_go="GO-0"), "the current GO"
    assert _ack(_acc(), file_config_id="s1_d"), "the file name's config id"


def test_P3_legacy_and_retained_halt_acceptances_bind_their_bridge_or_waiver():
    leg = _acc("accepted_legacy_clean", config_id="s1_journal", policy_version="a3-t15cp2-policy/1",
               bridge_path="W/s1_journal/legacy_bridge.json", bridge_sha256="b" * 64)
    f = _report_facts(path="W/s1_journal/report_session-000.json")
    f["report"].update(policy_version="a3-t15cp2-policy/1", config_id="s1_journal", go_ref=None)
    leg["report_path"] = f["path"]
    kw = {"file_config_id": "s1_journal", "linked": {"path": "W/s1_journal/legacy_bridge.json", "sha256": "b" * 64,
                                                     "ok": True}}
    assert _ack(leg, f, **kw) == []
    assert _ack(leg, f, **dict(kw, linked=dict(kw["linked"], ok=False))), "the bridge must pass D1"
    assert _ack(leg, f, **dict(kw, linked=dict(kw["linked"], sha256="0" * 64))), "bridge sha"
    assert _ack(dict(leg, config_id="s1_x"), f, **dict(kw, file_config_id="s1_x")), "legacy: s1_journal only"
    no_link = {k: v for k, v in leg.items() if not k.startswith("bridge_")}
    assert _ack(no_link, f, **kw), "a legacy acceptance names its bridge"
    halt = _acc("accepted_retained_halt", config_id="s1_locks", policy_version="a3-t15cp2-policy/1",
                waiver_path="W/s1_locks/halt_waiver.json", waiver_sha256="7" * 64,
                report_path="W/s1_locks/report_session-000.json")
    fh = _report_facts(path="W/s1_locks/report_session-000.json")
    fh["report"].update(policy_version="a3-t15cp2-policy/1", config_id="s1_locks", go_ref=None,
                        stop={"kind": "timeout"})
    kwh = {"file_config_id": "s1_locks", "linked": {"path": "W/s1_locks/halt_waiver.json", "sha256": "7" * 64,
                                                    "ok": True}}
    assert _ack(halt, fh, **kwh) == []
    assert _ack(dict(halt, config_id="s1_x"), fh, **dict(kwh, file_config_id="s1_x")), "retained: s1_locks only"


# ------------------------------------------------------------------------- lineage of a policy/2 chain (§4 i)
def _chain(terminal=False, shards=True):
    """A valid policy/2 chain: batch 000 timed out on JOB (admitted), batch 001 ran the rest (or terminal)."""
    b0 = _state("000", IDS, labels={IDS[2]: "survived"}, timeout_job=JOB)
    adj0 = {"result": "admitted", "batch_id": "000", "job_id": JOB, "pending_after": IDS[20:], "terminal": False}
    states, adjs = {"000": b0}, {"000": (adj0, "a0" * 32)}
    survivors = [IDS[2]]
    if terminal:
        b0 = _state("000", IDS, labels={IDS[2]: "survived"}, timeout_job=IDS[23])
        states = {"000": b0}
        adjs = {"000": ({"result": "admitted", "batch_id": "000", "job_id": IDS[23], "pending_after": [],
                         "terminal": True}, "a0" * 32)}
        end = {"kind": "terminal_timeout", "adjudication_sha256": "a0" * 32}
    else:
        states["001"] = _state("001", IDS[20:], labels={IDS[21]: "survived"})
        survivors.append(IDS[21])
        end = {"kind": "complete"}
    cont = [{"batch_id": b, "adjudication": f"adjudication/timeout_{b}.json", "adjudication_sha256": s,
             "resolution": f"batch_{b}_resolution.json", "resolution_sha256": f"r{b}"} for b, (_, s) in adjs.items()]
    return _chain_doc(states, adjs, cont, end, survivors, shards=shards)


# fix round 4 (Codex 75542098 R4): the chain facts carry the PARSED batch specs, the parsed completion records and
# the report's completions / accounting, so the lineage can check exact sampled-work coverage, not names and hashes
REQ = ["c1", "c2"]                                         # the module's completion shards, in order
POOL_SHA = "f" * 64


def _spec(b, items):
    """A cr_coord batch manifest (batch 000) or a driver continuation manifest (later batches)."""
    sp = {"schema": "a3-t15a-coord/1", "batch_index": int(b), "inventory_sha256": "i" * 64, "items": list(items)}
    if b != "000":
        sp.update(policy_version="a3-t15cp2-policy/2", timeout_policy="timeout-nonkill/1")
    return sp


def _comp_att(shard, label="survived", **over):
    return dict({"shard": shard, "attempt_batch": shard, "label": label, "guard_status": label, "exec_status": "ok",
                 "cleanup_verified": True, "stopped": False, "stop_reason": None, "state_sha256": "a" * 64}, **over)


def _comp_rec(j, attempts=None, label="survived", not_run=()):
    atts = [_comp_att(s) for s in REQ] if attempts is None else attempts
    return {"schema": "a3-t15a-coord/1", "job_id": j, "screening_label": "survived", "required": list(REQ),
            "pool": "P/pool.json", "pool_sha256": POOL_SHA, "attempts": atts, "refused": [], "not_run": list(not_run),
            "pending_shards": [], "preflights": {}, "label": label, "resolution": label, "basis": {}}


def _comp_facts(j, **rec_kw):
    return {"path_ok": True, "sha256_ok": True, "only_record": True, "sha256": "e" * 64,
            "record": _comp_rec(j, **rec_kw)}


def _chain_doc(states, adjs, cont, end, survivors, *, shards=True):
    ident = {"config_id": CFG, "module_rel": "research/s1/s1_x.py", "test_command_sha256": "t" * 64,
             "cr_toml_sha256": "c" * 64}
    comps = {j: {"label": "survived", "resolution": "survived", "record": f"R/{j}/completion_record.json",
                 "record_sha256": "e" * 64} for j in survivors} if shards else {}
    labels, quarantined = {}, []
    for b in sorted(states):
        labels.update(states[b]["labels"])
        quarantined += states[b]["quarantined"]
    acc = _fn("accounting")(list(IDS), labels, {j: v["label"] for j, v in comps.items()}, quarantined=quarantined,
                            import_invalid=[], shards=shards)
    acc = json.loads(json.dumps(acc))                     # the report is JSON on disk
    rep = {"stop": None, "policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1", "config_id": CFG,
           "plan": {"sha256": "p" * 64}, "calibration_batch": list(IDS), "continuations": cont,
           "screening_end": end, "survivors": survivors, "completions": comps,
           "screening_batches": {b: {"state_sha256": f"s{b}"} for b in states},
           "driver_sha256": "d" * 64, "timeout_policy": {"sha256": "e" * 64}, "inventory_sha256": "i" * 64,
           "manifest": {"sha256": "m" * 64}, "go_stage": {"sha256": "g" * 64}, "identity": dict(ident),
           "accounting_v2": acc, "screening_label": copy.deepcopy(acc["screening_label"]),
           "final_label": copy.deepcopy(acc["final_label"])}
    return {"report": rep, "reports": ["report_session-000.json"], "states": states, "adjudications": adjs,
            "resolutions": {b: {"state_sha256": f"s{b}"} for b in adjs},
            "resolution_sha256": {b: f"r{b}" for b in adjs}, "state_sha256": {b: f"s{b}" for b in states},
            "completion_records": {j: _comp_facts(j) for j in survivors} if shards else {},
            "batch_specs": {b: _spec(b, states[b]["batch"]) for b in states},
            "completion_required": list(REQ), "pool_sha256": POOL_SHA,
            "sample": list(IDS), "current": {"policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1",
                                             "plan_sha256": "p" * 64, "config_id": CFG, "driver_sha256": "d" * 64,
                                             "timeout_policy_sha256": "e" * 64, "inventory_sha256": "i" * 64,
                                             "manifest_sha256": "m" * 64, "stage_b_sha256": "g" * 64,
                                             "identity": dict(ident)},
            "shards": shards}


def _flat(batch=None, labels=None):
    """A valid one-batch chain: batch 000 ran the whole sample to completion (no continuation)."""
    b0 = _state("000", IDS if batch is None else batch, labels=labels or {IDS[2]: "survived"})
    surv = [j for j in IDS if b0["labels"].get(j) == "survived"]
    return _chain_doc({"000": b0}, {}, [], {"kind": "complete"}, surv)


@pytest.mark.parametrize("terminal", [False, True])
def test_P3_a_valid_chain_passes_lineage(terminal):
    assert _fn("chain_problems")(_chain(terminal)) == []


def _drop_batch(c, b):
    """A batch vanished WITH its spec and report view (only the crash-row check can see it)."""
    c["states"].pop(b)
    c["state_sha256"].pop(b, None)
    c["report"]["screening_batches"].pop(b, None)
    c["batch_specs"] = sorted(c["states"])


def _add_batch(c, b, st_):
    """A stray batch fully bound (spec, state sha, report view): only the terminal-later check can see it."""
    c["states"][b] = st_
    c["state_sha256"][b] = f"s{b}"
    c["report"]["screening_batches"][b] = {"state_sha256": f"s{b}"}
    c["batch_specs"] = sorted(c["states"])


CHAIN_BAD = [
    ("fork_two_reports", lambda c: c.update(reports=["report_session-000.json", "report_session-001.json"])),
    ("no_report", lambda c: c.update(report=None, reports=[])),
    ("stopped", lambda c: c["report"].update(stop={"kind": "timeout"})),
    ("foreign_go", lambda c: c["report"].update(go_ref="GO-2")),
    ("policy1", lambda c: c["report"].update(policy_version="a3-t15cp2-policy/1")),
    ("plan", lambda c: c["report"]["plan"].update(sha256="0" * 64)),
    ("sample", lambda c: c["report"].update(calibration_batch=IDS[::-1])),
    ("orphan_adjudication", lambda c: c["adjudications"].update({"001": ({"result": "admitted"}, "x")})),
    ("orphan_resolution", lambda c: c["resolutions"].update({"001": {"state_sha256": "s001"}})),
    ("missing_link", lambda c: c["adjudications"].pop("000")),
    ("adj_sha", lambda c: c["report"]["continuations"][0].update(adjudication_sha256="0" * 64)),
    ("resolution_state_sha", lambda c: c["resolutions"]["000"].update(state_sha256="other")),
    ("gap_in_batches", lambda c: c["states"].update({"003": c["states"].pop("001")})),
    ("refused_adjudication", lambda c: c["adjudications"]["000"][0].update(result="refused")),
    ("missing_completion", lambda c: c["completion_records"].pop(IDS[21])),
    ("crash_after_resolution_no_next_batch", lambda c: _drop_batch(c, "001")),
    ("pending_after_not_equal", lambda c: c["adjudications"]["000"][0].update(pending_after=IDS[21:])),
    ("next_batch_not_pending_after", lambda c: c["states"]["001"].update(batch=IDS[21:] + [IDS[20]])),
    ("terminal_flag_mismatch", lambda c: c["adjudications"]["000"][0].update(terminal=True)),
    ("id_twice", lambda c: c["states"]["001"]["labels"].update({IDS[3]: "killed"})),
    # fix round 1 (finding 1): every batch state and every resolution is bound to the accepted report
    ("later_state_tampered", lambda c: c["state_sha256"].update({"001": "tampered"})),
    ("first_state_tampered", lambda c: c["state_sha256"].update({"000": "tampered"})),
    ("resolution_bytes_changed", lambda c: c["resolution_sha256"].update({"000": "changed"})),
    ("report_batch_view_missing", lambda c: c["report"]["screening_batches"].pop("001")),
    # fix round 1 (finding 2): the earlier report was produced by the code and inputs the current GO binds
    ("report_driver_other", lambda c: c["report"].update(driver_sha256="0" * 64)),
    ("report_module_other", lambda c: c["report"].update(timeout_policy={"sha256": "0" * 64})),
    ("report_inventory_other", lambda c: c["report"].update(inventory_sha256="0" * 64)),
    ("report_manifest_other", lambda c: c["report"].update(manifest={"sha256": "0" * 64})),
    ("stage_B_reissued", lambda c: c["report"].update(go_stage={"sha256": "0" * 64})),
    ("report_identity_other", lambda c: c["report"]["identity"].update(cr_toml_sha256="0" * 64)),
    ("report_module_missing", lambda c: c["report"].pop("timeout_policy")),
]


@pytest.mark.parametrize("case,mutate", CHAIN_BAD, ids=[c[0] for c in CHAIN_BAD])
def test_P3_lineage_refuses_a_broken_chain(case, mutate):
    c = _chain()
    mutate(c)
    assert _fn("chain_problems")(c), case


TERMINAL_BAD = [
    ("terminal_with_stray_next_batch", lambda c: _add_batch(c, "001", _state("001", [], labels={}))),
    ("terminal_no_report", lambda c: c.update(report=None, reports=[])),
    ("terminal_pending_nonempty", lambda c: c["adjudications"]["000"][0].update(pending_after=["x"])),
    ("terminal_end_sha", lambda c: c["report"]["screening_end"].update(adjudication_sha256="0" * 64)),
    ("terminal_end_kind", lambda c: c["report"].update(screening_end={"kind": "complete"})),
    ("terminal_missing_completion", lambda c: c["completion_records"].pop(IDS[2])),
]


@pytest.mark.parametrize("case,mutate", TERMINAL_BAD, ids=[c[0] for c in TERMINAL_BAD])
def test_P3_lineage_tells_a_terminal_chain_from_a_crash(case, mutate):
    """v3 D2 crash table: every row HALTs except the valid terminal chain."""
    c = _chain(terminal=True)
    mutate(c)
    assert _fn("chain_problems")(c), case


def test_P3_a_whole_module_selector_chain_needs_no_completion_records():
    c = _chain(shards=False)
    assert c["completion_records"] == {} and c["report"]["completions"] == {}
    assert _fn("chain_problems")(c) == []


# ----------------------------------------------------------------------------------- accounting (v2 §7, D3)
def test_P3_accounting_is_computed_from_labels_with_both_scores():
    sample = list(IDS)
    screening = {j: "killed" for j in IDS[:20]}
    screening.update({IDS[2]: "survived", IDS[12]: "survived", JOB: "timeout"})
    final = {IDS[2]: "survived", IDS[12]: None}          # IDS[12] uncompleted
    acc = _acct(sample, screening, final, quarantined=[JOB], import_invalid=[], shards=True)
    k = sum(1 for j in IDS[:20] if screening[j] == "killed")          # independent: 17 kills
    assert (acc["K"], acc["S"], acc["T"], acc["P"], acc["Q"], acc["N"]) == (k, 1, 1, 4, 1, 24), acc
    assert acc["censored_score"] == pytest.approx(k / (k + 1)) and acc["lower_bound"] == pytest.approx(k / 24)
    assert acc["final_label"][IDS[12]] is None and acc["uncompleted"] == [IDS[12]]
    assert acc["censored_label"] == "censored: excludes T and P"


def test_P3_zero_kills_and_survivors_give_a_null_not_defined_score():
    acc = _acct(["a", "b"], {"a": "timeout"}, {}, quarantined=["a"], import_invalid=[], shards=False)
    assert acc["censored_score"] is None and acc["censored_score_status"] == "not_defined"
    assert acc["K"] == 0 and acc["S"] == 0 and acc["lower_bound"] == 0.0


def test_P3_import_invalid_ids_are_their_own_count_never_K_S_or_T():
    screening = {"a": "error", "b": "killed", "c": "survived"}
    acc = _acct(["a", "b", "c"], screening, {}, quarantined=[], import_invalid=["a"], shards=False)
    assert (acc["K"], acc["S"], acc["T"], acc["import_invalid"]) == (1, 1, 0, 1), acc
    assert acc["final_label"] == {"a": None, "b": "killed", "c": "survived"}


def test_P3_a_whole_module_selector_takes_the_screening_label_as_final():
    acc = _acct(["a", "b"], {"a": "survived", "b": "killed"}, {}, quarantined=[], import_invalid=[],
                            shards=False)
    assert acc["final_label"] == {"a": "survived", "b": "killed"} and acc["uncompleted"] == []


def test_P3_a_completion_kill_moves_a_survivor_to_K():
    acc = _acct(["a", "b"], {"a": "survived", "b": "killed"}, {"a": "killed"}, quarantined=[],
                            import_invalid=[], shards=True)
    assert (acc["K"], acc["S"]) == (2, 0)


# ------------------------------------------------------------------------------------ module structure (D0)
def test_P3_the_pure_validation_imports_no_filesystem_or_cli_module():
    """9f68eb98: pure record validation stays separate from filesystem / CLI effects."""
    import ast
    import inspect
    src = inspect.getsource(_mod())
    tree = ast.parse(src)
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"argparse", "subprocess", "shutil", "cr_coord", "cr_calibrate", "os"}, imported
    pure = _fn("PURE_FUNCTIONS")
    io_names = _fn("IO_FUNCTIONS")
    assert set(pure) >= {"strict_loads", "admit", "event_ledger", "within_bounds", "bridge_problems",
                         "verify_bridge", "waiver_problems", "verify_waiver", "acceptance_problems",
                         "chain_problems", "go_stage_problems", "accounting", "terminal_consistent"}
    for name in pure:
        body = inspect.getsource(getattr(_mod(), name))
        assert not re.search(r"\b(open|Path|read_bytes|read_text|write_text|mkdir|glob|unlink)\b\s*\(", body), name
    assert set(io_names) >= {"sha256_file", "write_once", "read_strict"} and not set(pure) & set(io_names)


# ===================================================================================== fix round 3 (Codex d790204)
# --- review R1 / ruling c33b0e84/R2: missing or invalid event identity is UNCERTAIN (HALT), never one known slot
GOOD_KEY = ["s1_a", "000", "1" * 32, "2" * 32]
BAD_KEYS = [
    ("none", None),
    ("attempt_none", ["s1_a", "000", "1" * 32, None]),
    ("job_none", ["s1_a", "000", None, "2" * 32]),
    ("batch_none", ["s1_a", None, "1" * 32, "2" * 32]),
    ("config_none", [None, "000", "1" * 32, "2" * 32]),
    ("config_empty", ["", "000", "1" * 32, "2" * 32]),
    ("config_bad_chars", ["s1 a", "000", "1" * 32, "2" * 32]),
    ("config_int", [1, "000", "1" * 32, "2" * 32]),
    ("batch_format", ["s1_a", "0", "1" * 32, "2" * 32]),
    ("batch_int", ["s1_a", 0, "1" * 32, "2" * 32]),
    ("job_short", ["s1_a", "000", "1" * 31, "2" * 32]),
    ("job_upper", ["s1_a", "000", "A" * 32, "2" * 32]),
    ("attempt_format", ["s1_a", "000", "1" * 32, "xyz"]),
    ("attempt_int", ["s1_a", "000", "1" * 32, 5]),
    ("attempt_bool", ["s1_a", "000", "1" * 32, True]),
    ("three_elements", ["s1_a", "000", "1" * 32]),
    ("five_elements", ["s1_a", "000", "1" * 32, "2" * 32, "x"]),
    ("tuple", ("s1_a", "000", "1" * 32, "2" * 32)),
    ("string", "s1_a/000/" + "1" * 32 + "/" + "2" * 32),
]
SOURCE_KINDS = [("waiver", "retained_halt"), ("adjudication", "refused"), ("unadjudicated", "unadjudicated_timeout"),
                ("interrupted", "interrupted")]


@pytest.mark.parametrize("kind,disp", SOURCE_KINDS, ids=[k for k, _ in SOURCE_KINDS])
@pytest.mark.parametrize("case,key", BAD_KEYS, ids=[c for c, _ in BAD_KEYS])
def test_R1_a_missing_or_malformed_event_identity_makes_the_ledger_uncertain(case, key, kind, disp):
    src = {"source": kind, "key": key, "disposition": disp, "count": 1, "config_id": "s1_a", "batch_id": "000"}
    led = _fn("event_ledger")([src])
    assert led["uncertain"] is not None, (case, kind, led)
    assert _fn("within_bounds")(led, CFG) is False, "uncertain is never within bounds, whatever the capacity"


@pytest.mark.parametrize("kind,disp", SOURCE_KINDS, ids=[k for k, _ in SOURCE_KINDS])
def test_R1_a_fully_keyed_source_of_each_kind_is_counted_once(kind, disp):
    src = {"source": kind, "key": list(GOOD_KEY), "disposition": disp, "count": 1, "config_id": "s1_a",
           "batch_id": "000"}
    led = _fn("event_ledger")([src] if kind == "adjudication" else [src, dict(src)])
    assert led["uncertain"] is None and led["used"] == 1 and led["keyless"] == 0, led
    assert _fn("within_bounds")(led, CFG) is True


def test_R1_a_keyless_count_is_kept_but_is_never_capacity():
    led = _fn("event_ledger")([_adj("s1_a", "000", None, None, "refused")])
    assert led["keyless"] == 1 and led["uncertain"] is not None, led
    assert _fn("within_bounds")(led, CFG) is False
    assert _fn("within_bounds")({"uncertain": None, "used": 0, "keyless": 1, "admitted_by_config": {}}, CFG) is False, \
        "a keyless diagnostic count refuses even when the record claims certainty"
    assert _fn("within_bounds")({"uncertain": None, "used": 0, "keyless": True, "admitted_by_config": {}}, CFG) is False


@pytest.mark.parametrize("sources", [None, {}, "x", 5, (GOOD_KEY,), {"source": "waiver"}])
def test_R1_unknown_or_non_list_sources_are_never_an_empty_authoritative_ledger(sources):
    led = _fn("event_ledger")(sources)
    assert led["uncertain"] is not None, (sources, led)
    assert _fn("within_bounds")(led, CFG) is False


@pytest.mark.parametrize("src", [{"source": "other", "key": GOOD_KEY, "disposition": "x"},
                                 {"key": GOOD_KEY, "disposition": "x"}, "not a record", None,
                                 {"source": "adjudication", "key": GOOD_KEY, "disposition": None}])
def test_R1_an_unknown_source_kind_or_disposition_is_uncertain(src):
    assert _fn("event_ledger")([src])["uncertain"] is not None, src


def test_R1_an_empty_list_is_the_one_authoritative_zero():
    led = _fn("event_ledger")([])
    assert led["uncertain"] is None and led["used"] == 0 and _fn("within_bounds")(led, CFG) is True


def test_R1_admission_refuses_with_abundant_capacity_and_one_keyless_event():
    """Ruling R2 regression at the admission helper: used 0 + 1 keyless of 4, config 0 of 2: refused on A8."""
    ev = evidence()
    ev["ledger"] = _fn("event_ledger")([_adj("s1_other", "000", None, None, "refused")])
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A8"}, rec["checks"]
    ev["ledger"] = _fn("event_ledger")([{"source": "interrupted", "key": ["s1_b", "000", "5" * 32, None],
                                        "disposition": "interrupted"}])
    assert failed(_fn("admit")(ev)) == {"A8"}


# --- Plan binding: the plan pins are re-checked at admission (driver facts, A6)
def test_PB_a_plan_pin_problem_at_admission_refuses_on_A6():
    ev = evidence()
    ev["pin_problems"] = ["it binds another timeout policy module"]
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == {"A6"}, rec["checks"]
    ev = evidence()
    del ev["pin_problems"]
    assert failed(_fn("admit")(ev)) == {"A6"}, "no pin evidence is no admission"


# --- ruling R4.2: the state result and policy_result.json are bound semantically to this job / attempt
def test_R4_2_the_state_result_must_be_the_policy_result_record_not_an_echo():
    ev = evidence()
    ev["states"]["000"]["results"][JOB]["session_sha256"] = "0" * 64        # a field the 5-field echo never compared
    assert failed(_fn("admit")(ev)) == {"A2"}
    ev = evidence()
    ev["job"]["policy_result"]["raw"]["raw"]["guard_attempt"] = "7" * 32    # another attempt's record
    assert failed(_fn("admit")(ev)) == {"A2"}
    ev = evidence()
    ev["job"]["policy_result"]["raw"]["raw"]["guard_attempt"] = "7" * 32
    ev["states"]["000"]["results"][JOB]["raw"]["guard_attempt"] = "7" * 32  # both agree, but not the guard's attempt
    assert "A2" in failed(_fn("admit")(ev))
    ev = evidence()
    ev["job"]["policy_result"]["halt"] = False
    assert failed(_fn("admit")(ev)) == {"A2"}
    ev = evidence()
    ev["job"]["policy_result"]["reason"] = "label:killed/killed"
    assert failed(_fn("admit")(ev)) == {"A2"}
    ev = evidence()
    ev["job"]["policy_result"]["returned_exec_status"] = "policy_halt:x"
    assert failed(_fn("admit")(ev)) == {"A2"}
    ev = evidence()
    ev["states"]["000"]["results"][JOB]["policy"]["reason"] = "label:killed/killed"
    assert failed(_fn("admit")(ev)) == {"A2"}


# --- ruling R4.1: a prior import-invalid done item validates its diagnosis lineage end to end
II = IDS[4]
CANON_ERROR = "label:error/error:collection"


def _ii():
    """(state result, driver facts) of a verified import-invalid done item II (made-up hashes)."""
    raw = {"label": "error", "reason": "raw survived with guard status error:collection (own=True)",
           "guard_status": "error:collection", "raw": {"cr_timeout": False, "guard_attempt": "3" * 32,
                                                       "test_outcome": "survived", "worker_outcome": "normal"},
           "raw_timeout": False, "exec_status": "ok", "cleanup_verified": True, "session_sha256": "4" * 64}
    res = dict(copy.deepcopy(raw), driver_disposition="import-invalid-candidate",
               diagnosis={"disposition": "D/disposition.json", "disposition_sha256": "5" * 64,
                          "policy_version": "a3-t15cp2-policy/2"},
               policy={"halt": False, "reason": None, "original_exec_status": "ok", "canonical_reason": CANON_ERROR,
                       "disposition": "import-invalid-candidate"})
    disp = {"driver_disposition": "import-invalid-candidate", "policy_version": "a3-t15cp2-policy/2", "job_id": II,
            "plan": {"path": "P", "sha256": PLAN_SHA}, "probe": {"path": "Q", "sha256": PROBE_SHA},
            "spec": {"path": "D/spec.json", "sha256": "6" * 64},
            "records": {"control": {"path": "D/control.json", "sha256": "7" * 64},
                        "mutated_preimport": {"path": "D/mutated.preimport.json", "sha256": "8" * 64},
                        "mutated": {"path": "D/mutated.json", "sha256": "9" * 64}},
            "canonical": {"label": "error", "guard_status": "error:collection", "raw_unchanged": True}, "nonkill": True}
    facts = {"disposition_path_ok": True, "disposition_sha256": "5" * 64, "disposition": disp,
             "spec": {"path_ok": True, "sha256": "6" * 64},
             "records": {"control": {"path_ok": True, "sha256": "7" * 64,
                                     "body": {"imported": True, "source": {"unchanged": True}}},
                         "mutated_preimport": {"path_ok": True, "sha256": "8" * 64,
                                               "body": {"validation": {"ok": True}}},
                         "mutated": {"path_ok": True, "sha256": "9" * 64, "body": {"mutation": {"applied": True}}}},
             "policy_result": {"job_id": II, "raw": copy.deepcopy(raw), "halt": False, "reason": None,
                               "returned_exec_status": "ok",
                               "diagnosis": {"qualifying": True, "disposition": "import-invalid-candidate",
                                             "record": "D/disposition.json", "sha256": "5" * 64}},
             "diagnosis_halt": False}
    return res, facts


def _iip(res, facts, **kw):
    kw.setdefault("eligible", [II])
    kw.setdefault("plan_sha256", PLAN_SHA)
    kw.setdefault("probe_sha256", PROBE_SHA)
    return _fn("import_invalid_problems")(II, res, facts, **kw)


def test_R4_1_a_verified_import_invalid_lineage_passes():
    res, facts = _ii()
    assert _iip(res, facts) == []
    res, facts = _ii()
    facts["disposition"]["policy_version"] = "a3-t15cp2-policy/1"           # a reviewed policy/1 qualification
    assert _iip(res, facts) == []


II_BAD = [
    ("status_string_alone", lambda r, f: f.clear()),
    ("facts_missing", lambda r, f: f.update(disposition=None)),
    ("not_eligible", "eligible"),
    ("label_changed", lambda r, f: r.update(label="killed")),
    ("guard_changed", lambda r, f: r.update(guard_status="error")),
    ("disposition_string_other", lambda r, f: r.update(driver_disposition="import-invalid")),
    ("canonical_reason_other", lambda r, f: r["policy"].update(canonical_reason="label:error/error")),
    ("policy_halted", lambda r, f: r["policy"].update(halt=True)),
    ("state_disposition_sha", lambda r, f: r["diagnosis"].update(disposition_sha256="0" * 64)),
    ("disposition_path_escape", lambda r, f: f.update(disposition_path_ok=False)),
    ("disposition_recomputed_other", lambda r, f: f.update(disposition_sha256="0" * 64)),
    ("disposition_foreign_job", lambda r, f: f["disposition"].update(job_id=IDS[0])),
    ("disposition_kind", lambda r, f: f["disposition"].update(driver_disposition="killed")),
    ("disposition_policy_other", lambda r, f: f["disposition"].update(policy_version="a3-t15cp2-policy/9")),
    ("disposition_not_nonkill", lambda r, f: f["disposition"].update(nonkill=False)),
    ("disposition_canonical_changed", lambda r, f: f["disposition"]["canonical"].update(raw_unchanged=False)),
    ("plan_other", lambda r, f: f["disposition"]["plan"].update(sha256="0" * 64)),
    ("probe_other", lambda r, f: f["disposition"]["probe"].update(sha256="0" * 64)),
    ("spec_other", lambda r, f: f["spec"].update(sha256="0" * 64)),
    ("spec_escape", lambda r, f: f["spec"].update(path_ok=False)),
    ("control_sha", lambda r, f: f["records"]["control"].update(sha256="0" * 64)),
    ("control_escape", lambda r, f: f["records"]["control"].update(path_ok=False)),
    ("control_missing", lambda r, f: f["records"].pop("control")),
    ("control_not_imported", lambda r, f: f["records"]["control"]["body"].update(imported=False)),
    ("control_source_changed", lambda r, f: f["records"]["control"]["body"]["source"].update(unchanged=False)),
    ("preimport_sha", lambda r, f: f["records"]["mutated_preimport"].update(sha256="0" * 64)),
    ("preimport_not_ok", lambda r, f: f["records"]["mutated_preimport"]["body"]["validation"].update(ok=False)),
    ("mutated_sha", lambda r, f: f["records"]["mutated"].update(sha256="0" * 64)),
    ("mutated_not_applied", lambda r, f: f["records"]["mutated"]["body"]["mutation"].update(applied=False)),
    ("pr_foreign_job", lambda r, f: f["policy_result"].update(job_id=IDS[0])),
    ("pr_halted", lambda r, f: f["policy_result"].update(halt=True)),
    ("pr_reason", lambda r, f: f["policy_result"].update(reason=CANON_ERROR)),
    ("pr_disposition_other", lambda r, f: f["policy_result"]["diagnosis"].update(disposition="none")),
    ("pr_disposition_sha", lambda r, f: f["policy_result"]["diagnosis"].update(sha256="0" * 64)),
    ("pr_raw_other", lambda r, f: f["policy_result"]["raw"].update(label="killed")),
    ("state_raw_other", lambda r, f: r["raw"].update(test_outcome="killed")),
    ("diagnosis_halt_present", lambda r, f: f.update(diagnosis_halt=True)),
]


@pytest.mark.parametrize("case,mutate", II_BAD, ids=[c[0] for c in II_BAD])
def test_R4_1_an_import_invalid_done_item_with_any_broken_link_is_refused(case, mutate):
    res, facts = _ii()
    if mutate == "eligible":
        assert _iip(res, facts, eligible=[IDS[0]]), case
        return
    mutate(res, facts)
    assert _iip(res, facts), case


def test_R4_1_admission_validates_each_earlier_import_invalid_done_item():
    """End to end at admit: an earlier done item labelled error is admitted only with its verified lineage."""
    res, facts = _ii()
    ev = evidence()
    ev["states"]["000"]["labels"][II] = "error"
    ev["states"]["000"]["results"][II] = res
    assert failed(_fn("admit")(ev)) == {"A1"}, "a disposition string alone is insufficient"
    ev["import_invalid"] = {II: facts}
    assert failed(_fn("admit")(ev)) == {"A1"}, "not an eligible id of the plan"
    ev["eligible"] = [II]
    assert _fn("admit")(ev)["result"] == "admitted"
    ev["plan_sha256"] = "0" * 64
    assert failed(_fn("admit")(ev)) == {"A1"}, "the diagnosis is bound to the session's plan"


# ===================================================================================== fix round 4 (Codex 75542098)
# --- review R4: the lineage establishes EXACT sampled-work coverage (hashes stay, as an additional check)
FOREIGN = "ff" * 16


def _cp(c):
    return _fn("chain_problems")(c)


def _empty_state():
    return {"schema": "a3-t15a-coord/1", "batch_id": "000", "batch": [], "done": [], "labels": {}, "results": {},
            "quarantined": [], "stopped": False, "stop_reason": None, "pending": []}


def test_R4_codex_static_counterexample_an_empty_complete_000_state_is_refused():
    """Codex 75542098 R4: a 24-id sample with valid hashes and one empty batch 000 marked complete - no survivors,
    so completion checking is vacuous. The old predicate had no rejection condition for these empty work records."""
    c = _chain_doc({"000": _empty_state()}, {}, [], {"kind": "complete"}, [])
    assert c["report"]["calibration_batch"] == IDS and c["state_sha256"] == {"000": "s000"}
    bad = _cp(c)
    assert any("batch 000" in p and "sample" in p for p in bad), bad
    assert any("never attempted" in p for p in bad), bad


def _relabel(c, fn):
    """Apply ``fn`` to the batch 000 state and keep the spec items equal to its batch, so only the coverage /
    partition checks can see it."""
    fn(c["states"]["000"])
    c["batch_specs"]["000"]["items"] = list(c["states"]["000"]["batch"])
    return c


def _reaccount(c):
    """Re-derive the report's accounting / label views from the (mutated) states and completions, so a test case
    isolates the coverage / partition / completion check and the accounting cross-check cannot see it."""
    try:
        labels, quarantined, invalid = {}, [], []
        for b in sorted(c["states"]):
            labels.update(c["states"][b].get("labels") or {})
            quarantined += list(c["states"][b].get("quarantined") or [])
            res = c["states"][b].get("results") or {}
            invalid += [j for j in c["states"][b].get("batch") or [] if isinstance(res.get(j), dict)
                        and res[j].get("driver_disposition") == "import-invalid-candidate"]
        final = {j: (v or {}).get("label") for j, v in (c["report"].get("completions") or {}).items()}
        acc = json.loads(json.dumps(_fn("accounting")(list(c["sample"]), labels, final, quarantined=quarantined,
                                                      import_invalid=invalid, shards=bool(c["shards"]))))
        c["report"].update(accounting_v2=acc, screening_label=copy.deepcopy(acc["screening_label"]),
                           final_label=copy.deepcopy(acc["final_label"]))
    except (TypeError, KeyError, AttributeError):
        pass                                              # a malformed state: the chain check itself refuses
    return c


def _drop(s, j):
    s["batch"].remove(j)
    s["done"].remove(j)
    s["labels"].pop(j)
    s["results"].pop(j)


def _swap_foreign(s, j):
    for k in ("batch", "done"):
        s[k] = [FOREIGN if x == j else x for x in s[k]]
    s["labels"][FOREIGN] = s["labels"].pop(j)
    s["results"][FOREIGN] = s["results"].pop(j)


def _dup(s, j):
    s["batch"].append(j)
    s["done"].append(j)


def _reverse(s):
    s["batch"].reverse()
    s["done"].reverse()


def _unattempted(s):
    s.update(done=[], labels={}, results={}, pending=[])


COVERAGE_BAD = [
    ("omitted_item", lambda s: _drop(s, IDS[0])),
    ("reordered_items", _reverse),
    ("foreign_item", lambda s: _swap_foreign(s, IDS[0])),
    ("duplicate_item", lambda s: _dup(s, IDS[0])),
    ("unattempted_complete", _unattempted),
]


@pytest.mark.parametrize("case,fn", COVERAGE_BAD, ids=[c[0] for c in COVERAGE_BAD])
def test_R4_batch_000_must_be_exactly_the_frozen_sample(case, fn):
    c = _reaccount(_relabel(_flat(), fn))
    assert _cp(c), case


def test_R4_a_valid_flat_chain_passes():
    assert _cp(_flat()) == []


def _put(path, value):
    def f(c):
        obj = c
        for k in path[:-1]:
            obj = obj[k]
        obj[path[-1]] = value
    return f


PARTITION_BAD = [
    ("done_not_batch_order", lambda c: c["states"]["001"]["done"].reverse()),
    ("pending_left_on_complete", _put(("states", "001", "pending"), [IDS[23]])),
    ("quarantine_on_complete", _put(("states", "001", "quarantined"), [IDS[23]])),
    ("quarantine_not_the_timeout", _put(("states", "000", "quarantined"), [])),
    ("timeout_pending_not_rest", lambda c: c["states"]["000"]["pending"].pop()),
    ("timeout_done_not_prefix", lambda c: c["states"]["000"]["done"].pop()),
    ("labels_extra", lambda c: c["states"]["001"]["labels"].update({FOREIGN: "killed"})),
    ("results_missing", lambda c: c["states"]["001"]["results"].pop(IDS[22])),
    ("label_result_mismatch", lambda c: c["states"]["001"]["results"][IDS[22]].update(label="survived")),
    ("label_not_str", _put(("states", "001", "labels", IDS[22]), None)),
    ("stopped_not_bool", _put(("states", "001", "stopped"), 0)),
    ("stop_reason_on_complete", _put(("states", "001", "stop_reason"), "x")),
    ("batch_not_list", _put(("states", "001", "batch"), "".join(IDS[20:]))),
    ("done_duplicate", lambda c: c["states"]["001"]["done"].append(IDS[20])),
    ("id_not_job_id", _put(("states", "001", "done"), [IDS[20], 7, IDS[22], IDS[23]])),
    ("done_label_crash", lambda c: (c["states"]["001"]["labels"].update({IDS[22]: "crash"}),
                                    c["states"]["001"]["results"][IDS[22]].update(label="crash"))),
    ("done_policy_halt", lambda c: c["states"]["001"]["results"][IDS[22]]["policy"].update(halt=True)),
    ("done_error_without_disposition", lambda c: (c["states"]["001"]["labels"].update({IDS[22]: "error"}),
                                                  c["states"]["001"]["results"][IDS[22]].update(label="error"))),
    ("timeout_label_other", lambda c: (c["states"]["000"]["labels"].update({JOB: "killed"}),
                                       c["states"]["000"]["results"][JOB].update(label="killed"))),
    ("state_schema", _put(("states", "001", "schema"), "x")),
    ("state_batch_id", _put(("states", "001", "batch_id"), "000")),
    ("adjudication_names_another_job", lambda c: c["adjudications"]["000"][0].update(job_id=IDS[0])),
]


@pytest.mark.parametrize("case,mutate", PARTITION_BAD, ids=[c[0] for c in PARTITION_BAD])
def test_R4_each_batch_partition_is_exact(case, mutate):
    c = _chain()
    mutate(c)
    _reaccount(c)
    assert _cp(c), case


SPEC_BAD = [
    ("spec_missing", lambda c: c["batch_specs"].pop("001")),
    ("spec_unparsed", _put(("batch_specs", "001"), None)),
    ("spec_names_only", lambda c: c.update(batch_specs=sorted(c["states"]))),
    ("spec_items_other", _put(("batch_specs", "001", "items"), IDS[21:])),
    ("spec_000_items_other", _put(("batch_specs", "000", "items"), IDS[1:])),
    ("spec_inventory_other", _put(("batch_specs", "001", "inventory_sha256"), "0" * 64)),
    ("spec_000_inventory_other", _put(("batch_specs", "000", "inventory_sha256"), "0" * 64)),
    ("spec_index_other", _put(("batch_specs", "001", "batch_index"), 2)),
    ("spec_index_bool", _put(("batch_specs", "001", "batch_index"), True)),
    ("spec_schema", _put(("batch_specs", "001", "schema"), "x")),
    ("spec_extra_key", _put(("batch_specs", "000", "policy_version"), "a3-t15cp2-policy/2")),
    ("continuation_spec_policy", _put(("batch_specs", "001", "policy_version"), "a3-t15cp2-policy/1")),
    ("continuation_spec_timeout_policy", lambda c: c["batch_specs"]["001"].pop("timeout_policy")),
]


@pytest.mark.parametrize("case,mutate", SPEC_BAD, ids=[c[0] for c in SPEC_BAD])
def test_R4_batch_specs_are_parsed_and_bound_not_just_named(case, mutate):
    c = _chain()
    mutate(c)
    assert _cp(c), case


def _foreign_in_001(c):
    s = c["states"]["001"]
    s["batch"][0] = s["done"][0] = FOREIGN
    s["labels"][FOREIGN] = s["labels"].pop(IDS[20])
    s["results"][FOREIGN] = s["results"].pop(IDS[20])
    c["batch_specs"]["001"]["items"] = list(s["batch"])


WHOLE_BAD = [
    ("continuation_foreign_item", _foreign_in_001),
    ("report_T_understated", lambda c: c["report"]["accounting_v2"].update(T=0)),
    ("report_K_other", lambda c: c["report"]["accounting_v2"].update(K=24)),
    ("report_screening_label_other", lambda c: c["report"]["screening_label"].update({JOB: "killed"})),
    ("report_final_label_other", lambda c: c["report"]["final_label"].update({JOB: "killed"})),
    ("report_accounting_missing", lambda c: c["report"].pop("accounting_v2")),
    ("sample_has_duplicates", lambda c: c.update(sample=IDS + [IDS[0]])),
]


@pytest.mark.parametrize("case,mutate", WHOLE_BAD, ids=[c[0] for c in WHOLE_BAD])
def test_R4_the_whole_chain_accounts_for_exactly_the_sample(case, mutate):
    c = _chain()
    mutate(c)
    assert _cp(c), case


def test_R4_a_valid_terminal_timeout_counts_as_censored_not_missing():
    c = _chain(terminal=True)
    assert _cp(c) == []
    assert c["report"]["accounting_v2"]["T"] == 1 and c["report"]["accounting_v2"]["P"] == 0


def _killed_by_c1(j):
    return _comp_facts(j, attempts=[_comp_att("c1", "killed")], label="killed", not_run=["c2"])


def _kill_view(c, j):
    """Survivor ``j`` killed by completion shard c1 (c2 not run), with every report view re-derived by hand."""
    c["completion_records"][j] = _killed_by_c1(j)
    c["report"]["completions"][j].update(label="killed", resolution="killed")
    c["report"]["final_label"][j] = "killed"
    acc = c["report"]["accounting_v2"]
    acc["final_label"][j] = "killed"
    acc.update(K=acc["K"] + 1, S=acc["S"] - 1)
    acc["censored_score"] = acc["K"] / (acc["K"] + acc["S"])
    acc["lower_bound"] = acc["K"] / acc["N"]


def test_R4_a_clean_completion_kill_passes():
    c = _chain()
    _kill_view(c, IDS[21])
    assert _cp(c) == []


def _rec(c, j=None):
    return c["completion_records"][j or IDS[21]]["record"]


COMPLETION_BAD = [
    ("facts_path", lambda c: c["completion_records"][IDS[21]].update(path_ok=False)),
    ("facts_sha", lambda c: c["completion_records"][IDS[21]].update(sha256_ok=False)),
    ("facts_another_record", lambda c: c["completion_records"][IDS[21]].update(only_record=False)),
    ("facts_truthy_only", _put(("completion_records", IDS[21]), True)),
    ("record_unparsed", _put(("completion_records", IDS[21], "record"), None)),
    ("record_other_job", lambda c: _rec(c).update(job_id=IDS[2])),
    ("record_not_a_survivor", lambda c: _rec(c).update(screening_label="killed")),
    ("record_shard_subset", lambda c: _rec(c).update(required=["c1"])),
    ("record_pool_other", lambda c: _rec(c).update(pool_sha256="0" * 64)),
    ("record_refused", lambda c: _rec(c).update(refused=[{"shard": "c2"}])),
    ("record_pending_shards", lambda c: _rec(c).update(pending_shards=["c2"])),
    ("record_one_shard_missing", lambda c: _rec(c)["attempts"].pop()),
    ("record_shard_twice", lambda c: _rec(c)["attempts"].append(_comp_att("c2"))),
    ("record_shards_reordered", lambda c: _rec(c)["attempts"].reverse()),
    ("record_attempt_unclean", lambda c: _rec(c)["attempts"][1].update(cleanup_verified=False)),
    ("record_attempt_stopped", lambda c: _rec(c)["attempts"][1].update(stopped=True)),
    ("record_attempt_guard_mismatch", lambda c: _rec(c)["attempts"][1].update(guard_status="timeout")),
    ("record_attempt_exec", lambda c: _rec(c)["attempts"][1].update(exec_status="policy_halt:x")),
    ("record_attempt_foreign_shard", lambda c: _rec(c)["attempts"][1].update(shard="c9")),
    ("record_label_deferred", lambda c: _rec(c).update(label="deferred", resolution="pending")),
    ("record_label_null", lambda c: _rec(c).update(label=None)),
    ("record_label_not_recomputed", lambda c: _rec(c).update(label="killed", resolution="killed")),
    ("record_and_report_label_not_recomputed", lambda c: (_rec(c).update(label="killed", resolution="killed"),
                                                          c["report"]["completions"][IDS[21]].update(label="killed"))),
    ("record_not_run_nonempty", lambda c: _rec(c).update(not_run=["c2"])),
    ("report_label_other", lambda c: c["report"]["completions"][IDS[21]].update(label="killed")),
    ("report_completion_for_non_survivor", lambda c: c["report"]["completions"].update(
        {IDS[0]: dict(c["report"]["completions"][IDS[21]])})),
    ("report_completion_missing", lambda c: c["report"]["completions"].pop(IDS[21])),
    ("required_unknown", lambda c: c.update(completion_required=None)),
    ("pool_unknown", lambda c: c.update(pool_sha256=None)),
]


@pytest.mark.parametrize("case,mutate", COMPLETION_BAD, ids=[c[0] for c in COMPLETION_BAD])
def test_R4_completion_records_must_show_a_clean_full_pool_outcome(case, mutate):
    c = _chain()
    mutate(c)
    _reaccount(c)
    assert _cp(c), case


KILL_BAD = [
    ("kill_unclean", lambda r: r["attempts"][0].update(cleanup_verified=False)),
    ("kill_not_last", lambda r: r["attempts"].append(_comp_att("c2"))),
    ("kill_not_run_missing", lambda r: r.update(not_run=[])),
    ("kill_label_survived", lambda r: r.update(label="survived", resolution="survived")),
]


@pytest.mark.parametrize("case,mutate", KILL_BAD, ids=[c[0] for c in KILL_BAD])
def test_R4_a_completion_kill_must_be_a_clean_kill_with_the_rest_not_run(case, mutate):
    c = _chain()
    _kill_view(c, IDS[21])
    mutate(_rec(c))
    _reaccount(c)
    assert _cp(c), case


def test_R4_a_whole_module_selector_chain_may_not_carry_completions():
    c = _chain(shards=False)
    c["report"]["completions"] = {IDS[2]: {"label": "survived"}}
    assert _cp(c)


def test_R4_the_restated_coordinator_constants_match_the_harness():
    import cr_coord
    import cr_reconcile
    assert _fn("COORD_SCHEMA") == cr_coord.SCHEMA
    assert set(_fn("CLEAN_PAIRS")) == set(cr_reconcile._CLEAN_PAIRS)


@pytest.mark.parametrize("xs,ok", [(list(IDS), True), ([], True), (IDS + [IDS[0]], False), ([IDS[0].upper()], False),
                                   ([IDS[0][:31]], False), ([7], False), (tuple(IDS), False), ("".join(IDS), False),
                                   (None, False)])
def test_R4_chain_ids_are_duplicate_free_lists_of_32_hex_job_ids(xs, ok):
    assert _fn("_ids_ok")(xs) is ok


# --- round 4b (coordinator, ruling c33b0e84/R4.1 at predecessor-chain acceptance): an import-invalid done item in an
# accepted chain must pass the SAME end-to-end lineage validation as at admission, never a disposition string alone
def _ii_chain():
    """A valid chain whose batch 000 carries the verified import-invalid done item II (made-up hashes)."""
    c = _chain()
    res, facts = _ii()
    s = c["states"]["000"]
    s["labels"][II], s["results"][II] = "error", res
    c["import_invalid"] = {II: facts}
    c["current"].update(plan_sha256=PLAN_SHA, eligible=[II], probe_sha256=PROBE_SHA)
    c["report"]["plan"]["sha256"] = PLAN_SHA
    return _reaccount(c)


def test_R4b_a_chain_with_a_verified_import_invalid_done_item_passes():
    c = _ii_chain()
    assert _cp(c) == []
    acc = c["report"]["accounting_v2"]
    assert acc["import_invalid"] == 1 and acc["final_label"][II] is None, "import_invalid, never K / S / T"


def _ii_facts(c):
    return c["import_invalid"][II]


CHAIN_II_BAD = [
    ("disposition_string_alone", lambda c: c.pop("import_invalid")),
    ("facts_without_disposition", lambda c: _ii_facts(c).update(disposition=None)),
    ("control_removed", lambda c: _ii_facts(c)["records"]["control"].update(path_ok=False, sha256=None, body=None)),
    ("control_tampered", lambda c: _ii_facts(c)["records"]["control"].update(sha256="0" * 64)),
    ("control_not_imported", lambda c: _ii_facts(c)["records"]["control"]["body"].update(imported=False)),
    ("mutated_removed", lambda c: _ii_facts(c)["records"]["mutated"].update(path_ok=False, sha256=None, body=None)),
    ("mutated_tampered", lambda c: _ii_facts(c)["records"]["mutated"].update(sha256="0" * 64)),
    ("binding_hash", lambda c: _ii_facts(c).update(disposition_sha256="0" * 64)),
    ("raw_label", lambda c: c["states"]["000"]["results"][II].update(guard_status="error:other")),
    ("not_eligible", lambda c: c["current"].update(eligible=[])),
    ("eligibility_unknown", lambda c: c["current"].pop("eligible")),
    ("diagnosis_halt_present", lambda c: _ii_facts(c).update(diagnosis_halt=True)),
    ("plan_binding_other", lambda c: _ii_facts(c)["disposition"]["plan"].update(sha256="0" * 64)),
    ("probe_binding_other", lambda c: c["current"].update(probe_sha256="0" * 64)),
    ("not_nonkill", lambda c: _ii_facts(c)["disposition"].update(nonkill=False)),
]


@pytest.mark.parametrize("case,mutate", CHAIN_II_BAD, ids=[c[0] for c in CHAIN_II_BAD])
def test_R4b_an_import_invalid_done_item_in_a_chain_needs_its_full_lineage(case, mutate):
    c = _ii_chain()
    mutate(c)
    _reaccount(c)
    bad = _cp(c)
    assert any("import-invalid" in p for p in bad), (case, bad)


# ======================================================================== round 9 (Codex ruling s1_p3_evidence1)
# Tests-only mutation hardening of the unchanged module (sha256 d5920252...). The Cosmic Ray survivors showed that
# many green fixtures could not tell a weakened check from the real one: Python-literal fixtures share interned
# strings with the module (so `is` passes where `==` is meant), one wrong value was tried on one side only (so `<` or
# `>` passes where `!=` is meant), booleans were tried as False only (so `== True` passes where `is True` is meant),
# and a broken record often tripped two checks at once (so weakening either one went unseen). Round 9 adds:
#  * JSON round-trip variants (``_rt``: the record as the driver reads it from disk) of the valid positives and of
#    the negative cases of every record family;
#  * one-field negative cases that only the named check can see, with a value that sorts BEFORE and one that sorts
#    AFTER the expected one, type-exact booleans / counts (1, 2, 0, -1, 1.0 against True / False / 0), prefixes,
#    supersets and reorderings of ordered lists;
#  * exact expectations for the derived fields of the admission record (budget, pending_after, terminal, evidence).
# Expected values are written from the design table and the fixture, never computed by the code under test.
def _rt(x):
    """The record as the driver reads it from disk: a JSON round trip (fresh, never-interned strings)."""
    return json.loads(json.dumps(x))


HI64 = "f" * 64                                            # sorts after every fixture hash
LO64 = "0" * 64                                            # sorts before every fixture hash


# ------------------------------------------------------------------------------- R9: admission (A1-A8, admit)
def _cont_evidence():
    """Batch 001 (the pending_after of batch 000) timed out on IDS[22] (one admission already counted)."""
    ev = evidence()
    b0 = ev["states"]["000"]
    b1 = _state("001", IDS[20:], labels={}, timeout_job=IDS[22])
    ev.update(batch_id="001", states={"000": b0, "001": b1}, resolutions=["000"], adjudications=["000"],
              job_dirs=list(IDS[:23]), quarantine=[JOB, IDS[22]], job=_job_records(job=IDS[22]),
              earlier_admitted=[JOB])
    ev["ledger"] = {"uncertain": None, "events": [[CFG, "000", JOB, ATTEMPT]], "keyless": 0, "used": 1,
                    "admitted_by_config": {CFG: 1}}
    return ev


def _terminal_evidence():
    ev = evidence()
    last = IDS[23]
    ev["states"]["000"] = _state("000", IDS, labels={IDS[2]: "survived"}, timeout_job=last)
    ev["job"] = _job_records(job=last)
    ev["job_dirs"], ev["quarantine"] = list(IDS), [last]
    return ev


def _ii_evidence():
    res, facts = _ii()
    ev = evidence()
    ev["states"]["000"]["labels"][II] = "error"
    ev["states"]["000"]["results"][II] = res
    ev["import_invalid"] = {II: facts}
    ev["eligible"] = [II]
    return ev


def _prefix_continuation():
    """000 timed out on JOB; 001 ran only a PREFIX of 000's pending_after (IDS[20:23]) and timed out on IDS[21];
    002 ran the rest. Every other check holds: only 'each continuation batch is exactly the earlier pending_after'
    can see it."""
    ev = evidence()
    b0 = ev["states"]["000"]
    b1 = _state("001", IDS[20:23], labels={}, timeout_job=IDS[21])
    b2 = _state("002", IDS[22:], labels={}, timeout_job=IDS[22])
    ev.update(batch_id="002", states={"000": b0, "001": b1, "002": b2}, resolutions=["000", "001"],
              adjudications=["000", "001"], job_dirs=list(IDS[:23]), quarantine=[JOB, IDS[21], IDS[22]],
              job=_job_records(job=IDS[22]), earlier_admitted=[JOB, IDS[21]])
    ev["ledger"] = {"uncertain": None, "events": [], "keyless": 0, "used": 2, "admitted_by_config": {CFG: 1}}
    return ev


def _gap_evidence():
    """The continuation batch is named 002 (no 001): batch states are not contiguous."""
    ev = _cont_evidence()
    b1 = ev["states"].pop("001")
    b1["batch_id"] = "002"
    ev["states"]["002"] = b1
    ev["batch_id"] = "002"
    return ev


def _stale_bid_evidence():
    """The candidate names batch 000 although a later batch 001 exists (000's pending re-derived so that only the
    'last batch is the candidate's' check can see it)."""
    ev = _cont_evidence()
    ev.update(batch_id="000", job=_job_records(), job_dirs=list(IDS[:20]), quarantine=[JOB, JOB])
    ev["states"]["000"]["pending"] = [IDS[23]]
    return ev


ADMIT_BUILDS = {"single": evidence, "continuation": _cont_evidence, "three": _three_batches,
                "terminal": _terminal_evidence, "import_invalid": _ii_evidence}


@pytest.mark.parametrize("build", sorted(ADMIT_BUILDS))
def test_R9_a_json_round_tripped_snapshot_is_admitted_exactly_like_the_literal_one(build):
    ev = ADMIT_BUILDS[build]()
    lit = _fn("admit")(copy.deepcopy(ev))
    rec = _fn("admit")(_rt(ev))
    assert lit["result"] == "admitted" and rec["result"] == "admitted" and failed(rec) == set(), rec["checks"]
    assert json.dumps(rec, sort_keys=True) == json.dumps(lit, sort_keys=True)
    assert rec["raw_label"] == "timeout" and rec["disposition"] == "timeout_nonkill"
    assert rec["event_key"] == [CFG, ev["batch_id"], rec["job_id"], ATTEMPT]


def _st(ev):
    return ev["states"][ev["batch_id"]]


def _put_ev(path, value):
    def f(ev):
        _set(ev, path, value)
    return f


def _paired(field, value):
    """The state result and policy_result.json agree on the (wrong) value."""
    def f(ev):
        ev["job"]["policy_result"]["raw"][field] = value
        ev["states"]["000"]["results"][JOB][field] = value
    return f


def _exec_views(value):
    """Every exec_status view agrees on the (wrong) value: raw, state result, policy view, returned."""
    def f(ev):
        ev["job"]["policy_result"]["raw"]["exec_status"] = value
        ev["job"]["policy_result"]["returned_exec_status"] = value
        r = ev["states"]["000"]["results"][JOB]
        r["exec_status"] = value
        r["policy"]["original_exec_status"] = value
    return f


def _guard_attempt_both(value):
    def f(ev):
        ev["job"]["policy_result"]["raw"]["raw"]["guard_attempt"] = value
        ev["states"]["000"]["results"][JOB]["raw"]["guard_attempt"] = value
    return f


def _extra_record(where):
    """An id outside the batch with a result only / a label only / both: an attempt that is not done."""
    def f(ev):
        s = ev["states"]["000"]
        if where in ("results", "both"):
            s["results"][FOREIGN] = {"label": "killed"}
        if where in ("labels", "both"):
            s["labels"][FOREIGN] = "killed"
    return f


def _labelled_not_done(j):
    """A batch id (no job directory) with a label, neither done nor pending: attempted and not done."""
    def f(ev):
        s = ev["states"]["000"]
        s["labels"][j] = "killed"
        s["pending"] = [x for x in s["pending"] if x != j]
    return f


def _done_outside_batch(ev):
    s = ev["states"]["000"]
    s["done"].append(FOREIGN)
    s["labels"][FOREIGN] = "killed"


def _dir_outside_sample(ev):
    """A batch id outside the sample with a job directory and no record: attempted (directory) and not done."""
    ev["states"]["000"]["batch"].append(FOREIGN)
    ev["job_dirs"].append(FOREIGN)


def _pending_dir_outside_batch(ev):
    """A pending id (of the sample, not of the batch) that has a job directory."""
    ev["sample"].append(FOREIGN)
    ev["states"]["000"]["pending"].append(FOREIGN)
    ev["job_dirs"].append(FOREIGN)


def _ii_label(label):
    def f(ev):
        ev["states"]["000"]["labels"][II] = label
    return f


def _earlier_admitted(names):
    def f(ev):
        ev["earlier_admitted"] = list(names)
        ev["quarantine"] = sorted(list(names) + [IDS[22]])
    return f


def _results_as_list(ev):
    s = ev["states"]["000"]
    s["results"] = list(s["results"])


# (case, builder, mutation, the exact set of failing checks)
ADMIT_R9_BAD = [
    # A1: attempted ids (results OR labels OR a job directory), done / pending / quarantine, order and identity
    ("A1_result_only_outside_batch", "single", _extra_record("results"), {"A1"}),
    ("A1_label_only_outside_batch", "single", _extra_record("labels"), {"A1"}),
    ("A1_both_records_outside_batch", "single", _extra_record("both"), {"A1"}),
    ("A1_labelled_batch_id_not_done", "single", _labelled_not_done(IDS[21]), {"A1"}),
    ("A1_labelled_id_after_the_job", "single", _labelled_not_done(IDS[20]), {"A1"}),
    ("A1_done_outside_batch", "single", _done_outside_batch, {"A1"}),
    ("A1_job_dir_outside_sample", "single", _dir_outside_sample, {"A1"}),
    ("A1_pending_with_dir_outside_batch", "single", _pending_dir_outside_batch, {"A1"}),
    ("A1_stopped_int_1", "single", _put_ev(f"{ST}.stopped", 1), {"A1"}),
    ("A1_stopped_int_2", "single", _put_ev(f"{ST}.stopped", 2), {"A1"}),
    ("A1_stopped_float_1", "single", _put_ev(f"{ST}.stopped", 1.0), {"A1"}),
    ("A1_timeout_label_sorts_after", "single", _put_ev(f"{ST}.labels.{JOB}", "zzz"), {"A1"}),
    ("A1_timeout_label_sorts_before", "single", _put_ev(f"{ST}.labels.{JOB}", "a"), {"A1"}),
    ("A1_quarantined_superset", "single", _put_ev(f"{ST}.quarantined", [JOB, FOREIGN]), {"A1"}),
    ("A1_quarantined_other_lower", "single", _put_ev(f"{ST}.quarantined", [IDS[0]]), {"A1"}),
    ("A1_quarantine_under_session_1", "single", _put_ev("quarantine_under_session", 1), {"A1"}),
    ("A1_quarantine_under_session_2", "single", _put_ev("quarantine_under_session", 2), {"A1"}),
    ("A1_ii_done_labelled_timeout", "import_invalid", _ii_label("timeout"), {"A1"}),
    ("A1_ii_done_labelled_crash", "import_invalid", _ii_label("crash"), {"A1"}),
    ("A1_earlier_label_attempted_twice", "three",
     lambda ev: ev["states"]["001"]["labels"].update({IDS[3]: "killed"}), {"A1"}),
    ("A1_batch_states_not_contiguous", "gap", None, {"A1"}),
    ("A1_state_key_sorting_first", "single", lambda ev: ev["states"].update({"": {}}), {"A1", "A7"}),
    ("A1_candidate_is_not_the_last_batch", "stale_bid", None, {"A1"}),
    ("A1_continuation_is_a_prefix", "prefix", None, {"A1"}),
    ("A1_pending_prefix", "single", _put_ev(f"{ST}.pending", IDS[20:23]), {"A1"}),
    ("A1_pending_superset", "single", _put_ev(f"{ST}.pending", IDS[20:] + [FOREIGN]), {"A1"}),
    ("A2_A7_results_not_a_record", "single", _results_as_list, {"A2", "A7"}),
    # A2: policy_result.json, the state result and the policy views
    ("A2_pr_job_sorts_after", "single", _put_ev(f"{PR}.job_id", FOREIGN), {"A2"}),
    ("A2_guard_status_sorts_after", "single", _paired("guard_status", "zzz"), {"A2"}),
    ("A2_exec_status_sorts_after", "single", _exec_views("oops"), {"A2"}),
    ("A2_exec_status_sorts_before", "single", _exec_views("a"), {"A2"}),
    ("A2_pr_halt_int_1", "single", _put_ev(f"{PR}.halt", 1), {"A2"}),
    ("A2_pr_halt_int_2", "single", _put_ev(f"{PR}.halt", 2), {"A2"}),
    ("A2_state_halt_int_1", "single", _put_ev(f"{ST}.results.{JOB}.policy.halt", 1), {"A2"}),
    ("A2_state_halt_int_2", "single", _put_ev(f"{ST}.results.{JOB}.policy.halt", 2), {"A2"}),
    ("A2_state_halt_false", "single", _put_ev(f"{ST}.results.{JOB}.policy.halt", False), {"A2"}),
    ("A2_state_halt_zero", "single", _put_ev(f"{ST}.results.{JOB}.policy.halt", 0), {"A2"}),
    ("A2_original_exec_sorts_after", "single", _put_ev(f"{ST}.results.{JOB}.policy.original_exec_status", "zz"),
     {"A2"}),
    ("A2_original_exec_sorts_before", "single", _put_ev(f"{ST}.results.{JOB}.policy.original_exec_status", "a"),
     {"A2"}),
    ("A2_returned_exec_sorts_before", "single", _put_ev(f"{PR}.returned_exec_status", "a"), {"A2"}),
    ("A2_guard_attempt_sorts_before", "single", _guard_attempt_both(""), {"A2"}),
    ("A2_state_reason_differs", "single", _put_ev(f"{ST}.results.{JOB}.policy.reason", "zzz"), {"A2"}),
    # A3: guard.json
    ("A3_guard_job_sorts_after", "single", _put_ev(f"{G}.job_id", FOREIGN), {"A3"}),
    ("A3_guard_status_sorts_after", "single", _put_ev(f"{G}.status", "zzz"), {"A3"}),
    ("A3_guard_attempt_sorts_before", "single", _put_ev(f"{G}.attempt", ""), {"A3"}),
    ("A3_attempt_dirs_empty", "single", _put_ev("job.attempt_dirs", []), {"A3"}),
    ("A3_attempt_dir_under_job_1", "single", _put_ev("job.attempt_dir_under_job", 1), {"A3"}),
    ("A3_attempt_dir_under_job_2", "single", _put_ev("job.attempt_dir_under_job", 2), {"A3"}),
    ("A3_two_deadline_flags", "single", _put_ev(f"{G}.argv", ["--deadline", "240", "--deadline", "999"]), {"A3"}),
    ("A3_deadline_value_not_canonical", "single", _put_ev(f"{G}.argv", ["240", "--deadline", "2_40"]), {"A3"}),
    ("A3_deadline_value_after_the_flag", "single", _put_ev(f"{G}.argv", ["240", "--deadline", "999"]), {"A3"}),
    ("A3_deadline_below_budget", "single",
     lambda ev: (_set(ev, f"{G}.argv.1", "200"), _set(ev, f"{G}.elapsed_s", 220.0)), {"A3"}),
    ("A3_deadline_s_below_budget", "single", _put_ev(f"{G}.deadline_s", 1.0), {"A3"}),
    ("A3_deadline_s_above_budget", "single", _put_ev(f"{G}.deadline_s", 300.0), {"A3"}),
    ("A3_active_after_negative", "single", _put_ev(f"{G}.cleanup.active_after", -1), {"A3"}),
    ("A3_stray_negative", "single", _put_ev(f"{G}.cleanup.stray_after_exit", -1), {"A3"}),
    ("A3_survivors_not_list", "single", _put_ev(f"{G}.cleanup.survivors", None), {"A3"}),
    ("A3_unheld_not_list", "single", _put_ev(f"{G}.cleanup.unheld_members", None), {"A3"}),
    ("A3_cleanup_verified_1", "single", _put_ev(f"{G}.cleanup.verified", 1), {"A3"}),
    ("A3_cleanup_terminated_1", "single", _put_ev(f"{G}.cleanup.terminated", 1), {"A3"}),
    ("A3_overflow_none", "single", _put_ev(f"{G}.cleanup.pid_list_overflow", None), {"A3"}),
    # A4: cr_exec_run.json
    ("A4_active_after_negative", "single", _put_ev(f"{X}.cleanup.active_after", -1), {"A4"}),
    ("A4_active_after_bool", "single", _put_ev(f"{X}.cleanup.active_after", False), {"A4"}),
    ("A4_cleanup_verified_1", "single", _put_ev(f"{X}.cleanup.verified", 1), {"A4"}),
    ("A4_survivors_none", "single", _put_ev(f"{X}.cleanup.survivors", None), {"A4"}),
    ("A4_cleanup_not_record", "single", _put_ev(f"{X}.cleanup", None), {"A4"}),
    # A5: classification.json
    ("A5_item_job_sorts_after", "single", _put_ev(f"{C}.items.0.job_id", FOREIGN), {"A5"}),
    ("A5_item_label_sorts_after", "single", _put_ev(f"{C}.items.0.label", "zzz"), {"A5"}),
    ("A5_sidecar_status_sorts_after", "single", _put_ev(f"{C}.items.0.sidecar_status", "zzz"), {"A5"}),
    ("A5_sidecar_sha_sorts_after", "single", _put_ev(f"{C}.items.0.sidecar_sha256", HI64), {"A5"}),
    ("A5_session_sha_sorts_after", "single", _put_ev(f"{C}.session_sha256", HI64), {"A5"}),
    ("A5_recomputed_guard_sha_not_hex", "single",
     lambda ev: (ev["job"]["sha256"].update({"guard.json": "x"}), _set(ev, f"{C}.items.0.sidecar_sha256", "x")),
     {"A5"}),
    ("A5_recomputed_session_sha_not_hex", "single",
     lambda ev: (ev["job"]["sha256"].update({"session.sqlite": "x"}), _set(ev, f"{C}.session_sha256", "x")),
     {"A5"}),
    # A6
    ("A6_pin_problems_none", "single", _put_ev("pin_problems", None), {"A6"}),
    ("A6_drift_missing", "single", _put_ev("binding_drift", None), {"A6"}),
    # A7: earlier batches, quarantine, adjudications, resolutions
    ("A7_no_earlier_admission", "continuation", _earlier_admitted([]), {"A7"}),
    ("A7_earlier_admission_sorts_before", "continuation", _earlier_admitted([IDS[0]]), {"A7"}),
    ("A7_earlier_admission_sorts_after", "continuation", _earlier_admitted([FOREIGN]), {"A7"}),
    ("A7_quarantine_superset", "single", _put_ev("quarantine", [JOB, FOREIGN]), {"A7"}),
    ("A7_adjudication_missing", "continuation", _put_ev("adjudications", []), {"A7"}),
    ("A7_resolution_missing", "continuation", _put_ev("resolutions", []), {"A7"}),
    ("A7_interrupted_earlier_batch", "continuation",
     lambda ev: ev["states"]["000"].update(stopped=False), {"A7"}),
    ("A7_earlier_cleanup_uncertain", "continuation",
     lambda ev: ev["states"]["000"].update(stop_reason=f"cleanup_uncertain: {JOB}"), {"A7"}),
    # A8
    ("A8_ledger_not_record", "single", _put_ev("ledger", None), {"A8"}),
    ("A8_ledger_keyless", "single", _put_ev("ledger.keyless", 1), {"A8"}),
]
ADMIT_R9_BUILDS = dict(ADMIT_BUILDS, gap=_gap_evidence, stale_bid=_stale_bid_evidence, prefix=_prefix_continuation)


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,build,mutate,want", ADMIT_R9_BAD, ids=[c[0] for c in ADMIT_R9_BAD])
def test_R9_each_admission_check_refuses_its_one_field_alone(case, build, mutate, want, as_json):
    ev = ADMIT_R9_BUILDS[build]()
    if mutate is not None:
        mutate(ev)
    if as_json:
        ev = _rt(ev)
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and failed(rec) == want, (case, rec["checks"])
    assert rec["disposition"] is None and rec["terminal"] is False


def test_R9_a_check_that_raises_on_a_malformed_record_refuses_with_the_reason():
    ev = evidence()
    _results_as_list(ev)
    rec = _fn("admit")(ev)
    assert rec["checks"]["A2"]["ok"] is False and rec["checks"]["A2"]["why"].startswith("malformed record: ")
    assert rec["checks"]["A7"]["ok"] is False and rec["checks"]["A7"]["why"].startswith("malformed record: ")
    assert rec["checks"]["A1"] == {"ok": True, "why": None}


@pytest.mark.parametrize("used,cfg_adm", [(0, 0), (1, 0), (3, 0), (0, 1), (3, 1), (2, 1)])
def test_R9_the_admission_budget_is_the_ledger_count_plus_this_event(used, cfg_adm):
    """D4: used_after = used + 1 (an adjudication is an event); cfg_admitted_after = cfg + 1 only when admitted."""
    want_after = {0: 1, 1: 2, 2: 3, 3: 4}[used]
    want_cfg_after = {0: 1, 1: 2}[cfg_adm]
    for as_json in (False, True):
        ev = evidence()
        ev["ledger"] = {"uncertain": None, "events": [], "keyless": 0, "used": used,
                        "admitted_by_config": {CFG: cfg_adm, "s1_other": 1}}
        rec = _fn("admit")(_rt(ev) if as_json else ev)
        assert rec["result"] == "admitted", rec["checks"]
        assert rec["budget"] == {"used_before": used, "cfg_admitted_before": cfg_adm, "used_after": want_after,
                                 "cfg_admitted_after": want_cfg_after, "max_events": 4, "max_cfg_admitted": 2}
        ev["binding_drift"] = ["x"]                                  # refused: the event is used, no config credit
        rec = _fn("admit")(_rt(ev) if as_json else ev)
        assert rec["result"] == "refused"
        assert rec["budget"]["used_after"] == want_after and rec["budget"]["cfg_admitted_after"] == cfg_adm


def test_R9_a_config_with_no_admission_yet_starts_at_zero():
    ev = evidence()
    rec = _fn("admit")(ev)
    assert rec["budget"]["cfg_admitted_before"] == 0 and rec["budget"]["cfg_admitted_after"] == 1
    ev["ledger"]["admitted_by_config"] = {"s1_other": 1}
    rec = _fn("admit")(ev)
    assert rec["budget"]["cfg_admitted_before"] == 0 and rec["budget"]["cfg_admitted_after"] == 1


def test_R9_malformed_ledger_counts_are_reported_as_unknown():
    ev = evidence()
    ev["ledger"] = {"uncertain": None, "events": [], "keyless": 0, "used": True, "admitted_by_config": "x"}
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and rec["budget"]["used_before"] is None
    assert rec["budget"]["used_after"] is None and rec["budget"]["cfg_admitted_before"] is None
    assert rec["budget"]["cfg_admitted_after"] is None
    ev["ledger"] = None
    rec = _fn("admit")(ev)
    assert rec["budget"]["used_before"] is None and rec["budget"]["cfg_admitted_before"] is None


def test_R9_a_refused_admission_still_reports_the_sample_minus_every_attempt():
    """pending_after is recomputed even when A1 refused before computing it; terminal is never claimed."""
    ev = evidence()
    ev["states"]["000"]["stopped"] = False
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and rec["pending_after"] == IDS[20:] and rec["terminal"] is False
    ev = _terminal_evidence()
    ev["binding_drift"] = ["x"]
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and rec["pending_after"] == [] and rec["terminal"] is False
    ev = evidence()
    ev["states"] = {"000": ev["states"]["000"], "001": "not a record"}
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and rec["pending_after"] is None and rec["terminal"] is False


def test_R9_the_evidence_hashes_name_the_manifest_only_when_given():
    ev = evidence()
    rec = _fn("admit")(ev)
    assert "manifest" not in rec["evidence_sha256"] and rec["evidence_sha256"]["state"] == "f" * 64
    ev["manifest_sha256"] = "1" * 64
    rec = _fn("admit")(ev)
    assert rec["evidence_sha256"]["manifest"] == "1" * 64
    assert rec["evidence_sha256"]["guard.json"] == GUARD_SHA
    ev["job"]["sha256"] = None
    rec = _fn("admit")(ev)
    assert rec["evidence_sha256"] == {"state": "f" * 64, "manifest": "1" * 64}


def test_R9_the_event_key_uses_the_first_classification_item():
    ev = evidence()
    second = copy.deepcopy(ev["job"]["classification"]["items"][0])
    second["raw"]["guard_attempt"] = "7" * 32
    ev["job"]["classification"]["items"].append(second)
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and "A5" in failed(rec)
    assert rec["attempt_id"] == ATTEMPT and rec["event_key"] == [CFG, "000", JOB, ATTEMPT]


def test_R9_the_raw_label_is_reported_only_for_a_timeout_label():
    ev = evidence()
    ev["states"]["000"]["labels"][JOB] = "survived"
    assert _fn("admit")(_rt(ev))["raw_label"] is None
    assert _fn("admit")(_rt(evidence()))["raw_label"] == "timeout"


# ------------------------------------------------------------------------------------ R9: attempted / pending
def test_R9_pending_after_counts_a_result_or_a_label_as_an_attempt():
    pa = _fn("pending_after")
    assert pa(["x"], {"000": {"results": {"x": {}}}}) == []
    assert pa(["x"], {"000": {"labels": {"x": "killed"}}}) == []
    assert pa(["x"], {"000": {"results": {"x": {}}, "labels": {"x": "killed"}}}) == []
    assert pa(["x", "y"], {"000": {"results": {}, "labels": {}}}) == ["x", "y"]
    assert pa(["x", "y"], {"000": None, "001": {"labels": {"y": "killed"}}}) == ["x"]
    assert pa(["y", "x"], {}) == ["y", "x"], "the sample order is kept"
    assert pa(_rt(["x", "y"]), _rt({"000": {"results": {"y": {}}}})) == ["x"]


def test_R9_attempted_ids_are_the_records_and_job_directories_in_batch_order():
    at = _fn("_attempted")
    st_ = {"batch": ["a", "b", "c", "d"], "results": {"c": {}}, "labels": {"a": "killed", "z": "x"}}
    assert at(st_) == ["a", "c", "z"]
    assert at(st_, ["b"]) == ["a", "b", "c", "z"]
    assert at({"batch": ["a"], "results": {"a": {}}, "labels": {"a": "k"}}) == ["a"]
    assert at({"batch": ["a", "b"], "results": {"b": {}}}) == ["b"]
    assert at({"batch": ["a", "b"], "labels": {"b": "k"}}) == ["b"]
    assert at({"batch": ["a", "b"]}, ["a"]) == ["a"]
    assert at({"results": {"y": {}, "x": {}}}) == ["x", "y"], "ids outside the batch, sorted"


# --------------------------------------------------------------------------------- R9: event ledger and bounds
def _src(kind, key, disp, **kw):
    return dict({"source": kind, "key": list(key) if key is not None else None, "disposition": disp, "count": 1,
                 "config_id": key[0] if key else None, "batch_id": key[1] if key else None}, **kw)


def test_R9_an_empty_disposition_is_uncertain_for_every_source_kind():
    for kind, _ in SOURCE_KINDS:
        assert _fn("event_ledger")([_src(kind, GOOD_KEY, "")])["uncertain"] is not None, kind
        assert _fn("event_ledger")(_rt([_src(kind, GOOD_KEY, "")]))["uncertain"] is not None, kind


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
def test_R9_ledger_rules_hold_for_json_parsed_sources(as_json):
    conv = _rt if as_json else (lambda x: x)
    led = _fn("event_ledger")
    assert led(conv([_src("waiver", GOOD_KEY, "w", count=2)]))["uncertain"] is not None
    assert led(conv([_src("waiver", GOOD_KEY, "w", count=0)]))["uncertain"] is not None
    ok = led(conv([_src("waiver", GOOD_KEY, "w")]))
    assert ok["uncertain"] is None and ok["used"] == 1
    fork = conv([_src("adjudication", ["s1_a", "001", "1" * 32, "2" * 32], "admitted"),
                 _src("adjudication", ["s1_a", "001", "3" * 32, "4" * 32], "refused")])
    assert led(fork)["uncertain"] is not None, "two adjudications for one batch"
    two = led(conv([_src("adjudication", ["s1_a", "000", "1" * 32, "2" * 32], "admitted"),
                    _src("adjudication", ["s1_a", "001", "3" * 32, "4" * 32], "admitted"),
                    _src("adjudication", ["s1_b", "000", "5" * 32, "6" * 32], "refused")]))
    assert two["uncertain"] is None and two["used"] == 3 and two["admitted_by_config"] == {"s1_a": 2}
    assert _fn("within_bounds")(two, "s1_a") is False and _fn("within_bounds")(two, "s1_b") is True
    three = led(conv([_src("adjudication", ["s1_a", f"00{n}", f"{n}" * 32, f"{n + 4}" * 32], "admitted")
                      for n in range(3)]))
    assert three["admitted_by_config"] == {"s1_a": 3} and three["events"] == [
        ["s1_a", f"00{n}", f"{n}" * 32, f"{n + 4}" * 32] for n in range(3)]


def test_R9_a_disagreeing_duplicate_is_uncertain_in_either_order():
    led = _fn("event_ledger")
    a = _src("adjudication", GOOD_KEY, "admitted")
    r = _src("interrupted", GOOD_KEY, "refused")
    assert led([a, r])["uncertain"] is not None
    assert led([r, a])["uncertain"] is not None
    assert led([_src("unadjudicated", GOOD_KEY, "x"), _src("interrupted", GOOD_KEY, "y")])["uncertain"] is not None


@pytest.mark.parametrize("led,ok", [
    ({"uncertain": None, "keyless": -1, "used": 0, "admitted_by_config": {}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 0, "s1_other": True}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 0, "s1_other": 1.0}}, False),
    ({"uncertain": None, "keyless": 0, "used": 5, "admitted_by_config": {}}, False),
    ({"uncertain": None, "keyless": 0, "used": 4, "admitted_by_config": {}}, False),
    ({"uncertain": None, "keyless": 0, "used": 3, "admitted_by_config": {}}, True),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 3}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 2}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 1}}, True),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": {CFG: 1.0}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0.0, "admitted_by_config": {}}, False),
    ({"uncertain": None, "keyless": 0.0, "used": 0, "admitted_by_config": {}}, False),
    ({"uncertain": None, "keyless": 0, "used": 0, "admitted_by_config": []}, False),
    ({"uncertain": "", "keyless": 0, "used": 0, "admitted_by_config": {}}, False),
    ({"keyless": 0, "used": 0, "admitted_by_config": {}}, True),
    ({"uncertain": None, "used": 0, "admitted_by_config": {}}, True),
    ([], False),
])
def test_R9_within_bounds_on_each_boundary(led, ok):
    assert _fn("within_bounds")(led, CFG) is ok
    assert _fn("within_bounds")(_rt(led), CFG) is ok


# ------------------------------------------------------------------------------------------- R9: two-stage GO
class _StrSub(str):
    """A str subclass equal to its value: the stage gate compares stage NAMES by value, never by identity."""


def _gsp(rec, stage, action, cur, go_ref="GO-1"):
    return _fn("go_stage_problems")(rec, go_ref=go_ref, stage=stage, action=action, current=cur)


@pytest.mark.parametrize("stage,action,config", [("A", "bridge-legacy", "s1_journal"), ("A", "waive-halt", "s1_locks"),
                                                 ("A", None, "s1_journal"), ("B", "session", "s1_c"),
                                                 ("B", "session", "s1_d"), ("B", None, "s1_c")])
def test_R9_json_round_tripped_stage_records_pass_the_gate(stage, action, config):
    assert _gsp(_rt(_go(stage)), stage, action, _rt(_cur(stage, config=config)), go_ref=_rt("GO-1")) == []
    assert _gsp(_go(stage), stage, action, _cur(stage, config=config)) == []


def _bounds_without_reserve():
    b = {k: v for k, v in B_BOUNDS.items() if k != "continuation_reserve_s"}
    return _gsp(_go("B", bounds=dict(b)), "B", "session", _cur("B", bounds=dict(b)))


def _roots(value):
    rec, cur = _go("A"), _cur("A")
    rec["roots"]["work_root"] = value
    cur["roots"]["work_root"] = value
    return _gsp(rec, "A", "bridge-legacy", cur)


GO_R9_BAD = [
    ("schema_sorts_before", lambda: _gsp(_go("A", schema="s1-t15c-go-stage/0"), "A", "bridge-legacy", _cur("A"))),
    ("schema_sorts_after", lambda: _gsp(_go("B", schema="s1-t15c-go-stage/2"), "B", "session", _cur("B"))),
    ("go_ref_record_sorts_after", lambda: _gsp(_go("A", go_ref="GO-2"), "A", "bridge-legacy", _cur("A"))),
    ("go_ref_record_sorts_before", lambda: _gsp(_go("B", go_ref="GO-0"), "B", "session", _cur("B"))),
    ("go_ref_both_empty", lambda: _gsp(_go("A", go_ref=""), "A", "bridge-legacy", _cur("A"), go_ref="")),
    ("go_ref_both_none", lambda: _gsp(_go("A", go_ref=None), "A", "bridge-legacy", _cur("A"), go_ref=None)),
    ("go_ref_both_not_str", lambda: _gsp(_go("A", go_ref=["GO-1"]), "A", "bridge-legacy", _cur("A"),
                                         go_ref=["GO-1"])),
    ("unknown_stage_named_by_both", lambda: _gsp(dict(_go("A"), stage="C", operations=None), "C", None, _cur("A"))),
    ("record_stage_sorts_before", lambda: _gsp(dict(_go("A"), stage="0"), "A", "bridge-legacy", _cur("A"))),
    ("record_stage_sorts_after", lambda: _gsp(dict(_go("A"), stage="Z"), "A", "bridge-legacy", _cur("A"))),
    ("operations_unknown_sorts_before", lambda: _gsp(_go("A", operations=["bridge-legacy", "a"]), "A",
                                                     "bridge-legacy", _cur("A"))),
    ("operations_unknown_sorts_after", lambda: _gsp(_go("A", operations=["bridge-legacy", "zzz"]), "A",
                                                    "bridge-legacy", _cur("A"))),
    ("operations_prefix", lambda: _gsp(_go("A", operations=["bridge-legacy"]), "A", "bridge-legacy", _cur("A"))),
    ("stage_B_with_a_stage_A_action", lambda: _gsp(_go("B"), "B", "bridge-legacy", _cur("B"))),
    ("stage_A_with_the_session_action", lambda: _gsp(_go("A"), "A", "session", _cur("A"))),
    ("roots_both_empty", lambda: _roots("")),
    ("roots_both_none", lambda: _roots(None)),
    ("roots_both_not_str", lambda: _roots(7)),
    ("root_sorts_before", lambda: _gsp(dict(_go("A"), roots=dict(ROOTS, work_root="C:/cr15c/w1")), "A",
                                       "bridge-legacy", _cur("A"))),
    ("root_sorts_after", lambda: _gsp(dict(_go("A"), roots=dict(ROOTS, src_root="C:/cr15c/zz")), "A",
                                      "bridge-legacy", _cur("A"))),
    ("current_roots_not_record", lambda: _gsp(_go("A"), "A", "bridge-legacy", _cur("A", roots=None))),
    ("driver_sorts_after", lambda: _gsp(_go("A", driver_sha256=HI64), "A", "bridge-legacy", _cur("A"))),
    ("module_sorts_after", lambda: _gsp(_go("A", timeout_policy_sha256=HI64), "A", "bridge-legacy", _cur("A"))),
    ("manifest_sorts_after", lambda: _gsp(_go("B", source_manifest_sha256=HI64), "B", "session", _cur("B"))),
    ("plan_sorts_after", lambda: _gsp(_go("B", plan_sha256=HI64), "B", "session", _cur("B", plan_sha256="9" * 64))),
    ("plan_sorts_before", lambda: _gsp(_go("A", plan_sha256=LO64), "A", "bridge-legacy", _cur("A"))),
    ("hash_both_not_hex", lambda: _gsp(_go("A", driver_sha256="x"), "A", "bridge-legacy",
                                       _cur("A", driver_sha256="x"))),
    ("inventory_both_empty", lambda: _gsp(_go("A", inventory_sha256={}), "A", "bridge-legacy",
                                          _cur("A", inventory_sha256={}))),
    ("inventory_both_not_hex", lambda: _gsp(_go("A", inventory_sha256={"s1_c": "x"}), "A", "bridge-legacy",
                                            _cur("A", inventory_sha256={"s1_c": "x"}))),
    ("inventory_superset", lambda: _gsp(_go("A", inventory_sha256=dict(INV, s1_e="5" * 64)), "A", "bridge-legacy",
                                        _cur("A"))),
    ("stage_A_configs_one_write_only", lambda: _gsp(_go("A", configs={"bridge-legacy": ["s1_journal"]}), "A",
                                                    "bridge-legacy", _cur("A", configs={"bridge-legacy":
                                                                                        ["s1_journal"]}))),
    ("stage_A_configs_not_record", lambda: _gsp(_go("A", configs=["s1_journal"]), "A", "bridge-legacy",
                                                _cur("A", configs=["s1_journal"]))),
    ("stage_A_current_configs_missing", lambda: _gsp(_go("A"), "A", "bridge-legacy", _cur("A", configs=None))),
    ("stage_A_current_bounds_other", lambda: _gsp(_go("A", bounds={"sampled_jobs": 1, "completions": 0}), "A",
                                                  "bridge-legacy", _cur("A", bounds={"sampled_jobs": 1,
                                                                                     "completions": 0}))),
    ("stage_A_str_subclass_empty_scope", lambda: _gsp(_go("A", configs={}, bounds={}), _StrSub("A"), None,
                                                      _cur("A", configs={}, bounds={}))),
    ("stage_B_str_subclass_empty_scope", lambda: _gsp(_go("B", configs=[], bounds={}), _StrSub("B"), None,
                                                      _cur("B", configs=[], bounds={}))),
    ("stage_B_bounds_both_none", lambda: _gsp(_go("B", bounds=None), "B", "session", _cur("B", bounds=None))),
    ("stage_B_bounds_without_reserve", _bounds_without_reserve),
    ("stage_B_bounds_reserve_nan_both", lambda: _gsp(_go("B", bounds=dict(B_BOUNDS, continuation_reserve_s=None)),
                                                     "B", "session",
                                                     _cur("B", bounds=dict(B_BOUNDS, continuation_reserve_s=None)))),
    ("stage_B_configs_duplicates_both", lambda: _gsp(_go("B", configs=["s1_x", "s1_x"]), "B", "session",
                                                     _cur("B", configs=["s1_x", "s1_x"], config="s1_x"))),
    ("stage_B_configs_include_an_acceptance", lambda: _gsp(_go("B", configs=["s1_locks", "s1_c"]), "B", "session",
                                                           _cur("B", configs=["s1_locks", "s1_c"]))),
    ("stage_B_configs_not_list", lambda: _gsp(_go("B", configs=("s1_c", "s1_d")), "B", "session",
                                              _cur("B", configs=("s1_c", "s1_d")))),
    ("stage_B_stage_a_sorts_after", lambda: _gsp(_go("B", stage_a_sha256=HI64), "B", "session", _cur("B"))),
    ("stage_B_stage_a_both_not_hex", lambda: _gsp(_go("B", stage_a_sha256="x"), "B", "session",
                                                  _cur("B", stage_a_sha256="x"))),
    ("stage_B_bridge_superset_both", lambda: _gsp(_go("B", bridge_sha256={"s1_journal": "6" * 64, "s1_x": "1" * 64}),
                                                  "B", "session",
                                                  _cur("B", bridge_sha256={"s1_journal": "6" * 64,
                                                                           "s1_x": "1" * 64}))),
    ("stage_B_waiver_superset_both", lambda: _gsp(_go("B", waiver_sha256={"s1_locks": "7" * 64, "s1_x": "1" * 64}),
                                                  "B", "session",
                                                  _cur("B", waiver_sha256={"s1_locks": "7" * 64, "s1_x": "1" * 64}))),
    ("stage_B_acceptance_superset", lambda: _gsp(_go("B", acceptance_sha256={"s1_journal": "1" * 64,
                                                                              "s1_locks": "2" * 64,
                                                                              "s1_x": "3" * 64}),
                                                 "B", "session", _cur("B"))),
    ("stage_B_acceptance_not_record", lambda: _gsp(_go("B", acceptance_sha256=["1" * 64, "2" * 64]), "B", "session",
                                                   _cur("B"))),
    ("current_not_record", lambda: _gsp(_go("A"), "A", "bridge-legacy", None)),
]


@pytest.mark.parametrize("case,fn", GO_R9_BAD, ids=[c[0] for c in GO_R9_BAD])
def test_R9_the_stage_gate_refuses_one_differing_field(case, fn):
    assert fn(), case


def test_R9_the_stage_gate_parameters_are_keyword_only():
    with pytest.raises(TypeError):
        _fn("go_stage_problems")(_go("B"), "GO-1", "B", None, _cur("B"))
    with pytest.raises(TypeError):
        _fn("stage_b_bounds")()


def test_R9_the_stage_gate_never_raises_on_a_malformed_record():
    for rec in ({"roots": 5}, dict(_go("B"), bounds=5), dict(_go("B"), configs=5), dict(_go("A"), configs=5)):
        out = _gsp(rec, rec.get("stage", "B"), "session", _cur("B"))
        assert isinstance(out, list) and out, rec
    assert _gsp(["not", "a", "record"], "A", None, _cur("A")) == ["the GO stage record is not a record"]


# -------------------------------------------------------------------------------- R9: import-invalid lineage
def _ii_pair(field, value):
    """The state result AND policy_result.json's raw result agree on the (wrong) value."""
    def f(r, fa):
        r[field] = value
        fa["policy_result"]["raw"][field] = value
    return f


def _iiset(*path, value):
    def f(r, fa):
        obj = {"r": r, "f": fa}[path[0]]
        for k in path[1:-1]:
            obj = obj[k]
        obj[path[-1]] = value
    return f


II_R9_BAD = [
    ("label_sorts_before", _ii_pair("label", "a")),
    ("label_sorts_after", _ii_pair("label", "zzz")),
    ("guard_status_sorts_before", _ii_pair("guard_status", "a")),
    ("guard_status_sorts_after", _ii_pair("guard_status", "zzz")),
    ("exec_status_sorts_before", _ii_pair("exec_status", "a")),
    ("exec_status_sorts_after", _ii_pair("exec_status", "zzz")),
    ("state_disposition_sorts_after", _iiset("r", "driver_disposition", value="z")),
    ("canonical_reason_sorts_after", _iiset("r", "policy", "canonical_reason", value="z")),
    ("state_policy_halt_zero", _iiset("r", "policy", "halt", value=0)),
    ("state_policy_halt_none", _iiset("r", "policy", "halt", value=None)),
    ("state_policy_not_record", _iiset("r", "policy", value=None)),
    ("disposition_path_ok_1", _iiset("f", "disposition_path_ok", value=1)),
    ("disposition_path_ok_2", _iiset("f", "disposition_path_ok", value=2)),
    ("state_disposition_sha_sorts_after", _iiset("r", "diagnosis", "disposition_sha256", value=HI64)),
    ("disposition_sha_both_not_hex", lambda r, f: (f.update(disposition_sha256="x"),
                                                   r["diagnosis"].update(disposition_sha256="x"),
                                                   f["policy_result"]["diagnosis"].update(sha256="x"))),
    ("disposition_kind_sorts_before", _iiset("f", "disposition", "driver_disposition", value="a")),
    ("disposition_job_sorts_after", _iiset("f", "disposition", "job_id", value=FOREIGN)),
    ("disposition_nonkill_1", _iiset("f", "disposition", "nonkill", value=1)),
    ("disposition_policy_none", _iiset("f", "disposition", "policy_version", value=None)),
    ("disposition_canonical_extra", _iiset("f", "disposition", "canonical", "extra", value=1)),
    ("spec_path_ok_1", _iiset("f", "spec", "path_ok", value=1)),
    ("spec_named_sorts_before", _iiset("f", "disposition", "spec", "sha256", value=LO64)),
    ("spec_named_sorts_after", _iiset("f", "disposition", "spec", "sha256", value=HI64)),
    ("spec_both_not_hex", lambda r, f: (f["spec"].update(sha256="x"), f["disposition"]["spec"].update(sha256="x"))),
    ("spec_missing", _iiset("f", "spec", value=None)),
    ("control_path_ok_1", _iiset("f", "records", "control", "path_ok", value=1)),
    ("preimport_path_ok_1", _iiset("f", "records", "mutated_preimport", "path_ok", value=1)),
    ("mutated_path_ok_1", _iiset("f", "records", "mutated", "path_ok", value=1)),
    ("control_named_sorts_before", _iiset("f", "disposition", "records", "control", "sha256", value=LO64)),
    ("preimport_named_sorts_before", _iiset("f", "disposition", "records", "mutated_preimport", "sha256",
                                            value=LO64)),
    ("mutated_named_sorts_after", _iiset("f", "disposition", "records", "mutated", "sha256", value=HI64)),
    ("control_both_not_hex", lambda r, f: (f["records"]["control"].update(sha256="x"),
                                           f["disposition"]["records"]["control"].update(sha256="x"))),
    ("records_not_record", _iiset("f", "records", value=None)),
    ("control_imported_1", _iiset("f", "records", "control", "body", "imported", value=1)),
    ("control_unchanged_1", _iiset("f", "records", "control", "body", "source", "unchanged", value=1)),
    ("preimport_ok_1", _iiset("f", "records", "mutated_preimport", "body", "validation", "ok", value=1)),
    ("mutated_applied_1", _iiset("f", "records", "mutated", "body", "mutation", "applied", value=1)),
    ("control_body_missing", _iiset("f", "records", "control", "body", value=None)),
    ("pr_job_sorts_after", _iiset("f", "policy_result", "job_id", value=FOREIGN)),
    ("pr_halt_zero", _iiset("f", "policy_result", "halt", value=0)),
    ("pr_halt_none", _iiset("f", "policy_result", "halt", value=None)),
    ("pr_reason_empty", _iiset("f", "policy_result", "reason", value="")),
    ("pr_disposition_sorts_before", _iiset("f", "policy_result", "diagnosis", "disposition", value="a")),
    ("pr_disposition_sorts_after", _iiset("f", "policy_result", "diagnosis", "disposition", value="zzz")),
    ("pr_sha_sorts_after", _iiset("f", "policy_result", "diagnosis", "sha256", value=HI64)),
    ("pr_not_record", _iiset("f", "policy_result", value=None)),
    ("pr_diagnosis_not_record", _iiset("f", "policy_result", "diagnosis", value=None)),
    ("diagnosis_halt_zero", _iiset("f", "diagnosis_halt", value=0)),
    ("diagnosis_halt_missing", _iiset("f", "diagnosis_halt", value=None)),
    ("state_extra_raw_field", _iiset("r", "extra", value=1)),
]


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,mutate", II_R9_BAD, ids=[c[0] for c in II_R9_BAD])
def test_R9_an_import_invalid_lineage_refuses_one_broken_link(case, mutate, as_json):
    res, facts = _ii()
    mutate(res, facts)
    if as_json:
        res, facts = _rt(res), _rt(facts)
    assert _iip(res, facts), case


def test_R9_a_json_round_tripped_import_invalid_lineage_passes():
    res, facts = _ii()
    assert _fn("import_invalid_problems")(_rt(II), _rt(res), _rt(facts), eligible=_rt([II]),
                                          plan_sha256=_rt(PLAN_SHA), probe_sha256=_rt(PROBE_SHA)) == []
    assert _iip(res, facts, eligible=(II,)) == [], "eligible ids may be a tuple"


def test_R9_the_import_invalid_binding_hashes_must_be_sha256():
    res, facts = _ii()
    facts["disposition"]["plan"]["sha256"] = "x"
    assert _iip(res, facts, plan_sha256="x")
    res, facts = _ii()
    facts["disposition"]["probe"]["sha256"] = None
    assert _iip(res, facts, probe_sha256=None)
    res, facts = _ii()
    assert _iip(res, facts, eligible=None) and _iip(res, facts, eligible=II)
    assert _iip(None, facts) and _iip(res, None) and _iip(res, {"disposition": "x"})


def test_R9_import_invalid_parameters_are_keyword_only():
    res, facts = _ii()
    with pytest.raises(TypeError):
        _fn("import_invalid_problems")(II, res, facts, [II], PLAN_SHA, PROBE_SHA)


# ------------------------------------------------------------------------------------------ R9: chain lineage
def _multi_chain(spec, *, terminal=False):
    """A valid chain from ``spec`` = [(items, timeout job or None, labels)] per batch 000, 001, ..."""
    states, adjs, attempted = {}, {}, []
    for n, (items, tj, labels) in enumerate(spec):
        b = f"{n:03d}"
        states[b] = _state(b, items, labels=labels, timeout_job=tj)
        attempted += list(items[:items.index(tj) + 1]) if tj is not None else list(items)
        if tj is not None:
            pend = [j for j in IDS if j not in attempted]
            adjs[b] = ({"result": "admitted", "batch_id": b, "job_id": tj, "pending_after": pend,
                        "terminal": pend == []}, ("a" + b) * 16)
    cont = [{"batch_id": b, "adjudication": f"adjudication/timeout_{b}.json", "adjudication_sha256": s,
             "resolution": f"batch_{b}_resolution.json", "resolution_sha256": f"r{b}"} for b, (_, s) in adjs.items()]
    last = sorted(adjs)[-1] if adjs else None
    end = {"kind": "terminal_timeout", "adjudication_sha256": adjs[last][1]} if terminal else {"kind": "complete"}
    survivors = [j for j in IDS if any(states[b]["labels"].get(j) == "survived" for b in states)]
    return _chain_doc(states, adjs, cont, end, survivors)


def _chain3():
    return _multi_chain([(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:], IDS[21], {}),
                         (IDS[22:], None, {IDS[22]: "survived"})])


def _chain2_terminal():
    return _multi_chain([(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:], IDS[23], {})], terminal=True)


def _chain3_terminal():
    return _multi_chain([(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:], IDS[21], {}), (IDS[22:], IDS[23], {})],
                        terminal=True)


CHAIN_BUILDS = {"two": _chain, "terminal1": lambda: _chain(terminal=True), "flat": _flat, "three": _chain3,
                "terminal2": _chain2_terminal, "terminal3": _chain3_terminal,
                "selector": lambda: _chain(shards=False), "ii": _ii_chain}


@pytest.mark.parametrize("build", sorted(CHAIN_BUILDS))
def test_R9_valid_chains_pass_literal_and_json_round_tripped(build):
    c = CHAIN_BUILDS[build]()
    assert _cp(c) == [], build
    assert _cp(_rt(c)) == [], build


def _kill_record(c, j, attempts, not_run, label="killed"):
    """Survivor ``j``'s completion record replaced (report views re-derived from the record's label)."""
    rec = _rec(c, j)
    rec.update(attempts=attempts, not_run=list(not_run), label=label, resolution=label)
    c["report"]["completions"][j].update(label=label, resolution=label)


def _rename_001_to_002(c):
    s = c["states"].pop("001")
    s["batch_id"] = "002"
    c["states"]["002"] = s
    sp = c["batch_specs"].pop("001")
    sp["batch_index"] = 2
    c["batch_specs"]["002"] = sp
    c["report"]["screening_batches"]["002"] = c["report"]["screening_batches"].pop("001")
    c["state_sha256"]["002"] = c["state_sha256"].pop("001")


def _bound_empty_batch(c, b):
    """An extra EMPTY complete batch ``b`` with its spec, report view and state sha (every binding holds)."""
    c["states"][b] = dict(_empty_state(), batch_id=b)
    c["batch_specs"][b] = _spec(b, [])
    c["state_sha256"][b] = f"s{b}"
    c["report"]["screening_batches"][b] = {"state_sha256": f"s{b}"}


def _extra_continuation(c, *, adjudication, resolution, resolution_sha=True):
    c["report"]["continuations"].append({"batch_id": "009", "adjudication_sha256": "x9", "resolution_sha256": "r009"})
    if adjudication:
        c["adjudications"]["009"] = ({"result": "admitted"}, "x9")
    if resolution:
        c["resolutions"]["009"] = {"state_sha256": "s009"}
    if resolution_sha:
        c["resolution_sha256"]["009"] = "r009"


def _swap_cont_shas(c, first):
    """Both adjudications carry the sha of batch ``first``; the continuations are listed with ``first``'s entry
    before the other, and the other entry names a different sha."""
    sa = c["adjudications"][first][1]
    other = "001" if first == "000" else "000"
    c["adjudications"][other] = (c["adjudications"][other][0], sa)
    cont = {e["batch_id"]: e for e in c["report"]["continuations"]}
    cont[first]["adjudication_sha256"] = sa
    cont[other]["adjudication_sha256"] = "y" * 64
    c["report"]["continuations"] = [cont[first], cont[other]]


def _empty_sample_chain():
    c = _chain_doc({"000": _empty_state()}, {}, [], {"kind": "complete"}, [])
    c["sample"] = []
    c["report"]["calibration_batch"] = []
    return c


def _ii_label_killed(c):
    """A done KILL carrying an import-invalid driver disposition: the lineage check applies, not the label."""
    c["states"]["001"]["results"][IDS[22]]["driver_disposition"] = "import-invalid-candidate"


# (case, builder, mutation, re-derive the report's accounting from the mutated states)
CHAIN_R9_BAD = [
    ("state_schema_sorts_before", "two", _put(("states", "001", "schema"), "a3-t15a-coord/0"), False),
    ("timeout_batch_not_stopped", "two", _put(("states", "000", "stopped"), False), False),
    ("timeout_batch_stopped_int", "two", _put(("states", "000", "stopped"), 1), False),
    ("complete_batch_stopped_int", "two", _put(("states", "001", "stopped"), 0), False),
    ("results_extra_id", "two", lambda c: c["states"]["001"]["results"].update(
        {FOREIGN: {"label": "killed", "policy": {"halt": False}}}), False),
    ("labels_missing_id", "two", lambda c: c["states"]["001"]["labels"].pop(IDS[20]), True),
    ("survivor_result_label_differs", "two", lambda c: c["states"]["001"]["results"][IDS[21]].update(label="killed"),
     False),
    ("timeout_label_sorts_after", "two", lambda c: (c["states"]["000"]["labels"].update({JOB: "zzz"}),
                                                    c["states"]["000"]["results"][JOB].update(label="zzz")), True),
    ("done_policy_halt_zero", "two", lambda c: c["states"]["001"]["results"][IDS[22]]["policy"].update(halt=0),
     False),
    ("done_policy_missing", "two", lambda c: c["states"]["001"]["results"][IDS[22]].pop("policy"), False),
    ("done_label_error_disposition_other", "two", lambda c: (
        c["states"]["001"]["labels"].update({IDS[22]: "error"}),
        c["states"]["001"]["results"][IDS[22]].update(label="error", driver_disposition="x")), True),
    ("spec_schema_sorts_before", "two", _put(("batch_specs", "001", "schema"), "a3-t15a-coord/0"), False),
    ("spec_000_schema_sorts_before", "two", _put(("batch_specs", "000", "schema"), "a3-t15a-coord/0"), False),
    ("spec_index_sorts_before", "two", _put(("batch_specs", "001", "batch_index"), 0), False),
    ("spec_index_float", "two", _put(("batch_specs", "001", "batch_index"), 1.0), False),
    ("spec_inventory_sorts_after", "two", _put(("batch_specs", "001", "inventory_sha256"), "z" * 64), False),
    ("spec_inventory_unknown", "two", lambda c: c["current"].update(inventory_sha256=None), False),
    ("spec_items_prefix", "two", _put(("batch_specs", "001", "items"), IDS[20:23]), False),
    ("spec_items_empty", "two", _put(("batch_specs", "001", "items"), []), False),
    ("cont_spec_policy_sorts_after", "two", _put(("batch_specs", "001", "policy_version"), "a3-t15cp2-policy/3"),
     False),
    ("cont_spec_timeout_policy_sorts_before", "two", _put(("batch_specs", "001", "timeout_policy"),
                                                          "timeout-nonkill/0"), False),
    ("cont_spec_timeout_policy_sorts_after", "two", _put(("batch_specs", "001", "timeout_policy"),
                                                         "timeout-nonkill/2"), False),
    ("completion_attempt_stopped_zero", "two", lambda c: _rec(c)["attempts"][1].update(stopped=0), True),
    ("completion_attempt_exec_sorts_before", "two", lambda c: _rec(c)["attempts"][1].update(exec_status="a"), True),
    ("completion_attempt_cleanup_1", "two", lambda c: _rec(c)["attempts"][1].update(cleanup_verified=1), True),
    ("completion_attempt_pair_mismatch", "two", lambda c: _rec(c)["attempts"][0].update(guard_status="killed"),
     True),
    ("completion_facts_path_ok_1", "two", lambda c: c["completion_records"][IDS[21]].update(path_ok=1), False),
    ("completion_facts_sha_ok_1", "two", lambda c: c["completion_records"][IDS[21]].update(sha256_ok=1), False),
    ("completion_facts_only_record_1", "two", lambda c: c["completion_records"][IDS[21]].update(only_record=1),
     False),
    ("completion_schema_sorts_before", "two", lambda c: _rec(c).update(schema="a3-t15a-coord/0"), False),
    ("completion_schema_sorts_after", "two", lambda c: _rec(c).update(schema="zzz"), False),
    ("completion_job_sorts_after", "two", lambda c: _rec(c).update(job_id=FOREIGN), False),
    ("completion_screening_label_sorts_after", "two", lambda c: _rec(c).update(screening_label="zzz"), False),
    ("completion_screening_label_sorts_before", "two", lambda c: _rec(c).update(screening_label="a"), False),
    ("completion_required_superset", "two", lambda c: _rec(c).update(required=REQ + ["zz"]), False),
    ("completion_required_empty_both", "two", lambda c: (_rec(c).update(required=[]),
                                                         c.update(completion_required=[])), True),
    ("completion_pool_sorts_after", "two", lambda c: _rec(c).update(pool_sha256=POOL_SHA + "0"), False),
    ("completion_refused_none", "two", lambda c: _rec(c).update(refused=None), False),
    ("completion_pending_none", "two", lambda c: _rec(c).update(pending_shards=None), False),
    ("completion_attempts_not_records", "two", lambda c: _rec(c).update(attempts=["c1", "c2"]), True),
    ("kill_last_attempt_unclean", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1"), _comp_att("c2", "killed", cleanup_verified=False)], []), True),
    ("kill_first_attempt_is_the_kill", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1", "killed"), _comp_att("c2")], []), True),
    ("survived_after_a_kill_attempt", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1", "killed"), _comp_att("c2")], [], label="survived"), True),
    ("kill_on_a_shard_sorting_before", "two", lambda c: _kill_record(c, IDS[21], [_comp_att("a0", "killed")],
                                                                     ["c2"]), True),
    ("kill_on_a_shard_sorting_after", "two", lambda c: _kill_record(c, IDS[21], [_comp_att("s0", "killed")],
                                                                    ["c2"]), True),
    ("kill_after_a_stopped_zero_attempt", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1", stopped=0), _comp_att("c2", "killed")], []), True),
    ("kill_after_a_stopped_negative_attempt", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1", stopped=-1), _comp_att("c2", "killed")], []), True),
    ("kill_after_a_stopped_attempt", "two", lambda c: _kill_record(c, IDS[21], [
        _comp_att("c1", stopped=True), _comp_att("c2", "killed")], []), True),
    ("kill_not_run_superset", "two", lambda c: _kill_record(c, IDS[21], [_comp_att("c1", "killed")],
                                                            ["c2", "c3"]), True),
    ("kill_not_run_sorts_before", "two", lambda c: _kill_record(c, IDS[21], [_comp_att("c1", "killed")], ["a"]),
     True),
    ("survivor_label_killed_resolution_survived", "two", lambda c: (
        _rec(c).update(label="killed"), c["report"]["completions"][IDS[21]].update(label="killed")), True),
    ("survivor_resolution_killed", "two", lambda c: _rec(c).update(resolution="killed"), True),
    ("survivor_resolution_sorts_after", "two", lambda c: _rec(c).update(resolution="zzz"), True),
    ("survivor_label_sorts_after", "two", lambda c: (
        _rec(c).update(label="zzz"), c["report"]["completions"][IDS[21]].update(label="zzz")), True),
    ("kill_view_says_survived", "two", lambda c: (_kill_view(c, IDS[21]), c["report"]["completions"][IDS[21]].update(
        label="survived")), True),
    ("survivor_view_sorts_after", "two", lambda c: c["report"]["completions"][IDS[21]].update(label="zzz"), True),
    ("survivor_view_not_record", "two", lambda c: c["report"]["completions"].update({IDS[21]: "survived"}), True),
    ("reports_empty_with_a_report", "two", lambda c: c.update(reports=[]), False),
    ("reports_sorts_before", "two", lambda c: c.update(reports=["a.json"]), False),
    ("plan_sorts_after", "two", lambda c: c["report"]["plan"].update(sha256="z" * 64), False),
    ("current_policy_sorts_after", "two", lambda c: c["current"].update(policy_version="a3-t15cp2-policy/3"), False),
    ("current_config_sorts_before", "two", lambda c: c["current"].update(config_id="a"), False),
    ("empty_sample", "empty_sample", None, True),
    ("calibration_batch_prefix", "two", lambda c: c["report"].update(calibration_batch=IDS[:-1]), False),
    ("calibration_batch_superset", "two", lambda c: c["report"].update(calibration_batch=IDS + [FOREIGN]), False),
    ("batch_001_named_002", "two", _rename_001_to_002, False),
    ("states_key_sorting_first", "two", lambda c: c["states"].update({"": _empty_state()}), False),
    ("ii_disposition_on_a_kill", "two", _ii_label_killed, True),
    ("batch_spec_extra_after", "two", lambda c: c["batch_specs"].update({"005": _spec("005", [])}), False),
    ("batch_spec_extra_before", "two", lambda c: c["batch_specs"].update({"": _spec("000", [])}), False),
    ("continuation_without_adjudication", "two",
     lambda c: _extra_continuation(c, adjudication=False, resolution=True), False),
    ("adjudication_without_continuation", "two",
     lambda c: c["adjudications"].update({"009": ({"result": "admitted"}, "x9")}), False),
    ("resolution_without_continuation", "two", lambda c: c["resolutions"].update({"009": {"state_sha256": "s009"}}),
     False),
    ("continuation_without_resolution", "two",
     lambda c: _extra_continuation(c, adjudication=True, resolution=False), False),
    ("continuations_not_list", "two", lambda c: c["report"].update(continuations={"000": {}}), False),
    ("screening_view_extra_before", "two", lambda c: c["report"]["screening_batches"].update({"": {}}), False),
    ("screening_view_extra_after", "two", lambda c: c["report"]["screening_batches"].update({"999": {}}), False),
    ("screening_views_not_record", "two", lambda c: c["report"].update(screening_batches=[]), False),
    ("view_state_sha_sorts_after", "two", lambda c: c["report"]["screening_batches"]["001"].update(
        state_sha256="s001z"), False),
    ("view_state_sha_sorts_before", "two", lambda c: c["report"]["screening_batches"]["000"].update(
        state_sha256="s"), False),
    ("state_sha_unknown_both", "two", lambda c: (c["state_sha256"].update({"001": None}),
                                                 c["report"]["screening_batches"]["001"].update(state_sha256=None)),
     False),
    ("cont_resolution_sha_sorts_before", "two", lambda c: c["report"]["continuations"][0].update(
        resolution_sha256="r"), False),
    ("cont_resolution_sha_sorts_after", "two", lambda c: c["report"]["continuations"][0].update(
        resolution_sha256="r000z"), False),
    ("resolution_sha_unknown_both", "two", lambda c: (c["resolution_sha256"].update({"000": None}),
                                                      c["report"]["continuations"][0].update(resolution_sha256=None)),
     False),
    ("report_driver_sorts_after", "two", lambda c: c["report"].update(driver_sha256="z" * 64), False),
    ("report_module_sorts_after", "two", lambda c: c["report"].update(timeout_policy={"sha256": "z" * 64}), False),
    ("report_inventory_sorts_after", "two", lambda c: c["report"].update(inventory_sha256="z" * 64), False),
    ("report_manifest_sorts_after", "two", lambda c: c["report"].update(manifest={"sha256": "z" * 64}), False),
    ("report_stage_b_sorts_after", "two", lambda c: c["report"].update(go_stage={"sha256": "z" * 64}), False),
    ("report_hashes_unknown_both", "two", lambda c: (c["report"].update(driver_sha256=None),
                                                     c["current"].update(driver_sha256=None)), False),
    ("report_identity_missing", "two", lambda c: c["report"].pop("identity"), False),
    ("report_identity_not_record_both", "two", lambda c: (c["report"].update(identity="x"),
                                                          c["current"].update(identity="x")), False),
    ("cont_shas_swapped_first_000", "three", lambda c: _swap_cont_shas(c, "001"), False),
    ("cont_shas_swapped_first_001", "three", lambda c: _swap_cont_shas(c, "000"), False),
    ("adjudication_sha_sorts_after", "two", lambda c: c["report"]["continuations"][0].update(
        adjudication_sha256="b" * 64), False),
    ("adjudication_result_sorts_before", "two", lambda c: c["adjudications"]["000"][0].update(result="accepted"),
     False),
    ("adjudication_result_sorts_after", "two", lambda c: c["adjudications"]["000"][0].update(result="zzz"), False),
    ("adjudication_not_record", "two", lambda c: c["adjudications"].update({"000": (None, "a0" * 32)}), False),
    ("adjudication_job_sorts_after", "two", lambda c: c["adjudications"]["000"][0].update(job_id=FOREIGN), False),
    ("adjudication_pending_prefix", "two", lambda c: c["adjudications"]["000"][0].update(pending_after=IDS[20:23]),
     False),
    ("adjudication_pending_superset", "two", lambda c: c["adjudications"]["000"][0].update(
        pending_after=IDS[20:] + [FOREIGN]), False),
    ("resolution_state_sha_sorts_after", "two", lambda c: c["resolutions"]["000"].update(state_sha256="s000z"),
     False),
    ("resolution_state_sha_sorts_before", "two", lambda c: c["resolutions"]["000"].update(state_sha256="s"), False),
    ("terminal_with_a_bound_empty_next_batch", "terminal1", lambda c: _bound_empty_batch(c, "001"), False),
    ("terminal2_with_a_bound_empty_next_batch", "terminal2", lambda c: _bound_empty_batch(c, "002"), False),
    ("middle_terminal_with_two_later_batches", "terminal2", lambda c: (
        c["adjudications"]["000"][0].update(terminal=True, pending_after=[]), _bound_empty_batch(c, "002")), False),
    ("complete_with_a_bound_empty_next_batch", "flat", lambda c: _bound_empty_batch(c, "001"), False),
    ("complete_end_empty", "two", lambda c: c["report"].update(screening_end={}), False),
    ("complete_end_terminal_kind", "two", lambda c: c["report"].update(screening_end={"kind": "terminal_timeout"}),
     False),
    ("terminal_end_extra_key", "terminal1", lambda c: c["report"]["screening_end"].update(extra=1), False),
    ("completion_for_a_later_killed_id", "two", lambda c: c["report"]["completions"].update(
        {IDS[23]: dict(c["report"]["completions"][IDS[21]])}), False),
    ("completions_not_record", "two", lambda c: c["report"].update(completions=[]), True),
    ("selector_with_completions", "selector", lambda c: c["report"].update(completions={IDS[2]: {"label": "x"}}),
     False),
    ("accounting_score_status_other", "two", lambda c: c["report"]["accounting_v2"].update(
        censored_score_status="not_defined"), False),
    ("accounting_uncompleted_other", "two", lambda c: c["report"]["accounting_v2"].update(uncompleted=[IDS[2]]),
     False),
    ("accounting_bool_for_int", "two", lambda c: c["report"]["accounting_v2"].update(Q=True), False),
    ("screening_label_missing", "two", lambda c: c["report"].pop("screening_label"), False),
    ("final_label_missing", "two", lambda c: c["report"].pop("final_label"), False),
]
CHAIN_R9_BUILDS = dict(CHAIN_BUILDS, empty_sample=_empty_sample_chain)


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,build,mutate,reacc", CHAIN_R9_BAD, ids=[c[0] for c in CHAIN_R9_BAD])
def test_R9_lineage_refuses_one_broken_link_that_only_its_check_can_see(case, build, mutate, reacc, as_json):
    c = CHAIN_R9_BUILDS[build]()
    if mutate is not None:
        mutate(c)
    if reacc:
        _reaccount(c)
    if as_json:
        c = _rt(c)
    assert _cp(c), case


def test_R9_an_import_invalid_kill_names_the_lineage_problem():
    c = _chain()
    _ii_label_killed(c)
    _reaccount(c)
    bad = _cp(_rt(c))
    assert any("import-invalid" in p for p in bad), bad


def test_R9_the_lineage_parameters_are_keyword_only():
    c = _chain()
    with pytest.raises(TypeError):
        _fn("_completion_problems")(IDS[21], c["completion_records"][IDS[21]], {"label": "survived"}, REQ, POOL_SHA)
    assert _fn("_completion_problems")(IDS[21], c["completion_records"][IDS[21]], {"label": "survived"},
                                       required=list(REQ), pool_sha256=POOL_SHA) == []


def test_R9_a_completion_record_alone_decides_kill_or_survive():
    cp = _fn("_completion_problems")
    j = IDS[21]
    kill = _killed_by_c1(j)
    assert cp(j, kill, {"label": "killed"}, required=list(REQ), pool_sha256=POOL_SHA) == []
    assert cp(j, _rt(kill), _rt({"label": "killed"}), required=_rt(REQ), pool_sha256=_rt(POOL_SHA)) == []
    surv = _comp_facts(j)
    assert cp(j, _rt(surv), _rt({"label": "survived"}), required=_rt(REQ), pool_sha256=_rt(POOL_SHA)) == []
    full_kill = _comp_facts(j, attempts=[_comp_att("c1"), _comp_att("c2", "killed")], label="killed")
    assert cp(j, full_kill, {"label": "killed"}, required=list(REQ), pool_sha256=POOL_SHA) == []
    assert cp(j, None, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)
    assert cp(j, {}, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)
    assert cp(j, surv, {"label": "survived"}, required=tuple(REQ), pool_sha256=POOL_SHA)
    assert cp(j, surv, {"label": "survived"}, required=[], pool_sha256=POOL_SHA)
    assert cp(j, surv, {"label": "survived"}, required=list(REQ), pool_sha256=None)


@pytest.mark.parametrize("a,ok", [
    (_comp_att("c1"), True), (_comp_att("c1", "killed"), True),
    (_comp_att("c1", stopped=0), False), (_comp_att("c1", stopped=None), False), (_comp_att("c1", stopped=-1), False),
    (_comp_att("c1", exec_status="a"), False), (_comp_att("c1", exec_status="zz"), False),
    (_comp_att("c1", cleanup_verified=1), False), (_comp_att("c1", cleanup_verified=2), False),
    (_comp_att("c1", guard_status="killed"), False), (_comp_att("c1", "timeout"), False),
    (_comp_att("c1", "error"), False), ("not a record", False), (None, False)])
def test_R9_an_attempt_counts_only_when_guard_clean(a, ok):
    assert _fn("_attempt_clean")(a) is ok
    assert _fn("_attempt_clean")(_rt(a)) is ok


def test_R9_the_batch_and_spec_helpers_return_the_attempted_ids_in_order():
    s = _state("000", IDS, labels={}, timeout_job=JOB)
    probs, att = _fn("_batch_problems")("000", s, JOB)
    assert probs == [] and att == IDS[:20]
    probs, att = _fn("_batch_problems")("000", _rt(s), _rt(JOB))
    assert probs == [] and att == IDS[:20]
    full = _state("001", IDS[20:], labels={})
    assert _fn("_batch_problems")("001", _rt(full), None) == ([], IDS[20:])
    assert _fn("_batch_problems")("001", full, FOREIGN)[1] == []
    assert _fn("_batch_problems")("001", "x", None) == (["batch 001: the state is not a record"], [])
    assert _fn("_spec_problems")("001", _rt(_spec("001", IDS[20:])), _rt(IDS[20:]), _rt("i" * 64)) == []
    assert _fn("_spec_problems")("000", _rt(_spec("000", IDS)), _rt(IDS), "i" * 64) == []
    assert _fn("_spec_problems")("001", _spec("001", IDS[20:]), IDS[20:], None)


# -------------------------------------------------------------------------------------------- R9: accounting
def test_R9_accounting_of_json_parsed_labels():
    sample = _rt(["a", "b", "c", "d", "e", "f"])
    screening = _rt({"a": "killed", "b": "survived", "c": "survived", "d": "timeout", "e": "error"})
    final = _rt({"b": "killed", "c": None})
    acc = _acct(sample, screening, final, quarantined=_rt(["d"]), import_invalid=_rt(["e"]), shards=True)
    assert (acc["K"], acc["S"], acc["T"], acc["P"], acc["Q"], acc["N"], acc["import_invalid"]) == (2, 0, 1, 1, 1, 6, 1)
    assert acc["final_label"] == {"a": "killed", "b": "killed", "c": None, "d": None, "e": None, "f": None}
    assert acc["uncompleted"] == ["c"] and acc["screening_label"] == {"a": "killed", "b": "survived", "c": "survived",
                                                                       "d": "timeout", "e": "error", "f": None}
    acc = _acct(_rt(["a", "b"]), _rt({"a": "survived", "b": "survived"}), _rt({"a": "survived"}), quarantined=[],
                import_invalid=[], shards=True)
    assert (acc["K"], acc["S"], acc["uncompleted"]) == (0, 1, ["b"])
    acc = _acct(_rt(["a"]), _rt({"a": "survived"}), {}, quarantined=[], import_invalid=[], shards=False)
    assert (acc["S"], acc["uncompleted"], acc["final_label"]) == (1, [], {"a": "survived"})


@pytest.mark.parametrize("screening,score,status", [
    ({"a": "killed", "b": "survived"}, 0.5, "defined"), ({"a": "killed"}, 1.0, "defined"),
    ({"a": "survived"}, 0.0, "defined"), ({"a": "killed", "b": "killed", "c": "survived"}, 2 / 3, "defined"),
    ({"a": "timeout"}, None, "not_defined"), ({}, None, "not_defined")])
def test_R9_the_censored_score_on_each_count_boundary(screening, score, status):
    sample = ["a", "b", "c"]
    acc = _acct(sample, screening, {}, quarantined=[], import_invalid=[], shards=False)
    assert acc["censored_score_status"] == status
    assert (acc["censored_score"] is None) if score is None else acc["censored_score"] == pytest.approx(score)
    k = sum(1 for v in screening.values() if v == "killed")
    assert acc["lower_bound"] == pytest.approx(k / 3)


def test_R9_accounting_takes_keywords_only_and_tolerates_missing_maps():
    with pytest.raises(TypeError):
        _fn("accounting")(["a"], {"a": "killed"}, {}, [], [], False)
    acc = _acct(["a"], {"a": "killed"}, None, quarantined=None, import_invalid=None, shards=True)
    assert acc["screening_label"] == {"a": "killed"} and acc["K"] == 1 and acc["Q"] == 0
    acc = _acct(["a"], None, None, quarantined=None, import_invalid=None, shards=True)
    assert acc["screening_label"] == {"a": None} and acc["P"] == 1
    acc = _acct([], {}, {}, quarantined=["x", "x"], import_invalid=["y"], shards=False)
    assert acc["lower_bound"] is None and acc["Q"] == 1 and acc["import_invalid"] == 0


# ----------------------------------------------------------------------- R9: legacy bridge (decision-critical)
def _both_policy(value):
    def f(fa, idn):
        fa["report"]["policy_version"] = value
        idn["policy_version"] = value
    return f


def _sample_everywhere(sample):
    def f(fa, idn):
        idn["sample"] = list(sample)
        fa["report"]["calibration_batch"] = list(sample)
        fa["report"]["plan"]["calibration_batch"] = list(sample)
        fa["plan_sample"] = list(sample)
    return f


def _bf(*path, value):
    def f(fa, idn):
        obj = fa
        for k in path[:-1]:
            obj = obj[k]
        obj[path[-1]] = value
    return f


BRIDGE_R9_BAD = [
    ("config_sorts_before", _bf("report", "config_id", value="a")),
    ("identity_config_not_allowed", lambda fa, idn: (idn.update(config_id="s1_x"),
                                                     fa["report"].update(config_id="s1_x"))),
    ("root_canonical_1", _bf("work_root_canonical", value=1)),
    ("root_canonical_2", _bf("work_root_canonical", value=2)),
    ("root_sorts_before", _bf("work_root", value="A")),
    ("root_sorts_after", _bf("work_root", value="Z")),
    ("root_other", _bf("work_root", value="C:/elsewhere")),
    ("report_root_sorts_before", _bf("report", "work_root", value="A")),
    ("report_root_sorts_after", _bf("report", "work_root", value="Z")),
    ("report_root_other", _bf("report", "work_root", value="C:/other")),
    ("report_root_none", _bf("report", "work_root", value=None)),
    ("report_sha_sorts_after", _bf("sha256", "report", value=HI64)),
    ("state_sha_sorts_after", _bf("sha256", "state", value=HI64)),
    ("batch_spec_sha_sorts_after", _bf("sha256", "batch_spec", value=HI64)),
    ("plan_sha_sorts_after", _bf("sha256", "plan", value=HI64)),
    ("old_go_sha_sorts_after", _bf("sha256", "old_go", value=HI64)),
    ("old_acceptance_sha_sorts_after", _bf("sha256", "old_acceptance", value=HI64)),
    ("identity_hash_not_hex", lambda fa, idn: (idn.update(report_sha256="x"), fa["sha256"].update(report="x"))),
    ("report_state_sha_sorts_after", _bf("report", "screening", "state_sha256", value=HI64)),
    ("report_state_sha_sorts_before", _bf("report", "screening", "state_sha256", value=LO64)),
    ("screening_stopped_zero", _bf("report", "screening", "stopped", value=0)),
    ("screening_stopped_none", _bf("report", "screening", "stopped", value=None)),
    ("screening_pending_none", _bf("report", "screening", "pending", value=None)),
    ("report_stop_false", _bf("report", "stop", value=False)),
    ("report_review_ref_empty", _bf("report", "review_ref", value="")),
    ("policy_both_sorts_before", _both_policy("a3-t15cp2-policy/0")),
    ("policy_both_sorts_after", _both_policy("a3-t15cp2-policy/9")),
    ("policy_both_other", _both_policy("x")),
    ("policy_report_sorts_before", _bf("report", "policy_version", value="a3-t15cp2-policy/0")),
    ("plan_driver_sorts_after", _bf("plan_driver_sha256", value=HI64)),
    ("report_driver_sorts_after", _bf("report", "driver_sha256", value=HI64)),
    ("report_plan_sorts_before", _bf("report", "plan", "sha256", value=LO64)),
    ("report_plan_sorts_after", _bf("report", "plan", "sha256", value=HI64)),
    ("sample_23_everywhere", _sample_everywhere(IDS[:23])),
    ("sample_25_everywhere", _sample_everywhere(IDS + [FOREIGN])),
    ("sample_not_list", lambda fa, idn: idn.update(sample="".join(IDS))),
    ("report_sample_prefix", _bf("report", "calibration_batch", value=IDS[:-1])),
    ("report_sample_superset", _bf("report", "calibration_batch", value=IDS + [FOREIGN])),
    ("plan_sample_superset", _bf("plan_sample", value=IDS + [FOREIGN])),
    ("plan_sample_prefix", _bf("plan_sample", value=IDS[:-1])),
    ("report_plan_sample_reversed", _bf("report", "plan", "calibration_batch", value=IDS[::-1])),
    ("report_plan_sample_superset", _bf("report", "plan", "calibration_batch", value=IDS + [FOREIGN])),
    ("report_plan_sample_prefix", _bf("report", "plan", "calibration_batch", value=IDS[:-1])),
    ("manifest_sha_sorts_after", _bf("manifest_sha256", value=HI64)),
    ("manifest_verified_1", _bf("manifest_verified", value=1)),
    ("manifest_verified_2", _bf("manifest_verified", value=2)),
    ("report_manifest_sorts_before", _bf("report", "manifest", "sha256", value=LO64)),
    ("report_manifest_sorts_after", _bf("report", "manifest", "sha256", value=HI64)),
    ("reports_none", _bf("reports", value=[])),
    ("reports_sorts_after", _bf("reports", value=["report_session-001.json"])),
    ("existing_sorts_after", _bf("existing", value=["resolution.json"])),
    ("existing_sorts_before", _bf("existing", value=["a.json"])),
]


@pytest.mark.parametrize("verifying", [False, True], ids=["create", "verify"])
@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,mutate", BRIDGE_R9_BAD, ids=[c[0] for c in BRIDGE_R9_BAD])
def test_R9_the_legacy_bridge_refuses_one_differing_fact(case, mutate, as_json, verifying):
    fa, idn = _legacy_facts(), _legacy_identity()
    mutate(fa, idn)
    if as_json:
        fa, idn = _rt(fa), _rt(idn)
    assert _fn("bridge_problems")(fa, idn, verifying=verifying), case


def test_R9_the_legacy_bridge_passes_json_round_tripped_and_without_a_report_root():
    assert _fn("bridge_problems")(_rt(_legacy_facts()), _rt(_legacy_identity())) == []
    fa = _legacy_facts()
    fa["report"].pop("work_root")
    assert _fn("bridge_problems")(fa, _legacy_identity()) == []
    fa = _legacy_facts()
    fa["work_root"], fa["report"]["work_root"] = "w/", "W\\"
    assert _fn("bridge_problems")(fa, _legacy_identity()) == [], "roots compare normalized"
    fa = dict(_legacy_facts(), existing=["legacy_bridge.json"])
    assert _fn("bridge_problems")(fa, _legacy_identity(), verifying=True) == []
    assert _fn("bridge_problems")(_rt(fa), _rt(_legacy_identity()), verifying=True) == []
    assert _fn("bridge_problems")(dict(fa, existing=["legacy_bridge.json", "halt_waiver.json"]), _legacy_identity(),
                                  verifying=True)
    assert _fn("bridge_problems")(dict(fa, existing=["legacy_bridge.json", "resolution.json"]), _legacy_identity(),
                                  verifying=True)
    assert _fn("bridge_problems")(None, _legacy_identity()) and _fn("bridge_problems")(_legacy_facts(), None)


def test_R9_the_bridge_record_is_exactly_the_design_grants_and_the_verified_bytes():
    fa, idn = _legacy_facts(), _legacy_identity()
    rec = _fn("bridge_record")(fa, idn, go_ref="GO-1")
    assert rec["grants"] == {"progression_only": True, "cap_eligible": False, "new_result": False}
    assert rec["verified_sha256"] == {"batch_spec": "3" * 64, "old_acceptance": "8" * 64, "old_go": "7" * 64,
                                      "plan": "4" * 64, "report": "1" * 64, "state": "2" * 64}
    assert list(rec["verified_sha256"]) == sorted(rec["verified_sha256"])
    assert rec["schema"] == "s1-t15c-legacy-bridge/1" and rec["kind"] == "legacy_bridge"
    assert rec["sample"] == list(IDS) and rec["report_sha256"] == "1" * 64
    assert _fn("bridge_record")(dict(fa, sha256=None), idn, go_ref="GO-1")["verified_sha256"] == {}
    with pytest.raises(TypeError):
        _fn("bridge_record")(fa, idn, "GO-1")
    with pytest.raises(TypeError):
        _fn("bridge_problems")(fa, idn, ("s1_journal",), True)


def test_R9_bridge_verification_binds_the_named_go_and_the_current_bytes():
    fa, idn = dict(_legacy_facts(), existing=["legacy_bridge.json"]), _legacy_identity()
    rec = _fn("bridge_record")(fa, idn, go_ref="GO-2")
    assert _fn("verify_bridge")(rec, fa, idn, go_ref="GO-2") == []
    assert _fn("verify_bridge")(_rt(rec), _rt(fa), _rt(idn), go_ref=_rt("GO-2")) == []
    assert _fn("verify_bridge")(rec, fa, idn, go_ref="GO-1"), "the record names GO-2, the check GO-1"
    assert _fn("verify_bridge")(_fn("bridge_record")(fa, idn, go_ref="GO-0"), fa, idn, go_ref="GO-1")
    assert _fn("verify_bridge")("not a record", fa, idn, go_ref="GO-2")[-1] == "the bridge record is not a record"
    tampered = copy.deepcopy(rec)
    tampered["grants"]["new_result"] = True
    assert _fn("verify_bridge")(tampered, fa, idn, go_ref="GO-2")
    with pytest.raises(TypeError):
        _fn("verify_bridge")(rec, fa, idn, "GO-2")


# ---------------------------------------------------------------------- R9: retained-halt waiver (decision-critical)
WAIVER_R9_BAD = [
    ("config_sorts_before", _bf("report", "config_id", value="a")),
    ("config_sorts_after", _bf("report", "config_id", value="z")),
    ("identity_config_not_allowed", lambda fa, idn: (idn.update(config_id="s1_x"),
                                                     fa["report"].update(config_id="s1_x"))),
    ("root_canonical_1", _bf("work_root_canonical", value=1)),
    ("root_canonical_2", _bf("work_root_canonical", value=2)),
    ("report_sha_sorts_after", _bf("sha256", "report", value=HI64)),
    ("state_sha_sorts_after", _bf("sha256", "state", value=HI64)),
    ("state_sha_sorts_before", _bf("sha256", "state", value=LO64)),
    ("identity_hash_not_hex", lambda fa, idn: (idn.update(state_sha256="x"), fa["sha256"].update(state="x"))),
    ("state_not_stopped", _bf("state", "stopped", value=False)),
    ("state_stopped_1", _bf("state", "stopped", value=1)),
    ("state_stopped_2", _bf("state", "stopped", value=2)),
    ("reason_job_sorts_after", _bf("state", "stop_reason", value=f"timeout: {FOREIGN}")),
    ("reason_not_timeout", _bf("state", "stop_reason", value=f"cleanup_uncertain: {JOB}")),
    ("report_stop_sorts_after", _bf("report", "stop", "kind", value="zzz")),
    ("report_stop_sorts_before", _bf("report", "stop", "kind", value="policy_halt")),
    ("report_stop_none", _bf("report", "stop", value=None)),
    ("batch_sorts_after", _bf("state", "batch_id", value="001")),
    ("batch_sorts_before", _bf("state", "batch_id", value="")),
    ("counts_pending", lambda fa, idn: fa["state"]["pending"].pop()),
    ("counts_quarantine", lambda fa, idn: fa["state"]["quarantined"].append(IDS[0])),
    ("counts_timeout", lambda fa, idn: fa["state"]["labels"].update({IDS[20]: "timeout"})),
    ("counts_kill", lambda fa, idn: fa["state"]["labels"].update({IDS[2]: "killed"})),
    ("attempt_sorts_before", _bf("attempt_id", value="0" * 32)),
    ("reports_none", _bf("reports", value=[])),
    ("reports_sorts_after", _bf("reports", value=["report_session-001.json"])),
    ("existing_sorts_after", _bf("existing", value=["resolution.json"])),
    ("existing_sorts_before", _bf("existing", value=["a.json"])),
]


@pytest.mark.parametrize("verifying", [False, True], ids=["create", "verify"])
@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,mutate", WAIVER_R9_BAD, ids=[c[0] for c in WAIVER_R9_BAD])
def test_R9_the_waiver_refuses_one_differing_fact(case, mutate, as_json, verifying):
    fa, idn = _halt_facts(), _halt_identity()
    mutate(fa, idn)
    if as_json:
        fa, idn = _rt(fa), _rt(idn)
    assert _fn("waiver_problems")(fa, idn, verifying=verifying), case


def test_R9_the_waiver_passes_json_round_tripped_and_verification_ignores_only_itself():
    assert _fn("waiver_problems")(_rt(_halt_facts()), _rt(_halt_identity())) == []
    fa = dict(_halt_facts(), existing=["halt_waiver.json"])
    assert _fn("waiver_problems")(fa, _halt_identity(), verifying=True) == []
    assert _fn("waiver_problems")(fa, _halt_identity())
    for other in ("a.json", "resolution.json", "batch_001.json"):
        assert _fn("waiver_problems")(dict(fa, existing=["halt_waiver.json", other]), _halt_identity(),
                                      verifying=True), other
    assert _fn("waiver_problems")(None, _halt_identity()) and _fn("waiver_problems")(_halt_facts(), None)
    with pytest.raises(TypeError):
        _fn("waiver_problems")(fa, _halt_identity(), ("s1_locks",), True)


def test_R9_the_waiver_record_is_exactly_the_design_grants_and_the_state_reason():
    fa, idn = _halt_facts(), _halt_identity()
    rec = _fn("waiver_record")(fa, idn, go_ref="GO-1", operator_ref="op-1")
    assert rec["grants"] == {"resolution": False, "survivor_credit": False, "cap_eligible": False,
                             "progression_only": True}
    assert rec["stop_reason"] == f"timeout: {JOB}" and rec["operator_ref"] == "op-1" and rec["go_ref"] == "GO-1"
    assert rec["timeouts_counted"] == 1 and rec["counts"] == {"K": 17, "S": 2, "T": 1, "P": 4, "Q": 1}
    assert rec["codex_rulings"] == ["2d0d63b3", "eb4339a7", "7c574a86", "9f68eb98"] and "go w/ one" in \
        rec["operator_decision"]
    assert _fn("waiver_record")(dict(fa, state=None), idn, go_ref="GO-1", operator_ref="op-1")["stop_reason"] is None
    with pytest.raises(TypeError):
        _fn("waiver_record")(fa, idn, "GO-1", "op-1")


def test_R9_waiver_verification_binds_the_named_go():
    fa, idn = dict(_halt_facts(), existing=["halt_waiver.json"]), _halt_identity()
    rec = _fn("waiver_record")(fa, idn, go_ref="GO-2", operator_ref="op-1")
    assert _fn("verify_waiver")(rec, fa, idn, go_ref="GO-2") == []
    assert _fn("verify_waiver")(_rt(rec), _rt(fa), _rt(idn), go_ref=_rt("GO-2")) == []
    assert _fn("verify_waiver")(rec, fa, idn, go_ref="GO-1"), "the record names GO-2, the check GO-1"
    assert _fn("verify_waiver")(_fn("waiver_record")(fa, idn, go_ref="GO-0", operator_ref="op-1"), fa, idn,
                                go_ref="GO-1")
    assert _fn("verify_waiver")(None, fa, idn, go_ref="GO-2")[-1] == "the waiver record is not a record"
    tampered = copy.deepcopy(rec)
    tampered["grants"]["cap_eligible"] = True
    assert _fn("verify_waiver")(tampered, fa, idn, go_ref="GO-2")
    with pytest.raises(TypeError):
        _fn("verify_waiver")(rec, fa, idn, "GO-2")


# ------------------------------------------------------------------------ R9: acceptance (decision-critical)
def _legacy_case():
    leg = _acc("accepted_legacy_clean", config_id="s1_journal", policy_version="a3-t15cp2-policy/1",
               bridge_path="W/s1_journal/legacy_bridge.json", bridge_sha256="b" * 64,
               report_path="W/s1_journal/report_session-000.json")
    f = _report_facts(path="W/s1_journal/report_session-000.json")
    f["report"].update(policy_version="a3-t15cp2-policy/1", config_id="s1_journal", go_ref=None)
    kw = {"file_config_id": "s1_journal",
          "linked": {"path": "W/s1_journal/legacy_bridge.json", "sha256": "b" * 64, "ok": True}}
    return leg, f, kw


def _halt_case():
    halt = _acc("accepted_retained_halt", config_id="s1_locks", policy_version="a3-t15cp2-policy/1",
                waiver_path="W/s1_locks/halt_waiver.json", waiver_sha256="7" * 64,
                report_path="W/s1_locks/report_session-000.json")
    f = _report_facts(path="W/s1_locks/report_session-000.json")
    f["report"].update(policy_version="a3-t15cp2-policy/1", config_id="s1_locks", go_ref=None,
                       stop={"kind": "timeout"})
    kw = {"file_config_id": "s1_locks",
          "linked": {"path": "W/s1_locks/halt_waiver.json", "sha256": "7" * 64, "ok": True}}
    return halt, f, kw


def _censored_case():
    return _acc(), _report_facts(), {}


def _clean_case():
    f = _report_facts()
    f["report"]["accounting_v2"]["T"] = 0
    return _acc("accepted_clean"), f, {}


ACC_CASES = {"censored": _censored_case, "clean": _clean_case, "legacy": _legacy_case, "halt": _halt_case}


@pytest.mark.parametrize("case", sorted(ACC_CASES))
def test_R9_valid_acceptances_pass_literal_and_json_round_tripped(case):
    r, f, kw = ACC_CASES[case]()
    assert _ack(r, f, **kw) == []
    kw_rt = {k: _rt(v) for k, v in kw.items()}
    assert _ack(_rt(r), _rt(f), **kw_rt) == []
    assert _fn("acceptance_problems")(_rt(r), _rt(f), file_config_id=_rt(r["config_id"]), dir_go_id=_rt("GO-1"),
                                      current_go=_rt("GO-1"), work_root=_rt("W"), linked=_rt(kw.get("linked"))) == []


def _cfg_everywhere(value):
    def f(r, fa, kw):
        r["config_id"] = value
        fa["report"]["config_id"] = value
        kw["file_config_id"] = value
    return f


def _policy_rec_and_report(value):
    def f(r, fa, kw):
        r["policy_version"] = value
        fa["report"]["policy_version"] = value
    return f


def _ak(*path, value):
    """Set a path in the record ('r'), the facts ('f') or the keyword arguments ('kw')."""
    def f(r, fa, kw):
        obj = {"r": r, "f": fa, "kw": kw}[path[0]]
        for k in path[1:-1]:
            obj = obj[k]
        obj[path[-1]] = value
    return f


# (case, valid base case, mutation)
ACC_R9_BAD = [
    ("reviewer_sorts_after", "censored", _ak("r", "reviewer", value="zz")),
    ("reviewer_sorts_before", "censored", _ak("r", "reviewer", value="a")),
    ("schema_sorts_before", "censored", _ak("r", "schema", value="s1-t15c-acceptance/0")),
    ("config_sorts_after_file", "censored", lambda r, fa, kw: (r.update(config_id="s1_z"),
                                                              fa["report"].update(config_id="s1_z"))),
    ("config_sorts_before_file", "censored", lambda r, fa, kw: (r.update(config_id="s1_a"),
                                                               fa["report"].update(config_id="s1_a"))),
    ("go_record_sorts_before", "censored", _ak("r", "go_ref", value="GO-0")),
    ("go_record_and_dir_sort_before_current", "censored", lambda r, fa, kw: (
        r.update(go_ref="GO-0"), kw.update(dir_go_id="GO-0"))),
    ("go_record_and_dir_sort_after_current", "censored", lambda r, fa, kw: (
        r.update(go_ref="GO-2"), kw.update(dir_go_id="GO-2"))),
    ("go_dir_and_current_sort_after_record", "censored", lambda r, fa, kw: (
        kw.update(dir_go_id="GO-2", current_go="GO-2"), fa["report"].update(go_ref="GO-2"))),
    ("work_root_sorts_after", "censored", _ak("r", "work_root", value="Z")),
    ("work_root_sorts_before", "censored", _ak("r", "work_root", value="A")),
    ("under_root_1", "censored", _ak("f", "under_work_root", value=1)),
    ("under_root_2", "censored", _ak("f", "under_work_root", value=2)),
    ("report_path_sorts_before", "censored", _ak("r", "report_path", value="A/s1_c/report_session-000.json")),
    ("report_path_sorts_after", "censored", _ak("r", "report_path", value="Z/s1_c/report_session-000.json")),
    ("report_sha_sorts_before", "censored", _ak("r", "report_sha256", value=LO64)),
    ("report_sha_sorts_after", "censored", _ak("r", "report_sha256", value=HI64)),
    ("report_sha_both_not_hex", "censored", lambda r, fa, kw: (r.update(report_sha256="x"), fa.update(sha256="x"))),
    ("state_sha_ok_1", "censored", _ak("f", "state_sha256_ok", value=1)),
    ("state_sha_ok_2", "censored", _ak("f", "state_sha256_ok", value=2)),
    ("report_config_sorts_before", "censored", _ak("f", "report", "config_id", value="a")),
    ("report_plan_sorts_after", "censored", _ak("f", "report", "plan", "sha256", value="z" * 64)),
    ("report_driver_sorts_before", "censored", _ak("f", "report", "driver_sha256", value=LO64)),
    ("report_manifest_sorts_after", "censored", _ak("f", "report", "manifest", "sha256", value="z" * 64)),
    ("report_identity_missing_both", "censored", lambda r, fa, kw: (r.update(driver_sha256=None),
                                                                   fa["report"].update(driver_sha256=None))),
    ("facts_report_not_record", "censored", _ak("f", "report", value=None)),
    ("censored_policy_sorts_after", "censored", _policy_rec_and_report("a3-t15cp2-policy/9")),
    ("censored_policy_1", "censored", _policy_rec_and_report("a3-t15cp2-policy/1")),
    ("censored_report_go_sorts_after", "censored", _ak("f", "report", "go_ref", value="GO-2")),
    ("censored_report_go_sorts_before", "censored", _ak("f", "report", "go_ref", value="GO-0")),
    ("censored_T_zero", "censored", _ak("f", "report", "accounting_v2", "T", value=0)),
    ("censored_T_negative", "censored", _ak("f", "report", "accounting_v2", "T", value=-1)),
    ("censored_T_float", "censored", _ak("f", "report", "accounting_v2", "T", value=1.0)),
    ("censored_with_cap", "censored", _ak("f", "report", "cap", value={"derived_cap": 5})),
    ("censored_accounting_missing", "censored", _ak("f", "report", "accounting_v2", value=None)),
    ("clean_T_negative", "clean", _ak("f", "report", "accounting_v2", "T", value=-1)),
    ("clean_T_three", "clean", _ak("f", "report", "accounting_v2", "T", value=3)),
    ("clean_T_bool", "clean", _ak("f", "report", "accounting_v2", "T", value=False)),
    ("clean_stopped", "clean", _ak("f", "report", "stop", value={"kind": "timeout"})),
    ("clean_policy_1", "clean", _policy_rec_and_report("a3-t15cp2-policy/1")),
    ("legacy_other_config", "legacy", _cfg_everywhere("s1_x")),
    ("legacy_stopped", "legacy", _ak("f", "report", "stop", value={"kind": "timeout"})),
    ("legacy_policy_sorts_before", "legacy", _policy_rec_and_report("a3-t15cp2-policy/0")),
    ("legacy_policy_2", "legacy", _policy_rec_and_report("a3-t15cp2-policy/2")),
    ("legacy_link_not_ok", "legacy", _ak("kw", "linked", "ok", value=1)),
    ("legacy_link_missing", "legacy", lambda r, fa, kw: kw.pop("linked")),
    ("legacy_link_path_sorts_before", "legacy", _ak("kw", "linked", "path", value="A/legacy_bridge.json")),
    ("legacy_link_path_sorts_after", "legacy", _ak("kw", "linked", "path", value="Z/legacy_bridge.json")),
    ("legacy_link_sha_sorts_after", "legacy", _ak("kw", "linked", "sha256", value=HI64)),
    ("legacy_link_sha_sorts_before", "legacy", _ak("kw", "linked", "sha256", value=LO64)),
    ("legacy_link_sha_both_not_hex", "legacy", lambda r, fa, kw: (r.update(bridge_sha256="x"),
                                                                 kw["linked"].update(sha256="x"))),
    ("legacy_names_a_waiver", "legacy", lambda r, fa, kw: (r.pop("bridge_path"), r.pop("bridge_sha256"),
                                                           r.update(waiver_path="x", waiver_sha256="7" * 64))),
    ("halt_other_config", "halt", _cfg_everywhere("s1_x")),
    ("halt_stop_sorts_before", "halt", _ak("f", "report", "stop", "kind", value="policy_halt")),
    ("halt_stop_sorts_after", "halt", _ak("f", "report", "stop", "kind", value="zzz")),
    ("halt_not_stopped", "halt", _ak("f", "report", "stop", value=None)),
    ("halt_link_not_ok", "halt", _ak("kw", "linked", "ok", value=2)),
    ("halt_link_path_other", "halt", _ak("kw", "linked", "path", value="W/s1_locks/other.json")),
    ("halt_link_sha_sorts_after", "halt", _ak("kw", "linked", "sha256", value=HI64)),
    ("halt_disposition_for_a_clean_report", "censored", lambda r, fa, kw: r.update(
        disposition="accepted_retained_halt", config_id="s1_c")),
]


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,base,mutate", ACC_R9_BAD, ids=[c[0] for c in ACC_R9_BAD])
def test_R9_an_acceptance_refuses_one_differing_field(case, base, mutate, as_json):
    r, f, kw = ACC_CASES[base]()
    mutate(r, f, kw)
    if as_json:
        r, f, kw = _rt(r), _rt(f), {k: _rt(v) for k, v in kw.items()}
    assert _ack(r, f, **kw), case


def test_R9_acceptance_parameters_are_keyword_only_and_a_non_record_refuses():
    r, f, _ = _censored_case()
    with pytest.raises(TypeError):
        _fn("acceptance_problems")(r, f, "s1_c", "GO-1", "GO-1", "W")
    assert _ack("x", f) == ["the acceptance is not a record"]
    assert _fn("acceptance_problems")(r, None, file_config_id="s1_c", dir_go_id="GO-1", current_go="GO-1",
                                      work_root="W")


# --------------------------------------------------------------------------------------- R9: write-once IO
def test_R9_write_once_writes_canonical_indent_1_sorted_json_and_returns_its_sha(tmp_path):
    import hashlib
    p = tmp_path / "sub" / "rec.json"
    sha = _fn("write_once")(p, {"b": 1, "a": [2, {"d": None, "c": True}]})
    want = '{\n "a": [\n  2,\n  {\n   "c": true,\n   "d": null\n  }\n ],\n "b": 1\n}'
    assert p.read_bytes() == want.encode("utf-8")
    assert sha == hashlib.sha256(want.encode("utf-8")).hexdigest() == _fn("sha256_file")(p)
    assert _fn("read_strict")(p) == {"b": 1, "a": [2, {"d": None, "c": True}]}
    with pytest.raises(FileExistsError):
        _fn("write_once")(p, {"x": 1})
    assert p.read_bytes() == want.encode("utf-8"), "write-once: the first bytes stay"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_R9_write_once_refuses_a_non_finite_number_before_the_file_exists(tmp_path, bad):
    p = tmp_path / "rec.json"
    with pytest.raises(ValueError):
        _fn("write_once")(p, {"x": bad})
    assert not p.exists()


# ---------------------------------------------------------------------- R9: the recorded reasons (halt evidence)
# The A-check 'why' texts are written into the durable adjudication record and the lineage / gate problems into the
# refusal (_refuse) of the driver: they are the operator's halt evidence. A refusal for the RIGHT reason is part of
# the contract, so these cases pin the exact reason (written from the design text of each check), not only that some
# check refused.
def _why(ev, check):
    return _fn("admit")(ev)["checks"][check]["why"]


def _ev_with(*changes):
    ev = evidence()
    for path, value in changes:
        _set(ev, path, value)
    return ev


def _ev_ledger(led):
    ev = evidence()
    ev["ledger"] = led
    return ev


WHY_R9 = [
    ("deadline_flag_last", lambda: _why(_ev_with((f"{G}.argv", ["--target", "s1_x", "--deadline"])), "A3"),
     "the --deadline value is not a finite number"),
    ("deadline_flag_only", lambda: _why(_ev_with((f"{G}.argv", ["--deadline"])), "A3"),
     "the --deadline value is not a finite number"),
    ("deadline_value_not_str", lambda: _why(_ev_with((f"{G}.argv", ["--deadline", 240])), "A3"),
     "the --deadline value is not a finite number"),
    ("deadline_flag_missing", lambda: _why(_ev_with((f"{G}.argv", ["--target", "s1_x"])), "A3"),
     "no single --deadline in argv"),
    ("elapsed_below", lambda: _why(_ev_with((f"{G}.elapsed_s", 239.999)), "A3"),
     "elapsed 239.999 outside [240.0, 285.0]"),
    ("elapsed_above", lambda: _why(_ev_with((f"{G}.elapsed_s", 300)), "A3"), "elapsed 300 outside [240.0, 285.0]"),
    ("guard_survivors_not_list", lambda: _why(_ev_with((f"{G}.cleanup.survivors", None)), "A3"),
     "guard survivors / unheld members"),
    ("guard_unheld_not_list", lambda: _why(_ev_with((f"{G}.cleanup.unheld_members", None)), "A3"),
     "guard survivors / unheld members"),
    ("guard_cleanup_not_record", lambda: _why(_ev_with((f"{G}.cleanup", None)), "A3"), "guard cleanup is not a record"),
    ("exec_cleanup_not_record", lambda: _why(_ev_with((f"{X}.cleanup", None)), "A4"),
     "cr_exec_run.json is not a record"),
    ("exec_not_record", lambda: _why(_ev_with((X, None)), "A4"), "cr_exec_run.json is not a record"),
    ("exec_survivors_not_list", lambda: _why(_ev_with((f"{X}.cleanup.survivors", None)), "A4"), "exec survivors"),
    ("classification_no_item", lambda: _why(_ev_with((f"{C}.items", [])), "A5"),
     "classification.json does not hold exactly one item"),
    ("drift_not_list", lambda: _why(_ev_with(("binding_drift", None)), "A6"), "binding drift None"),
    ("pins_not_list", lambda: _why(_ev_with(("pin_problems", None)), "A6"), "plan pins: None"),
    ("diagnosis_halts_not_list", lambda: _why(_ev_with(("diagnosis_halts", None)), "A7"),
     "diagnosis halt records None"),
    ("ledger_uncertain", lambda: _why(_ev_ledger({"uncertain": "fork", "used": 0, "admitted_by_config": {}}), "A8"),
     "event count uncertain: fork"),
    ("ledger_not_record", lambda: _why(_ev_ledger(None), "A8"), "event count uncertain: None"),
    ("ledger_exhausted", lambda: _why(_ev_ledger({"uncertain": None, "keyless": 0, "used": 4,
                                                  "admitted_by_config": {}}), "A8"), "budget: 4 events, {}"),
    ("ledger_config_exhausted", lambda: _why(_ev_ledger({"uncertain": None, "keyless": 0, "used": 1,
                                                         "admitted_by_config": {CFG: 2}}), "A8"),
     "budget: 1 events, {'s1_x/a': 2}"),
    ("no_earlier_admission", lambda: _why(_earlier(_cont_evidence(), []), "A7"),
     "earlier batch 000 is not an admitted timeout"),
    ("earlier_admission_other", lambda: _why(_earlier(_cont_evidence(), [IDS[0]]), "A7"),
     "earlier batch 000 is not an admitted timeout"),
    ("pending_done_id", lambda: _why(_pending_done(evidence()), "A1"), f"pending {IDS[3]} has an attempt record"),
    ("pending_done_id_label_only", lambda: _why(_pending_done(evidence(), True), "A1"),
     f"pending {IDS[3]} has an attempt record"),
    ("not_stopped", lambda: _why(_ev_with((f"{ST}.stopped", False)), "A1"), "the batch did not stop"),
    ("results_alone", lambda: _why(_ev_with((f"{ST}.results.{JOB}.session_sha256", "0" * 64)), "A2"),
     "the state result is not the policy_result.json raw record"),
    ("five_field_echo", lambda: _why(_paired_type(evidence()), "A2"),
     "the state result cleanup_verified differs from policy_result.json"),
]


def _earlier(ev, names):
    ev["earlier_admitted"] = list(names)
    ev["quarantine"] = sorted(list(names) + [IDS[22]])
    return ev


def _pending_done(ev, drop_result=False):
    """A DONE id (labelled killed) also listed as pending: it has an attempt record although pending."""
    s = ev["states"]["000"]
    s["pending"].append(IDS[3])
    ev["job_dirs"].remove(IDS[3])
    if drop_result:
        s["results"].pop(IDS[3])
    return ev


def _paired_type(ev):
    """The state result says cleanup_verified 1 and policy_result.json True: equal values of another type."""
    ev["states"]["000"]["results"][JOB]["cleanup_verified"] = 1
    return ev


@pytest.mark.parametrize("case,fn,want", WHY_R9, ids=[c[0] for c in WHY_R9])
def test_R9_each_refusal_records_the_reason_of_its_own_check(case, fn, want):
    assert fn() == want, case


def test_R9_the_import_invalid_reason_names_the_first_three_problems():
    ev = _ii_evidence()
    ev["eligible"] = []
    ev["import_invalid"][II]["disposition_path_ok"] = False
    ev["import_invalid"][II]["spec"]["path_ok"] = False
    ev["import_invalid"][II]["diagnosis_halt"] = True
    res, facts = ev["states"]["000"]["results"][II], ev["import_invalid"][II]
    bad = _fn("import_invalid_problems")(II, res, facts, eligible=[], plan_sha256=PLAN_SHA, probe_sha256=PROBE_SHA)
    assert len(bad) == 4
    assert _why(ev, "A1") == f"done item {II}: the import-invalid diagnosis lineage does not verify: {bad[:3]}"


def test_R9_the_ledger_names_the_forked_batch():
    fork = [_src("adjudication", ["s1_a", "001", "1" * 32, "2" * 32], "admitted"),
            _src("adjudication", ["s1_a", "001", "3" * 32, "4" * 32], "refused")]
    assert _fn("event_ledger")(fork)["uncertain"] == "fork: 2 adjudications for config s1_a batch 001"
    led = _fn("event_ledger")([{"source": "nope"}, {"source": "waiver"}])
    assert led["uncertain"] == "unknown ledger source kind 'nope'", "the FIRST reason is kept"
    led = _fn("event_ledger")([_src("waiver", GOOD_KEY, "w", count=2), _src("interrupted", GOOD_KEY, "")])
    assert led["uncertain"] == "waiver timeouts_counted 2 is not exactly 1"
    assert led["used"] == 0 and led["events"] == [], "no event is counted from a refused source"


@pytest.mark.parametrize("srcs,keyless,used", [
    ([_adj("s1_a", "000", None, None, "refused")], 1, 1),
    ([{"source": "interrupted", "key": ["s1_b", "000", "5" * 32, None], "disposition": "interrupted"}], 1, 1),
    ([{"source": "interrupted", "key": ["s1_b", "000", "5" * 32, "x"], "disposition": "interrupted"}], 0, 0),
    ([{"source": "interrupted", "key": "x", "disposition": "interrupted"}], 0, 0),
    ([{"source": "interrupted", "key": 5, "disposition": "interrupted"}], 0, 0),
    ([_adj("s1_a", "000", None, None, "refused"), _src("waiver", GOOD_KEY, "w")], 1, 2),
    ([_src("waiver", GOOD_KEY, "w"), _adj("s1_a", "000", None, None, "refused"),
      _adj("s1_c", "000", None, None, "refused")], 2, 3),
])
def test_R9_the_keyless_diagnostic_counts_only_missing_identities(srcs, keyless, used):
    led = _fn("event_ledger")(srcs)
    assert led["uncertain"] is not None and led["keyless"] == keyless and led["used"] == used, led
    led = _fn("event_ledger")(_rt(srcs))
    assert led["keyless"] == keyless and led["used"] == used


def test_R9_a_refused_source_never_stops_the_count_of_the_others():
    """Every source after a refused one is still read: its identity still counts (diagnostic used)."""
    for bad in ({"source": "nope"}, "x", {"source": "adjudication", "key": GOOD_KEY, "disposition": ""},
                _src("waiver", GOOD_KEY, "w", count=2), _src("interrupted", ["s1_a", "000", None, None], "i")):
        led = _fn("event_ledger")([bad, _src("adjudication", ["s1_b", "000", "1" * 32, "2" * 32], "admitted")])
        assert led["uncertain"] is not None and ["s1_b", "000", "1" * 32, "2" * 32] in led["events"], bad
        assert led["admitted_by_config"] == {"s1_b": 1}, bad


def test_R9_lineage_reasons_name_the_broken_link():
    c = _chain()
    c["report"]["completions"][IDS[0]] = dict(c["report"]["completions"][IDS[21]])
    assert f"completion of {[IDS[0]]}: the report's completions are not exactly the screening survivors" in _cp(c)
    c = _chain()
    c["report"]["completions"].pop(IDS[21])
    assert f"completion of {[IDS[21]]}: the report's completions are not exactly the screening survivors" in _cp(c)
    c = _chain()
    c["states"]["001"]["batch"] = IDS[21:] + [IDS[20]]
    assert "batch 001 is not exactly the earlier pending_after" in _cp(c)
    c = _chain()
    _drop_batch(c, "001")
    assert "batch 000: resolved with pending work and no next batch (a crash)" in _cp(c)
    c = _chain3()
    c["adjudications"]["000"][0]["result"] = "refused"
    c["adjudications"]["001"][0]["job_id"] = FOREIGN
    bad = _cp(c)
    assert "batch 000: the adjudication is not an admission" in bad
    assert f"batch 001: the adjudication admits {FOREIGN}, not the batch's timeout" in bad, "later batches still read"
    c = _empty_sample_chain()
    c["sample"] = list(IDS)
    c["report"]["calibration_batch"] = list(IDS)
    assert f"24 sample ids never attempted (no complete accounting): {IDS[:4]}" in _cp(c)
    c = _chain()
    c["states"]["001"]["labels"][IDS[3]] = "killed"
    c["states"]["001"]["results"][IDS[3]] = {"label": "killed"}
    assert f"{IDS[3]} attempted in batch 000 and 001" in _cp(c)
    c = _chain()
    c["report"]["screening_end"] = {}
    assert "screening_end {} is not complete" in _cp(c)
    c = _chain(terminal=True)
    c["report"]["screening_end"] = {"kind": "complete"}
    assert "screening_end does not name the terminal adjudication" in _cp(c)


def test_R9_completion_reasons_name_the_broken_link():
    cp = _fn("_completion_problems")
    j = IDS[21]
    w = f"completion of {j}"
    f = _comp_facts(j)
    f["record"]["refused"] = None
    assert f"{w}: refused or pending shards" in cp(j, f, {"label": "survived"}, required=list(REQ),
                                                     pool_sha256=POOL_SHA)
    f = _comp_facts(j)
    f["record"]["pending_shards"] = None
    assert f"{w}: refused or pending shards" in cp(j, f, {"label": "survived"}, required=list(REQ),
                                                     pool_sha256=POOL_SHA)
    f = _comp_facts(j)
    f["record"]["not_run"] = None
    assert f"{w}: a survivor ran every shard (not_run must be empty)" in cp(
        j, f, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)
    f = _comp_facts(j)
    f["record"]["attempts"] = []
    assert cp(j, f, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)[-1] == f"{w}: no attempts"
    f = _comp_facts(j)
    f["record"]["attempts"] = "c1"
    assert cp(j, f, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)[-1] == f"{w}: no attempts"
    f = _comp_facts(j)
    f["record"]["attempts"] = [_comp_att("c1"), "c2"]
    assert cp(j, f, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA)[-1] == f"{w}: no attempts"
    f = _comp_facts(j)
    assert cp(j, f, {"label": "survived"}, required="c1c2", pool_sha256=POOL_SHA)[0] == \
        f"{w}: the record's shards {list(REQ)} are not the module's full shard set"
    assert cp(j, "x", {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA) == \
        [f"survivors without a completion record: [{j!r}] ({w})"]
    assert cp(j, {"path_ok": True}, {"label": "survived"}, required=list(REQ), pool_sha256=POOL_SHA) == \
        [f"{w}: the record is not the single contained record whose bytes the report binds"]


def test_R9_batch_reasons_name_the_broken_field():
    bp = _fn("_batch_problems")
    s = _state("001", IDS[20:], labels={})
    s["labels"] = None
    assert bp("001", s, None) == (["batch 001: labels / results are not records"], [])
    s = _state("001", IDS[20:], labels={})
    s["results"] = []
    assert bp("001", s, None) == (["batch 001: labels / results are not records"], [])
    s = _state("001", IDS[20:], labels={})
    s["pending"] = None
    assert bp("001", s, None) == (["batch 001: pending is not a duplicate-free list of job ids"], [])
    s = _state("001", IDS[20:], labels={})
    s["labels"].pop(IDS[20])
    probs, _ = bp("001", s, None)
    assert "batch 001: labels / results are not exactly the 4 attempted ids" in probs
    assert f"batch 001: {IDS[20]}'s label is missing or is not its result's" in probs
    s = _state("001", IDS[20:], labels={})
    s["results"][IDS[21]] = "killed"
    probs, _ = bp("001", s, None)
    assert probs == [f"batch 001: {IDS[21]}'s label is missing or is not its result's"]
    s = _state("001", IDS[20:], labels={})
    s["labels"][IDS[21]] = s["results"][IDS[21]]["label"] = "error"
    probs, _ = bp("001", s, None)
    assert probs == [f"batch 001: done item {IDS[21]} has label 'error' (not a kill, a survivor or an import-invalid)"]
    s["results"][IDS[21]]["driver_disposition"] = "import-invalid-candidate"
    assert bp("001", s, None) == ([], IDS[20:]), "an import-invalid done item is a done item (lineage checked apart)"
    s["labels"][IDS[21]] = s["results"][IDS[21]]["label"] = "errorx"
    assert bp("001", s, None)[0] == [
        f"batch 001: done item {IDS[21]} has label 'errorx' (not a kill, a survivor or an import-invalid)"]
    s["labels"][IDS[21]] = s["results"][IDS[21]]["label"] = "a"
    assert bp("001", s, None)[0] == [
        f"batch 001: done item {IDS[21]} has label 'a' (not a kill, a survivor or an import-invalid)"]
    s = _state("001", IDS[20:], labels={})
    s["labels"][IDS[21]] = s["results"][IDS[21]]["label"] = "error"
    s["results"][IDS[21]]["driver_disposition"] = "import-invalid-candidatf"
    assert bp("001", s, None)[0], "a disposition sorting after the import-invalid one is no disposition"
    s["results"][IDS[21]]["driver_disposition"] = "import-invalid-candidat"
    assert bp("001", s, None)[0], "a disposition sorting before the import-invalid one is no disposition"
    s = _state("001", IDS[20:], labels={})
    s["labels"]["0" * 32] = "killed"
    assert bp("001", s, None)[0] == ["batch 001: labels / results are not exactly the 4 attempted ids"]
    s = _state("001", IDS[20:], labels={})
    s["results"]["0" * 32] = {"label": "killed"}
    assert bp("001", s, None)[0] == ["batch 001: labels / results are not exactly the 4 attempted ids"]
    s = _state("001", IDS[20:], labels={})
    s["stopped"] = None
    assert bp("001", s, None)[0] == ["batch 001: a complete batch must be stopped False with no stop_reason"]


def test_R9_spec_reasons_name_the_broken_field():
    sp = _fn("_spec_problems")
    assert sp("001", dict(_spec("001", IDS[20:]), extra=1), IDS[20:], "i" * 64) == [
        "batch 001: the batch spec is not a parsed manifest with exactly the keys "
        "['batch_index', 'inventory_sha256', 'items', 'policy_version', 'schema', 'timeout_policy']"]
    s = _spec("001", IDS[20:])
    s.pop("items")
    assert sp("001", s, IDS[20:], "i" * 64)[0].startswith("batch 001: the batch spec is not a parsed manifest")


def test_R9_stage_gate_reasons_name_the_broken_field():
    bad = _gsp(dict(_go("A"), extra=1), "A", "bridge-legacy", _cur("A"))
    assert bad == [f"GO stage keys {sorted(dict(_go('A'), extra=1))} are not {sorted(_fn('GO_KEYS'))}"]
    rec = _go("A")
    rec.pop("reviewer_decision_ref")
    assert _gsp(rec, "A", "bridge-legacy", _cur("A"))[0].startswith("GO stage keys ")
    rec = dict(_go("A"), roots=dict(ROOTS, other="C:/x"))
    assert _gsp(rec, "A", "bridge-legacy", _cur("A")) == [
        f"the GO binds other canonical roots {rec['roots']} (current {ROOTS})"]
    assert _gsp(_go("A", operations=["bridge-legacy", "session"]), "A", "session", _cur("A")) == [
        "stage A allows exactly the operations ['bridge-legacy', 'waive-halt']",
        "stage A does not authorize session", "stage A does not authorize session for 's1_journal'"]
    assert _gsp(_go("A"), "A", "waive-halt", _cur("A")) == ["stage A does not authorize waive-halt for 's1_journal'"]
    assert _gsp(_go("B"), "B", "session", _cur("B", config="s1_e")) == [
        "stage B does not authorize a session of 's1_e' (allowlist ['s1_c', 's1_d'])"]
    assert _gsp(dict(_go("A"), stage="B"), "A", "bridge-legacy", _cur("A")) == ["the record is stage 'B', not stage A"]


def test_R9_acceptance_reasons_name_the_linked_record():
    leg, f, kw = _legacy_case()
    assert _ack(leg, f, **dict(kw, linked=dict(kw["linked"], ok=False))) == ["the bridge does not pass or is not the "
                                                                              "one named"]
    halt, fh, kwh = _halt_case()
    assert _ack(halt, fh, **dict(kwh, linked=dict(kwh["linked"], ok=False))) == ["the waiver does not pass or is not "
                                                                                 "the one named"]


def test_R9_bridge_reasons_name_the_broken_fact():
    fa = _legacy_facts()
    fa["report"]["screening"]["pending"] = None
    assert _fn("bridge_problems")(fa, _legacy_identity()) == ["the report is not a clean stop-None session"]
    fa = _legacy_facts()
    fa["report"]["screening"]["pending"] = ["x"]
    assert _fn("bridge_problems")(fa, _legacy_identity()) == ["the report is not a clean stop-None session"]


# ------------------------------------------------------------------ R9: second screen (remaining targeted gaps)
def _rename_batch(c, old, new):
    s = c["states"].pop(old)
    s["batch_id"] = new
    c["states"][new] = s
    sp = c["batch_specs"].pop(old)
    sp["batch_index"] = int(new)
    c["batch_specs"][new] = sp
    c["report"]["screening_batches"][new] = c["report"]["screening_batches"].pop(old)
    c["state_sha256"][new] = c["state_sha256"].pop(old)


def _list_links(c):
    """Adjudications / resolutions given as lists naming one batch twice, with two continuation entries for it."""
    c["adjudications"] = ["009", "009"]
    c["resolutions"] = ["009", "009"]
    c["report"]["continuations"] = [{"batch_id": "009", "resolution_sha256": "r009"},
                                    {"batch_id": "009", "resolution_sha256": "r009"}]
    c["resolution_sha256"] = {"009": "r009"}


CHAIN_R9_MORE = [
    ("state_000_names_a_later_batch", lambda: _chain(), lambda c: c["states"]["000"].update(batch_id="001")),
    ("batch_001_named_0005", lambda: _chain(), lambda c: _rename_batch(c, "001", "0005")),
    ("duplicate_continuation_links", lambda: _flat(), _list_links),
    ("next_batch_a_prefix_of_pending_after", lambda: _multi_chain(
        [(IDS, JOB, {IDS[2]: "survived"}), ([IDS[20]], IDS[20], {}), (IDS[21:], None, {IDS[21]: "survived"})]), None),
    ("next_batch_reversed", lambda: _multi_chain(
        [(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:][::-1], None, {IDS[21]: "survived"})]), None),
]


@pytest.mark.parametrize("as_json", [False, True], ids=["literal", "json"])
@pytest.mark.parametrize("case,build,mutate", CHAIN_R9_MORE, ids=[c[0] for c in CHAIN_R9_MORE])
def test_R9_lineage_refuses_an_ordering_or_naming_difference(case, build, mutate, as_json):
    c = build()
    if mutate is not None:
        mutate(c)
    assert _cp(_rt(c) if as_json else c), case


def test_R9_stage_A_configs_with_an_extra_operation_are_refused_even_when_the_driver_agrees():
    cfgs = dict(A_CONFIGS, session=["s1_c"])
    assert _gsp(_go("A", configs=copy.deepcopy(cfgs)), "A", "bridge-legacy", _cur("A", configs=copy.deepcopy(cfgs)))
    assert _gsp(_go("A", configs=copy.deepcopy(cfgs)), "A", None, _cur("A", configs=copy.deepcopy(cfgs)))


# ------------------------------------------------------- R9: fail-closed boundaries (never raise, never refuse more)
# A check that RAISES where it should return a refusal changes the driver contract (cr_calibrate: admit / the event
# ledger run inside the session's catch-all, so a raise loses the write-once refusal record; the gates propagate to
# the CLI). A check that refuses a VALID record halts the campaign. Both are pinned here.
def test_R9_same_compares_canonical_json_and_never_raises():
    same = _fn("_same")
    assert same({"a": [1, "x"], "b": None}, {"b": None, "a": [1, "x"]}) is True
    assert same(True, 1) is False and same(1, 1.0) is False and same([1], (1,)) is True
    assert same({"a": {1, 2}}, {"a": {1, 2}}) is False, "a non-JSON value (TypeError) is never equal"
    assert same(object(), object()) is False
    assert same(float("nan"), float("nan")) is False, "a non-finite number (ValueError) is never equal"
    assert same({"x": float("inf")}, {"x": float("inf")}) is False
    loop = []
    loop.append(loop)
    assert same(loop, loop) is False, "a circular record (ValueError) is never equal"


def test_R9_admission_never_raises_on_a_malformed_snapshot():
    for mutate in (lambda ev: ev["states"].update({"000": ["not", "a", "record"]}),
                   lambda ev: ev["states"].update({"000": "x"}),
                   lambda ev: ev["states"].update({"001": ["x"]}),
                   lambda ev: ev.update(states=["000"]),
                   lambda ev: ev["job"].update(classification={"items": "x"}),
                   lambda ev: ev["job"].update(classification={"items": [{"raw": None}]}),
                   lambda ev: ev.update(job_dirs=5)):
        ev = evidence()
        mutate(ev)
        rec = _fn("admit")(ev)
        assert rec["result"] == "refused" and rec["disposition"] is None and rec["terminal"] is False
    assert _fn("admit")("not a record")["result"] == "refused"


def test_R9_the_lineage_helpers_never_raise_on_malformed_facts():
    res, facts = _ii()
    for bad in (dict(facts, spec="x"), dict(facts, records={"control": {"path_ok": True, "sha256": "7" * 64,
                                                                         "body": 5}}),
                dict(facts, policy_result={"diagnosis": "x"}), dict(facts, disposition={"canonical": 1, "plan": 5})):
        out = _iip(res, bad)
        assert out and any(p.startswith(("malformed import-invalid facts: ", "the ")) for p in out), out
    out = _iip(res, dict(facts, spec="x"))
    assert any(p.startswith("malformed import-invalid facts: AttributeError") for p in out), out
    c = _chain()
    c["states"]["001"] = 5
    out = _cp(c)
    assert out and isinstance(out, list)
    c = _chain()
    c["report"]["continuations"] = [5]
    out = _cp(c)
    assert any(p.startswith("malformed chain: AttributeError") for p in out), out
    out = _ack(_acc(disposition=["accepted_clean"]))
    assert any(p.startswith("malformed acceptance facts: TypeError") for p in out), out
    for f in (_report_facts(report={"accounting_v2": {"T": None}}),):
        assert _ack(_acc(), f)


def test_R9_lineage_names_its_early_returns():
    c = _empty_sample_chain()
    assert _cp(c)[-1] == "the frozen sample is not a non-empty duplicate-free list of job ids"
    c = _chain()
    c["states"]["003"] = c["states"].pop("001")
    assert _cp(c)[-1] == "batch states ['000', '003'] are not contiguous from 000"
    c = _chain()
    c["report"]["continuations"] = "x"
    assert _cp(c)[-1] == "no continuations list"
    c = _chain()
    c["report"]["continuations"] = None
    assert _cp(c)[-1] == "no continuations list"


@pytest.mark.parametrize("argv", [["--target", "s1_x", "--deadline", "240"], ["x", "--deadline", "240"],
                                  ["--deadline", "240"], ["-p", "a", "-p", "b", "--deadline", "240", "t.py"],
                                  ["a", "b", "c", "--deadline", "240", "d"], ["--deadline", "240.0"]])
def test_R9_the_deadline_is_read_wherever_the_flag_stands(argv):
    ev = evidence()
    ev["job"]["guard"]["argv"] = list(argv)
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted", (argv, rec["checks"]["A3"])
    rec = _fn("admit")(_rt(ev))
    assert rec["result"] == "admitted", (argv, rec["checks"]["A3"])


def test_R9_the_guard_deadline_compares_by_value_and_any_budget_gets_its_window():
    ev = evidence()
    ev["job"]["guard"]["deadline_s"] = 240.0
    assert _fn("admit")(ev)["result"] == "admitted"
    ev = evidence()
    ev["guard_deadline_s"] = 10_000_000
    ev["job"]["guard"].update(argv=["--deadline", "10000000"], deadline_s=10_000_000, elapsed_s=10_000_001.5)
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted", rec["checks"]["A3"]
    ev["job"]["guard"]["elapsed_s"] = 10_000_046.0
    assert _fn("admit")(ev)["checks"]["A3"]["why"] == "elapsed 10000046.0 outside [10000000.0, 10000045.0]"


def test_R9_a_done_list_equal_to_the_batch_is_refused_as_the_timed_out_job_being_done():
    ev = evidence()
    ev["states"]["000"]["done"] = list(IDS)
    assert _why(ev, "A1").startswith("attempted and not done: []")


def test_R9_the_five_field_comparison_reports_the_field_before_the_record():
    for v in ("zzz", "a"):
        ev = evidence()
        ev["states"]["000"]["results"][JOB]["label"] = v
        assert _why(ev, "A2") == "the state result label differs from policy_result.json", v


def test_R9_equal_but_separately_parsed_values_are_equal_everywhere():
    """JSON-parsed duplicates, a str-subclass stage name and a module-constant disposition: equality, not identity."""
    src = _src("waiver", GOOD_KEY, "retained_halt")
    led = _fn("event_ledger")(_rt([src, dict(src)]))
    assert led["uncertain"] is None and led["used"] == 1
    led = _fn("event_ledger")([_src("adjudication", GOOD_KEY, "accepted")])
    assert led["admitted_by_config"] == {}, "only the 'admitted' disposition is an admission"
    for stage, action, config in (("A", "bridge-legacy", "s1_journal"), ("B", "session", "s1_c")):
        assert _gsp(_go(stage), _StrSub(stage), action, _cur(stage, config=config)) == [], stage
    c = _ii_chain()
    c["states"]["000"]["results"][II]["driver_disposition"] = _fn("IMPORT_INVALID")
    c["states"]["000"]["results"][II]["policy"]["disposition"] = _fn("IMPORT_INVALID")
    assert _cp(c) == []


def test_R9_stage_B_may_bind_a_bridge_and_a_waiver_for_both_acceptance_configs():
    both = {"s1_journal": "6" * 64, "s1_locks": "7" * 64}
    assert _gsp(_go("B", bridge_sha256=dict(both)), "B", "session", _cur("B", bridge_sha256=dict(both))) == []
    assert _gsp(_go("B", waiver_sha256=dict(both)), "B", "session", _cur("B", waiver_sha256=dict(both))) == []


def test_R9_a_censored_acceptance_holds_for_any_positive_timeout_count():
    for t in (1, 2, 3, 24):
        f = _report_facts()
        f["report"]["accounting_v2"]["T"] = t
        assert _ack(_acc(), f) == [], t


def test_R9_job_id_lists_of_any_length_are_checked_by_value():
    ids = [f"{i:032x}" for i in range(300)]
    assert _fn("_ids_ok")(ids) is True and _fn("_ids_ok")(ids + ids[:1]) is False


def test_R9_write_once_creates_missing_parents_and_writes_into_an_existing_directory(tmp_path):
    p = tmp_path / "a" / "b" / "rec.json"
    _fn("write_once")(p, {"x": 1})
    assert p.read_bytes() == b'{\n "x": 1\n}'
    q = tmp_path / "rec.json"
    _fn("write_once")(q, {"y": [1]})
    assert q.read_bytes() == b'{\n "y": [\n  1\n ]\n}'


# ------------------------------------------------------------- R9: third screen (reasons the first failure names)
WHY_R9_MORE = [
    ("deadline_flag_last_at_odd_index", lambda: _why(_ev_with((f"{G}.argv", ["x", "--deadline"])), "A3"),
     "the --deadline value is not a finite number"),
    ("deadline_value_not_str_at_odd_index", lambda: _why(_ev_with((f"{G}.argv", ["x", "--deadline", 240])), "A3"),
     "the --deadline value is not a finite number"),
    ("current_batch_stopped_on_cleanup", lambda: _why(_ev_with((f"{ST}.stop_reason", f"cleanup_uncertain: {JOB}")),
                                                      "A7"),
     f"batch 000 stopped on cleanup_uncertain: {JOB}"),
    ("current_batch_stopped_on_policy_halt", lambda: _why(_ev_with((f"{ST}.stop_reason", "policy_halt: x")), "A7"),
     "batch 000 stopped on policy_halt: x"),
]


@pytest.mark.parametrize("case,fn,want", WHY_R9_MORE, ids=[c[0] for c in WHY_R9_MORE])
def test_R9_the_first_failing_condition_of_a_check_is_the_one_recorded(case, fn, want):
    assert fn() == want, case


def test_R9_a_missing_attempt_identity_also_fails_the_event_key_check():
    ev = evidence()
    ev["job"]["classification"]["items"][0]["raw"]["guard_attempt"] = None
    rec = _fn("admit")(ev)
    assert {"A2", "A3", "A8"} <= failed(rec) and rec["checks"]["A8"]["why"] == \
        "no valid event key: the count would be uncertain"


def test_R9_lineage_reasons_for_ordering_crash_and_duplicates():
    c = _multi_chain([(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:], IDS[21], {}),
                      (IDS[22:][::-1], None, {IDS[22]: "survived"})])
    assert "batch 002 is not exactly the earlier pending_after" in _cp(c)
    c = _multi_chain([(IDS, JOB, {IDS[2]: "survived"}), (IDS[20:], IDS[21], {})])
    assert "batch 001: resolved with pending work and no next batch (a crash)" in _cp(c)
    c = _chain(terminal=True)
    c["adjudications"]["000"][0]["terminal"] = 1
    bad = _cp(c)
    assert "batch 000: terminal / pending_after inconsistent" in bad
    assert "batch 000: resolved with pending work and no next batch (a crash)" in bad, "1 is not a terminal True"
    c = _flat()
    c["states"]["000"]["stopped"] = True
    assert "batch 000: stopped or pending without an admitted adjudication" in _cp(c)
    for where in ("labels", "results"):
        c = _chain()
        if where == "labels":
            c["states"]["001"]["labels"][IDS[3]] = "killed"
        else:
            c["states"]["001"]["results"][IDS[3]] = {"label": "killed"}
        assert f"{IDS[3]} attempted in batch 000 and 001" in _cp(c), where
    c = _chain()
    s = c["states"]["001"]
    s["batch"].insert(0, IDS[3])
    s["done"].insert(0, IDS[3])
    s["labels"][IDS[3]], s["results"][IDS[3]] = "killed", copy.deepcopy(s["results"][IDS[20]])
    c["batch_specs"]["001"]["items"] = list(s["batch"])
    assert f"ids attempted more than once across batches: {[IDS[3]]}" in _cp(c)
    c = _chain()
    _foreign_in_001(c)
    assert f"ids outside the frozen sample: {[FOREIGN]}" in _cp(c)
    c = _chain()
    c["states"]["001"] = "x"
    bad = _cp(c)
    assert "batch 001: the state is not a record" in bad, bad
    assert any(p.startswith("4 sample ids never attempted") for p in bad), "a non-record state is skipped"


def test_R9_only_an_error_label_or_the_disposition_triggers_the_lineage_check():
    c = _chain()
    s = c["states"]["001"]
    s["labels"][IDS[22]] = s["results"][IDS[22]]["label"] = "crash"
    _reaccount(c)
    bad = _cp(c)
    assert bad and not any(p.startswith("batch 001: import-invalid ") for p in bad), bad
    c = _chain()
    s = c["states"]["001"]
    s["labels"][IDS[22]] = s["results"][IDS[22]]["label"] = "error"
    _reaccount(c)
    bad = _cp(_rt(c))
    assert any(p.startswith(f"batch 001: import-invalid {IDS[22]}: ") for p in bad), bad


def test_R9_completion_shards_must_be_a_list_even_when_the_record_agrees():
    cp = _fn("_completion_problems")
    j = IDS[21]
    f = _comp_facts(j)
    f["record"]["required"] = "c1c2"
    assert cp(j, f, {"label": "survived"}, required="c1c2", pool_sha256=POOL_SHA)[0] == \
        f"completion of {j}: the record's shards c1c2 are not the module's full shard set"


def test_R9_a_missing_result_is_reported_as_a_partition_difference():
    s = _state("001", IDS[20:], labels={})
    s["results"].pop(IDS[21])
    probs, _ = _fn("_batch_problems")("001", s, None)
    assert "batch 001: labels / results are not exactly the 4 attempted ids" in probs


@pytest.mark.parametrize("disp", ["accepted_a", "accepted_m", "accepted_z", "x"])
def test_R9_an_unknown_disposition_is_refused_for_that_reason_alone(disp):
    assert _ack(_acc(disposition=disp)) == [f"unknown disposition {disp!r}"]


def test_R9_an_import_invalid_lineage_without_facts_names_the_missing_lineage():
    res, facts = _ii()
    want = [f"{II}: no verified diagnosis lineage (a disposition string alone is not evidence)"]
    assert _iip(None, facts) == want and _iip(res, {}) == want and _iip(res, {"disposition": "x"}) == want
    assert _iip(res, None) == want and _iip("x", facts) == want


@pytest.mark.parametrize("stage", ["0", "C", "AB"])
def test_R9_an_unknown_stage_gets_no_stage_specific_checks(stage):
    bad = _gsp(_go("A", bounds={}, configs={}), stage, None, _cur("A", bounds={}, configs={}))
    assert f"the record is stage 'A', not stage {stage}" in bad
    assert not any(p.startswith(("GO stage keys", "stage A bounds", "stage A configs", "stage B")) for p in bad), bad


def test_R9_a_spec_index_is_compared_by_value():
    assert _fn("_spec_problems")("300", _spec("300", IDS), IDS, "i" * 64) == []


def test_R9_a_long_stage_B_allowlist_is_compared_by_value():
    cfgs = [f"s1_c{n}" for n in range(300)]
    assert _gsp(_go("B", configs=list(cfgs)), "B", "session", _cur("B", configs=list(cfgs), config="s1_c7")) == []


def test_R9_a_long_batch_is_checked_by_value():
    ids = [f"{n:032x}" for n in range(300)]
    job = ids[19]
    ev = evidence(labels={})
    ev["sample"] = list(ids)
    ev["states"]["000"] = _state("000", ids, labels={}, timeout_job=job)
    ev["job"] = _job_records(job=job)
    ev["job_dirs"], ev["quarantine"] = list(ids[:20]), [job]
    rec = _fn("admit")(ev)
    assert rec["result"] == "admitted", rec["checks"]
    assert rec["pending_after"] == ids[20:]


# ====================================================================== round 10 (Codex review of 0e2936b)
# R9-D1 / R9-D2: malformed-but-strict-JSON inputs and counts beyond the small-int cache are in the validators'
# domain. The cases below compare by value / never raise where the round-9 survivors argued equivalence from
# valid-campaign bounds or happy-path representatives.
def test_R10_a_state_with_null_results_keeps_A1_and_refuses_on_A2():
    """R9-D1(a): results null (labels, job directories, done and pending kept). A1 reads results-or-empty
    consistently (attempts come from labels / directories), so A1 holds; A2 refuses the missing result record."""
    for conv in (lambda x: x, _rt):
        ev = evidence()
        ev["states"]["000"]["results"] = None
        rec = _fn("admit")(conv(ev))
        assert rec["checks"]["A1"] == {"ok": True, "why": None}, rec["checks"]["A1"]
        assert rec["result"] == "refused" and failed(rec) == {"A2"}, rec["checks"]


MALFORMED_KEYLESS = [
    {"source": "waiver", "count": 1, "key": None, "disposition": "retained_halt", "config_id": [], "batch_id": "000"},
    {"source": "interrupted", "key": None, "disposition": "interrupted", "config_id": [], "batch_id": "000"},
    {"source": "unadjudicated", "key": ["s1_a", None, None, None], "disposition": "unadjudicated_timeout",
     "config_id": "s1_a", "batch_id": {}},
    {"source": "waiver", "count": 1, "key": ["s1_a", "000", None, None], "disposition": "retained_halt",
     "config_id": {"x": 1}, "batch_id": ["000"]},
]


@pytest.mark.parametrize("src", MALFORMED_KEYLESS, ids=["waiver_cfg_list", "interrupted_cfg_list",
                                                        "unadjudicated_batch_record", "waiver_both_unhashable"])
def test_R10_a_keyless_non_adjudication_source_with_unhashable_ids_is_uncertain_never_raises(src):
    """R9-D2 / R9-D1(b): ledger_from_disk copies config_id / batch_id from parsed records into the sources and calls
    event_ledger outside its read-error try; a malformed id must give an uncertain ledger (HALT), never an
    exception. Only adjudications are fork candidates."""
    for conv in (copy.deepcopy, _rt):
        led = _fn("event_ledger")(conv([src]))
        assert led["uncertain"] is not None and led["events"] == [] and led["admitted_by_config"] == {}, led
        led = _fn("event_ledger")(conv([src, _src("adjudication", GOOD_KEY, "admitted")]))
        assert led["uncertain"] is not None and led["events"] == [list(GOOD_KEY)], led


def test_R10_same_never_treats_a_non_finite_key_as_its_text():
    """_same is canonical STRICT JSON on both sides: a float NaN / Infinity key is not the string 'NaN'."""
    same = _fn("_same")
    assert same({float("nan"): 1}, {"NaN": 1}) is False
    assert same({"NaN": 1}, {float("nan"): 1}) is False
    assert same({float("inf"): 1}, {"Infinity": 1}) is False
    assert same({"Infinity": 1}, {float("inf"): 1}) is False


def test_R10_a_long_argv_ending_in_the_flag_records_the_missing_value():
    """R9-D2 (4223fdf5): no argv length bound precedes A3; a 300-entry argv is compared by value."""
    ev = _ev_with((f"{G}.argv", ["x"] * 300 + ["--deadline"]))
    assert _why(ev, "A3") == "the --deadline value is not a finite number"
    ev = _ev_with((f"{G}.argv", ["x"] * 300 + ["--deadline", "240"]))
    assert _fn("admit")(ev)["result"] == "admitted"


# --- long chains / snapshots: more than 256 batches (beyond CPython's small-int cache)
LONG = [f"{n:032x}" for n in range(300)]


def _long_state(b, items, timeout_job):
    return _state(b, items, labels={}, timeout_job=timeout_job)


def _long_chain(n_batches, *, last="terminal"):
    """A valid chain over the 300-id sample LONG: batches 000..n-2 each time out on their first item, the last
    batch either times out on the final sample id (``terminal``), runs the rest to completion (``complete``) or
    times out with work pending and no next batch (``crash``). No survivors (killed done items only)."""
    sample = LONG[:n_batches - 1] + ([LONG[-1]] if last == "terminal" else LONG[n_batches - 1:n_batches + 1])
    states, adjs, cont = {}, {}, []
    for n in range(n_batches):
        b = f"{n:03d}"
        items = sample[n:]
        tj = items[0] if (n < n_batches - 1 or last in ("terminal", "crash")) else None
        states[b] = _long_state(b, items, tj)
        if tj is not None:
            pend = sample[n + 1:]
            sha = f"{n:064x}"
            adjs[b] = ({"result": "admitted", "batch_id": b, "job_id": tj, "pending_after": pend,
                        "terminal": pend == []}, sha)
            cont.append({"batch_id": b, "adjudication_sha256": sha, "resolution_sha256": f"r{b}"})
    labels, quarantined = {}, []
    for b in sorted(states):
        labels.update(states[b]["labels"])
        quarantined += states[b]["quarantined"]
    acc = _rt(_fn("accounting")(list(sample), labels, {}, quarantined=quarantined, import_invalid=[], shards=False))
    end = {"kind": "terminal_timeout", "adjudication_sha256": adjs[f"{n_batches - 1:03d}"][1]} \
        if last == "terminal" else {"kind": "complete"}
    ident = {"config_id": CFG}
    rep = {"stop": None, "policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1", "config_id": CFG,
           "plan": {"sha256": "p" * 64}, "calibration_batch": list(sample), "continuations": cont,
           "screening_end": end, "completions": {},
           "screening_batches": {b: {"state_sha256": f"s{b}"} for b in states},
           "driver_sha256": "d" * 64, "timeout_policy": {"sha256": "e" * 64}, "inventory_sha256": "i" * 64,
           "manifest": {"sha256": "m" * 64}, "go_stage": {"sha256": "g" * 64}, "identity": dict(ident),
           "accounting_v2": acc, "screening_label": copy.deepcopy(acc["screening_label"]),
           "final_label": copy.deepcopy(acc["final_label"])}
    return {"report": rep, "reports": ["report_session-000.json"], "states": states, "adjudications": adjs,
            "resolutions": {b: {"state_sha256": f"s{b}"} for b in adjs},
            "resolution_sha256": {b: f"r{b}" for b in adjs}, "state_sha256": {b: f"s{b}" for b in states},
            "completion_records": {}, "batch_specs": {b: _spec(b, states[b]["batch"]) for b in states},
            "completion_required": [], "pool_sha256": POOL_SHA, "sample": list(sample),
            "current": {"policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1", "plan_sha256": "p" * 64,
                        "config_id": CFG, "driver_sha256": "d" * 64, "timeout_policy_sha256": "e" * 64,
                        "inventory_sha256": "i" * 64, "manifest_sha256": "m" * 64, "stage_b_sha256": "g" * 64,
                        "identity": dict(ident)},
            "shards": False}


@pytest.mark.parametrize("last", ["terminal", "complete"])
def test_R10_a_chain_of_more_than_256_batches_is_compared_by_value(last):
    """R9-D2 (61d06f3a, bc859414, d5193a1a): _chain_facts reads every contiguous batch file before chain_problems
    validates; no count bound precedes the comparisons. A valid 270-batch chain is accepted (by value)."""
    c = _long_chain(270, last=last)
    assert _cp(c) == []


def test_R10_a_crash_after_more_than_256_batches_is_named_as_a_crash():
    """R9-D2 (c439ce61): the crash row (last batch resolved with work pending, no next batch) beyond the cache."""
    c = _long_chain(270, last="crash")
    assert "batch 269: resolved with pending work and no next batch (a crash)" in _cp(c)


def test_R10_more_than_256_earlier_admissions_are_compared_by_value():
    """R9-D2 (488f5e5e): an admission at batch 258 after 258 earlier admitted timeouts, and with the last earlier
    admission missing: the refusal names that earlier batch (no IndexError)."""
    n = 259
    sample = LONG[:n] + LONG[n:n + 2]
    states = {}
    for k in range(n):
        b = f"{k:03d}"
        states[b] = _state(b, sample[k:], labels={}, timeout_job=sample[k])
    job = sample[n - 1]
    ev = evidence(labels={})
    ev.update(batch_id=f"{n - 1:03d}", sample=list(sample), states=states, job=_job_records(job=job),
              job_dirs=list(sample[:n]), quarantine=list(sample[:n]), earlier_admitted=list(sample[:n - 1]),
              adjudications=sorted(states)[:-1], resolutions=sorted(states)[:-1])
    ev["ledger"] = {"uncertain": None, "events": [], "keyless": 0, "used": 0, "admitted_by_config": {}}
    rec = _fn("admit")(ev)
    assert failed(rec) == set(), rec["checks"]
    ev["earlier_admitted"] = list(sample[:n - 2])
    ev["quarantine"] = list(sample[:n - 2]) + [job]
    assert _why(ev, "A7") == f"earlier batch {n - 2:03d} is not an admitted timeout"


# ====================================================================== round 11 (module findings 1-5, RED first)
# TA-s1-tp-module-findings-20261130 and the deferred pair TA-s1-tp-r10-D1 (Codex ruling on 9541596): the module's
# never-raise / exact-value contracts on malformed-but-strict-JSON (and driver-built) inputs.
@pytest.mark.parametrize("value", [5, 1.5, True, "abc", {"x": 1}, 0, False])
def test_R11_F1_a_sample_that_is_not_a_list_is_refused_never_raised(value):
    """Finding 1: admit's sample must be a list (absent is empty); anything else is a structured A1 refusal."""
    ev = evidence()
    ev["sample"] = value
    for conv in (copy.deepcopy, _rt):
        rec = _fn("admit")(conv(ev))
        assert rec["result"] == "refused" and "A1" in failed(rec), rec["checks"]
        assert rec["checks"]["A1"]["why"] == "the sample is not a list of job ids"
        assert rec["disposition"] is None and rec["terminal"] is False


@pytest.mark.parametrize("value", [5, 1.5, True, "abc", {"x": 1}, 0, False])
def test_R11_F1_earlier_admissions_that_are_not_a_list_are_refused_never_raised(value):
    ev = _cont_evidence()
    ev["earlier_admitted"] = value
    for conv in (copy.deepcopy, _rt):
        rec = _fn("admit")(conv(ev))
        assert rec["result"] == "refused" and "A7" in failed(rec), rec["checks"]
        assert rec["checks"]["A7"]["why"] == "the earlier admissions are not a list of job ids"


def test_R11_F1_absent_sample_and_earlier_admissions_keep_their_meaning():
    ev = evidence()
    ev.pop("earlier_admitted", None)
    assert _fn("admit")(ev)["result"] == "admitted", "no earlier admission is an empty list"
    ev = _cont_evidence()
    ev["earlier_admitted"] = None
    assert failed(_fn("admit")(ev)) == {"A7"}, "absent earlier admissions on a continuation: refused on A7"
    ev = evidence()
    ev["sample"] = None
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and "A1" in failed(rec)


@pytest.mark.parametrize("extra", [{1: {}}, {None: {}}, {("0", "0", "1"): {}}, {1.5: {}}])
def test_R11_F2_batch_state_ids_that_are_not_strings_are_refused_never_raised(extra):
    """Finding 2: mixed / non-string state ids (a driver-built map) refuse on A1 instead of raising in sorted()."""
    ev = evidence()
    ev["states"].update(extra)
    rec = _fn("admit")(ev)
    assert rec["result"] == "refused" and "A1" in failed(rec), rec["checks"]
    assert rec["checks"]["A1"]["why"] == "the batch state ids are not strings"
    assert rec["terminal"] is False


@pytest.mark.parametrize("field,value", [("raw_unchanged", 1), ("raw_unchanged", 1.0), ("label", "error "),
                                         ("guard_status", ["error:collection"])])
def test_R11_F3_the_canonical_label_record_is_compared_type_exactly(field, value):
    """Finding 3: the disposition's canonical record must be EXACTLY {label error, guard_status error:collection,
    raw_unchanged True}; 1 is not True."""
    for conv in (copy.deepcopy, _rt):
        res, facts = _ii()
        facts["disposition"]["canonical"][field] = value
        bad = _iip(conv(res), conv(facts))
        assert "the disposition does not keep the canonical label" in bad, bad


def test_R11_F3_the_exact_canonical_record_still_passes_literal_and_parsed():
    res, facts = _ii()
    assert _iip(res, facts) == [] and _iip(_rt(res), _rt(facts)) == []


MALFORMED_IDS = [[], {}, ["s1_a"], {"x": 1}, [[]], 5, 1.5, True, None, "", "s1 a"]


@pytest.mark.parametrize("cfg_id", MALFORMED_IDS, ids=[repr(v) for v in MALFORMED_IDS])
@pytest.mark.parametrize("key", [None, ["s1_a", "000", None, None], [[], "000", "1" * 32, "2" * 32]],
                         ids=["keyless", "partial", "invalid"])
def test_R11_F5_a_keyless_or_invalid_adjudication_with_any_id_is_uncertain_never_raises(cfg_id, key):
    """Finding 5 / TA-s1-tp-r10-D1: an adjudication source without a valid key is UNCERTAIN whatever its
    config_id / batch_id (never hashed, never raised); the keyless diagnostic counts only missing identities."""
    for where in ("config_id", "batch_id"):
        src = {"source": "adjudication", "key": copy.deepcopy(key), "disposition": "refused", "config_id": "s1_a",
               "batch_id": "000"}
        src[where] = copy.deepcopy(cfg_id)
        for conv in (copy.deepcopy, _rt):
            led = _fn("event_ledger")(conv([src]))
            assert led["uncertain"] is not None and led["events"] == [] and led["admitted_by_config"] == {}, led
            assert led["keyless"] == (0 if key and None not in key else 1) and led["used"] == led["keyless"]
            assert _fn("within_bounds")(led, "s1_a") is False and _fn("within_bounds")(led, CFG) is False


def test_R11_F5_valid_sources_around_a_malformed_adjudication_are_still_counted():
    bad = {"source": "adjudication", "key": None, "disposition": "refused", "config_id": [], "batch_id": {}}
    a = _src("adjudication", ["s1_a", "000", "1" * 32, "2" * 32], "admitted")
    b = _src("adjudication", ["s1_a", "001", "3" * 32, "4" * 32], "admitted")
    for conv in (copy.deepcopy, _rt):
        led = _fn("event_ledger")(conv([a, bad, b]))
        assert led["uncertain"].startswith("adjudication: missing or invalid event identity"), led
        assert led["events"] == [a["key"], b["key"]] and led["admitted_by_config"] == {"s1_a": 2}
        assert led["keyless"] == 1 and led["used"] == 3
        dup = _fn("event_ledger")(conv([a, dict(a), bad]))
        assert dup["uncertain"] is not None and dup["events"] == [a["key"]] and dup["used"] == 2
        fork = _fn("event_ledger")(conv([a, _src("adjudication", ["s1_a", "000", "5" * 32, "6" * 32], "refused"),
                                         bad]))
        assert fork["uncertain"] is not None and len(fork["events"]) == 2, fork
        clash = _fn("event_ledger")(conv([a, _src("interrupted", a["key"], "interrupted"), bad]))
        assert clash["uncertain"].startswith("event ['s1_a', '000',"), clash
    ok = _fn("event_ledger")([a, b])
    assert ok["uncertain"] is None and ok["used"] == 2 and ok["admitted_by_config"] == {"s1_a": 2}


@settings(derandomize=True, database=None, max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from([k for k, _ in SOURCE_KINDS]),
       st.recursive(st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=4),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=3), c, max_size=2),
                    max_leaves=5),
       st.recursive(st.none() | st.booleans() | st.integers() | st.text(max_size=4),
                    lambda c: st.lists(c, max_size=3) | st.dictionaries(st.text(max_size=3), c, max_size=2),
                    max_leaves=5),
       st.sampled_from([None, ["s1_a", "000", None, None], ["s1_a", "0", "1" * 32, "2" * 32], "x", 5]))
def test_R11_F5_generated_malformed_ids_never_raise_and_never_give_capacity(kind, cfg_id, batch_id, key):
    src = {"source": kind, "key": key, "disposition": "d", "count": 1, "config_id": cfg_id, "batch_id": batch_id}
    good = _src("adjudication", GOOD_KEY, "admitted")
    for srcs in ([src], [good, src], [src, good]):
        led = _fn("event_ledger")(copy.deepcopy(srcs))
        assert led["uncertain"] is not None and _fn("within_bounds")(led, "s1_a") is False
        assert led["events"] == ([list(GOOD_KEY)] if good in srcs else [])
