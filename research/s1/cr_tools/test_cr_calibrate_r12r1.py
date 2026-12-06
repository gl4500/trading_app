"""A3 Task 15c-P3 round 12 fix R1 (Codex review of 6085813, R12-R1): /1 is never a current authorization.

Contract: task-15cP3-r12D-spec.md + agreement c711e172 clause 3 ("Preserve /1 support solely where validating the
exact bound G1 predecessor"). Every current-authorization entry point of the successor driver - session stage B
(the gate read and the re-read before admission), bridge-legacy, waive-halt, preview / retain-policy-halt - refuses
any stage record that is not s1-t15c-go-stage/2, before any write or job. The historical /1 records of the bound G1
predecessor are still validated, on their own recorded identities, inside the /2 adoption edge.

SYNTHETIC TOYS under pytest tmp_path only (the p3 / r12d toy worlds). Nothing under C:/cr15c or the real coordination
folder is written; no Cosmic Ray, no S1 module, no harness child. No test here depends on the driver's bytes beyond
what the toys bind at run time (the stage records are built from the running driver, as a reviewer would).
"""
import hashlib
import json
from pathlib import Path

import pytest

import test_cr_calibrate_p3 as p3
import test_cr_calibrate_r12d as d12
from test_cr_calibrate import _drv, factory, sha

V1 = "s1-t15c-go-stage/1"
V2 = "s1-t15c-go-stage/2"
NOT_V2 = r"schema 's1-t15c-go-stage/1' is not s1-t15c-go-stage/2"


def _tp():
    return p3._tp()


def _refusal():
    return d12._refusal()


