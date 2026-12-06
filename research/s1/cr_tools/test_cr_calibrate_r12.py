"""Task 15c-P3 round 12A: the SyntaxError / IndentationError / TabError import-invalid location rule (driver only),
as tightened by the Codex ruling s1_p3_r12_design_codex_ruling.md, section "Rule A".

A mutant that is a SyntaxError in the imported target never executes target code, so it has no `path:N: in <name>`
target location and no target frame. Its location is only (a) the rendered `E     File "<path>", line N` block after
the innermost location line (secondary veto evidence) and (b) the probe's `exception.syntax` fields, checked against
(c) the driver's own compile() of the hash-bound pre / post text (primary evidence). Fail closed, never raises.

Real evidence: the s1_trial 703a8c73 job records, copied read-only into fixtures_r12/ (provenance: C:/cr15c/w2/
s1_trial/session-000/jobs/703a8c73c7dc4f5b942f62c34c26adbf; s1_trial.py from C:/cr15c/src, sha 61edbed7...). The
fixtures run only in synthetic test roots (tmp_path), never against the frozen campaign."""
import functools
import hashlib
import inspect
import json
import os
from pathlib import Path

import pytest

import cr_guard
from test_cr_calibrate import _drv, sha, toy
from test_cr_calibrate_p2 import (CANON, _diag_halt, _frame, _gate, _rec, assert_halted_at, genuine_items, item,
                                  job_dir, psession, state)

FIX = Path(__file__).resolve().parent / "fixtures_r12"
JOB = "703a8c73c7dc4f5b942f62c34c26adbf"
REAL_COPY = f"C:\\cr15c\\w2\\s1_trial\\session-000\\copies\\{JOB}"
REAL_MOD = "research/s1/s1_trial.py"
START, END = [758, 75], [758, 76]
PRE_SHA = "61edbed7e4b651a2babbb3b88e5b2e3eaf3375f4c57a21687432f1c696ccff10"
BIG = 10 ** 6
SYN = ("SyntaxError", "IndentationError", "TabError")


def _fn(name):
    assert hasattr(_drv(), name), f"cr_calibrate.{name} exists"
    return getattr(_drv(), name)


def _ro(longrepr, *, module_rel=REAL_MOD, start=START, end=END, cap=BIG, copy_root=REAL_COPY):
    ro = _fn("rendered_origin")
    assert "copy_root" in inspect.signature(ro).parameters, "rendered_origin takes the job's copy root (r12 rule)"
    return ro(longrepr, module_rel, start, end, cap=cap, copy_root=copy_root)


def _real_errors():
    return json.loads((FIX / "703a8c73_nodes.json").read_text(encoding="utf-8"))["collect_errors"]


def _r0():
    return _real_errors()[0]["longrepr"]


@functools.lru_cache(maxsize=None)
def _pre():
    raw = (FIX / "s1_trial_pre.py.txt").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == PRE_SHA, "the fixture is the pinned C:/cr15c/src s1_trial.py"
    return raw.decode("utf-8")


def _post_bytes(pre_bytes: bytes, ln: int, c0: int, old: str, new: str) -> bytes:
    lines = pre_bytes.decode("utf-8").split("\n")
    assert lines[ln - 1][c0:c0 + len(old)] == old
    lines[ln - 1] = lines[ln - 1][:c0] + new + lines[ln - 1][c0 + len(old):]
    return "\n".join(lines).encode("utf-8")


