"""A3 Task 15c-P3 round 12D: continuation D - the PURE validation of cr_timeout_policy.py (no filesystem).

Synthetic in-memory records only: a valid G1 predecessor (two /1 stage records, adopted hashes, a policy-halted
trial) and its successor edge, then single-defect mutations (every one must refuse) and Hypothesis searches over
malformed parser / gate inputs (they refuse, never raise). Hypothesis settings are fixed and recorded here:
derandomize=True, database=None, deadline=None, max_examples=HYP_EXAMPLES (no example database is written).
"""
import copy
import json

import pytest
from hypothesis import HealthCheck, given, settings, strategies as hst

HYP_EXAMPLES = 150
HYP = settings(max_examples=HYP_EXAMPLES, derandomize=True, database=None, deadline=None,
               suppress_health_check=[HealthCheck.too_slow])
H = lambda c: c * 64                                   # noqa: E731 - a 64-hex value
J = lambda c: c * 32                                   # noqa: E731 - a 32-hex id


def _tp():
    try:
        import cr_timeout_policy
    except ImportError:
        cr_timeout_policy = None
    assert cr_timeout_policy is not None
    return cr_timeout_policy


def _fn(name):
    assert hasattr(_tp(), name), f"cr_timeout_policy.{name} exists"
    return getattr(_tp(), name)


def _sig(fn, *names):
    """RED is an assertion: the round 12D parameter exists (never a TypeError on the pre-D code)."""
    import inspect
    assert all(n in inspect.signature(fn).parameters for n in names), (fn.__name__, names)
    return fn


G1, G2 = "GO-G1", "GO-G2"
IDN = {"driver_sha256": H("1"), "timeout_policy_sha256": H("2"), "plan_rel": "plans/p.json", "plan_sha256": H("3"),
       "probe_sha256": H("4"), "source_manifest_sha256": H("5")}
ADOPTED = {"bridge": {"cj": H("6")}, "waiver": {"cl": H("7")}, "acceptance": {"cj": H("8"), "cl": H("9")}}
TRIAL = {"config_id": "ct", "report_sha256": H("a"), "state_sha256": H("b")}


def g1_records():
    t = _tp()
    base = {"schema": t.GO_SCHEMA, "go_ref": G1, "roots": {"work_root": "W", "src_root": "S", "coord_root": "C"},
            "driver_sha256": IDN["driver_sha256"], "timeout_policy_sha256": IDN["timeout_policy_sha256"],
            "plan_sha256": IDN["plan_sha256"], "inventory_sha256": {"cj": H("c")},
            "source_manifest_sha256": IDN["source_manifest_sha256"], "reviewer_decision_ref": "r",
            "operator_authorization_ref": "o"}
    a = dict(base, stage="A", operations=["bridge-legacy", "waive-halt"],
             configs={"bridge-legacy": ["cj"], "waive-halt": ["cl"]}, bounds={"sampled_jobs": 0, "completions": 0})
    b = dict(base, stage="B", operations=["session"], configs=["ct", "cd"], bounds={}, stage_a_sha256=H("d"),
             bridge_sha256=dict(ADOPTED["bridge"]), waiver_sha256=dict(ADOPTED["waiver"]),
             acceptance_sha256=dict(ADOPTED["acceptance"]))
    return a, b


def edge():
    return {"predecessor_go_ref": G1, "predecessor_stage_a_sha256": H("d"), "predecessor_stage_b_sha256": H("e"),
            "predecessor_identities": dict(IDN), "adopted": copy.deepcopy(ADOPTED), "trial": dict(TRIAL)}


def facts():
    a, b = g1_records()
    return {"stage": {"A": {"sha256": H("d"), "record": a}, "B": {"sha256": H("e"), "record": b}},
            "go_dir_entries": ["stage_A.json", "stage_B.json"], "acceptance_dir_entries": ["cj.json", "cl.json"],
            "adopted": copy.deepcopy(ADOPTED), "trial": dict(TRIAL), "plan_sha256": IDN["plan_sha256"]}


def halts():
    return {"ct": {"report_sha256": TRIAL["report_sha256"], "state_sha256": TRIAL["state_sha256"], "go_ref": G1,
                   "go_stage_b_sha256": H("e"), "driver_sha256": IDN["driver_sha256"],
                   "timeout_policy_sha256": IDN["timeout_policy_sha256"], "plan_sha256": IDN["plan_sha256"],
                   "probe_sha256": IDN["probe_sha256"]}}


_DEFAULT = object()


def adoption(e=_DEFAULT, f=None, go=G2, ph=None):
    return _fn("adoption_problems")(edge() if e is _DEFAULT else e, expected=edge(), facts=facts() if f is None else f,
                                    current_go_ref=go, policy_halts=halts() if ph is None else ph)


# ============================================================================================ R3: the edge
def test_the_valid_synthetic_edge_passes():
    assert adoption() == []


def _m(fn):
    def apply(x):
        fn(x)
        return x
    return apply


EDGE_CASES = [
    ("other_predecessor", _m(lambda e: e.update(predecessor_go_ref="GO-X"))),
    ("stale_stage_b", _m(lambda e: e.update(predecessor_stage_b_sha256=H("0")))),
    ("extra_adopted", _m(lambda e: e["adopted"]["bridge"].update(cx=H("0")))),
    ("missing_adopted", _m(lambda e: e["adopted"]["acceptance"].pop("cl"))),
    ("extra_key", _m(lambda e: e.update(second_predecessor=G1))),
    ("missing_key", _m(lambda e: e.pop("trial"))),
    ("trial_other", _m(lambda e: e["trial"].update(state_sha256=H("0")))),
    ("identity_bool", _m(lambda e: e["predecessor_identities"].update(plan_sha256=True))),
]


@pytest.mark.parametrize("case,fn", EDGE_CASES, ids=[c[0] for c in EDGE_CASES])
def test_any_edge_other_than_the_reviewed_one_refuses(case, fn):
    assert adoption(e=fn(edge())), case


FACT_CASES = [
    ("g1_A_bytes", _m(lambda f: f["stage"]["A"].update(sha256=H("0")))),
    ("g1_B_bytes", _m(lambda f: f["stage"]["B"].update(sha256=H("0")))),
    ("g1_A_has_adoption", _m(lambda f: f["stage"]["A"]["record"].update(adoption={}))),
    ("g1_B_is_v2", _m(lambda f: f["stage"]["B"]["record"].update(schema="s1-t15c-go-stage/2"))),
    ("g1_B_other_go", _m(lambda f: f["stage"]["B"]["record"].update(go_ref="GO-X"))),
    ("g1_B_other_driver", _m(lambda f: f["stage"]["B"]["record"].update(driver_sha256=H("0")))),
    ("g1_B_other_A", _m(lambda f: f["stage"]["B"]["record"].update(stage_a_sha256=H("0")))),
    ("g1_B_other_acceptance", _m(lambda f: f["stage"]["B"]["record"]["acceptance_sha256"].update(cj=H("0")))),
    ("g1_B_without_trial", _m(lambda f: f["stage"]["B"]["record"].update(configs=["cd"]))),
    ("g1_A_unparsed", _m(lambda f: f["stage"]["A"].update(record=None))),
    ("go_dir_extra", _m(lambda f: f.update(go_dir_entries=["stage_A.json", "stage_B.json", "stage_C.json"]))),
    ("acc_dir_extra", _m(lambda f: f.update(acceptance_dir_entries=["cj.json", "cl.json", "ct.json"]))),
    ("adopted_bridge_stale", _m(lambda f: f["adopted"]["bridge"].update(cj=H("0")))),
    ("adopted_waiver_missing", _m(lambda f: f["adopted"]["waiver"].update(cl=None))),
    ("trial_state_stale", _m(lambda f: f["trial"].update(state_sha256=H("0")))),
    ("plan_stale", _m(lambda f: f.update(plan_sha256=H("0")))),
    ("facts_missing", _m(lambda f: f.clear())),
]


@pytest.mark.parametrize("case,fn", FACT_CASES, ids=[c[0] for c in FACT_CASES])
def test_the_edge_is_only_as_good_as_the_bytes_on_disk(case, fn):
    assert adoption(f=fn(facts())), case


def test_a_cycle_and_a_foreign_halt_table_refuse():
    assert any("cycle" in x for x in adoption(go=G1))
    assert adoption(ph=dict(halts(), cx=halts()["ct"]))                       # two retained policy halts
    assert adoption(ph={"ct": dict(halts()["ct"], go_ref="GO-X")})


_SCALAR = (hst.none() | hst.booleans() | hst.integers(-3, 3) | hst.floats(allow_nan=False) | hst.text(max_size=8) |
           hst.sampled_from(["0" * 64, "0" * 32, "GO-G1", "GO-G2", "ct", "policy_halt"]))
JSONISH = (_SCALAR | hst.lists(_SCALAR, max_size=3) | hst.dictionaries(hst.text(max_size=6), _SCALAR, max_size=3))


