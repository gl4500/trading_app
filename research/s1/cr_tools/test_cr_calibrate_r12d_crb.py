"""Task 15c-P3 round 12 A+D, scoped Cosmic Ray triage agent B: tests for cr_calibrate.py survivors in lines 1181-3791
(_syntax_gate .. main). TESTS ONLY: synthetic data under pytest tmp_path, no network, no write outside tmp_path, no
real registry, no Cosmic Ray, no S1 module and no sha pin on the driver's bytes.

Each test pins a behaviour the driver's contract states (fail closed, never raise; the reason the owning check names;
the reviewed CLI shape) and is named test_crb_<area>_... . Unit tests call the private helpers directly with synthetic
records; where a helper's collaborators would need a whole campaign, they are replaced with monkeypatch for that one
test (the replaced names are listed in the test) so the check under test is the only thing that decides."""
import ast
import hashlib
import inspect
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import cr_coord
import cr_guard
import cr_reconcile
import cr_timeout_policy as tp
from test_cr_calibrate import _drv, _no_real_registry, _run, factory, sha, toy  # noqa: F401 (autouse fixture)
from test_cr_calibrate_p2 import GENUINE, MOD_REL, collection_error, item
from test_cr_calibrate_r12 import (FILE_LINE, REAL_COPY, REAL_MOD, SMOD, SNIP_LINE, Case, _r0, _ro, _swap,
                                   real_case, small)
from test_s1_a3_cr_completion import CLEAN_SURV, UNCERTAIN_SURV

CANON = "label:error/error:collection"
GO = "GO-CRB-TOY"


def _d():
    return _drv()


def _refusal():
    return (cr_coord.CoordError, _d().HarnessRefused)


def _gate(c, **kw):
    """The driver's gate on Case ``c`` with any argument overridden (start / end / post_text may be anything)."""
    args = dict(module_rel=c.module_rel, pre_text=c.pre, post_text=c.post, post_sha=c.post_sha, start=c.start,
                end=c.end, collect_names=[c.cls], rendered_origins=c.origins(1), copy_root=str(c.root))
    rec = kw.pop("rec", None)
    args.update(kw)
    return _d().gate(rec if rec is not None else c.rec(), **args)


# ===================================================================================== signatures (keyword-only)
KWONLY = [("_syntax_gate", "module_rel"), ("rendered_origin", "cap"), ("session", "clock"), ("_check_stage", "work_root"),
          ("_stage2_current", "work_root"), ("_check_stage2", "work_root"), ("_check_order", "coord"),
          ("preview_policy_halt_retention", "go_ref"), ("retain_policy_halt", "go_ref"),
          ("_predecessor_acceptance", "work_root")]


@pytest.mark.parametrize("name,first", KWONLY, ids=[k[0] for k in KWONLY])
def test_crb_sig_bindings_after_the_positional_head_are_keyword_only(name, first):
    """Hashes, roots and tables are never bound by position: every parameter from ``first`` on is keyword-only."""
    params = list(inspect.signature(getattr(_d(), name)).parameters.values())
    i = [p.name for p in params].index(first)
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in params[i:]), name
    assert all(p.kind is not inspect.Parameter.KEYWORD_ONLY for p in params[:i]), name


def test_crb_sig_session_test_only_switches_default_off():
    ps = inspect.signature(_d().session).parameters
    assert ps["_test_harness_anywhere"].default is False and ps["_test_allow_git_src_root"].default is False


# ======================================================================================== _syntax_gate (r12 rule A)
@pytest.mark.parametrize("bad", [None, ["x"], {}, []], ids=["none", "nonint", "dict", "empty"])
def test_crb_syntax_gate_a_malformed_span_is_span_invalid_never_a_raise(tmp_path, bad):
    c = small(tmp_path, "A = 1\n\n\ndef f(a, *, b=1):\n    return a\n", 4, 9, "*", "-")
    ok, info = _gate(c, start=bad, end=bad)
    assert ok is False and info["why"].startswith("span_invalid"), info


def test_crb_syntax_gate_a_target_frame_is_found_by_value(tmp_path):
    c = real_case(tmp_path)
    rel = "".join(list(REAL_MOD))                       # an equal, separately built str (as a parsed record has)
    frames = [{"rel": None, "co_name": "import_module"}, {"rel": rel, "co_name": "<module>"}]
    ok, info = _gate(c, rec=c.rec(frames=frames))
    assert ok is False and info["why"].startswith("syntax_target_frame"), info


def test_crb_syntax_gate_the_record_module_rel_must_be_equal(tmp_path):
    c = real_case(tmp_path)
    ok, info = _gate(c, rec=c.rec(module_rel="research/s1/zz.py"))          # sorts after the target
    assert ok is False and info["why"].startswith("syntax_filename"), info
    long = "research/s1/" + "a" * 150 + ".py"
    ok, info = _gate(c, rec=c.rec(module_rel=long))
    assert info["why"] == f"syntax_filename: record module_rel {long[:100]!r} is not {REAL_MOD}", info


def test_crb_syntax_gate_a_non_text_post_source_is_syntax_post_other(tmp_path):
    c = real_case(tmp_path)
    ok, info = _gate(c, post_text=None)
    assert ok is False and info["why"] == "syntax_post_other: the mutated source raised TypeError, not SyntaxError"


def test_crb_syntax_gate_the_line_rule_is_the_closed_span_and_its_owner_refuses(tmp_path):
    c = small(tmp_path, "A = 1\n\n\ndef f(a, *, b=1):\n    return a\n", 4, 9, "*", "-")
    ok, info = _gate(c, start=[5, 0], end=[5, 1])                          # error line 4 before the span
    assert ok is False and info["why"].startswith("syntax_line_outside_span"), info
    ok, info = _gate(c, start=[3, 0], end=[5, 1])                          # 3 <= 4 <= 5: localize owns the refusal
    assert ok is False and info["why"].startswith("span_invalid"), info


def test_crb_syntax_gate_error_columns_after_the_mutated_span_never_overlap(tmp_path):
    adj = small(tmp_path / "adj", "x = f(1)+2\n", 1, 8, "+", " ")           # error [9, 10) right after [8, 9)
    ok, info = _gate(adj)
    assert info["why"] == "syntax_no_overlap: error 1:[9,10) vs mutation [[1, 8], [1, 9]]", info
    before = small(tmp_path / "before", "x = 1+2\n", 1, 5, "+", "=")         # error [4, 5) right before [5, 6)
    ok, info = _gate(before)
    assert ok is False and info["why"] == "syntax_no_overlap: error 1:[4,5) vs mutation [[1, 5], [1, 6]]", info
    far = small(tmp_path / "far", "x = f(1)+ 2\n", 1, 8, "+", " ")          # error [10, 11) after [8, 9)
    ok, info = _gate(far)
    assert ok is False and info["why"] == "syntax_no_overlap: error 1:[10,11) vs mutation [[1, 8], [1, 9]]", info


def test_crb_syntax_gate_the_passing_reasons_name_the_recomputed_columns(tmp_path):
    c = real_case(tmp_path)
    origins = [dict(_ro(_r0())[1], nodeid="t0")]
    ok, info = _gate(c, rendered_origins=origins)
    assert ok is True, info
    assert info["reasons"][3] == "recomputed 758:[75,76) inside the span and overlapping the mutated span"


# ====================================================================================== _syntax_origin (rendering)
def _syn(head=("research\\s1\\s1_tests\\test_x.py:3: in <module>", "    import s1_trial"), *, src=None, fl=None,
         snip=None, caret="E           ^", final="E   SyntaxError: msg", pre=()):
    lines = list(pre) + list(head)
    if src is not None:
        lines[-1] = src
    lines += [fl if fl is not None else f'E     File "{REAL_COPY}\\research\\s1\\s1_trial.py", line 758',
              snip if snip is not None else "E       def invalidate_current(out, -, clock=None) -> None:"]
    if caret is not None:
        lines.append(caret)
    lines.append(final)
    return "\n".join(lines)


def test_crb_syntax_origin_a_location_sorting_after_the_target_is_not_the_target():
    ok, o = _ro(_syn(("research\\s1\\zz\\test_y.py:3: in <module>", "    import s1_trial")))
    assert ok is True and o["file"] == REAL_MOD, o


def test_crb_syntax_origin_the_block_follows_the_innermost_location_at_any_index():
    ok, o = _ro("\n" + _syn())                                  # a leading empty line: the location at index 1
    assert ok is True and o["line"] == 758, o


def test_crb_syntax_origin_an_e_line_in_the_source_line_position_is_named():
    ok, o = _ro(_syn(src="E   NameError: x"))                   # the location at 0, its source line an E line
    assert o["why"] == "syntax_production: an E line before the syntax block (line 2)", o
    two = ("research\\s1\\s1_tests\\test_x.py:1: in <module>", "    import y",
           "research\\s1\\y.py:2: in <module>", "    import s1_trial")
    ok, o = _ro(_syn(two, src="E   NameError: x"))             # the innermost location at index 2
    assert o["why"] == "syntax_production: an E line before the syntax block (line 4)", o
    ok, o = _ro(_syn(pre=("a", "b", "c", "E   NameError: one", "E   NameError: two")))
    assert o["why"] == "syntax_production: an E line before the syntax block (line 4)", o


