"""A3 Task 15c-P3: TIMEOUT_NONKILL policy/2 wired into cr_calibrate.py - integration tests (design v2 as amended by
v3; Codex reviews 7c574a86 / 9f68eb98).

SYNTHETIC TOYS ONLY under pytest tmp_path (the test_cr_calibrate toy tree, its toy plan and declared-synthetic exec
seams). A synthetic timeout seam writes cbbe2311-SHAPED job records (guard.json, classification.json,
cr_exec_run.json, session.sqlite, one attempt dir) with made-up ids. The GO stage records and acceptance records live
in a tmp coordination root passed through the test-only ``_test_coord_root``. Nothing under C:/cr15c or the real
coordination folder is read or written; no Cosmic Ray, no S1 module.

Several tests spy on cr_timeout_policy functions: if cr_calibrate bypassed the module at its wiring boundary (inline
logic instead of the module's decision), those tests go red (Codex 9f68eb98).
"""
import hashlib
import json
from pathlib import Path

import pytest

import cr_coord
from test_cr_calibrate import (CLEAN_KILL, CLEAN_SURV, EVID_REL, GUARD_ERROR, GUARD_TIMEOUT, UNCERTAIN_SURV, _drv,
                               _run, factory, sha)
from test_cr_calibrate import toy as _base_toy

IDS = [f"{i:02d}" + "c" * 30 for i in range(24)]
GO = "GO-T15CP3-TOY"


def _tp():
    try:
        import cr_timeout_policy
    except ImportError:
        cr_timeout_policy = None
    assert cr_timeout_policy is not None, "cr_timeout_policy exists"
    return cr_timeout_policy


def _fn(name):
    assert hasattr(_drv(), name), f"cr_calibrate.{name} exists"
    return getattr(_drv(), name)


def _need(rec, *keys):
    """RED is an assertion: the record exists with these keys (never a KeyError)."""
    assert isinstance(rec, dict) and all(k in rec for k in keys), (keys, rec)
    return rec


def read(p):
    assert Path(p).is_file(), f"{p} exists"
    return json.loads(Path(p).read_text(encoding="utf-8"))


REPORT_KEYS = ("continuations", "dispositions", "screening_end", "screening_label", "final_label", "accounting_v2",
               "go_ref")


@pytest.fixture
def short_tmp():
    """A SHORT tmp root for the completion toys (32-hex ids under pytest's long tmp names pass the 250-character
    path budget otherwise); removed by its exact path afterwards."""
    import shutil
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="p3c"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def items():
    return [{"job_id": j, "module_path": "research/s1/s1_x.py", "operator": "core/NumberReplacer",
             "operator_args": {}, "occurrence": i, "start": [1, 4], "end": [1, 5]} for i, j in enumerate(IDS)]


def att(job):
    return hashlib.sha256(job.encode()).hexdigest()[:32]


def write_timeout_records(job_dir: Path, job: str, *, elapsed=240.047, attempt=None, drop_attempt=False):
    """cbbe2311-shaped records in a toy job dir (made-up values); returns the real_exec-shaped result."""
    attempt = attempt or att(job)
    adir = job_dir / f"attempt-{attempt}"
    adir.mkdir(parents=True)
    (adir / "cleanup.json").write_text("{}", encoding="utf-8")
    guard = {"argv": ["--deadline", "240", "--target", "s1_x", "--control", "c.json", "t.py"], "attempt": attempt,
             "attempt_dir": str(adir), "status": "timeout", "job_id": job, "deadline_s": 240, "elapsed_s": elapsed,
             "cleanup": {"active_after": 0, "method": "toy", "pid_list_overflow": False, "stray_after_exit": 0,
                         "survivors": [], "terminated": True, "unheld_members": [], "verified": True}}
    (job_dir / "guard.json").write_text(json.dumps(guard, indent=1), encoding="utf-8")
    (job_dir / "session.sqlite").write_bytes(b"toy session " + job.encode())
    raw = {"cr_timeout": False, "guard_attempt": attempt, "test_outcome": "survived", "worker_outcome": "normal"}
    if drop_attempt:
        raw.pop("guard_attempt")
    cls = {"schema": "a3-t15a-classification/1", "session": str(job_dir / "session.sqlite"),
           "session_sha256": sha(job_dir / "session.sqlite"),
           "items": [{"job_id": job, "label": "timeout", "reason": "guard sidecar timeout",
                      "sidecar_sha256": sha(job_dir / "guard.json"), "sidecar_status": "timeout", "raw": raw}]}
    (job_dir / "classification.json").write_text(json.dumps(cls, indent=1), encoding="utf-8")
    (job_dir / "cr_exec_run.json").write_text(json.dumps({
        "cleanup": {"active_after": 0, "pid_list_overflow": False, "stray_after_exit": 0, "survivors": [],
                    "terminated": False, "unheld_members": [], "verified": True},
        "elapsed_s": elapsed + 1.5, "rc": 0, "timed_out": False}), encoding="utf-8")
    return dict(GUARD_TIMEOUT, raw=raw, session_sha256=cls["session_sha256"])


def tfactory(timeouts=(), screen=None, comp=None, calls=None, **rec_kw):
    """factory() plus synthetic guard timeouts (cbbe2311-shaped records) for the ``timeouts`` screening ids."""
    base = factory(screen=screen, comp=comp, calls=calls)
    tset = set(timeouts)

    def make(cfg):
        inner = base(cfg)

        def seam(item, copy_root, job_dir):
            r = inner(item, copy_root, job_dir)
            if item["job_id"] in tset and "/completion/" not in str(cfg.guard_args):
                return write_timeout_records(Path(job_dir), item["job_id"], **rec_kw)
            return r
        seam.synthetic = True
        return seam
    return make


def coord(tmp_path) -> Path:
    return tmp_path / "coord"


def g1_check_stage(coord, go_ref, stage, action, plan, required, *, work_root, src_root, tables, config):
    """TEST-ONLY simulation of the FROZEN G1 driver's /1 stage gate (the /1 body of cr_calibrate._check_stage as G1
    ran it, up to 6085813). r12 fix R1 removed /1 current authorization from the successor driver; the toy worlds
    still need a G1 predecessor that ran under /1 GOs, exactly as the real G1 did. It is patched in only while a toy
    G1 is being BUILT (test_cr_calibrate_r12d._g1_mode / g1_mode below), never while the successor gate is tested."""
    d = _drv()
    if not isinstance(go_ref, str) or not d.GO_REF.fullmatch(go_ref):
        d._refuse(f"GO reference {go_ref!r} is not a valid GO id")
    p, raw_sha, rec = d._read_stage(coord, go_ref, stage, action)
    try:
        plan_doc = _tp().read_strict(Path(plan))
    except (OSError, _tp().StrictJSONError) as exc:
        d._refuse(f"GO {go_ref} stage {stage}: the plan {plan} is unreadable: {exc}")
    pins = d.plan_pin_problems(plan_doc, plan)
    if pins:
        d._refuse(f"GO {go_ref} stage {stage} refused: the plan's pins do not hold for the running code: {pins}")
    kw = dict(work_root=work_root, src_root=src_root, tables=tables, required=required)
    cur = d._stage_current(stage, coord, Path(plan), plan_doc, config=config, **kw)
    out = {"go_ref": go_ref, "stage": stage, "record": str(p), "sha256": raw_sha}
    if stage == "B":
        pa, a_sha, rec_a = d._read_stage(coord, go_ref, "A", None)
        bad_a = _tp().go_stage_problems(rec_a, go_ref=go_ref, stage="A", action=None,
                                        current=d._stage_current("A", coord, Path(plan), plan_doc, config=None, **kw),
                                        required_acceptances=tuple(required))
        if bad_a:
            d._refuse(f"GO {go_ref} stage B refused: its stage A record {pa} does not validate: {bad_a}")
        cur["stage_a_sha256"] = a_sha
        out["stage_a_sha256"] = a_sha
    bad = _tp().go_stage_problems(rec, go_ref=go_ref, stage=stage, action=action, current=cur,
                                  required_acceptances=tuple(required))
    if isinstance(rec, dict) and isinstance(rec.get("configs"), list) and \
            set(map(str, rec["configs"])) & set(tables["policy_halts"]):
        bad = list(bad) + ["stage B lists a retained policy halt"]
    if bad:
        d._refuse(f"GO {go_ref} stage {stage} refused: {bad}")
    if stage == "B":
        for cid, h in sorted(rec["acceptance_sha256"].items()):
            ap = Path(coord) / d.ACCEPT_DIR / go_ref / f"{d._tag(cid)}.json"
            if not ap.is_file() or sha(ap) != h:
                d._refuse(f"GO {go_ref} stage B: the acceptance record of {cid} ({ap}) is not the bytes it binds")
    return out


def _toy_tables(tmp_path):
    """The identity tables of this toy tree (written by _retained_setup), else the module's real tables."""
    p = tmp_path / "toy_tables.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"legacy": dict(_tp().LEGACY_BRIDGES), "halts": dict(_tp().RETAINED_HALTS)}


def stage_rec_v1(tmp_path, root, stage, *, acceptances=None, go=GO, required=None, plan=None, tables=None,
                 **over):
    """Fix round 3 (review R3): an s1-t15c-go-stage/1 record built from the toy's OWN files (roots, plan, inventory,
    manifest, stage A bytes, bridge / waiver bytes) - written by the test as the reviewer / operator would.
    r12 fix R1: the successor driver refuses every /1 record as a current authorization; /1 records are written
    only for a toy G1 predecessor (``plan`` / ``tables`` = G1's) or to show that refusal."""
    plan = Path(plan) if plan is not None else Path(root).parent / "plan.json"
    pd = json.loads(plan.read_text(encoding="utf-8"))
    names = [c["config"] for c in pd["configs"]]
    tables = tables if tables is not None else _toy_tables(tmp_path)
    work = tmp_path / "work"
    rec = {"schema": "s1-t15c-go-stage/1", "go_ref": go, "stage": stage,
           "roots": {"work_root": str(work.resolve()), "src_root": str(Path(root).resolve()),
                     "coord_root": str(coord(tmp_path).resolve())},
           "driver_sha256": sha(_drv().__file__), "timeout_policy_sha256": sha(_tp().__file__),
           "plan_sha256": sha(plan), "inventory_sha256": {c["config"]: c["inventory_sha256"] for c in pd["configs"]},
           "source_manifest_sha256": sha(Path(root) / "research/s1/s1_evidence/a3/t15c_prep_hashes.txt"),
           "reviewer_decision_ref": "codex-toy-decision", "operator_authorization_ref": "operator-toy"}
    if stage == "A":
        rec.update(operations=["bridge-legacy", "waive-halt"],
                   configs={"bridge-legacy": sorted(tables["legacy"]), "waive-halt": sorted(tables["halts"])},
                   bounds={"sampled_jobs": 0, "completions": 0})
    else:
        req = list(acceptances or {}) if required is None else list(required)
        a = coord(tmp_path) / "s1_t15c_policy2_go" / go / "stage_A.json"
        rec.update(operations=["session"], configs=names[len(req):],
                   bounds={"max_events": 4, "max_cfg_admitted": 2, "guard_deadline_s": 240, "elapsed_slack_s": 45,
                           "continuation_reserve_s": 1050.0},
                   stage_a_sha256=sha(a) if a.is_file() else None,
                   bridge_sha256={c: sha(work / c.replace("/", "__") / "legacy_bridge.json") for c in req
                                  if c in tables["legacy"]},
                   waiver_sha256={c: sha(work / c.replace("/", "__") / "halt_waiver.json") for c in req
                                  if c in tables["halts"]},
                   acceptance_sha256=acceptances or {})
    rec.update(over)
    return rec


def stage_rec(tmp_path, root, stage, *, acceptances=None, go=GO, required=None, **over):
    """r12 fix R1: in a toy with the G2 prefix (toy(..., g2=True), the default) the s1-t15c-go-stage/2 record of the
    successor GO ``go``; in a toy without it, the /1 record (which the successor driver refuses)."""
    if prefix(tmp_path) is None:
        return stage_rec_v1(tmp_path, root, stage, acceptances=acceptances, go=go, required=required, **over)
    return stage_rec_v2(tmp_path, root, stage, acceptances=acceptances, go=go, **over)


def write_stage(tmp_path, root, stage, *, acceptances=None, go=GO, required=None, **over):
    """Writes (or OVERWRITES, to simulate an out-of-band re-issue) a stage record; stage B first writes a missing
    stage A, whose bytes it binds."""
    d = coord(tmp_path) / "s1_t15c_policy2_go" / go
    d.mkdir(parents=True, exist_ok=True)
    if stage == "B" and not (d / "stage_A.json").exists():
        write_stage(tmp_path, root, "A", go=go)
    rec = stage_rec(tmp_path, root, stage, acceptances=acceptances, go=go, required=required, **over)
    p = d / f"stage_{stage}.json"
    if p.exists():
        p.unlink()
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return p


def run(root, tmp_path, config="s1_x/a", *, go=GO, required=(), **kw):
    kw.setdefault("_test_coord_root", coord(tmp_path))
    for k, v in prefix_kw(tmp_path).items():               # r12 fix R1: the G2 prefix's reviewed tables
        kw.setdefault(k, v)
    kw.setdefault("_test_stage_b_required", required)
    if go is not None and not (coord(tmp_path) / "s1_t15c_policy2_go" / go / "stage_B.json").exists():
        write_stage(tmp_path, root, "B", go=go, required=required)
    rep = _run(root, tmp_path / "work", config, go_ref=go, **kw)
    return _need(rep, *REPORT_KEYS)


# ===================================================== r12 fix R1: the G2 prefix (a toy G1 adopted by the successor GO)
G1 = "GO-T15CP3-G1-PREFIX"
PREFIX = ("0a", "0b", "0c")              # G1's legacy bridge, retained timeout halt and policy-halted trial
PREFIX_CFGS = tuple(f"s1_x/{x}" for x in PREFIX)
LEG, HALT, TRIAL = PREFIX_CFGS
V2 = "s1-t15c-go-stage/2"


def toy(tmp_path, *, screens=("a",), g2=True, **kw):
    """The test_cr_calibrate toy. r12 fix R1: the successor driver authorizes only through an s1-t15c-go-stage/2 GO
    adopting a G1, so by default the toy's plan starts with the G1 prefix 0a / 0b / 0c (sorted before every test
    config), built here exactly as G1 ran (a toy G1 under /1 GOs, the frozen G1 gate simulated) and adopted by the
    successor GO ``GO`` (/2 stage A, the retention, the three /2 acceptances). The test's own configs run after it
    under a /2 stage B. ``g2=False``: the bare toy (no GO can authorize anything in it)."""
    if not g2:
        return _base_toy(tmp_path, screens=screens, **kw)
    root, its = _base_toy(tmp_path, screens=PREFIX + tuple(screens), **kw)
    build_prefix(tmp_path, root)
    return root, its


def prefix(tmp_path):
    p = tmp_path / "g2_prefix.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def prefix_events(tmp_path) -> list:
    """The ledger event(s) the adopted prefix contributes: G1's waived timeout of 0b (as s1_locks in the campaign)."""
    return [read(tmp_path / "work" / HALT.replace("/", "__") / "halt_waiver.json")["event_key"]]


def prefix_kw(tmp_path) -> dict:
    pf = prefix(tmp_path)
    if pf is None:
        return {}
    return {"_test_legacy_bridges": pf["legacy"], "_test_retained_halts": pf["halts"],
            "_test_policy_halts": pf["policy_halts"], "_test_adoption": pf["adoption"]}


def g1_mode(m):
    """TEST-ONLY simulation of the frozen G1 driver: the v2p2 plan identity (no predecessor_plan) and the /1 gate."""
    d = _drv()
    m.setattr(d, "P3_PLAN_SCHEMA", d.P2_PLAN_SCHEMA)
    m.setattr(d, "P3_PLAN_VERSION", d.P2_PLAN_VERSION)
    m.setattr(d, "_successor_pin_problems", lambda plan, plan_path: [])
    m.setattr(d, "_check_stage", g1_check_stage)


def _halt_factory(job):
    """factory() whose ``job`` returns the guard error (a policy halt), with its attempt identity records."""
    base = factory(screen={job: GUARD_ERROR})

    def make(cfg):
        inner = base(cfg)

        def seam(item, copy_root, job_dir):
            if item["job_id"] == job:
                job_identity(Path(job_dir), job, att("attempt" + job))
            return inner(item, copy_root, job_dir)
        seam.synthetic = True
        return seam
    return make


def _rw(p, obj):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")
    return Path(p)