# ------------------------------------------------------------------------------ a synthetic probe-shaped case
class Case:
    """A driver copy root <tmp>/m with the mutated file written as BYTES (so CRLF / non-ASCII stay real), the probe's
    syntax fields from compiling those bytes under the file's real path (what importlib reports, see the coordinate
    contract), post_text decoded as the driver does (read_source), post_sha of the file."""

    def __init__(self, tmp_path, pre: str, post_bytes: bytes, module_rel: str, start, end, *, sub="m"):
        self.root = tmp_path / sub
        self.file = self.root / Path(module_rel)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        self.file.write_bytes(post_bytes)
        self.pre, self.module_rel, self.start, self.end = pre, module_rel, list(start), list(end)
        self.post = _drv().read_source(self.file)
        self.post_sha = sha(self.file)
        real = os.path.realpath(self.file)
        try:
            compile(post_bytes, real, "exec", dont_inherit=True)
            raise AssertionError("the mutant compiles")
        except SyntaxError as exc:
            self.cls = type(exc).__name__
            self.syntax = {"filename": exc.filename, "lineno": exc.lineno, "offset": exc.offset}
        self.ln = self.syntax["lineno"]

    def rec(self, **kw):
        syn = kw.pop("syntax", self.syntax)
        cls = kw.pop("cls", self.cls)
        frames = kw.pop("frames", [_frame(rel=None, name="import_module", qual="import_module", flags=3)])
        rec = {"schema": "a3-t15cp2-probe/2", "mode": "mutated", "stage": "done", "imported": False,
               "module_rel": self.module_rel,
               "barrier": {"installed": True, "refusals": [], "scratch_roots": [str(self.root), "C:\\scratch"]},
               "exception": {"module": "builtins", "qualname": cls, "frames": frames, "syntax": syn}}
        for k, v in kw.items():
            rec[k] = v
        return rec

    def origins(self, n=1, **kw):
        snippet = self.post.split("\n")[self.ln - 1].lstrip(" \f")
        o = {"file": self.module_rel, "line": self.ln, "e_name": self.cls, "snippet": snippet}
        o.update(kw)
        return [dict(o, nodeid=f"t{i}.py") for i in range(n)]

    def gate(self, rec=None, *, names=None, origins=None, copy_root="default", post_sha=None, pre=None, post=None,
             start=None, end=None):
        names = [self.cls] if names is None else names
        return _fn("gate")(rec if rec is not None else self.rec(), module_rel=self.module_rel,
                           pre_text=self.pre if pre is None else pre, post_text=self.post if post is None else post,
                           post_sha=self.post_sha if post_sha is None else post_sha,
                           start=self.start if start is None else start, end=self.end if end is None else end,
                           collect_names=list(names),
                           rendered_origins=self.origins(len(names)) if origins is None else origins,
                           copy_root=str(self.root) if copy_root == "default" else copy_root)


def real_case(tmp_path):
    pre_b = (FIX / "s1_trial_pre.py.txt").read_bytes()
    return Case(tmp_path, _pre(), _post_bytes(pre_b, 758, 75, "*", "-"), REAL_MOD, START, END)


SMOD = "research/s1/s1_x.py"


def small(tmp_path, pre: str, ln: int, c0: int, old: str, new: str, *, crlf=False, sub="m"):
    post = _post_bytes(pre.encode("utf-8"), ln, c0, old, new)
    if crlf:
        post = post.replace(b"\n", b"\r\n")
    return Case(tmp_path, pre, post, SMOD, (ln, c0), (ln, c0 + len(old)), sub=sub)


DEF = "A = 1\n\n\ndef f(a, *, b=1):\n    return a\n"          # line 4: `*` at col 9 -> `-` is a SyntaxError


# ================================================================================ real 703a8c73 evidence
def test_r12_real_703a8c73_rendered_origins_pass_the_syntax_rule():
    snippet = "def invalidate_current(out: Path, reason: str, record: dict, mailbox=None, -, clock=None) -> None:"
    for e in _real_errors():
        ok, o = _ro(e["longrepr"])
        assert ok is True, o
        assert (o["file"], o["line"], o["e_name"], o["snippet"]) == (REAL_MOD, 758, "SyntaxError", snippet), o


def test_r12_real_703a8c73_job_copy_root_derivation():
    derive = _fn("job_copy_root")
    root = derive(Path(f"C:/cr15c/w2/s1_trial/session-000/jobs/{JOB}"), JOB)
    assert root is not None and Path(root) == Path(REAL_COPY), root
    assert derive(Path(f"C:/cr15c/w2/s1_trial/session-000/jobs/{JOB}"), "0" * 32) is None
    assert derive(Path(f"C:/cr15c/w2/s1_trial/session-000/other/{JOB}"), JOB) is None
    assert derive(Path("C:/x/jobs/..") , "..") is None


def test_r12_real_703a8c73_gate_passes_with_a_matching_probe_record(tmp_path):
    c = real_case(tmp_path)
    assert c.cls == "SyntaxError" and (c.syntax["lineno"], c.syntax["offset"]) == (758, 76)
    origins = [dict(o, nodeid=e["nodeid"]) for o, e in
               ((_ro(e["longrepr"])[1], e) for e in _real_errors())]
    ok, info = c.gate(names=["SyntaxError", "SyntaxError"], origins=origins)
    assert ok is True, info
    assert info["exception"] == "SyntaxError" and info["rendered_origins"] == [[REAL_MOD, 758], [REAL_MOD, 758]]
    assert info["error_columns"] == [758, 75, 76] and info["overlap"] is True


# ================================================================================ rendered_origin: the production
def _swap(text, old, new, count=1):
    assert old in text, old
    return text.replace(old, new, count)


FILE_LINE = f'E     File "{REAL_COPY}\\research\\s1\\s1_trial.py", line 758'
SNIP_LINE = "E       def invalidate_current("