def test_crb_syntax_origin_refusal_details_are_cut_at_their_fixed_widths():
    src = "x" * 200
    assert _ro(_syn(src=src))[1]["why"] == f"syntax_production: not the location's source line: {src[:120]!r}"
    fl = 'E     File "' + "y" * 250
    assert _ro(_syn(fl=fl))[1]["why"] == "syntax_file_malformed: " + fl[:200]
    snip = 'E       File "' + "z" * 200
    assert _ro(_syn(snip=snip))[1]["why"] == f"syntax_production: not an admitted snippet line: {snip[:120]!r}"
    caret = "E       ^" + "x" * 200
    assert _ro(_syn(caret=caret))[1]["why"] == f"syntax_production: not a caret line: {caret[:120]!r}"
    final = "E    SyntaxError: " + "m" * 200
    assert _ro(_syn(final=final))[1]["why"] == \
        f"syntax_production: the last line is not 'E   <syntax class>: msg': {final[:120]!r}"
    path = "C:\\" + "p" * 250 + "\\x.py"
    assert _ro(_syn(fl=f'E     File "{path}", line 758'))[1]["why"] == \
        f"syntax_file_not_target: {path[:200]} is not <{REAL_COPY}>\\{REAL_MOD}"


def test_crb_syntax_origin_a_multi_line_span_admits_a_line_strictly_inside():
    ok, o = _ro(_r0(), start=[757, 0], end=[759, 0])
    assert ok is True and o["line"] == 758, o


# ========================================================================================== rendered_origin (veto)
def _trace(line=4, *, cls="TypeError", locs=None, extra_e=(), pre=()):
    """A short-style longrepr: the test module, then ``locs`` (default the target at ``line``), then E lines."""
    locs = locs if locs is not None else [("research\\s1\\s1_x.py", line)]
    s = list(pre) + ["research\\s1\\s1_tests\\test_x.py:1: in <module>", "    import s1_x"]
    for f, n in locs:
        s += [f"{f}:{n}: in <module>", "    X = 1"]
    return "\n".join(s + list(extra_e) + [f"E   {cls}: x"])


def _rov(text, line=4, **kw):
    kw.setdefault("start", [line, 0])
    kw.setdefault("end", [line, 1])
    return _ro(text, module_rel=SMOD, **kw)


@pytest.mark.parametrize("bad", [None, [], {}, ["x"]], ids=["none", "empty", "dict", "nonint"])
def test_crb_rendered_origin_a_malformed_span_is_span_invalid(bad):
    ok, o = _rov(_trace(), start=bad, end=bad)
    assert ok is False and o["why"].startswith("span_invalid"), o


def test_crb_rendered_origin_the_cap_must_be_a_positive_int_and_strictly_above_the_length():
    t = _trace()
    for cap in (1.5, "x", 0, -5):
        ok, o = _rov(t, cap=cap)
        assert o["why"] == "truncated: the guard's longrepr cap is not derivable", (cap, o)
    for cap in (1, 10):
        ok, o = _rov(t, cap=cap)
        assert o["why"] == f"truncated: {len(t)} characters >= the guard's cap {cap}: a later frame may be lost", o
    ok, o = _rov(t, cap=len(t) + 1)
    assert ok is True, o


def test_crb_rendered_origin_whitespace_is_judged_at_the_start_of_a_line():
    t = "\n".join(["research\\s1\\s1_tests\\test_x.py:1: in <module> ", "    import s1_x",
                   "research\\s1\\s1_x.py:4: in <module> ", "    X = 1", "E   TypeError: x"])
    ok, o = _rov(t)
    assert ok is True and o["frames"] == [["research/s1/s1_tests/test_x.py", 1], [SMOD, 4]], o


def test_crb_rendered_origin_an_e_line_right_after_the_location_counts():
    t = "\n".join(["research\\s1\\s1_tests\\test_x.py:1: in <module>", "    import s1_x",
                   "research\\s1\\s1_x.py:4: in <module>", "E   TypeError: x"])
    ok, o = _rov(t)
    assert ok is True and o["e_name"] == "TypeError", o


def test_crb_rendered_origin_a_line_before_the_span_is_outside_it():
    ok, o = _rov(_trace(3), 4)
    assert o["why"] == "line_outside_span: research/s1/s1_x.py:3 vs span lines 4-4", o


def test_crb_rendered_origin_e_lines_are_never_location_lines():
    ok, o = _rov(_trace(extra_e=["E   a.py:3: Bar"]))
    assert ok is True and o["e_name"] == "TypeError", o


def test_crb_rendered_origin_unparseable_location_lines_keep_scanning_and_name_the_first():
    bad1 = "research\\s1\\" + "q" * 150 + ".py:x: in <module>"
    t = "\n".join([bad1, "    s", "research\\s1\\zz.py:y: in <module>", "    s", "research\\s1\\s1_x.py:4: in <module>",
                   "    X = 1", "E   TypeError: x"])
    ok, o = _rov(t)
    assert o["why"] == "unparseable_location: " + bad1[:120], o
    assert o["frames"] == [[SMOD, 4]], o


def test_crb_rendered_origin_two_location_formats_are_ambiguous():
    t = _trace(pre=["research\\s1\\s1_y.py:3: ValueError"])
    ok, o = _rov(t)
    assert o["why"] == "ambiguous_format: both 'path:N: in <name>' and 'path:N: Name' location lines", o


def test_crb_rendered_origin_e_names_come_only_from_after_the_innermost_location():
    t = "\n".join(["x", "y", "E   NameError: n", "research\\s1\\s1_x.py:4: in <module>", "    X = 1"])
    ok, o = _rov(t)
    assert o["why"] == "e_line_missing: no E line after the innermost location", o


def test_crb_rendered_origin_the_last_e_line_names_the_class():
    ok, o = _rov(_trace(extra_e=["E   ValueError: a"]))
    assert ok is True and o["e_name"] == "TypeError", o
    ok, o = _rov(_trace(extra_e=["E   SyntaxError: a"]))                  # a non-syntax last line: the frame rule
    assert ok is True and o["e_name"] == "TypeError" and o["file"] == SMOD, o


def test_crb_rendered_origin_an_innermost_file_sorting_after_the_target_is_not_the_target():
    ok, o = _rov(_trace(locs=[("research\\s1\\zz.py", 4)]))
    assert o == {"file": "research/s1/zz.py", "line": 4, "frames": [["research/s1/s1_tests/test_x.py", 1],
                                                                     ["research/s1/zz.py", 4]],
                 "e_name": "TypeError", "why": "innermost_not_target: research/s1/zz.py:4"}, o


def test_crb_rendered_origin_line_numbers_compare_by_value_over_a_closed_span():
    ok, o = _rov(_trace(300), 300)
    assert ok is True and o["line"] == 300, o
    ok, o = _rov(_trace(4), start=[3, 0], end=[5, 0])
    assert ok is True, o


def test_crb_rendered_origin_dependencies_are_checked_from_the_first_target_frame():
    locs = [("research\\s1\\zz.py", 9), ("research\\s1\\s1_x.py", 4)]
    ok, o = _rov(_trace(locs=locs))
    assert ok is True, o
    for dep in ("research\\s1\\a.py", "research\\s1\\zz.py"):
        locs = [("research\\s1\\s1_x.py", 4), (dep, 2), ("research\\s1\\s1_x.py", 4)]
        ok, o = _rov(_trace(locs=locs))
        assert o["why"] == "dependency_after_target: another file after the first target frame", (dep, o)


# ===================================================================================================== qualify
class Q:
    """A qualifying job dir <tmp>/s/jobs/j05 (guard.json, attempt-<a>/nodes.json, classification.json) and its
    real_exec-shaped result; ``run`` calls qualify with the reviewed guard bound."""

    def __init__(self, tmp_path, monkeypatch, *, attempt="5" * 32, result_edit=None, **kw):
        monkeypatch.setattr(_d(), "cr_guard", cr_guard)
        monkeypatch.setattr(_d(), "cr_reconcile", cr_reconcile)
        self.jd = tmp_path / "s" / "jobs" / "j05"
        self.jd.mkdir(parents=True)
        self.att = attempt
        self.result = collection_error(self.jd, "j05", attempt=attempt, **kw)
        if result_edit:
            result_edit(self.result)
        self.item = item("j05", start=(4, 19), end=(4, 20))

    def rd(self, name):
        return json.loads((self.jd / name).read_text(encoding="utf-8"))

    def wr(self, name, obj):
        (self.jd / name).write_text(obj if isinstance(obj, str) else json.dumps(obj), encoding="utf-8")

    def rebind_nodes(self):
        """After a nodes.json edit: the sidecar binds the new bytes, the classification the new sidecar."""
        g = self.rd("guard.json")
        g["nodes_record_sha256"] = sha(self.jd / f"attempt-{self.att}" / "nodes.json")
        self.wr("guard.json", g)
        self.rebind_guard()

    def rebind_guard(self):
        c = self.rd("classification.json")
        c["items"][0]["sidecar_sha256"] = sha(self.jd / "guard.json")
        self.wr("classification.json", c)

    def run(self):
        return _d().qualify(self.item, self.result, self.jd, "s1_x")