def build_prefix(tmp_path, root):
    """G1 (under /1, the frozen G1 gate simulated): 0a legacy-clean, 0b halted on a timeout, bridge + waiver under
    G1 stage A, both G1 acceptances, G1 stage B, 0c policy-halted. Then the successor GO adopts it: the edge,
    /2 stage A, retain-policy-halt of 0c and the three /2 acceptances (as the reviewer / operator would)."""
    d, work, c = _drv(), tmp_path / "work", coord(tmp_path)
    plan1, plan2 = tmp_path / "plan_v2p2.json", tmp_path / "plan.json"
    cal = {x["config"]: x["calibration_batch"] for x in read(plan2)["configs"]}
    job_b = cal[HALT][min(19, len(cal[HALT]) - 2)]
    job_c = cal[TRIAL][min(18, len(cal[TRIAL]) - 2)]
    tag = lambda cfg: cfg.replace("/", "__")                      # noqa: E731
    with pytest.MonkeyPatch.context() as m:
        g1_mode(m)
        with pytest.MonkeyPatch.context() as off:
            off.setattr(d, "_check_order", lambda *a, **k: {"earlier": {}})
            _run(root, work, LEG, go_ref=None, plan=plan1, _test_coord_root=c, _test_exec_factory=factory())
            _run(root, work, HALT, go_ref=None, plan=plan1, _test_coord_root=c,
                 _test_exec_factory=tfactory([job_b]))
        ra = work / tag(LEG) / "report_session-000.json"
        rep = read(ra)
        rep.update(policy_version="a3-t15cp2-policy/1", review_ref=None)          # synthetic policy/1-shaped
        _rw(ra, rep)
        old_go, old_acc = tmp_path / "old_go.txt", tmp_path / "old_acc.txt"
        old_go.write_text("toy old GO\n", encoding="utf-8")
        old_acc.write_text("toy old acceptance\n", encoding="utf-8")
        legacy = {LEG: {
            "config_id": LEG, "work_root": str(work), "report_rel": f"{tag(LEG)}/report_session-000.json",
            "report_sha256": sha(ra), "state_rel": f"{tag(LEG)}/session-000/batch_000_state.json",
            "state_sha256": sha(work / tag(LEG) / "session-000/batch_000_state.json"),
            "batch_spec_rel": f"{tag(LEG)}/batch_000.json",
            "batch_spec_sha256": sha(work / tag(LEG) / "batch_000.json"),
            "policy_version": "a3-t15cp2-policy/1", "plan_path": str(plan1), "plan_sha256": sha(plan1),
            "driver_sha256": rep["driver_sha256"], "source_manifest_sha256": rep["manifest"]["sha256"],
            "src_root": str(root), "old_go_path": str(old_go), "old_go_sha256": sha(old_go),
            "old_acceptance_path": str(old_acc), "old_acceptance_sha256": sha(old_acc), "sample": cal[LEG],
            "grants": {"progression_only": True, "cap_eligible": False, "new_result": False}}}
        stb = work / tag(HALT) / "session-000/batch_000_state.json"
        halts = {HALT: {
            "config_id": HALT, "work_root": str(work), "report_rel": f"{tag(HALT)}/report_session-000.json",
            "report_sha256": sha(work / tag(HALT) / "report_session-000.json"),
            "state_rel": f"{tag(HALT)}/session-000/batch_000_state.json", "state_sha256": sha(stb),
            "batch_id": "000", "job_id": job_b, "attempt_id": att(job_b), "counts": _tp()._counts(read(stb)),
            "src_root": str(root)}}
        tables = {"legacy": legacy, "halts": halts}
        t = {"_test_legacy_bridges": legacy, "_test_retained_halts": halts, "plan": plan1, "_test_coord_root": c}
        go1 = c / "s1_t15c_policy2_go" / G1
        _rw(go1 / "stage_A.json", stage_rec_v1(tmp_path, root, "A", go=G1, plan=plan1, tables=tables))
        d.bridge_legacy(work, LEG, go_ref=G1, **t)
        d.waive_halt(work, HALT, go_ref=G1, operator_ref="op-toy-g1", **t)
        bp, wp = work / tag(LEG) / "legacy_bridge.json", work / tag(HALT) / "halt_waiver.json"
        pa = _acceptance(tmp_path, LEG, "accepted_legacy_clean", go=G1, bridge_path=str(bp), bridge_sha256=sha(bp))
        pb = _acceptance(tmp_path, HALT, "accepted_retained_halt", go=G1, waiver_path=str(wp), waiver_sha256=sha(wp))
        _rw(go1 / "stage_B.json", stage_rec_v1(tmp_path, root, "B", go=G1, plan=plan1, tables=tables,
                                                acceptances={LEG: sha(pa), HALT: sha(pb)}))
        rep_c = _run(root, work, TRIAL, go_ref=G1, _test_stage_b_required=(LEG, HALT),
                     _test_exec_factory=_halt_factory(job_c), **t)
    assert rep_c["stop"]["kind"] == "policy_halt" and job_c in rep_c["stop"]["detail"], rep_c["stop"]
    cr = work / tag(TRIAL)
    st, rc = read(cr / "session-000/batch_000_state.json"), read(cr / "report_session-000.json")
    labels = {k: list(st["labels"].values()).count(k) for k in ("killed", "survived", "error")}
    acc = rc["accounting_v2"]
    policy_halts = {TRIAL: {
        "config_id": TRIAL, "work_root": str(work), "src_root": str(root),
        "report_rel": f"{tag(TRIAL)}/report_session-000.json", "report_sha256": sha(cr / "report_session-000.json"),
        "state_rel": f"{tag(TRIAL)}/session-000/batch_000_state.json",
        "state_sha256": sha(cr / "session-000/batch_000_state.json"),
        "batch_spec_rel": f"{tag(TRIAL)}/batch_000.json", "batch_spec_sha256": sha(cr / "batch_000.json"),
        "batch_id": "000", "job_id": job_c, "attempt_id": att("attempt" + job_c), "stop": rc["stop"],
        "state_stop_reason": st["stop_reason"], "done": st["done"], "quarantined_error": st["quarantined"],
        "pending": st["pending"], "labels": labels, "accounting": {k: acc[k] for k in ("K", "S", "T", "P", "Q", "N")},
        "go_ref": G1, "go_stage_b_sha256": sha(go1 / "stage_B.json"),
        "driver_sha256": rc["driver_sha256"], "timeout_policy_sha256": rc["timeout_policy"]["sha256"],
        "plan_sha256": rc["plan"]["sha256"], "probe_sha256": rc["probe_sha256"],
        "policy_version": rc["policy_version"], "operator_acceptance_ref": "operator-toy: prefix adopted",
        "campaign_planned_configs": len(cal)}}
    b1 = read(go1 / "stage_B.json")
    acc1 = c / "s1_t15c_policy2_acceptance" / G1
    edge = {"predecessor_go_ref": G1, "predecessor_stage_a_sha256": sha(go1 / "stage_A.json"),
            "predecessor_stage_b_sha256": sha(go1 / "stage_B.json"),
            "predecessor_identities": {"driver_sha256": b1["driver_sha256"],
                                       "timeout_policy_sha256": b1["timeout_policy_sha256"],
                                       "plan_rel": str(plan1.resolve()), "plan_sha256": b1["plan_sha256"],
                                       "probe_sha256": rc["probe_sha256"],
                                       "source_manifest_sha256": b1["source_manifest_sha256"]},
            "adopted": {"bridge": {LEG: sha(bp)}, "waiver": {HALT: sha(wp)},
                        "acceptance": {LEG: sha(acc1 / f"{tag(LEG)}.json"), HALT: sha(acc1 / f"{tag(HALT)}.json")}},
            "trial": {"config_id": TRIAL, "report_sha256": policy_halts[TRIAL]["report_sha256"],
                      "state_sha256": policy_halts[TRIAL]["state_sha256"]}}
    pf = {"legacy": legacy, "halts": halts, "policy_halts": policy_halts, "adoption": edge, "acceptances": {}}
    _rw(tmp_path / "g2_prefix.json", pf)
    _rw(c / "s1_t15c_policy2_go" / GO / "stage_A.json", stage_rec_v2(tmp_path, root, "A"))
    d.retain_policy_halt(work, TRIAL, go_ref=GO, plan=plan2, _test_coord_root=c, _test_policy_halts=policy_halts,
                         _test_adoption=edge)
    for cfg in PREFIX_CFGS:
        pf["acceptances"][cfg] = sha(prefix_acceptance(tmp_path, cfg))
    _rw(tmp_path / "g2_prefix.json", pf)


def prefix_acceptance(tmp_path, cfg, go=GO, **over) -> Path:
    """The successor GO's s1-t15c-acceptance/2 record of an adopted / retained prefix config (as the reviewer would)."""
    pf, work = prefix(tmp_path), tmp_path / "work"
    croot = work / cfg.replace("/", "__")
    rp = croot / "report_session-000.json"
    rep = read(rp)
    rec = {"schema": "s1-t15c-acceptance/2", "reviewer": "codex", "config_id": cfg, "work_root": str(work),
           "report_path": str(rp), "report_sha256": sha(rp),
           "disposition": {LEG: "accepted_legacy_clean", HALT: "accepted_retained_halt",
                           TRIAL: "accepted_retained_policy_halt"}[cfg],
           "source_manifest_sha256": rep["manifest"]["sha256"], "plan_sha256": rep["plan"]["sha256"],
           "driver_sha256": rep["driver_sha256"], "policy_version": rep["policy_version"], "go_ref": go,
           "decision_ref": "codex-toy-g2", "origin_go_ref": G1}
    edge = pf["adoption"]
    link = {"predecessor_go_ref": G1, "predecessor_stage_b_sha256": edge["predecessor_stage_b_sha256"]}
    if cfg == TRIAL:
        r = croot / "policy_halt_retention.json"
        rec.update(retention_path=str(r), retention_sha256=sha(r) if r.is_file() else None)
        link["retention_sha256"] = rec["retention_sha256"]
    else:
        link["adopted_acceptance_sha256"] = edge["adopted"]["acceptance"][cfg]
        k = "bridge" if cfg == LEG else "waiver"
        f = croot / ("legacy_bridge.json" if cfg == LEG else "halt_waiver.json")
        rec.update({f"{k}_path": str(f), f"{k}_sha256": sha(f)})
    rec["adoption"] = link
    rec.update(over)
    return _rw(coord(tmp_path) / "s1_t15c_policy2_acceptance" / go / f"{cfg.replace('/', '__')}.json", rec)


def stage_rec_v2(tmp_path, root, stage, *, acceptances=None, go=GO, **over):
    """The successor GO's s1-t15c-go-stage/2 record built from the toy's OWN files and the prefix's reviewed edge.
    Stage B: exactly the configs after the prefix; it binds stage A's bytes, the adopted bridge / waiver, the
    retention and the prefix acceptances (``acceptances`` overrides those hashes)."""
    pf, work, c = prefix(tmp_path), tmp_path / "work", coord(tmp_path)
    plan = Path(root).parent / "plan.json"
    pd = read(plan)
    names = [x["config"] for x in pd["configs"]]
    rec = {"schema": V2, "go_ref": go, "stage": stage,
           "roots": {"work_root": str(work.resolve()), "src_root": str(Path(root).resolve()),
                     "coord_root": str(c.resolve())},
           "driver_sha256": sha(_drv().__file__), "timeout_policy_sha256": sha(_tp().__file__),
           "plan_sha256": sha(plan), "inventory_sha256": {x["config"]: x["inventory_sha256"] for x in pd["configs"]},
           "source_manifest_sha256": sha(Path(root) / "research/s1/s1_evidence/a3/t15c_prep_hashes.txt"),
           "reviewer_decision_ref": "codex-toy-decision", "operator_authorization_ref": "operator-toy",
           "adoption": pf["adoption"]}
    if stage == "A":
        rec.update(operations=["retain-policy-halt"], configs={"retain-policy-halt": [TRIAL]},
                   bounds={"sampled_jobs": 0, "completions": 0})
    else:
        a = c / "s1_t15c_policy2_go" / go / "stage_A.json"
        rp = work / TRIAL.replace("/", "__") / "policy_halt_retention.json"
        accd = c / "s1_t15c_policy2_acceptance" / go
        acc = {x: sha(accd / f"{x.replace('/', '__')}.json") for x in PREFIX_CFGS
               if (accd / f"{x.replace('/', '__')}.json").is_file()}
        acc.update(acceptances or {})
        rec.update(operations=["session"], configs=names[len(PREFIX_CFGS):],
                   bounds={"max_events": 4, "max_cfg_admitted": 2, "guard_deadline_s": 240, "elapsed_slack_s": 45,
                           "continuation_reserve_s": 1050.0},
                   stage_a_sha256=sha(a) if a.is_file() else None,
                   bridge_sha256=dict(pf["adoption"]["adopted"]["bridge"]),
                   waiver_sha256=dict(pf["adoption"]["adopted"]["waiver"]),
                   retention_sha256={TRIAL: sha(rp) if rp.is_file() else None}, acceptance_sha256=acc)
    rec.update(over)
    return rec


def sroot(tmp_path, cfg="s1_x__a"):
    return tmp_path / "work" / cfg / "session-000"


def adj(tmp_path, bid, cfg="s1_x__a"):
    return read(sroot(tmp_path, cfg) / "adjudication" / f"timeout_{bid}.json")


def screen_calls(calls):
    return [j for k, j in calls if k == "screen"]


# ----------------------------------------------------------------------------------------- policy/2 identity
def test_P3_policy_version_and_timeout_policy_are_separately_versioned():
    assert _fn("POLICY_VERSION") == "a3-t15cp2-policy/2" and _fn("TIMEOUT_POLICY") == "timeout-nonkill/1"
    assert _fn("tp") is _tp(), "the driver wires the policy module itself (no copy)"
    assert _tp().POLICY_VERSION == _fn("POLICY_VERSION") and _tp().TIMEOUT_POLICY == _fn("TIMEOUT_POLICY")


# ------------------------------------------------------------------------------- v2 §3.3: admit and continue
def test_P3_an_admitted_timeout_resolves_and_continues_with_pending_in_order(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], screen={IDS[3]: CLEAN_SURV}, calls=calls))
    assert rep["stop"] is None, rep["stop"]
    assert screen_calls(calls) == IDS, "every id once, in sample order; the timed-out id is never re-run"
    a = adj(tmp_path, "000")
    assert a["result"] == "admitted" and a["job_id"] == IDS[5] and a["pending_after"] == IDS[6:]
    assert a["go_ref"] == GO and a["policy_version"] == "a3-t15cp2-policy/2" and a["driver_sha256"] == \
        sha(_drv().__file__) and a["timeout_policy_sha256"] == sha(_tp().__file__)
    s = sroot(tmp_path)
    res = json.loads((s / "batch_000_resolution.json").read_text(encoding="utf-8"))
    a_sha = sha(s / "adjudication" / "timeout_000.json")
    assert res["by"] == f"driver:timeout-nonkill/1 under GO {GO}" and res["note"] == f"adjudication sha256={a_sha}"
    assert res["state_sha256"] == a["evidence_sha256"]["state"] == sha(s / "batch_000_state.json")
    man = read(tmp_path / "work/s1_x__a/batch_001.json")
    assert man["items"] == IDS[6:] and man["batch_index"] == 1
    st1 = read(s / "batch_001_state.json")
    assert st1["done"] == IDS[6:] and st1["session_started"] == json.loads(
        (s / "batch_000_state.json").read_text(encoding="utf-8"))["session_started"], "the same session clock"
    assert rep["screening_label"][IDS[5]] == "timeout", "the raw label stays timeout"
    assert rep["dispositions"] == {IDS[5]: "timeout_nonkill"} and rep["final_label"][IDS[5]] is None
    assert [c["batch_id"] for c in rep["continuations"]] == ["000"] and rep["continuations"][0][
        "adjudication_sha256"] == a_sha
    assert rep["screening_end"] == {"kind": "complete"}
    acc = rep["accounting_v2"]
    assert (acc["K"], acc["S"], acc["T"], acc["P"], acc["Q"], acc["N"]) == (22, 1, 1, 0, 1, 24), acc
    assert rep["policy_version"] == "a3-t15cp2-policy/2" and rep["go_ref"] == GO
    assert "timeout" not in json.dumps(rep["final_label"]), "timeout_nonkill is never written into a label"


def test_P3_a_timeout_on_the_last_id_is_a_terminal_transition_without_an_empty_batch(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[23]], calls=calls))
    a = adj(tmp_path, "000")
    assert a["result"] == "admitted" and a["pending_after"] == [] and a["terminal"] is True
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists() and not (
        sroot(tmp_path) / "batch_001_state.json").exists(), "no empty batch"
    assert rep["stop"] is None and rep["screening_end"] == {
        "kind": "terminal_timeout", "adjudication_sha256": sha(sroot(tmp_path) / "adjudication/timeout_000.json")}
    assert screen_calls(calls) == IDS


def test_P3_one_pending_id_runs_as_a_one_item_batch(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[22]]))
    man = read(tmp_path / "work/s1_x__a/batch_001.json")
    assert man["items"] == [IDS[23]] and rep["stop"] is None and rep["screening_end"] == {"kind": "complete"}


def test_P3_two_admitted_timeouts_then_the_third_in_a_config_is_refused(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[2], IDS[8], IDS[15]], calls=calls))
    assert adj(tmp_path, "000")["result"] == "admitted" and adj(tmp_path, "001")["result"] == "admitted"
    a3 = adj(tmp_path, "002")
    assert a3["result"] == "refused" and "A8" in {k for k, v in a3["checks"].items() if not v["ok"]}, a3["checks"]
    assert rep["stop"]["kind"] == "timeout" and "refused" in rep["stop"]["detail"], rep["stop"]
    s = sroot(tmp_path)
    assert not (s / "batch_002_resolution.json").exists() and not (tmp_path / "work/s1_x__a/batch_003.json").exists()
    assert screen_calls(calls) == IDS[:16], "nothing after the refused timeout"
    assert cr_coord.unresolved_stops(s), "a refusal is an ordinary unresolved stop"


def test_P3_a_refused_adjudication_halts_with_no_resolution_and_the_state_unchanged(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], calls=calls, elapsed=300.0))
    s = sroot(tmp_path)
    a = adj(tmp_path, "000")
    assert a["result"] == "refused" and not a["checks"]["A3"]["ok"] and a["event_key"] is not None
    assert a["evidence_sha256"]["state"] == sha(s / "batch_000_state.json"), "state bytes unchanged"
    assert not (s / "batch_000_resolution.json").exists() and not (tmp_path / "work/s1_x__a/batch_001.json").exists()
    assert rep["stop"]["kind"] == "timeout" and screen_calls(calls) == IDS[:6]


def test_P3_a_missing_attempt_identity_is_refused_and_recorded_without_an_event_key(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], drop_attempt=True))
    a = adj(tmp_path, "000")
    assert a["result"] == "refused" and a["event_key"] is None and a["attempt_id"] is None
    assert rep["stop"]["kind"] == "timeout" and not (sroot(tmp_path) / "batch_000_resolution.json").exists()


