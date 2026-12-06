"""Task 15c-P3 round 12 fix R2 (Codex review s1_p3_r12_60858131, R12-R2): the ten policy survivors dispositioned
FAIL_CLOSED_REDUNDANT, re-audited one at a time.

Each was argued "decision-masked": the refusal still happens elsewhere. Codex ruled that "the mutant refuses more" is
not enough and that lost or changed diagnostics are not automatically equivalent. Every one of these validators
RETURNS its problem list (it is the refusal text a G2 gate prints), so a mutant that adds, drops or changes a problem
on some input is observable. Each test below pins the original's problem list on such an input; it passes on the
original and fails on the mutant. These are DIAGNOSTIC kills (the accept / refuse decision is unchanged on these
inputs), labelled so separately from availability / safety kills in the r2 ledger.

Self-contained synthetic in-memory records (no filesystem, no Hypothesis, no network); nothing here depends on any
module's bytes. The builders mirror the round 12D policy tests' valid G1 predecessor / edge / trial shapes.
The last test records the runtime behaviour (CPython 3.12 single-character str cache) that the stage-name identity
EQUIVALENT dispositions of the policy ledger rest on.
"""
import copy
import json
import sys

import pytest

H = lambda c: c * 64                                   # noqa: E731 - a 64-hex value
I = lambda c: c * 32                                   # noqa: E731 - a 32-hex id
G1, G2 = "GO-G1", "GO-G2"
IDN = {"driver_sha256": H("1"), "timeout_policy_sha256": H("2"), "plan_rel": "plans/p.json", "plan_sha256": H("3"),
       "probe_sha256": H("4"), "source_manifest_sha256": H("5")}
ADOPTED = {"bridge": {"cj": H("6")}, "waiver": {"cl": H("7")}, "acceptance": {"cj": H("8"), "cl": H("9")}}
TRIAL = {"config_id": "ct", "report_sha256": H("a"), "state_sha256": H("b")}
DONE = [I(c) for c in "012345"]
QE = [I("e")]
PEND = [I("f"), I("d")]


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


def _has(out, text):
    return any(text in str(x) for x in out)


