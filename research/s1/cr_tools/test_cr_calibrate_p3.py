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
from test_cr_calibrate import (CLEAN_KILL, CLEAN_SURV, EVID_REL, GUARD_TIMEOUT, UNCERTAIN_SURV, _drv, _run, factory,
                               sha, toy)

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


def write_stage(tmp_path, root, stage, *, acceptances=None, go=GO, **over):
    d = coord(tmp_path) / "s1_t15c_policy2_go" / go
    d.mkdir(parents=True, exist_ok=True)
    rec = {"schema": "s1-t15c-go-stage/1", "go_ref": go, "stage": stage, "driver_sha256": sha(_drv().__file__),
           "timeout_policy_sha256": sha(_tp().__file__), "plan_sha256": sha(Path(root).parent / "plan.json"),
           "operator_ref": "operator-toy", "authorizes": ["bridge-legacy", "waive-halt"] if stage == "A" else
           ["session"]}
    if stage == "B":
        rec["acceptance_sha256"] = acceptances or {}
    rec.update(over)
    p = d / f"stage_{stage}.json"
    if p.exists():
        p.unlink()
    p.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    return p


def run(root, tmp_path, config="s1_x/a", *, go=GO, required=(), **kw):
    kw.setdefault("_test_coord_root", coord(tmp_path))
    kw.setdefault("_test_stage_b_required", required)
    if go is not None and not (coord(tmp_path) / "s1_t15c_policy2_go" / go / "stage_B.json").exists():
        write_stage(tmp_path, root, "B", go=go)
    rep = _run(root, tmp_path / "work", config, go_ref=go, **kw)
    return _need(rep, *REPORT_KEYS)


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
    root, _ = toy(tmp_path, items=items(), completion=False)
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
    breaks that config's lineage (finding 2)."""
    root, t, bp, wp, req, accept = _progression(tmp_path, monkeypatch)
    pa = coord(tmp_path) / "s1_t15c_policy2_acceptance" / GO / "s1_x__a.json"
    pb = coord(tmp_path) / "s1_t15c_policy2_acceptance" / GO / "s1_x__b.json"
    write_stage(tmp_path, root, "B", acceptances={"s1_x/a": "0" * 64, "s1_x/b": sha(pb)})
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)
    write_stage(tmp_path, root, "B", acceptances={"s1_x/a": sha(pa), "s1_x/b": sha(pb)})
    assert run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)["stop"] is None
    (coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_B.json").unlink()
    import shutil
    shutil.rmtree(tmp_path / "work" / "s1_x__c")
    with pytest.raises(cr_coord.CoordError, match=r"stage B"):
        _run(root, tmp_path / "work", "s1_x/c", go_ref=GO, _test_coord_root=coord(tmp_path),
             _test_stage_b_required=req, _test_exec_factory=factory(), **t)


# ------------------------------------------------- D1 + v2 §2: the legacy bridge, the waiver and config 3
def _retained_setup(tmp_path, monkeypatch, state_elsewhere=False):
    """Configs a (legacy clean, policy/1-shaped) and b (retained timeout halt), built with the order check off
    (test SETUP only); then the test-only identity tables for both."""
    root, _ = toy(tmp_path, items=items(), completion=False, screens=("a", "b", "c"))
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
        "job_id": IDS[19], "attempt_id": att(IDS[19]), "counts": {"K": k, "S": 0, "T": 1, "P": 4, "Q": 1}}}
    return root, legacy, halts


def _tables(legacy, halts):
    return {"_test_legacy_bridges": legacy, "_test_retained_halts": halts, "plan": legacy["s1_x/a"]["plan_path"]}


def test_P3_config_3_passes_the_genuine_bridge_and_waiver_and_refuses_either_missing(tmp_path, monkeypatch):
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch)
    t = _tables(legacy, halts)
    write_stage(tmp_path, root, "A")
    br = _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    wv = _fn("waive_halt")(tmp_path / "work", "s1_x/b", go_ref=GO, operator_ref="op-toy",
                           _test_coord_root=coord(tmp_path), **t)
    bp, wp = tmp_path / "work/s1_x__a/legacy_bridge.json", tmp_path / "work/s1_x__b/halt_waiver.json"
    assert _need(br, "grants") and br["grants"] == {"progression_only": True, "cap_eligible": False, "new_result": False}
    assert wv["timeouts_counted"] == 1 and not (tmp_path / "work/s1_x__b/session-000/batch_000_resolution.json").exists()
    pa = _acceptance(tmp_path, "s1_x/a", "accepted_legacy_clean", bridge_path=str(bp), bridge_sha256=sha(bp))
    pb = _acceptance(tmp_path, "s1_x/b", "accepted_retained_halt", waiver_path=str(wp), waiver_sha256=sha(wp))
    write_stage(tmp_path, root, "B", acceptances={"s1_x/a": sha(pa), "s1_x/b": sha(pb)})
    req = ("s1_x/a", "s1_x/b")
    rep = run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)
    assert rep["stop"] is None and rep["order"]["earlier"]["s1_x/a"]["status"] == "accepted_legacy_clean"
    assert rep["order"]["earlier"]["s1_x/b"]["status"] == "accepted_retained_halt"
    for missing in (bp, wp):                                   # rejects either missing bridge / waiver
        saved = missing.read_bytes()
        missing.unlink()
        import shutil
        shutil.rmtree(tmp_path / "work" / "s1_x__c", ignore_errors=True)
        with pytest.raises(cr_coord.CoordError, match=r"bridge|waiver"):
            run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)
        missing.write_bytes(saved)