def test_P3_without_a_GO_a_timeout_halts_as_before_and_nothing_is_adjudicated(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, g2=False)       # r12 fix R1: no GO, no G2 prefix
    rep = run(root, tmp_path, go=None, _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"]["kind"] == "timeout" and not (sroot(tmp_path) / "adjudication").exists()
    assert _need(rep, "continuations", "go_ref") and rep["continuations"] == [] and rep["go_ref"] is None


def test_P3_evidence_changed_between_snapshot_and_resolution_halts_with_no_resolution(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    real = _tp().write_once

    def write_then_tamper(path, obj):
        real(path, obj)
        if Path(path).name.startswith("timeout_"):
            g = sroot(tmp_path) / "jobs" / IDS[5] / "guard.json"
            g.write_text(g.read_text(encoding="utf-8") + " ", encoding="utf-8")
    monkeypatch.setattr(_tp(), "write_once", write_then_tamper)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    assert adj(tmp_path, "000")["result"] == "admitted"
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists()
    assert rep["stop"]["kind"] == "timeout" and "recheck" in rep["stop"]["detail"], rep["stop"]


def test_P3_a_crash_after_the_adjudication_before_the_resolution_is_never_continued(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)

    def crash(*a, **k):
        raise cr_coord.CoordError("synthetic crash before the resolution")
    monkeypatch.setattr(cr_coord, "resolve_stop", crash)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"]["kind"] == "exception" and adj(tmp_path, "000")["result"] == "admitted"
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists()


def test_P3_a_continuation_needs_the_admission_reservation_left_on_the_shared_clock(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    t = [0.0]

    def clock():
        return t[0]

    def on_call(kind, job):
        if job == IDS[5]:
            t[0] = 10800 - 600.0                     # less than admission_reservation_s() + fence_s() left
    rep = run(root, tmp_path, clock=clock, _test_exec_factory=_with_hook(tfactory([IDS[5]]), on_call))
    assert rep["stop"]["kind"] == "fence" and "session_budget" in rep["stop"]["detail"], rep["stop"]
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists()
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists()


def _with_hook(fac, hook):
    def make(cfg):
        inner = fac(cfg)

        def seam(item, copy_root, job_dir):
            hook("screen", item["job_id"])
            return inner(item, copy_root, job_dir)
        seam.synthetic = True
        return seam
    return make


def test_P3_the_shared_clock_runs_out_across_batches_as_a_session_budget_stop(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    t = [0.0]

    def on_call(kind, job):
        if job == IDS[8]:
            t[0] = 10800 - 100.0                     # inside batch 001: the harness fence stops the next id
    rep = run(root, tmp_path, clock=lambda: t[0], _test_exec_factory=_with_hook(tfactory([IDS[5]]), on_call))
    st1 = read(sroot(tmp_path) / "batch_001_state.json")
    assert st1["stop_reason"] == f"session_budget: {IDS[9]}" and rep["stop"]["kind"] == "fence", rep["stop"]


# ----------------------------------------------------------------------------- G7: survivor union completion
def test_P3_completion_runs_the_ordered_deduplicated_survivor_union_across_batches(short_tmp):
    root, _ = toy(short_tmp, items=items(), completion=True)
    calls = []
    rep = run(root, short_tmp, _test_exec_factory=tfactory([IDS[5]], screen={IDS[9]: CLEAN_SURV, IDS[3]: CLEAN_SURV},
                                                        calls=calls))
    assert rep["stop"] is None, rep["stop"]
    comp = [(k, j) for k, j in calls if k != "screen"]
    assert comp == [("c1", IDS[3]), ("c2", IDS[3]), ("c1", IDS[9]), ("c2", IDS[9])], comp
    assert rep["final_label"][IDS[3]] == "survived" and rep["final_label"][IDS[9]] == "survived"


def test_P3_a_completion_timeout_halts_and_the_survivor_stays_uncompleted(short_tmp):
    root, _ = toy(short_tmp, items=items(), completion=True)
    rep = run(root, short_tmp, _test_exec_factory=tfactory(
        [IDS[5]], screen={IDS[3]: CLEAN_SURV, IDS[9]: CLEAN_SURV}, comp={("c1", IDS[9]): GUARD_TIMEOUT}))
    assert rep["stop"] is not None and rep["stop"].get("job") == IDS[9], rep["stop"]
    assert rep["final_label"][IDS[9]] is None and IDS[9] in rep["accounting_v2"]["uncompleted"]
    assert not list((sroot(short_tmp) / "completion").rglob("adjudication")), "no completion exception"


# ------------------------------------------------------------- §4: progression by verified lineage + acceptance
def _acceptance(tmp_path, cfg_id, disposition, *, go=GO, report=None, **extra):
    work = tmp_path / "work"
    croot = work / cfg_id.replace("/", "__")
    rp = report or croot / "report_session-000.json"
    rep = json.loads(rp.read_text(encoding="utf-8"))
    rec = {"schema": "s1-t15c-acceptance/1", "reviewer": "codex", "config_id": cfg_id, "work_root": str(work),
           "report_path": str(rp), "report_sha256": sha(rp), "disposition": disposition,
           "source_manifest_sha256": rep["manifest"]["sha256"], "plan_sha256": rep["plan"]["sha256"],
           "driver_sha256": rep["driver_sha256"], "policy_version": rep["policy_version"], "go_ref": go,
           "decision_ref": "codex-toy-1"}
    rec.update(extra)
    d = coord(tmp_path) / "s1_t15c_policy2_acceptance" / go
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{cfg_id.replace('/', '__')}.json"
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return p


def test_P3_the_next_config_needs_a_valid_chain_and_an_acceptance(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*acceptance"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    spy = []
    real = _tp().chain_problems
    real_acc = _tp().acceptance_problems

    def chain(c):
        spy.append("chain")
        return real(c)

    def acc(*a, **k):
        spy.append("acceptance")
        return real_acc(*a, **k)
    mp = pytest.MonkeyPatch()
    mp.setattr(_tp(), "chain_problems", chain)
    mp.setattr(_tp(), "acceptance_problems", acc)
    try:
        rep = run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    finally:
        mp.undo()
    assert rep["stop"] is None and "chain" in spy and "acceptance" in spy, spy
    assert rep["order"]["earlier"]["s1_x/a"]["status"] == "accepted_censored"


def test_P3_a_foreign_go_acceptance_or_a_censored_claim_on_a_clean_report_is_refused(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")              # T == 0: not censored
    with pytest.raises(cr_coord.CoordError, match=r"acceptance"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    _acceptance(tmp_path, "s1_x/a", "accepted_clean", go_ref="GO-OTHER")
    with pytest.raises(cr_coord.CoordError, match=r"acceptance"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")
    assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None


def test_P3_a_fork_or_an_orphan_in_the_earlier_config_root_is_refused_whatever_the_mtimes(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    assert adj(tmp_path, "000")["result"] == "admitted"
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    croot = tmp_path / "work" / "s1_x__a"
    orphan = croot / "session-000" / "adjudication" / "timeout_009.json"
    orphan.write_text("{}", encoding="utf-8")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    orphan.unlink()
    (croot / "report_session-001.json").write_text((croot / "report_session-000.json").read_text(encoding="utf-8"),
                                                   encoding="utf-8")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_P3_a_crash_before_the_report_blocks_the_next_config(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    real = _drv()._finish

    def no_report(rep, croot, sroot_, t0):
        raise OSError("synthetic crash before the report")
    monkeypatch.setattr(_drv(), "_finish", no_report)
    with pytest.raises(OSError):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[23]]))
    assert adj(tmp_path, "000")["terminal"] is True, "the crash is after the terminal transition"
    monkeypatch.setattr(_drv(), "_finish", real)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_P3_policy2_has_no_review_ref_and_no_mtime_selection():
    import inspect
    assert "review_ref" not in inspect.signature(_drv().session).parameters
    src = inspect.getsource(_drv()._check_order)
    assert "st_mtime" not in src and "review_ref" not in src
    with pytest.raises(SystemExit):
        _drv().main(["session", "--src-root", "R", "--work-root", "W", "--config", "s1_x/a", "--review-ref", "x"])


def test_P3_stage_B_must_bind_the_acceptance_hashes_it_names(tmp_path, monkeypatch):
    """Stage B binds the acceptances of the configs NOT run under it (the legacy bridge and the retained halt);
    fix round 1: rewritten on the bridge / waiver setup, since a stage B re-issued after a config ran under it now
    breaks that config's lineage (finding 2). r12 fix R1: on the /2 chain - the adopted prefix's acceptances."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    pf = prefix(tmp_path)["acceptances"]
    write_stage(tmp_path, root, "B", acceptances={LEG: "0" * 64})
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    write_stage(tmp_path, root, "B", acceptances=dict(pf))
    assert run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())["stop"] is None
    (coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_B.json").unlink()
    import shutil
    shutil.rmtree(tmp_path / "work" / "s1_x__a")
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        _run(root, tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path),
             _test_exec_factory=factory(), **prefix_kw(tmp_path))


# ------------------------------------------------- D1 + v2 §2: the legacy bridge, the waiver and config 3
def _retained_setup(tmp_path, monkeypatch, state_elsewhere=False, g1=False):
    """Configs a (legacy clean, policy/1-shaped) and b (retained timeout halt), built with the order check off
    (test SETUP only); then the test-only identity tables for both.
    r12 fix R1: bridge-legacy / waive-halt and a progression past a bridge / waiver under a /1 GO exist only as G1
    history now (the successor driver refuses every /1 record). ``g1=True`` reproduces that era for the rest of the
    test (the frozen G1 driver simulated: its v2p2 plan as plan.json, the /1 gate), as the toy G1 builders do."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b", "c"), g2=False)
    if g1:
        import shutil
        shutil.copyfile(tmp_path / "plan.json", tmp_path / "plan_g2.json")
        shutil.copyfile(tmp_path / "plan_v2p2.json", tmp_path / "plan.json")
        g1_mode(monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(_drv(), "_check_order", lambda *a, **k: {"earlier": {}})
        _run(root, tmp_path / "work", "s1_x/a", go_ref=None, _test_coord_root=coord(tmp_path),
             _test_exec_factory=factory())
        _run(root, tmp_path / "work", "s1_x/b", go_ref=None, _test_coord_root=coord(tmp_path),
             _test_exec_factory=tfactory([IDS[19]]))
    work = tmp_path / "work"
    ra = work / "s1_x__a" / "report_session-000.json"
    rep = json.loads(ra.read_text(encoding="utf-8"))
    rep.update(policy_version="a3-t15cp2-policy/1", review_ref=None)          # synthetic policy/1-shaped report
    if state_elsewhere:                    # fix round 1 (finding 10): same bytes, but outside the config root
        other = work / "elsewhere" / "batch_000_state.json"
        other.parent.mkdir(parents=True)
        other.write_bytes((work / "s1_x__a/session-000/batch_000_state.json").read_bytes())
        rep["screening"]["state"] = str(other)
    ra.write_text(json.dumps(rep, indent=1, sort_keys=True), encoding="utf-8")
    old_go, old_acc = tmp_path / "old_go.txt", tmp_path / "old_acc.txt"
    old_go.write_text("toy old GO\n", encoding="utf-8")
    old_acc.write_text("toy old acceptance\n", encoding="utf-8")
    plan = Path(root).parent / "plan.json"
    legacy = {"s1_x/a": {
        "config_id": "s1_x/a", "work_root": str(work), "report_rel": "s1_x__a/report_session-000.json",
        "report_sha256": sha(ra), "state_rel": "s1_x__a/session-000/batch_000_state.json",
        "state_sha256": sha(work / "s1_x__a/session-000/batch_000_state.json"),
        "batch_spec_rel": "s1_x__a/batch_000.json", "batch_spec_sha256": sha(work / "s1_x__a/batch_000.json"),
        "policy_version": "a3-t15cp2-policy/1", "plan_path": str(plan), "plan_sha256": sha(plan),
        "driver_sha256": rep["driver_sha256"], "source_manifest_sha256": rep["manifest"]["sha256"],
        "src_root": str(root), "old_go_path": str(old_go), "old_go_sha256": sha(old_go),
        "old_acceptance_path": str(old_acc), "old_acceptance_sha256": sha(old_acc), "sample": IDS,
        "grants": {"progression_only": True, "cap_eligible": False, "new_result": False}}}
    sb = json.loads((work / "s1_x__b/session-000/batch_000_state.json").read_text(encoding="utf-8"))
    k = sum(1 for v in sb["labels"].values() if v == "killed")
    halts = {"s1_x/b": {
        "config_id": "s1_x/b", "work_root": str(work), "report_rel": "s1_x__b/report_session-000.json",
        "report_sha256": sha(work / "s1_x__b/report_session-000.json"),
        "state_rel": "s1_x__b/session-000/batch_000_state.json",
        "state_sha256": sha(work / "s1_x__b/session-000/batch_000_state.json"), "batch_id": "000",
        "job_id": IDS[19], "attempt_id": att(IDS[19]), "counts": {"K": k, "S": 0, "T": 1, "P": 4, "Q": 1},
        "src_root": str(root)}}
    (tmp_path / "toy_tables.json").write_text(json.dumps({"legacy": legacy, "halts": halts}), encoding="utf-8")
    return root, legacy, halts


def _tables(legacy, halts):
    return {"_test_legacy_bridges": legacy, "_test_retained_halts": halts, "plan": legacy["s1_x/a"]["plan_path"]}


def test_P3_config_3_passes_the_genuine_bridge_and_waiver_and_refuses_either_missing(tmp_path, monkeypatch):
    """r12 fix R1: on the /2 chain - the bridge and waiver are G1's (written in the toy G1, adopted by the edge);
    the next config passes them and refuses either missing."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    bp, wp = tmp_path / "work/s1_x__0a/legacy_bridge.json", tmp_path / "work/s1_x__0b/halt_waiver.json"
    br, wv = read(bp), read(wp)
    assert _need(br, "grants") and br["grants"] == {"progression_only": True, "cap_eligible": False, "new_result": False}
    assert wv["timeouts_counted"] == 1 and not (tmp_path / "work/s1_x__0b/session-000/batch_000_resolution.json").exists()
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    assert rep["stop"] is None and rep["order"]["earlier"][LEG]["status"] == "accepted_legacy_clean"
    assert rep["order"]["earlier"][HALT]["status"] == "accepted_retained_halt"
    for missing in (bp, wp):                                   # rejects either missing bridge / waiver
        saved = missing.read_bytes()
        missing.unlink()
        import shutil
        shutil.rmtree(tmp_path / "work" / "s1_x__a", ignore_errors=True)
        with pytest.raises(cr_coord.CoordError, match=r"bridge|waiver"):
            run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
        missing.write_bytes(saved)


def test_P3_bridge_creation_refuses_a_second_write_and_needs_stage_A(tmp_path, monkeypatch):
    """r12 fix R1: a G1-era write (bridge-legacy / waive-halt have no successor authority: test_cr_calibrate_r12r1
    shows the current gate refuses them), so its behaviour is reproduced under the simulated frozen G1 gate - the
    code that builds every toy G1 predecessor."""
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch, g1=True)
    t = _tables(legacy, halts)
    with pytest.raises(cr_coord.CoordError, match=r"stage A"):
        _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    write_stage(tmp_path, root, "B")
    (coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_A.json").unlink()      # fix round 3: stage B alone
    with pytest.raises(cr_coord.CoordError, match=r"stage A"):
        _fn("waive_halt")(tmp_path / "work", "s1_x/b", go_ref=GO, operator_ref="op",
                          _test_coord_root=coord(tmp_path), **t)
    write_stage(tmp_path, root, "A")
    _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    before = (tmp_path / "work/s1_x__a/legacy_bridge.json").read_bytes()
    with pytest.raises(cr_coord.CoordError, match=r"bridge"):
        _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    assert (tmp_path / "work/s1_x__a/legacy_bridge.json").read_bytes() == before
    with pytest.raises(cr_coord.CoordError, match=r"no legacy bridge"):
        _fn("bridge_legacy")(tmp_path / "work", "s1_x/b", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    with pytest.raises(cr_coord.CoordError, match=r"no retained halt"):
        _fn("waive_halt")(tmp_path / "work", "s1_x/a", go_ref=GO, operator_ref="op",
                          _test_coord_root=coord(tmp_path), **t)


def test_P3_the_bridge_and_waiver_write_nothing_else_and_change_no_retained_file(tmp_path, monkeypatch):
    """r12 fix R1: a G1-era write (bridge-legacy / waive-halt have no successor authority: test_cr_calibrate_r12r1
    shows the current gate refuses them), so its behaviour is reproduced under the simulated frozen G1 gate - the
    code that builds every toy G1 predecessor."""
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch, g1=True)
    t = _tables(legacy, halts)
    write_stage(tmp_path, root, "A")
    work = tmp_path / "work"
    before = {p: p.read_bytes() for p in work.rglob("*") if p.is_file()}
    spy = []
    real_b, real_w = _tp().bridge_problems, _tp().waiver_problems
    monkeypatch.setattr(_tp(), "bridge_problems", lambda *a, **k: spy.append("b") or real_b(*a, **k))
    monkeypatch.setattr(_tp(), "waiver_problems", lambda *a, **k: spy.append("w") or real_w(*a, **k))
    _fn("bridge_legacy")(work, "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    _fn("waive_halt")(work, "s1_x/b", go_ref=GO, operator_ref="op", _test_coord_root=coord(tmp_path), **t)
    after = {p: p.read_bytes() for p in work.rglob("*") if p.is_file()}
    assert {p for p in after if p not in before} == {work / "s1_x__a/legacy_bridge.json",
                                                     work / "s1_x__b/halt_waiver.json"}
    assert all(after[p] == b for p, b in before.items()), "no retained file changes"
    assert spy == ["b", "w"], "the driver uses the module's predicates"


def test_P3_a_waiver_with_a_tampered_retained_state_is_refused(tmp_path, monkeypatch):
    """r12 fix R1: a G1-era write (bridge-legacy / waive-halt have no successor authority: test_cr_calibrate_r12r1
    shows the current gate refuses them), so its behaviour is reproduced under the simulated frozen G1 gate - the
    code that builds every toy G1 predecessor."""
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch, g1=True)
    write_stage(tmp_path, root, "A")
    halts["s1_x/b"]["counts"]["K"] += 1
    with pytest.raises(cr_coord.CoordError, match=r"waiver"):
        _fn("waive_halt")(tmp_path / "work", "s1_x/b", go_ref=GO, operator_ref="op",
                          _test_coord_root=coord(tmp_path), **_tables(legacy, halts))
    assert not (tmp_path / "work/s1_x__b/halt_waiver.json").exists()


# ------------------------------------------------------------------------- D4: the persisted event ledger
def job_identity(jd: Path, job: str, attempt: str, *, guard=True, classification=True, attempt_dir=True):
    """Fix round 3 (ruling R4.3): the on-disk source evidence of one attempt's identity (guard.json + classification
    guard_attempt + the attempt directory); each part can be left out independently."""
    jd.mkdir(parents=True, exist_ok=True)
    if attempt_dir:
        (jd / f"attempt-{attempt}").mkdir(exist_ok=True)
    if guard:
        (jd / "guard.json").write_text(json.dumps({"job_id": job, "attempt": attempt, "status": "timeout",
                                                   "attempt_dir": str(jd / f"attempt-{attempt}")}), encoding="utf-8")
    if classification:
        (jd / "classification.json").write_text(json.dumps({"items": [{"job_id": job, "raw": {
            "guard_attempt": attempt}}]}), encoding="utf-8")


def ledger_work(tmp_path):
    """A waiver (s1_locks), a KEYED refused adjudication (s1_c) and an interrupted attempt with verified identity
    (s1_d): three events, certain."""
    work = tmp_path / "w"
    (work / "s1_locks").mkdir(parents=True)
    (work / "s1_locks" / "halt_waiver.json").write_text(json.dumps({
        "event_key": ["s1_locks", "000", "cb" * 16, "6b" * 16], "timeouts_counted": 1, "config_id": "s1_locks",
        "batch_id": "000"}), encoding="utf-8")
    (work / "s1_locks/session-000").mkdir()
    (work / "s1_locks/session-000/batch_000_state.json").write_text(json.dumps({
        "batch_id": "000", "batch": ["cb" * 16], "done": [], "labels": {"cb" * 16: "timeout"}, "results": {},
        "stopped": True, "stop_reason": "timeout: " + "cb" * 16, "pending": [],
        "config": {"config_id": "s1_locks"}}), encoding="utf-8")
    a = work / "s1_c/session-000/adjudication"
    a.mkdir(parents=True)
    (a / "timeout_000.json").write_text(json.dumps({"result": "refused", "event_key": ["s1_c", "000", "aa" * 16,
                                                                                       "ab" * 16],
                                                    "config_id": "s1_c", "batch_id": "000"}), encoding="utf-8")
    d = work / "s1_d/session-000"
    job_identity(d / "jobs" / ("dd" * 16), "dd" * 16, "de" * 16)
    (d / "batch_000_state.json").write_text(json.dumps({
        "batch_id": "000", "batch": ["dd" * 16, "ee" * 16], "done": [], "labels": {}, "results": {},
        "stopped": False, "stop_reason": None, "pending": ["dd" * 16, "ee" * 16],
        "config": {"config_id": "s1_d"}}), encoding="utf-8")
    return work, a, d


def test_P3_the_ledger_counts_the_waiver_refusals_and_interrupted_attempts_from_disk(tmp_path):
    """Fix round 3 (review R1): amended - every source is fully keyed here, so the count is certain (3)."""
    work, a, d = ledger_work(tmp_path)
    led = _need(_fn("ledger_from_disk")(work, exclude=None), "uncertain", "used")
    assert led["uncertain"] is None and led["used"] == 3, led
    (a / "timeout_000.json").write_text('{"result": "refused", "result": "admitted"}', encoding="utf-8")
    assert _fn("ledger_from_disk")(work, exclude=None)["uncertain"] is not None, "duplicate keys: uncertain"


def test_R1_a_keyless_refusal_on_disk_makes_the_whole_ledger_uncertain(tmp_path):
    work, a, d = ledger_work(tmp_path)
    (a / "timeout_000.json").write_text(json.dumps({"result": "refused", "event_key": None, "config_id": "s1_c",
                                                    "batch_id": "000"}), encoding="utf-8")
    led = _fn("ledger_from_disk")(work, exclude=None)
    assert led["uncertain"] is not None and led.get("keyless") == 1, led
    assert _tp().within_bounds(led, "s1_x/a") is False


@pytest.mark.parametrize("missing", ["guard", "classification", "attempt_dir", "mismatch", "mismatch_both_dirs",
                                     "guard_job"])
def test_R4_3_an_attempt_identity_without_its_source_evidence_is_uncertain(tmp_path, missing):
    """Ruling R4.3: a raw stopped / interrupted attempt counts only with a VERIFIED key (guard.json attempt ==
    classification guard_attempt, the attempt directory present, guard.json for this job); remove each part alone."""
    work, a, d = ledger_work(tmp_path)
    jd = d / "jobs" / ("dd" * 16)
    for p in sorted(jd.rglob("*"), reverse=True):
        p.rmdir() if p.is_dir() else p.unlink()
    if missing in ("mismatch", "mismatch_both_dirs"):
        job_identity(jd, "dd" * 16, "de" * 16)
        (jd / "classification.json").write_text(json.dumps({"items": [{"job_id": "dd" * 16, "raw": {
            "guard_attempt": "df" * 16}}]}), encoding="utf-8")
        if missing == "mismatch_both_dirs":                # the classification's attempt dir exists too
            (jd / ("attempt-" + "df" * 16)).mkdir()
    elif missing == "guard_job":
        job_identity(jd, "ee" * 16, "de" * 16)
    else:
        job_identity(jd, "dd" * 16, "de" * 16, **{missing: False})
    assert _fn("_attempt_of")(d, "dd" * 16) is None, missing
    led = _fn("ledger_from_disk")(work, exclude=None)
    assert led["uncertain"] is not None, (missing, led)


def test_R4_3_a_verified_unadjudicated_raw_timeout_counts_once(tmp_path):
    work, a, d = ledger_work(tmp_path)
    s = work / "s1_e/session-000"
    job_identity(s / "jobs" / ("ef" * 16), "ef" * 16, "fa" * 16)
    (s / "batch_000_state.json").write_text(json.dumps({
        "batch_id": "000", "batch": ["ef" * 16], "done": [], "labels": {"ef" * 16: "timeout"}, "results": {},
        "stopped": True, "stop_reason": "timeout: " + "ef" * 16, "pending": [],
        "config": {"config_id": "s1_e"}}), encoding="utf-8")
    led = _fn("ledger_from_disk")(work, exclude=None)
    assert led["uncertain"] is None and led["used"] == 4 and ["s1_e", "000", "ef" * 16, "fa" * 16] in led["events"]
    assert _fn("ledger_from_disk")(work, exclude=("s1_e", "000"))["used"] == 3, "the candidate is excluded"




# ------------------------------------------------------------------------- wiring: the module decides (9f68eb98)
def test_P3_the_driver_obeys_the_modules_admission_decision(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    seen = []
    real = _tp().admit

    def refuse(ev):
        seen.append(ev["batch_id"])
        rec = real(ev)
        rec["result"] = "refused"
        rec["checks"]["A8"] = {"ok": False, "why": "spy refusal"}
        return rec
    monkeypatch.setattr(_tp(), "admit", refuse)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    assert seen == ["000"] and rep["stop"]["kind"] == "timeout"
    assert adj(tmp_path, "000")["result"] == "refused" and not (sroot(tmp_path) / "batch_000_resolution.json").exists()


def test_P3_the_driver_takes_pending_after_from_the_module(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    real = _tp().admit
    monkeypatch.setattr(_tp(), "admit", lambda ev: dict(real(ev), pending_after=IDS[7:]))
    calls = []
    run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], calls=calls))
    man = read(tmp_path / "work/s1_x__a/batch_001.json")
    assert man["items"] == IDS[7:], "the continuation batch is exactly the module's pending_after"


def test_P3_the_driver_uses_the_modules_accounting_and_ledger(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    calls = {"acc": 0, "led": 0}
    ra, rl = _tp().accounting, _tp().event_ledger

    def acc(*a, **k):
        calls["acc"] += 1
        return ra(*a, **k)

    def led(*a, **k):
        calls["led"] += 1
        return rl(*a, **k)
    monkeypatch.setattr(_tp(), "accounting", acc)
    monkeypatch.setattr(_tp(), "event_ledger", led)
    run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    assert calls["acc"] >= 1 and calls["led"] >= 1, calls


def test_P3_the_cli_wires_the_new_subcommands_and_session_go_ref(tmp_path, monkeypatch):
    drv = _drv()
    order = []
    monkeypatch.setattr(drv, "load_harness", lambda src, *, fresh, **kw: order.append(("load", str(src), fresh)))
    monkeypatch.setattr(drv, "session", lambda s, w, c, **kw: order.append(("session", kw)) or {"stop": None})
    monkeypatch.setattr(drv, "bridge_legacy", lambda w, c, **kw: order.append(("bridge", str(w), c, kw)) or {})
    monkeypatch.setattr(drv, "waive_halt", lambda w, c, **kw: order.append(("waive", str(w), c, kw)) or {})
    assert drv.main(["session", "--src-root", "R", "--work-root", "W", "--config", "s1_x/a", "--go-ref", "G"]) == 0
    assert order[-1] == ("session", {"go_ref": "G"}), order
    assert drv.main(["bridge-legacy", "--config", "s1_journal", "--go-ref", "G"]) == 0
    assert order[-1][0] == "bridge" and order[-1][2] == "s1_journal" and order[-1][3] == {"go_ref": "G"}
    assert Path(order[-1][1]) == Path("C:/cr15c/w2"), "the bridge's work root is the table's, not a CLI choice"
    assert drv.main(["waive-halt", "--config", "s1_locks", "--go-ref", "G", "--operator-ref", "O"]) == 0
    assert order[-1][0] == "waive" and order[-1][3] == {"go_ref": "G", "operator_ref": "O"}
    for bad in (["bridge-legacy", "--config", "s1_journal"], ["waive-halt", "--config", "s1_locks", "--go-ref", "G"],
                ["bridge-legacy", "--config", "s1_journal", "--go-ref", "G", "--work-root", "X"]):
        with pytest.raises(SystemExit):
            drv.main(bad)


# ===================================================================================== fix round 1 (task review)
def _progression(tmp_path, monkeypatch, **setup):
    """Configs a (legacy) and b (retained halt) with a written bridge, waiver, both acceptances and a stage B
    binding them; returns what config c's run needs."""
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch, **setup)
    t = _tables(legacy, halts)
    write_stage(tmp_path, root, "A")
    _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    _fn("waive_halt")(tmp_path / "work", "s1_x/b", go_ref=GO, operator_ref="op-toy", _test_coord_root=coord(tmp_path),
                      **t)
    bp, wp = tmp_path / "work/s1_x__a/legacy_bridge.json", tmp_path / "work/s1_x__b/halt_waiver.json"

    def accept():
        pa = _acceptance(tmp_path, "s1_x/a", "accepted_legacy_clean", bridge_path=str(bp), bridge_sha256=sha(bp))
        pb = _acceptance(tmp_path, "s1_x/b", "accepted_retained_halt", waiver_path=str(wp), waiver_sha256=sha(wp))
        write_stage(tmp_path, root, "B", acceptances={"s1_x/a": sha(pa), "s1_x/b": sha(pb)})
    accept()
    return root, t, bp, wp, ("s1_x/a", "s1_x/b"), accept


def _retamper(p, **changes):
    rec = json.loads(Path(p).read_text(encoding="utf-8"))
    rec.update(changes)
    Path(p).write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")


def test_F1_a_later_batch_state_tampered_after_acceptance_blocks_the_next_config(tmp_path):
    """Finding 1: every screening batch state is bound to the accepted report (screening_batches[b].state_sha256)."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    assert rep["screening_batches"]["001"]["state_sha256"] == sha(sroot(tmp_path) / "batch_001_state.json")
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    p = sroot(tmp_path) / "batch_001_state.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    st["labels"][IDS[9]] = "survived"                                  # relabelled after the acceptance
    p.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*(state|batch 001)"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_F1_a_changed_resolution_blocks_the_next_config(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    _retamper(sroot(tmp_path) / "batch_000_resolution.json", note="edited later")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*resolution"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


@pytest.mark.parametrize("field,value", [("driver_sha256", "0" * 64), ("timeout_policy", {"sha256": "0" * 64}),
                                         ("inventory_sha256", "0" * 64), ("manifest", {"sha256": "0" * 64})])
def test_F2_an_earlier_report_from_other_code_or_inputs_is_refused(tmp_path, field, value):
    """Finding 2: even with a consistent acceptance of the changed report, a report not produced by the code /
    inputs the current stage B binds is refused (changed code returns for review)."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    rp = tmp_path / "work/s1_x__a/report_session-000.json"
    rep = json.loads(rp.read_text(encoding="utf-8"))
    rep[field] = value
    rp.write_text(json.dumps(rep, indent=1, sort_keys=True), encoding="utf-8")
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_F2_a_stage_B_reissued_with_other_bytes_under_the_same_go_ref_breaks_the_lineage(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    assert rep["go_stage"]["sha256"] == sha(coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_B.json")
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")
    write_stage(tmp_path, root, "B", operator_authorization_ref="operator-reissued")    # same go_ref, other bytes
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*stage B"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


@pytest.mark.parametrize("over", [{"driver_sha256": "0" * 64}, {"timeout_policy_sha256": "0" * 64},
                                  {"plan_sha256": "0" * 64}, {"operations": ["session", "x"]}])
def test_F3_a_stage_B_record_that_binds_other_code_or_is_not_stage_B_is_refused(tmp_path, over):
    """Finding 3: only tp.go_stage_problems sees these (the file exists; no acceptance hash is involved)."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    write_stage(tmp_path, root, "B", **over)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_F3_a_stage_A_body_in_the_stage_B_file_is_refused(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    a = write_stage(tmp_path, root, "A")
    b = coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_B.json"
    b.write_bytes(a.read_bytes())
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())


def test_F3_a_stage_B_body_in_the_stage_A_file_refuses_the_bridge_write(tmp_path, monkeypatch):
    """r12 fix R1: on the /2 chain - a /2 stage B body in the stage A file refuses the one stage A write
    (retain-policy-halt, and its preview) and the G1-only bridge write; nothing is written."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    b = write_stage(tmp_path, root, "B")
    a = coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_A.json"
    a.write_bytes(b.read_bytes())
    work = tmp_path / "work"
    before = {q: q.read_bytes() for q in work.rglob("*") if q.is_file()}
    kw = dict(_test_coord_root=coord(tmp_path), **prefix_kw(tmp_path))
    for fn in ("preview_policy_halt_retention", "retain_policy_halt"):
        with pytest.raises(cr_coord.CoordError, match=r"stage A"):
            _fn(fn)(work, TRIAL, go_ref=GO, _test_coord_root=coord(tmp_path), _test_policy_halts=kw[
                "_test_policy_halts"], _test_adoption=kw["_test_adoption"])
    with pytest.raises(cr_coord.CoordError, match=r"stage A"):
        _fn("bridge_legacy")(work, LEG, go_ref=GO, _test_coord_root=coord(tmp_path),
                             _test_legacy_bridges=kw["_test_legacy_bridges"],
                             _test_retained_halts=kw["_test_retained_halts"])
    assert {q: q.read_bytes() for q in work.rglob("*") if q.is_file()} == before


@pytest.mark.parametrize("which", ["bridge", "waiver"])
def test_F3_a_tampered_bridge_or_waiver_is_refused_at_progression_even_when_reaccepted(tmp_path, monkeypatch, which):
    """Finding 3: the record is edited AFTER the stage A write and the acceptance + stage B are re-issued over the
    new bytes - only tp.verify_bridge / tp.verify_waiver can see it."""
    # r12 fix R1: on the /2 chain - the G1 bridge / waiver edited after their write; the /2 acceptance and stage B
    # are re-issued over the new bytes (the edge, a reviewed table, still names the original ones)
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    assert run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())["stop"] is None
    import shutil
    shutil.rmtree(tmp_path / "work" / "s1_x__a")
    cfg = LEG if which == "bridge" else HALT
    rp = tmp_path / "work" / cfg.replace("/", "__") / ("legacy_bridge.json" if which == "bridge" else
                                                       "halt_waiver.json")
    _retamper(rp, note="edited after the stage A write")
    acc = prefix_acceptance(tmp_path, cfg)
    write_stage(tmp_path, root, "B", acceptances={cfg: sha(acc)})
    with pytest.raises(cr_coord.CoordError, match=which):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())


def test_F3_the_progression_calls_the_modules_verify_predicates(tmp_path, monkeypatch):
    """r12 fix R1: on the /2 chain - the stage gate's predicate is tp.go_stage2_problems (tp.go_stage_problems is no
    current gate any more and must not be consulted)."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    seen = []
    for name in ("verify_bridge", "verify_waiver", "go_stage2_problems", "go_stage_problems"):
        real = getattr(_tp(), name)
        monkeypatch.setattr(_tp(), name, lambda *a, _r=real, _n=name, **k: seen.append(_n) or _r(*a, **k))
    assert run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())["stop"] is None
    assert {"verify_bridge", "verify_waiver", "go_stage2_problems"} <= set(seen), seen
    assert "go_stage_problems" not in seen, seen


def test_F4_the_timing_summary_is_marked_censored_when_T_is_positive(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    acc = rep["accounting"]
    assert acc.get("timing_censored") is True and "censored" in str(acc.get("timing_note")), acc.keys()


def test_F4_a_session_without_timeouts_has_an_uncensored_timing_summary(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    assert rep["accounting"].get("timing_censored") is False


def test_F10_a_legacy_report_whose_state_lies_outside_its_config_root_is_refused(tmp_path, monkeypatch):
    """Finding 10: the acceptance's state check is contained in the CONFIG root, not the work root. r12 fix R1: a
    G1-era progression (the G1 acceptance containment; under G2 the same tp.acceptance_problems check re-validates
    the adopted G1 acceptance as predecessor evidence), reproduced under the simulated frozen G1 gate."""
    root, t, bp, wp, req, accept = _progression(tmp_path, monkeypatch, state_elsewhere=True, g1=True)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*acceptance"):
        run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)


# ===================================================================================== fix round 2 (re-review 1)
def test_R1_the_recorded_stage_hash_is_of_exactly_the_bytes_validated(tmp_path, monkeypatch):
    """R1: the stage record is read ONCE per gate; validation, parsing and the recorded sha256 use that one buffer.
    A further read of the file (here returning other bytes) must not be what the report records. r12 fix R1 (/2
    chain): the /2 session gate runs twice (at the gate and again just before admission, amendment 4), so the file
    is read exactly twice, each time the validated bytes."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    p = write_stage(tmp_path, root, "B")
    good = p.read_bytes()
    real = Path.read_bytes
    reads = []

    def read_bytes(self):
        if Path(self) == p:
            reads.append(1)
            return good if len(reads) <= 2 else good + b"\n "       # a later read sees different bytes
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    monkeypatch.setattr(Path, "read_bytes", real)
    assert rep["go_stage"]["sha256"] == hashlib.sha256(good).hexdigest(), "the hash is of the validated bytes"
    assert len(reads) == 2, f"the stage record was read {len(reads)} times (once per gate)"


def test_R2_an_earlier_report_with_an_edited_identity_is_refused_even_when_reaccepted(tmp_path):
    """R2: the config identity is RECOMPUTED from the src_root cr.toml, never taken from the earlier report."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    rp = tmp_path / "work/s1_x__a/report_session-000.json"
    rep = json.loads(rp.read_text(encoding="utf-8"))
    rep["identity"]["cr_toml_sha256"] = "0" * 64
    rp.write_text(json.dumps(rep, indent=1, sort_keys=True), encoding="utf-8")
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")                     # re-accepted over the edited bytes
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*identity"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


# ===================================================================================== fix round 3 (Codex d790204)
def _refusal():
    return (cr_coord.CoordError, _drv().HarnessRefused)


# --- review R1 / ruling c33b0e84/R2: abundant nominal capacity + ONE keyless event rejects admission
@pytest.mark.parametrize("kind", ["keyless_refusal", "unverified_attempt"])
def test_R1_one_keyless_event_elsewhere_rejects_admission_despite_abundant_capacity(tmp_path, kind):
    root, _ = toy(tmp_path, items=items(), completion=False)
    other = tmp_path / "work" / "s1_other" / "session-000"
    if kind == "keyless_refusal":
        (other / "adjudication").mkdir(parents=True)
        (other / "adjudication" / "timeout_000.json").write_text(json.dumps({
            "result": "refused", "event_key": None, "config_id": "s1_other", "batch_id": "000"}), encoding="utf-8")
    else:                                         # a raw stopped timeout whose attempt cannot be verified
        other.mkdir(parents=True)
        (other / "batch_000_state.json").write_text(json.dumps({
            "batch_id": "000", "batch": ["ab" * 16], "done": [], "labels": {"ab" * 16: "timeout"}, "results": {},
            "stopped": True, "stop_reason": "timeout: " + "ab" * 16, "pending": [],
            "config": {"config_id": "s1_other"}}), encoding="utf-8")
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], calls=calls))
    a = adj(tmp_path, "000")
    bad = {k for k, v in a["checks"].items() if not v["ok"]}
    assert a["result"] == "refused" and bad == {"A8"} and "uncertain" in a["checks"]["A8"]["why"], a["checks"]
    # r12 fix R1 (/2 chain): the adopted G1 waiver of the prefix is one more counted event (as s1_locks is)
    assert a["budget"]["used_before"] in (None, 0, 1, 2), "nominal capacity was abundant (at most 2 of 4 used)"
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists()
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists() and screen_calls(calls) == IDS[:6]
    assert rep["stop"]["kind"] == "timeout" and "refused" in rep["stop"]["detail"]


# --- review R2 / Plan binding: the historical plan is immutable; policy/2 has its own pinned plan identity
HIST_SHA = "89457cfac0f80560b5dd670318f6eb3de9210eb03df5c57f844032efa8a39d8c"


def _plans() -> Path:
    return Path(_drv().__file__).resolve().parent / "plans"


def test_R2_the_historical_plan_keeps_its_original_path_and_bytes():
    p = _plans() / "sampling_v2.json"
    assert p.is_file() and sha(p) == HIST_SHA, "the historically referenced blob at its original path"
    assert not (_plans() / "sampling_v2_policy1.json").exists(), "no renamed copy stands in for it"
    lb = _tp().LEGACY_BRIDGES["s1_journal"]
    assert Path(lb["plan_path"]).resolve() == p.resolve() and lb["plan_sha256"] == HIST_SHA
    assert Path(_fn("LEGACY_PLAN_PATH")).resolve() == p.resolve()
    old = json.loads(p.read_text(encoding="utf-8"))
    assert old["schema"] == "a3-t15cp2-sampling/2" and old["plan_version"] == 2
    assert old["driver"]["sha256"] == lb["driver_sha256"], "it still binds the policy/1 driver it was built for"


def test_R2_the_policy2_plan_is_a_distinct_identity_that_pins_the_policy_module():
    # r12D (R1): PLAN_PATH is now the successor plan sampling_v2p3.json (P3 identity); the G1 plan v2p2 is history
    new = Path(_fn("PLAN_PATH"))
    assert new.name == "sampling_v2p3.json" and new.resolve() != (_plans() / "sampling_v2.json").resolve()
    plan = json.loads(new.read_text(encoding="utf-8"))
    assert plan["schema"] == _fn("P3_PLAN_SCHEMA") and plan["schema"] != "a3-t15cp2-sampling/2"
    assert plan["plan_version"] == _fn("P3_PLAN_VERSION") and plan["plan_version"] != 2
    assert plan["timeout_policy"] == {"rel": "research/s1/cr_tools/cr_timeout_policy.py",
                                      "sha256": sha(_tp().__file__), "version": "timeout-nonkill/1",
                                      "policy_version": "a3-t15cp2-policy/2"}
    assert plan["driver"]["sha256"] == sha(_drv().__file__) and plan["probe"]["sha256"] == sha(_fn("PROBE_PATH"))
    sup = plan["supersedes"]
    assert sup["path"] == "research/s1/cr_tools/plans/sampling_v2.json" and sup["sha256"] == HIST_SHA and sup["reason"]
    assert _fn("plan_pin_problems")(plan) == []


def test_R2_the_rebuild_changed_bindings_only_and_the_frozen_selection_is_identical():
    """Independent comparison of the frozen sample ids / order / eligibility / seed (none) / strata between the
    historical and the policy/2 plans: no resampling, no top-up, no reselection."""
    old = json.loads((_plans() / "sampling_v2.json").read_text(encoding="utf-8"))
    new = json.loads(Path(_fn("PLAN_PATH")).read_text(encoding="utf-8"))
    for k in ("algorithm_revision", "purpose", "scope", "source", "classifier", "selection", "eligible_total",
              "diagnostic_children_ceiling", "eligibility", "builder", "bounds", "predecessor", "planned_root"):
        assert new[k] == old[k], k
    assert old["selection"]["randomness"] == "none" == new["selection"]["randomness"], "no seed exists to change"
    assert [c["config"] for c in new["configs"]] == [c["config"] for c in old["configs"]] and len(old["configs"]) == 12
    for o, n in zip(old["configs"], new["configs"]):
        for k in ("calibration_batch", "eligible", "strata", "kept_order_sha256", "kept_count", "inventory_sha256",
                  "filtered_sha256", "module_rel", "source_sha256", "preflight"):
            assert n[k] == o[k], (o["config"], k)
        assert n == o, o["config"]
    changed = {k for k in set(old) | set(new) if old.get(k) != new.get(k)}
    assert changed == {"schema", "plan_version", "status", "driver", "timeout_policy", "rebinder",
                       "supersedes", "predecessor_plan"}, changed          # r12D: + the successor's predecessor_plan


DRIFT = "ab" * 32


def _drift(monkeypatch):
    """A policy-module-ONLY drift: the module's bytes now hash differently; driver, probe, classifier, plan and
    every other input are unchanged."""
    assert hasattr(_drv(), "_policy_module_sha"), "cr_calibrate._policy_module_sha exists (one module hash source)"
    monkeypatch.setattr(_drv(), "_policy_module_sha", lambda: DRIFT)


@pytest.mark.parametrize("case,fn", [
    ("module_sha", lambda p: p["timeout_policy"].update(sha256="0" * 64)),
    ("module_rel", lambda p: p["timeout_policy"].update(rel="research/s1/cr_tools/other.py")),
    ("module_version", lambda p: p["timeout_policy"].update(version="timeout-nonkill/2")),
    ("module_policy", lambda p: p["timeout_policy"].update(policy_version="a3-t15cp2-policy/1")),
    ("module_missing", lambda p: p.pop("timeout_policy")),
    ("legacy_identity", lambda p: p.update(schema="a3-t15cp2-sampling/2", plan_version=2)),
])
def test_PB_plan_validation_refuses_any_policy_module_pin_difference(tmp_path, case, fn):
    root, _ = toy(tmp_path, items=items(), completion=False)
    p = Path(root).parent / "plan.json"
    plan = json.loads(p.read_text(encoding="utf-8"))
    assert "timeout_policy" in plan, "the toy plan pins the policy module (policy/2 plan identity)"
    fn(plan)
    p.write_text(json.dumps(plan), encoding="utf-8")
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"sampling plan"):
        run(root, tmp_path, _test_exec_factory=factory(calls=calls))
    assert calls == [] and not (tmp_path / "work" / "s1_x__a").exists(), case


def test_PB_plan_validation_refuses_a_policy_module_only_drift(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    write_stage(tmp_path, root, "B", timeout_policy_sha256=DRIFT)
    _drift(monkeypatch)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"sampling plan.*timeout policy module"):
        run(root, tmp_path, _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_PB_the_stage_A_gate_refuses_a_policy_module_only_drift(tmp_path, monkeypatch):
    """Stage A re-issued over the drifted module (so the GO's own module hash matches): only the plan pin sees it.
    r12 fix R1: on the /2 chain - the stage A gate of retain-policy-halt (its preview and the write)."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    rp = tmp_path / "work" / "s1_x__0c" / "policy_halt_retention.json"
    rp.unlink()                                              # the one stage A write is pending again
    write_stage(tmp_path, root, "A", timeout_policy_sha256=DRIFT)
    _drift(monkeypatch)
    kw = prefix_kw(tmp_path)
    for fn in ("preview_policy_halt_retention", "retain_policy_halt"):
        with pytest.raises(_refusal(), match=r"stage A.*pin"):
            _fn(fn)(tmp_path / "work", TRIAL, go_ref=GO, _test_coord_root=coord(tmp_path),
                    _test_policy_halts=kw["_test_policy_halts"], _test_adoption=kw["_test_adoption"])
    assert not rp.exists()


def test_PB_the_stage_B_gate_refuses_a_policy_module_only_drift(tmp_path, monkeypatch):
    """The drift starts after plan validation; stage A and B were re-issued over it: only the plan pin sees it."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    write_stage(tmp_path, root, "A", timeout_policy_sha256=DRIFT)
    write_stage(tmp_path, root, "B", timeout_policy_sha256=DRIFT)
    real = _drv()._check_stage

    def late(*a, **k):
        _drift(monkeypatch)
        return real(*a, **k)
    monkeypatch.setattr(_drv(), "_check_stage", late)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B.*pin"):
        run(root, tmp_path, _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_PB_admission_refuses_a_policy_module_only_drift(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)

    def on_call(kind, job):
        if job == IDS[5]:
            _drift(monkeypatch)
    rep = run(root, tmp_path, _test_exec_factory=_with_hook(tfactory([IDS[5]]), on_call))
    a = adj(tmp_path, "000")
    assert a["result"] == "refused" and not a["checks"]["A6"]["ok"], a["checks"]
    assert "timeout policy module" in a["checks"]["A6"]["why"], a["checks"]["A6"]
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists()
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists() and rep["stop"]["kind"] == "timeout"


@pytest.mark.parametrize("lineage", ["bridge_and_waiver", "policy2_chain"])
def test_PB_predecessor_chain_acceptance_refuses_a_policy_module_only_drift(tmp_path, monkeypatch, lineage):
    """The drift starts after both GO gates passed: only the pin check of the progression boundary sees it."""
    if lineage == "bridge_and_waiver":                   # r12 fix R1: the adopted G1 prefix on the /2 chain
        root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
        cfg, kw = "s1_x/a", {}
    else:
        root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
        run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
        _acceptance(tmp_path, "s1_x/a", "accepted_censored")
        assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None, "the chain passes"
        import shutil
        shutil.rmtree(tmp_path / "work" / "s1_x__b")
        cfg, kw = "s1_x/b", {}
    real = _drv()._check_order

    def late(*a, **k):
        _drift(monkeypatch)
        return real(*a, **k)
    monkeypatch.setattr(_drv(), "_check_order", late)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"pin"):
        run(root, tmp_path, cfg, _test_exec_factory=factory(calls=calls), **kw)
    assert calls == []


# --- review R3 / ruling c33b0e84/R1: stage records bind roots, scope, identities; write-once; wired in the driver
def test_R3_create_go_stage_is_write_once_and_validation_never_rewrites(tmp_path):
    # r12 fix R1 (/2 chain): stage A was created when the prefix was adopted (it binds the retention), so the
    # creation of stage A is exercised in the bare toy (write-once), then on the /2 chain the creation of stage B
    bare = tmp_path / "bare"
    bare.mkdir()
    broot, _ = toy(bare, items=items(), completion=False, g2=False)
    ba = _fn("create_go_stage")(coord(bare), stage_rec(bare, broot, "A"))
    before_ba = Path(ba).read_bytes()
    with pytest.raises(_refusal(), match=r"exists"):
        _fn("create_go_stage")(coord(bare), stage_rec(bare, broot, "A", reviewer_decision_ref="another"))
    assert Path(ba).read_bytes() == before_ba, "creation refuses an existing destination"
    root, _ = toy(tmp_path, items=items(), completion=False)
    pa = coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_A.json"
    before_a = Path(pa).read_bytes()
    with pytest.raises(_refusal(), match=r"exists"):
        _fn("create_go_stage")(coord(tmp_path), stage_rec(tmp_path, root, "A", reviewer_decision_ref="another"))
    assert Path(pa).read_bytes() == before_a, "creation refuses an existing destination"
    pb = _fn("create_go_stage")(coord(tmp_path), stage_rec(tmp_path, root, "B"))
    with pytest.raises(_refusal(), match=r"exists"):
        _fn("create_go_stage")(coord(tmp_path), stage_rec(tmp_path, root, "B", reviewer_decision_ref="another"))
    before_b, m = Path(pb).read_bytes(), (Path(pa).stat().st_mtime_ns, Path(pb).stat().st_mtime_ns)
    rep = run(root, tmp_path, _test_exec_factory=factory())
    assert rep["stop"] is None and rep["go_stage"]["sha256"] == sha(pb) and rep["go_stage"]["stage_a_sha256"] == sha(pa)
    assert (Path(pa).read_bytes(), Path(pb).read_bytes()) == (before_a, before_b)
    assert (Path(pa).stat().st_mtime_ns, Path(pb).stat().st_mtime_ns) == m, "validation re-reads, never rewrites"


@pytest.mark.parametrize("over", [{"schema": "x"}, {"stage": "C"}, {"go_ref": "../escape"}, {"go_ref": None}])
def test_R3_create_go_stage_refuses_a_record_that_is_not_a_stage_record(tmp_path, over):
    root, _ = toy(tmp_path, items=items(), completion=False, g2=False)     # r12 fix R1: an empty coord root
    with pytest.raises(_refusal()):
        _fn("create_go_stage")(coord(tmp_path), dict(stage_rec(tmp_path, root, "A"), **over))
    assert not list((coord(tmp_path)).rglob("stage_*.json"))


def test_R3_stage_B_refuses_another_stage_A_record_through_the_driver(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    write_stage(tmp_path, root, "B")                                     # binds the stage A it found
    write_stage(tmp_path, root, "A", reviewer_decision_ref="another decision")   # another valid A, same go_ref
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B.*stage A"):
        run(root, tmp_path, _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_R3_stage_B_refuses_an_invalid_stage_A_record_even_when_its_hash_is_bound(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    write_stage(tmp_path, root, "A", bounds={"sampled_jobs": 24, "completions": 0})
    write_stage(tmp_path, root, "B")                                     # binds THOSE bytes
    with pytest.raises(cr_coord.CoordError, match=r"stage B.*stage A"):
        run(root, tmp_path, _test_exec_factory=factory())


@pytest.mark.parametrize("root_key", ["work_root", "src_root", "coord_root"])
def test_R3_stage_B_refuses_mismatched_roots_even_with_matching_code(tmp_path, root_key):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rec = stage_rec(tmp_path, root, "B")
    write_stage(tmp_path, root, "B", roots=dict(rec["roots"], **{root_key: str(tmp_path / "elsewhere")}))
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_R3_stage_B_refuses_a_config_outside_its_allowlist(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    write_stage(tmp_path, root, "B", configs=["s1_x/b"])
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory(calls=calls))
    assert calls == []


@pytest.mark.parametrize("over", [{"bounds": {"sampled_jobs": 1, "completions": 0}},
                                  {"configs": {"retain-policy-halt": []}},
                                  {"configs": {"retain-policy-halt": [TRIAL, "s1_x/a"]}},
                                  {"inventory_sha256": {}}, {"source_manifest_sha256": "0" * 64}])
def test_R3_stage_A_refuses_any_write_outside_its_named_scope(tmp_path, monkeypatch, over):
    """r12 fix R1: on the /2 chain - the stage A scope is the one named write (retain-policy-halt of the trial)."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    rp = tmp_path / "work" / "s1_x__0c" / "policy_halt_retention.json"
    rp.unlink()                                              # the one stage A write is pending again
    write_stage(tmp_path, root, "A", **over)
    kw = prefix_kw(tmp_path)
    for fn in ("preview_policy_halt_retention", "retain_policy_halt"):
        with pytest.raises(_refusal(), match=r"stage A"):
            _fn(fn)(tmp_path / "work", TRIAL, go_ref=GO, _test_coord_root=coord(tmp_path),
                    _test_policy_halts=kw["_test_policy_halts"], _test_adoption=kw["_test_adoption"])
    assert not rp.exists()


@pytest.mark.parametrize("which", ["bridge_sha256", "waiver_sha256"])
def test_R3_stage_B_binds_the_bridge_and_waiver_bytes(tmp_path, monkeypatch, which):
    # r12 fix R1: on the /2 chain - the adopted G1 bridge / waiver bytes
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    cid = LEG if which == "bridge_sha256" else HALT
    write_stage(tmp_path, root, "B", **{which: {cid: "0" * 64}})
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/a", _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_R3_the_session_validates_stage_A_and_stage_B_through_the_module(tmp_path, monkeypatch):
    """r12 fix R1: on the /2 chain the module predicate is tp.go_stage2_problems; the session gate runs twice (at
    the gate and again before admission), each time validating stage A then stage B."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    seen = []
    real = _tp().go_stage2_problems
    monkeypatch.setattr(_tp(), "go_stage2_problems", lambda rec, **k: seen.append(k["stage"]) or real(rec, **k))
    monkeypatch.setattr(_tp(), "go_stage_problems", lambda *a, **k: seen.append("v1") or [])
    assert run(root, tmp_path, _test_exec_factory=factory())["stop"] is None
    assert seen == ["A", "B", "A", "B"], seen


# --- ruling c33b0e84/R3: the read-only continuation time check (645 + 405 = 1050 s) and its durable refusal
@pytest.mark.parametrize("left,continues", [(1049.999, False), (1050.0, True), (1050.001, True)])
def test_TR3_the_continuation_time_check_boundaries(tmp_path, left, continues):
    root, _ = toy(tmp_path, items=items(), completion=False)
    assert _fn("continuation_reserve_s")() == 1050.0
    t = [0.0]

    def on_call(kind, job):
        if job == IDS[5]:
            t[0] = 10800 - left
    rep = run(root, tmp_path, clock=lambda: t[0], _test_exec_factory=_with_hook(tfactory([IDS[5]]), on_call))
    s = sroot(tmp_path)
    if continues:
        assert rep["stop"] is None and (tmp_path / "work/s1_x__a/batch_001.json").exists(), rep["stop"]
        return
    disk = read(tmp_path / "work/s1_x__a/report_session-000.json")
    assert disk["stop"]["kind"] == "fence" and "session_budget" in disk["stop"]["detail"], "durable refusal"
    assert not (s / "adjudication").exists() and not (s / "batch_000_resolution.json").exists()
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists()
    st = read(s / "batch_000_state.json")
    assert st["labels"][IDS[5]] == "timeout" and st["stop_reason"] == f"timeout: {IDS[5]}", "the raw timeout is kept"
    assert disk["screening"]["state_sha256"] == sha(s / "batch_000_state.json"), "state bytes preserved"
    led = _fn("ledger_from_disk")(tmp_path / "work", exclude=None)
    # r12 fix R1 (/2 chain): the adopted G1 waiver of the prefix counts its one event too (as s1_locks does)
    assert led["uncertain"] is None and led["events"] == prefix_events(tmp_path) + [
        ["s1_x/a", "000", IDS[5], att(IDS[5])]], "the keyed raw unadjudicated timeout counts once"


def _rem(sroot_, clock):
    try:
        return _fn("_remaining")(sroot_, clock)
    except Exception as exc:                       # noqa: BLE001 - RED is an assertion, never an exception
        return f"raised {type(exc).__name__}"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True, "100", None])
def test_TR3_an_invalid_clock_gives_no_remaining_time(tmp_path, value):
    (tmp_path / "session.json").write_text(json.dumps({"started": 0.0}), encoding="utf-8")
    assert _rem(tmp_path, lambda: value) is None, value


def test_TR3_a_reversed_or_unreadable_session_clock_gives_no_remaining_time(tmp_path):
    p = tmp_path / "session.json"
    assert _rem(tmp_path, lambda: 0.0) is None, "no session.json"
    for started in ("x", True, None, [1]):
        p.write_text(json.dumps({"started": started}), encoding="utf-8")
        assert _rem(tmp_path, lambda: 5.0) is None, started
    p.write_text(json.dumps({"started": 100.0}), encoding="utf-8")
    assert _rem(tmp_path, lambda: 50.0) is None, "a reversed clock"

    def boom():
        raise OSError("clock")
    assert _rem(tmp_path, boom) is None
    assert _rem(tmp_path, lambda: 100.0 + 9750.0) == 1050.0


def test_TR3_a_crash_before_the_refusal_is_published_halts_the_next_config(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    t = [0.0]

    def on_call(kind, job):
        if job == IDS[5]:
            t[0] = 10800 - 1000.0
    real = _drv()._finish

    def no_report(rep, croot, sroot_, t0):
        raise OSError("synthetic crash before the refusal report")
    monkeypatch.setattr(_drv(), "_finish", no_report)
    with pytest.raises(OSError):
        run(root, tmp_path, "s1_x/a", clock=lambda: t[0], _test_exec_factory=_with_hook(tfactory([IDS[5]]), on_call))
    monkeypatch.setattr(_drv(), "_finish", real)
    assert not (tmp_path / "work/s1_x__a/report_session-000.json").exists()
    _acceptance_dir = coord(tmp_path) / "s1_t15c_policy2_acceptance" / GO
    # r12 fix R1 (/2 chain): it holds only the adopted prefix's acceptances, none of s1_x/a
    assert sorted(q.name for q in _acceptance_dir.iterdir()) == [f"{c.replace('/', '__')}.json" for c in PREFIX_CFGS]
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


# --- ruling c33b0e84/R4.1, connected: a REAL diagnosis pair admits an import-invalid item, then a timeout follows
def _ii_toy(tmp_path):
    from test_cr_calibrate_p2 import GENUINE, GENUINE_ITEM, RUNTIME_TAIL, genuine_items
    hx = {f"j{i:02d}": f"{i:02d}" + "e" * 30 for i in range(24)}
    its = genuine_items(special={"j05": dict(GENUINE_ITEM)})
    for it in its:
        it["job_id"] = hx[it["job_id"]]
    root, _ = toy(tmp_path, items=its, module_src=GENUINE + RUNTIME_TAIL, completion=False)
    return root, hx["j05"], hx["j10"]


def _ii_factory(ii, to, calls, on_timeout=None):
    from test_cr_calibrate_p2 import cr_factory
    base = cr_factory({ii: {}}, calls)

    def make(cfg):
        inner = base(cfg)

        def seam(item, copy_root, job_dir):
            if item["job_id"] == to:
                calls.append(("screen", to))
                if on_timeout:
                    on_timeout(Path(job_dir).parent / ii)
                return write_timeout_records(Path(job_dir), to)
            return inner(item, copy_root, job_dir)
        seam.synthetic = True
        return seam
    return make


@pytest.mark.parametrize("tamper", [None, "control_bytes", "disposition_removed", "policy_result_reason"])
def test_R4_1_connected_an_earlier_import_invalid_item_must_verify_end_to_end(tmp_path, tamper):
    from test_cr_calibrate_p2 import runner_spy
    root, ii, to = _ii_toy(tmp_path)

    def on_timeout(jd):
        if tamper == "control_bytes":
            p = jd / "dg" / "control.json"
            p.write_bytes(p.read_bytes() + b" ")
        elif tamper == "disposition_removed":
            (jd / "dg" / "disposition.json").unlink()
        elif tamper == "policy_result_reason":
            p = jd / "policy_result.json"
            rec = json.loads(p.read_text(encoding="utf-8"))
            rec["reason"] = "label:error/error:collection"
            p.unlink()
            p.write_text(json.dumps(rec), encoding="utf-8")
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=_ii_factory(ii, to, calls, on_timeout),
              _test_diag_runner=runner_spy([]))
    st = read(sroot(tmp_path) / "batch_000_state.json")
    assert st["results"][ii]["driver_disposition"] == "import-invalid-candidate" and ii in st["done"]
    a = adj(tmp_path, "000")
    if tamper is None:
        assert a["result"] == "admitted", a["checks"]
        assert rep["stop"] is None and (tmp_path / "work/s1_x__a/batch_001.json").exists(), rep["stop"]
        return
    assert a["result"] == "refused" and not a["checks"]["A1"]["ok"], (tamper, a["checks"])
    assert "import-invalid" in a["checks"]["A1"]["why"], a["checks"]["A1"]
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists() and rep["stop"]["kind"] == "timeout"


def test_R3_stage_B_refuses_a_session_of_a_bridged_or_waived_config(tmp_path, monkeypatch):
    """The allowlist itself is the plan's (configs after the bridged / waived prefix), so only the per-session
    config check sees a stage B session of config 1 or 2 (here s1_x/a, s1_x/b) - refused before any work."""
    # r12 fix R1: on the /2 chain - the adopted G1 bridged / waived configs (s1_x/0a, s1_x/0b)
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a",))
    for cfg in (LEG, HALT):
        calls = []
        with pytest.raises(cr_coord.CoordError, match=r"stage B.*session of"):
            run(root, tmp_path, cfg, _test_exec_factory=factory(calls=calls))
        assert calls == []


# ---- fix round 3, coordinator addition: the P2 admission fence's clock (same weakness as _remaining) --------------
def _diagnoser(tmp_path, started, now):
    (tmp_path / "session.json").write_text(json.dumps({"started": started}), encoding="utf-8")
    return _fn("Diagnoser")(eligible=[], clock=lambda: now, session_root=tmp_path, src_root=tmp_path, copy_paths=[],
                            cfg=None, pin={}, plan_summary={}, probe_sha="", runner=lambda *a, **k: None,
                            protected=[])


@pytest.mark.parametrize("started,now", [
    (float("nan"), 100.0), (0.0, float("nan")), (float("-inf"), 100.0), (0.0, float("inf")),
    ("0", 100.0), (True, 100.0), (0.0, "100"), (None, 100.0), (100.0, 50.0)])
def test_FR3_diagnoser_fence_refuses_an_invalid_or_reversed_clock(tmp_path, started, now):
    """A non-finite, bool, string, null or reversed parent clock must never read as 'enough time' (NaN < need is
    False): the P2 fence halts with budget, before any diagnosis child starts."""
    d = _diagnoser(tmp_path, started, now)
    with pytest.raises(_fn("DiagnosisHalt")) as e:
        d._need("control", 1.0)
    assert str(e.value).startswith("budget:")


def test_FR3_diagnoser_fence_still_admits_a_valid_clock(tmp_path):
    d = _diagnoser(tmp_path, 0.0, 100.0)
    assert d._need("control", 1.0) == float(_fn("SESSION_LENGTH_S")) - 100.0


# ===================================================================================== fix round 4 (Codex 75542098)
# --- review R4 at the driver: progression past config a needs exact sampled-work coverage, not names and hashes
FOREIGN = "ff" * 16


def _rewrite(p, obj):
    Path(p).write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")


def _forge_000(tmp_path, fn):
    """Rewrite config a's batch 000 state with ``fn`` and re-derive EVERY bound view consistently - the batch 000
    manifest's items, the report's state hashes, its accounting / labels (recomputed by the module's own accounting
    over the forged states) - then re-accept the new report bytes. Only a coverage / partition check can refuse."""
    s, croot = sroot(tmp_path), tmp_path / "work" / "s1_x__a"
    p = s / "batch_000_state.json"
    st = read(p)
    fn(st)
    _rewrite(p, st)
    spec = read(croot / "batch_000.json")
    spec["items"] = list(st["batch"])
    _rewrite(croot / "batch_000.json", spec)
    rp = croot / "report_session-000.json"
    rep = read(rp)
    rep["screening_batches"]["000"]["state_sha256"] = sha(p)
    rep["screening"]["state_sha256"] = sha(p)
    invalid = [j for j in st["batch"] if isinstance(st["results"].get(j), dict)
               and st["results"][j].get("driver_disposition") == "import-invalid-candidate"]
    acc = _tp().accounting(rep["calibration_batch"], st["labels"], {}, quarantined=st["quarantined"],
                           import_invalid=invalid, shards=False)
    rep["accounting_v2"] = json.loads(json.dumps(acc))
    rep["screening_label"], rep["final_label"] = acc["screening_label"], acc["final_label"]
    _rewrite(rp, rep)
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")


def _empty(st):
    st.update(batch=[], done=[], pending=[], labels={}, results={}, quarantined=[], stopped=False, stop_reason=None)


def _omit(st):
    j = st["batch"][0]
    st["batch"].remove(j)
    st["done"].remove(j)
    st["labels"].pop(j)
    st["results"].pop(j)


def _reorder(st):
    st["batch"].reverse()
    st["done"].reverse()


def _foreign(st):
    j = st["batch"][0]
    st["batch"][0] = st["done"][0] = FOREIGN
    st["labels"][FOREIGN] = st["labels"].pop(j)
    st["results"][FOREIGN] = st["results"].pop(j)


def _duplicate(st):
    st["batch"].append(st["batch"][0])
    st["done"].append(st["done"][0])


def _unattempted_complete(st):
    st.update(done=[], pending=[], labels={}, results={})


DRIVER_COVERAGE = [("codex_empty_complete_000", _empty, r"batch 000.*sample"),
                   ("omitted", _omit, r"batch 000.*sample"),
                   ("reordered", _reorder, r"batch 000.*sample"),
                   ("foreign", _foreign, r"batch 000.*sample"),
                   ("duplicate", _duplicate, r"batch 000"),
                   ("unattempted_complete", _unattempted_complete, r"batch 000")]


@pytest.mark.parametrize("case,fn,why", DRIVER_COVERAGE, ids=[c[0] for c in DRIVER_COVERAGE])
def test_R4_driver_refuses_progression_past_a_chain_without_exact_sample_coverage(tmp_path, case, fn, why):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    assert run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())["stop"] is None
    _forge_000(tmp_path, fn)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*lineage refused.*" + why):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory(calls=calls))
    assert calls == [], "nothing of config b ran"


def test_R4_driver_passes_the_genuine_chain_the_forgeries_start_from(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    _forge_000(tmp_path, lambda st: None)                  # the same rewrite path, no change of content
    assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None


def test_R4_driver_refuses_a_continuation_spec_whose_items_are_not_its_batch(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    p = tmp_path / "work/s1_x__a/batch_001.json"
    spec = read(p)
    spec["items"] = spec["items"][1:]
    _rewrite(p, spec)
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*spec"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def _comp_setup(short_tmp):
    root, _ = toy(short_tmp, items=items(), completion=True, screens=("a", "b"))
    rep = run(root, short_tmp, "s1_x/a", _test_exec_factory=factory(screen={IDS[3]: CLEAN_SURV}))
    assert rep["stop"] is None and rep["final_label"][IDS[3]] == "survived", rep["stop"]
    return root


def _forge_completion(short_tmp, fn_rec=None, fn_view=None):
    """Rewrite survivor IDS[3]'s completion record and / or the report's completion view, re-bind the record's
    sha256 in the report and re-accept the new report bytes."""
    croot = short_tmp / "work" / "s1_x__a"
    rp = croot / "report_session-000.json"
    rep = read(rp)
    cp = Path(rep["completions"][IDS[3]]["record"])
    if fn_rec is not None:
        rec = read(cp)
        fn_rec(rec)
        _rewrite(cp, rec)
    rep["completions"][IDS[3]]["record_sha256"] = sha(cp)
    if fn_view is not None:
        fn_view(rep)
    _rewrite(rp, rep)
    _acceptance(short_tmp, "s1_x/a", "accepted_clean")


def test_R4_driver_passes_a_genuine_chain_with_a_completed_survivor(short_tmp):
    root = _comp_setup(short_tmp)
    _forge_completion(short_tmp)                           # same bytes, re-accepted
    assert run(root, short_tmp, "s1_x/b", _test_exec_factory=factory())["stop"] is None


DRIVER_COMPLETION = [
    ("incomplete_record", lambda r: r["attempts"].pop(), None),
    ("deferred_record", lambda r: r.update(label="deferred", resolution="pending"), None),
    ("subset_of_the_pool", lambda r: r.update(required=r["required"][:1]), None),
    ("record_names_another_job", lambda r: r.update(job_id=IDS[4]), None),
    ("record_over_another_pool", lambda r: r.update(pool_sha256="0" * 64), None),
    ("report_label_mismatch", None, lambda rep: rep["completions"][IDS[3]].update(label="killed")),
]


@pytest.mark.parametrize("case,fn_rec,fn_view", DRIVER_COMPLETION, ids=[c[0] for c in DRIVER_COMPLETION])
def test_R4_driver_refuses_an_incomplete_or_mismatched_completion_record(short_tmp, case, fn_rec, fn_view):
    root = _comp_setup(short_tmp)
    _forge_completion(short_tmp, fn_rec, fn_view)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*completion"):
        run(root, short_tmp, "s1_x/b", _test_exec_factory=factory())


def test_R4_driver_refuses_a_second_completion_record_for_a_survivor(short_tmp):
    root = _comp_setup(short_tmp)
    d = short_tmp / "work/s1_x__a/session-000/completion" / IDS[3]
    (d / "completion_record_1.json").write_bytes((d / "completion_record.json").read_bytes())
    _acceptance(short_tmp, "s1_x/a", "accepted_clean")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*completion"):
        run(root, short_tmp, "s1_x/b", _test_exec_factory=factory())


# --- review R5: one byte capture per snapshot
def test_R5_evidence_mutated_between_parse_and_the_old_final_hash_pass_halts(tmp_path, monkeypatch):
    """The isolating toy: the state and policy_result.json change AFTER the snapshot parsed them but BEFORE the
    old final-hash pass (inside the binding recomputation). No resolution, no next batch, the original evidence
    hashes kept in the adjudication, the refusal in the report."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    s = sroot(tmp_path)
    st_p, pr_p = s / "batch_000_state.json", s / "jobs" / IDS[5] / "policy_result.json"
    seen = {}
    real = cr_coord._binding_drift

    def drift_then_mutate(*a, **k):
        if not seen and pr_p.is_file():
            seen["state"], seen["policy_result"] = sha(st_p), sha(pr_p)
            st = read(st_p)
            st["labels"][IDS[0]] = st["results"][IDS[0]]["label"] = "survived"
            _rewrite(st_p, st)
            pr = read(pr_p)
            pr["reason"] = "edited after the snapshot parse"
            _rewrite(pr_p, pr)
            seen["state_after"], seen["policy_result_after"] = sha(st_p), sha(pr_p)
        return real(*a, **k)
    monkeypatch.setattr(cr_coord, "_binding_drift", drift_then_mutate)
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], calls=calls))
    assert seen, "the mutation ran inside the snapshot"
    assert not (s / "batch_000_resolution.json").exists(), "no resolution"
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists() and screen_calls(calls) == IDS[:6], "no batch"
    assert rep["stop"]["kind"] == "timeout" and "changed after" in rep["stop"]["detail"], rep["stop"]
    on_disk = read(tmp_path / "work/s1_x__a/report_session-000.json")
    assert on_disk["stop"] == rep["stop"], "the refusal is in the report"
    a = adj(tmp_path, "000")
    assert a["snapshot"]["state"]["sha256"] == seen["state"], "the ORIGINAL captured bytes are what is recorded"
    assert a["snapshot"]["policy_result.json"]["sha256"] == seen["policy_result"]
    assert sha(st_p) == seen["state_after"] and sha(pr_p) == seen["policy_result_after"], "evidence not rewritten"


def test_R5_the_snapshot_reads_each_evidence_file_once(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False)
    s = sroot(tmp_path)
    watched = {s / "batch_000_state.json": 0, s / "jobs" / IDS[5] / "policy_result.json": 0,
               s / "jobs" / IDS[5] / "guard.json": 0}
    real_rb = Path.read_bytes
    real_snap = _drv()._snapshot
    inside = []

    def read_bytes(self):
        if inside and Path(self) in watched:
            watched[Path(self)] += 1
        return real_rb(self)

    def snap(*a, **k):
        inside.append(1)
        try:
            return real_snap(*a, **k)
        finally:
            inside.clear()
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(_drv(), "_snapshot", snap)
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"] is None, rep["stop"]
    assert all(n == 1 for n in watched.values()), {p.name: n for p, n in watched.items()}


def test_R5_the_adjudication_names_exactly_the_captured_evidence(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]]))
    s = sroot(tmp_path)
    a = adj(tmp_path, "000")
    cap = {Path(e["path"]).resolve(): e["sha256"] for e in _need(a, "captured")["captured"]}
    jd = s / "jobs" / IDS[5]
    # fix round 5 (R6): the session clock record session.json is captured evidence too
    want = {s / "batch_000_state.json", root / "research/s1/s1_evidence/a3/t15c_prep_hashes.txt",
            tmp_path / "plan.json", s / "session.json"} | {jd / n for n in ("guard.json", "classification.json", "policy_result.json",
                                                         "cr_exec_run.json", "session.sqlite")}
    # r12 fix R1 (/2 chain): the ledger also reads the adopted prefix's persisted sources (G1's batch states and the
    # waiver), each captured once
    want |= {tmp_path / "work" / r for r in ("s1_x__0a/session-000/batch_000_state.json", "s1_x__0b/halt_waiver.json",
                                              "s1_x__0b/session-000/batch_000_state.json",
                                              "s1_x__0c/session-000/batch_000_state.json")}
    assert {p.resolve() for p in want} == set(cap), sorted(str(p) for p in cap)
    for p, h in cap.items():
        assert sha(p) == h, p