@pytest.mark.parametrize("mutate,code", [
    # the File path: exactly <job copy root>\<module_rel>
    (lambda t: _swap(t, "\\research\\s1\\s1_trial.py\"", "\\research\\s1\\s1_collect.py\""), "syntax_file_not_target"),
    (lambda t: _swap(t, "copies\\" + JOB, "copies\\" + "f" * 32), "syntax_file_not_target"),
    (lambda t: _swap(t, REAL_COPY + "\\", ""), "syntax_file_not_target"),
    (lambda t: _swap(t, "copies\\" + JOB + "\\research", "copies\\" + JOB + "\\x\\..\\research"), "syntax_file_not_target"),
    (lambda t: _swap(t, "copies\\" + JOB + "\\research", "copies\\" + JOB + "\\.\\research"), "syntax_file_not_target"),
    (lambda t: _swap(t, "\\research\\s1\\s1_trial.py\"", "/research/s1/s1_trial.py\""), "syntax_file_not_target"),
    (lambda t: _swap(t, 'File "C:', 'File "\\\\?\\C:'), "syntax_file_not_target"),
    (lambda t: _swap(t, "\\research\\s1\\s1_trial.py\"", "\\research\\s1\\s1_trial.py.\""), "syntax_file_not_target"),
    (lambda t: _swap(t, 'File "C:\\cr15c', 'File "Cr15c'), "syntax_file_not_target"),
    (lambda t: _swap(t, "s1_trial\\session-000\\copies", "s1_trial\\session-000\\quarantine"), "syntax_file_not_target"),
    # the line
    (lambda t: _swap(t, '", line 758', '", line 759'), "line_outside_span"),
    (lambda t: _swap(t, '", line 758', '", line 75x'), "syntax_file_malformed"),
    (lambda t: _swap(t, '", line 758', '" line 758'), "syntax_file_malformed"),
    (lambda t: _swap(t, '", line 758', '", line 0758'), "syntax_file_malformed"),
    # the block's shape
    (lambda t: "\n".join(ln for ln in t.split("\n") if "File \"" not in ln), "syntax_"),
    (lambda t: _swap(t, FILE_LINE, FILE_LINE + "\n" + FILE_LINE), "syntax_production"),
    (lambda t: _swap(t, FILE_LINE, FILE_LINE + "\n" + FILE_LINE.replace("line 758", "line 757")), "syntax_production"),
    (lambda t: _swap(t, SNIP_LINE, 'E       File "' + REAL_COPY + '\\research\\s1\\s1_trial.py", line 758\n' + SNIP_LINE),
     "syntax_production"),
    (lambda t: _swap(t, "E       def invalidate_current(out", 'E       File "x", line 758  # out'), "syntax_production"),
    (lambda t: _swap(t, "E       def invalidate_current(out", "E       SyntaxError: spoof(out"), "syntax_production"),
    (lambda t: _swap(t, "E                                 ", "E       x                         "), "syntax_production"),
    (lambda t: "\n".join("E     ^" if ln.rstrip("^").strip() == "E" else ln for ln in t.split("\n")),
     "syntax_production"),                                                       # a caret line under 7 spaces
    (lambda t: t + "\nE   SyntaxError: again", "syntax_production"),
    (lambda t: t + "\n", "syntax_production"),
    (lambda t: _swap(t, "    import s1_trial\n", "    import s1_trial\n    more = 1\n"), "syntax_production"),
    (lambda t: _swap(t, "    import s1_trial\n", ""), "syntax_production"),
    (lambda t: _swap(t, "research\\s1\\s1_collect.py:16: in <module>",
                     "E   NameError: earlier\n\nDuring handling of the above exception, another exception occurred:\n\n"
                     "research\\s1\\s1_collect.py:16: in <module>"), "syntax_chained"),
    (lambda t: _swap(t, "research\\s1\\s1_collect.py:16: in <module>",
                     "E   NameError: earlier\nresearch\\s1\\s1_collect.py:16: in <module>"), "syntax_production"),
    (lambda t: _swap(t, "E   SyntaxError: invalid syntax", "E   SyntaxError invalid syntax"), "e_line_missing"),
    (lambda t: _swap(t, "E   SyntaxError: invalid syntax", "E  SyntaxError: invalid syntax"), "syntax_production"),
    # the location lines
    (lambda t: _swap(t, "research\\s1\\s1_collect.py:16: in <module>",
                     "research\\s1\\s1_collect.py:16: in <module>\n    x\nresearch\\s1\\s1_trial.py:758: in <module>"),
     "target_location"),
    (lambda t: t.replace("\n", "\r", 1), "ambiguous_format"),
    (lambda t: _swap(t, "import s1_trial", "import s1_trial\x85"), "ambiguous_format"),
    (lambda t: "\n".join(ln for ln in t.split("\n") if ln.startswith("E ")), "no_location_line"),
    (lambda t: _swap(t, "research\\s1\\s1_collect.py:16: in <module>", "research\\s1\\s1_collect.py:x: in <module>"),
     "unparseable_location"),
])
def test_r12_rendered_origin_syntax_negatives_halt(mutate, code):
    ok, o = _ro(mutate(_r0()))
    assert ok is False and o["why"].startswith(code), o


