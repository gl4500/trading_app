"""Task 15c-P3 round 12D (A+D) Cosmic Ray survivor triage, agent A: cr_calibrate.py lines 594-1178
(successor_diff_problems .. _syntax_snippet, including validate_plan and gate).

Each test pins one requirement the scoped CR run showed unasserted by the round 12 / 12D / P3 test files: the
successor-plan allowlist (R1, amendment 1), the plan identity and code pins, every validate_plan binding check (each
refusal must come from the check that owns it, before the successor diff), the P3 structural gate (frames, lexical
context, positions, overlap, rendered-origin veto), and the r12 rule-A path / coordinate helpers.

SYNTHETIC ONLY: every write is under pytest tmp_path (one toy research tree + plan per module, built by the same
toy() / builders as the existing tests); no Cosmic Ray, no S1 module, no real campaign root. Nothing here depends on
the driver's bytes: the toy plan is built against whatever driver is imported. No Hypothesis, no network.
"""
import copy
import inspect
import json
import os
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_cr_calibrate import _drv, sha
from test_cr_calibrate_p2 import ptoy

MOD = "research/s1/s1_x.py"


def _fn(name):
    assert hasattr(_drv(), name), f"cr_calibrate.{name} exists"
    return getattr(_drv(), name)


def J(x):
    """A JSON round trip: records reach the driver parsed from JSON (fresh, non-interned strings / ints)."""
    return json.loads(json.dumps(x))