def test_R5_chain_facts_hash_and_parse_the_same_bytes(tmp_path, monkeypatch):
    """The same defect class in the lineage facts: a state parsed from one read and hashed from another. Here the
    FIRST read of config a's batch 001 state returns forged bytes (an extra field) and later reads the genuine ones."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=tfactory([IDS[5]]))
    _acceptance(tmp_path, "s1_x/a", "accepted_censored")
    p = (sroot(tmp_path) / "batch_001_state.json").resolve()
    good = p.read_bytes()
    st = json.loads(good)
    st["forged_after_acceptance"] = True                   # no accounting / partition effect: only the bytes differ
    forged = json.dumps(st).encode("utf-8")
    real = Path.read_bytes
    n = []

    def read_bytes(self):
        if Path(self).resolve() == p:
            n.append(1)
            return forged if len(n) == 1 else good
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*(state|batch 001)"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_R4_driver_refuses_a_completion_record_whose_bytes_the_report_does_not_bind(short_tmp):
    root = _comp_setup(short_tmp)
    rep = read(short_tmp / "work/s1_x__a/report_session-000.json")
    cp = Path(rep["completions"][IDS[3]]["record"])
    cp.write_bytes(cp.read_bytes() + b"\n")                  # same content, other bytes; the report is not re-bound
    _acceptance(short_tmp, "s1_x/a", "accepted_clean")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*completion"):
        run(root, short_tmp, "s1_x/b", _test_exec_factory=factory())


def test_R5_the_capture_halts_on_any_change_after_capture(tmp_path):
    cap = _fn("_Capture")()
    a, b, gone, later = (tmp_path / n for n in ("a.json", "b.json", "gone.json", "later.json"))
    a.write_text('{"x": 1}', encoding="utf-8")
    b.write_text('{"y": 2}', encoding="utf-8")
    gone.write_text("{}", encoding="utf-8")
    assert cap.parse(a) == {"x": 1} and cap.sha(a) == sha(a) and cap.parse(b) == {"y": 2} and cap.read(gone)
    assert cap.is_file(later) is False
    assert cap.changed() == [], "nothing moved"
    a.write_text('{"x": 2}', encoding="utf-8")
    assert cap.parse(a) == {"x": 1}, "the capture keeps the first bytes (one read per file)"
    gone.unlink()
    later.write_text("{}", encoding="utf-8")
    moved = cap.changed()
    assert str(a) in moved and str(gone) in moved and any(str(later) in m for m in moved) and str(b) not in moved
    assert {e["path"] for e in cap.entries()} == {str(a), str(b), str(gone)}, "only what was read is captured"


# --- round 4b (coordinator, ruling c33b0e84/R4.1 at predecessor-chain acceptance), through the driver
def _ii_chain_setup(tmp_path):
    """Config a (screens a, b) runs clean with REAL contained diagnosis children: its eligible item ii is a verified
    import-invalid done item; the report is accepted (T == 0)."""
    from test_cr_calibrate_p2 import GENUINE, GENUINE_ITEM, RUNTIME_TAIL, cr_factory, genuine_items, runner_spy
    hx = {f"j{i:02d}": f"{i:02d}" + "e" * 30 for i in range(24)}
    its = genuine_items(special={"j05": dict(GENUINE_ITEM)})
    for it in its:
        it["job_id"] = hx[it["job_id"]]
    root, _ = toy(tmp_path, items=its, module_src=GENUINE + RUNTIME_TAIL, completion=False, screens=("a", "b"))
    ii = hx["j05"]
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=cr_factory({ii: {}}, []), _test_diag_runner=runner_spy([]))
    st = read(sroot(tmp_path) / "batch_000_state.json")
    assert rep["stop"] is None and st["results"][ii]["driver_disposition"] == "import-invalid-candidate", rep["stop"]
    assert rep["accounting_v2"]["import_invalid"] == 1 and rep["final_label"][ii] is None
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")
    return root, ii


def _touch(p):
    p.write_bytes(p.read_bytes() + b" ")


def _raw_label(tmp_path, ii):
    def fn(st):
        st["results"][ii]["guard_status"] = "error:other"
    _forge_000(tmp_path, fn)


DRIVER_II_BAD = [
    ("control_removed", lambda t, ii: (sroot(t) / "jobs" / ii / "dg" / "control.json").unlink()),
    ("control_tampered", lambda t, ii: _touch(sroot(t) / "jobs" / ii / "dg" / "control.json")),
    ("mutated_tampered", lambda t, ii: _touch(sroot(t) / "jobs" / ii / "dg" / "mutated.json")),
    ("binding_hash", lambda t, ii: _touch(sroot(t) / "jobs" / ii / "dg" / "disposition.json")),
    ("disposition_removed", lambda t, ii: (sroot(t) / "jobs" / ii / "dg" / "disposition.json").unlink()),
    ("diagnosis_halt_present", lambda t, ii: (sroot(t) / "jobs" / ii / "dg" / "diagnosis_halt.json").write_text(
        "{}", encoding="utf-8")),
    ("raw_label", _raw_label),
]


def test_R4b_driver_passes_a_chain_with_a_verified_import_invalid_done_item(tmp_path):
    root, ii = _ii_chain_setup(tmp_path)
    assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None


@pytest.mark.parametrize("case,tamper", DRIVER_II_BAD, ids=[c[0] for c in DRIVER_II_BAD])
def test_R4b_driver_refuses_a_chain_whose_import_invalid_item_lineage_is_broken(tmp_path, case, tamper):
    root, ii = _ii_chain_setup(tmp_path)
    tamper(tmp_path, ii)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*import-invalid"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory(calls=calls))
    assert calls == [], "nothing of config b ran"


def test_R4b_driver_refuses_an_import_invalid_item_that_is_not_an_eligible_id_of_the_plan(tmp_path, monkeypatch):
    """Eligibility is the PLAN's (pinned, so it cannot be edited on disk without a pin refusal): here the driver's
    chain facts are handed a plan entry without ii's eligibility, and the chain must refuse."""
    root, ii = _ii_chain_setup(tmp_path)
    real = _drv()._chain_facts

    def facts(*a, **k):
        f = real(*a, **k)
        entry = next(e for e in json.loads((tmp_path / "plan.json").read_text(encoding="utf-8"))["configs"]
                     if e["config"] == "s1_x/a")
        assert f["current"].get("eligible") == entry["eligible"] and ii in entry["eligible"], \
            "the driver passes exactly the plan entry's eligible ids"
        f["current"]["eligible"] = [j for j in f["current"]["eligible"] if j != ii]
        return f
    monkeypatch.setattr(_drv(), "_chain_facts", facts)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*import-invalid"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