def test_r12_rendered_origin_truncated_and_copy_root_missing_halt():
    t = _r0()
    ok, o = _ro(t, cap=len(t))
    assert ok is False and o["why"].startswith("truncated"), o
    for root in (None, "", 7):
        ok, o = _ro(t, copy_root=root)
        assert ok is False and o["why"].startswith("syntax_copy_root"), o
    ok, o = _ro(t, copy_root="relative\\copies\\" + JOB)
    assert ok is False and o["why"].startswith("syntax_file_not_target"), o


def _render(cls, snippet, *, caret=True, path=REAL_COPY + "\\research\\s1\\s1_trial.py", line=758):
    head = "research\\s1\\s1_tests\\test_x.py:3: in <module>\n    import s1_trial\n"
    body = f'E     File "{path}", line {line}\nE       {snippet}\n'
    return head + body + ("E           ^\n" if caret else "") + f"E   {cls}: msg"


@pytest.mark.parametrize("cls,caret", [("IndentationError", False), ("TabError", True), ("SyntaxError", False)])
def test_r12_rendered_origin_each_syntax_class(cls, caret):
    ok, o = _ro(_render(cls, "\tb = 2", caret=caret))
    assert ok is True and o["e_name"] == cls and o["snippet"] == "\tb = 2", o


def test_r12_rendered_origin_non_syntax_unchanged():
    """A non-syntax E-name never takes the syntax production: the innermost `in <name>` location (the importer)
    halts exactly as before, and a well-formed target trace still passes."""
    ok, o = _ro(_swap(_r0(), "E   SyntaxError: invalid syntax", "E   TypeError: x"))
    assert ok is False and o["why"].startswith("innermost_not_target"), o
    good = "research\\s1\\s1_tests\\test_x.py:1: in <module>\n    import s1_x\nresearch\\s1\\s1_x.py:4: in <module>\n" \
           "    X = 1\nE   TypeError: x"
    ok, o = _ro(good, module_rel=SMOD, start=[4, 1], end=[4, 2])
    assert ok is True and o["file"] == SMOD and "snippet" not in o, o


# ================================================================================ gate: probe file, coordinates
def test_r12_gate_probe_filename_must_be_the_drivers_own_mutated_copy(tmp_path):
    c = real_case(tmp_path)
    other = c.root.parent / "c"                                         # the control copy, never the target
    (other / "research" / "s1").mkdir(parents=True)
    (other / "research" / "s1" / "s1_trial.py").write_bytes(c.file.read_bytes())
    dep = c.root / "research" / "s1" / "s1_collect.py"
    dep.write_text("x = (\n", encoding="utf-8")
    real = os.path.realpath(c.file)
    for fn in (str(dep), os.path.realpath(other / "research" / "s1" / "s1_trial.py"), REAL_COPY + "\\research\\s1\\s1_trial.py",
               "research\\s1\\s1_trial.py", None, 7, real.replace("\\research", "\\x\\..\\research"),
               real.replace("\\", "/"), "\\\\?\\" + real):
        ok, info = c.gate(c.rec(syntax=dict(c.syntax, filename=fn)))
        assert ok is False and info["why"].startswith("syntax_filename"), (fn, info)
    # the record's self-reported scratch_roots are never the authority: the driver's copy root decides
    ok, info = c.gate(copy_root=str(other))
    assert ok is False and info["why"].startswith("syntax_filename"), info
    for root in (None, ""):
        ok, info = c.gate(copy_root=root)
        assert ok is False and info["why"].startswith("syntax_filename"), info
    ok, info = c.gate(c.rec(module_rel="research/s1/s1_collect.py"))
    assert ok is False and info["why"].startswith("syntax_filename"), info


def test_r12_gate_probe_file_hash_must_be_post_sha(tmp_path):
    c = real_case(tmp_path)
    ok, info = c.gate(post_sha="0" * 64)
    assert ok is False and info["why"].startswith("syntax_filename") and "sha256" in info["why"], info
    c.file.write_bytes(c.file.read_bytes() + b"\n# changed after hashing\n")
    ok, info = c.gate()
    assert ok is False and "sha256" in info["why"], info