# ============================================================================ policy_halt_problems (L925, L948)
def ph_identity():
    t = _tp()
    reason = f"policy_halt:x: {QE[0]}"
    return {"config_id": "ct", "work_root": "W", "src_root": "S", "report_rel": "ct/r.json", "report_sha256": H("a"),
            "state_rel": "ct/s.json", "state_sha256": H("b"), "batch_spec_rel": "ct/b.json",
            "batch_spec_sha256": H("c"), "batch_id": "000", "job_id": QE[0], "attempt_id": I("9"),
            "stop": {"kind": "policy_halt", "detail": f"calibration batch stopped: {reason}"},
            "state_stop_reason": reason, "done": list(DONE), "quarantined_error": list(QE), "pending": list(PEND),
            "labels": {"killed": 4, "survived": 2, "error": 1},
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


def php(f, i, **kw):
    return _fn("policy_halt_problems")(f, i, allowed=(i.get("config_id"),), **kw)


def test_crc_policy_halt_the_synthetic_table_passes():
    assert php(ph_facts(), ph_identity()) == []


@pytest.mark.parametrize("label", ["foo", "import_invalid", "timeout"])
def test_crc_L925_a_label_outside_the_three_keeps_the_label_count_diagnostic(label):
    """tp 892e035d (L925 `sum(got.values()) != len(labels)` -> `>`): a done id labelled outside killed / survived /
    error, with the identity's per-label counts matching the remaining labels, is reported by BOTH the L920 label check
    and the L925 count check ("labels {...} are not {...}"); the mutant drops the second problem."""
    f, i = ph_facts(), ph_identity()
    f["state"]["labels"][DONE[0]] = label
    f["state"]["results"][DONE[0]]["label"] = label
    i["labels"]["killed"] -= 1                               # the counted labels now match the identity exactly
    out = php(f, i)
    assert _has(out, "a done id is not killed / survived"), out
    got = {"killed": 3, "survived": 2, "error": 1}
    assert f"labels {got} are not {i['labels']}" in out, out


def test_crc_L948_the_extra_entries_diagnostic_names_only_the_unexpected_entries():
    """tp c3bc4f85 (L948 `set(entries) - allowed` -> `^`): with one G1 file missing AND one foreign entry, the original
    reports exactly the foreign entry as extra; the symmetric difference would also list the missing allowed file."""
    t = _tp()
    for verifying in (False, True):
        f, i = ph_facts(), ph_identity()
        f["entries"] = ["junk.txt", "report_session-000.json", "session-000"] + \
            ([t.RETENTION_FILE] if verifying else [])
        out = php(f, i, verifying=verifying)
        msgs = [m for m in out if m.startswith("the config root holds ")]
        assert len(msgs) == 1 and msgs[0].endswith("(extra ['junk.txt'])"), out


# =================================================================================== adoption_problems (L1064..)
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


def adoption(e=None, f=None, ph=None, expected=None):
    e = edge() if e is None else e
    return _fn("adoption_problems")(copy.deepcopy(e), expected=copy.deepcopy(e if expected is None else expected),
                                    facts=facts() if f is None else f, current_go_ref=G2,
                                    policy_halts=halts() if ph is None else ph)


B_REC = f"the predecessor stage B record is not {G1}'s stage B"


def test_crc_adoption_the_synthetic_edge_passes():
    assert adoption() == []


def test_crc_L1064_a_stage_A_bytes_mismatch_still_checks_stage_B():
    """tp 2911c4da (L1064 `continue` -> `break`): stage A's bytes are wrong AND stage B's record names another GO; the
    original reports both stages, the mutant stops after A and loses the stage B problem."""
    f = facts()
    f["stage"]["A"]["sha256"] = H("0")
    f["stage"]["B"]["record"]["go_ref"] = "GO-X"
    out = adoption(f=f)
    assert _has(out, "the predecessor stage A bytes") and B_REC in out, out


def test_crc_L1069_a_non_exact_stage_A_record_still_checks_stage_B():
    """tp b98a9623 (L1069 `continue` -> `break`): stage A carries an adoption of its own (not an exact /1 record
    without adoption) AND stage B names another GO; the original reports both, the mutant loses stage B's."""
    f = facts()
    f["stage"]["A"]["record"]["adoption"] = {}
    f["stage"]["B"]["record"]["go_ref"] = "GO-X"
    out = adoption(f=f)
    assert _has(out, "the predecessor stage A is not an exact") and B_REC in out, out


def test_crc_L1098_an_empty_halt_table_is_always_reported_as_a_table_mismatch():
    """tp e8c21cf6 (L1098 `len(ph) != 1` -> `> 1`): an empty retained-policy-halt table is reported as such even when
    the reviewed edge's trial / stage B / identity values give the field comparisons nothing to differ on (None on
    both sides); the mutant only reports it through those field comparisons and so drops it here."""
    msg = "the retained policy-halt table does not match the adoption edge"
    assert msg in adoption(ph={}), "the valid edge with an empty table"
    e = edge()
    e.update(predecessor_go_ref=None, predecessor_stage_b_sha256=None)
    e["trial"].update(report_sha256=None, state_sha256=None)
    e["predecessor_identities"] = {k: None for k in IDN}
    for ph in ({}, []):                                       # an empty table, or a non-record table
        out = adoption(e=e, f={}, ph=ph)
        assert _has(out, "the predecessor stage B bytes") and msg in out, out


# =============================================================================== acceptance_problems (L1499..)
def acc2_inputs(cfg):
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


def acc2(rec, f, e, linked, pred):
    return _fn("acceptance_problems")(rec, f, file_config_id=rec.get("config_id"), dir_go_id=G2, current_go=G2,
                                      work_root="W", linked=linked, legacy_configs=("cj",), halt_configs=("cl",),
                                      adoption=e, predecessor=pred, policy_halt_configs=("ct",))


@pytest.mark.parametrize("cfg", ["ct", "cj"])
def test_crc_acceptance2_the_synthetic_records_pass(cfg):
    assert acc2(*acc2_inputs(cfg)) == []


BRANCH = {"legacy": "accepted_legacy_clean is only for", "halt": "accepted_retained_halt is only for",
          "policy": "accepted_retained_policy_halt is only for"}


# (config, a disposition outside DISPOSITIONS_V2, the mutants it separates)
OTHER_DISPOSITIONS = [
    ("ct", "a", "1ef2e134 L1535 `<=` takes the legacy branch"),
    ("ct", "accepted_a", "1ef2e134 L1535 `<=` takes the legacy branch"),
    ("cj", "accepted_m", "c3dfef7e L1539 `<=` / 16fd052c L1543 `<=` take the halt / policy-halt branch"),
    ("cj", "zzz", "34af6d61 L1499 `>=` (kind retention) / 0f8b14ca L1543 `>=` (policy-halt branch)"),
    ("cj", 5, "every ordering mutant raises TypeError (malformed acceptance facts)"),
    ("cj", None, "every ordering mutant raises TypeError (malformed acceptance facts)"),
]


@pytest.mark.parametrize("cfg,disp,why", OTHER_DISPOSITIONS,
                         ids=["ct-a", "ct-accepted_a", "cj-accepted_m", "cj-zzz", "cj-int5", "cj-None"])
def test_crc_acceptance2_another_disposition_is_refused_by_the_disposition_check_alone(cfg, disp, why):
    """tp 34af6d61 / 1ef2e134 / c3dfef7e / 0f8b14ca / 16fd052c (L1499, L1535, L1539, L1543 `==` -> an ordering): a
    disposition outside DISPOSITIONS_V2 is refused by the L1484 disposition check; the original takes NO
    disposition branch for it, keeps the adopted-kind link shape and never reports malformed facts. Each mutant adds a
    branch problem, swaps the link shape (kind) or raises TypeError for a non-str (reported as malformed facts)."""
    rec, f, e, linked, pred = acc2_inputs(cfg)
    rec["disposition"] = disp
    out = acc2(rec, f, e, linked, pred)
    assert _has(out, f"disposition {disp!r} is not an adopted / retained disposition"), out
    assert not any(_has(out, b) for b in BRANCH.values()), (why, out)
    assert not _has(out, "malformed acceptance facts"), (why, out)
    if cfg == "cj":                                          # the adopted-kind link of the cj record still fits
        assert not _has(out, "the adoption link"), (why, out)


# ============================================== runtime behaviour the stage-name identity EQUIVALENTs rest on
def test_crc_runtime_single_character_stage_names_are_one_object():
    """tp 1a36f03f (L1070) / c948fba7 (L1228): a record's 'stage' is JSON-decoded; on CPython 3.12 every length-1
    latin-1 str is one cached object however it is produced (literal, json decode with or without escapes, slice,
    join, chr), so an equal stage name is the identical object. Observed, interpreter-specific."""
    a, b = sys.intern("A"), sys.intern("B")
    for got, want in ((json.loads('"A"'), a), (json.loads('"\\u0042"'), b), (json.loads('{"stage": "A"}')["stage"], a),
                      ("xA"[1:], a), ("".join(["B"]), b), (chr(65), a), (bytes([66]).decode("ascii"), b)):
        assert got == want and got is want, (got, want)