def test_R4b_the_chain_lineage_facts_come_from_the_same_single_capture(tmp_path, monkeypatch):
    """R5 discipline: the first read of ii's control record returns forged bytes, later reads the genuine ones; the
    chain must see the forged bytes' hash (one read), so it refuses."""
    root, ii = _ii_chain_setup(tmp_path)
    p = (sroot(tmp_path) / "jobs" / ii / "dg" / "control.json").resolve()
    good = p.read_bytes()
    real = Path.read_bytes
    n = []

    def read_bytes(self):
        if Path(self).resolve() == p:
            n.append(1)
            return good + b" " if len(n) == 1 else good
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*import-invalid"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())
    assert len(n) == 1, f"the control record was read {len(n)} times"


def test_R4b_the_chain_and_its_lineage_facts_share_one_capture(tmp_path, monkeypatch):
    """One capture for the chain AND the import-invalid lineage: inside _chain_facts the batch state (which both
    read) is read exactly once, and the positive chain still passes."""
    root, ii = _ii_chain_setup(tmp_path)
    p = (sroot(tmp_path) / "batch_000_state.json").resolve()
    real_rb, real_cf = Path.read_bytes, _drv()._chain_facts
    inside, n = [], []

    def read_bytes(self):
        if inside and Path(self).resolve() == p:
            n.append(1)
        return real_rb(self)

    def chain_facts(*a, **k):
        inside.append(1)
        try:
            return real_cf(*a, **k)
        finally:
            inside.clear()
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(_drv(), "_chain_facts", chain_facts)
    assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None
    assert len(n) == 1, f"batch_000_state.json was read {len(n)} times inside _chain_facts"


