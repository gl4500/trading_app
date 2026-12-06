"""Task 15c-P3 round 12 fix R2 (Codex review s1_p3_r12_60858131, R12-R2): valid positives with counts above 256.

The round 12D triage dispositioned seven driver `!=` -> `is not` survivors (validate_plan's manifest entry count,
pre-flight record count, scope config count, universe kept total, eligible total and diagnostic children ceiling, and
the rendered-origin veto's origin/name length check) as "fail closed": the mutant can only refuse more. Codex ruled
that an availability change: on CPython two equal ints above the small-int cache (-5..256) built independently (one
parsed from the plan's JSON, one recomputed by the driver) are normally distinct objects, so the mutant refuses a
CORRECT plan. The real successor plan has universe_kept_total 6318 and 1268 manifest entries.

Each test here drives the real binding path (validate_plan, or the public gate) with a correct input whose relevant
count is above 256 and asserts it is ACCEPTED. The original driver accepts it; each mutant refuses it.

PIN-NEUTRAL: the toy research tree and its plan are built at test time by the same toy() / builders as the existing
tests (test_cr_calibrate.toy via test_cr_calibrate_p2.ptoy), against whatever driver, probe, classifier and policy
module are imported, so the plan's pins always match the running bytes; the only thing that decides acceptance is the
count check under test. No sha256 of any module is written here. SYNTHETIC ONLY: every write is under pytest
tmp_path; no network, no Hypothesis, no real campaign root. The module-scoped toy (260 screening configs) takes about
25 s to build once.

The last section records, as executable checks, the runtime behaviours (CPython) that the identity-based EQUIVALENT
dispositions of the driver ledgers rest on; they fail loudly if the interpreter stops behaving that way.
"""
import hashlib
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_cr_calibrate import _drv
from test_cr_calibrate_p2 import ptoy

SMALL_INT_MAX = 256                     # CPython caches ints -5..256; every count below must be above it
N_CONFIGS = 260                         # screening configs in the big toy (> 256, so len(configs) is too)
MOD = "research/s1/s1_x.py"


def _fn(name):
    assert hasattr(_drv(), name), f"cr_calibrate.{name} exists"
    return getattr(_drv(), name)


def J(x):
    """A JSON round trip: values reach the driver parsed from JSON (fresh objects, as from a real file)."""
    return json.loads(json.dumps(x))