def test_r12_gate_probe_file_through_a_junction_halts(tmp_path):
    winapi = pytest.importorskip("_winapi")
    c = real_case(tmp_path)
    link = tmp_path / "j"
    try:
        winapi.CreateJunction(str(c.root), str(link))
    except OSError as e:                                                # pragma: no cover - platform dependent
        pytest.skip(f"no junction: {e}")
    try:
        via = str(link / "research" / "s1" / "s1_trial.py")
        ok, info = c.gate(c.rec(syntax=dict(c.syntax, filename=via)), copy_root=str(link))
        assert ok is False and info["why"].startswith("syntax_filename"), info
    finally:
        os.rmdir(link)                                                  # the junction only, never its target
    # a junction INSIDE the copy root, on the target's path: textually <root>\research\s1\s1_trial.py, contained,
    # same bytes - but the path is not the file itself
    inner = c.root / "real_research"
    (c.root / "research").rename(inner)
    winapi.CreateJunction(str(inner), str(c.root / "research"))
    try:
        ok, info = c.gate()
        assert ok is False and info["why"].startswith("syntax_filename") and "junction" in info["why"], info
    finally:
        os.rmdir(c.root / "research")


def test_r12_gate_pre_text_must_compile(tmp_path):
    c = real_case(tmp_path)
    ok, info = c.gate(pre=_pre().replace("import ", "import import ", 1))
    assert ok is False and info["why"].startswith("syntax_pre_invalid"), info


def test_r12_gate_post_text_that_compiles_halts(tmp_path):
    c = real_case(tmp_path)
    post = _post_bytes(_pre().encode("utf-8"), 758, 75, "*", "/").decode("utf-8")   # positional-only: valid
    ok, info = c.gate(post=post)
    assert ok is False and info["why"].startswith("syntax_post_compiles"), info


@pytest.mark.parametrize("key,vals,code", [
    ("lineno", (757, None, "758", True, 758.0), "syntax_lineno"),
    ("offset", (75, 77, 78, None, "76", True), "syntax_offset"),            # 78 = a UTF-8 byte column elsewhere
    ("end_offset", (78, None), "syntax_offset"),
    ("end_lineno", (757,), "syntax_offset"),
])
def test_r12_gate_probe_coordinates_must_equal_the_recompute(tmp_path, key, vals, code):
    c = real_case(tmp_path)
    for v in vals:
        ok, info = c.gate(c.rec(syntax=dict(c.syntax, **{key: v})))
        assert ok is False and info["why"].startswith(code), (key, v, info)
    ok, info = c.gate(c.rec(syntax=dict(c.syntax, end_lineno=758, end_offset=77)))
    assert ok is True, info


def test_r12_gate_non_ascii_and_crlf_use_character_columns(tmp_path):
    pre = 'A = 1\n\n\ndef f(a="\u00e9\u00e9", *, b=1):\n    return a\n'
    c = small(tmp_path, pre, 4, 14, "*", "-", crlf=True)
    assert c.file.read_bytes().count(b"\r\n") == 5 and "\r" not in c.post
    assert (c.syntax["lineno"], c.syntax["offset"]) == (4, 15), c.syntax   # characters (bytes would be 17)
    ok, info = c.gate()
    assert ok is True and info["error_columns"] == [4, 14, 15], info
    ok, info = c.gate(c.rec(syntax=dict(c.syntax, offset=17)))           # a byte offset: never converted
    assert ok is False and info["why"].startswith("syntax_offset"), info


def test_r12_gate_unsupported_coordinates_halt():
    coords = _fn("_syntax_coordinates")
    post = "def f(a, -, b=1):\n    return a\n"

    class E:
        def __init__(self, ln, off, eln, eoff):
            self.lineno, self.offset, self.end_lineno, self.end_offset = ln, off, eln, eoff
    assert coords(E(1, 10, 1, 11), post) == ((9, 10), None)
    assert coords(E(1, 1, 1, -1), post) == ((0, 1), None) and coords(E(1, 1, 1, 0), post) == ((0, 1), None)
    for bad in (E(1, 10, 2, 3), E(1, 10, 1, 10), E(1, 10, 1, 5), E(1, 0, 1, 2), E(1, 40, 1, 41), E(0, 1, 0, 2),
                E(3, 1, 3, 2), E(1, None, 1, 2), E(1, 10, None, 11), E(1, 10, 1, None), E(True, 10, 1, 11)):
        cols, why = coords(bad, post)
        assert cols is None and why, (vars(bad), cols)


def test_r12_gate_line_outside_span_unlocalized_and_multiple_changes_halt(tmp_path):
    c = small(tmp_path, DEF, 4, 9, "*", "-")
    ok, info = c.gate(start=[3, 0], end=[3, 1])
    assert ok is False and info["why"].startswith("syntax_line_outside_span"), info
    ok, info = c.gate(start=[4, 0], end=[4, 3])                          # the change is outside the item's span
    assert ok is False and info["why"].startswith("not_localized"), info
    two = tmp_path / "two"
    c2 = Case(two, DEF, DEF.replace("A = 1", "A = 2").replace("a, *,", "a, -,").encode("utf-8"), SMOD, (4, 9), (4, 10))
    ok, info = c2.gate()
    assert ok is False and info["why"].startswith("not_localized"), info