# ====================================================================================== the toy plan (module-wide)
@pytest.fixture(scope="module")
def tp(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cra_toy")
    root, _ = ptoy(tmp)
    drv = _drv()
    drv.load_harness(root, fresh=False, _test_harness_anywhere=True, _test_allow_git_src_root=True)
    plan = json.loads((tmp / "plan.json").read_text(encoding="utf-8"))
    pred = json.loads((tmp / "plan_v2p2.json").read_text(encoding="utf-8"))
    assert plan["predecessor_plan"]["path"] == "plan_v2p2.json"
    return SimpleNamespace(tmp=tmp, root=root, plan=plan, pred=pred, path=tmp / "plan.json")


def _write(tp, obj, prefix="cand") -> Path:
    p = tp.tmp / f"{prefix}_{uuid.uuid4().hex}.json"
    p.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    return p


def _candidate(tp, tamper=None, *, both=False) -> Path:
    """A plan file in the toy's plan directory. ``both``: the same tamper is applied to a fresh copy of the v2p2
    predecessor too (rebound by hash), so the R1 successor diff stays clean and only the tampered check speaks."""
    plan = copy.deepcopy(tp.plan)
    if both:
        pred = copy.deepcopy(tp.pred)
        tamper(pred)
        pp = _write(tp, pred, "pred")
        plan["predecessor_plan"] = {"path": pp.name, "sha256": sha(pp)}
    if tamper:
        tamper(plan)
    return _write(tp, plan)


def _vp(tp, tamper=None, **kw):
    return _fn("validate_plan")(_candidate(tp, tamper, **kw), tp.root, "s1_x/a")


def _refused(tp, tamper=None, *, path=None, **kw) -> str:
    """The refusal message; it must come from the owning check, never from the successor diff (checked last)."""
    p = path if path is not None else _candidate(tp, tamper, **kw)
    with pytest.raises(_fn("_errors")()) as ei:
        _fn("validate_plan")(p, tp.root, "s1_x/a")
    msg = str(ei.value)
    assert "successor plan" not in msg, msg
    return msg


# ====================================================================== R1: successor_diff_problems (direct)
def _old():
    d = _drv()
    return J({"schema": d.P2_PLAN_SCHEMA, "plan_version": d.P2_PLAN_VERSION, "a": 1, "z": 1,
              "driver": {"sha256": "1" * 64, "rel": "r"}, "timeout_policy": {"sha256": "2" * 64, "rel": "t"}})


def _new():
    d = _drv()
    return J({"schema": d.P3_PLAN_SCHEMA, "plan_version": d.P3_PLAN_VERSION, "status": "s", "rebinder": {},
              "predecessor_plan": {"path": "p.json", "sha256": "3" * 64}, "a": 1, "z": 1,
              "driver": {"sha256": "4" * 64, "rel": "r"}, "timeout_policy": {"sha256": "5" * 64, "rel": "t"}})


def _diff(new, old):
    return _fn("successor_diff_problems")(new, old)


def test_cra_successor_diff_the_allowlisted_pair_passes():
    assert _diff(_new(), _old()) == []


def test_cra_successor_diff_a_non_record_predecessor_is_refused_not_raised():
    assert _diff(_new(), None) == ["the successor / predecessor plan is not a record"]
    assert _diff(None, _old()) == ["the successor / predecessor plan is not a record"]


@pytest.mark.parametrize("edit", [
    {"schema": ""}, {"schema": "~"}, {"plan_version": "2p1"}, {"plan_version": "2p9"},
    {"predecessor_plan": {"path": "q.json", "sha256": "6" * 64}},
])
def test_cra_successor_diff_the_predecessor_must_be_a_v2p2_plan_one_hop(edit):
    old = dict(_old(), **J(edit))
    got = _diff(_new(), old)
    assert any(g.startswith("the predecessor plan is not a ") and g.endswith("plan (one hop)") for g in got), got


@pytest.mark.parametrize("edit,key", [
    (lambda n, o: n.update(a=2), "a"),                 # a key in both, changed
    (lambda n, o: n.update(z=2), "z"),                 # changed, sorting after an allowlisted key ("schema")
    (lambda n, o: n.pop("a"), "a"),                    # dropped by the successor
    (lambda n, o: n.update(b=None), "b"),              # added by the successor (even as null)
    (lambda n, o: o.update(c=None), "c"),              # only in the predecessor (even as null)
    (lambda n, o: n["driver"].update(rel="x"), "driver"),
    (lambda n, o: n["timeout_policy"].update(version="x"), "timeout_policy"),
])
def test_cra_successor_diff_any_change_outside_the_allowlist_is_refused(edit, key):
    new, old = _new(), _old()
    edit(new, old)
    got = _diff(new, old)
    assert len(got) == 1 and got[0].startswith(f"the successor plan changes {key} (only "), got


def test_cra_successor_diff_a_nested_key_that_is_not_a_record_is_refused_and_later_keys_still_checked():
    new, old = _new(), _old()
    old["driver"] = "not a record"
    new["z"] = 2
    got = _diff(new, old)
    assert got[0] == "the successor plan changes driver", got
    assert len(got) == 2 and got[1].startswith("the successor plan changes z (only "), got


# ====================================================================== R1: _predecessor_plan_problems (direct)
def _pp(tp, pp, plan=None):
    plan = copy.deepcopy(plan if plan is not None else tp.plan)
    plan["predecessor_plan"] = pp
    return _fn("_predecessor_plan_problems")(plan, tp.path)


def test_cra_predecessor_plan_the_toy_binding_passes(tp):
    assert _pp(tp, dict(tp.plan["predecessor_plan"])) == []


@pytest.mark.parametrize("bad", [
    lambda g: dict(g, extra=1),                        # an extra key
    lambda g: dict(g, path=5),                         # a non-str path (refused, never raised)
    lambda g: dict(g, path="sub/plan_v2p2.json"),      # not a bare sibling file name
    lambda g: dict(g, path="..\\plan_v2p2.json"),
])
def test_cra_predecessor_plan_is_exactly_path_and_sha256(tp, bad):
    got = _pp(tp, bad(dict(tp.plan["predecessor_plan"])))
    assert len(got) == 1 and got[0].startswith("predecessor_plan ") and "is not exactly" in got[0], got


def test_cra_predecessor_plan_a_missing_sibling_is_refused_not_raised(tp):
    got = _pp(tp, {"path": "nope_missing.json", "sha256": "0" * 64})
    assert len(got) == 1 and "is not a file in the plan's directory" in got[0], got


@pytest.mark.parametrize("h", ["0" * 64, "f" * 64])
def test_cra_predecessor_plan_bytes_must_hash_to_the_recorded_sha256(tp, h):
    got = _pp(tp, {"path": "plan_v2p2.json", "sha256": h})
    assert len(got) == 1 and "is not the recorded bytes" in got[0], got


def test_cra_predecessor_plan_must_be_strict_json(tp):
    p = tp.tmp / f"dup_{uuid.uuid4().hex}.json"
    p.write_bytes(b'{"a": 1, "a": 2}')
    got = _pp(tp, {"path": p.name, "sha256": sha(p)})
    assert len(got) == 1 and "is not strict JSON" in got[0], got


@pytest.mark.parametrize("elsewhere", ["A:\\elsewhere", "Z:\\elsewhere"])
def test_cra_predecessor_plan_resolving_outside_the_plan_directory_is_refused(tp, monkeypatch, elsewhere):
    """A sibling name that RESOLVES elsewhere (a file symlink; this account cannot create one, so the driver's Path is
    replaced by one whose resolve() follows a simulated link for that single name only)."""
    drv = _drv()
    name = f"linked_{uuid.uuid4().hex}.json"
    real = tp.tmp / name
    real.write_bytes((tp.tmp / "plan_v2p2.json").read_bytes())
    base_cls = type(Path())

    class LinkPath(base_cls):
        def resolve(self, strict=False):
            if self.name == name:
                return LinkPath(elsewhere) / name
            return LinkPath(base_cls(self).resolve(strict))
    monkeypatch.setattr(drv, "Path", LinkPath)
    got = _pp(tp, {"path": name, "sha256": sha(real)})
    assert len(got) == 1 and "is not a file in the plan's directory" in got[0], got


def test_cra_successor_pin_problems_fails_closed_on_os_and_value_errors(tp, monkeypatch):
    drv = _drv()
    for exc in (OSError("disk"), ValueError("bad")):
        def boom(plan, plan_path, exc=exc):
            raise exc
        monkeypatch.setattr(drv, "_predecessor_plan_problems", boom)
        got = drv._successor_pin_problems(tp.plan, tp.path)
        assert got == [f"the predecessor plan cannot be checked: {type(exc).__name__}: {exc}"], got


# ====================================================================== plan_pin_problems
def _pins(tp, tamper=None, **kw):
    plan = copy.deepcopy(tp.plan)
    if tamper:
        tamper(plan)
    return _fn("plan_pin_problems")(plan, tp.path, **kw)


def test_cra_plan_pins_the_toy_plan_passes_and_successor_is_keyword_only(tp):
    ppp = _fn("plan_pin_problems")
    assert ppp(tp.plan, tp.path) == [] and ppp(tp.plan, plan_path=tp.path) == []
    assert ppp(tp.plan, tp.path, successor=False) == []
    params = inspect.signature(ppp).parameters
    assert params["successor"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["plan_path"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD


def test_cra_plan_pins_check_the_successor_by_default_and_only_then(tp):
    bad = lambda p: p["predecessor_plan"].update(sha256="0" * 64)      # noqa: E731
    got = _pins(tp, bad)
    assert len(got) == 1 and "is not the recorded bytes" in got[0], got
    assert _pins(tp, bad, successor=False) == []


@pytest.mark.parametrize("tamper,needle", [
    (lambda p: p.update(schema=""), "schema is not"),
    (lambda p: p.update(schema="~"), "schema is not"),
    (lambda p: p.update(plan_version="0"), "schema is not"),
    (lambda p: p.update(plan_version="~"), "schema is not"),
    (lambda p: p["driver"].update(sha256="0" * 64), "it binds another driver"),
    (lambda p: p["driver"].update(sha256="f" * 64), "it binds another driver"),
    (lambda p: p["driver"].update(policy_version=""), "driver policy version / report schema"),
    (lambda p: p["driver"].update(policy_version="~"), "driver policy version / report schema"),
    (lambda p: p["driver"].update(schema=""), "driver policy version / report schema"),
    (lambda p: p["driver"].update(schema="~"), "driver policy version / report schema"),
    (lambda p: p["probe"].update(sha256="0" * 64), "it binds another import probe"),
    (lambda p: p["probe"].update(sha256="f" * 64), "it binds another import probe"),
    (lambda p: p["probe"].update(schema=""), "it binds another import probe"),
    (lambda p: p["probe"].update(schema="~"), "it binds another import probe"),
    (lambda p: p["classifier"].update(version=""), "the AST classifier"),
    (lambda p: p["classifier"].update(version="~"), "the AST classifier"),
    (lambda p: p["classifier"].update(source_sha256="0" * 64), "the AST classifier"),
    (lambda p: p["classifier"].update(source_sha256="f" * 64), "the AST classifier"),
])
def test_cra_plan_pins_each_identity_and_code_pin_is_checked(tp, tamper, needle):
    got = _pins(tp, tamper, successor=False)
    assert any(needle in g for g in got), got


@pytest.mark.parametrize("name", ["a_other_policy.py", "zz_other_policy.py"])
def test_cra_plan_pins_the_loaded_policy_module_must_be_the_pinned_path(tp, monkeypatch, name):
    drv = _drv()
    monkeypatch.setattr(drv, "POLICY_MODULE_PATH", Path(drv.tp.__file__).resolve().parent / name)
    got = _pins(tp, successor=False)
    assert any("the loaded timeout policy module" in g for g in got), got


# ====================================================================== validate_plan: acceptance
def test_cra_validate_plan_accepts_the_toy_plan(tp):
    plan, entry, summary = _vp(tp)
    assert entry["config"] == "s1_x/a" and summary["plan_version"] == _drv().P3_PLAN_VERSION


@pytest.mark.parametrize("cmin", [1, 24])
def test_cra_validate_plan_cap_min_measurements_bounds_are_inclusive(tp, cmin):
    _vp(tp, lambda p: p["bounds"].update(cap_min_measurements=cmin), both=True)


def test_cra_validate_plan_a_config_without_kept_count_counts_as_zero(tp):
    def extra(p):
        p["configs"].append({"config": "s1_x/zz"})
        p["scope"]["configs"] = len(p["configs"])
    _vp(tp, extra, both=True)


# ====================================================================== validate_plan: each refusal at its owner
def test_cra_validate_plan_unreadable_and_non_record_plans_are_refused(tp):
    for raw in (b"{not json", b"\xff\xfe"):
        p = tp.tmp / f"raw_{uuid.uuid4().hex}.json"
        p.write_bytes(raw)
        assert "unreadable" in _refused(tp, path=p)
    p = tp.tmp / f"raw_{uuid.uuid4().hex}.json"
    p.write_bytes(b"[]")
    assert "schema is not" in _refused(tp, path=p)


@pytest.mark.parametrize("cmin", [0, 25, 2.0, "5", None, True])
def test_cra_validate_plan_cap_min_measurements_must_be_an_int_in_range(tp, cmin):
    msg = _refused(tp, lambda p: p["bounds"].update(cap_min_measurements=cmin))
    assert f"cap_min_measurements {cmin!r} is not an int" in msg, msg


def _recs(p):
    return p["source"]["preflight_records"]


def _rename_rec(p):
    r = _recs(p)["records"]
    k = next(iter(r))
    r["research/s1/nope_missing.json"] = r.pop(k)


def _drop_cur_rec(p):
    pre = _recs(p)
    k = sorted(pre["records"])[0]
    pre["records"].pop(k)
    pre["count"] = len(pre["records"])
    import hashlib
    pre["list_sha256"] = hashlib.sha256(_drv().render_record_list(pre["records"])).hexdigest()


def _pred_files(p):
    return p["predecessor"]["files"]


def _rename_pred_file(p):
    f = _pred_files(p)
    k = next(iter(f))
    f["nope/missing.json"] = f.pop(k)


def _dup_config(p):
    p["configs"].append(copy.deepcopy(p["configs"][0]))


def _elig(delta):
    def f(p):
        p["eligible_total"] += delta
        p["diagnostic_children_ceiling"] = _drv().MAX_DIAG_CHILDREN * p["eligible_total"]
    return f


def _cfg0(**kw):
    return lambda p: p["configs"][0].update(**kw)


REFUSALS = [
    ("schema_low", lambda p: p.update(schema=""), "schema is not"),
    ("schema_high", lambda p: p.update(schema="~"), "schema is not"),
    ("version_low", lambda p: p.update(plan_version="0"), "schema is not"),
    ("version_high", lambda p: p.update(plan_version="~"), "schema is not"),
    ("algorithm_low", lambda p: p.update(algorithm_revision="a"), "algorithm revision"),
    ("algorithm_high", lambda p: p.update(algorithm_revision="~"), "algorithm revision"),
    ("bounds", lambda p: p["bounds"].update(admission_reservation_s=405), "bounds differ"),
    ("manifest_sha_low", lambda p: p["source"]["manifest"].update(sha256="0" * 64), "source manifest"),
    ("manifest_sha_high", lambda p: p["source"]["manifest"].update(sha256="f" * 64), "source manifest"),
    ("manifest_entries_low", lambda p: p["source"]["manifest"].update(entries=p["source"]["manifest"]["entries"] - 1),
     "source manifest"),
    ("manifest_entries_high", lambda p: p["source"]["manifest"].update(entries=p["source"]["manifest"]["entries"] + 1),
     "source manifest"),
    ("records_list", lambda p: _recs(p).update(records=["a", "b"], count=2), "no pre-flight record set"),
    ("records_empty", lambda p: _recs(p).update(records={}, count=0), "no pre-flight record set"),
    ("count_low", lambda p: _recs(p).update(count=_recs(p)["count"] - 1), "no pre-flight record set"),
    ("count_high", lambda p: _recs(p).update(count=_recs(p)["count"] + 1), "no pre-flight record set"),
    ("record_missing", _rename_rec, "pre-flight record(s)"),
    ("record_hash_low", lambda p: _recs(p)["records"].update({next(iter(_recs(p)["records"])): "0" * 64}),
     "pre-flight record(s)"),
    ("record_hash_high", lambda p: _recs(p)["records"].update({next(iter(_recs(p)["records"])): "f" * 64}),
     "pre-flight record(s)"),
    ("list_sha_low", lambda p: _recs(p).update(list_sha256="0" * 64), "pre-flight record list sha256"),
    ("list_sha_high", lambda p: _recs(p).update(list_sha256="f" * 64), "pre-flight record list sha256"),
    ("pred_root", lambda p: p["predecessor"].update(root=""), "no predecessor halt root"),
    ("pred_files_list", lambda p: p["predecessor"].update(files=["a"]), "no predecessor halt root"),
    ("pred_files_empty", lambda p: p["predecessor"].update(files={}), "no predecessor halt root"),
    ("pred_disposition", lambda p: p["predecessor"].update(disposition=" "), "no predecessor halt root"),
    ("pred_file_hash", lambda p: _pred_files(p).update({next(iter(_pred_files(p))): "0" * 64}), "predecessor file"),
    ("pred_file_hash_high", lambda p: _pred_files(p).update({next(iter(_pred_files(p))): "f" * 64}),
     "predecessor file"),
    ("pred_file_missing", _rename_pred_file, "predecessor file"),
    ("config_twice", _dup_config, "is not in it exactly once"),
    ("config_missing", lambda p: p.update(configs=[]), "is not in it exactly once"),
    ("all_in_scope_1", lambda p: p["scope"].update(all_in_scope=1), "universe"),
    ("all_in_scope_2", lambda p: p["scope"].update(all_in_scope=2), "universe"),
    ("all_in_scope_false", lambda p: p["scope"].update(all_in_scope=False), "universe"),
    ("scope_configs_low", lambda p: p["scope"].update(configs=p["scope"]["configs"] - 1), "universe"),
    ("scope_configs_high", lambda p: p["scope"].update(configs=p["scope"]["configs"] + 1), "universe"),
    ("universe_low", lambda p: p["scope"].update(universe_kept_total=p["scope"]["universe_kept_total"] - 1),
     "universe"),
    ("universe_high", lambda p: p["scope"].update(universe_kept_total=p["scope"]["universe_kept_total"] + 1),
     "universe"),
    ("eligible_total_low", _elig(-1), "eligible total / diagnostic children ceiling"),
    ("eligible_total_high", _elig(1), "eligible total / diagnostic children ceiling"),
    ("ceiling_low", lambda p: p.update(diagnostic_children_ceiling=p["diagnostic_children_ceiling"] - 1),
     "eligible total / diagnostic children ceiling"),
    ("ceiling_high", lambda p: p.update(diagnostic_children_ceiling=p["diagnostic_children_ceiling"] + 1),
     "eligible total / diagnostic children ceiling"),
    ("inventory_low", _cfg0(inventory_sha256="0" * 64), "inventory.json (inventory_sha256)"),
    ("inventory_high", _cfg0(inventory_sha256="f" * 64), "inventory.json (inventory_sha256)"),
    ("strata", lambda p: p["configs"][0]["strata"]["import"].update(count=999), "strata counts"),
    ("batch_reversed", lambda p: p["configs"][0].update(calibration_batch=p["configs"][0]["calibration_batch"][::-1]),
     "calibration batch"),
    ("batch_prefix", lambda p: p["configs"][0].update(calibration_batch=p["configs"][0]["calibration_batch"][:-1]),
     "calibration batch"),
    ("eligible_reversed", lambda p: p["configs"][0].update(eligible=p["configs"][0]["eligible"][::-1]),
     "the eligible ids are not"),
    ("eligible_smaller", lambda p: p["configs"][0].update(eligible=p["configs"][0]["eligible"][:-1]
                                                          + p["configs"][0]["eligible"][:1]),
     "the eligible ids are not"),
    ("entry_preflight", lambda p: p["configs"][0]["preflight"].update({"x/extra.json": "0" * 64}),
     "its pre-flight records are not"),
    ("plan_lacks_a_config_preflight", _drop_cur_rec, "its pre-flight records are not"),
]


@pytest.mark.parametrize("case,tamper,needle", REFUSALS, ids=[c[0] for c in REFUSALS])
def test_cra_validate_plan_each_binding_is_refused_by_its_own_check(tp, case, tamper, needle):
    msg = _refused(tp, tamper)
    assert needle in msg, (case, msg)
    if needle == "schema is not":
        assert "(the successor plan identity)" not in msg, msg


def test_cra_validate_plan_names_at_most_three_bad_preflight_records(tp):
    keys = [f"research/s1/nope_{i}.json" for i in range(4)]

    def four(p):
        r = _recs(p)["records"]
        r.clear()
        r.update({k: "0" * 64 for k in keys})
        _recs(p)["count"] = 4
    msg = _refused(tp, four)
    assert f"pre-flight record(s) {keys[:3]} differ" in msg, msg


# ====================================================================== gate: a synthetic probe-shaped case
class GCase:
    """A one-change mutant of ``pre`` (``old`` at ``line``/``col`` -> ``new``) and the matching frame position: the
    BinOp from ``expr_col`` to the end of the line. Records are JSON round-tripped like real probe records."""

    def __init__(self, pre, line, col, old="+", new="&", expr_col=None, post_sha="5" * 64):
        lines = pre.split("\n")
        assert lines[line - 1][col:col + len(old)] == old
        lines[line - 1] = lines[line - 1][:col] + new + lines[line - 1][col + len(old):]
        self.pre, self.post, self.line, self.col = pre, "\n".join(lines), line, col
        self.start, self.end = [line, col], [line, col + len(old)]
        self.width = len(lines[line - 1])
        self.pos = [line, line, col if expr_col is None else expr_col, self.width]
        self.post_sha = post_sha

    def frame(self, **kw):
        f = {"rel": MOD, "co_name": "<module>", "co_qualname": "<module>", "co_firstlineno": 1, "co_flags": 0,
             "position": list(self.pos), "positions_agree": True, "file_sha256": self.post_sha, "is_probe": False,
             "realpath": "x", "filename": "x", "tb_lasti": 10, "tb_lineno": self.line}
        f.update(kw)
        return f

    def outer(self, i=0):
        return self.frame(rel=None, co_name=f"import_{i}", co_qualname=f"import_{i}", co_flags=3)

    def rec(self, frames=None, *, qual="TypeError", module="builtins", **kw):
        r = {"schema": "a3-t15cp2-probe/2", "mode": "mutated", "stage": "done", "imported": False,
             "barrier": {"installed": True, "refusals": []},
             "exception": {"qualname": qual, "module": module,
                           "frames": frames if frames is not None else [self.outer(), self.frame()]}}
        r.update(kw)
        return J(r)

    def gate(self, rec=None, *, names=("TypeError",), origins=None, pre=None, post=None):
        o = origins if origins is not None else [{"nodeid": f"t{i}.py", "file": MOD, "line": self.line, "e_name": n}
                                                 for i, n in enumerate(names)]
        return _fn("gate")(rec if rec is not None else self.rec(), module_rel=MOD,
                           pre_text=self.pre if pre is None else pre, post_text=self.post if post is None else post,
                           post_sha=self.post_sha, start=list(self.start), end=list(self.end),
                           collect_names=list(names), rendered_origins=J(o))


L4 = "KINDS = ('pad', 'pad', 'pad', 'pad') + A + B"
BASE_PRE = f"A = (1,)\nB = (2,)\nC = 3\n{L4}\n"


def base():
    """Line 4; lines 1 and 3 are shorter than the frame's start column (a wrong line index is detectable)."""
    return GCase(BASE_PRE, 4, L4.rindex("+"), expr_col=L4.rindex("A"))


def _no(ok_info, code):
    ok, info = ok_info
    assert ok is False and info["why"].split(":")[0] == code, info
    return info


def test_cra_gate_takes_every_argument_after_the_record_by_keyword_only():
    params = list(inspect.signature(_fn("gate")).parameters.values())
    assert params[0].name == "rec" and params[0].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params[1:]), params


def test_cra_gate_the_base_record_passes_and_records_the_last_three_frames():
    c = base()
    frames = [c.outer(i) for i in range(4)] + [c.frame()]
    ok, info = c.gate(c.rec(frames))
    assert ok is True and info["overlap"] is True, info
    assert info["frames_tail"] == J(frames[-3:]), info["frames_tail"]


def test_cra_gate_an_early_refusal_still_records_the_last_three_frames():
    c = base()
    frames = [c.outer(i) for i in range(4)] + [c.frame()]
    info = _no(c.gate(c.rec(frames, barrier={"installed": True, "refusals": [{"event": "open"}]})), "barrier_refusal")
    assert info["frames_tail"] == J(frames[-3:]), info["frames_tail"]


@pytest.mark.parametrize("installed", [1, 2, "yes", False])
def test_cra_gate_the_barrier_must_be_installed_exactly_true(installed):
    c = base()
    _no(c.gate(c.rec(barrier={"installed": installed, "refusals": []})), "barrier_not_installed")


def test_cra_gate_a_barrier_refusal_detail_is_the_first_300_characters():
    c = base()
    refusals = [{"event": "open", "detail": "x" * 400}]
    info = _no(c.gate(c.rec(barrier={"installed": True, "refusals": refusals})), "barrier_refusal")
    assert info["why"] == "barrier_refusal: " + json.dumps(refusals)[:300], info["why"]


@pytest.mark.parametrize("imported", [0, True, None, "no"])
def test_cra_gate_imported_must_be_exactly_false(imported):
    c = base()
    _no(c.gate(c.rec(imported=imported)), "imported_clean")


def test_cra_gate_frames_must_be_a_non_empty_list_of_records():
    c = base()
    for frames in ([], [1], [c.frame(), "x"]):
        _no(c.gate(c.rec(frames)), "frames_missing")
    rec = c.rec()
    rec["exception"]["frames"] = tuple(rec["exception"]["frames"])
    _no(c.gate(rec), "frames_missing")


@pytest.mark.parametrize("module", ["abc.mod", "pkg.mod", "builtins_x"])
def test_cra_gate_a_non_builtins_syntax_error_class_takes_the_frame_path(module):
    c = base()
    ok, info = c.gate(c.rec(module=module, qual="SyntaxError"), names=(f"{module}.SyntaxError",))
    assert ok is True and info["exception"] == f"{module}.SyntaxError", info


@pytest.mark.parametrize("rel", ["research/s1/s1_a.py", "research/s1/s1_z.py"])
def test_cra_gate_the_innermost_frame_must_be_the_target(rel):
    c = base()
    info = _no(c.gate(c.rec([c.outer(), c.frame(), c.frame(rel=rel, co_flags=3, co_qualname="g")])),
               "innermost_not_target")
    assert info["why"] == f"innermost_not_target: {rel} g", info["why"]      # the frame's rel, not its filename
    info = _no(c.gate(c.rec([c.outer(), c.frame(), c.frame(rel=None, filename="C:/lib/x.py", co_qualname="g",
                                                          co_flags=3)])), "innermost_not_target")
    assert info["why"] == "innermost_not_target: C:/lib/x.py g", info["why"]  # no rel: the filename


@pytest.mark.parametrize("rel", ["research/s1/s1_a.py", "research/s1/s1_z.py"])
def test_cra_gate_no_dependency_frame_after_the_first_target_frame(rel):
    c = base()
    _no(c.gate(c.rec([c.frame(), c.frame(rel=rel, co_flags=3), c.frame()])), "dependency_frame")


@pytest.mark.parametrize("fsha", ["0" * 64, "f" * 64])
def test_cra_gate_the_innermost_file_must_be_the_mutated_source(fsha):
    c = base()
    _no(c.gate(c.rec([c.outer(), c.frame(file_sha256=fsha)])), "file_sha_mismatch")


@pytest.mark.parametrize("flags", [False, True, "x", None, 1.0, 1, 2, 3, 0x23])
def test_cra_gate_an_optimized_or_new_locals_frame_is_never_module_code(flags):
    c = base()
    _no(c.gate(c.rec([c.outer(), c.frame(co_flags=flags)])), "context_mismatch")


def test_cra_gate_other_code_flags_do_not_matter():
    """A module compiled with `from __future__ import annotations` carries CO_FUTURE_ANNOTATIONS; only bits 0x3
    (CO_OPTIMIZED | CO_NEWLOCALS) mark a function frame."""
    c = base()
    for flags in (0x1000000, 0x4, 0x8, 0x40):
        ok, info = c.gate(c.rec([c.outer(), c.frame(co_flags=flags)]))
        assert ok is True, (flags, info)


@pytest.mark.parametrize("kw", [{"co_name": "f"}, {"co_name": "<lambda>"}, {"co_qualname": "f"},
                                {"co_qualname": "<lambda>"}])
def test_cra_gate_a_module_site_needs_a_module_frame(kw):
    c = base()
    _no(c.gate(c.rec([c.outer(), c.frame(**kw)])), "context_mismatch")


NESTED = "class Outer:\n    class Mid:\n        class Inner:\n            X = (1,) + (2,)\n"


def nested():
    ln = NESTED.split("\n")[3]
    return GCase(NESTED, 4, ln.index("+"), expr_col=ln.index("(1,)"))


def _cls(c, **kw):
    f = {"co_name": "Inner", "co_qualname": "Outer.Mid.Inner", "co_firstlineno": 3}
    f.update(kw)
    return c.rec([c.outer(), c.frame(**f)])


def test_cra_gate_a_nested_class_body_frame_passes():
    c = nested()
    ok, info = c.gate(_cls(c))
    assert ok is True and info["context"] == {"kind": "class", "qualname": "Outer.Mid.Inner", "firstlineno": 3}, info


@pytest.mark.parametrize("kw", [
    {"co_qualname": "Outer.Mid.Aaa"}, {"co_qualname": "Outer.Mid.Zzz"}, {"co_qualname": "Inner"},
    {"co_name": "Aaa"}, {"co_name": "Zzz"}, {"co_name": "Outer"}, {"co_name": "Mid"},
    {"co_firstlineno": 2}, {"co_firstlineno": 4},
    {"co_qualname": "Outer.Mid.Other", "co_name": "Other"},     # names wrong, first line right
    {"co_name": "Other", "co_firstlineno": 4},
])
def test_cra_gate_a_class_body_frame_must_match_qualname_name_and_first_line(kw):
    c = nested()
    _no(c.gate(_cls(c, **kw)), "context_mismatch")


def test_cra_gate_a_class_body_far_down_the_file_passes():
    pre = "\n" * 300 + "class Kls:\n    X = (1,) + (2,)\n"
    ln = "    X = (1,) + (2,)"
    c = GCase(pre, 302, ln.index("+"), expr_col=ln.index("(1,)"))
    ok, info = c.gate(c.rec([c.outer(), c.frame(co_name="Kls", co_qualname="Kls", co_firstlineno=301)]))
    assert ok is True, info
    _no(c.gate(c.rec([c.outer(), c.frame(co_name="Kls", co_qualname="Kls", co_firstlineno=302)])), "context_mismatch")


@pytest.mark.parametrize("pre,ln", [
    ("def f():\n    return (1,) + (2,)\n", "    return (1,) + (2,)"),        # runtime (a def body)
    ("X = tuple(a + (1,) for a in ((2,),))\n", "X = tuple(a + (1,) for a in ((2,),))"),   # a generator frame
])
def test_cra_gate_a_runtime_or_generator_site_never_passes_as_module_or_class_code(pre, ln):
    line = pre.split("\n").index(ln) + 1
    c = GCase(pre, line, ln.index("+"), expr_col=ln.index("+") - 2)
    _no(c.gate(c.rec([c.outer(), c.frame()])), "context_mismatch")
    _no(c.gate(c.rec([c.outer(), c.frame(co_name="f", co_qualname="f")])), "context_mismatch")


def _pos(c, pos, **kw):
    return c.gate(c.rec([c.outer(), c.frame(position=pos, **kw)]))


def test_cra_gate_the_position_must_be_four_ints_that_agree():
    c = base()
    p = c.pos
    for pos in (None, p[:3], p + [1], [p[0], p[1], float(p[2]), p[3]], "x"):
        _no(_pos(c, pos), "position_invalid")
    for agree in (False, 1, 2, None, "yes"):
        _no(_pos(c, list(p), positions_agree=agree), "position_invalid")


def test_cra_gate_position_lines_must_be_ordered_and_inside_the_file():
    c = base()
    p = c.pos
    for pos in ([0, 4, p[2], p[3]], [4, 3, p[2], p[3]], [4, 9, p[2], p[3]]):
        info = _no(_pos(c, pos), "position_invalid")
        assert "lines" in info["why"], info


def test_cra_gate_position_columns_must_be_valid_and_non_empty():
    c = base()
    p = c.pos
    for pos in ([4, 4, 400, p[3]], [4, 4, p[2], 400], [4, 4, c.col, c.col], [4, 4, c.col + 1, c.col]):
        info = _no(_pos(c, pos), "position_invalid")
        assert "columns" in info["why"], info


def test_cra_gate_a_mutation_on_line_one_and_a_multi_line_frame_pass():
    one = GCase("X = (1,) + (2,)\n", 1, 9, expr_col=4)
    ok, info = one.gate()
    assert ok is True, info
    pre = "X = ((1,) +\n     (2,))\n"
    multi = GCase(pre, 1, 10)
    multi.pos = [1, 2, 5, 9]
    ok, info = multi.gate()
    assert ok is True and info["frame_span"] == [[1, 5], [2, 9]], info


def test_cra_gate_an_unlocalized_change_is_refused_with_the_localize_code():
    c = base()
    info = _no(c.gate(pre=c.post), "unchanged")
    assert info["why"] == "unchanged: unchanged: no mutation installed", info["why"]


@pytest.mark.parametrize("span", ["adjacent_after", "after", "adjacent_before", "before"])
def test_cra_gate_the_frame_span_must_overlap_the_mutated_span(span):
    c = base()
    m, w, a = c.col, c.width, c.pos[2]
    c0, c1 = {"adjacent_after": (m + 1, w), "after": (m + 2, w), "adjacent_before": (a, m),
              "before": (a, m - 1)}[span]
    _no(_pos(c, [4, 4, c0, c1]), "no_overlap")


# ====================================================================== _names_origins_veto (direct)
def _veto(names, origins, start=(4, 0), end=(4, 1), exc="TypeError"):
    info = {"exception": exc}
    return _fn("_names_origins_veto")(info, list(names), J(origins), MOD, list(start), list(end)), info


def _o(line=4, **kw):
    o = {"nodeid": "t.py", "file": MOD, "line": line, "e_name": "TypeError"}
    o.update(kw)
    return o


def test_cra_veto_a_matching_origin_passes():
    got, info = _veto(["TypeError"], [_o()])
    assert got is None and info["rendered_origins"] == [[MOD, 4]], info


@pytest.mark.parametrize("names", [["ZeroDivisionError"], ["AError"], ["TypeError", "ZError"]])
def test_cra_veto_every_collection_error_names_the_probe_class(names):
    got, _ = _veto(names, [_o() for _ in names])
    assert got is not None and got[0] == "collection_errors_inconsistent", got


@pytest.mark.parametrize("names,n", [(["TypeError"], 2), (["TypeError", "TypeError"], 1)])
def test_cra_veto_one_origin_per_collection_error(names, n):
    got, _ = _veto(names, [_o() for _ in range(n)])
    assert got == ("rendered_veto", f"{n} parsed origins for {len(names)} collection errors"), got


def test_cra_veto_origins_must_be_a_list():
    for origins in (None, ({"nodeid": "t.py", "file": MOD, "line": 4, "e_name": "TypeError"},), "x"):
        info = {"exception": "TypeError"}
        got = _fn("_names_origins_veto")(info, ["TypeError"], origins, MOD, [4, 0], [4, 1])
        assert got == ("rendered_veto", "None parsed origins for 1 collection errors"), got


@pytest.mark.parametrize("o", [
    _o(file="research/s1/s1_z.py"), _o(file="research/s1/s1_a.py"), _o(line="4"), _o(line=4.0), _o(line=3),
    _o(line=5), _o(e_name="ZError"), _o(e_name="AError"),
])
def test_cra_veto_each_origin_is_the_target_span_with_the_probe_class(o):
    got, _ = _veto(["TypeError"], [o])
    assert got is not None and got[0] == "rendered_veto", got


@pytest.mark.parametrize("line", [3, 4, 5])
def test_cra_veto_a_multi_line_span_admits_every_line_inside_it(line):
    got, _ = _veto(["TypeError"], [_o(line=line)], start=(3, 0), end=(5, 1))
    assert got is None, got
    for out in (2, 6):
        got, _ = _veto(["TypeError"], [_o(line=out)], start=(3, 0), end=(5, 1))
        assert got is not None and got[0] == "rendered_veto", got


# ====================================================================== r12 path helpers
@pytest.mark.parametrize("path,ok", [
    ("C:\\a\\b", True), ("C:\\ab\\c.py", True), ("C:\\a\\\\b", False), ("C:\\a\\.\\b", False), ("C:\\a\\..\\b", False),
    ("C:\\a.\\b", False), ("C:\\a \\b", False), ("C:\\a\\b.", False),
])
def test_cra_well_formed_windows_paths(path, ok):
    assert _fn("_well_formed")(path) is ok


class _StrLike:
    def rstrip(self, chars=None):
        return "C:\\root"

    def __str__(self):
        return "C:\\root"


def test_cra_same_file_only_str_root_and_module_rel():
    sf = _fn("_same_file")
    good = "C:\\root\\research\\s1\\s1_x.py"
    assert sf(good, "C:\\root", MOD) is True
    assert sf(good, _StrLike(), MOD) is False
    assert sf(good, "C:\\root", Path(MOD)) is False
    assert sf("C:\\root", "C:\\root", "") is False
    assert sf("C:\\root\\s1_x.py", "C:\\root", "research/../s1_x.py") is False
    assert sf("C:\\root\\research\\s1_x.py", "C:\\root", "research//s1_x.py") is False


def test_cra_same_file_never_raises_and_fails_closed(monkeypatch):
    drv = _drv()

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(drv, "_well_formed", boom)
    assert drv._same_file("C:\\root\\research\\s1\\s1_x.py", "C:\\root", MOD) is False


def test_cra_job_copy_root_names_exactly_the_job_under_a_jobs_dir():
    jcr = _fn("job_copy_root")
    a, b = "a" * 32, "b" * 32
    assert jcr(Path(f"C:/s/jobs/{b}"), b) is not None
    assert jcr(Path(f"C:/s/jobs/{a}"), b) is None
    assert jcr(Path(f"C:/s/jobs/{b}"), a) is None
    assert jcr(Path(f"C:/s/abc/{b}"), b) is None
    assert jcr(Path(f"C:/s/zzz/{b}"), b) is None
    assert jcr(None, b) is None


# ====================================================================== _probe_file_problem
@pytest.fixture
def probe_copy(tmp_path):
    root = tmp_path / "m"
    f = root / Path(MOD)
    f.parent.mkdir(parents=True)
    f.write_bytes(b"X = 1\n")
    rroot = os.path.realpath(root)
    return SimpleNamespace(root=root, rroot=rroot, file=f, filename=rroot + "\\" + MOD.replace("/", "\\"),
                           sha=sha(f), tmp=tmp_path)


def _pfp(pc, filename=None, copy_root=None, post_sha=None):
    return _fn("_probe_file_problem")(pc.filename if filename is None else filename,
                                      str(pc.root) if copy_root is None else copy_root, MOD,
                                      pc.sha if post_sha is None else post_sha)


def test_cra_probe_file_the_driver_copy_passes(probe_copy):
    assert _pfp(probe_copy) is None


def test_cra_probe_file_the_copy_root_must_be_a_passed_str(probe_copy):
    for root in (probe_copy.root, b"C:\\m"):
        got = _pfp(probe_copy, copy_root=root)
        assert got == "the driver's mutated copy root was not passed to the gate", got


def test_cra_probe_file_a_foreign_name_is_quoted_to_200_characters(probe_copy):
    fn = "C:\\" + "y" * 260
    got = _pfp(probe_copy, filename=fn)
    assert got == f"{fn[:200]!r} is not <{probe_copy.rroot}>\\{MOD}", got


def test_cra_probe_file_a_junction_on_its_path_is_refused(probe_copy):
    winapi = pytest.importorskip("_winapi")
    pc = probe_copy
    target = pc.tmp / "zz_real"
    (pc.root / "research").rename(target)
    winapi.CreateJunction(str(target), str(pc.root / "research"))
    try:
        got = _pfp(pc)
        assert got is not None and "junction" in got, got
    finally:
        os.rmdir(pc.root / "research")                              # the junction only, never its target


def test_cra_probe_file_must_be_a_regular_file(probe_copy):
    pc = probe_copy
    pc.file.unlink()
    pc.file.mkdir()
    assert _pfp(pc) == "not a regular file"


@pytest.mark.parametrize("h", ["0" * 64, "f" * 64])
def test_cra_probe_file_bytes_must_be_post_sha(probe_copy, h):
    assert _pfp(probe_copy, post_sha=h) == "the file's sha256 is not the mutated source's (post_sha)"


def test_cra_probe_file_never_raises(probe_copy, monkeypatch):
    drv = _drv()

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(drv, "_sha", boom)
    assert _pfp(probe_copy) == "unverifiable (RuntimeError)"


# ====================================================================== _syntax_coordinates
def _sc(ln, off, eln, eoff, post="abc\nxyz\n"):
    return _fn("_syntax_coordinates")(SimpleNamespace(lineno=ln, offset=off, end_lineno=eln, end_offset=eoff), post)


@pytest.mark.parametrize("eoff", [0, -1])
def test_cra_syntax_coordinates_offset_may_be_one_past_the_line_end(eoff):
    assert _sc(1, 4, 1, eoff) == ((3, 4), None)           # width 3 (odd): offset width + 1 is a column
    assert _sc(1, 2, 1, eoff) == ((1, 2), None)


def test_cra_syntax_coordinates_offset_beyond_one_past_the_end_is_refused():
    for off in (5, 6, 7):
        got = _sc(1, off, 1, 0)
        assert got[0] is None and "is not a 1-based column" in got[1], got
    got = _sc(1, 6, 1, 0, post="abcd\n")
    assert got[0] is None, got


@pytest.mark.parametrize("eln", [1.0, 2, 0, None, True])
def test_cra_syntax_coordinates_the_end_must_be_on_the_same_line(eln):
    got = _sc(1, 2, eln, 3)
    assert got[0] is None and "is not on line 1" in got[1], got


def test_cra_syntax_coordinates_a_column_range():
    assert _sc(2, 1, 2, 3) == ((0, 2), None)