# ===================================================================================== fix round 5 (Codex c5b5ca7)
# --- review R6: the shared session clock's identity (session.json) is decision-critical evidence
def _ticking(start=1000.0, step=1.0):
    t = [start]

    def clock():
        t[0] += step
        return t[0]
    return clock


def _session_json(tmp_path, cfg="s1_x__a"):
    return sroot(tmp_path, cfg) / "session.json"


def _shift_start(tmp_path, delta):
    """Rewrite ONLY session.json: the same record with ``started`` moved by ``delta`` (finite, still before now)."""
    p = _session_json(tmp_path)
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["started"] = rec["started"] + delta
    p.write_text(json.dumps(rec), encoding="utf-8")
    return sha(p)


@pytest.mark.parametrize("delta", [3.0, -50.0], ids=["later_start_budget_reset", "earlier_start"])
@pytest.mark.parametrize("when", ["after_time_precheck", "during_adjudication", "before_continuation"])
def test_R6_session_json_changed_mid_session_halts_with_no_resolution_and_no_next_batch(tmp_path, monkeypatch,
                                                                                         when, delta):
    root, _ = toy(tmp_path, items=items(), completion=False)
    seen = {}
    drv = _drv()
    if when == "after_time_precheck":
        real = drv._remaining

        def hook(*a, **k):
            out = real(*a, **k)
            seen.setdefault("after", _shift_start(tmp_path, delta))
            return out
        monkeypatch.setattr(drv, "_remaining", hook)
    elif when == "during_adjudication":
        real = drv.tp.admit

        def hook(*a, **k):
            seen.setdefault("after", _shift_start(tmp_path, delta))
            return real(*a, **k)
        monkeypatch.setattr(drv.tp, "admit", hook)
    else:
        real = drv._continuation_manifest

        def hook(*a, **k):
            seen.setdefault("after", _shift_start(tmp_path, delta))
            return real(*a, **k)
        monkeypatch.setattr(drv, "_continuation_manifest", hook)
    calls = []
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]], calls=calls))
    assert seen, "the session clock record was changed"
    s = sroot(tmp_path)
    assert rep["stop"] is not None and "session" in rep["stop"]["detail"] and "clock" in rep["stop"]["detail"], \
        rep["stop"]
    assert not (s / "batch_001_state.json").exists() and screen_calls(calls) == IDS[:6], "no next batch ran"
    if when != "before_continuation":
        assert not (s / "batch_000_resolution.json").exists(), "no resolution"
        assert not (tmp_path / "work/s1_x__a/batch_001.json").exists()
    if when == "after_time_precheck":
        assert not (s / "adjudication" / "timeout_000.json").exists(), "a moved clock is not even adjudicated"
    assert sha(_session_json(tmp_path)) == seen["after"], "the clock record is never reset or rewritten"


