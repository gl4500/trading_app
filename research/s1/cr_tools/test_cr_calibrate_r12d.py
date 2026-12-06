"""A3 Task 15c-P3 round 12D: continuation D - the successor GO G2 adopting G1 (driver side, cr_calibrate.py).

Contract: .superpowers/sdd/s1_plan_addendum3/task-15cP3-r12D-spec.md (R1-R5 + binding amendments 1-6 + evidence
conditions). SYNTHETIC TOYS under pytest tmp_path for every write: a connected toy G1 (legacy bridge a, retained
timeout halt b, a policy-halted trial c, all under /1 GO records built from the toy's own files, run by the driver in
"G1 mode" - the v2p2 plan identity, as the G1 driver had) and its successor G2 (/2 stage A adopting it, the
retain-policy-halt write, /2 acceptances, /2 stage B, then config d's session). The REAL G1 records under
C:/cr15c/w2 and the real coordination folder are only READ (hashes and strict parses), never written; no Cosmic Ray,
no S1 module, no harness child.
"""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

import cr_coord
import test_cr_calibrate_p3 as p3
from test_cr_calibrate import GUARD_ERROR, _drv, _run, factory, sha

GO1 = p3.GO
GO2 = "GO-T15CP3-G2-TOY"
REAL_WORK = Path("C:/cr15c/w2")
REAL_COORD = Path("C:/Users/gl450/.coordination/trading_app")
REAL = REAL_WORK.is_dir() and (REAL_COORD / "s1_t15c_policy2_go" / "s1-t15cp3-go-20261202").is_dir()


def _tp():
    return p3._tp()


def _fn(name):
    assert hasattr(_drv(), name), f"cr_calibrate.{name} exists"
    return getattr(_drv(), name)


def _tfn(name):
    assert hasattr(_tp(), name), f"cr_timeout_policy.{name} exists"
    return getattr(_tp(), name)


def _refusal():
    return (cr_coord.CoordError, _drv().HarnessRefused)


def _sig(fn, *names):
    """RED is an assertion: the round 12D parameter exists (never a TypeError on the pre-D code)."""
    import inspect
    params = inspect.signature(fn).parameters
    assert all(n in params for n in names), (fn.__name__, names)
    return fn


def _builder():
    import importlib.util
    assert importlib.util.find_spec("build_sampling_v2p3") is not None, "the successor builder exists"
    import build_sampling_v2p3
    return build_sampling_v2p3


def _plans() -> Path:
    return Path(_drv().__file__).resolve().parent / "plans"