def test_P3_bridge_creation_refuses_a_second_write_and_needs_stage_A(tmp_path, monkeypatch):
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch)
    t = _tables(legacy, halts)
    with pytest.raises(cr_coord.CoordError, match=r"stage A"):
        _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path), **t)
    write_stage(tmp_path, root, "B")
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
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch)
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
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch)
    write_stage(tmp_path, root, "A")
    halts["s1_x/b"]["counts"]["K"] += 1
    with pytest.raises(cr_coord.CoordError, match=r"waiver"):
        _fn("waive_halt")(tmp_path / "work", "s1_x/b", go_ref=GO, operator_ref="op",
                          _test_coord_root=coord(tmp_path), **_tables(legacy, halts))
    assert not (tmp_path / "work/s1_x__b/halt_waiver.json").exists()


# ------------------------------------------------------------------------- D4: the persisted event ledger
def test_P3_the_ledger_counts_the_waiver_refusals_and_interrupted_attempts_from_disk(tmp_path):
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
    (a / "timeout_000.json").write_text(json.dumps({"result": "refused", "event_key": None, "config_id": "s1_c",
                                                    "batch_id": "000"}), encoding="utf-8")
    d = work / "s1_d/session-000"
    (d / "jobs" / ("dd" * 16)).mkdir(parents=True)
    (d / "batch_000_state.json").write_text(json.dumps({
        "batch_id": "000", "batch": ["dd" * 16, "ee" * 16], "done": [], "labels": {}, "results": {},
        "stopped": False, "stop_reason": None, "pending": ["dd" * 16, "ee" * 16],
        "config": {"config_id": "s1_d"}}), encoding="utf-8")
    led = _need(_fn("ledger_from_disk")(work, exclude=None), "uncertain", "used")
    assert led["uncertain"] is None and led["used"] == 3, led
    (a / "timeout_000.json").write_text('{"result": "refused", "result": "admitted"}', encoding="utf-8")
    assert _fn("ledger_from_disk")(work, exclude=None)["uncertain"] is not None, "duplicate keys: uncertain"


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
    write_stage(tmp_path, root, "B", operator_ref="operator-reissued")          # same go_ref, other bytes
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*stage B"):
        run(root, tmp_path, "s1_x/b", _test_exec_factory=factory())


@pytest.mark.parametrize("over", [{"driver_sha256": "0" * 64}, {"timeout_policy_sha256": "0" * 64},
                                  {"plan_sha256": "0" * 64}, {"authorizes": ["session", "x"]}])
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
    root, legacy, halts = _retained_setup(tmp_path, monkeypatch)
    b = write_stage(tmp_path, root, "B")
    a = coord(tmp_path) / "s1_t15c_policy2_go" / GO / "stage_A.json"
    a.write_bytes(b.read_bytes())
    with pytest.raises(cr_coord.CoordError, match=r"stage A"):
        _fn("bridge_legacy")(tmp_path / "work", "s1_x/a", go_ref=GO, _test_coord_root=coord(tmp_path),
                             **_tables(legacy, halts))
    assert not (tmp_path / "work/s1_x__a/legacy_bridge.json").exists()


@pytest.mark.parametrize("which", ["bridge", "waiver"])
def test_F3_a_tampered_bridge_or_waiver_is_refused_at_progression_even_when_reaccepted(tmp_path, monkeypatch, which):
    """Finding 3: the record is edited AFTER the stage A write and the acceptance + stage B are re-issued over the
    new bytes - only tp.verify_bridge / tp.verify_waiver can see it."""
    root, t, bp, wp, req, accept = _progression(tmp_path, monkeypatch)
    assert run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)["stop"] is None
    import shutil
    shutil.rmtree(tmp_path / "work" / "s1_x__c")
    _retamper(bp if which == "bridge" else wp, note="edited after the stage A write")
    accept()
    with pytest.raises(cr_coord.CoordError, match=which):
        run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)


def test_F3_the_progression_calls_the_modules_verify_predicates(tmp_path, monkeypatch):
    root, t, bp, wp, req, accept = _progression(tmp_path, monkeypatch)
    seen = []
    for name in ("verify_bridge", "verify_waiver", "go_stage_problems"):
        real = getattr(_tp(), name)
        monkeypatch.setattr(_tp(), name, lambda *a, _r=real, _n=name, **k: seen.append(_n) or _r(*a, **k))
    assert run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)["stop"] is None
    assert {"verify_bridge", "verify_waiver", "go_stage_problems"} <= set(seen), seen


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
    """Finding 10: the acceptance's state check is contained in the CONFIG root, not the work root."""
    root, t, bp, wp, req, accept = _progression(tmp_path, monkeypatch, state_elsewhere=True)
    with pytest.raises(cr_coord.CoordError, match=r"s1_x/a.*acceptance"):
        run(root, tmp_path, "s1_x/c", required=req, _test_exec_factory=factory(), **t)


# ===================================================================================== fix round 2 (re-review 1)
def test_R1_the_recorded_stage_hash_is_of_exactly_the_bytes_validated(tmp_path, monkeypatch):
    """R1: the stage record is read ONCE; validation, parsing and the recorded sha256 use that one buffer. A second
    read of the file (here returning other bytes) must not be what the report records."""
    root, _ = toy(tmp_path, items=items(), completion=False)
    p = write_stage(tmp_path, root, "B")
    good = p.read_bytes()
    real = Path.read_bytes
    reads = []

    def read_bytes(self):
        if Path(self) == p:
            reads.append(1)
            return good if len(reads) == 1 else good + b"\n "       # a later read sees different bytes
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    rep = run(root, tmp_path, "s1_x/a", _test_exec_factory=factory())
    monkeypatch.setattr(Path, "read_bytes", real)
    assert rep["go_stage"]["sha256"] == hashlib.sha256(good).hexdigest(), "the hash is of the validated bytes"
    assert len(reads) == 1, f"the stage record was read {len(reads)} times"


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