def test_R6_a_later_start_record_present_before_capture_conflicts_with_batch_000s_original_start(tmp_path,
                                                                                                 monkeypatch):
    """session.json is replaced by a LATER (finite) start right after the harness first wrote it - before the
    driver ever observed it. Batch 000's state keeps the original session_started: the conflict halts, and no
    continuation can read the later start."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    real = cr_coord._session_start
    seen = []

    def start(work_root, clock):
        out = real(work_root, clock)
        if not seen and Path(work_root).name == "session-000":
            p = Path(work_root) / "session.json"
            rec = json.loads(p.read_text(encoding="utf-8"))
            rec["started"] = out + 2.0                        # later, still before now on the ticking clock
            p.write_text(json.dumps(rec), encoding="utf-8")
            seen.append(out)
        return out
    monkeypatch.setattr(cr_coord, "_session_start", start)
    calls = []
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]], calls=calls))
    assert seen
    s = sroot(tmp_path)
    assert read(s / "batch_000_state.json")["session_started"] == seen[0]
    assert rep["stop"] is not None, "a conflicting clock record halts"
    assert not (s / "batch_000_resolution.json").exists() and not (s / "batch_001_state.json").exists()
    assert screen_calls(calls) == [], "no eligible item starts on a clock record that conflicts with batch 000"


def test_R6_the_clock_guard_binds_schema_length_and_start_to_batch_000(tmp_path):
    g = _fn("_ClockGuard")(tmp_path)
    st0 = {"session_started": 1000.0}
    (tmp_path / "batch_000_state.json").write_text(json.dumps(st0), encoding="utf-8")
    good = {"schema": cr_coord.SCHEMA, "started": 1000.0, "session_length_s": 10800}
    p = tmp_path / "session.json"
    for bad in [None, b"{not json", {"schema": cr_coord.SCHEMA, "started": 1000.0},
                dict(good, schema="x"), dict(good, session_length_s=99999), dict(good, session_length_s=True),
                dict(good, started=1005.0), dict(good, started=None), dict(good, started="1000.0"),
                dict(good, extra=1)]:
        if bad is None:
            p.unlink(missing_ok=True)
        else:
            p.write_bytes(bad if isinstance(bad, bytes) else json.dumps(bad).encode("utf-8"))
        assert g.check(), bad
        assert g.origin is None, "a bad record is never adopted as the original"
    p.write_text(json.dumps(good), encoding="utf-8")
    raw = p.read_bytes()
    assert g.check() == [] and g.origin == raw and g.started == 1000.0
    p.write_text(json.dumps(good, indent=1), encoding="utf-8")              # same values, other bytes
    assert g.check(), "the identity is the original bytes, not just a valid-looking record"
    p.write_bytes(raw)
    assert g.check() == [] and g.check(run_started=[1000.0]) == [] and g.check(run_started=[999.0])
    p.write_text(json.dumps(dict(good, started=float("nan")), allow_nan=True), encoding="utf-8")
    assert g.check()


@pytest.mark.parametrize("when", ["during_last_screening_item", "after_screening_before_completion"])
def test_R6_a_changed_clock_before_completion_runs_no_completion(short_tmp, monkeypatch, when):
    root, _ = toy(short_tmp, items=items(), completion=True)
    calls = []

    def on_call(kind, job):
        if when == "during_last_screening_item" and kind == "screen" and job == IDS[23]:
            _shift_start(short_tmp, 1.0)
    if when == "after_screening_before_completion":          # after the post-batch check: only the pre-completion
        real = _drv()._merged                                 # check can see it

        def merged(*a, **k):
            _shift_start(short_tmp, 1.0)
            return real(*a, **k)
        monkeypatch.setattr(_drv(), "_merged", merged)
    rep = run(root, short_tmp, clock=_ticking(),
              _test_exec_factory=factory(screen={IDS[3]: CLEAN_SURV}, calls=calls, on_call=on_call))
    assert [c for c in calls if c[0] != "screen"] == [], "no completion attempt starts on a changed clock"
    assert rep["stop"] is not None and "clock" in rep["stop"]["detail"], rep["stop"]
    assert rep["final_label"][IDS[3]] is None


def test_R6_the_report_records_the_original_session_clock(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"] is None, rep["stop"]
    sc = _need(rep, "session_clock")["session_clock"]
    p = _session_json(tmp_path)
    assert sc["sha256"] == sha(p) and sc["started"] == read(p)["started"] == read(
        sroot(tmp_path) / "batch_001_state.json")["session_started"]
    a = adj(tmp_path, "000")
    assert str(p.resolve()) in {str(Path(e["path"]).resolve()) for e in a["captured"]}, "the clock is captured"


# --- ruling: a chain's diagnoses bind the CURRENT plan-pinned probe only when the report's probe is that probe
def test_R6r_an_earlier_report_claiming_another_probe_is_refused(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    rp = tmp_path / "work/s1_x__a/report_session-000.json"
    rep = read(rp)
    rep["probe_sha256"] = "0" * 64
    _rewrite(rp, rep)
    _acceptance(tmp_path, "s1_x/a", "accepted_clean")
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*probe"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


# --- review R7: an isolating driver regression for the eligible-source selection (DN3)
def _r7_setup(tmp_path, target):
    """Config a (screens a, b; 2 runtime-stratum items j22 / j23 - sampled, NOT eligible) runs with REAL contained
    diagnosis children: j05 ends as a verified import-invalid item. Its whole lineage is then TRANSPLANTED onto
    ``target`` (a sampled item that ran as a clean kill): disposition (job id, contained paths, recomputed sha),
    policy_result.json and the state result, with every hash and the report's views re-bound and re-accepted. The
    one thing that differs between an eligible and an ineligible ``target`` is the plan's eligibility."""
    import shutil
    from test_cr_calibrate_p2 import GENUINE, GENUINE_ITEM, RUNTIME_TAIL, cr_factory, genuine_items, runner_spy
    hx = {f"j{i:02d}": f"{i:02d}" + "e" * 30 for i in range(24)}
    its = genuine_items(special={"j05": dict(GENUINE_ITEM)}, runtime=2)
    for it in its:
        it["job_id"] = hx[it["job_id"]]
    root, _ = toy(tmp_path, items=its, module_src=GENUINE + RUNTIME_TAIL, completion=False, screens=("a", "b"))
    entry = next(e for e in read(tmp_path / "plan.json")["configs"] if e["config"] == "s1_x/a")
    src, dst = hx["j05"], hx[target]
    assert dst in entry["calibration_batch"] and src in entry["eligible"]
    assert set(entry["eligible"]) < set(entry["calibration_batch"]), "a proper eligible subset"
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=cr_factory({src: {}}, []),
              _test_diag_runner=runner_spy([]))
    assert rep["stop"] is None, rep["stop"]
    s = sroot(tmp_path)
    sd, dd = s / "jobs" / src, s / "jobs" / dst
    shutil.copytree(sd / "dg", dd / "dg")
    disp = read(dd / "dg" / "disposition.json")

    def moved(p):
        return str(dd / "dg" / Path(p).name)
    disp["job_id"] = dst
    disp["spec"]["path"] = moved(disp["spec"]["path"])
    for k in disp["records"]:
        disp["records"][k]["path"] = moved(disp["records"][k]["path"])
    (dd / "dg" / "disposition.json").unlink()
    _rewrite(dd / "dg" / "disposition.json", disp)
    dsha = sha(dd / "dg" / "disposition.json")
    pr = read(sd / "policy_result.json")
    pr["job_id"] = dst
    pr["diagnosis"] = dict(pr["diagnosis"], sha256=dsha,
                           **({"record": str(dd / "dg" / "disposition.json")} if "record" in pr["diagnosis"] else {}))
    (dd / "policy_result.json").unlink()
    _rewrite(dd / "policy_result.json", pr)

    def fn(st):
        res = json.loads(json.dumps(st["results"][src]))
        res["diagnosis"] = dict(res["diagnosis"], disposition=str(dd / "dg" / "disposition.json"),
                                disposition_sha256=dsha)
        st["results"][dst], st["labels"][dst] = res, "error"
    _forge_000(tmp_path, fn)
    assert read(tmp_path / "work/s1_x__a/report_session-000.json")["accounting_v2"]["import_invalid"] == 2
    return root, dst, entry


