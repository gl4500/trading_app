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
                                    "worker_outcome": "normal"},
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
            "ledger": {"uncertain": None, "events": [], "used": 0, "admitted_by_config": {}}}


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


def test_P3_keyless_refusals_and_interruptions_each_take_a_slot():
    srcs = [_adj("s1_a", "000", None, None, "refused"),
            {"source": "interrupted", "key": ["s1_b", "000", "5" * 32, None], "disposition": "interrupted"}]
    led = _fn("event_ledger")(srcs)
    assert led["uncertain"] is None and led["used"] == 2 and led["admitted_by_config"] == {}, led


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
def _go(stage, **kw):
    rec = {"schema": "s1-t15c-go-stage/1", "go_ref": "GO-1", "stage": stage, "driver_sha256": "d" * 64,
           "timeout_policy_sha256": "e" * 64, "plan_sha256": "p" * 64, "operator_ref": "op-1",
           "authorizes": ["bridge-legacy", "waive-halt"] if stage == "A" else ["session"]}
    if stage == "B":
        rec["acceptance_sha256"] = {"s1_journal": "1" * 64, "s1_locks": "2" * 64}
    rec.update(kw)
    return rec


CUR = {"driver_sha256": "d" * 64, "timeout_policy_sha256": "e" * 64, "plan_sha256": "p" * 64}


def test_P3_stage_A_allows_only_the_bridge_and_waiver_writes():
    ok = _fn("go_stage_problems")
    assert ok(_go("A"), go_ref="GO-1", stage="A", action="bridge-legacy", current=CUR) == []
    assert ok(_go("A"), go_ref="GO-1", stage="A", action="waive-halt", current=CUR) == []
    assert ok(_go("A"), go_ref="GO-1", stage="A", action="session", current=CUR)
    assert ok(_go("A", authorizes=["bridge-legacy", "waive-halt", "session"]), go_ref="GO-1", stage="A",
              action="bridge-legacy", current=CUR), "stage A authorizes exactly the two writes"
    assert ok(_go("B"), go_ref="GO-1", stage="A", action="bridge-legacy", current=CUR), "stage B is not stage A"


def test_P3_stage_B_binds_the_acceptance_hashes_and_the_same_campaign():
    ok = _fn("go_stage_problems")
    assert ok(_go("B"), go_ref="GO-1", stage="B", action="session", current=CUR) == []
    assert ok(_go("B"), go_ref="GO-2", stage="B", action="session", current=CUR), "one stable campaign go_ref"
    assert ok(_go("B", acceptance_sha256={}), go_ref="GO-1", stage="B", action="session", current=CUR)
    assert ok(_go("B", acceptance_sha256={"s1_journal": "1" * 64, "s1_locks": "not-a-sha256"}), go_ref="GO-1",
              stage="B", action="session", current=CUR), "each bound acceptance hash is a sha256"
    assert ok(_go("B", acceptance_sha256={"s1_journal": "1" * 64, "s1_locks": True}), go_ref="GO-1", stage="B",
              action="session", current=CUR)
    assert ok(_go("B", acceptance_sha256={"s1_journal": "1" * 64}), go_ref="GO-1", stage="B", action="session",
              current=CUR), "config 1 and config 2 acceptances are both bound"
    for k in CUR:
        assert ok(_go("B", **{k: "0" * 64}), go_ref="GO-1", stage="B", action="session", current=CUR), k
    assert ok(dict(_go("B"), extra=1), go_ref="GO-1", stage="B", action="session", current=CUR)
    assert ok(_go("B", schema="x"), go_ref="GO-1", stage="B", action="session", current=CUR)


def test_P3_no_record_refers_to_its_own_future_bytes():
    """9f68eb98: stage records carry no sha of themselves; acceptance records name the go_ref string only."""
    for stage in ("A", "B"):
        rec = _go(stage)
        assert not any(isinstance(v, str) and "stage_" in v for v in rec.values())
    assert "go_sha256" not in _fn("ACCEPTANCE_KEYS") and "go_ref" in _fn("ACCEPTANCE_KEYS")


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
def _chain(terminal=False):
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
    ident = {"config_id": CFG, "module_rel": "research/s1/s1_x.py", "test_command_sha256": "t" * 64,
             "cr_toml_sha256": "c" * 64}
    rep = {"stop": None, "policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1", "config_id": CFG,
           "plan": {"sha256": "p" * 64}, "calibration_batch": list(IDS), "continuations": cont,
           "screening_end": end, "survivors": survivors,
           "screening_batches": {b: {"state_sha256": f"s{b}"} for b in states},
           "driver_sha256": "d" * 64, "timeout_policy": {"sha256": "e" * 64}, "inventory_sha256": "i" * 64,
           "manifest": {"sha256": "m" * 64}, "go_stage": {"sha256": "g" * 64}, "identity": dict(ident)}
    return {"report": rep, "reports": ["report_session-000.json"], "states": states, "adjudications": adjs,
            "resolutions": {b: {"state_sha256": f"s{b}"} for b in adjs},
            "resolution_sha256": {b: f"r{b}" for b in adjs}, "state_sha256": {b: f"s{b}" for b in states},
            "completion_records": {j: True for j in survivors}, "batch_specs": sorted(states),
            "sample": list(IDS), "current": {"policy_version": "a3-t15cp2-policy/2", "go_ref": "GO-1",
                                             "plan_sha256": "p" * 64, "config_id": CFG, "driver_sha256": "d" * 64,
                                             "timeout_policy_sha256": "e" * 64, "inventory_sha256": "i" * 64,
                                             "manifest_sha256": "m" * 64, "stage_b_sha256": "g" * 64,
                                             "identity": dict(ident)},
            "shards": True}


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
    c = _chain()
    c["shards"] = False
    c["completion_records"] = {}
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