def test_r12_gate_offset_must_overlap_the_mutated_span(tmp_path):
    """`x = 1 + 2` with `+` -> `=`: the compiler reports 'cannot assign to literal' at the `1` ([4, 5)), on the mutated
    line but outside the mutated column [6, 7): halt - no broadening to the line / header."""
    c = small(tmp_path, "x = 1 + 2\n", 1, 6, "+", "=")
    assert (c.syntax["lineno"], c.syntax["offset"]) == (1, 5), c.syntax
    ok, info = c.gate()
    assert ok is False and info["why"].startswith("syntax_no_overlap"), info
    z = small(tmp_path / "z", "Y = f(1)\n", 1, 5, "(", "[")            # end_offset == offset: an unsupported shape
    ok, info = z.gate()
    assert ok is False and info["why"].startswith("syntax_coordinates_unsupported"), info


def test_r12_gate_target_frame_and_class_checks(tmp_path):
    c = real_case(tmp_path)
    frames = [_frame(rel=None, name="import_module", qual="import_module", flags=3), _frame(rel=REAL_MOD)]
    ok, info = c.gate(c.rec(frames=frames))
    assert ok is False and info["why"].startswith("syntax_target_frame"), info
    ok, info = c.gate(names=["SyntaxError", "IndentationError"], origins=c.origins(2))
    assert ok is False and "inconsistent" in info["why"], info
    ok, info = c.gate(c.rec(cls="IndentationError"), names=["IndentationError"],
                      origins=c.origins(1, e_name="IndentationError"))
    assert ok is False and info["why"].startswith("syntax_class_mismatch"), info
    ok, info = c.gate(origins=c.origins(1, e_name="IndentationError"))
    assert ok is False and "rendered_veto" in info["why"], info


def test_r12_gate_rendered_origin_line_and_snippet_must_match_the_mutated_source(tmp_path):
    c = real_case(tmp_path)
    for kw in ({"line": 757}, {"snippet": "def invalidate_current(out: Path):"}, {"snippet": None},
               {"file": "research/s1/s1_collect.py"}):
        ok, info = c.gate(origins=c.origins(1, **kw))
        assert ok is False and "rendered_veto" in info["why"], (kw, info)
    ok, info = c.gate(origins=[])
    assert ok is False and "rendered_veto" in info["why"], info


def test_r12_gate_barrier_import_and_record_still_checked(tmp_path):
    c = real_case(tmp_path)
    for rec, code in ((c.rec(barrier={"installed": True, "refusals": [{"event": "open"}]}), "barrier_refusal"),
                      (c.rec(barrier={"installed": False, "refusals": []}), "barrier_not_installed"),
                      (c.rec(imported=True), "imported_clean")):
        ok, info = c.gate(rec)
        assert ok is False and info["why"].startswith(code), info
    for syn in (None, [], "x", {"filename": None}):
        ok, info = c.gate(c.rec(syntax=syn))
        assert ok is False and info["why"].startswith("syntax"), (syn, info)


@pytest.mark.parametrize("cls,pre,ln,c0,old,new", [
    ("IndentationError", "a = 1\nb = 2\n", 2, 0, "b", " b"),
    ("TabError", "if 1:\n        a = 1\n        b = 2\n", 3, 0, "        ", "\t"),
    ("SyntaxError", DEF, 4, 9, "*", "-"),
])
def test_r12_gate_each_syntax_class(tmp_path, cls, pre, ln, c0, old, new):
    c = small(tmp_path, pre, ln, c0, old, new)
    assert c.cls == cls, c.cls
    ok, info = c.gate()
    assert ok is True, info
    other = [x for x in SYN if x != cls][0]
    ok, info = c.gate(c.rec(cls=other), names=[other], origins=c.origins(1, e_name=other))
    assert ok is False and info["why"].startswith("syntax_class_mismatch"), info


def test_r12_gate_non_syntax_takes_the_frame_path_unchanged():
    ok, info = _gate(_rec([_frame(rel=None, name="import_module"), _frame()]))
    assert ok is True and info["overlap"] is True and "syntax_recomputed" not in info, info
    ok, info = _gate(_rec([_frame(rel=None, name="<frozen>")], qual="SyntaxError"))
    assert ok is False and "syntax" in info["why"], info
    ok, info = _gate(_rec([_frame()], qual="SyntaxError", module="pkg"), names=("pkg.SyntaxError",))
    assert ok is True and "syntax_recomputed" not in info, info          # not the builtin: the frame path