def test_R7_positive_control_the_transplanted_lineage_on_an_eligible_item_passes(tmp_path):
    root, dst, entry = _r7_setup(tmp_path, "j10")
    assert dst in entry["eligible"]
    assert run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())["stop"] is None


def test_R7_a_sampled_but_ineligible_import_invalid_item_is_refused_at_progression(tmp_path):
    root, dst, entry = _r7_setup(tmp_path, "j23")
    assert dst not in entry["eligible"]
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*import-invalid.*eligible"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory(calls=calls))
    assert calls == []


def _reread_window(monkeypatch, nth, delta):
    """Simulate a change in the window between the driver's pre-call check and the harness's own re-read: on the
    ``nth`` call of cr_coord._session_start the record is changed just before the harness reads it and restored
    right after, so the driver's next byte check sees the ORIGINAL bytes - only the start the run persisted differs."""
    real = cr_coord._session_start
    n, seen = [0], {}

    def start(work_root, clock):
        n[0] += 1
        p = Path(work_root) / "session.json"
        if n[0] != nth or not p.is_file():
            return real(work_root, clock)
        good = p.read_bytes()
        rec = json.loads(good)
        rec["started"] = rec["started"] + delta
        p.write_text(json.dumps(rec), encoding="utf-8")
        try:
            out = real(work_root, clock)
        finally:
            p.write_bytes(good)
        seen["used"] = out
        return out
    monkeypatch.setattr(cr_coord, "_session_start", start)
    return seen


UNCREDITED = "uncredited:session_clock"


def _acc(rep):
    a = rep["accounting_v2"]
    return a["K"], a["S"], a["T"], a["P"], a["N"]


def test_R6_a_continuation_that_read_another_start_is_caught_and_its_batch_is_uncredited(tmp_path, monkeypatch):
    """R6 + fix round 6 (Codex 9444a43 R8): the continuation batch 001 ran on another start (the transient re-read
    window). The stop is session_clock, nothing later starts, and batch 001's whole output is UNCREDITED: its raw
    labels are preserved (state on disk + the report's uncredited record), but none of them is a credited screening
    label, a final label, K / S or a clean timing measurement. Batch 000 (original clock) keeps its credit."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    seen = _reread_window(monkeypatch, 2, 3.0)               # call 2: the continuation batch 001
    calls = []
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]], calls=calls))
    s = sroot(tmp_path)
    st1 = read(s / "batch_001_state.json")
    assert seen and st1["session_started"] == seen["used"] != read(_session_json(tmp_path))["started"]
    assert rep["stop"] is not None and rep["stop"]["kind"] == "session_clock", rep["stop"]
    assert rep["screening_end"] is None, "a batch run on another start is never a complete screening"
    assert not (s / "batch_002_state.json").exists() and screen_calls(calls) == IDS, "no later work starts"
    assert st1["labels"] == {j: "killed" for j in IDS[6:]}, "the raw labels are preserved on disk"
    unc = _need(rep, "uncredited")["uncredited"]
    assert set(unc["screening"]) == {"001"} and unc["screening"]["001"]["raw_labels"] == st1["labels"]
    assert unc["screening"]["001"]["by"] == "session_clock" and unc["completions"] == {}
    for j in IDS[6:]:
        assert rep["screening_label"][j] == UNCREDITED and rep["final_label"][j] is None, j
        it = rep["accounting"]["items"][j]
        assert it["uncredited"] == "session_clock" and it["label"] is None and it["item_s"] is None, it
        assert it["raw_label"] == "killed" and it["raw_item_s"] is not None
    assert _acc(rep) == (5, 0, 1, 0, 24), "only batch 000's original-clock kills are credited; T keeps IDS[5]"
    assert rep["screening_label"][IDS[0]] == "killed" and rep["screening_label"][IDS[5]] == "timeout"
    assert rep["accounting"]["by_stratum"]["import"]["executed"] == 6, "uncredited timings are excluded"


def test_R8_positive_control_the_same_run_on_the_original_clock_keeps_its_credit(tmp_path):
    root, _ = toy(tmp_path, items=items(), completion=False)
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"] is None and _acc(rep) == (23, 0, 1, 0, 24), rep["stop"]
    assert _need(rep, "uncredited")["uncredited"] == {"screening": {}, "completions": {}}
    assert all(rep["screening_label"][j] == "killed" for j in IDS[6:])


def test_R6_a_completion_that_read_another_start_is_caught_and_its_completion_is_uncredited(short_tmp,
                                                                                            monkeypatch):
    """The first survivor's completion ran a shard on another start: stop session_clock with that job, the raw
    completion view and record preserved but marked uncredited, its final label null (uncompleted, not S), and the
    second survivor's completion never starts. The screening labels (original clock) keep their credit."""
    root, _ = toy(short_tmp, items=items(), completion=True)
    seen = _reread_window(monkeypatch, 2, 3.0)               # call 2: the first completion shard of IDS[3]
    calls = []
    rep = run(root, short_tmp, clock=_ticking(), _test_exec_factory=factory(
        screen={IDS[3]: CLEAN_SURV, IDS[9]: CLEAN_SURV}, calls=calls))
    assert seen, "the completion shard read the changed start"
    assert rep["stop"] is not None and rep["stop"]["kind"] == "session_clock", rep["stop"]
    assert rep["stop"].get("job") == IDS[3]
    assert [j for k, j in calls if k != "screen" and j == IDS[9]] == [], "no later completion starts"
    view = rep["completions"][IDS[3]]
    assert view["label"] == "survived" and view.get("credited") is False, "the raw outcome is kept, uncredited"
    assert Path(view["record"]).is_file() and sha(view["record"]) == view["record_sha256"]
    unc = _need(rep, "uncredited")["uncredited"]
    assert unc["screening"] == {} and unc["completions"][IDS[3]]["raw_label"] == "survived"
    assert rep["final_label"][IDS[3]] is None and IDS[3] in rep["accounting_v2"]["uncompleted"]
    assert _acc(rep)[:2] == (22, 0), "the uncredited completion is not S; the screening kills keep their credit"
    assert rep["screening_label"][IDS[3]] == "survived", "the screening survivor itself stays credited"


def test_R8_positive_control_completions_on_the_original_clock_keep_their_credit(short_tmp):
    root, _ = toy(short_tmp, items=items(), completion=True)
    rep = run(root, short_tmp, clock=_ticking(), _test_exec_factory=factory(
        screen={IDS[3]: CLEAN_SURV, IDS[9]: CLEAN_SURV}))
    assert rep["stop"] is None and _acc(rep)[:2] == (22, 2), rep["stop"]
    assert rep["final_label"][IDS[3]] == rep["final_label"][IDS[9]] == "survived"
    assert all(v.get("credited") is True for v in rep["completions"].values())


def test_R8_a_clock_change_during_batch_000_leaves_the_whole_batch_uncredited(short_tmp):
    """The post-batch check fails after batch 000 (the record changed during its last item): the WHOLE call's output
    is uncredited (its raw labels preserved), no completion starts, and nothing is K / S."""
    root, _ = toy(short_tmp, items=items(), completion=True)
    calls = []

    def on_call(kind, job):
        if kind == "screen" and job == IDS[23]:
            _shift_start(short_tmp, 1.0)
    rep = run(root, short_tmp, clock=_ticking(),
              _test_exec_factory=factory(screen={IDS[3]: CLEAN_SURV}, calls=calls, on_call=on_call))
    st0 = read(sroot(short_tmp) / "batch_000_state.json")
    assert rep["stop"]["kind"] == "session_clock" and [c for c in calls if c[0] != "screen"] == []
    unc = _need(rep, "uncredited")["uncredited"]["screening"]
    assert unc.get("000", {}).get("raw_labels") == st0["labels"] and st0["labels"][IDS[3]] == "survived"
    assert all(rep["screening_label"][j] == UNCREDITED for j in IDS)
    assert _acc(rep) == (0, 0, 0, 0, 24) and rep["accounting_v2"]["censored_score"] is None


@pytest.mark.parametrize("disposition", ["accepted_clean", "accepted_censored"])
def test_R8_a_session_clock_halted_report_is_never_accepted_as_a_predecessor(tmp_path, monkeypatch, disposition):
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b"))
    _reread_window(monkeypatch, 2, 3.0)
    rep = run(root, tmp_path, "s1_x/a", clock=_ticking(), _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"]["kind"] == "session_clock"
    monkeypatch.undo()
    _acceptance(tmp_path, "s1_x/a", disposition)
    calls = []
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory(calls=calls))
    assert calls == []


def test_R8_an_import_invalid_item_in_an_uncredited_batch_is_not_counted_as_import_invalid(tmp_path):
    """A verified import-invalid item (real contained diagnosis) sits in batch 000, whose call the clock check then
    invalidates: its raw outcome is kept, but it is not counted as import_invalid either (no category credit)."""
    from test_cr_calibrate_p2 import GENUINE, GENUINE_ITEM, RUNTIME_TAIL, cr_factory, genuine_items, runner_spy
    hx = {f"j{i:02d}": f"{i:02d}" + "e" * 30 for i in range(24)}
    its = genuine_items(special={"j05": dict(GENUINE_ITEM)})
    for it in its:
        it["job_id"] = hx[it["job_id"]]
    root, _ = toy(tmp_path, items=its, module_src=GENUINE + RUNTIME_TAIL, completion=False)
    ii, last = hx["j05"], hx["j23"]

    def on_call(kind, job):
        if kind == "screen" and job == last:
            _shift_start(tmp_path, 1.0)
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=cr_factory({ii: {}}, [], on_call=on_call),
              _test_diag_runner=runner_spy([]))
    st0 = read(sroot(tmp_path) / "batch_000_state.json")
    assert st0["results"][ii]["driver_disposition"] == "import-invalid-candidate", "the raw outcome is kept"
    unc = _need(rep, "uncredited")["uncredited"]["screening"]
    assert rep["stop"]["kind"] == "session_clock" and ii in unc.get("000", {}).get("raw_labels", {})
    assert rep["accounting_v2"]["import_invalid"] == 0 and rep["screening_label"][ii] == UNCREDITED


# ===================================================================================== fix round 7 (Codex 87b0687)
# --- review R8a: invalidation must not depend on a successful second read of the batch state
@pytest.mark.parametrize("failure", ["os_error", "strict_parse_error"])
def test_R8a_a_failed_reread_in_uncredit_batch_still_uncredits_the_whole_invalid_batch(tmp_path, monkeypatch,
                                                                                      failure):
    """A one-shot failure ONLY at _uncredit_batch's re-read of the invalid batch's state (an OSError, or bytes that
    fail the strict parse); every later read succeeds. The invalidated membership comes from the state run_manifest
    returned, so batch 001 stays uncredited in the final and P5 accounting; the failure marker and the raw evidence
    survive; batch 000 keeps its credit; nothing later starts."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    _reread_window(monkeypatch, 2, 3.0)                       # batch 001 runs on another start -> invalid
    s = sroot(tmp_path)
    target = (s / "batch_001_state.json").resolve()
    real_rb, real_ub = Path.read_bytes, _drv()._uncredit_batch
    inside, fired = [], []

    def read_bytes(self):
        if inside and not fired and Path(self).resolve() == target:
            fired.append(failure)
            if failure == "os_error":
                raise OSError("synthetic one-shot read failure")
            return b"{not strict json"
        return real_rb(self)

    def uncredit(*a, **k):
        inside.append(1)
        try:
            return real_ub(*a, **k)
        finally:
            inside.clear()
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    monkeypatch.setattr(_drv(), "_uncredit_batch", uncredit)
    calls = []
    rep = run(root, tmp_path, clock=_ticking(), _test_exec_factory=tfactory([IDS[5]], calls=calls))
    assert fired == [failure], "the failure hit exactly the _uncredit_batch re-read"
    assert rep["stop"]["kind"] == "session_clock", rep["stop"]
    assert not (s / "batch_002_state.json").exists() and screen_calls(calls) == IDS, "no further work starts"
    st1 = read(s / "batch_001_state.json")
    assert st1["labels"] == {j: "killed" for j in IDS[6:]}, "the raw evidence survives on disk"
    unc = _need(rep, "uncredited")["uncredited"]["screening"]["001"]
    assert str(unc.get("state_sha256")).startswith("unreadable") and unc.get("raw_labels") == {}, \
        "the read failure is recorded, not hidden"
    for j in IDS[6:]:
        assert rep["screening_label"][j] == UNCREDITED and rep["final_label"][j] is None, j
        it = rep["accounting"]["items"][j]
        assert it["uncredited"] == "session_clock" and it["label"] is None and it["item_s"] is None, it
        assert it["raw_label"] == "killed", "attempted work is never 'never run'"
    assert _acc(rep) == (5, 0, 1, 0, 24), "batch 000 keeps its credit; batch 001 stays uncredited"
    assert unc.get("jobs") == IDS[6:], "the invalidated membership is the call's own (from the returned state)"


def test_R8a_the_invalidated_membership_never_falls_back_to_an_empty_set(tmp_path):
    """_invalid_membership: the returned state's attempted ids; a malformed returned state falls back to the
    validated call input (every item); with neither, _uncredit_batch withholds the whole sample - never {}."""
    mem = _fn("_invalid_membership")
    st = {"batch": IDS[:4], "labels": {IDS[0]: "killed", IDS[1]: "timeout"}, "results": {IDS[1]: {}},
          "done": [IDS[0]], "quarantined": [IDS[1]]}
    assert mem(st, IDS[:4]) == ([IDS[0], IDS[1]], "returned_state"), "unattempted members stay unattempted"
    for bad in (None, {}, {"batch": "x"}, {"batch": [1, 2]}, {"batch": IDS[:5]}):
        assert mem(bad, IDS[:4]) == (IDS[:4], "call_input"), bad
    rep = {"calibration_batch": list(IDS), "uncredited": {"screening": {}, "completions": {}}}
    _fn("_uncredit_batch")(rep, tmp_path, "003", "why", st=None, call_items=None)
    rec = rep["uncredited"]["screening"]["003"]
    assert rec["jobs"] == IDS and rec["membership"].startswith("unknown") and rec["raw_labels"] == {}
    assert str(rec["state_sha256"]).startswith("unreadable"), "the missing evidence is recorded"
    assert _fn("_uncredited_ids")(rep) == set(IDS)


# ===================================================================== round 11 (module findings 4 and 5, connected)
def test_R11_F4_an_accounting_failure_is_a_recorded_stop_never_a_clean_session(tmp_path, monkeypatch):
    """Finding 4: when the module's accounting raises, the report is still written WITH a stop (accounting_error),
    so the session is never reported clean (the CLI exits non-zero on any stop) and no clean acceptance follows."""
    root, _ = toy(tmp_path, items=items(), completion=False)

    def broken(*a, **k):
        raise RuntimeError("synthetic accounting failure")
    monkeypatch.setattr(_tp(), "accounting", broken)
    rep = run(root, tmp_path, _test_exec_factory=factory())
    assert rep["stop"] == {"kind": "accounting_error",
                           "detail": "accounting_v2 failed: RuntimeError: synthetic accounting failure"}, rep["stop"]
    assert rep["accounting_v2"] == {"error": "RuntimeError: synthetic accounting failure"}
    disk = read(tmp_path / "work/s1_x__a/report_session-000.json")
    assert disk["stop"] == rep["stop"] and disk["accounting_v2"] == rep["accounting_v2"]
    assert disk["screening_end"] == {"kind": "complete"}, "the screening outcome itself is kept"


def test_R11_F4_an_accounting_failure_after_another_stop_keeps_the_first_stop(tmp_path, monkeypatch):
    root, _ = toy(tmp_path, items=items(), completion=False, g2=False)       # r12 fix R1: no GO, no G2 prefix
    monkeypatch.setattr(_tp(), "accounting", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    rep = run(root, tmp_path, go=None, _test_exec_factory=tfactory([IDS[5]]))
    assert rep["stop"]["kind"] == "timeout" and rep["stop"]["accounting_error"] == "ValueError: x", rep["stop"]


def test_R11_F4_the_cli_exits_non_zero_on_an_accounting_stop(tmp_path, monkeypatch):
    drv = _drv()
    monkeypatch.setattr(drv, "load_harness", lambda src, *, fresh, **kw: None)
    monkeypatch.setattr(drv, "session", lambda s, w, c, **kw: {"stop": {"kind": "accounting_error", "detail": "x"},
                                                               "config_root": "R"})
    assert drv.main(["session", "--src-root", str(tmp_path), "--work-root", str(tmp_path / "w"), "--config",
                     "s1_x/a"]) == 1


@pytest.mark.parametrize("cfg_id", [[], {"x": 1}, [[]], ["s1_zz"]], ids=["list", "record", "nested", "one_item"])
def test_R11_F5_a_malformed_adjudication_on_disk_halts_with_the_refusal_recorded(tmp_path, cfg_id):
    """Finding 5 / TA-s1-tp-r10-D1, connected (no stub ledger): another config root holds a KEYLESS adjudication
    whose config_id is not an identifier (ledger_from_disk copies it into the source and calls event_ledger outside
    its read-error try). The ledger must be UNCERTAIN, never an exception: the timeout is adjudicated and REFUSED
    on A8 with the reason written, nothing is resolved, no continuation is written and no disposition credited."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    other = tmp_path / "work" / "s1_zz" / "session-000" / "adjudication"
    other.mkdir(parents=True)
    (other / "timeout_000.json").write_text(json.dumps({"result": "refused", "event_key": None, "config_id": cfg_id,
                                                        "batch_id": "000"}), encoding="utf-8")
    led = _fn("ledger_from_disk")(tmp_path / "work", exclude=None)
    assert led["uncertain"] is not None and _tp().within_bounds(led, "s1_x/a") is False, led
    calls = []
    rep = run(root, tmp_path, _test_exec_factory=tfactory([IDS[5]], calls=calls))
    assert rep["stop"]["kind"] == "timeout", rep["stop"]
    a = adj(tmp_path, "000")
    assert a["result"] == "refused" and {k for k, v in a["checks"].items() if not v["ok"]} == {"A8"}, a["checks"]
    assert a["checks"]["A8"]["why"].startswith("event count uncertain: adjudication: missing or invalid event "
                                               "identity"), a["checks"]["A8"]
    assert rep["stop"]["adjudication_sha256"] == sha(sroot(tmp_path) / "adjudication" / "timeout_000.json")
    assert not (sroot(tmp_path) / "batch_000_resolution.json").exists()
    assert not (tmp_path / "work/s1_x__a/batch_001.json").exists()
    assert rep["continuations"] == [] and rep["dispositions"] == {}
    assert screen_calls(calls) == IDS[:6], "no further screening work after the refusal"