def test_crb_qualify_the_baseline_job_qualifies(tmp_path, monkeypatch):
    why, facts = Q(tmp_path, monkeypatch).run()
    assert why is None and facts["attempt"] == "5" * 32, (why, facts)


@pytest.mark.parametrize("edit", [lambda r: r.update(exec_status="bad"), lambda r: r.pop("label"),
                                  lambda r: r.update(cleanup_verified=False)], ids=["exec", "missing", "cleanup"])
def test_crb_qualify_only_the_canonical_reason_qualifies(tmp_path, monkeypatch, edit):
    q = Q(tmp_path, monkeypatch, result_edit=edit)
    pc = _d().policy_check(q.result)
    assert pc is not None and pc != CANON
    why, _ = q.run()
    assert why == f"reason {pc} is not {CANON}", why


def test_crb_qualify_a_falsy_non_false_raw_timeout_does_not_qualify(tmp_path, monkeypatch):
    why, _ = Q(tmp_path, monkeypatch, raw_edit=lambda r: r.update(cr_timeout=0)).run()
    assert why == "raw: no raw CR record or a raw timeout", why


@pytest.mark.parametrize("content,exc", [(None, "FileNotFoundError"), ("{", "JSONDecodeError")])
def test_crb_qualify_a_missing_or_malformed_sidecar_is_named(tmp_path, monkeypatch, content, exc):
    q = Q(tmp_path, monkeypatch)
    if content is None:
        (q.jd / "guard.json").unlink()
    else:
        q.wr("guard.json", content)
    why, _ = q.run()
    assert why == f"guard.json: missing or malformed ({exc})", why


@pytest.mark.parametrize("content", ["[]", json.dumps({"schema": "a3-t15a-guard/0"}),
                                     json.dumps({"schema": "a3-t15a-guard/2"})])
def test_crb_qualify_a_sidecar_that_is_not_a_guard_record_does_not_qualify(tmp_path, monkeypatch, content):
    q = Q(tmp_path, monkeypatch)
    q.wr("guard.json", content)
    assert q.run()[0] == "guard.json: not a guard sidecar"


def _guard_case(tmp_path, monkeypatch, **fields):
    q = Q(tmp_path, monkeypatch, guard_edit=lambda g: g.update(fields))
    return q.run()[0]


@pytest.mark.parametrize("fields,prefix", [
    ({"job_id": "j04"}, "job_id:"), ({"job_id": "j06"}, "job_id:"),
    ({"cleanup": {"verified": 1}}, "cleanup:"),
    ({"guard_sha256": "0" * 64}, "guard_sha256:"), ({"guard_sha256": "f" * 64}, "guard_sha256:"),
    ({"nodes_record_sha256": "0" * 64}, "nodes_record_sha256:"),
    ({"nodes_record_sha256": "f" * 64}, "nodes_record_sha256:"),
    ({"rc": 1}, "exitstatus:"), ({"rc": 3}, "exitstatus:"),
], ids=["job_lo", "job_hi", "cleanup_1", "gsha_lo", "gsha_hi", "nsha_lo", "nsha_hi", "rc1", "rc3"])
def test_crb_qualify_each_sidecar_binding_is_exact(tmp_path, monkeypatch, fields, prefix):
    why = _guard_case(tmp_path, monkeypatch, **fields)
    assert why is not None and why.startswith(prefix), why


@pytest.mark.parametrize("a", ["0" * 32, "f" * 32])
def test_crb_qualify_the_raw_attempt_must_be_the_sidecars(tmp_path, monkeypatch, a):
    why, _ = Q(tmp_path, monkeypatch, raw_edit=lambda r: r.update(guard_attempt=a)).run()
    assert why == f"guard_attempt: raw {a!r} is not the sidecar's attempt {'5' * 32!r}", why


@pytest.mark.parametrize("att", [5, "ABC"], ids=["int", "not_hex"])
def test_crb_qualify_the_attempt_id_must_be_32_hex(tmp_path, monkeypatch, att):
    why, _ = Q(tmp_path, monkeypatch, attempt=att).run()
    assert why == "attempt: not exactly one attempt dir bound to the sidecar's attempt", why


@pytest.mark.parametrize("extra", ["attempt-0", "attempt-zz"])
def test_crb_qualify_exactly_one_attempt_dir(tmp_path, monkeypatch, extra):
    q = Q(tmp_path, monkeypatch)
    (q.jd / extra).mkdir()
    assert q.run()[0] == "attempt: not exactly one attempt dir bound to the sidecar's attempt"


@pytest.mark.parametrize("name", ["attempt-zzz", "attempt-000"])
def test_crb_qualify_the_sidecar_attempt_dir_must_be_the_attempt(tmp_path, monkeypatch, name):
    q = Q(tmp_path, monkeypatch)
    g = q.rd("guard.json")
    g["attempt_dir"] = str(q.jd / name)
    q.wr("guard.json", g)
    q.rebind_guard()
    assert q.run()[0] == "attempt: not exactly one attempt dir bound to the sidecar's attempt"


def _nodes_case(tmp_path, monkeypatch, text):
    q = Q(tmp_path, monkeypatch)
    (q.jd / f"attempt-{q.att}" / "nodes.json").write_text(text, encoding="utf-8")
    q.rebind_nodes()
    return q.run()[0]


def test_crb_qualify_a_bound_but_malformed_nodes_record(tmp_path, monkeypatch):
    assert _nodes_case(tmp_path / "a", monkeypatch, "{") == "nodes: nodes.json malformed"
    assert _nodes_case(tmp_path / "b", monkeypatch, "5") == "keys: nodes.json keys int"


def test_crb_qualify_a_missing_nodes_key_is_named(tmp_path, monkeypatch):
    why = Q(tmp_path, monkeypatch, nodes_edit=lambda n: n.pop("xfail")).run()[0]
    keys = sorted(["attempt", "call_exc", "collect_errors", "exitstatus", "imports", "internal_error", "phases",
                   "selected"])
    assert why == f"keys: nodes.json keys {keys}", why


@pytest.mark.parametrize("imports", [["s1_x"], {"s1_x": "done"}, {}], ids=["list", "finished", "untracked"])
def test_crb_qualify_the_target_must_never_have_finished_importing(tmp_path, monkeypatch, imports):
    why = Q(tmp_path, monkeypatch, nodes_edit=lambda n: n.update(imports=imports)).run()[0]
    assert why == "imports: the target finished importing (or was not tracked)", why


def test_crb_qualify_the_nodes_keys_are_exact(tmp_path, monkeypatch):
    q = Q(tmp_path, monkeypatch, nodes_edit=lambda n: n.update(extra=1))
    why = q.run()[0]
    keys = sorted(["attempt", "call_exc", "collect_errors", "exitstatus", "extra", "imports", "internal_error",
                   "phases", "selected", "xfail"])
    assert why == f"keys: nodes.json keys {keys}", why


@pytest.mark.parametrize("field,value,prefix", [
    ("attempt", "0" * 32, "attempt: nodes.json"), ("attempt", "f" * 32, "attempt: nodes.json"),
    ("selected", ["t"], "selected:"), ("selected", "x", "selected:"), ("selected", {}, "selected:"),
    ("phases", {"x": 1}, "phases:"), ("call_exc", {"x": 1}, "call_exc:"),
    ("xfail", ["x"], "xfail:"), ("xfail", "x", "xfail:"),
    ("internal_error", 0, "internal_error:"),
    ("exitstatus", 2.0, "exitstatus:"), ("exitstatus", 1, "exitstatus:"), ("exitstatus", 3, "exitstatus:"),
], ids=["att_lo", "att_hi", "sel_list", "sel_str", "sel_dict", "phases", "call", "xfail_list", "xfail_str",
        "internal_0", "exit_float", "exit_1", "exit_3"])
def test_crb_qualify_each_nodes_fact_is_exact(tmp_path, monkeypatch, field, value, prefix):
    why = Q(tmp_path, monkeypatch, nodes_edit=lambda n: n.update({field: value})).run()[0]
    assert why is not None and why.startswith(prefix), why


GOOD_LR = ("research\\s1\\s1_tests\\test_x.py:1: in <module>\n    import s1_x\nresearch\\s1\\s1_x.py:4: in <module>\n"
           "    X = 1\nE   TypeError: x")


@pytest.mark.parametrize("errs", [[], [5], [{"nodeid": 5, "longrepr": GOOD_LR}], [{"nodeid": "a", "longrepr": 5}]],
                         ids=["empty", "not_dict", "nodeid_int", "longrepr_int"])
def test_crb_qualify_no_or_malformed_collection_errors(tmp_path, monkeypatch, errs):
    why = Q(tmp_path, monkeypatch, errors=errs).run()[0]
    assert why == "collect_errors: none or malformed", why