def _tree(root: Path) -> dict:
    """Every file under ``root`` with its sha256 (the no-write witness)."""
    root = Path(root)
    if not root.exists():
        return {}
    return {str(p.relative_to(root)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _current_v1_problems(tmp_path, root, stage, action, config, required=()):
    """The /1 record as the frozen G1 checker would judge it against the RUNNING code: [] means the record is a
    structurally valid, correctly current-pinned /1 record (so only the schema boundary can refuse it)."""
    d = _drv()
    plan = Path(root).parent / "plan.json"
    plan_doc = json.loads(plan.read_text(encoding="utf-8"))
    tables = d._tables(**{k: v for k, v in zip(("legacy", "halts"), _toy_tables_pair(tmp_path))})
    kw = dict(work_root=tmp_path / "work", src_root=root, tables=tables, required=tuple(required))
    coord = p3.coord(tmp_path)
    rec = json.loads((coord / "s1_t15c_policy2_go" / p3.GO / f"stage_{stage}.json").read_text(encoding="utf-8"))
    cur = d._stage_current(stage, coord, plan, plan_doc, config=config, **kw)
    if stage == "B":
        cur["stage_a_sha256"] = sha(coord / "s1_t15c_policy2_go" / p3.GO / "stage_A.json")
    return rec, _tp().go_stage_problems(rec, go_ref=p3.GO, stage=stage, action=action, current=cur,
                                        required_acceptances=tuple(required))


def _toy_tables_pair(tmp_path):
    t = p3._toy_tables(tmp_path)
    return t["legacy"], t["halts"]


# ============================================================ /1 stage A: bridge-legacy and waive-halt refused
@pytest.mark.parametrize("action", ["bridge-legacy", "waive-halt"])
def test_R1_a_current_pinned_v1_stage_A_never_authorizes_a_stage_A_write(tmp_path, monkeypatch, action):
    root, legacy, halts = p3._retained_setup(tmp_path, monkeypatch)
    t = p3._tables(legacy, halts)
    p3.write_stage(tmp_path, root, "A")
    cfg = "s1_x/a" if action == "bridge-legacy" else "s1_x/b"
    rec, probs = _current_v1_problems(tmp_path, root, "A", action, cfg)
    assert rec["schema"] == V1 and probs == [], probs           # valid and current-pinned as a /1 record
    before = _tree(tmp_path / "work")
    with pytest.raises(_refusal(), match=NOT_V2):
        if action == "bridge-legacy":
            p3._fn("bridge_legacy")(tmp_path / "work", cfg, go_ref=p3.GO, _test_coord_root=p3.coord(tmp_path), **t)
        else:
            p3._fn("waive_halt")(tmp_path / "work", cfg, go_ref=p3.GO, operator_ref="op-toy",
                                 _test_coord_root=p3.coord(tmp_path), **t)
    assert _tree(tmp_path / "work") == before                   # nothing written
    assert not (tmp_path / "work/s1_x__a/legacy_bridge.json").exists()
    assert not (tmp_path / "work/s1_x__b/halt_waiver.json").exists()


def test_R1_a_G2_stage_A_never_authorizes_bridge_legacy_or_waive_halt(tmp_path, monkeypatch):
    """The positive /2 gate exists only for retain-policy-halt: the G1-only writes have no successor authority."""
    w = d12.g2_world(tmp_path, monkeypatch, through="A")
    kw = dict(plan=w.plan2, _test_coord_root=w.coord, **{k: w.t[k] for k in ("_test_legacy_bridges",
                                                                               "_test_retained_halts")})
    before = _tree(w.work)
    with pytest.raises(_refusal(), match=r"does not authorize bridge-legacy"):
        d12._fn("bridge_legacy")(w.work, "s1_x/a", go_ref=d12.GO2, **kw)
    with pytest.raises(_refusal(), match=r"does not authorize waive-halt"):
        d12._fn("waive_halt")(w.work, "s1_x/b", go_ref=d12.GO2, operator_ref="op-toy", **kw)
    assert _tree(w.work) == before


# ====================================================================== /1 stage A: retain-policy-halt refused
def _v1_from_g2(w, stage, **over) -> dict:
    """A /1-schema body built from the toy's current G2 bindings (current driver / module / plan / roots)."""
    rec = d12.g2_stage(w, stage)
    rec.pop("adoption")
    if stage == "B":
        rec.pop("retention_sha256")
    rec["schema"] = V1
    rec.update(over)
    return rec


@pytest.mark.parametrize("ops", [["retain-policy-halt"], ["bridge-legacy", "waive-halt"]])
def test_R1_a_v1_stage_A_never_authorizes_retain_policy_halt_or_its_preview(tmp_path, monkeypatch, ops):
    w = d12.g2_world(tmp_path, monkeypatch, through="A")
    configs = {"retain-policy-halt": ["s1_x/c"]} if ops == ["retain-policy-halt"] else \
        {"bridge-legacy": ["s1_x/a"], "waive-halt": ["s1_x/b"]}
    d12._wr(w.coord / "s1_t15c_policy2_go" / d12.GO2 / "stage_A.json", _v1_from_g2(w, "A", operations=ops,
                                                                                    configs=configs))
    before = _tree(w.work)
    for fn in ("preview_policy_halt_retention", "retain_policy_halt"):
        with pytest.raises(_refusal(), match=NOT_V2):
            d12._fn(fn)(w.work, "s1_x/c", go_ref=d12.GO2, **d12.g2_kw(w))
    assert _tree(w.work) == before
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()


def test_R1_the_G2_stage_A_still_authorizes_the_retention(tmp_path, monkeypatch):
    w = d12.g2_world(tmp_path, monkeypatch, through="A")
    pv = d12._fn("preview_policy_halt_retention")(w.work, "s1_x/c", go_ref=d12.GO2, **d12.g2_kw(w))
    assert pv["stage"]["schema"] == V2 and pv["problems"] == [] and pv["destination_absent"]
    rec = d12.retain(w)
    assert d12._rd(w.work / "s1_x__c" / "policy_halt_retention.json") == rec


# =========================================================================== /1 stage B: session refused
def test_R1_a_current_pinned_v1_stage_B_never_authorizes_a_session(tmp_path):
    root, _ = p3.toy(tmp_path, items=p3.items(), completion=False, screens=("a", "b"), g2=False)
    p3.write_stage(tmp_path, root, "B", required=())
    rec, probs = _current_v1_problems(tmp_path, root, "B", "session", "s1_x/a")
    assert rec["schema"] == V1 and probs == [], probs
    calls = []
    before = _tree(tmp_path / "work")
    with pytest.raises(_refusal(), match=NOT_V2):
        p3.run(root, tmp_path, "s1_x/a", required=(), _test_exec_factory=factory(calls=calls))
    assert calls == [] and _tree(tmp_path / "work") == before
    assert not (tmp_path / "work" / "s1_x__a").exists()


def test_R1_a_v1_stage_B_in_a_G2_world_never_authorizes_config_4(tmp_path, monkeypatch):
    w = d12.g2_world(tmp_path, monkeypatch)
    d12._wr(w.coord / "s1_t15c_policy2_go" / d12.GO2 / "stage_B.json", _v1_from_g2(w, "B"))
    calls = []
    with pytest.raises(_refusal(), match=NOT_V2):
        d12.run_d(w, calls)
    assert d12.no_work(w, calls)


def test_R1_a_v1_stage_A_under_a_G2_stage_B_refuses_the_session(tmp_path, monkeypatch):
    w = d12.g2_world(tmp_path, monkeypatch)
    a = w.coord / "s1_t15c_policy2_go" / d12.GO2 / "stage_A.json"
    d12._wr(a, _v1_from_g2(w, "A"))
    d12.write_g2_stage(w, "B")                                  # rebinds the new stage A bytes
    calls = []
    with pytest.raises(_refusal(), match=r"stage A record .* does not validate"):
        d12.run_d(w, calls)
    assert d12.no_work(w, calls)


def test_R1_a_v1_stage_B_swapped_in_before_admission_is_refused_with_no_work(tmp_path, monkeypatch):
    """The second stage B read (just before the config root is created) is a current authorization too."""
    w = d12.g2_world(tmp_path, monkeypatch)
    b = w.coord / "s1_t15c_policy2_go" / d12.GO2 / "stage_B.json"
    v1 = json.dumps(_v1_from_g2(w, "B"), indent=1, sort_keys=True).encode()
    real = d12._fn("_check_order")

    def order_then_swap(*a, **k):
        out = real(*a, **k)
        b.write_bytes(v1)
        return out
    monkeypatch.setattr(_drv(), "_check_order", order_then_swap)
    calls = []
    with pytest.raises(_refusal(), match=NOT_V2):
        d12.run_d(w, calls)
    assert d12.no_work(w, calls)


def test_R1_the_G2_stage_B_still_authorizes_config_4(tmp_path, monkeypatch):
    w = d12.g2_world(tmp_path, monkeypatch)
    calls = []
    rep = d12.run_d(w, calls)
    assert rep["stop"] is None and calls and rep["go_stage"]["schema"] == V2


@pytest.mark.parametrize("stage,action", [("A", "bridge-legacy"), ("A", "waive-halt"), ("A", "retain-policy-halt"),
                                          ("B", "session")])
def test_R1_the_stage_gate_itself_refuses_every_v1_record(tmp_path, monkeypatch, stage, action):
    """Direct contract of the one gate every entry point calls: a /1 record is refused for every stage / action."""
    w = d12.g2_world(tmp_path, monkeypatch)
    d12._wr(w.coord / "s1_t15c_policy2_go" / d12.GO2 / f"stage_{stage}.json", _v1_from_g2(w, stage))
    d = _drv()
    tables = d._tables(w.t["_test_legacy_bridges"], w.t["_test_retained_halts"], w.policy_halts, w.edge)
    with pytest.raises(_refusal(), match=NOT_V2):
        d._check_stage(w.coord, d12.GO2, stage, action, w.plan2, (), work_root=w.work, src_root=w.root,
                       tables=tables, config="s1_x/d" if stage == "B" else "s1_x/c")


@pytest.mark.parametrize("stage,action", [("A", "bridge-legacy"), ("A", "waive-halt"), ("A", "retain-policy-halt"),
                                          ("B", "session")])
def test_R1_the_gate_refusal_names_the_operation_it_refused(tmp_path, monkeypatch, stage, action):
    """Final driver CR (job 340ef67d): the /1 refusal names the operation that was refused (every entry point passes
    its action), never a generic 'stage B' - the diagnostic is part of the refusal contract."""
    w = d12.g2_world(tmp_path, monkeypatch)
    d12._wr(w.coord / "s1_t15c_policy2_go" / d12.GO2 / f"stage_{stage}.json", _v1_from_g2(w, stage))
    d = _drv()
    tables = d._tables(w.t["_test_legacy_bridges"], w.t["_test_retained_halts"], w.policy_halts, w.edge)
    with pytest.raises(_refusal(), match=NOT_V2 + r".*never as a current authorization of " + action + r"\)$"):
        d._check_stage(w.coord, d12.GO2, stage, action, w.plan2, (), work_root=w.work, src_root=w.root,
                       tables=tables, config="s1_x/d" if stage == "B" else "s1_x/c")


@pytest.mark.parametrize("schema", [None, "s1-t15c-go-stage/3", "", 1])
def test_R1_any_non_v2_schema_is_refused_at_the_gate(tmp_path, monkeypatch, schema):
    w = d12.g2_world(tmp_path, monkeypatch)
    rec = d12.g2_stage(w, "B")
    rec["schema"] = schema
    d12._wr(w.coord / "s1_t15c_policy2_go" / d12.GO2 / "stage_B.json", rec)
    calls = []
    with pytest.raises(_refusal(), match=r"is not s1-t15c-go-stage/2"):
        d12.run_d(w, calls)
    assert d12.no_work(w, calls)


# ============================================================== the historical G1 /1 predecessor still validates
def test_R1_the_bound_G1_v1_predecessor_still_validates_through_the_adoption_edge(tmp_path, monkeypatch):
    w = d12.g2_world(tmp_path, monkeypatch)
    g1 = w.coord / "s1_t15c_policy2_go" / d12.GO1
    for st in ("A", "B"):
        assert d12._rd(g1 / f"stage_{st}.json")["schema"] == V1
    facts = _drv()._adoption_facts(w.coord, w.work, _drv()._tables(None, None, w.policy_halts, w.edge))
    assert _tp().adoption_problems(w.edge, expected=w.edge, facts=facts, current_go_ref=d12.GO2,
                                   policy_halts=w.policy_halts) == []
    assert d12.run_d(w)["stop"] is None


@pytest.mark.parametrize("st", ["A", "B"])
def test_R1_a_tampered_G1_v1_predecessor_is_still_refused(tmp_path, monkeypatch, st):
    w = d12.g2_world(tmp_path, monkeypatch)
    p = w.coord / "s1_t15c_policy2_go" / d12.GO1 / f"stage_{st}.json"
    saved = p.read_bytes()
    rec = json.loads(saved)
    rec["operator_authorization_ref"] = "tampered"
    p.write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")
    calls = []
    with pytest.raises(_refusal(), match=rf"predecessor stage {st} bytes"):
        d12.run_d(w, calls)
    assert d12.no_work(w, calls)
    p.write_bytes(saved)
    assert d12.run_d(w)["stop"] is None


def test_R1_a_G1_predecessor_that_is_not_v1_is_refused(tmp_path, monkeypatch):
    """The predecessor checker keeps its /1 semantics: a predecessor re-labelled /2 (the edge rebound to its bytes)
    fails."""
    w = d12.g2_world(tmp_path, monkeypatch, through="A")
    p = w.coord / "s1_t15c_policy2_go" / d12.GO1 / "stage_A.json"
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["schema"] = V2
    p.write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")
    w.edge["predecessor_stage_a_sha256"] = sha(p)
    d12.write_g2_stage(w, "A")
    with pytest.raises(_refusal(), match=r"predecessor stage A is not an exact s1-t15c-go-stage/1 record"):
        d12.retain(w)
    assert not (w.work / "s1_x__c" / "policy_halt_retention.json").exists()