# ================================================================================ wired: qualify -> probe -> gate
WSRC = 'A = 1\n\n\ndef f(a="é", *, b=1):\n    return a\n'            # line 4: `*` at char col 13 (byte col 14)
WITEM = item("j05", "core/ReplaceBinaryOperator_Mul_Sub", 0, (4, 13), (4, 14))
WSNIP = 'def f(a="\u00e9", -, b=1):'


def wtoy(tmp_path, src=WSRC, it=WITEM):
    return toy(tmp_path, items=genuine_items(special={"j05": it}), module_src=src, completion=False)


def syntax_err(*, line=4, snippet=WSNIP, cls="SyntaxError", path_edit=None, extra=None):
    """The guard-shaped collection error for a syntax-class mutant, rendered under the ORIGINAL job's copy root
    (<session>/copies/<job>), exactly in the admitted production."""
    def make(jd, job):
        from test_cr_calibrate_p2 import collection_error
        path = str(Path(jd).parent.parent / "copies" / job / "research" / "s1" / "s1_x.py")
        path = path_edit(path) if path_edit else path
        text = ("research\\s1\\s1_tests\\test_x.py:1: in <module>\n    import s1_x\n"
                f'E     File "{path}", line {line}\nE       {snippet}\nE                   ^\nE   {cls}: invalid syntax')
        if extra:
            text = extra(text)
        return collection_error(jd, job, errors=[{"nodeid": "research/s1/s1_tests/test_x.py", "longrepr": text}])
    return make


def test_r12_wired_a_syntax_mutant_is_an_import_invalid_candidate(tmp_path):
    """The whole path on a synthetic root: qualify (rendered production under the job copy root) -> the real
    contained probe pair (control, then the CR-mutated copy raising SyntaxError at import) -> gate (driver compile,
    probe file = <dg>/m target with post_sha, coordinates equal) -> NONKILL disposition -> accounting."""
    wtoy(tmp_path)
    calls, log = [], []
    rep = psession(tmp_path, {"j05": syntax_err()}, calls=calls, log=log)
    assert rep["stop"] is None, rep["stop"]
    assert [c["mode"] for c in log] == ["control", "mutated"]
    st = state(tmp_path)
    r = st["results"]["j05"]
    assert st["labels"]["j05"] == "error" and r["driver_disposition"] == "import-invalid-candidate"
    assert r["policy"]["halt"] is False and r["policy"]["canonical_reason"] == CANON
    d = json.loads((job_dir(tmp_path) / "dg" / "disposition.json").read_text(encoding="utf-8"))
    assert d["driver_disposition"] == "import-invalid-candidate" and d["nonkill"] is True
    g = d["gate"]
    assert g["exception"] == "SyntaxError" and g["error_columns"] == [4, 13, 14] and g["overlap"] is True, g
    assert g["syntax_record"]["lineno"] == 4 and g["syntax_record"]["offset"] == 14, g    # characters (bytes: 15)
    mut = json.loads(Path(d["records"]["mutated"]["path"]).read_text(encoding="utf-8"))
    assert os.path.normcase(mut["exception"]["syntax"]["filename"]) == os.path.normcase(
        os.path.realpath(job_dir(tmp_path) / "dg" / "m" / "research" / "s1" / "s1_x.py"))
    assert not any(f.get("rel") == SMOD for f in mut["exception"]["frames"])
    acc = rep["accounting"]
    assert acc["import_invalid_candidates"] == ["j05"] and acc["nonkill"] is True
    assert acc["items"]["j05"]["probe"] is True


def _halts_before_diagnosis(tmp_path, rep, calls, log):
    assert_halted_at(tmp_path, rep, calls)
    assert log == [] and not (job_dir(tmp_path) / "dg").exists(), "no diagnosis child for a non-qualifying item"


@pytest.mark.parametrize("spec", [
    {"path_edit": lambda p: p.replace("\\copies\\j05\\", "\\copies\\j04\\")},          # another job's copy
    {"path_edit": lambda p: p.replace("s1_x.py", "s1_dep.py")},                      # an external module
    {"line": 3},                                                                     # outside the span
    {"extra": lambda t: t.replace("E     File", "E     File \"x\", line 4\nE     File")},
    {"extra": lambda t: "E   NameError: n\n\nDuring handling of the above exception, another exception occurred:"
                        "\n\n" + t},
])
def test_r12_wired_a_bad_rendering_halts_as_today_with_no_diagnosis(tmp_path, spec):
    wtoy(tmp_path)
    calls, log = [], []
    rep = psession(tmp_path, {"j05": syntax_err(**spec)}, calls=calls, log=log)
    _halts_before_diagnosis(tmp_path, rep, calls, log)
    assert "rendered-trace veto" in json.loads((job_dir(tmp_path) / "policy_result.json").read_text(
        encoding="utf-8"))["diagnosis"]["why"]