# ====================================================================== the big toy: every count above 256
@pytest.fixture(scope="module")
def big(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("crc_big")
    root, _ = ptoy(tmp, screens=tuple(f"s{i:03d}" for i in range(N_CONFIGS)))
    _drv().load_harness(root, fresh=False, _test_harness_anywhere=True, _test_allow_git_src_root=True)
    path = tmp / "plan.json"
    return SimpleNamespace(tmp=tmp, root=root, path=path, plan=json.loads(path.read_text(encoding="utf-8")))


def _accepts(big, config="s1_x/s000"):
    """validate_plan on the unmodified big plan must ACCEPT; a refusal fails with the driver's own message."""
    try:
        plan, entry, summary = _fn("validate_plan")(big.path, big.root, config)
    except Exception as exc:                               # noqa: BLE001 - the refusal text is the evidence
        pytest.fail(f"validate_plan refused a correct plan: {type(exc).__name__}: {exc}")
    assert entry["config"] == config and summary["config"] == config
    assert summary["eligible_total"] == big.plan["eligible_total"]
    return plan, entry, summary


def test_crc_the_big_toy_plan_is_built_against_the_running_driver(big):
    """Precondition (no pin in this file): the plan binds the bytes this process runs, so no pin check can speak."""
    assert _fn("plan_pin_problems")(big.plan, big.path, successor=True) == []
    assert len(big.plan["configs"]) == N_CONFIGS


def test_crc_L708_a_manifest_with_more_than_256_entries_is_accepted(big):
    """L708 `man.get('entries') != len(_manifest_entries(src_root))` (mutant `is not`, job b00361fa)."""
    n = big.plan["source"]["manifest"]["entries"]
    lines = [ln for ln in (big.root / _drv().MANIFEST_REL).read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert n == len(lines) and n > SMALL_INT_MAX, n
    _accepts(big)


def test_crc_L712_a_preflight_record_set_of_more_than_256_records_is_accepted(big):
    """L712 `pre.get('count') != len(recs)` (mutant `is not`, job 87573476)."""
    pre = big.plan["source"]["preflight_records"]
    assert pre["count"] == len(pre["records"]) and pre["count"] > SMALL_INT_MAX, pre["count"]
    _accepts(big)


def test_crc_L735_a_scope_of_more_than_256_configs_is_accepted(big):
    """L735 `scope.get('configs') != len(configs)` (mutant `is not`, job 7d1c8fd4)."""
    scope = big.plan["scope"]
    assert scope["configs"] == len(big.plan["configs"]) == N_CONFIGS > SMALL_INT_MAX, scope
    _accepts(big)


def test_crc_L736_a_universe_kept_total_above_256_is_accepted(big):
    """L736 `scope.get('universe_kept_total') != sum(kept_count)` (mutant `is not`, job 5d2d7ad6; real plan: 6318)."""
    total = big.plan["scope"]["universe_kept_total"]
    assert total == sum(int(c["kept_count"]) for c in big.plan["configs"]) and total > SMALL_INT_MAX, total
    _accepts(big)


def test_crc_L738_an_eligible_total_above_256_is_accepted(big):
    """L738 `plan.get('eligible_total') != sum(len(eligible))` (mutant `is not`, job d5936a40)."""
    total = big.plan["eligible_total"]
    assert total == sum(len(c["eligible"]) for c in big.plan["configs"]) and total > SMALL_INT_MAX, total
    _accepts(big)


def test_crc_L739_a_diagnostic_children_ceiling_above_256_is_accepted(big):
    """L739 `diagnostic_children_ceiling != MAX_DIAG_CHILDREN * eligible_total` (mutant `is not`, job e39796f5)."""
    ceiling = big.plan["diagnostic_children_ceiling"]
    assert ceiling == _drv().MAX_DIAG_CHILDREN * big.plan["eligible_total"] and ceiling > SMALL_INT_MAX, ceiling
    _accepts(big)


def test_crc_a_correct_big_plan_is_accepted_for_its_first_and_last_config(big):
    """The same valid-positive through another config entry (the count checks are plan-wide)."""
    _accepts(big, "s1_x/s000")
    _accepts(big, f"s1_x/s{N_CONFIGS - 1:03d}")


# ====================================================== L1054: the rendered-origin veto through the public gate
L4 = "KINDS = ('pad', 'pad', 'pad', 'pad') + A + B"
PRE = f"A = (1,)\nB = (2,)\nC = 3\n{L4}\n"


def _gate_case(n_errors: int, n_origins: int | None = None):
    """A one-change probe-shaped case (line 4 `+` -> `&`, the BinOp frame from A to the line end) with ``n_errors``
    original collection errors and ``n_origins`` (default: one per error) parsed origins in the target span; records
    JSON round-tripped like real probe / rendered-trace records."""
    col, expr_col = L4.rindex("+"), L4.rindex("A")
    post_line = L4[:col] + "&" + L4[col + 1:]
    post = PRE.replace(L4, post_line)
    post_sha = "5" * 64
    frame = {"rel": MOD, "co_name": "<module>", "co_qualname": "<module>", "co_firstlineno": 1, "co_flags": 0,
             "position": [4, 4, expr_col, len(post_line)], "positions_agree": True, "file_sha256": post_sha,
             "is_probe": False, "realpath": "x", "filename": "x", "tb_lasti": 10, "tb_lineno": 4}
    outer = dict(frame, rel=None, co_name="import_0", co_qualname="import_0", co_flags=3)
    rec = J({"schema": "a3-t15cp2-probe/2", "mode": "mutated", "stage": "done", "imported": False,
             "barrier": {"installed": True, "refusals": []},
             "exception": {"qualname": "TypeError", "module": "builtins", "frames": [outer, frame]}})
    names = J(["TypeError"] * n_errors)
    origins = J([{"nodeid": f"research/s1/s1_tests/test_{i:04d}.py", "file": MOD, "line": 4, "e_name": "TypeError"}
                 for i in range(n_errors if n_origins is None else n_origins)])
    return _fn("gate")(rec, module_rel=MOD, pre_text=PRE, post_text=post, post_sha=post_sha, start=[4, col],
                       end=[4, col + 1], collect_names=names, rendered_origins=origins)


@pytest.mark.parametrize("n_errors", [1, SMALL_INT_MAX + 1, 300, 1000])
def test_crc_L1054_one_origin_per_collection_error_passes_at_any_count(n_errors):
    """L1054 `len(origins) != len(names)` (mutant `is not`, job 31a74e50): more than 256 collection errors (one per
    importing test file) with one valid origin each must still pass the gate."""
    ok, info = _gate_case(n_errors)
    assert ok is True, info.get("why")
    assert len(info["rendered_origins"]) == n_errors and info["rendered_origins"][0] == [MOD, 4]


@pytest.mark.parametrize("n_errors,n_origins", [(300, 299), (300, 301), (257, 1)])
def test_crc_L1054_a_length_mismatch_above_256_still_refuses(n_errors, n_origins):
    """The negative side at the same sizes: a count mismatch is refused by the veto (unchanged behaviour)."""
    ok, info = _gate_case(n_errors, n_origins)
    assert ok is False and info["why"] ==         f"rendered_veto: {n_origins} parsed origins for {n_errors} collection errors", info


# ============================================ runtime behaviours the identity-based EQUIVALENT dispositions use
# Observed on the testenv interpreter (CPython 3.12). JOBS / BUILTINS are the interned str objects that the driver's
# identifier-like literals 'jobs' / 'builtins' compile to (CPython interns identifier-like str constants). These do not kill mutants: they make the stated runtime
# assumptions of the r2 ledger's domain-qualified EQUIVALENT entries executable, so a runtime change fails here.
JOBS, BUILTINS = sys.intern("jobs"), sys.intern("builtins")


def test_crc_runtime_pathlib_interns_parsed_segments():
    """drv_a 4bd303df (L1124 `p.parent.name is not 'jobs'`): job_copy_root builds Path(job_dir), whose parsed
    segments are sys.intern'ed, so an equal 'jobs' segment is the interned literal - also from a runtime-built str or
    from a Path made by iterdir-style child construction."""
    seg = "".join(["jo", "bs"])
    for job_dir in ("C:\\w\\session-000\\" + seg + "\\j1", Path("C:\\w") / "session-000" / seg / "j1"):
        p = Path(job_dir)
        assert p.parent.name == "jobs" and p.parent.name is JOBS
    assert _fn("job_copy_root")("C:\\w\\session-000\\" + seg + "\\j1", "j1") == "C:\\w\\session-000\\copies\\j1"


def test_crc_runtime_json_decoded_values_are_new_strings():
    """drv_b 5fda54d9 / 7b655672 (L1487): qualify parses guard.json itself, so the sidecar status is a NEW str, never
    the literal or the result's guard_status object (the json decoder memoizes object keys only)."""
    lit = "error:collection"
    a = json.loads('{"status": "error:collection"}')["status"]
    b = json.loads('{"status": "error:collection"}')["status"]
    assert a == lit == b and a is not lit and a is not b


def test_crc_runtime_hexdigest_and_commonpath_build_new_strings():
    """drv_a 63375ef4 (L750 `_json_sha(...) is entry[...]`) and 0e5d0fde (L1146 commonpath `is` normcase)."""
    h = hashlib.sha256(b"x").hexdigest()
    assert h == hashlib.sha256(b"x").hexdigest() and h is not hashlib.sha256(b"x").hexdigest()
    a = os.path.normcase("C:\\Users\\x\\copy")
    assert os.path.commonpath([a, a]) == a and os.path.commonpath([a, a]) is not a


def test_crc_runtime_compile_errors_are_builtins_classes_with_the_interned_module_name():
    """drv_b 534406b7 (L1224 `type(got).__module__ is not 'builtins'`): compile() raises only builtins SyntaxError /
    IndentationError / TabError, whose __module__ is the interned 'builtins'."""
    seen = set()
    for src in ("(", "if x:\npass\n", "if x:\n\tpass\n        pass\n"):
        try:
            compile(src, "m.py", "exec", dont_inherit=True)
        except SyntaxError as exc:
            seen.add(type(exc).__name__)
            assert type(exc).__module__ == "builtins" and type(exc).__module__ is BUILTINS
    assert {"SyntaxError", "IndentationError"} <= seen, seen


def _str_consts(code, lit, acc):
    for c in code.co_consts:
        if isinstance(c, str) and c == lit:
            acc.append(c)
        elif isinstance(c, (tuple, frozenset)):
            for x in c:
                if isinstance(x, str) and x == lit:
                    acc.append(x)
        elif hasattr(c, "co_consts"):
            _str_consts(c, lit, acc)
    return acc


def _module_consts(mod, lit):
    """Every str constant equal to ``lit`` in every function / method code object defined in ``mod`` (nested too)."""
    import inspect
    acc = []
    for obj in vars(mod).values():
        fns = [obj] if inspect.isfunction(obj) else \
            [v for v in vars(obj).values() if inspect.isfunction(v)] if inspect.isclass(obj) else []
        for f in fns:
            if getattr(f, "__module__", None) == mod.__name__:
                _str_consts(f.__code__, lit, acc)
    return acc


def test_crc_runtime_identifier_like_literals_are_one_interned_object():
    """The literal-call-site EQUIVALENT entries (drv_a 6f7013f4 L703, fc0013e1 L1005, 4b887207 L1007; drv_b 88624abf
    L1240, 7edb72ff L3265, the 'A' / 'B' stage names; tp b36fed4e L1526): every occurrence of these literals in the
    modules' code is the ONE interned object (CPython interns identifier-like str constants and caches length-1 strs),
    found by scanning the code objects, so no private function name is needed."""
    import cr_preflight
    import cr_timeout_policy
    want = {_drv(): ("cap_min_measurements", "module", "class", "lineno", "screening", "jobs", "builtins", "A", "B"),
            cr_preflight: ("screening",), cr_timeout_policy: ("adopted", "A", "B")}
    for mod, lits in want.items():
        for lit in lits:
            got = _module_consts(mod, lit)
            assert got, (mod.__name__, lit)
            assert all(c is sys.intern(lit) for c in got), (mod.__name__, lit)