def _paths(obj, pre=()):
    yield pre
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _paths(v, pre + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _paths(v, pre + (i,))


def _set(obj, path, val):
    if not path:
        return val
    obj = copy.deepcopy(obj)
    cur = obj
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = val
    return obj


@HYP
@given(hst.data(), JSONISH)
def test_hypothesis_any_edge_mutation_refuses_and_never_raises(data, val):
    e = edge()
    path = data.draw(hst.sampled_from(list(_paths(e))))
    m = _set(e, path, val)
    got = adoption(e=m)
    assert isinstance(got, list)
    assert (got == []) == (json.dumps(m, sort_keys=True) == json.dumps(edge(), sort_keys=True))


@HYP
@given(hst.data(), JSONISH)
def test_hypothesis_any_fact_mutation_never_raises(data, val):
    f = facts()
    path = data.draw(hst.sampled_from(list(_paths(f))))
    got = adoption(f=_set(f, path, val))
    assert isinstance(got, list)


# =============================================================================== R3: go-stage/2 (pure gate)
def cur2(stage):
    t = _tp()
    c = {"roots": {"work_root": "W", "src_root": "S", "coord_root": "C"}, "driver_sha256": H("f"),
         "timeout_policy_sha256": H("1"), "plan_sha256": H("2"), "inventory_sha256": {"cj": H("c")},
         "source_manifest_sha256": IDN["source_manifest_sha256"], "config": None, "adoption": edge(),
         "adoption_facts": facts(), "policy_halts": halts(), "plan_predecessor_sha256": IDN["plan_sha256"]}
    if stage == "A":
        c.update(configs={"retain-policy-halt": ["ct"]}, bounds=dict(t.STAGE_A_BOUNDS))
    else:
        c.update(configs=["cd"], bounds=t.stage_b_bounds(1050.0), stage_a_sha256=H("3"), stage_a_adoption=edge(),
                 bridge_sha256=dict(ADOPTED["bridge"]), waiver_sha256=dict(ADOPTED["waiver"]),
                 retention_sha256={"ct": H("4")})
    return c


def rec2(stage):
    c = cur2(stage)
    r = {"schema": "s1-t15c-go-stage/2", "go_ref": G2, "stage": stage, "roots": dict(c["roots"]),
         "driver_sha256": c["driver_sha256"], "timeout_policy_sha256": c["timeout_policy_sha256"],
         "plan_sha256": c["plan_sha256"], "inventory_sha256": dict(c["inventory_sha256"]),
         "source_manifest_sha256": c["source_manifest_sha256"], "reviewer_decision_ref": "r",
         "operator_authorization_ref": "o", "adoption": edge()}
    if stage == "A":
        r.update(operations=["retain-policy-halt"], configs={"retain-policy-halt": ["ct"]},
                 bounds={"sampled_jobs": 0, "completions": 0})
    else:
        r.update(operations=["session"], configs=["cd"], bounds=dict(c["bounds"]), stage_a_sha256=H("3"),
                 bridge_sha256=dict(ADOPTED["bridge"]), waiver_sha256=dict(ADOPTED["waiver"]),
                 retention_sha256={"ct": H("4")}, acceptance_sha256={"cj": H("5"), "cl": H("6"), "ct": H("7")})
    return r


def g2(rec, stage, action=None, config=None, cur=None):
    c = cur or cur2(stage)
    c["config"] = config
    return _fn("go_stage2_problems")(rec, go_ref=G2, stage=stage, action=action, current=c,
                                     required=["cj", "cl", "ct"])


def test_valid_go_stage2_records_pass():
    assert g2(rec2("A"), "A", "retain-policy-halt", "ct") == []
    assert g2(rec2("B"), "B", "session", "cd") == []


STAGE2_CASES = [
    ("A", "op_other", lambda r: r.update(operations=["retain-policy-halt", "waive-halt"])),
    ("A", "cfg_other", lambda r: r.update(configs={"retain-policy-halt": ["cd"]})),
    ("A", "bounds_bool", lambda r: r.update(bounds={"sampled_jobs": False, "completions": 0})),
    ("A", "no_adoption", lambda r: r.pop("adoption")),
    ("A", "unknown_key", lambda r: r.update(retry=True)),
    ("A", "schema_v1", lambda r: r.update(schema="s1-t15c-go-stage/1")),
    ("A", "driver_int", lambda r: r.update(driver_sha256=1)),
    ("B", "trial_listed", lambda r: r.update(configs=["ct", "cd"])),
    ("B", "acceptance_bypassed", lambda r: r["acceptance_sha256"].pop("ct")),
    ("B", "acceptance_extra", lambda r: r["acceptance_sha256"].update(cd=H("8"))),
    ("B", "retention_other", lambda r: r.update(retention_sha256={"ct": H("0")})),
    ("B", "stage_a_other", lambda r: r.update(stage_a_sha256=H("0"))),
    ("B", "edge_other", lambda r: r["adoption"].update(predecessor_stage_a_sha256=H("0"))),
    ("B", "bridge_other", lambda r: r.update(bridge_sha256={"cj": H("0")})),
    ("B", "bounds_bool", lambda r: r["bounds"].update(max_events=True)),
]


@pytest.mark.parametrize("stage,case,fn", STAGE2_CASES, ids=[f"{c[0]}-{c[1]}" for c in STAGE2_CASES])
def test_go_stage2_refuses_each_single_defect(stage, case, fn):
    r = rec2(stage)
    fn(r)
    assert g2(r, stage, "retain-policy-halt" if stage == "A" else "session", "ct" if stage == "A" else "cd"), case


def test_go_stage2_never_authorizes_the_trial_or_a_v1_action():
    assert g2(rec2("B"), "B", "session", "ct")
    assert g2(rec2("A"), "A", "bridge-legacy", "cj")
    assert g2(rec2("A"), "A", "retain-policy-halt", "cd")
    c = cur2("B")
    c["configs"] = ["ct", "cd"]                        # even a (wrong) current allowlist naming the trial refuses
    r = rec2("B")
    r["configs"] = ["ct", "cd"]
    assert g2(r, "B", "session", "cd", cur=c)


@HYP
@given(hst.sampled_from(["A", "B"]), hst.data(), JSONISH)
def test_hypothesis_go_stage2_mutations_refuse_and_never_raise(stage, data, val):
    r = rec2(stage)
    path = data.draw(hst.sampled_from([p for p in _paths(r) if p]))
    m = _set(r, path, val)
    got = g2(m, stage, None, None)
    assert isinstance(got, list)
    free_text = path in (("reviewer_decision_ref",), ("operator_authorization_ref",)) and isinstance(val, str)         and val.strip()                                # recorded free text: any nonempty string, never authority
    if json.dumps(m, sort_keys=True) != json.dumps(r, sort_keys=True) and not free_text:
        assert got, (path, val)


# ================================================================================= R2: retention (pure)
DONE = [J(c) for c in "0123456789ab"][:6]
QE = [J("e")]
PEND = [J("f"), J("d")]


def ph_identity():
    t = _tp()
    stop = {"kind": "policy_halt", "detail": f"calibration batch stopped: policy_halt:x: {QE[0]}"}
    return {"config_id": "ct", "work_root": "W", "src_root": "S", "report_rel": "ct/r.json", "report_sha256": H("a"),
            "state_rel": "ct/s.json", "state_sha256": H("b"), "batch_spec_rel": "ct/b.json",
            "batch_spec_sha256": H("c"), "batch_id": "000", "job_id": QE[0], "attempt_id": J("9"), "stop": stop,
            "state_stop_reason": f"policy_halt:x: {QE[0]}", "done": list(DONE), "quarantined_error": list(QE),
            "pending": list(PEND), "labels": {"killed": 4, "survived": 2, "error": 1},
            "accounting": {"K": 4, "S": 2, "T": 0, "P": 2, "Q": 1, "N": 9}, "go_ref": G1,
            "go_stage_b_sha256": H("e"), "driver_sha256": IDN["driver_sha256"],
            "timeout_policy_sha256": IDN["timeout_policy_sha256"], "plan_sha256": IDN["plan_sha256"],
            "probe_sha256": IDN["probe_sha256"], "policy_version": t.POLICY_VERSION,
            "operator_acceptance_ref": "op", "campaign_planned_configs": 4}


def ph_facts():
    i = ph_identity()
    labels = {j: ("killed" if n < 4 else "survived") for n, j in enumerate(DONE)}
    labels[QE[0]] = "error"
    results = {j: {"label": labels[j], "exec_status": "ok"} for j in DONE}
    results[QE[0]] = {"label": "error", "exec_status": "policy_halt:x"}
    st = {"config": {"config_id": "ct"}, "stopped": True, "stop_reason": i["state_stop_reason"], "batch_id": "000",
          "manifest_sha256": i["batch_spec_sha256"], "batch": DONE + QE + PEND, "done": list(DONE),
          "quarantined": list(QE), "pending": list(PEND), "labels": labels, "results": results}
    rep = {"config_id": "ct", "stop": dict(i["stop"]), "screening": {"state_sha256": i["state_sha256"]},
           "accounting_v2": dict(i["accounting"]), "go_ref": G1, "driver_sha256": i["driver_sha256"],
           "timeout_policy": {"sha256": i["timeout_policy_sha256"]}, "plan": {"sha256": i["plan_sha256"]},
           "probe_sha256": i["probe_sha256"], "policy_version": i["policy_version"],
           "go_stage": {"sha256": i["go_stage_b_sha256"]}}
    return {"work_root": "W", "work_root_canonical": True, "reports": ["report_session-000.json"],
            "entries": ["batch_000.json", "report_session-000.json", "session-000"],
            "session_entries": ["batch_000_state.json"],
            "sha256": {"report": i["report_sha256"], "state": i["state_sha256"], "batch_spec": i["batch_spec_sha256"]},
            "report": rep, "state": st, "attempt_id": i["attempt_id"]}


def php(f=None, i=None, **kw):
    i = ph_identity() if i is None else i
    return _fn("policy_halt_problems")(ph_facts() if f is None else f, i, allowed=(i.get("config_id"),), **kw)


def test_valid_synthetic_policy_halt_passes():
    assert php() == []


PH_CASES = [
    ("timeout_stop", lambda f: f["state"].update(stop_reason=f"timeout: {QE[0]}")),
    ("report_stop_timeout", lambda f: f["report"].update(stop={"kind": "timeout", "detail": "x"})),
    ("T1", lambda f: f["state"]["labels"].update({QE[0]: "timeout"})),
    ("report_T1", lambda f: f["report"]["accounting_v2"].update(T=1)),
    ("unrun_swapped", lambda f: f["state"].update(pending=list(reversed(PEND)))),
    ("done_count_only", lambda f: f["state"].update(done=list(reversed(DONE)))),
    ("label_flip", lambda f: f["state"]["labels"].update({DONE[0]: "survived"})),
    ("report_hash", lambda f: f["sha256"].update(report=H("0"))),
    ("spec_hash", lambda f: f["sha256"].update(batch_spec=H("0"))),
    ("resolution", lambda f: f.update(session_entries=["batch_000_resolution.json", "batch_000_state.json"])),
    ("derived_cap", lambda f: f.update(entries=f["entries"] + ["derived_cap.json"])),
    ("second_report", lambda f: f.update(reports=["report_session-000.json", "report_session-001.json"])),
    ("attempt", lambda f: f.update(attempt_id=J("0"))),
    ("other_go", lambda f: f["report"].update(go_ref="GO-X")),
    ("not_canonical", lambda f: f.update(work_root_canonical=False)),
]


@pytest.mark.parametrize("case,fn", PH_CASES, ids=[c[0] for c in PH_CASES])
def test_policy_halt_refuses_each_single_defect(case, fn):
    f = ph_facts()
    fn(f)
    assert php(f), case


def test_policy_halt_write_once_and_one_config_only():
    f = ph_facts()
    f["entries"] = f["entries"] + ["policy_halt_retention.json"]
    assert php(f) and php(f, verifying=True) == []
    i = ph_identity()
    assert _fn("policy_halt_problems")(ph_facts(), i, allowed=("ct", "cx"))
    assert php(i=dict(i, extra=1))


def test_the_record_grants_progression_only_and_verify_needs_the_edge():
    t = _tp()
    i, f = ph_identity(), ph_facts()
    rec = _fn("policy_halt_record")(f, i, go_ref=G2, stage_a_sha256=H("3"))
    assert rec["grants"] == {"progression_only": True, "resolution": False, "retry": False, "resume": False,
                             "survivor_credit": False, "cap_eligible": False, "new_result": False}
    assert "event_key" not in rec and "timeouts_counted" not in rec
    assert rec["loss"]["unrun_ids"] == PEND and rec["loss"]["observed"] == 7 and rec["loss"]["derived_cap"] is None
    f["entries"] = f["entries"] + ["policy_halt_retention.json"]
    e = dict(edge(), trial={"config_id": "ct", "report_sha256": H("a"), "state_sha256": H("b")})
    kw = dict(go_ref=G2, stage_a_sha256=H("3"), allowed=("ct",))
    assert _fn("verify_policy_halt")(rec, f, i, adoption=e, **kw) == []
    assert _fn("verify_policy_halt")(rec, f, i, adoption=None, **kw)
    for k, v in (("grants", dict(rec["grants"], retry=True)), ("grants", dict(rec["grants"], resolution=True)),
                 ("disposition", "retained_halt_waived_for_progression"), ("timeouts_counted", 1),
                 ("go_ref", G1), ("stage_a_sha256", H("0"))):
        assert _fn("verify_policy_halt")(dict(rec, **{k: v}), f, i, adoption=e, **kw), k


@HYP
@given(hst.data(), JSONISH)
def test_hypothesis_policy_halt_fact_mutations_never_raise(data, val):
    f = ph_facts()
    path = data.draw(hst.sampled_from([p for p in _paths(f) if p]))
    m = _set(f, path, val)
    got = php(m)
    assert isinstance(got, list)
    # a result's fields other than label / exec_status are bound by the state's sha256 (the table), not parsed here
    unbound = len(path) >= 4 and path[:2] == ("state", "results") and path[3] not in ("label", "exec_status")
    if not unbound and json.dumps(m, sort_keys=True, default=str) != json.dumps(f, sort_keys=True, default=str):
        assert got, (path, val)


# ================================================================================== R4: acceptance/2 (pure)
def acc2_inputs(cfg="ct"):
    t = _tp()
    e = edge()
    rep = {"config_id": cfg, "policy_version": t.POLICY_VERSION if cfg == "ct" else t.LEGACY_POLICY_VERSION,
           "plan": {"sha256": IDN["plan_sha256"]}, "driver_sha256": IDN["driver_sha256"],
           "manifest": {"sha256": IDN["source_manifest_sha256"]},
           "stop": {"kind": "policy_halt"} if cfg == "ct" else None, "accounting_v2": {"T": 0}, "go_ref": G1,
           "timeout_policy": {"sha256": IDN["timeout_policy_sha256"]}}
    rsha = TRIAL["report_sha256"] if cfg == "ct" else H("e")
    f = {"path": f"W/{cfg}/report.json", "sha256": rsha, "under_work_root": True, "state_sha256_ok": True,
         "report": rep}
    rec = {"schema": "s1-t15c-acceptance/2", "reviewer": "codex", "config_id": cfg, "work_root": "W",
           "report_path": f["path"], "report_sha256": rsha, "source_manifest_sha256": IDN["source_manifest_sha256"],
           "plan_sha256": IDN["plan_sha256"], "driver_sha256": IDN["driver_sha256"],
           "policy_version": rep["policy_version"], "go_ref": G2, "decision_ref": "d", "origin_go_ref": G1}
    link = {"predecessor_go_ref": G1, "predecessor_stage_b_sha256": e["predecessor_stage_b_sha256"]}
    if cfg == "ct":
        rec.update(disposition="accepted_retained_policy_halt", retention_path="W/ct/ret.json",
                   retention_sha256=H("7"))
        link["retention_sha256"] = H("7")
        linked, pred = {"path": "W/ct/ret.json", "sha256": H("7"), "ok": True}, None
    else:
        rec.update(disposition="accepted_legacy_clean", bridge_path="W/cj/b.json", bridge_sha256=H("6"))
        link["adopted_acceptance_sha256"] = ADOPTED["acceptance"]["cj"]
        linked = {"path": "W/cj/b.json", "sha256": H("6"), "ok": True}
        pred = {"acceptance_sha256": ADOPTED["acceptance"]["cj"], "problems": []}
    rec["adoption"] = link
    return rec, f, e, linked, pred


def acc2(rec, f, e, linked, pred, **kw):
    _sig(_fn("acceptance_problems"), "adoption", "predecessor", "policy_halt_configs")
    return _fn("acceptance_problems")(rec, f, file_config_id=rec.get("config_id"), dir_go_id=G2, current_go=G2,
                                      work_root="W", linked=linked, legacy_configs=("cj",), halt_configs=("cl",),
                                      adoption=e, predecessor=pred, policy_halt_configs=("ct",), **kw)


def test_valid_acceptance2_records_pass():
    assert acc2(*acc2_inputs("ct")) == []
    assert acc2(*acc2_inputs("cj")) == []


ACC2_CASES = [
    ("ct", "accepted_clean", lambda r, f, e, ln, p: r.update(disposition="accepted_clean")),
    ("ct", "accepted_censored", lambda r, f, e, ln, p: r.update(disposition="accepted_censored")),
    ("ct", "new_driver", lambda r, f, e, ln, p: (r.update(driver_sha256=H("f")), f["report"].update(
        driver_sha256=H("f")))),
    ("ct", "missing_link", lambda r, f, e, ln, p: r.pop("adoption")),
    ("ct", "stale_link", lambda r, f, e, ln, p: r["adoption"].update(retention_sha256=H("0"))),
    ("ct", "no_edge", lambda r, f, e, ln, p: e.clear()),
    ("ct", "T1", lambda r, f, e, ln, p: f["report"]["accounting_v2"].update(T=1)),
    ("ct", "T_bool", lambda r, f, e, ln, p: f["report"]["accounting_v2"].update(T=False)),
    ("ct", "timeout_stop", lambda r, f, e, ln, p: f["report"].update(stop={"kind": "timeout"})),
    ("ct", "origin", lambda r, f, e, ln, p: r.update(origin_go_ref=G2)),
    ("ct", "linked_not_ok", lambda r, f, e, ln, p: ln.update(ok=False)),
    ("cj", "stale_adopted", lambda r, f, e, ln, p: r["adoption"].update(adopted_acceptance_sha256=H("0"))),
    ("cj", "pred_invalid", lambda r, f, e, ln, p: p.update(problems=["changed"])),
    ("cj", "pred_other_bytes", lambda r, f, e, ln, p: p.update(acceptance_sha256=H("0"))),
    ("cj", "retention_shape", lambda r, f, e, ln, p: r.update(adoption=dict(r["adoption"], retention_sha256=H("7")))),
    ("cj", "go_ref", lambda r, f, e, ln, p: r.update(go_ref=G1)),
]


@pytest.mark.parametrize("cfg,case,fn", ACC2_CASES, ids=[f"{c[0]}-{c[1]}" for c in ACC2_CASES])
def test_acceptance2_refuses_each_single_defect(cfg, case, fn):
    rec, f, e, ln, p = acc2_inputs(cfg)
    fn(rec, f, e, ln, p)
    assert acc2(rec, f, e, ln, p), case


def test_a_v1_acceptance_cannot_stand_for_an_adopted_or_retained_config():
    t = _tp()
    rec, f, e, ln, p = acc2_inputs("cj")
    v1 = {k: v for k, v in rec.items() if k not in ("adoption", "origin_go_ref")}
    v1["schema"] = t.ACCEPT_SCHEMA
    assert acc2(v1, f, e, ln, p)
    rec, f, e, ln, p = acc2_inputs("ct")
    v1 = {k: v for k, v in rec.items() if k not in ("adoption", "origin_go_ref", "retention_path", "retention_sha256")}
    v1.update(schema=t.ACCEPT_SCHEMA, disposition="accepted_clean")
    assert acc2(v1, f, None, None, None)


@HYP
@given(hst.sampled_from(["ct", "cj"]), hst.data(), JSONISH)
def test_hypothesis_acceptance2_mutations_refuse_and_never_raise(cfg, data, val):
    rec, f, e, ln, p = acc2_inputs(cfg)
    path = data.draw(hst.sampled_from([q for q in _paths(rec) if q and q != ("decision_ref",)]))
    m = _set(rec, path, val)
    got = acc2(m, f, e, ln, p)
    assert isinstance(got, list)
    if json.dumps(m, sort_keys=True) != json.dumps(rec, sort_keys=True):
        assert got, (path, val)


# ================================================================================ strict JSON (parsers)
@HYP
@given(hst.dictionaries(hst.text(min_size=1, max_size=5), hst.integers(), min_size=1, max_size=4), hst.data())
def test_hypothesis_a_duplicate_key_anywhere_refuses(d, data):
    k = data.draw(hst.sampled_from(sorted(d)))
    text = json.dumps(d)[:-1] + ", " + json.dumps(k) + ": 0}"
    with pytest.raises(_tp().StrictJSONError):
        _tp().strict_loads(text.encode("utf-8"))
    with pytest.raises(_tp().StrictJSONError):
        _tp().strict_loads(json.dumps({"adoption": json.loads(json.dumps(d))})[:-1].encode() +
                           b', "adoption": {}}')


@HYP
@given(hst.binary(max_size=40))
def test_hypothesis_strict_loads_raises_only_its_own_error(raw):
    try:
        _tp().strict_loads(raw)
    except _tp().StrictJSONError:
        pass


def test_hypothesis_settings_are_recorded():
    assert HYP_EXAMPLES == 150 and HYP.database is None and HYP.derandomize is True and HYP.deadline is None


# ======================================================= round 12D CR survivors (TA-s1-t15c-p3): killing tests
# Every test below is pure (no filesystem). Each pins ONE requirement boundary of the round 12D validators with:
# * wrong values on BOTH sides of the right one (a string / hash compared with "<" or ">" can never pass for "!="),
# * the right value as an equal-but-distinct object (_fresh) and as the identical object (_intern), so an "is"
#   comparison can never stand in for "==",
# * single defects (exactly one condition of an "a or b" broken), and
# * the specific reason the check names, where a later check would also refuse (the refusal must come from the
#   check that owns the requirement, not only from an unrelated later equality).
import inspect  # noqa: E402 - the round 12D CR block is appended; existing tests stay unchanged
import sys  # noqa: E402


def _fresh(x):
    """Equal values, new string objects (a JSON round trip)."""
    return json.loads(json.dumps(x))


def _intern(x):
    """Equal values, every string the one interned object."""
    if isinstance(x, str):
        return sys.intern(x)
    if isinstance(x, list):
        return [_intern(v) for v in x]
    if isinstance(x, dict):
        return {_intern(k): _intern(v) for k, v in x.items()}
    return x


def _has(out, text):
    return any(text in str(x) for x in out)


def test_k_round12d_validators_take_their_bindings_by_keyword_only():
    """A go_ref / hash / edge is never bound by position (a swapped positional argument cannot pass)."""
    t = _tp()
    for name, kws in (("_adopted_problem", ("go_ref", "adoption", "rec_sha256")),
                      ("policy_halt_record", ("go_ref", "stage_a_sha256")),
                      ("verify_policy_halt", ("go_ref", "stage_a_sha256", "adoption", "allowed")),
                      ("adoption_problems", ("expected", "facts", "current_go_ref", "policy_halts")),
                      ("go_stage2_problems", ("go_ref", "stage", "action", "current", "required")),
                      ("_acceptance2_problems", ("file_config_id", "dir_go_id", "current_go", "work_root", "linked",
                                                 "legacy_configs", "halt_configs", "adoption", "predecessor",
                                                 "policy_halt_configs"))):
        ps = inspect.signature(getattr(t, name)).parameters
        assert all(ps[k].kind is inspect.Parameter.KEYWORD_ONLY for k in kws), name


# ------------------------------------------------------------------- R3: _adopted_problem (bridge / waiver GO)
def _ap(rec_go, *, go=G2, e=_DEFAULT, sha=_DEFAULT, cfg="cj", kind="bridge"):
    e = edge() if e is _DEFAULT else e
    s = ADOPTED[kind][cfg] if sha is _DEFAULT else sha
    return _fn("_adopted_problem")(kind, {"go_ref": rec_go}, {"config_id": cfg}, go_ref=go, adoption=e, rec_sha256=s)


def test_k_adopted_problem_accepts_exactly_the_edge_named_predecessor_record():
    assert _ap(G1) is None and _ap(G1, cfg="cl", kind="waiver") is None
    assert _ap(_fresh(G1), go=_fresh(G2), e=_fresh(edge()), sha=_fresh(ADOPTED["bridge"]["cj"])) is None
    assert _ap(_intern(G1), go=_intern(G2), e=_intern(edge()), sha=_intern(ADOPTED["bridge"]["cj"])) is None
    for pred, cur in (("GO-G5", "GO-G2"), ("GO-G5", "GO-G9")):     # the current GO sorts below / above its predecessor
        assert _ap(pred, go=cur, e=dict(edge(), predecessor_go_ref=pred)) is None, (pred, cur)


def test_k_adopted_problem_refuses_a_cycle_another_go_or_other_bytes():
    assert _ap(G1, go=G1) is not None and _ap(G1, go=_fresh(G1)) is not None       # G1 adopting G1 (cycle)
    for rec_go in ("GO-G0", "GO-G9", G2, None):                                      # below / above / current / none
        assert _ap(rec_go) is not None, rec_go
    for sha in (H("0"), H("f"), None):
        assert _ap(G1, sha=sha) is not None, sha
    e = edge()
    e["adopted"]["bridge"]["cj"] = "not-a-sha"
    assert _ap(G1, e=e, sha="not-a-sha") is not None                # the edge's own text never makes a non-hash pass
    e = edge()
    e["adopted"]["bridge"].pop("cj")
    assert "does not adopt a bridge of cj" in _ap(G1, e=e)
    assert "malformed adoption edge" in _ap(G1, e={})               # a malformed edge refuses, never raises


# ------------------------------------------------------------------------------- R2/R5: loss and record
def test_k_policy_halt_loss_is_exact_and_never_a_completion():
    i = ph_identity()
    i["done"] = DONE[:5]                                            # 5 done + 1 error (odd: 5 | 1 == 5, 5 ^ 1 == 4)
    loss = _fn("policy_halt_loss")(i)
    assert loss["completed_calibration"] is False and loss["cap_eligible"] is False and loss["derived_cap"] is None
    assert (loss["observed"], loss["done"], loss["quarantined_error"], loss["unrun"]) == (6, 5, 1, 2)


def test_k_policy_halt_record_binds_the_recomputed_hashes():
    f = ph_facts()
    rec = _fn("policy_halt_record")(f, ph_identity(), go_ref=G2, stage_a_sha256=H("3"))
    assert rec["verified_sha256"] == dict(sorted(f["sha256"].items())) and len(rec["verified_sha256"]) == 3


def _vph(rec=_DEFAULT, f=None, i=None, *, go=G2, sa=_DEFAULT, e=_DEFAULT):
    i = ph_identity() if i is None else i
    f = dict(ph_facts(), entries=["batch_000.json", "report_session-000.json", "session-000",
                                  "policy_halt_retention.json"]) if f is None else f
    sa = H("3") if sa is _DEFAULT else sa
    rec = _fn("policy_halt_record")(f, i, go_ref=go, stage_a_sha256=sa) if rec is _DEFAULT else rec
    return _fn("verify_policy_halt")(rec, f, i, go_ref=go, stage_a_sha256=sa, adoption=edge() if e is _DEFAULT else e,
                                     allowed=(i.get("config_id"),))


def test_k_verify_policy_halt_binds_the_current_go_and_stage_a():
    assert _vph() == []
    f = dict(ph_facts(), entries=["batch_000.json", "report_session-000.json", "session-000",
                                  "policy_halt_retention.json"])
    rec = _fn("policy_halt_record")(f, ph_identity(), go_ref=G2, stage_a_sha256=H("3"))
    assert _fn("verify_policy_halt")(_fresh(rec), _fresh(f), _fresh(ph_identity()), go_ref=_fresh(G2),
                                     stage_a_sha256=_fresh(H("3")), adoption=_fresh(edge()), allowed=("ct",)) == []
    assert _fn("verify_policy_halt")(_intern(rec), _intern(f), _intern(ph_identity()), go_ref=_intern(G2),
                                     stage_a_sha256=_intern(H("3")), adoption=_intern(edge()), allowed=("ct",)) == []
    for k, v in (("go_ref", "GO-G0"), ("go_ref", "GO-G9"), ("stage_a_sha256", H("0")), ("stage_a_sha256", H("f"))):
        assert _has(_vph(rec=dict(rec, **{k: v})), "the retention names GO"), (k, v)
    assert _vph(sa="not-a-sha")                                     # a non-hash stage A never binds, even echoed
    assert _has(_vph(rec=None), "the retention record is not a record")
    assert _has(_vph(rec=rec, i={}), "malformed retention facts")     # malformed identity: refuses, never raises


# -------------------------------------------------------------------------- R2: policy_halt_problems
def _ph_build(done=DONE, qe=QE, pend=PEND, job=None):
    """A consistent synthetic (facts, identity) for any id partition: done 4 killed then survived, qe error."""
    i = ph_identity()
    job = qe[0] if job is None else job
    labels = {j: ("killed" if n < 4 else "survived") for n, j in enumerate(done)}
    labels.update({j: "error" for j in qe})
    cnt = {k: list(labels.values()).count(k) for k in ("killed", "survived", "error")}
    reason = f"policy_halt:x: {job}"
    i.update(done=list(done), quarantined_error=list(qe), pending=list(pend), job_id=job, labels=cnt,
             state_stop_reason=reason, stop={"kind": "policy_halt", "detail": f"calibration batch stopped: {reason}"},
             accounting={"K": cnt["killed"], "S": cnt["survived"], "T": 0, "P": len(pend), "Q": len(qe),
                         "N": len(done) + len(qe) + len(pend)})
    results = {j: {"label": labels[j], "exec_status": "ok"} for j in done}
    results.update({j: {"label": "error", "exec_status": "policy_halt:x"} for j in qe})
    f = ph_facts()
    f["state"].update(stop_reason=reason, batch=list(done) + list(qe) + list(pend), done=list(done),
                      quarantined=list(qe), pending=list(pend), labels=labels, results=results)
    f["report"].update(stop=dict(i["stop"]), accounting_v2=dict(i["accounting"]))
    return f, i


def _ph_refuses(mut, text=None, **kw):
    f, i = _ph_build()
    mut(f, i)
    out = php(f, i, **kw)
    assert out and (text is None or _has(out, text)), (text, out)


def test_k_policy_halt_valid_tables_pass_any_object_identity_or_size():
    f, i = _ph_build()
    assert php(f, i) == [] and php(f, i, adoption=edge()) == []
    assert php(_fresh(f), _fresh(i), adoption=_fresh(edge())) == []
    assert php(_intern(f), _intern(i), adoption=_intern(edge())) == []
    big = [format(n, "032x") for n in range(1, 301)]                # 300 observed ids (ints above the small-int cache)
    assert php(*_ph_build(done=big[:-1], qe=big[-1:], pend=[J("f")])) == []


def _set_reason(r):
    def m(f, i):
        f["state"]["stop_reason"] = r
        i["state_stop_reason"] = r
    return m


PH_K_CASES = [
    ("shape_missing", lambda f, i: i.pop("src_root"), "the exact table shape"),
    ("canonical_1", lambda f, i: f.update(work_root_canonical=1), "the work root"),
    ("report_cfg_lo", lambda f, i: f["report"].update(config_id="ca"), "another config's"),
    ("report_cfg_hi", lambda f, i: f["report"].update(config_id="cz"), "another config's"),
    ("table_stop_none", lambda f, i: (i.update(stop=None), f["report"].update(stop=None)),
     "the table's stop is not a policy halt"),
    ("table_stop_lo", lambda f, i: (i.update(stop={"kind": "abc"}), f["report"].update(stop={"kind": "abc"})),
     "the table's stop is not a policy halt"),
    ("table_stop_hi", lambda f, i: (i.update(stop={"kind": "zzz"}), f["report"].update(stop={"kind": "zzz"})),
     "the table's stop is not a policy halt"),
    ("stopped_1", lambda f, i: f["state"].update(stopped=1), "stop reason"),
    ("stopped_false", lambda f, i: f["state"].update(stopped=False), "stop reason"),
    ("reason_lo", lambda f, i: f["state"].update(stop_reason=f"policy_halt:a: {QE[0]}"), "stop reason"),
    ("reason_hi", lambda f, i: f["state"].update(stop_reason=f"policy_halt:z: {QE[0]}"), "stop reason"),
    ("reason_not_policy_halt", _set_reason(f"other: {QE[0]}"), "stop reason"),
    ("reason_not_the_job", _set_reason("policy_halt:x"), "stop reason"),
    ("batch_lo", lambda f, i: (i.update(batch_id="005"), f["state"].update(batch_id="004")), "another batch"),
    ("batch_hi", lambda f, i: (i.update(batch_id="005"), f["state"].update(batch_id="006")), "another batch"),
    ("spec_lo", lambda f, i: f["state"].update(manifest_sha256=H("0")), "batch spec bytes"),
    ("spec_hi", lambda f, i: f["state"].update(manifest_sha256=H("f")), "batch spec bytes"),
    ("screening_lo", lambda f, i: f["report"]["screening"].update(state_sha256=H("0")), "report's state_sha256"),
    ("screening_hi", lambda f, i: f["report"]["screening"].update(state_sha256=H("f")), "report's state_sha256"),
    ("batch_extra", lambda f, i: f["state"].update(batch=f["state"]["batch"] + [J("c")]), "id partition"),
    ("quarantined_empty", lambda f, i: f["state"].update(quarantined=[]), "id partition"),
    ("pending_extra", lambda f, i: f["state"].update(pending=PEND + [J("c")]), "id partition"),
    ("labels_none", lambda f, i: f["state"].update(labels=None), "labels / results are not exactly"),
    ("results_none", lambda f, i: f["state"].update(results=None), "labels / results are not exactly"),
    ("done_label_error", lambda f, i: (f["state"]["labels"].update({DONE[0]: "error"}),
                                       f["state"]["results"][DONE[0]].update(label="error"),
                                       i["labels"].update(killed=3, error=2)), "a done id is not"),
    ("qe_label_lo", lambda f, i: (f["state"]["labels"].update({QE[0]: "aaa"}),
                                  f["state"]["results"][QE[0]].update(label="aaa")), "the quarantined id is not error"),
    ("qe_label_hi", lambda f, i: (f["state"]["labels"].update({QE[0]: "zzz"}),
                                  f["state"]["results"][QE[0]].update(label="zzz")), "the quarantined id is not error"),
    ("exec_lo", lambda f, i: f["state"]["results"][DONE[0]].update(exec_status="a"), "clean exec status"),
    ("exec_hi", lambda f, i: f["state"]["results"][DONE[0]].update(exec_status="z"), "clean exec status"),
    ("label_flip_both", lambda f, i: (f["state"]["labels"].update({DONE[0]: "survived"}),
                                      f["state"]["results"][DONE[0]].update(label="survived")), "labels {"),
    ("halted_result_lo", lambda f, i: (f["state"]["labels"].update({QE[0]: "aaa"}),
                                       f["state"]["results"][QE[0]].update(label="aaa")),
     "the halted job's result is not"),
    ("halted_result_hi", lambda f, i: (f["state"]["labels"].update({QE[0]: "zzz"}),
                                       f["state"]["results"][QE[0]].update(label="zzz")),
     "the halted job's result is not"),
    ("done_timeout", lambda f, i: (f["state"]["labels"].update({DONE[0]: "timeout"}),
                                   f["state"]["results"][DONE[0]].update(label="timeout")), "T is not 0"),
    ("table_T1", lambda f, i: (i["accounting"].update(T=1), f["report"]["accounting_v2"].update(T=1)), "T is not 0"),
    ("table_T_neg", lambda f, i: (i["accounting"].update(T=-1), f["report"]["accounting_v2"].update(T=-1)),
     "T is not 0"),
    ("attempt_hi", lambda f, i: f.update(attempt_id=J("f")), "the halted attempt"),
    ("stage_b_lo", lambda f, i: f["report"]["go_stage"].update(sha256=H("0")), "recorded G1 stage B"),
    ("stage_b_hi", lambda f, i: f["report"]["go_stage"].update(sha256=H("f")), "recorded G1 stage B"),
    ("reports_none", lambda f, i: f.update(reports=[]), "exactly one is allowed"),
    ("entry_missing", lambda f, i: f.update(entries=["batch_000.json", "report_session-000.json"]),
     "only its G1 files are allowed"),
    ("entry_extra", lambda f, i: f.update(entries=f["entries"] + ["derived_cap.json"]),
     "only its G1 files are allowed (extra"),
    ("batch_001", lambda f, i: f.update(session_entries=["batch_000_state.json", "batch_001_state.json"]),
     "no later batch"),
    ("write_once", lambda f, i: f.update(entries=f["entries"] + ["policy_halt_retention.json"]), "write-once"),
]


@pytest.mark.parametrize("case,mut,text", PH_K_CASES, ids=[c[0] for c in PH_K_CASES])
def test_k_policy_halt_single_defects_refuse_with_their_reason(case, mut, text):
    _ph_refuses(mut, text)


def test_k_policy_halt_partition_and_label_sets_are_exact():
    for extra in (J("c"), "z" * 32):                                # sorts inside / after the observed ids
        f, i = _ph_build()
        f["state"]["labels"][extra] = "killed"
        i["labels"]["killed"] += 1
        assert _has(php(f, i), "labels / results are not exactly"), extra
        f, i = _ph_build()
        f["state"]["results"][extra] = {"label": "killed", "exec_status": "ok"}
        assert _has(php(f, i), "labels / results are not exactly"), extra
    upper = "A" * 32                                                # not a lowercase 32-hex id, consistent everywhere
    assert _has(php(*_ph_build(done=DONE[:-1] + [upper])), "the table's id partition is malformed")
    assert _has(php(*_ph_build(pend=PEND + [DONE[0]])), "the table's id partition is malformed")   # done AND pending
    assert _has(php(*_ph_build(qe=[QE[0], J("c")])), "the table's id partition is malformed")     # 2 quarantined
    assert _has(php(*_ph_build(qe=[J("c"), QE[0]], job=QE[0])), "the table's id partition is malformed")  # job 2nd


def test_k_policy_halt_a_label_outside_killed_survived_error_is_refused_by_the_label_check():
    """FAIL_CLOSED_REDUNDANT proof (L925 `sum(got) > len(labels)` mutant): such a label is refused at L920."""
    for lab in ("foo", "import_invalid"):
        f, i = _ph_build()
        f["state"]["labels"][DONE[0]] = lab
        f["state"]["results"][DONE[0]]["label"] = lab
        i["labels"]["killed"] -= 1
        assert _has(php(f, i), "a done id is not killed / survived"), lab


EDGE_TRIAL_CASES = [
    ("trial_none", lambda e: e.update(trial=None)),
    ("cfg_lo", lambda e: e["trial"].update(config_id="ca")), ("cfg_hi", lambda e: e["trial"].update(config_id="cz")),
    ("report_lo", lambda e: e["trial"].update(report_sha256=H("0"))),
    ("report_hi", lambda e: e["trial"].update(report_sha256=H("f"))),
    ("state_lo", lambda e: e["trial"].update(state_sha256=H("0"))),
    ("state_hi", lambda e: e["trial"].update(state_sha256=H("f"))),
    ("pred_lo", lambda e: e.update(predecessor_go_ref="GO-A")),
    ("pred_hi", lambda e: e.update(predecessor_go_ref="GO-Z")),
    ("stage_b_lo", lambda e: e.update(predecessor_stage_b_sha256=H("0"))),
    ("stage_b_hi", lambda e: e.update(predecessor_stage_b_sha256=H("f"))),
]


def test_k_policy_halt_edge_must_name_this_trial_and_g1_stage_b():
    for case, mut in EDGE_TRIAL_CASES:
        f, i = _ph_build()
        e = edge()
        mut(e)
        assert _has(php(f, i, adoption=e), "the adoption edge does not name this trial"), case


# ------------------------------------------------------------------------------ R3: adoption_problems
def _consistent(e):
    """The predecessor disk facts and retained-policy-halt table that exactly match an edge ``e``."""
    a, b = g1_records()
    idn, ad, tr = e["predecessor_identities"], e["adopted"], e["trial"]
    for r in (a, b):
        r.update(go_ref=e["predecessor_go_ref"], **{k: idn.get(k) for k in ("driver_sha256", "timeout_policy_sha256",
                                                                              "plan_sha256", "source_manifest_sha256")})
    b.update(stage_a_sha256=e["predecessor_stage_a_sha256"], bridge_sha256=copy.deepcopy(ad["bridge"]),
             waiver_sha256=copy.deepcopy(ad["waiver"]), acceptance_sha256=copy.deepcopy(ad["acceptance"]),
             configs=[tr.get("config_id"), "cd"])
    f = {"stage": {"A": {"sha256": e["predecessor_stage_a_sha256"], "record": a},
                   "B": {"sha256": e["predecessor_stage_b_sha256"], "record": b}},
         "go_dir_entries": ["stage_A.json", "stage_B.json"],
         "acceptance_dir_entries": sorted(f"{c}.json" for c in ad["acceptance"]), "adopted": copy.deepcopy(ad),
         "trial": dict(tr), "plan_sha256": idn.get("plan_sha256")}
    ph = {tr.get("config_id"): {"report_sha256": tr.get("report_sha256"), "state_sha256": tr.get("state_sha256"),
                                "go_ref": e["predecessor_go_ref"], "go_stage_b_sha256": e["predecessor_stage_b_sha256"],
                                **{k: idn.get(k) for k in ("driver_sha256", "timeout_policy_sha256", "plan_sha256",
                                                           "probe_sha256")}}}
    return f, ph


def _ad(e, *, go=G2, fm=None, phm=None):
    """adoption_problems for an edge that IS the reviewed table, with consistent facts (then fm / phm applied)."""
    f, ph = _consistent(e)
    if fm:
        fm(f)
    if phm:
        phm(ph)
    return _fn("adoption_problems")(copy.deepcopy(e), expected=copy.deepcopy(e), facts=f, current_go_ref=go,
                                    policy_halts=ph)


def _em(fn):
    e = edge()
    fn(e)
    return e


def test_k_adoption_valid_edges_pass_any_object_identity_or_order():
    assert _ad(edge()) == []
    f, ph = _consistent(edge())
    assert _fn("adoption_problems")(_fresh(edge()), expected=_fresh(edge()), facts=_fresh(f),
                                    current_go_ref=_fresh(G2), policy_halts=_fresh(ph)) == []
    assert _fn("adoption_problems")(_intern(edge()), expected=_intern(edge()), facts=_intern(f),
                                    current_go_ref=_intern(G2), policy_halts=_intern(ph)) == []
    assert _ad(_em(lambda e: e.update(predecessor_go_ref="GO-G5")), go="GO-G2") == []      # current sorts below
    assert _ad(_em(lambda e: e.update(predecessor_go_ref="GO-G0")), go="GO-G2") == []      # current sorts above


def test_k_adoption_cycle_and_empty_current_go_refuse():
    assert _has(_ad(edge(), go=_fresh(G1)), "cycle")
    assert _has(_ad(edge(), go=""), "cycle")


REVIEWED_TABLE_CASES = [
    ("identity_extra", lambda e: e["predecessor_identities"].update(extra=H("1"))),
    ("identity_missing", lambda e: e["predecessor_identities"].pop("plan_rel")),
    ("kind_extra", lambda e: e["adopted"].update(other={"cx": H("1")})),
    ("kind_non_hex", lambda e: e["adopted"]["bridge"].update(cj="zz")),
    ("kind_empty", lambda e: e["adopted"].update(bridge={}, acceptance={"cl": H("9")})),
    ("trial_extra", lambda e: e["trial"].update(extra=1)),
]


def test_k_adoption_a_malformed_reviewed_table_refuses_even_when_everything_matches_it():
    for case, mut in REVIEWED_TABLE_CASES:
        assert _has(_ad(_em(mut)), "the reviewed adoption table is malformed"), case
    for case, mut in (("expected_none", None), ("expected_missing", lambda e: e.pop("trial")),
                      ("expected_extra", lambda e: e.update(extra=1)),
                      ("adopted_none", lambda e: e.update(adopted=None)),
                      ("trial_none", lambda e: e.update(trial=None)),
                      ("trial_missing", lambda e: e["trial"].pop("state_sha256")),
                      ("kind_missing", lambda e: e["adopted"].pop("waiver"))):
        x = None if mut is None else _em(mut)
        e = edge() if case.startswith("expected") else copy.deepcopy(x)
        out = _fn("adoption_problems")(e, expected=x, facts=facts(), current_go_ref=G2, policy_halts=halts())
        assert _has(out, "the reviewed adoption table is malformed"), (case, out)


def test_k_adoption_edge_shape_is_named():
    for case, e in (("none", None), ("missing", _em(lambda e: e.pop("trial"))),
                    ("extra", _em(lambda e: e.update(x=1)))):
        out = adoption(e=e)
        assert out and out[0].startswith("adoption keys "), (case, out)


def test_k_adoption_acceptances_are_exactly_the_bridge_and_waiver_configs():
    for case, mut in (("acc_missing", lambda e: e["adopted"]["acceptance"].pop("cl")),
                      ("acc_extra", lambda e: e["adopted"]["acceptance"].update(cx=H("9"))),
                      ("bridge_waiver_overlap", lambda e: e["adopted"]["waiver"].update(cj=H("7")))):
        assert _has(_ad(_em(mut)), "the adopted acceptances are not exactly"), case


ADOPT_FACT_K_CASES = [
    ("A_bytes_hi", lambda f: f["stage"]["A"].update(sha256=H("f"))),
    ("B_bytes_hi", lambda f: f["stage"]["B"].update(sha256=H("f"))),
    ("A_extra_key", lambda f: f["stage"]["A"]["record"].update(extra=1)),
    ("B_missing_key", lambda f: f["stage"]["B"]["record"].pop("reviewer_decision_ref")),
    ("A_schema_lo", lambda f: f["stage"]["A"]["record"].update(schema="s1-t15c-go-stage/0")),
    ("A_go_lo", lambda f: f["stage"]["A"]["record"].update(go_ref="GO-A")),
    ("A_stage_B", lambda f: f["stage"]["A"]["record"].update(stage="B")),
    ("B_stage_A", lambda f: f["stage"]["B"]["record"].update(stage="A")),
    ("A_ops_lo", lambda f: f["stage"]["A"]["record"].update(operations=["a"])),
    ("A_ops_hi", lambda f: f["stage"]["A"]["record"].update(operations=["zz"])),
    ("A_driver_hi", lambda f: f["stage"]["A"]["record"].update(driver_sha256=H("f"))),
    ("B_stage_a_hi", lambda f: f["stage"]["B"]["record"].update(stage_a_sha256=H("f"))),
    ("go_dir_short", lambda f: f.update(go_dir_entries=["stage_A.json"])),
    ("acc_dir_short", lambda f: f.update(acceptance_dir_entries=["cj.json"])),
    ("plan_hi", lambda f: f.update(plan_sha256=H("f"))),
]


def test_k_adoption_predecessor_disk_facts_single_defects():
    for case, mut in ADOPT_FACT_K_CASES:
        assert _ad(edge(), fm=mut), case
    assert _has(_ad(edge(), fm=lambda f: f["stage"]["A"].update(record=None)), "is not an exact")
    out = _ad(edge(), fm=lambda f: f["stage"]["B"]["record"].update(configs=5))
    assert _has(out, "malformed adoption facts")                    # refuses, never raises


def test_k_adoption_the_halt_table_must_match_the_edge():
    for k, vals in (("report_sha256", (H("0"), H("f"))), ("state_sha256", (H("0"), H("f"))),
                    ("go_ref", ("GO-A", "GO-Z")), ("go_stage_b_sha256", (H("0"), H("f"))),
                    ("driver_sha256", (H("0"), H("f"))), ("probe_sha256", (H("0"), H("f")))):
        for v in vals:
            out = _ad(edge(), phm=lambda ph: ph["ct"].update({k: v}))
            assert _has(out, "the retained policy-halt table does not match"), (k, v)


def test_k_adoption_an_empty_halt_table_is_refused():
    """FAIL_CLOSED_REDUNDANT proof (L1098 `len(ph) > 1` mutant): with no table entry the stage B binding (None) fails
    on the same line, so the table mismatch is still named."""
    for ph in ({}, None, []):
        assert _has(_fn("adoption_problems")(
            edge(), expected=edge(), facts=_consistent(edge())[0], current_go_ref=G2, policy_halts=ph),
            "the retained policy-halt table does not match"), ph


# --------------------------------------------------------------------------- R3: go_stage2_problems
def _g2x(rec, stage, *, action=None, config=None, cur=None, go=G2, required=("cj", "cl", "ct")):
    c = cur2(stage) if cur is None else cur
    c["config"] = config
    return _fn("go_stage2_problems")(rec, go_ref=go, stage=stage, action=action, current=c,
                                     required=None if required is None else list(required))


def _rc(stage, rm=None, cm=None):
    r, c = rec2(stage), cur2(stage)
    if rm:
        rm(r)
    if cm:
        cm(c)
    return r, c


def test_k_go_stage2_valid_records_pass_without_an_action_and_any_object_identity():
    for st, act, cfg in (("A", "retain-policy-halt", "ct"), ("B", "session", "cd")):
        assert _g2x(rec2(st), st) == []
        c = _fresh(cur2(st))
        c["config"] = cfg
        assert _fn("go_stage2_problems")(_fresh(rec2(st)), go_ref=_fresh(G2), stage=st, action=act, current=c,
                                         required=_fresh(["cj", "cl", "ct"])) == []


def test_k_go_stage2_required_prefix_needs_only_the_retained_config():
    r, c = _rc("B", rm=lambda r: r.update(acceptance_sha256={"ct": H("7")}))
    assert _g2x(r, "B", cur=c, required=["ct"]) == []               # retained == required (not a proper subset)
    r, c = _rc("B", rm=lambda r: r.update(acceptance_sha256={"cj": H("5"), "cl": H("6")}))
    assert _has(_g2x(r, "B", cur=c, required=["cj", "cl"]), "stage B configs")   # the trial not in the prefix


def test_k_go_stage2_large_allowlists_pass():
    req = ["cj", "cl", "ct"] + [f"r{n:03d}" for n in range(297)]
    cfgs = [f"c{n:03d}" for n in range(300)]
    r, c = _rc("B", rm=lambda r: r.update(configs=list(cfgs), acceptance_sha256={k: H("5") for k in req}),
               cm=lambda c: c.update(configs=list(cfgs)))
    assert _g2x(r, "B", cur=c, required=req) == []


GO2_K_CASES = [   # (stage, case, record mutation, current mutation, kwargs, reason or None)
    ("A", "missing_key", lambda r: r.pop("reviewer_decision_ref"), None, {}, "GO stage keys"),
    ("A", "extra_key", lambda r: r.update(x=1), None, {}, "are not ['adoption'"),
    ("A", "empty_go", lambda r: r.update(go_ref=""), None, {"go": ""}, "GO stage go_ref"),
    ("B", "stage_A_in_B", lambda r: r.update(stage="A"), None, {}, None),
    ("B", "ops_lo", lambda r: r.update(operations=["a"]), None, {}, None),
    ("B", "ops_extra_action", lambda r: r.update(operations=["session", "retain-policy-halt"]), None,
     {"action": "retain-policy-halt"}, "stage B does not authorize retain-policy-halt"),
    ("A", "roots_extra", lambda r: r["roots"].update(x="X"), None, {}, "canonical roots"),
    ("A", "roots_none", lambda r: r.update(roots=None), None, {}, "canonical roots"),
    ("A", "cur_root_int", lambda r: r["roots"].update(work_root="5"), lambda c: c["roots"].update(work_root=5), {},
     "canonical roots"),
    ("A", "root_empty", lambda r: r["roots"].update(work_root=""), lambda c: c["roots"].update(work_root=""), {},
     "canonical roots"),
    ("A", "rec_root_int", lambda r: r["roots"].update(work_root=5), lambda c: c["roots"].update(work_root="5"), {},
     "canonical roots"),
    ("A", "driver_non_hex", lambda r: r.update(driver_sha256="nothex"), lambda c: c.update(driver_sha256="nothex"),
     {}, "another driver_sha256"),
    ("A", "driver_int", lambda r: r.update(driver_sha256=5), lambda c: c.update(driver_sha256=5), {},
     "another driver_sha256"),
    ("A", "plan_lo", lambda r: r.update(plan_sha256=H("0")), None, {}, "another plan_sha256"),
    ("A", "plan_hi", lambda r: r.update(plan_sha256=H("f")), None, {}, "another plan_sha256"),
    ("A", "inventory_non_hex", lambda r: r.update(inventory_sha256={"cj": "zz"}),
     lambda c: c.update(inventory_sha256={"cj": "zz"}), {}, "inventory_sha256"),
    ("A", "inventory_empty", lambda r: r.update(inventory_sha256={}), lambda c: c.update(inventory_sha256={}), {},
     "inventory_sha256"),
    ("A", "reviewer_blank", lambda r: r.update(reviewer_decision_ref="   "), None, {}, "no reviewer_decision_ref"),
    ("A", "reviewer_none", lambda r: r.update(reviewer_decision_ref=None), None, {}, "no reviewer_decision_ref"),
    ("A", "plan_pred_lo", None, lambda c: c.update(plan_predecessor_sha256=H("0")), {}, "predecessor_plan"),
    ("A", "plan_pred_hi", None, lambda c: c.update(plan_predecessor_sha256=H("f")), {}, "predecessor_plan"),
    ("A", "cur_adoption_none", None, lambda c: c.update(adoption=None), {}, "predecessor_plan"),
    ("A", "configs_none", lambda r: r.update(configs=None), None, {}, "stage A configs"),
    ("A", "configs_other_both", lambda r: r.update(configs={"retain-policy-halt": ["cd"]}),
     lambda c: c.update(configs={"retain-policy-halt": ["cd"]}), {}, "stage A configs"),
    ("A", "two_retained", lambda r: r.update(configs={"retain-policy-halt": ["ct", "cu"]}),
     lambda c: c.update(configs={"retain-policy-halt": ["ct", "cu"]}, policy_halts=dict(halts(), cu=halts()["ct"])),
     {}, "stage A configs"),
    ("A", "no_retained", lambda r: r.update(configs={"retain-policy-halt": []}),
     lambda c: c.update(configs={"retain-policy-halt": []}, policy_halts={}), {}, "stage A configs"),
    ("B", "bounds_none", lambda r: r.update(bounds=None), lambda c: c.update(bounds=None), {}, "stage B bounds"),
    ("B", "bounds_cur_partial", None, lambda c: c.update(bounds={"continuation_reserve_s": 1050.0}), {},
     "stage B bounds"),
    ("B", "required_none", None, None, {"required": None}, "stage B configs"),
    ("B", "required_none_acc", None, None, {"required": None}, "must bind the acceptance sha256"),
    ("B", "configs_none", lambda r: r.update(configs=None), None, {}, "stage B configs"),
    ("B", "configs_dup", lambda r: r.update(configs=["cd", "cd"]), lambda c: c.update(configs=["cd", "cd"]), {},
     "stage B configs"),
    ("B", "configs_lo", lambda r: r.update(configs=["ca"]), None, {}, "stage B configs"),
    ("B", "configs_hi", lambda r: r.update(configs=["cz"]), None, {}, "stage B configs"),
    ("B", "configs_adopted", lambda r: r.update(configs=["cj", "cd"]), lambda c: c.update(configs=["cj", "cd"]), {},
     "stage B configs"),
    ("B", "stage_a_int", lambda r: r.update(stage_a_sha256=5), lambda c: c.update(stage_a_sha256=5), {},
     "another stage A record"),
    ("B", "stage_a_hi", lambda r: r.update(stage_a_sha256=H("f")), None, {}, "another stage A record"),
    ("B", "bridge_non_hex", lambda r: r.update(bridge_sha256={"cj": "zz"}),
     lambda c: (c.update(bridge_sha256={"cj": "zz"}), c["adoption"]["adopted"]["bridge"].update(cj="zz")), {},
     "stage B binds other bridge_sha256"),
    ("B", "cur_bridge_other", None, lambda c: c.update(bridge_sha256={"cj": H("0")}), {},
     "stage B binds other bridge_sha256"),
    ("B", "retention_non_hex", lambda r: r.update(retention_sha256={"ct": "zz"}),
     lambda c: c.update(retention_sha256={"ct": "zz"}), {}, "retention_sha256"),
    ("B", "retention_extra", lambda r: r.update(retention_sha256={"ct": H("4"), "cx": H("4")}),
     lambda c: c.update(retention_sha256={"ct": H("4"), "cx": H("4")}), {}, "retention_sha256"),
    ("B", "retention_empty", lambda r: r.update(retention_sha256={}), lambda c: c.update(retention_sha256={}), {},
     "retention_sha256"),
    ("B", "acc_none", lambda r: r.update(acceptance_sha256=None), None, {}, "must bind the acceptance sha256"),
    ("B", "acc_other_same_size", lambda r: r.update(acceptance_sha256={"cj": H("5"), "cl": H("6"), "cx": H("7")}),
     None, {}, "must bind the acceptance sha256"),
    ("B", "acc_non_hex", lambda r: r["acceptance_sha256"].update(ct="zz"), None, {},
     "must bind the acceptance sha256"),
    ("B", "required_dup", None, None, {"required": ["cj", "cl", "ct", "ct"]}, "must bind the acceptance sha256"),
]


def _go2_case(stage, case, rm, cm, kw, text):
    r, c = _rc(stage, rm, cm)
    out = _g2x(r, stage, cur=c, **kw)
    assert out and (text is None or _has(out, text)), (stage, case, out)


@pytest.mark.parametrize("stage,case,rm,cm,kw,text", GO2_K_CASES, ids=[f"{c[0]}-{c[1]}" for c in GO2_K_CASES])
def test_k_go_stage2_single_defects_refuse_with_their_reason(stage, case, rm, cm, kw, text):
    _go2_case(stage, case, rm, cm, kw, text)


def test_k_go_stage2_unknown_stages_are_named():
    for st, rs in (("0", "A"), ("AA", "B"), ("C", "B")):
        out = _g2x(rec2(rs), st)
        assert _has(out, "GO stage keys") and _has(out, "unknown stage"), (st, out)
    assert _has(_g2x({**rec2("A"), 1: 2}, "A"), "malformed GO stage record")   # refuses, never raises


# ------------------------------------------------------------------- R4: acceptance (v1 under G2, and /2)
def test_k_a_v1_acceptance_of_an_ordinary_config_still_passes_under_the_edge():
    t = _tp()
    rep = {"config_id": "cd", "policy_version": t.POLICY_VERSION, "plan": {"sha256": H("2")}, "driver_sha256": H("f"),
           "manifest": {"sha256": H("5")}, "stop": None, "go_ref": G2, "accounting_v2": {"T": 0}}
    f = {"path": "W/cd/report.json", "sha256": H("c"), "under_work_root": True, "state_sha256_ok": True, "report": rep}
    rec = {"schema": t.ACCEPT_SCHEMA, "reviewer": "codex", "config_id": "cd", "work_root": "W",
           "report_path": f["path"], "report_sha256": H("c"), "disposition": "accepted_clean",
           "source_manifest_sha256": H("5"), "plan_sha256": H("2"), "driver_sha256": H("f"),
           "policy_version": t.POLICY_VERSION, "go_ref": G2, "decision_ref": "d"}
    kw = dict(file_config_id="cd", dir_go_id=G2, current_go=G2, work_root="W", adoption=edge(),
              policy_halt_configs=("ct",))
    assert _fn("acceptance_problems")(rec, f, **kw) == []
    assert _fn("acceptance_problems")(dict(rec, schema="s1-t15c-acceptance/3"), f, **kw)   # an unknown schema


def acc2_cl():
    """A valid /2 acceptance of the adopted retained timeout halt (cl)."""
    t = _tp()
    rec, f, e, _, _ = acc2_inputs("cj")
    for x in (rec, f["report"]):
        x["config_id"] = "cl"
    rec.pop("bridge_path")
    rec.pop("bridge_sha256")
    f["report"]["stop"] = {"kind": "timeout"}
    f["path"] = rec["report_path"] = "W/cl/report.json"
    rec.update(disposition="accepted_retained_halt", waiver_path="W/cl/w.json", waiver_sha256=H("7"),
               policy_version=t.LEGACY_POLICY_VERSION)
    rec["adoption"]["adopted_acceptance_sha256"] = ADOPTED["acceptance"]["cl"]
    linked = {"path": "W/cl/w.json", "sha256": H("7"), "ok": True}
    pred = {"acceptance_sha256": ADOPTED["acceptance"]["cl"], "problems": []}
    return rec, f, e, linked, pred


def _a2(rec, f, e, ln, p, *, file=_DEFAULT, dir_go=G2, cur=G2, legacy=("cj",), halt=("cl",), phc=("ct",)):
    return _fn("acceptance_problems")(rec, f, file_config_id=rec.get("config_id") if file is _DEFAULT else file,
                                      dir_go_id=dir_go, current_go=cur, work_root="W", linked=ln,
                                      legacy_configs=legacy, halt_configs=halt, adoption=e, predecessor=p,
                                      policy_halt_configs=phc)


def _inputs(cfg):
    return acc2_cl() if cfg == "cl" else acc2_inputs(cfg)


def test_k_acceptance2_valid_records_pass_any_object_identity():
    for cfg in ("ct", "cj", "cl"):
        assert _a2(*_inputs(cfg)) == [], cfg
        x = [_fresh(v) for v in _inputs(cfg)]
        assert _a2(*x, file=_fresh(cfg), dir_go=_fresh(G2), cur=_fresh(G2)) == [], cfg
        x = [_intern(v) for v in _inputs(cfg)]
        x[0]["schema"] = _tp().ACCEPT_SCHEMA_V2                    # the module's own object
        assert _a2(*x, file=_intern(cfg), dir_go=_intern(G2), cur=_intern(G2)) == [], cfg


def test_k_acceptance2_a_current_go_below_its_predecessor_is_valid():
    for cfg in ("ct", "cj"):
        rec, f, e, ln, p = _inputs(cfg)
        e["predecessor_go_ref"] = rec["origin_go_ref"] = rec["adoption"]["predecessor_go_ref"] = "GO-G5"
        f["report"]["go_ref"] = "GO-G5"
        assert _a2(rec, f, e, ln, p) == [], cfg


def _acc_case(cfg, mut, text=None, **kw):
    rec, f, e, ln, p = _inputs(cfg)
    r = mut(rec, f, e, ln, p)
    if isinstance(r, dict):
        kw = dict(kw, **r)
    if "e" in kw:
        e = kw.pop("e")
    out = _a2(rec, f, e, ln, p, **kw)
    assert out and (text is None or _has(out, text)), (cfg, text, out)


def _fresh_all(rec, f, e, ln, p):
    """Replace every record in place with an equal-but-distinct copy (including the disposition string)."""
    for x in (rec, f, e, ln, p):
        if isinstance(x, dict):
            y = _fresh(x)
            x.clear()
            x.update(y)


ACC2_K_CASES = [   # (config, case, mutation -> optional kwargs, reason or None)
    ("ct", "extra_key", lambda r, f, e, ln, p: r.update(x=1), "the exact s1-t15c-acceptance/2 schema"),
    ("ct", "no_decision_ref", lambda r, f, e, ln, p: r.pop("decision_ref"), "the exact s1-t15c-acceptance/2 schema"),
    ("ct", "reviewer_lo", lambda r, f, e, ln, p: r.update(reviewer="aaa"), "schema / reviewer"),
    ("ct", "file_lo", lambda r, f, e, ln, p: {"file": "ca"}, "the file name's config id"),
    ("ct", "file_hi", lambda r, f, e, ln, p: {"file": "cz"}, "the file name's config id"),
    ("ct", "rec_go_hi", lambda r, f, e, ln, p: r.update(go_ref="GO-G3"), "acceptance go_ref"),
    ("ct", "dir_hi", lambda r, f, e, ln, p: (r.update(go_ref="GO-G3"), {"dir_go": "GO-G3"})[1], "acceptance go_ref"),
    ("ct", "dir_lo", lambda r, f, e, ln, p: (r.update(go_ref="GO-G0"), {"dir_go": "GO-G0"})[1], "acceptance go_ref"),
    ("ct", "no_edge", lambda r, f, e, ln, p: {"e": None}, "needs the current GO's validated adoption edge"),
    ("ct", "pred_none", lambda r, f, e, ln, p: (e.update(predecessor_go_ref=None), r.update(origin_go_ref=None),
                                                r["adoption"].update(predecessor_go_ref=None),
                                                f["report"].update(go_ref=None)), "cycle"),
    ("ct", "cycle_fresh", lambda r, f, e, ln, p: (r.update(go_ref=_fresh(G1)),
                                                  {"dir_go": _fresh(G1), "cur": _fresh(G1)})[1], "cycle"),
    ("ct", "origin_lo", lambda r, f, e, ln, p: r.update(origin_go_ref="GO-A"), "origin_go_ref"),
    ("ct", "link_missing_key", lambda r, f, e, ln, p: r["adoption"].pop("predecessor_stage_b_sha256"),
     "is not exactly"),
    ("ct", "link_pred_lo", lambda r, f, e, ln, p: r["adoption"].update(predecessor_go_ref="GO-A"),
     "another predecessor GO"),
    ("ct", "link_pred_hi", lambda r, f, e, ln, p: r["adoption"].update(predecessor_go_ref="GO-Z"),
     "another predecessor GO"),
    ("ct", "link_stage_b_hi", lambda r, f, e, ln, p: r["adoption"].update(predecessor_stage_b_sha256=H("f")),
     "another predecessor GO"),
    ("ct", "under_root_1", lambda r, f, e, ln, p: f.update(under_work_root=1), "report_path"),
    ("cj", "report_lo", lambda r, f, e, ln, p: r.update(report_sha256=H("0")), "report_sha256 does not recompute"),
    ("cj", "report_hi", lambda r, f, e, ln, p: r.update(report_sha256=H("f")), "report_sha256 does not recompute"),
    ("ct", "state_ok_1", lambda r, f, e, ln, p: f.update(state_sha256_ok=1), "state sha256"),
    ("ct", "rep_cfg_lo", lambda r, f, e, ln, p: f["report"].update(config_id="ca"), "another config's"),
    ("ct", "rep_cfg_hi", lambda r, f, e, ln, p: f["report"].update(config_id="cz"), "another config's"),
    ("cj", "edge_acc_non_hex", lambda r, f, e, ln, p: (e["adopted"]["acceptance"].update(cj="nothex"),
                                                       r["adoption"].update(adopted_acceptance_sha256="nothex"),
                                                       p.update(acceptance_sha256="nothex")),
     "the adopted G1 acceptance of cj"),
    ("cj", "link_acc_hi", lambda r, f, e, ln, p: r["adoption"].update(adopted_acceptance_sha256=H("f")),
     "the adopted G1 acceptance of cj"),
    ("cj", "pred_acc_hi", lambda r, f, e, ln, p: p.update(acceptance_sha256=H("f")),
     "the adopted G1 acceptance of cj"),
    ("cj", "legacy_stop", lambda r, f, e, ln, p: f["report"].update(stop={"kind": "timeout"}),
     "accepted_legacy_clean is only"),
    ("cj", "legacy_stop_fresh", lambda r, f, e, ln, p: (f["report"].update(stop={"kind": "timeout"}),
                                                        _fresh_all(r, f, e, ln, p)), "accepted_legacy_clean is only"),
    ("cj", "not_legacy_cfg", lambda r, f, e, ln, p: {"legacy": ("cx",)}, "accepted_legacy_clean is only"),
    ("cj", "bridge_not_adopted", lambda r, f, e, ln, p: e["adopted"].update(bridge={}),
     "accepted_legacy_clean is only"),
    ("cj", "policy_lo", lambda r, f, e, ln, p: (r.update(policy_version="a3-t15cp2-policy/0"),
                                                f["report"].update(policy_version="a3-t15cp2-policy/0")),
     "accepted_legacy_clean is only"),
    ("cj", "policy_hi", lambda r, f, e, ln, p: (r.update(policy_version="a3-t15cp2-policy/9"),
                                                f["report"].update(policy_version="a3-t15cp2-policy/9")),
     "accepted_legacy_clean is only"),
    ("cl", "halt_stop_lo", lambda r, f, e, ln, p: f["report"].update(stop={"kind": "policy_halt"}),
     "accepted_retained_halt is only"),
    ("cl", "halt_stop_hi", lambda r, f, e, ln, p: f["report"].update(stop={"kind": "zzz"}),
     "accepted_retained_halt is only"),
    ("cl", "halt_stop_fresh", lambda r, f, e, ln, p: (f["report"].update(stop={"kind": "policy_halt"}),
                                                      _fresh_all(r, f, e, ln, p)), "accepted_retained_halt is only"),
    ("cl", "not_halt_cfg", lambda r, f, e, ln, p: {"halt": ("cx",)}, "accepted_retained_halt is only"),
    ("cl", "waiver_not_adopted", lambda r, f, e, ln, p: e["adopted"].update(waiver={}),
     "accepted_retained_halt is only"),
    ("ct", "trial_T1_fresh", lambda r, f, e, ln, p: (f["report"]["accounting_v2"].update(T=1),
                                                     _fresh_all(r, f, e, ln, p)),
     "accepted_retained_policy_halt is only"),
    ("ct", "not_policy_halt_cfg", lambda r, f, e, ln, p: {"phc": ("cx",)}, "accepted_retained_policy_halt is only"),
    ("ct", "trial_cfg_lo", lambda r, f, e, ln, p: e["trial"].update(config_id="ca"),
     "accepted_retained_policy_halt is only"),
    ("ct", "trial_cfg_hi", lambda r, f, e, ln, p: e["trial"].update(config_id="cz"),
     "accepted_retained_policy_halt is only"),
    ("ct", "stop_lo", lambda r, f, e, ln, p: f["report"].update(stop={"kind": "abc"}),
     "accepted_retained_policy_halt is only"),
    ("ct", "T_neg", lambda r, f, e, ln, p: f["report"]["accounting_v2"].update(T=-1),
     "accepted_retained_policy_halt is only"),
    ("ct", "report_bytes_lo", lambda r, f, e, ln, p: (f.update(sha256=H("0")), r.update(report_sha256=H("0"))),
     "accepted_retained_policy_halt is only"),
    ("ct", "report_bytes_hi", lambda r, f, e, ln, p: (f.update(sha256=H("f")), r.update(report_sha256=H("f"))),
     "accepted_retained_policy_halt is only"),
    ("ct", "rep_go_lo", lambda r, f, e, ln, p: f["report"].update(go_ref="GO-A"), "the G1 driver / plan / policy"),
    ("ct", "rep_go_hi", lambda r, f, e, ln, p: f["report"].update(go_ref="GO-Z"), "the G1 driver / plan / policy"),
    ("ct", "driver_lo", lambda r, f, e, ln, p: (r.update(driver_sha256=H("0")), f["report"].update(
        driver_sha256=H("0"))), "the G1 driver / plan / policy"),
    ("ct", "plan_lo", lambda r, f, e, ln, p: (r.update(plan_sha256=H("0")), f["report"]["plan"].update(
        sha256=H("0"))), "the G1 driver / plan / policy"),
    ("ct", "plan_hi", lambda r, f, e, ln, p: (r.update(plan_sha256=H("f")), f["report"]["plan"].update(
        sha256=H("f"))), "the G1 driver / plan / policy"),
    ("ct", "policy_mod_lo", lambda r, f, e, ln, p: f["report"]["timeout_policy"].update(sha256=H("0")),
     "the G1 driver / plan / policy"),
    ("ct", "policy_mod_hi", lambda r, f, e, ln, p: f["report"]["timeout_policy"].update(sha256=H("f")),
     "the G1 driver / plan / policy"),
    ("ct", "link_retention_hi", lambda r, f, e, ln, p: r["adoption"].update(retention_sha256=H("f")),
     "the adoption link's retention_sha256"),
    ("ct", "linked_ok_1", lambda r, f, e, ln, p: ln.update(ok=1), "the retention does not pass"),
    ("ct", "linked_not_ok", lambda r, f, e, ln, p: ln.update(ok=False), "the retention does not pass"),
    ("ct", "linked_sha_lo", lambda r, f, e, ln, p: ln.update(sha256=H("0")), "the retention does not pass"),
    ("ct", "linked_sha_hi", lambda r, f, e, ln, p: ln.update(sha256=H("f")), "the retention does not pass"),
    ("cj", "edge_acc_list", lambda r, f, e, ln, p: e["adopted"].update(acceptance=["cj"]),
     "malformed acceptance facts"),
]


@pytest.mark.parametrize("cfg,case,mut,text", ACC2_K_CASES, ids=[f"{c[0]}-{c[1]}" for c in ACC2_K_CASES])
def test_k_acceptance2_single_defects_refuse_with_their_reason(cfg, case, mut, text):
    _acc_case(cfg, mut, text)


def test_k_acceptance2_any_other_disposition_is_refused_by_the_disposition_check():
    """FAIL_CLOSED_REDUNDANT proof (the L1499 / L1535 / L1539 / L1543 ordering mutants route a non-/2 disposition
    into another branch): every such disposition is refused at L1484."""
    for cfg in ("ct", "cj", "cl"):
        for d in ("accepted_clean", "accepted_censored", "accepted_a", "accepted_retained_q", "accepted_z", "a", "zzz",
                  None, 1):
            rec, f, e, ln, p = _inputs(cfg)
            rec["disposition"] = d
            assert _has(_a2(rec, f, e, ln, p), "is not an adopted / retained disposition"), (cfg, d)