def _rd(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _wr(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")
    return Path(p)


# ====================================================================================== the connected toy world
def _g1_mode(m):
    """The driver as G1 ran it: the v2p2 plan identity, no successor predecessor_plan (TEST-ONLY simulation of the
    frozen G1 driver; the round 12D driver requires the v2p3 successor plan)."""
    d = _drv()
    m.setattr(d, "P3_PLAN_SCHEMA", d.P2_PLAN_SCHEMA)
    m.setattr(d, "P3_PLAN_VERSION", d.P2_PLAN_VERSION)
    m.setattr(d, "_successor_pin_problems", lambda plan, plan_path: [])     # G1's plan had no predecessor_plan
    m.setattr(d, "_check_stage", p3.g1_check_stage)      # r12 fix R1: G1 ran under /1 GOs (frozen G1 gate, simulated)


def _attempt(job):
    return hashlib.sha256(("attempt" + job).encode()).hexdigest()[:32]


def _halt_factory(job, calls=None):
    """factory() whose ``job`` returns the guard error (a policy halt), with its guard / classification / attempt
    records (the attempt identity a retention verifies)."""
    base = factory(screen={job: GUARD_ERROR}, calls=calls)

    def make(cfg):
        inner = base(cfg)

        def seam(item, copy_root, job_dir):
            if item["job_id"] == job:
                p3.job_identity(Path(job_dir), job, _attempt(job))
            return inner(item, copy_root, job_dir)
        seam.synthetic = True
        return seam
    return make


class World:
    pass


def g1_world(tmp_path, monkeypatch, *, halt_at=18) -> World:
    """Toy G1: configs a (legacy bridge), b (retained timeout halt), c (policy halt at calibration position
    ``halt_at``), d (config 4) - G1 stage A / B (/1), bridge, waiver, the two G1 acceptances, c's halted session."""
    for name in ("retain_policy_halt", "P3_PLAN_SCHEMA", "_adoption_facts"):
        _fn(name)                                         # RED as an assertion on the pre-D driver
    _builder()
    w = World()
    real_toy = p3.toy

    def toy4(tp_, **kw):
        kw["screens"] = ("a", "b", "c", "d")
        kw["g2"] = False                                 # r12 fix R1: the bare toy (G1 built below)
        root, its = real_toy(tp_, **kw)
        # the G1 plan is the toy's v2p2 plan (G1 ran with it); the successor v2p3 is kept for G2
        shutil.copyfile(tp_ / "plan.json", tp_ / "plan_g2.json")
        shutil.copyfile(tp_ / "plan_v2p2.json", tp_ / "plan.json")
        _g1_mode(m)                       # from here on, the driver runs as G1 did
        return root, its
    with monkeypatch.context() as m:
        m.setattr(p3, "toy", toy4)
        root, t, bp, wp, req, accept = p3._progression(tmp_path, m)
        plan = _rd(tmp_path / "plan.json")
        cal = next(c["calibration_batch"] for c in plan["configs"] if c["config"] == "s1_x/c")
        w.job = cal[halt_at]
        rep = p3.run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=_halt_factory(w.job), **t)
    assert rep["stop"]["kind"] == "policy_halt" and w.job in rep["stop"]["detail"], rep["stop"]
    w.root, w.t, w.bp, w.wp, w.req, w.tmp = root, t, bp, wp, req, tmp_path
    w.work, w.coord = tmp_path / "work", p3.coord(tmp_path)
    w.plan1, w.plan2 = tmp_path / "plan.json", tmp_path / "plan_g2.json"
    w.cal = cal
    return w


def _policy_halt_table(w) -> dict:
    c = w.work / "s1_x__c"
    st, rep = _rd(c / "session-000/batch_000_state.json"), _rd(c / "report_session-000.json")
    labels = {k: list(st["labels"].values()).count(k) for k in ("killed", "survived", "error")}
    acc = rep["accounting_v2"]
    return {"s1_x/c": {
        "config_id": "s1_x/c", "work_root": str(w.work), "src_root": str(w.root),
        "report_rel": "s1_x__c/report_session-000.json", "report_sha256": sha(c / "report_session-000.json"),
        "state_rel": "s1_x__c/session-000/batch_000_state.json",
        "state_sha256": sha(c / "session-000/batch_000_state.json"),
        "batch_spec_rel": "s1_x__c/batch_000.json", "batch_spec_sha256": sha(c / "batch_000.json"),
        "batch_id": "000", "job_id": w.job, "attempt_id": _attempt(w.job), "stop": rep["stop"],
        "state_stop_reason": st["stop_reason"], "done": st["done"], "quarantined_error": st["quarantined"],
        "pending": st["pending"], "labels": labels, "accounting": {k: acc[k] for k in ("K", "S", "T", "P", "Q", "N")},
        "go_ref": GO1, "go_stage_b_sha256": sha(w.coord / "s1_t15c_policy2_go" / GO1 / "stage_B.json"),
        "driver_sha256": rep["driver_sha256"], "timeout_policy_sha256": rep["timeout_policy"]["sha256"],
        "plan_sha256": rep["plan"]["sha256"], "probe_sha256": rep["probe_sha256"],
        "policy_version": rep["policy_version"], "operator_acceptance_ref": "operator-toy: D adopted, loss accepted",
        "campaign_planned_configs": 4}}


def _edge(w) -> dict:
    g = w.coord / "s1_t15c_policy2_go" / GO1
    acc = w.coord / "s1_t15c_policy2_acceptance" / GO1
    ph = w.policy_halts["s1_x/c"]
    b = _rd(g / "stage_B.json")
    return {"predecessor_go_ref": GO1, "predecessor_stage_a_sha256": sha(g / "stage_A.json"),
            "predecessor_stage_b_sha256": sha(g / "stage_B.json"),
            "predecessor_identities": {"driver_sha256": b["driver_sha256"],
                                       "timeout_policy_sha256": b["timeout_policy_sha256"],
                                       "plan_rel": str(w.plan1.resolve()), "plan_sha256": b["plan_sha256"],
                                       "probe_sha256": ph["probe_sha256"],
                                       "source_manifest_sha256": b["source_manifest_sha256"]},
            "adopted": {"bridge": {"s1_x/a": sha(w.bp)}, "waiver": {"s1_x/b": sha(w.wp)},
                        "acceptance": {"s1_x/a": sha(acc / "s1_x__a.json"), "s1_x/b": sha(acc / "s1_x__b.json")}},
            "trial": {"config_id": "s1_x/c", "report_sha256": ph["report_sha256"], "state_sha256": ph["state_sha256"]}}


def g2_stage(w, stage, **over) -> dict:
    """An s1-t15c-go-stage/2 record built from the toy's own files (as the reviewer / operator would)."""
    pd = _rd(w.plan2)
    names = [c["config"] for c in pd["configs"]]
    rec = {"schema": "s1-t15c-go-stage/2", "go_ref": GO2, "stage": stage,
           "roots": {"work_root": str(w.work.resolve()), "src_root": str(Path(w.root).resolve()),
                     "coord_root": str(w.coord.resolve())},
           "driver_sha256": sha(_drv().__file__), "timeout_policy_sha256": sha(_tp().__file__),
           "plan_sha256": sha(w.plan2), "inventory_sha256": {c["config"]: c["inventory_sha256"] for c in pd["configs"]},
           "source_manifest_sha256": sha(Path(w.root) / "research/s1/s1_evidence/a3/t15c_prep_hashes.txt"),
           "reviewer_decision_ref": "codex-toy-g2", "operator_authorization_ref": "operator-toy-g2",
           "adoption": w.edge}
    if stage == "A":
        rec.update(operations=["retain-policy-halt"], configs={"retain-policy-halt": ["s1_x/c"]},
                   bounds={"sampled_jobs": 0, "completions": 0})
    else:
        a = w.coord / "s1_t15c_policy2_go" / GO2 / "stage_A.json"
        req = ["s1_x/a", "s1_x/b", "s1_x/c"]
        rp = w.work / "s1_x__c" / "policy_halt_retention.json"
        rec.update(operations=["session"], configs=names[len(req):],
                   bounds={"max_events": 4, "max_cfg_admitted": 2, "guard_deadline_s": 240, "elapsed_slack_s": 45,
                           "continuation_reserve_s": 1050.0},
                   stage_a_sha256=sha(a) if a.is_file() else None,
                   bridge_sha256={"s1_x/a": sha(w.bp)}, waiver_sha256={"s1_x/b": sha(w.wp)},
                   retention_sha256={"s1_x/c": sha(rp) if rp.is_file() else None},
                   acceptance_sha256={c: sha(w.coord / "s1_t15c_policy2_acceptance" / GO2 / f"{c.replace('/', '__')}.json")
                                      for c in req
                                      if (w.coord / "s1_t15c_policy2_acceptance" / GO2 / f"{c.replace('/', '__')}.json").is_file()})
    rec.update(over)
    return rec


def write_g2_stage(w, stage, **over) -> Path:
    p = w.coord / "s1_t15c_policy2_go" / GO2 / f"stage_{stage}.json"
    if p.exists():
        p.unlink()
    return _wr(p, g2_stage(w, stage, **over))


def g2_kw(w, **kw) -> dict:
    out = dict(plan=w.plan2, _test_coord_root=w.coord, _test_policy_halts=w.policy_halts, _test_adoption=w.edge)
    out.update(kw)
    return out


def retain(w, **kw):
    return _fn("retain_policy_halt")(w.work, "s1_x/c", go_ref=kw.pop("go_ref", GO2), **g2_kw(w, **kw))


def g2_acceptance(w, cfg, **over) -> Path:
    """The successor GO's s1-t15c-acceptance/2 record of an adopted / retained config (as the reviewer would)."""
    croot = w.work / cfg.replace("/", "__")
    rp = croot / "report_session-000.json"
    rep = _rd(rp)
    disp = {"s1_x/a": "accepted_legacy_clean", "s1_x/b": "accepted_retained_halt",
            "s1_x/c": "accepted_retained_policy_halt"}[cfg]
    rec = {"schema": "s1-t15c-acceptance/2", "reviewer": "codex", "config_id": cfg, "work_root": str(w.work),
           "report_path": str(rp), "report_sha256": sha(rp), "disposition": disp,
           "source_manifest_sha256": rep["manifest"]["sha256"], "plan_sha256": rep["plan"]["sha256"],
           "driver_sha256": rep["driver_sha256"], "policy_version": rep["policy_version"], "go_ref": GO2,
           "decision_ref": "codex-toy-g2", "origin_go_ref": GO1}
    link = {"predecessor_go_ref": GO1, "predecessor_stage_b_sha256": w.edge["predecessor_stage_b_sha256"]}
    if cfg == "s1_x/c":
        r = croot / "policy_halt_retention.json"
        rec.update(retention_path=str(r), retention_sha256=sha(r) if r.is_file() else None)
        link["retention_sha256"] = rec["retention_sha256"]
    else:
        link["adopted_acceptance_sha256"] = w.edge["adopted"]["acceptance"][cfg]
        if cfg == "s1_x/a":
            rec.update(bridge_path=str(w.bp), bridge_sha256=sha(w.bp))
        else:
            rec.update(waiver_path=str(w.wp), waiver_sha256=sha(w.wp))
    rec["adoption"] = link
    rec.update(over)
    return _wr(w.coord / "s1_t15c_policy2_acceptance" / GO2 / f"{cfg.replace('/', '__')}.json", rec)


def g2_world(tmp_path, monkeypatch, *, through="B", **kw) -> World:
    """G1, then G2: tables, /2 stage A, the retention write, the three /2 acceptances and /2 stage B."""
    w = g1_world(tmp_path, monkeypatch, **kw)
    w.policy_halts = _policy_halt_table(w)
    w.edge = _edge(w)
    write_g2_stage(w, "A")
    if through == "A":
        return w
    w.retention = retain(w)
    for c in ("s1_x/a", "s1_x/b", "s1_x/c"):
        g2_acceptance(w, c)
    write_g2_stage(w, "B")
    return w


def run_d(w, calls=None, **kw):
    kw = g2_kw(w, **kw)
    kw.setdefault("_test_legacy_bridges", w.t["_test_legacy_bridges"])
    kw.setdefault("_test_retained_halts", w.t["_test_retained_halts"])
    return _run(w.root, w.work, "s1_x/d", go_ref=kw.pop("go_ref", GO2),
                _test_exec_factory=factory(calls=calls if calls is not None else []), **kw)


def no_work(w, calls) -> bool:
    return calls == [] and not (w.work / "s1_x__d").exists()


# ====================================================================================== the happy path (wiring)
def test_D_connected_g1_to_g2_stage_A_retention_acceptances_stage_B_and_config_4(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    rp = w.work / "s1_x__c" / "policy_halt_retention.json"
    assert rp.is_file() and _rd(rp) == w.retention
    calls = []
    rep = run_d(w, calls)
    assert rep["stop"] is None and calls, rep["stop"]
    e = rep["order"]["earlier"]
    assert e["s1_x/a"]["lineage"] == "legacy_bridge" and e["s1_x/a"]["status"] == "accepted_legacy_clean"
    assert e["s1_x/b"]["lineage"] == "retained_halt" and e["s1_x/b"]["status"] == "accepted_retained_halt"
    c = e["s1_x/c"]
    assert c["lineage"] == "retained_policy_halt" and c["status"] == "accepted_retained_policy_halt"
    assert c["retention_sha256"] == sha(rp)
    assert c["acceptance_sha256"] == sha(w.coord / "s1_t15c_policy2_acceptance" / GO2 / "s1_x__c.json")
    loss = c["loss"]
    assert loss["unrun_ids"] == w.cal[19:] and loss["unrun"] == 5 and loss["observed"] == 19
    assert loss["completed_calibration"] is False and loss["derived_cap"] is None
    assert loss["campaign_planned_configs"] == 4 and loss["completed_config_statistics"] == "excluded"
    assert rep["go_stage"]["schema"] == "s1-t15c-go-stage/2" and rep["go_stage"]["adoption"] == w.edge


# =============================================================================== R1: the successor plan (real)
P2_SHA = "04985158b23e6137a8f3d50102f525c7e3b6dcf39f78e2e6d66a8633bf3299a8"
ALLOWED_TOP = {"schema", "plan_version", "status", "rebinder", "predecessor_plan"}       # independent of the builder


def test_R1_the_G1_plan_keeps_its_bytes_and_the_driver_reads_the_successor():
    assert sha(_plans() / "sampling_v2p2.json") == P2_SHA, "v2p2 is executed history: byte-identical"
    assert Path(_fn("PLAN_PATH")).name == "sampling_v2p3.json"
    assert Path(_fn("G1_PLAN_PATH")).resolve() == (_plans() / "sampling_v2p2.json").resolve()
    new = _rd(_fn("PLAN_PATH"))
    assert new["schema"] == "a3-t15cp3-sampling-v2p3/1" and new["plan_version"] == "2p3"
    assert new["predecessor_plan"] == {"path": "sampling_v2p2.json", "sha256": P2_SHA}
    assert sha(Path(_fn("PLAN_PATH")).parent / new["predecessor_plan"]["path"]) == P2_SHA
    assert new["driver"]["sha256"] == sha(_drv().__file__)
    assert new["timeout_policy"]["sha256"] == sha(_tp().__file__)
    assert _fn("plan_pin_problems")(new, _fn("PLAN_PATH")) == []


def test_R1_v2p3_differs_from_the_frozen_v2p2_only_in_the_named_allowlist():
    """Independent of the builder: a field-by-field comparison with the frozen v2p2 bytes."""
    old, new = _rd(_plans() / "sampling_v2p2.json"), _rd(_fn("PLAN_PATH"))
    assert new["schema"] == "a3-t15cp3-sampling-v2p3/1" and "predecessor_plan" in new, "the successor plan"
    changed = {k for k in set(old) | set(new) if old.get(k) != new.get(k)}
    assert changed <= ALLOWED_TOP | {"driver", "timeout_policy"}, changed
    assert {k: v for k, v in new["driver"].items() if k != "sha256"} == \
        {k: v for k, v in old["driver"].items() if k != "sha256"}
    assert {k: v for k, v in new["timeout_policy"].items() if k != "sha256"} == \
        {k: v for k, v in old["timeout_policy"].items() if k != "sha256"}
    assert [c["config"] for c in new["configs"]] == [c["config"] for c in old["configs"]] and len(old["configs"]) == 12
    for o, n in zip(old["configs"], new["configs"]):
        assert n == o, o["config"]                     # samples, order, eligibility, strata, inventories, preflight
    for k in ("bounds", "source", "scope", "predecessor", "planned_root", "probe", "classifier", "selection",
              "eligible_total", "diagnostic_children_ceiling", "eligibility", "builder", "supersedes",
              "algorithm_revision", "purpose"):
        assert new[k] == old[k], k
    assert new["bounds"]["cap_min_measurements"] == 24


def test_R1_the_builder_reproduces_the_successor_bytes_and_never_writes_over_v2p2(tmp_path):
    b = _builder()
    old = _plans() / "sampling_v2p2.json"
    new = b.rebind(_rd(old), old_rel="sampling_v2p2.json", old_sha256=P2_SHA)
    assert (json.dumps(new, indent=1) + "\n").encode("utf-8") == Path(_fn("PLAN_PATH")).read_bytes()
    assert new["rebinder"] == {"rel": "research/s1/cr_tools/build_sampling_v2p3.py", "sha256": sha(b.__file__)}
    with pytest.raises(AssertionError):
        b.main(["--old", str(old), "--out", str(old)])
    assert sha(old) == P2_SHA


def _pin_copy(tmp_path, mutate_new=None, mutate_old=None):
    _sig(_fn("plan_pin_problems"), "plan_path")
    assert "predecessor_plan" in _rd(_fn("PLAN_PATH")), "the successor plan"
    d = tmp_path / "plans"
    d.mkdir(exist_ok=True)
    old, new = _rd(_plans() / "sampling_v2p2.json"), _rd(_fn("PLAN_PATH"))
    if mutate_old:
        mutate_old(old)
    (d / "sampling_v2p2.json").write_bytes(
        (_plans() / "sampling_v2p2.json").read_bytes() if mutate_old is None else
        (json.dumps(old, indent=1) + "\n").encode("utf-8"))
    if mutate_old is not None:
        new["predecessor_plan"]["sha256"] = sha(d / "sampling_v2p2.json")
    if mutate_new:
        mutate_new(new)
    p = d / "sampling_v2p3.json"
    p.write_text(json.dumps(new, indent=1), encoding="utf-8")
    return new, p


def _first_cfg(p):
    return p["configs"][0]


PIN_CASES = [
    ("sample_reordered", lambda p: _first_cfg(p)["calibration_batch"].reverse(), None),
    ("eligible_changed", lambda p: _first_cfg(p)["eligible"].append("0" * 32), None),
    ("config_order", lambda p: p["configs"].reverse(), None),
    ("cap_floor_lowered", lambda p: p["bounds"].update(cap_min_measurements=18), None),
    ("budget_changed", lambda p: p["bounds"].update(session_length_s=1), None),
    ("planned_root", lambda p: p.update(planned_root="C:/cr15c/w3"), None),
    ("predecessor_halt_root", lambda p: p["predecessor"].update(root="C:/cr15c/w2/s1_trial"), None),
    ("inventory", lambda p: _first_cfg(p).update(inventory_sha256="0" * 64), None),
    ("probe_rebound", lambda p: p["probe"].update(sha256="0" * 64), None),
    ("driver_rel", lambda p: p["driver"].update(rel="research/s1/cr_tools/other.py"), None),
    ("policy_version_field", lambda p: p["timeout_policy"].update(version="timeout-nonkill/2"), None),
    ("added_key", lambda p: p.update(extra=1), None),
    ("schema_back_to_v2p2", lambda p: p.update(schema="a3-t15cp3-sampling-v2p2/1", plan_version="2p2"), None),
    ("predecessor_missing", lambda p: p.pop("predecessor_plan"), None),
    ("predecessor_extra_key", lambda p: p["predecessor_plan"].update(note="x"), None),
    ("predecessor_escape", lambda p: p["predecessor_plan"].update(path="../plans/sampling_v2p2.json"), None),
    ("predecessor_absolute", lambda p: p["predecessor_plan"].update(path="C:/cr15c/sampling_v2p2.json"), None),
    ("predecessor_subdir", lambda p: p["predecessor_plan"].update(path="sub/sampling_v2p2.json"), None),
    ("predecessor_stale_sha", lambda p: p["predecessor_plan"].update(sha256="0" * 64), None),
    ("predecessor_sha_int", lambda p: p["predecessor_plan"].update(sha256=1), None),
    ("predecessor_changed_bytes", None, lambda o: o["bounds"].update(cap_min_measurements=18)),
    ("predecessor_is_a_successor", None, lambda o: o.update(predecessor_plan={"path": "x.json", "sha256": "0" * 64})),
]


@pytest.mark.parametrize("case,mn,mo", PIN_CASES, ids=[c[0] for c in PIN_CASES])
def test_R1_the_plan_pins_refuse_any_drift_from_the_frozen_predecessor(tmp_path, case, mn, mo):
    new, p = _pin_copy(tmp_path, mn, mo)
    assert _fn("plan_pin_problems")(new, p), case


def test_R1_the_unmodified_copy_passes_the_same_check(tmp_path):
    new, p = _pin_copy(tmp_path)
    assert _fn("plan_pin_problems")(new, p) == []


def test_R1_the_G2_gate_refuses_a_plan_whose_predecessor_is_not_the_adopted_G1_plan(tmp_path, monkeypatch):
    b = _builder()
    w = g2_world(tmp_path, monkeypatch, through="A")
    alt = _rd(tmp_path / "plan_v2p2.json")
    alt["status"] = "another v2p2-shaped plan"
    (tmp_path / "plan_alt.json").write_text(json.dumps(alt, indent=1) + "\n", encoding="utf-8")
    other = b.rebind(alt, old_rel="plan_alt.json", old_sha256=sha(tmp_path / "plan_alt.json"))
    (tmp_path / "plan_g2b.json").write_text(json.dumps(other, indent=1) + "\n", encoding="utf-8")
    assert _fn("plan_pin_problems")(other, tmp_path / "plan_g2b.json") == [], "a well-formed successor in itself"
    write_g2_stage(w, "A", plan_sha256=sha(tmp_path / "plan_g2b.json"))
    with pytest.raises(_refusal(), match=r"predecessor_plan"):
        retain(w, plan=tmp_path / "plan_g2b.json")
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


# ======================================================================================== R2: retention record
def test_R2_the_retention_record_is_progression_only_with_its_loss_and_no_timeout(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    rec = retain(w)
    st = _rd(w.work / "s1_x__c/session-000/batch_000_state.json")
    assert rec["schema"] == "s1-t15c-policy-halt-retention/1" and rec["go_ref"] == GO2
    assert rec["stage_a_sha256"] == sha(w.coord / "s1_t15c_policy2_go" / GO2 / "stage_A.json")
    assert rec["disposition"] == "retained_policy_halt_progression_only"
    assert rec["grants"] == {"progression_only": True, "resolution": False, "retry": False, "resume": False,
                             "survivor_credit": False, "cap_eligible": False, "new_result": False}
    assert "event_key" not in rec and "timeouts_counted" not in rec
    assert rec["observed"]["done"] == st["done"] and len(st["done"]) == 18
    assert rec["observed"]["quarantined_error"] == [w.job] == st["quarantined"]
    assert rec["unrun_ids"] == st["pending"] == w.cal[19:]
    assert rec["observed"]["accounting"]["T"] == 0 and rec["stop"]["kind"] == "policy_halt"
    assert rec["loss"]["completed_calibration"] is False and rec["loss"]["derived_cap"] is None
    assert rec["origin"]["go_ref"] == GO1
    assert sorted(p.name for p in (w.work / "s1_x__c").iterdir()) == [
        "batch_000.json", "policy_halt_retention.json", "report_session-000.json", "session-000"]
    assert not list((w.work / "s1_x__c").rglob("*resolution*"))


def test_R2_an_attempted_overwrite_is_refused_and_keeps_the_bytes(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    retain(w)
    rp = w.work / "s1_x__c" / "policy_halt_retention.json"
    before = rp.read_bytes()
    with pytest.raises(_refusal()):
        retain(w)
    assert rp.read_bytes() == before


def test_R2_read_drift_between_preview_and_write_refuses_with_no_write(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    real = _fn("_policy_halt_facts")
    n = [0]

    def drifting(*a, **k):
        f = real(*a, **k)
        n[0] += 1
        if n[0] >= 2:                                  # the second (pre-write) read sees other bytes
            f["sha256"] = dict(f["sha256"], state="0" * 64)
        return f
    monkeypatch.setattr(_drv(), "_policy_halt_facts", drifting)
    with pytest.raises(_refusal()):
        retain(w)
    assert n[0] >= 2 and not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


def _mut_table(w, fn):
    t = json.loads(json.dumps(w.policy_halts))
    fn(t["s1_x/c"])
    return t


TABLE_CASES = [
    ("T_nonzero", lambda i: i["accounting"].update(T=1)),
    ("timeout_stop", lambda i: i.update(stop={"kind": "timeout", "detail": i["stop"]["detail"]})),
    ("stop_detail", lambda i: i["stop"].update(detail="other")),
    ("labels", lambda i: i["labels"].update(killed=i["labels"]["killed"] + 1)),
    ("unrun_order", lambda i: i["pending"].reverse()),
    ("done_order", lambda i: i.update(done=list(reversed(i["done"])))),
    ("attempt", lambda i: i.update(attempt_id="0" * 32)),
    ("report_sha", lambda i: i.update(report_sha256="0" * 64)),
    ("spec_sha", lambda i: i.update(batch_spec_sha256="0" * 64)),
    ("go_ref", lambda i: i.update(go_ref="GO-OTHER")),
    ("driver", lambda i: i.update(driver_sha256="0" * 64)),
    ("extra_key", lambda i: i.update(timeouts_counted=0)),
]


def test_R2_the_retention_refuses_any_fact_that_does_not_recompute(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    rp = w.work / "s1_x__c" / "policy_halt_retention.json"
    for case, fn in TABLE_CASES:
        with pytest.raises(_refusal()):
            retain(w, _test_policy_halts=_mut_table(w, fn))
        assert not rp.exists(), case
    two = dict(w.policy_halts, **{"s1_x/d": dict(w.policy_halts["s1_x/c"], config_id="s1_x/d")})
    with pytest.raises(_refusal()):
        retain(w, _test_policy_halts=two)                 # the table may name exactly one config
    assert not rp.exists()


@pytest.mark.parametrize("extra", ["derived_cap.json", "batch_001.json", "report_session-001.json", "notes.txt",
                                   "session-000/batch_000_resolution.json", "session-000/batch_001_state.json",
                                   "cap_measurements.json", "halt_waiver.json"])
def test_R2_an_extra_root_file_refuses_the_retention(tmp_path, monkeypatch, extra):
    w = g2_world(tmp_path, monkeypatch, through="A")
    (w.work / "s1_x__c" / extra).write_text("{}", encoding="utf-8")
    with pytest.raises(_refusal()):
        retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


@pytest.mark.parametrize("which", ["report_session-000.json", "session-000/batch_000_state.json", "batch_000.json"])
def test_R2_a_changed_G1_trial_file_refuses_the_retention(tmp_path, monkeypatch, which):
    w = g2_world(tmp_path, monkeypatch, through="A")
    p = w.work / "s1_x__c" / which
    p.write_bytes(p.read_bytes() + b"\n")
    with pytest.raises(_refusal()):
        retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


def test_R2_retention_needs_the_G2_stage_A_never_a_G1_stage_A(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    with pytest.raises(_refusal(), match=r"stage A"):
        retain(w, go_ref=GO1)                          # G1's /1 stage A authorizes only bridge-legacy / waive-halt
    (w.coord / "s1_t15c_policy2_go" / GO2 / "stage_A.json").unlink()
    with pytest.raises(_refusal(), match=r"stage A"):
        retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


def test_R2_the_retained_config_is_never_run_again(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    calls = []
    with pytest.raises(_refusal(), match=r"retained policy halt"):
        _run(w.root, w.work, "s1_x/c", go_ref=GO2, _test_exec_factory=factory(calls=calls), **g2_kw(w))
    assert calls == []


def test_R2_mixed_prefix_ledger_trial_counts_zero_and_locks_exactly_one(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    led = _fn("ledger_from_disk")(w.work, exclude=None)
    assert led["uncertain"] is None and led["used"] == 1, led
    assert led["events"] == [_rd(w.wp)["event_key"]], "only the adopted locks waiver; no duplicate source"
    assert all(e[0] != "s1_x/c" for e in led["events"]), "the policy halt is never a timeout event"


@pytest.mark.skipif(not REAL, reason="the real G1 records are not on this host")
def test_R2_real_mixed_prefix_ledger_read_only():
    _tfn("RETAINED_POLICY_HALTS")                      # the ledger is re-checked with the trial now retained
    led = _fn("ledger_from_disk")(REAL_WORK, exclude=None)
    assert led["uncertain"] is None and led["used"] == 1 and led["events"][0][0] == "s1_locks", led


def test_R2_the_timeout_waiver_table_is_unchanged():
    _tfn("RETAINED_POLICY_HALTS")
    rh = _tp().RETAINED_HALTS
    assert list(rh) == ["s1_locks"] and rh["s1_locks"]["counts"] == {"K": 17, "S": 2, "T": 1, "P": 4, "Q": 1}
    assert list(_tp().RETAINED_POLICY_HALTS) == ["s1_trial"]
    assert "s1_trial" not in rh and "s1_trial" not in _tp().LEGACY_BRIDGES


# ============================================================================= R3: G2 stage records (toy, gates)
def _expect_no_retention(w, over, case):
    write_g2_stage(w, "A", **over)
    with pytest.raises(_refusal()):
        retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists(), case


def _edge_with(edge, fn):
    e = json.loads(json.dumps(edge))
    fn(e)
    return e


STAGE_A_CASES = [
    ("wrong_stage_b", lambda w: {"adoption": _edge_with(w.edge, lambda e: e.update(
        predecessor_stage_b_sha256="0" * 64))}),
    ("extra_adopted", lambda w: {"adoption": _edge_with(w.edge, lambda e: e["adopted"]["bridge"].update(
        {"s1_x/d": "0" * 64}))}),
    ("missing_adopted", lambda w: {"adoption": _edge_with(w.edge, lambda e: e["adopted"]["acceptance"].pop("s1_x/b"))}),
    ("other_predecessor", lambda w: {"adoption": _edge_with(w.edge, lambda e: e.update(predecessor_go_ref="GO-OTHER"))}),
    ("second_predecessor", lambda w: {"adoption": _edge_with(w.edge, lambda e: e.update(predecessor_go_ref_2=GO1))}),
    ("edge_missing", lambda w: {"adoption": None}),
    ("edge_list", lambda w: {"adoption": [w.edge]}),
    ("ops_extra", lambda w: {"operations": ["retain-policy-halt", "bridge-legacy"]}),
    ("ops_session", lambda w: {"operations": ["session"]}),
    ("configs_extra", lambda w: {"configs": {"retain-policy-halt": ["s1_x/c", "s1_x/d"]}}),
    ("bounds_sampled", lambda w: {"bounds": {"sampled_jobs": 1, "completions": 0}}),
    ("bounds_bool", lambda w: {"bounds": {"sampled_jobs": False, "completions": 0}}),
    ("driver", lambda w: {"driver_sha256": "0" * 64}),
    ("policy_module", lambda w: {"timeout_policy_sha256": "0" * 64}),
    ("plan", lambda w: {"plan_sha256": sha(w.plan1)}),
    ("inventory_type", lambda w: {"inventory_sha256": {"s1_x/a": 1}}),
    ("schema_v1", lambda w: {"schema": "s1-t15c-go-stage/1"}),
    ("unknown_key", lambda w: {"retry": False}),
    ("ref_empty", lambda w: {"operator_authorization_ref": " "}),
]


def test_R3_the_G2_stage_A_gate_refuses_every_malformed_or_foreign_record(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    for case, fn in STAGE_A_CASES:
        _expect_no_retention(w, fn(w), case)
    a = w.coord / "s1_t15c_policy2_go" / GO2 / "stage_A.json"
    text = json.dumps(g2_stage(w, "A"), indent=1)
    a.write_text(text[:-1] + ', "go_ref": "' + GO2 + '"}', encoding="utf-8")        # a duplicate key
    with pytest.raises(_refusal(), match=r"strict JSON"):
        retain(w)
    write_g2_stage(w, "A")
    assert retain(w)["go_ref"] == GO2                         # the same world passes with the genuine record


@pytest.mark.parametrize("damage", ["g1_stage_A_bytes", "g1_stage_B_bytes", "g1_go_dir_extra", "g1_acc_dir_extra",
                                    "g1_acceptance_changed", "g1_plan_changed", "bridge_changed", "waiver_changed"])
def test_R3_the_edge_is_reverified_on_disk(tmp_path, monkeypatch, damage):
    w = g2_world(tmp_path, monkeypatch, through="A")
    g, acc = w.coord / "s1_t15c_policy2_go" / GO1, w.coord / "s1_t15c_policy2_acceptance" / GO1
    target = {"g1_stage_A_bytes": g / "stage_A.json", "g1_stage_B_bytes": g / "stage_B.json",
              "g1_acceptance_changed": acc / "s1_x__a.json", "g1_plan_changed": w.plan1,
              "bridge_changed": w.bp, "waiver_changed": w.wp}.get(damage)
    if target is not None:
        target.write_bytes(target.read_bytes() + b" ")
    elif damage == "g1_go_dir_extra":
        (g / "stage_C.json").write_text("{}", encoding="utf-8")
    else:
        (acc / "s1_x__c.json").write_text("{}", encoding="utf-8")
    with pytest.raises(_refusal()):
        retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


def test_R3_a_G2_that_adopts_a_G2_or_itself_is_refused(tmp_path, monkeypatch):
    """G3 whose edge points at the /2 G2 records: the predecessor must be a /1 record WITHOUT adoption (one hop)."""
    w = g2_world(tmp_path, monkeypatch, through="A")
    g2 = w.coord / "s1_t15c_policy2_go" / GO2
    write_g2_stage(w, "B")
    e3 = _edge_with(w.edge, lambda e: e.update(predecessor_go_ref=GO2,
                                               predecessor_stage_a_sha256=sha(g2 / "stage_A.json"),
                                               predecessor_stage_b_sha256=sha(g2 / "stage_B.json")))
    _wr(w.coord / "s1_t15c_policy2_go" / "GO-G3" / "stage_A.json", dict(g2_stage(w, "A"), go_ref="GO-G3",
                                                                       adoption=e3))
    with pytest.raises(_refusal(), match=r"one hop|predecessor"):
        retain(w, go_ref="GO-G3", _test_adoption=e3)
    _wr(w.coord / "s1_t15c_policy2_go" / GO1 / "stage_A2.json", {})            # (never read: canonical names only)
    (w.coord / "s1_t15c_policy2_go" / GO1 / "stage_A2.json").unlink()
    assert any("cycle" in x for x in _tfn("adoption_problems")(
        w.edge, expected=w.edge, facts={}, current_go_ref=GO1, policy_halts=w.policy_halts))
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


# ====================================================================== R3 / amendment 4: stage B and admission
STAGE_B_CASES = [
    ("trial_listed", lambda w: {"configs": ["s1_x/c", "s1_x/d"]}),
    ("trial_acceptance_omitted", lambda w: {"acceptance_sha256": {
        k: v for k, v in g2_stage(w, "B")["acceptance_sha256"].items() if k != "s1_x/c"}}),
    ("acceptance_stale", lambda w: {"acceptance_sha256": dict(g2_stage(w, "B")["acceptance_sha256"],
                                                              **{"s1_x/a": "0" * 64})}),
    ("retention_stale", lambda w: {"retention_sha256": {"s1_x/c": "0" * 64}}),
    ("retention_missing", lambda w: {"retention_sha256": {}}),
    ("stage_a_other", lambda w: {"stage_a_sha256": "0" * 64}),
    ("edge_differs_from_A", lambda w: {"adoption": _edge_with(w.edge, lambda e: e["trial"].update(
        state_sha256="0" * 64))}),
    ("bridge_other", lambda w: {"bridge_sha256": {"s1_x/a": "0" * 64}}),
    ("waiver_missing", lambda w: {"waiver_sha256": {}}),
    ("ops", lambda w: {"operations": ["session", "retain-policy-halt"]}),
    ("bounds", lambda w: {"bounds": dict(g2_stage(w, "B")["bounds"], max_events=5)}),
    ("schema_v1", lambda w: {"schema": "s1-t15c-go-stage/1"}),
    ("extra_key", lambda w: {"resume": False}),
]


def test_R3_the_G2_stage_B_gate_refuses_with_no_work(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    for case, fn in STAGE_B_CASES:
        write_g2_stage(w, "B", **fn(w))
        calls = []
        with pytest.raises(_refusal()):
            run_d(w, calls)
        assert no_work(w, calls), case
    write_g2_stage(w, "B")
    assert run_d(w)["stop"] is None


def test_R3_a_stage_B_cannot_admit_the_trial(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    write_g2_stage(w, "B", configs=["s1_x/c", "s1_x/d"])
    for cfg in ("s1_x/c", "s1_x/d"):
        calls = []
        with pytest.raises(_refusal()):
            _run(w.root, w.work, cfg, go_ref=GO2, _test_exec_factory=factory(calls=calls),
                 _test_legacy_bridges=w.t["_test_legacy_bridges"], _test_retained_halts=w.t["_test_retained_halts"],
                 **g2_kw(w))
        assert calls == []


def test_R3_a_changed_acceptance_or_retention_after_stage_B_refuses(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    for p in (w.coord / "s1_t15c_policy2_acceptance" / GO2 / "s1_x__c.json",
              w.work / "s1_x__c" / "policy_halt_retention.json"):
        saved = p.read_bytes()
        p.write_bytes(saved + b" ")
        calls = []
        with pytest.raises(_refusal()):
            run_d(w, calls)
        assert no_work(w, calls), p
        p.write_bytes(saved)
    assert run_d(w)["stop"] is None


def test_R3_drift_between_the_gate_and_admission_refuses_before_any_work(tmp_path, monkeypatch):
    """The bindings are recomputed just before the config root is created: a change after the order check refuses."""
    w = g2_world(tmp_path, monkeypatch)
    real = _fn("_check_order")
    acc = w.coord / "s1_t15c_policy2_acceptance" / GO2 / "s1_x__b.json"

    def order_then_drift(*a, **k):
        out = real(*a, **k)
        acc.write_bytes(acc.read_bytes() + b" ")
        return out
    monkeypatch.setattr(_drv(), "_check_order", order_then_drift)
    calls = []
    with pytest.raises(_refusal(), match=r"stage B"):
        run_d(w, calls)
    assert no_work(w, calls)


def test_R3_a_bridge_or_waiver_naming_a_third_go_refuses(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    for p in (w.bp, w.wp):
        saved = p.read_bytes()
        rec = json.loads(saved)
        rec["go_ref"] = "GO-THIRD"
        p.write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")
        calls = []
        with pytest.raises(_refusal()):
            run_d(w, calls)
        assert no_work(w, calls), p
        p.write_bytes(saved)


def test_R3_the_G1_bridge_never_passes_without_the_exact_edge(tmp_path, monkeypatch):
    """Without the edge the G1-bound bridge names another GO (no permissive GO-id set); with it only its exact sha."""
    w = g2_world(tmp_path, monkeypatch)
    legacy = w.t["_test_legacy_bridges"]["s1_x/a"]
    rec = _rd(w.bp)
    f = _fn("_bridge_facts")(w.work, legacy)
    tl = tuple(w.t["_test_legacy_bridges"])
    assert _tfn("verify_bridge")(rec, f, legacy, go_ref=GO2, allowed=tl)
    assert _tfn("verify_bridge")(rec, f, legacy, go_ref=GO2, allowed=tl, adoption=w.edge, rec_sha256=sha(w.bp)) == []
    assert _tfn("verify_bridge")(rec, f, legacy, go_ref=GO2, allowed=tl, adoption=w.edge, rec_sha256="0" * 64)
    assert _tfn("verify_bridge")(rec, f, legacy, go_ref=GO1, allowed=tl, adoption=w.edge, rec_sha256=sha(w.bp))


def test_R3_a_v1_GO_cannot_pass_a_retained_policy_halt(tmp_path, monkeypatch):
    """Under a /1 stage B (no adoption edge) the trial's retention never counts: refused before any work."""
    w = g2_world(tmp_path, monkeypatch)
    calls = []
    with pytest.raises(_refusal()):
        _run(w.root, w.work, "s1_x/d", go_ref=GO1, _test_exec_factory=factory(calls=calls),
             _test_legacy_bridges=w.t["_test_legacy_bridges"], _test_retained_halts=w.t["_test_retained_halts"],
             _test_stage_b_required=w.req, **g2_kw(w, plan=w.plan2))
    assert no_work(w, calls)


# ============================================================================= R4: G2 acceptance semantics (toy)
def g2_acc_rec(w, cfg):
    return _rd(w.coord / "s1_t15c_policy2_acceptance" / GO2 / f"{cfg.replace('/', '__')}.json")


ACC_CASES = [
    ("s1_x/c", "accepted_clean", lambda w: {"disposition": "accepted_clean"}),
    ("s1_x/c", "accepted_censored", lambda w: {"disposition": "accepted_censored"}),
    ("s1_x/c", "new_driver", lambda w: {"driver_sha256": "ab" * 32}),
    ("s1_x/c", "no_adoption_link", lambda w: {"adoption": "DROP"}),
    ("s1_x/c", "stale_link", lambda w: {"adoption": {"predecessor_go_ref": GO1, "retention_sha256": "0" * 64,
                                                     "predecessor_stage_b_sha256":
                                                         w.edge["predecessor_stage_b_sha256"]}}),
    ("s1_x/c", "other_origin", lambda w: {"origin_go_ref": GO2}),
    ("s1_x/c", "schema_v1", lambda w: {"schema": "s1-t15c-acceptance/1"}),
    ("s1_x/c", "extra_key", lambda w: {"retry": False}),
    ("s1_x/c", "retention_other", lambda w: {"retention_sha256": "0" * 64}),
    ("s1_x/a", "stale_adopted", lambda w: {"adoption": dict(g2_acc_rec(w, "s1_x/a")["adoption"],
                                                            adopted_acceptance_sha256="0" * 64)}),
    ("s1_x/a", "link_shape", lambda w: {"adoption": dict(g2_acc_rec(w, "s1_x/a")["adoption"], extra=1)}),
    ("s1_x/b", "wrong_disposition", lambda w: {"disposition": "accepted_legacy_clean"}),
    ("s1_x/b", "schema_v1", lambda w: {"schema": "s1-t15c-acceptance/1", "origin_go_ref": "DROP", "adoption": "DROP"}),
    ("s1_x/a", "bool_type", lambda w: {"report_sha256": True}),
]


def test_R4_the_G2_acceptances_refuse_every_wrong_claim_even_when_stage_B_rebinds_them(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    for cfg, case, fn in ACC_CASES:
        over = fn(w)
        drop = [k for k, v in over.items() if v == "DROP"]
        p = g2_acceptance(w, cfg, **{k: v for k, v in over.items() if v != "DROP"})
        if drop:
            rec = _rd(p)
            for k in drop:
                rec.pop(k)
            _wr(p, rec)
        write_g2_stage(w, "B")                         # the stage B binds the new bytes: only semantics refuse
        calls = []
        with pytest.raises(_refusal(), match=r"acceptance"):
            run_d(w, calls)
        assert no_work(w, calls), (cfg, case)
        g2_acceptance(w, cfg)
    write_g2_stage(w, "B")
    assert run_d(w)["stop"] is None


def test_R4_a_changed_G1_acceptance_is_refused_as_predecessor_evidence(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    p = w.coord / "s1_t15c_policy2_acceptance" / GO1 / "s1_x__b.json"
    rec = _rd(p)
    rec["decision_ref"] = "edited"
    _wr(p, rec)
    calls = []
    with pytest.raises(_refusal()):
        run_d(w, calls)
    assert no_work(w, calls)


def test_R4_the_driver_writes_no_acceptance(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch, through="A")
    before = sorted(str(p) for p in w.coord.rglob("*"))
    retain(w)
    assert sorted(str(p) for p in w.coord.rglob("*")) == before


# ================================================================== R5: the loss stays visible in later reports
def test_R5_a_config_4_report_links_the_trial_loss(tmp_path, monkeypatch):
    w = g2_world(tmp_path, monkeypatch)
    rep = run_d(w)
    on_disk = _rd(Path(rep["config_root"]) / "report_session-000.json")["order"]["earlier"]["s1_x/c"]
    assert on_disk["lineage"] == "retained_policy_halt" and on_disk["status"] == "accepted_retained_policy_halt"
    assert on_disk["retention_sha256"] == sha(w.work / "s1_x__c" / "policy_halt_retention.json")
    assert on_disk["unrun_ids"] == w.cal[19:] and on_disk["observed"]["done"] == w.cal[:18]
    assert on_disk["loss"]["observed"] == 19 and on_disk["loss"]["unrun"] == 5
    assert on_disk["loss"]["campaign_planned_configs"] == 4, "kept in the planned campaign total, never dropped"


# =========================================================================================================== CLI
def test_CLI_retain_policy_halt_is_wired_with_the_tables_roots(monkeypatch):
    _fn("retain_policy_halt")
    drv = _drv()
    order = []
    monkeypatch.setattr(drv, "load_harness", lambda src, *, fresh, **kw: order.append(("load", str(src), fresh)))
    monkeypatch.setattr(drv, "retain_policy_halt", lambda w, c, **kw: order.append(("retain", str(w), c, kw)) or {})
    assert drv.main(["retain-policy-halt", "--config", "s1_trial", "--go-ref", "G2"]) == 0
    assert order[-1][0] == "retain" and order[-1][2] == "s1_trial" and order[-1][3] == {"go_ref": "G2"}
    assert Path(order[-1][1]) == Path("C:/cr15c/w2") and Path(order[-2][1]) == Path("C:/cr15c/src")
    with pytest.raises(drv.HarnessRefused):
        drv.main(["retain-policy-halt", "--config", "s1_locks", "--go-ref", "G2"])
    for bad in (["retain-policy-halt", "--config", "s1_trial"],
                ["retain-policy-halt", "--config", "s1_trial", "--go-ref", "G", "--work-root", "X"]):
        with pytest.raises(SystemExit):
            drv.main(bad)


# ================================================================================ the REAL G1 records (read only)
@pytest.mark.skipif(not REAL, reason="the real G1 records are not on this host")
def test_REAL_the_reviewed_edge_validates_against_the_real_G1_records_read_only():
    _tfn("G2_ADOPTION")
    t = _fn("_tables")()
    facts = _fn("_adoption_facts")(REAL_COORD, REAL_WORK, t)
    e = _tp().G2_ADOPTION
    assert _tfn("adoption_problems")(e, expected=e, facts=facts, current_go_ref="s1-t15cp3-g2-preview",
                                     policy_halts=t["policy_halts"]) == []
    bad = _edge_with(e, lambda x: x.update(predecessor_stage_b_sha256="0" * 64))
    assert _tfn("adoption_problems")(bad, expected=e, facts=facts, current_go_ref="x", policy_halts=t["policy_halts"])


@pytest.mark.skipif(not REAL, reason="the real G1 records are not on this host")
def test_REAL_the_trial_facts_recompute_from_the_real_state_read_only():
    idn = _tfn("RETAINED_POLICY_HALTS")["s1_trial"]
    f = _fn("_policy_halt_facts")(REAL_WORK, idn)
    verifying = "policy_halt_retention.json" in (f["entries"] or [])
    assert _tfn("policy_halt_problems")(f, idn, verifying=verifying, adoption=_tp().G2_ADOPTION) == []
    st = f["state"]
    assert len(st["done"]) == 18 and st["quarantined"] == [idn["job_id"]] and len(st["pending"]) == 5
    assert st["batch"] == idn["done"] + idn["quarantined_error"] + idn["pending"]


@pytest.mark.skipif(not REAL, reason="the real G1 records are not on this host")
def test_REAL_the_G1_bridge_waiver_and_acceptances_pass_only_through_the_edge_read_only():
    _sig(_tfn("verify_bridge"), "adoption", "rec_sha256")
    _fn("_predecessor_acceptance")
    d, t = _drv(), _fn("_tables")()
    e = _tp().G2_ADOPTION
    lj, ll = _tp().LEGACY_BRIDGES["s1_journal"], _tp().RETAINED_HALTS["s1_locks"]
    bp, wp = REAL_WORK / "s1_journal/legacy_bridge.json", REAL_WORK / "s1_locks/halt_waiver.json"
    bf = d._bridge_facts(REAL_WORK, lj)
    assert _tfn("verify_bridge")(_rd(bp), bf, lj, go_ref="G2x", adoption=e, rec_sha256=sha(bp)) == []
    assert _tfn("verify_bridge")(_rd(bp), bf, lj, go_ref="G2x")                # no edge: G1's bridge is foreign
    wf = d._waiver_facts(REAL_WORK, ll)
    assert _tfn("verify_waiver")(_rd(wp), wf, ll, go_ref="G2x", adoption=e, rec_sha256=sha(wp)) == []
    assert _tfn("verify_waiver")(_rd(wp), wf, ll, go_ref="G2x", adoption=e, rec_sha256="0" * 64)
    for cid, link, want in (("s1_journal", bp, ("accepted_legacy_clean",)),
                            ("s1_locks", wp, ("accepted_retained_halt",))):
        idn = lj if cid == "s1_journal" else ll
        facts = d._report_facts(REAL_WORK, REAL_WORK / cid, idn["report_rel"], base=REAL_WORK)
        pr = d._predecessor_acceptance(REAL_COORD, e, cid, facts, work_root=REAL_WORK,
                                       linked={"path": str(link), "sha256": sha(link), "ok": True}, want=want,
                                       tables=t)
        assert pr["problems"] == [] and pr["acceptance_sha256"] == e["adopted"]["acceptance"][cid], pr


# ================================================================== isolating tests (added after the bypass run)
def test_R2_a_retention_record_in_an_adopted_root_refuses(tmp_path, monkeypatch):
    """The retention file name is a root file (_ROOT_FILES): a stray one in the bridged / waived roots refuses."""
    w = g2_world(tmp_path, monkeypatch)
    for root in ("s1_x__a", "s1_x__b"):
        stray = w.work / root / "policy_halt_retention.json"
        stray.write_text("{}", encoding="utf-8")
        calls = []
        with pytest.raises(_refusal(), match=r"bridge|waiver"):
            run_d(w, calls)
        assert no_work(w, calls), root
        stray.unlink()
    assert run_d(w)["stop"] is None


def test_R3_a_v1_stage_B_listing_a_retained_halt_is_refused_at_the_gate(tmp_path):
    """Even a /1 (non-adopting) stage B may never list a retained policy-halt config (no new run of it anywhere).
    r12 fix R1: a /1 stage B authorizes no session at all - with or without a listed retained halt it is refused at
    the schema boundary, before any work (formerly the same /1 record without the policy-halt table ran)."""
    _fn("retain_policy_halt")
    root, _ = p3.toy(tmp_path, items=p3.items(), completion=False, screens=("a", "b"), g2=False)
    p3.write_stage(tmp_path, root, "B", required=())
    for kw in ({"_test_policy_halts": {"s1_x/b": {}}}, {}):
        calls = []
        with pytest.raises(_refusal(), match=r"is not s1-t15c-go-stage/2"):
            p3.run(root, tmp_path, "s1_x/a", required=(), _test_exec_factory=factory(calls=calls), **kw)
        assert calls == [] and not (tmp_path / "work" / "s1_x__a").exists()