def test_crb_qualify_the_sidecar_collection_errors_must_equal_the_nodes(tmp_path, monkeypatch):
    why = _guard_case(tmp_path, monkeypatch, collect_errors=[{"nodeid": "zz", "longrepr": "q"}])
    assert why == "collect_errors: the sidecar's differ from nodes.json", why
    q = Q(tmp_path / "longer", monkeypatch, guard_edit=lambda g: g.update(
        collect_errors=g["collect_errors"] + [{"nodeid": "z", "longrepr": "q"}]))
    assert q.run()[0] == "collect_errors: the sidecar's differ from nodes.json"


@pytest.mark.parametrize("content", [None, "{", json.dumps({"x": 1}), json.dumps({"items": 5}),
                                     json.dumps({"items": [{}, {}]})],
                         ids=["missing", "malformed", "no_items", "items_int", "two_items"])
def test_crb_qualify_a_missing_or_malformed_classification(tmp_path, monkeypatch, content):
    q = Q(tmp_path, monkeypatch)
    if content is None:
        (q.jd / "classification.json").unlink()
    else:
        q.wr("classification.json", content)
    assert q.run()[0] == "classification: missing or malformed"


@pytest.mark.parametrize("field,value", [("job_id", "j04"), ("job_id", "j06"), ("sidecar_sha256", "0" * 64),
                                         ("sidecar_sha256", "f" * 64), ("sidecar_status", "error:aaa"),
                                         ("sidecar_status", "error:zzz"), ("label", "dead"), ("label", "zzz")])
def test_crb_qualify_each_classification_binding_is_exact(tmp_path, monkeypatch, field, value):
    q = Q(tmp_path, monkeypatch)
    c = q.rd("classification.json")
    c["items"][0][field] = value
    q.wr("classification.json", c)
    assert q.run()[0] == "classification: not bound to this sidecar / job"


def test_crb_qualify_mixed_collection_classes_do_not_qualify(tmp_path, monkeypatch):
    lr = "research\\s1\\s1_tests\\test_x.py:1: in <module>\n    import s1_x\nresearch\\s1\\s1_x.py:4: in <module>\n" \
         "    X = 1\nE   {}: x"
    errs = [{"nodeid": "a", "longrepr": lr.format("TypeError")}, {"nodeid": "b", "longrepr": lr.format("ValueError")}]
    why = Q(tmp_path, monkeypatch, errors=errs).run()[0]
    assert why == "mixed collection errors: ['TypeError', 'ValueError']", why


def test_crb_qualify_an_underivable_guard_cap_vetoes_as_not_derivable(tmp_path, monkeypatch):
    q = Q(tmp_path, monkeypatch)
    monkeypatch.setattr(_d(), "guard_longrepr_cap", lambda *a, **k: None)
    why = q.run()[0]
    assert why == ("rendered-trace veto: research/s1/s1_tests/test_x.py: truncated: the guard's longrepr cap is "
                   "not derivable"), why


# ============================================================================================ Diagnoser.diagnose
POST = GENUINE.replace("SLOT_KINDS + STAGE_KINDS", "SLOT_KINDS & STAGE_KINDS")     # line 4 col 19: + -> &