@pytest.mark.parametrize("edit", ["raw_timeout", "guard_cleanup"])
def test_r12_wired_raw_timeout_or_failed_cleanup_halts_as_today(tmp_path, edit):
    wtoy(tmp_path)
    calls, log = [], []
    base = syntax_err()

    def make(jd, job):
        res = base(jd, job)
        if edit == "raw_timeout":
            res["raw"] = dict(res["raw"], cr_timeout=True)
        else:
            side = json.loads((jd / "guard.json").read_text(encoding="utf-8"))
            side["cleanup"] = {"verified": False}
            (jd / "guard.json").write_text(json.dumps(side), encoding="utf-8")
        return res
    rep = psession(tmp_path, {"j05": make}, calls=calls, log=log)
    assert_halted_at(tmp_path, rep, calls)
    assert log == [] and not (job_dir(tmp_path) / "dg" / "disposition.json").exists()


@pytest.mark.parametrize("bad", ["timed_out", "cleanup"])
def test_r12_wired_a_probe_timeout_or_cleanup_failure_halts(tmp_path, bad):
    wtoy(tmp_path)
    calls, log = [], []

    def fake(m, cmd, kw):
        if m != "mutated":
            return None
        r = cr_guard.run_contained(cmd, **kw)
        if bad == "timed_out":
            r.update(timed_out=True, rc=None)
        else:
            r["cleanup"] = dict(r["cleanup"], verified=False)
        return r
    rep = psession(tmp_path, {"j05": syntax_err()}, calls=calls, log=log, fake=fake)
    _diag_halt(tmp_path, rep, calls, "mutated")


def test_r12_wired_a_forged_syntax_text_for_a_mutant_that_compiles_halts(tmp_path):
    """The rendered text claims a SyntaxError at the target, but the CR mutant (`*` -> `-` in an expression) is
    valid syntax: the re-applied mutant imports or raises something else - never a syntax pass."""
    src = "A = 1\n\n\nB = 2 * 3\n"
    it = item("j05", "core/ReplaceBinaryOperator_Mul_Sub", 0, (4, 6), (4, 7))
    wtoy(tmp_path, src=src, it=it)
    calls, log = [], []
    rep = psession(tmp_path, {"j05": syntax_err(snippet="B = 2 - 3")}, calls=calls, log=log)
    _diag_halt(tmp_path, rep, calls, "imported")


def test_r12_wired_a_snippet_that_is_not_the_mutated_line_halts(tmp_path):
    wtoy(tmp_path)
    calls, log = [], []
    rep = psession(tmp_path, {"j05": syntax_err(snippet="def f(a, -, b=1):")}, calls=calls, log=log)
    halt = _diag_halt(tmp_path, rep, calls, "rendered_veto")
    assert "rendered_veto" in halt["why"], halt


def test_r12_wired_the_old_driver_halts_the_same_records(tmp_path):
    """Negative on the old contract: 5c512fd's rendered veto took the innermost `in <name>` location, the importer;
    the new qualify passes the real records only through the syntax production (this pins that the importer
    location is not what passes)."""
    ok, o = _ro(_swap(_r0(), "E   SyntaxError: invalid syntax", "E   NameError: invalid syntax"))
    assert ok is False and o["why"] == "innermost_not_target: research/s1/s1_collect.py:16", o


# ================================================================================ Hypothesis
hyp = pytest.importorskip("hypothesis")
st = hyp.strategies


@hyp.settings(max_examples=300, deadline=None, derandomize=True, database=None)
@hyp.given(st.text(alphabet=st.sampled_from(list('E File"line,:0123456789\\/ \n\r.inSyntaxError<>_^') + ["\x85"]),
                   max_size=400))
def test_r12_hypothesis_malformed_longrepr_never_raises(text):
    for t in (text, _r0()[: len(text)] + text, text + _r0()[-200:], _r0().replace("758", text[:5], 1)):
        ok, o = _ro(t)
        assert ok in (True, False) and isinstance(o, dict)


@hyp.settings(max_examples=60, deadline=None, derandomize=True, database=None)
@hyp.given(st.one_of(st.none(), st.integers(), st.text(max_size=20), st.lists(st.integers(), max_size=3),
                     st.dictionaries(st.sampled_from(["filename", "lineno", "offset", "end_lineno", "end_offset"]),
                                     st.one_of(st.none(), st.integers(-5, 2000), st.text(max_size=30)))))
def test_r12_hypothesis_malformed_syntax_record_never_raises(tmp_path_factory, syn):
    c = _hyp_case(tmp_path_factory)
    ok, info = c.gate(c.rec(syntax=syn))
    assert ok in (True, False) and isinstance(info, dict)


_HC = {}


def _hyp_case(factory):
    if "c" not in _HC:
        _HC["c"] = small(factory.mktemp("r12hyp"), DEF, 4, 9, "*", "-")
    return _HC["c"]