class Dg:
    """A Diagnoser whose children, checks, budget and gate are synthetic (monkeypatched on the instance / module)
    so that diagnose's own parent-side steps are what the test observes."""

    def __init__(self, tmp_path, monkeypatch, *, cfg_rel=MOD_REL, pin=None, post=POST, post_sha=None, gate=None,
                 clock=(1.0, 3.12345678, 10.0, 23.45678912)):
        d = _d()
        monkeypatch.setattr(d, "cr_coord", cr_coord)
        self.src = tmp_path / "src"
        (self.src / "research" / "s1").mkdir(parents=True)
        (self.src / MOD_REL).write_text(GENUINE, encoding="utf-8")
        self.jd = tmp_path / "s" / "jobs" / "j05"
        self.jd.mkdir(parents=True)
        self.dg = d.Diagnoser(eligible=["j05"], clock=lambda: 0.0, session_root=tmp_path / "s", src_root=self.src,
                              copy_paths=[], cfg=SimpleNamespace(module_rel=cfg_rel),
                              pin={MOD_REL: pin or sha(self.src / MOD_REL)}, plan_summary={"path": "p", "sha256": "h"},
                              probe_sha="probe", runner=lambda *a, **k: None, protected=[])
        self.post, self.post_sha = post, post_sha
        dg = self.dg
        dg._tree_sha = lambda job: "tree"
        dg._need = lambda what, need: 1e9
        dg._child = self.child
        dg._check_control = lambda *a: None
        dg._check_mutated = lambda *a: None
        dg._check_preimport = self.preimport
        ticks = iter(clock)
        monkeypatch.setattr(d, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
        monkeypatch.setattr(d, "gate", gate or (lambda rec, **kw: (True, {"context": {"kind": "module"}})))
        self.item = item("j05", "core/ReplaceBinaryOperator_Add_BitAnd", 0, (4, 19), (4, 20))

    def child(self, mode, it, dg, spec, tree_sha, pin):
        if mode == "control":
            p = dg / "control.json"
            p.write_text('{"mode": "control"}', encoding="utf-8")
            return {"mode": "control"}, p
        f = dg / "m" / MOD_REL
        f.parent.mkdir(parents=True)
        f.write_text(self.post, encoding="utf-8")
        h = self.post_sha or hashlib.sha256(_d().read_source(f).encode("utf-8")).hexdigest()
        rec = {"mode": "mutated", "mutation": {"post_text_sha256": h}, "bootstrap": "b",
               "barrier": {"claim": "c", "protected": ["p"], "installed_at": "i", "other": 1}}
        p = dg / "mutated.json"
        p.write_text(json.dumps(rec), encoding="utf-8")
        return rec, p

    def preimport(self, mut, mut_path, loc):
        p = mut_path.parent / "mutated_preimport.json"
        p.write_text("{}", encoding="utf-8")
        return p

    def run(self):
        return self.dg.diagnose(self.item, self.jd, {"collect_names": ["TypeError"]})


def _halt_why(fn):
    with pytest.raises(_d().DiagnosisHalt) as e:
        fn()
    return e.value.why


@pytest.mark.parametrize("rel", ["research/s1/s1_a.py", "research/s1/s1_z.py"])
def test_crb_diagnose_the_item_target_must_be_the_config_module(tmp_path, monkeypatch, rel):
    assert _halt_why(Dg(tmp_path, monkeypatch, cfg_rel=rel).run) == "target:not_config_module"


@pytest.mark.parametrize("pin", ["0" * 64, "f" * 64])
def test_crb_diagnose_the_src_root_source_must_be_the_pin(tmp_path, monkeypatch, pin):
    assert _halt_why(Dg(tmp_path, monkeypatch, pin=pin).run) == "source:src_root_not_pinned"


def test_crb_diagnose_records_each_childs_elapsed_time_and_the_barrier_fields(tmp_path, monkeypatch):
    disp = Dg(tmp_path, monkeypatch).run()
    assert disp["costs"] == {"control_s": 2.123, "mutated_s": 13.457}, disp["costs"]
    assert disp["barrier"] == {"claim": "c", "protected": ["p"], "installed_at": "i"}, disp["barrier"]


@pytest.mark.parametrize("h", ["0" * 64, "f" * 64])
def test_crb_diagnose_the_mutated_record_must_bind_the_post_text(tmp_path, monkeypatch, h):
    assert _halt_why(Dg(tmp_path, monkeypatch, post_sha=h).run) == "mutated:record_post_text"


def test_crb_diagnose_an_unlocalized_change_names_the_localize_code(tmp_path, monkeypatch):
    post = POST.replace("SLOT_KINDS = ('a', 'b')", "SLOT_KINDS = ('a', 'c')")
    assert _halt_why(Dg(tmp_path, monkeypatch, post=post).run) == "not_localized:not_localized"


@pytest.mark.parametrize("direction", ["lower", "higher"])
def test_crb_diagnose_a_control_record_changed_during_the_mutated_child_halts(tmp_path, monkeypatch, direction):
    def gate(rec, **kw):
        p = Path(kw["copy_root"]).parent / "control.json"
        old = sha(p)
        for i in range(10000):
            body = f'{{"mode": "control", "n": {i}}}'.encode()
            h = hashlib.sha256(body).hexdigest()
            if (h < old) if direction == "lower" else (h > old):
                p.write_bytes(body)
                break
        return True, {"context": {"kind": "module"}}
    assert _halt_why(Dg(tmp_path, monkeypatch, gate=gate).run) == "control:record_changed"


# ======================================================================================================= session
class _Stop(Exception):
    pass


def test_crb_session_the_host_check_reads_the_injected_long_paths_reader(tmp_path, monkeypatch):
    root, _ = toy(tmp_path)
    seen = []

    def spy(reader):
        seen.append(reader)
        raise _Stop()
    monkeypatch.setattr(_d(), "_host_check", spy)

    def reader():
        return 1
    with pytest.raises(_Stop):
        _run(root, tmp_path / "work", "s1_x/a", _test_long_paths_reader=reader)
    assert seen == [reader]


@pytest.mark.parametrize("case", ["short", "long", "empty", "unknown"])
def test_crb_session_the_calibration_batch_is_exactly_one_full_sample_of_inventory_ids(tmp_path, monkeypatch, case):
    """Defence in depth after validate_plan (wrapped here to hand session a tampered entry): the config root exists
    already, so a batch the session-level check admits reaches the fresh-root refusal instead."""
    root, _ = toy(tmp_path)
    d = _d()
    real = d.validate_plan

    def tampered(plan, src_root, cfg_id):
        doc, entry, summ = real(plan, src_root, cfg_id)
        cal = list(entry["calibration_batch"])
        new = {"short": cal[:5], "long": cal + [cal[0]], "empty": [], "unknown": cal[:5] + ["zz"]}[case]
        return doc, dict(entry, calibration_batch=new), summ
    monkeypatch.setattr(d, "validate_plan", tampered)
    (tmp_path / "work" / "s1_x__a").mkdir(parents=True)
    want = "already exists" if case == "short" else "the calibration batch is empty, too long or not in the inventory"
    with pytest.raises(_refusal(), match=re.escape(want)):
        _run(root, tmp_path / "work", "s1_x/a")


def test_crb_session_a_first_batch_stop_is_named_the_calibration_batch_and_shards_are_listed(tmp_path):
    from test_s1_a3_cr_completion import GUARD_ERROR
    root, _ = toy(tmp_path)
    rep = _run(root, tmp_path / "work", "s1_x/a", _test_exec_factory=factory(screen={"j00": GUARD_ERROR}),
               _test_protected=[tmp_path / "fixture"])
    assert rep["stop"]["detail"].startswith("calibration batch stopped: "), rep["stop"]
    assert rep["protected"] == {"paths": [str(tmp_path / "fixture")], "verified_from_source": {},
                                "test_fixtures": True}, rep["protected"]
    shards, _ = _d()._shards(Path(root), "s1_x")
    assert shards and rep["completion_stage"] == f"{len(shards)} shards: {[s['name'] for s in shards]}"


def _continuation_harness(tmp_path, monkeypatch, *, second_stop, clock_refuses):
    """session's screening loop in isolation: the GO gate, the order check, run_manifest, the adjudication and the
    report writers are synthetic (monkeypatched), so the loop's own control flow is what the test observes. Batch
    000 stops on an admitted terminal-less timeout; before batch 001 the clock guard refuses (``clock_refuses``) or
    batch 001 stops with ``second_stop``. A clock guard asked more than 5 times raises (a loop that would never end
    becomes an exception stop instead of a hang)."""
    d = _d()
    root, _ = toy(tmp_path)
    runs, asked = [], []

    def run_manifest(man, inv, **kw):
        runs.append(Path(man).name)
        return {"stopped": True, "stop_reason": "timeout: j00" if len(runs) == 1 else second_stop, "pending": [],
                "session_started": 1.0}

    def check(self, *a, **k):
        if k or a:
            return []
        asked.append(1)
        if len(asked) > 5:
            raise RuntimeError("the clock guard was asked again and again")
        return ["synthetic clock refusal"] if clock_refuses else []
    monkeypatch.setattr(cr_coord, "run_manifest", run_manifest)
    monkeypatch.setattr(d._ClockGuard, "check", check)
    monkeypatch.setattr(d._ClockGuard, "view", lambda self: {})
    monkeypatch.setattr(d, "_check_stage", lambda *a, **k: {"go_ref": GO, "sha256": "s"})
    monkeypatch.setattr(d, "_check_order", lambda *a, **k: {"earlier": {}, "go_ref": GO})
    monkeypatch.setattr(d, "_screening_views", lambda *a, **k: None)
    monkeypatch.setattr(d, "_adjudicate", lambda ctx, bid, admitted: {
        "entry": None, "stop": None, "sha": "s", "rec": {"job_id": "j00", "terminal": False, "pending_after": ["j01"]}})
    monkeypatch.setattr(d, "_continuation_manifest", lambda croot, n, items, sha_: Path(croot) / f"batch_{n:03d}.json")
    monkeypatch.setattr(d, "_merged", lambda *a, **k: {})
    monkeypatch.setattr(d, "_accounting_v2", lambda *a, **k: None)
    monkeypatch.setattr(d, "_finish", lambda rep, *a: rep)
    rep = _run(root, tmp_path / "work", "s1_x/a", go_ref=GO)
    return rep, runs


def test_crb_session_a_clock_refusal_before_a_continuation_batch_ends_the_screening_loop(tmp_path, monkeypatch):
    """The CR run's only timeout kill (L2265 break -> continue): asserted directly, never hanging."""
    rep, runs = _continuation_harness(tmp_path, monkeypatch, second_stop=None, clock_refuses=True)
    assert rep["stop"]["kind"] == "session_clock" and "before continuation batch 001" in rep["stop"]["detail"], \
        rep["stop"]
    assert runs == ["batch_000.json"], runs


def test_crb_session_a_continuation_batch_stop_is_named_the_continuation_batch(tmp_path, monkeypatch):
    rep, runs = _continuation_harness(tmp_path, monkeypatch, second_stop="policy_halt:x: j01", clock_refuses=False)
    assert rep["stop"]["detail"] == "calibration continuation batch 001 stopped: policy_halt:x: j01", rep["stop"]
    assert runs == ["batch_000.json", "batch_001.json"], runs


def test_crb_session_a_completion_stop_ends_the_completion_loop(tmp_path):
    root, _ = toy(tmp_path)
    calls = []
    rep = _run(root, tmp_path / "work", "s1_x/a", _test_exec_factory=factory(
        screen={"j03": CLEAN_SURV, "j07": CLEAN_SURV}, comp={("c1", "j03"): UNCERTAIN_SURV}, calls=calls))
    assert rep["stop"]["job"] == "j03" and [c for c in calls if c[0] != "screen"] == [("c1", "j03")], rep["stop"]


def test_crb_session_a_clock_refusal_before_a_completion_ends_the_completion_loop(tmp_path, monkeypatch):
    root, _ = toy(tmp_path)
    d = _d()
    cg, merged, after = d._ClockGuard, d._merged, []
    real = cg.check

    def check(self, *a, **k):                      # refuses only once screening is over (the completion loop)
        if after and not a and not k:
            return ["synthetic clock refusal before a completion"]
        return real(self, *a, **k)

    def merged_spy(*a, **k):
        after.append(1)
        return merged(*a, **k)
    monkeypatch.setattr(cg, "check", check)
    monkeypatch.setattr(d, "_merged", merged_spy)
    calls = []
    rep = _run(root, tmp_path / "work", "s1_x/a", _test_exec_factory=factory(
        screen={"j03": CLEAN_SURV, "j07": CLEAN_SURV}, calls=calls))
    assert rep["stop"]["kind"] == "session_clock" and rep["stop"]["job"] == "j03", rep["stop"]
    assert [c for c in calls if c[0] != "screen"] == []


def test_crb_session_an_interrupt_is_reported_then_re_raised(tmp_path):
    root, _ = toy(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        _run(root, tmp_path / "work", "s1_x/a", _test_exec_factory=factory(screen={"j00": KeyboardInterrupt()}))
    reps = list((tmp_path / "work" / "s1_x__a").glob("report_*.json"))
    assert len(reps) == 1 and json.loads(reps[0].read_text(encoding="utf-8"))["stop"]["kind"] == "interrupted"


def test_crb_session_a_failed_interrupted_report_never_masks_the_interrupt(tmp_path, monkeypatch):
    root, _ = toy(tmp_path)

    def fin(*a, **k):
        raise RuntimeError("synthetic report failure")
    monkeypatch.setattr(_d(), "_finish", fin)
    with pytest.raises(KeyboardInterrupt) as e:
        _run(root, tmp_path / "work", "s1_x/a", _test_exec_factory=factory(screen={"j00": KeyboardInterrupt()}))
    assert "interrupted-report write failed: RuntimeError: synthetic report failure" in getattr(e.value, "__notes__",
                                                                                               [])


# ============================================================================================ admission plan pins
@pytest.mark.parametrize("h", ["0" * 64, "f" * 64])
def test_crb_admission_the_plan_must_be_the_validated_bytes(tmp_path, h):
    p = tmp_path / "plan.json"
    p.write_text("{}", encoding="utf-8")
    assert _d()._admission_pin_problems({"plan_path": p, "plan_sha": h}) == [
        f"the plan {p} is not the bytes validated at session start"]


def test_crb_admission_an_unreadable_plan_is_a_problem_never_a_raise(tmp_path):
    p = tmp_path / "absent.json"
    out = _d()._admission_pin_problems({"plan_path": p, "plan_sha": "0" * 64})
    assert len(out) == 1 and out[0].startswith("the plan pins cannot be re-checked: FileNotFoundError"), out


# ============================================================================================== _check_stage
# r12 fix R1: _check_stage refuses every record that is not s1-t15c-go-stage/2 (the /1 current-authorization path
# is gone); the former /1-path unit tests below are migrated to the /2 path or to that refusal.
def _stage_fakes(monkeypatch, recs: dict):
    d = _d()
    monkeypatch.setattr(d, "cr_coord", cr_coord)
    monkeypatch.setattr(d, "_read_stage", lambda coord, go_ref, stage, action: (Path(f"stage_{stage}.json"),
                                                                                f"sha-{stage}", recs[stage]))
    monkeypatch.setattr(tp, "read_strict", lambda p: {})
    monkeypatch.setattr(d, "plan_pin_problems", lambda doc, plan: [])
    monkeypatch.setattr(d, "_stage_current", lambda *a, **k: {})
    monkeypatch.setattr(tp, "go_stage_problems", lambda *a, **k: [])
    monkeypatch.setattr(d, "_adoption_facts", lambda *a, **k: {})
    monkeypatch.setattr(d, "_stage2_current", lambda *a, **k: {})
    monkeypatch.setattr(tp, "go_stage2_problems", lambda *a, **k: [])


def _cs(tmp_path, stage, *, tables=None, go_ref=GO):
    return _d()._check_stage(tmp_path / "coord", go_ref, stage, "x", tmp_path / "plan.json", (),
                             work_root=tmp_path / "w", src_root=tmp_path / "s",
                             tables=tables or {"policy_halts": {}, "legacy": {}, "halts": {}, "adoption": {}},
                             config="c")


def test_crb_check_stage_a_non_str_go_ref_is_refused(tmp_path):
    with pytest.raises(_refusal(), match="is not a valid GO id"):
        _cs(tmp_path, "A", go_ref=5)


def test_crb_check_stage_an_unreadable_plan_is_refused(tmp_path, monkeypatch):
    d = _d()
    monkeypatch.setattr(d, "cr_coord", cr_coord)
    monkeypatch.setattr(d, "_read_stage", lambda *a: (Path("stage_A.json"), "sha-A", {"schema": tp.GO_SCHEMA_V2}))
    with pytest.raises(_refusal(), match="is unreadable"):
        _cs(tmp_path, "A")


def test_crb_check_stage_a_plan_that_is_not_strict_json_is_refused_not_raised(tmp_path, monkeypatch):
    """L2991 (lead, post-triage): the plan read catches tp.StrictJSONError as well as OSError - a plan with a
    duplicate key is a refusal naming the plan, never an escaping StrictJSONError (CR could not mutate this
    attribute-form handler; the hand replay survived every behaviour test)."""
    d = _d()
    monkeypatch.setattr(d, "cr_coord", cr_coord)
    monkeypatch.setattr(d, "_read_stage", lambda *a: (Path("stage_A.json"), "sha-A", {"schema": tp.GO_SCHEMA_V2}))
    (tmp_path / "plan.json").write_text('{"schema": "x", "schema": "y"}', encoding="utf-8")
    with pytest.raises(_refusal(), match="is unreadable"):
        _cs(tmp_path, "A")


def _never(*a, **k):
    raise AssertionError("a /1 (non-/2) record reached a validator: it must be refused at the schema boundary")


@pytest.mark.parametrize("stage", ["A", "B"])
def test_crb_check_stage_a_v1_record_is_refused_before_any_validator(tmp_path, monkeypatch, stage):
    """r12 fix R1 (was test_crb_check_stage_a_stage_A_gate_reads_no_stage_A_binding, the /1 stage A output shape): a
    /1 record that every validator would pass is refused, and no /1 or /2 validator is consulted."""
    _stage_fakes(monkeypatch, {"A": {"schema": tp.GO_SCHEMA}, "B": {"schema": tp.GO_SCHEMA}})
    for name in ("_stage_current", "_check_stage2", "plan_pin_problems"):
        monkeypatch.setattr(_d(), name, _never)
    monkeypatch.setattr(tp, "go_stage_problems", _never)
    with pytest.raises(_refusal(), match=r"schema 's1-t15c-go-stage/1' is not s1-t15c-go-stage/2"):
        _cs(tmp_path, stage)


@pytest.mark.parametrize("schema", ["s1-t15c-go-stage/3", None, "s1-t15c-go-stage/2 ", 2])
def test_crb_check_stage_only_the_exact_v2_schema_is_a_successor_go(tmp_path, monkeypatch, schema):
    """r12 fix R1: anything but the exact /2 schema is refused (formerly: routed to the /1 gate, never to /2)."""
    _stage_fakes(monkeypatch, {"A": {"schema": schema}})
    monkeypatch.setattr(_d(), "_check_stage2", _never)
    with pytest.raises(_refusal(), match=r"is not s1-t15c-go-stage/2"):
        _cs(tmp_path, "A")


@pytest.mark.parametrize("rec", [["s1-t15c-go-stage/2"], "s1-t15c-go-stage/2", None, 2])
def test_crb_check_stage_a_record_that_is_not_an_object_is_refused_not_raised(tmp_path, monkeypatch, rec):
    """r12 fix R1: a strict-JSON stage file whose top level is not an object has no schema: refused, never a raise."""
    _stage_fakes(monkeypatch, {"A": rec})
    monkeypatch.setattr(_d(), "_check_stage2", _never)
    with pytest.raises(_refusal(), match=r"schema None is not s1-t15c-go-stage/2"):
        _cs(tmp_path, "A")


def test_crb_check_stage_a_v2_record_reaches_the_successor_gate(tmp_path, monkeypatch):
    """The positive side of the boundary: the exact /2 schema is handed to _check_stage2 with the read bytes."""
    _stage_fakes(monkeypatch, {"A": {"schema": tp.GO_SCHEMA_V2}})
    seen = []
    monkeypatch.setattr(_d(), "_check_stage2", lambda *a, **k: seen.append(a) or {"ok": True})
    assert _cs(tmp_path, "A") == {"ok": True}
    assert seen and seen[0][6:9] == (Path("stage_A.json"), "sha-A", {"schema": tp.GO_SCHEMA_V2})


def test_crb_check_stage_a_v1_record_listing_a_retained_policy_halt_is_refused(tmp_path, monkeypatch):
    """r12 fix R1 (was test_crb_check_stage_names_exactly_the_listed_retained_policy_halts, a /1-path check that no
    longer exists): the /1 record is refused at the schema boundary; under /2 a stage B listing a retained config is
    refused by tp.go_stage2_problems (r12d test_R3_a_stage_B_cannot_admit_the_trial)."""
    _stage_fakes(monkeypatch, {"A": {"schema": tp.GO_SCHEMA, "configs": ["s1_x/c", "s1_x/d"]}})
    tables = {"policy_halts": {"s1_x/c": {}, "s1_x/z": {}}, "legacy": {}, "halts": {}}
    with pytest.raises(_refusal(), match=r"is not s1-t15c-go-stage/2"):
        _cs(tmp_path, "A", tables=tables)


def test_crb_check_stage_b_acceptance_bytes_must_be_exactly_the_bound_hash(tmp_path, monkeypatch):
    """r12 fix R1: migrated from the /1 path to the /2 path (_check_stage2's acceptance-bytes check)."""
    _stage_fakes(monkeypatch, {"A": {"schema": tp.GO_SCHEMA_V2},
                               "B": {"schema": tp.GO_SCHEMA_V2, "acceptance_sha256": {"s1_x/a": "f" * 64},
                                     "adoption": {}}})
    ap = tmp_path / "coord" / _d().ACCEPT_DIR / GO / "s1_x__a.json"
    ap.parent.mkdir(parents=True)
    ap.write_text("{}", encoding="utf-8")
    with pytest.raises(_refusal(), match="is not the bytes it binds"):
        _cs(tmp_path, "B")


def test_crb_check_stage2_a_stage_A_gate_reads_no_stage_A_binding(tmp_path, monkeypatch):
    d = _d()
    _stage_fakes(monkeypatch, {"A": {"schema": tp.GO_SCHEMA_V2, "adoption": {"e": 1}}})
    monkeypatch.setattr(d, "_adoption_facts", lambda *a, **k: {})
    monkeypatch.setattr(d, "_stage2_current", lambda *a, **k: {})
    monkeypatch.setattr(tp, "go_stage2_problems", lambda *a, **k: [])
    out = d._check_stage2(tmp_path / "coord", GO, "A", "retain-policy-halt", tmp_path / "plan.json", {"configs": []},
                          Path("stage_A.json"), "sha-A", {"schema": tp.GO_SCHEMA_V2, "adoption": {"e": 1}},
                          work_root=tmp_path / "w", src_root=tmp_path / "s",
                          tables={"adoption": {}, "policy_halts": {}}, config="c")
    assert "stage_a_sha256" not in out and out["adoption"] == {"e": 1} and out["required"] == [], out


def test_crb_create_go_stage_a_concurrent_creation_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(_d(), "cr_coord", cr_coord)

    def exists(*a, **k):
        raise FileExistsError("raced")
    monkeypatch.setattr(tp, "write_once", exists)
    with pytest.raises(_refusal(), match="is write-once"):
        _d().create_go_stage(tmp_path, {"schema": tp.GO_SCHEMA, "stage": "A", "go_ref": GO})


# ============================================================================================== _adoption_facts
def _af(tmp_path, adoption, policy_halts=None):
    return _d()._adoption_facts(tmp_path / "coord", tmp_path / "w",
                                {"adoption": adoption, "policy_halts": {} if policy_halts is None else policy_halts})


def test_crb_adoption_facts_a_non_str_predecessor_is_named(tmp_path):
    assert _af(tmp_path, {"predecessor_go_ref": 5})["error"] == "predecessor go_ref 5 is not a valid GO id"


def test_crb_adoption_facts_a_non_strict_stage_record_is_recorded(tmp_path):
    p = tmp_path / "coord" / _d().GO_DIR / "G1" / "stage_A.json"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"{")
    f = _af(tmp_path, {"predecessor_go_ref": "G1"})
    assert f["stage"]["A"]["sha256"] == hashlib.sha256(b"{").hexdigest() and "error" in f["stage"]["A"], f
    assert f["error"].startswith("KeyError"), f


GOOD_EDGE = {"predecessor_go_ref": "G1", "adopted": {"bridge": [], "waiver": [], "acceptance": []},
             "trial": {"config_id": "c"}, "predecessor_identities": {"plan_rel": "p.json"}}


@pytest.mark.parametrize("edge,ph,exc", [
    ({}, None, "KeyError"),
    (dict(GOOD_EDGE, adopted=5), None, "TypeError"),
    (GOOD_EDGE, [], "AttributeError"),
], ids=["key", "type", "attribute"])
def test_crb_adoption_facts_a_malformed_edge_is_an_error_never_a_raise(tmp_path, edge, ph, exc):
    assert _af(tmp_path, edge, ph)["error"].startswith(exc + ":")


def test_crb_adoption_facts_an_unreadable_file_is_an_error_never_a_raise(tmp_path, monkeypatch):
    def unreadable(p):
        raise PermissionError("synthetic unreadable")
    monkeypatch.setattr(_d(), "_hash_or_none", unreadable)
    edge = dict(GOOD_EDGE, adopted={"bridge": ["a"], "waiver": [], "acceptance": []})
    assert _af(tmp_path, edge)["error"] == "PermissionError: synthetic unreadable"


# ================================================================================================= _check_order
class Order:
    """_check_order of config m/b with ONE earlier config m/a, in isolation: discovery, the plan pins and every
    lineage verifier are synthetic (monkeypatched); the plan file, the lineage record and the acceptance record are
    real files, so the decisions _check_order makes itself (plan bytes, strict parses, disposition, the /2 schema
    under adoption, the problem list it reports) are what the test observes."""

    def __init__(self, tmp_path, monkeypatch, *, tables=None, stage=None, acc=None, acc_raw=None):
        d = _d()
        self.d, self.tmp = d, tmp_path
        ev = d.EVID_REL
        monkeypatch.setattr(d, "cr_coord", cr_coord)
        monkeypatch.setattr(d, "cr_preflight", SimpleNamespace(
            MODULES=("m",), discover=lambda root, mods: [{"rel": f"{ev}/m/a", "kind": "screening"},
                                                         {"rel": f"{ev}/m/b", "kind": "screening"}]))
        monkeypatch.setattr(d, "plan_pin_problems", lambda doc, path: [])
        for name in ("_report_facts", "_bridge_facts", "_waiver_facts", "_policy_halt_facts", "_identity_view"):
            monkeypatch.setattr(d, name, lambda *a, **k: {})
        monkeypatch.setattr(d, "_chain_facts", lambda *a, **k: {"report": {"probe_sha256": sha(d.PROBE_PATH)}})
        monkeypatch.setattr(d, "_predecessor_acceptance",
                            lambda *a, **k: {"acceptance_sha256": "p" * 64, "problems": []})
        for name in ("chain_problems", "verify_bridge", "verify_waiver", "verify_policy_halt", "acceptance_problems"):
            monkeypatch.setattr(tp, name, lambda *a, **k: [])
        self.src, self.work, self.coord = tmp_path / "src", tmp_path / "work", tmp_path / "coord"
        man = self.src / d.MANIFEST_REL
        man.parent.mkdir(parents=True)
        man.write_text("m\n", encoding="utf-8")
        self.plan = tmp_path / "plan.json"
        self.plan.write_text("{}", encoding="utf-8")
        self.sum = {"path": str(self.plan), "sha256": sha(self.plan)}
        self.tables = tables or {"legacy": {}, "halts": {}, "policy_halts": {}}
        self.stage = stage
        self.croot = self.work / "m__a"
        self.croot.mkdir(parents=True)
        for n in ("legacy_bridge.json", "halt_waiver.json"):
            (self.croot / n).write_text("{}", encoding="utf-8")
        ap = self.coord / d.ACCEPT_DIR / GO / "m__a.json"
        ap.parent.mkdir(parents=True)
        if acc_raw is not None:
            ap.write_bytes(acc_raw)
        else:
            ap.write_text(json.dumps(acc or {"disposition": "accepted_clean", "schema": tp.ACCEPT_SCHEMA}),
                          encoding="utf-8")

    def run(self, **kw):
        return self.d._check_order(self.src, self.work, {"module": "m", "rel": f"{self.d.EVID_REL}/m/b"}, GO,
                                   coord=self.coord, plan_doc={"configs": []}, plan_sum=kw.get("plan_sum", self.sum),
                                   tables=self.tables, stage=self.stage)

    def refused(self, **kw):
        with pytest.raises(_refusal()) as e:
            self.run(**kw)
        return str(e.value)


V2_STAGE = {"schema": tp.GO_SCHEMA_V2, "adoption": {"predecessor_go_ref": "G1"}, "sha256": "s" * 64,
            "stage_a_sha256": "a" * 64}


def test_crb_check_order_the_isolated_baseline_passes(tmp_path, monkeypatch):
    out = Order(tmp_path, monkeypatch).run()
    assert out["earlier"]["m/a"]["lineage"] == "policy2_chain", out


@pytest.mark.parametrize("h", ["0" * 64, "f" * 64, "missing"])
def test_crb_check_order_the_plan_file_must_still_be_the_validated_bytes(tmp_path, monkeypatch, h):
    o = Order(tmp_path, monkeypatch)
    summ = {"path": str(tmp_path / "absent.json"), "sha256": o.sum["sha256"]} if h == "missing" else \
        dict(o.sum, sha256=h)
    assert o.refused(plan_sum=summ) == ("progression past ['m/a'] refused: the plan's pins do not hold for the running "
                                        "code: ['the plan file is not the bytes validated at session start']")


def test_crb_check_order_a_non_strict_retention_record_is_refused(tmp_path, monkeypatch):
    o = Order(tmp_path, monkeypatch, tables={"legacy": {}, "halts": {}, "policy_halts": {"m/a": {"report_rel": "r"}}},
              stage=V2_STAGE)
    (o.croot / tp.RETENTION_FILE).write_bytes(b'{"a": 1, "a": 2}')
    assert "is not strict JSON" in o.refused()


def test_crb_check_order_a_chain_refusal_reports_its_first_four_problems(tmp_path, monkeypatch):
    o = Order(tmp_path, monkeypatch)
    monkeypatch.setattr(tp, "chain_problems", lambda *a, **k: [f"p{i}" for i in range(6)])
    assert o.refused().endswith("lineage refused: ['p0', 'p1', 'p2', 'p3']")


def test_crb_check_order_a_non_strict_acceptance_is_refused(tmp_path, monkeypatch):
    o = Order(tmp_path, monkeypatch, acc_raw=b'{"disposition": "accepted_clean", "disposition": "x"}')
    assert "is not strict JSON" in o.refused()


def test_crb_check_order_the_lineage_disposition_is_checked_when_the_record_validates(tmp_path, monkeypatch):
    o = Order(tmp_path, monkeypatch, acc={"disposition": "accepted_legacy_clean", "schema": tp.ACCEPT_SCHEMA})
    assert "disposition accepted_legacy_clean is not one of ['accepted_clean', 'accepted_censored']" in o.refused()


@pytest.mark.parametrize("lineage,schema", [("legacy", tp.ACCEPT_SCHEMA), ("halt", tp.ACCEPT_SCHEMA),
                                            ("legacy", "s1-t15c-acceptance/3")])
def test_crb_check_order_an_adopted_config_needs_a_v2_acceptance(tmp_path, monkeypatch, lineage, schema):
    tables = {"legacy": {}, "halts": {}, "policy_halts": {}}
    tables["legacy" if lineage == "legacy" else "halts"]["m/a"] = {"report_rel": "r"}
    disp = "accepted_legacy_clean" if lineage == "legacy" else "accepted_retained_halt"
    o = Order(tmp_path, monkeypatch, tables=tables, stage=V2_STAGE, acc={"disposition": disp, "schema": schema})
    assert "an adopted / retained config needs an s1-t15c-acceptance/2 acceptance" in o.refused()


# ===================================================================================== _predecessor_acceptance
def _pa(tmp_path, monkeypatch, raw: bytes, want=("accepted_legacy_clean",)):
    monkeypatch.setattr(tp, "acceptance_problems", lambda *a, **k: [])
    ap = tmp_path / "coord" / _d().ACCEPT_DIR / "G1" / "m__a.json"
    ap.parent.mkdir(parents=True)
    ap.write_bytes(raw)
    return _d()._predecessor_acceptance(tmp_path / "coord", {"predecessor_go_ref": "G1"}, "m/a", {},
                                        work_root=tmp_path / "w", linked=None, want=want,
                                        tables={"legacy": {}, "halts": {}})


def test_crb_predecessor_acceptance_a_non_strict_record_is_a_problem(tmp_path, monkeypatch):
    out = _pa(tmp_path, monkeypatch, b'{"a": 1, "a": 1}')
    assert out["problems"][0].startswith("not strict JSON") and out["acceptance_sha256"], out


@pytest.mark.parametrize("schema", ["s1-t15c-acceptance/2", "s1-t15c-acceptance/0"])
def test_crb_predecessor_acceptance_must_be_a_v1_record(tmp_path, monkeypatch, schema):
    out = _pa(tmp_path, monkeypatch, json.dumps({"schema": schema, "disposition": "accepted_legacy_clean"}).encode())
    assert out["problems"] == ["the predecessor acceptance is not an s1-t15c-acceptance/1 record"], out


def test_crb_predecessor_acceptance_the_disposition_must_be_the_lineages(tmp_path, monkeypatch):
    out = _pa(tmp_path, monkeypatch, json.dumps({"schema": tp.ACCEPT_SCHEMA, "disposition": "x"}).encode())
    assert out["problems"] == ["the predecessor disposition x is not one of ['accepted_legacy_clean']"], out


# ============================================================================== retention facts / write / preview
def test_crb_policy_halt_facts_a_missing_record_does_not_skip_the_others(tmp_path):
    w = tmp_path / "w"
    (w / "c").mkdir(parents=True)
    (w / "c" / "state.json").write_text('{"s": 1}', encoding="utf-8")
    (w / "c" / "spec.json").write_bytes(b'{"a": 1, "a": 2}')
    idn = {"config_id": "c", "work_root": str(w), "report_rel": "c/report.json", "state_rel": "c/state.json",
           "batch_spec_rel": "c/spec.json", "job_id": "j"}
    f = _d()._policy_halt_facts(w, idn)
    assert f["sha256"] == {"report": None, "state": sha(w / "c" / "state.json"), "batch_spec": sha(w / "c/spec.json")}
    assert f["state"] == {"s": 1} and f["batch_spec"] is None and set(f["error"]) == {"batch_spec"}, f


def test_crb_retain_any_drift_of_the_stage_alone_refuses_the_write(tmp_path, monkeypatch):
    d = _d()
    monkeypatch.setattr(d, "cr_coord", cr_coord)
    dest = tmp_path / "w" / "c" / tp.RETENTION_FILE
    views = iter([{"stage": {"sha256": "a"}}, {"stage": {"sha256": "a", "record": "other"}}])

    def preview(*a, **k):
        return dict({"problems": [], "destination_absent": True, "destination": str(dest), "record": {"r": 1},
                     "facts": {"f": 1}}, **next(views))
    monkeypatch.setattr(d, "preview_policy_halt_retention", preview)
    with pytest.raises(_refusal(), match="read drift"):
        d.retain_policy_halt(tmp_path / "w", "c", go_ref=GO)
    assert not dest.exists()


def _retain_with(monkeypatch, tmp_path, second):
    d = _d()
    monkeypatch.setattr(d, "cr_coord", cr_coord)
    dest = tmp_path / "w" / "c" / tp.RETENTION_FILE
    views = iter([{}, second])

    def preview(*a, **k):
        return dict({"problems": [], "destination_absent": True, "destination": str(dest), "record": {"r": 1},
                     "facts": {"f": 1}, "stage": {"sha256": "a"}}, **next(views))
    monkeypatch.setattr(d, "preview_policy_halt_retention", preview)
    return d, dest


def test_crb_retain_problems_on_the_pre_write_read_refuse_the_write(tmp_path, monkeypatch):
    d, dest = _retain_with(monkeypatch, tmp_path, {"problems": ["synthetic late problem"]})
    with pytest.raises(_refusal(), match="synthetic late problem"):
        d.retain_policy_halt(tmp_path / "w", "c", go_ref=GO)
    assert not dest.exists()


def test_crb_retain_a_concurrent_write_is_refused(tmp_path, monkeypatch):
    d, dest = _retain_with(monkeypatch, tmp_path, {})

    def exists(*a, **k):
        raise FileExistsError("raced")
    monkeypatch.setattr(tp, "write_once", exists)
    with pytest.raises(_refusal(), match="is write-once"):
        d.retain_policy_halt(tmp_path / "w", "c", go_ref=GO)


# ========================================================================================================= main
class Spy:
    def __init__(self, monkeypatch):
        d = _d()
        self.calls = []
        for name, ret in (("load_harness", {}), ("bridge_legacy", {"go_ref": "GB"}), ("waive_halt", {"go_ref": "GW"}),
                          ("retain_policy_halt", {"go_ref": "GR"}),
                          ("session", {"stop": None, "config_root": "CR"}),
                          ("derive_cap", {"derived_cap": 5, "max_item_s": 7, "other": 1})):
            monkeypatch.setattr(d, name, self._spy(name, ret))

    def _spy(self, name, ret):
        def f(*a, **k):
            self.calls.append((name, a, k))
            return dict(ret)
        return f


def _cmd(s):
    """An argv word built at run time (never the same object as a source literal)."""
    return "".join(list(s))


@pytest.mark.parametrize("argv", [
    [], ["session", "--work-root", "w", "--config", "c"], ["session", "--src-root", "s", "--config", "c"],
    ["session", "--src-root", "s", "--work-root", "w"], ["bridge-legacy", "--go-ref", "G"],
    ["waive-halt", "--go-ref", "G", "--operator-ref", "o"], ["waive-halt", "--config", "s1_locks", "--operator-ref", "o"],
    ["retain-policy-halt", "--go-ref", "G"], ["derive-cap", "--config", "c"], ["derive-cap", "--session-root", "s"],
], ids=["no_cmd", "s_src", "s_work", "s_config", "b_config", "w_config", "w_go", "r_config", "d_root", "d_config"])
def test_crb_main_every_required_argument_is_required(monkeypatch, argv):
    Spy(monkeypatch)
    with pytest.raises(SystemExit) as e:
        _d().main(argv)
    assert e.value.code == 2


@pytest.mark.parametrize("cmd,want", [("bridge-legacy", "nope: no legacy bridge (only "),
                                      ("waive-halt", "nope: no retained halt (only ")])
def test_crb_main_an_unknown_stage_A_config_names_its_table(monkeypatch, cmd, want):
    Spy(monkeypatch)
    argv = [_cmd(cmd), "--config", "nope", "--go-ref", "G"] + (["--operator-ref", "o"] if cmd == "waive-halt" else [])
    with pytest.raises(_d().HarnessRefused) as e:
        _d().main(argv)
    assert str(e.value).startswith(want), str(e.value)


def test_crb_main_stage_A_writes_load_a_fresh_harness_and_print_sorted_json(monkeypatch, capsys):
    s = Spy(monkeypatch)
    d = _d()
    for argv, out in (([_cmd("bridge-legacy"), "--config", "s1_journal", "--go-ref", "G"],
                       {"config": "s1_journal", "go_ref": "GB", "written": "bridge-legacy"}),
                      ([_cmd("waive-halt"), "--config", "s1_locks", "--go-ref", "G", "--operator-ref", "o"],
                       {"config": "s1_locks", "go_ref": "GW", "written": "waive-halt"}),
                      ([_cmd("retain-policy-halt"), "--config", "s1_trial", "--go-ref", "G"],
                       {"config": "s1_trial", "go_ref": "GR", "written": "retain-policy-halt"})):
        s.calls.clear()
        assert d.main(argv) == 0
        assert capsys.readouterr().out == json.dumps(out, sort_keys=True) + "\n"
        assert s.calls[0][0] == "load_harness" and s.calls[0][2] == {"fresh": True}, s.calls


def test_crb_main_session_loads_its_src_root_harness_fresh(monkeypatch, capsys):
    s = Spy(monkeypatch)
    assert _d().main([_cmd("session"), "--src-root", "S", "--work-root", "W", "--config", "c"]) == 0
    assert capsys.readouterr().out == json.dumps({"report": "CR", "stop": None}, sort_keys=True) + "\n"
    assert [c[0] for c in s.calls] == ["load_harness", "session"] and s.calls[0][2] == {"fresh": True}, s.calls


def test_crb_main_derive_cap_reads_the_reports_src_root(tmp_path, monkeypatch, capsys):
    s = Spy(monkeypatch)
    (tmp_path / "report_sr.json").write_text(json.dumps({"src_root": "SRC"}), encoding="utf-8")
    assert _d().main([_cmd("derive-cap"), "--session-root", str(tmp_path / "sr"), "--config", "c"]) == 0
    assert capsys.readouterr().out == json.dumps({"derived_cap": 5, "max_item_s": 7}, sort_keys=True) + "\n"
    assert s.calls[0] == ("load_harness", (Path("SRC"),), {"fresh": True}), s.calls
    assert [c[0] for c in s.calls] == ["load_harness", "derive_cap"], s.calls
