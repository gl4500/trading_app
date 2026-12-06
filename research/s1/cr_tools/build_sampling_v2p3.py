"""A3 Task 15c-P3 round 12D (continuation D, R1 + amendment 1): the successor plan plans/sampling_v2p3.json, REBOUND
from the frozen G1 plan plans/sampling_v2p2.json - never resampled, never written over it.

plans/sampling_v2p2.json (sha256 04985158...) is executed history: G1's stage records and the s1_trial report bind
exactly those bytes at that path. The round 12D driver has new bytes, so the successor GO needs a distinctly
identified plan that pins it. This tool writes that plan; the ONLY differences from its predecessor are:

 * top level: schema (cr_calibrate.P3_PLAN_SCHEMA), plan_version (cr_calibrate.P3_PLAN_VERSION), status, rebinder
   (this file's sha256) and predecessor_plan {path: the predecessor's file name in the same directory, sha256};
 * driver.sha256 (the new driver) and timeout_policy.sha256 (the policy module, because round 12D changes it).

Everything else - config order, samples, eligibility, strata, inventories, roots, the measurement floor, the
budgets, the probe, the classifier, scope, source and predecessor halt root - is asserted equal to the predecessor
(and the driver's plan_pin_problems re-checks the same allowlist at every gate). Read-only on its input.

usage:  build_sampling_v2p3.py --old plans/sampling_v2p2.json --out plans/sampling_v2p3.json
"""
import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

import cr_calibrate as drv

PREDECESSOR_NAME = "sampling_v2p2.json"
PREDECESSOR_SHA256 = "04985158b23e6137a8f3d50102f525c7e3b6dcf39f78e2e6d66a8633bf3299a8"
REBINDER_REL = "research/s1/cr_tools/build_sampling_v2p3.py"
CHANGED_TOP = ("schema", "plan_version", "status", "rebinder", "predecessor_plan")
CHANGED_NESTED = {"driver": ("sha256",), "timeout_policy": ("sha256",)}


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rebind(old: dict, *, old_rel: str, old_sha256: str) -> dict:
    """The successor plan from a v2p2 plan: only CHANGED_TOP and CHANGED_NESTED differ; the rest is asserted equal."""
    assert old.get("schema") == drv.P2_PLAN_SCHEMA and old.get("plan_version") == drv.P2_PLAN_VERSION, "a v2p2 plan"
    assert "predecessor_plan" not in old, "one hop: the predecessor is not itself a successor plan"
    assert "/" not in old_rel and "\\" not in old_rel, "the predecessor is named by its file name in the same directory"
    new = copy.deepcopy(old)
    new["schema"], new["plan_version"] = drv.P3_PLAN_SCHEMA, drv.P3_PLAN_VERSION
    new["status"] = ("PLAN FOR REVIEW (round 12D successor of the G1 plan; driver / policy-module bindings only) - no "
                     "calibration, resume, retry or new-root execution GO is implied")
    new["rebinder"] = {"rel": REBINDER_REL, "sha256": sha(__file__)}
    new["predecessor_plan"] = {"path": old_rel, "sha256": old_sha256}
    new["driver"]["sha256"] = sha(drv.__file__)
    new["timeout_policy"]["sha256"] = drv.policy_module_pin()["sha256"]
    assert new["driver"] == dict(old["driver"], sha256=sha(drv.__file__))
    assert new["driver"]["policy_version"] == drv.POLICY_VERSION and new["driver"]["schema"] == drv.SCHEMA
    assert new["timeout_policy"] == drv.policy_module_pin(), "the module pin is the running module's"
    assert new["probe"]["sha256"] == sha(drv.PROBE_PATH), "the probe bytes are unchanged (not rebound)"
    for k in set(old) | set(new):
        if k in CHANGED_TOP:
            continue
        a, b = new.get(k), old.get(k)
        if k in CHANGED_NESTED:
            a = {x: y for x, y in a.items() if x not in CHANGED_NESTED[k]}
            b = {x: y for x, y in b.items() if x not in CHANGED_NESTED[k]}
        assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True), k
    return new


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="build_sampling_v2p3.py")
    ap.add_argument("--old", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    old_p, out = Path(a.old), Path(a.out)
    assert old_p.name == PREDECESSOR_NAME and sha(old_p) == PREDECESSOR_SHA256, \
        f"{old_p} is not the frozen G1 plan {PREDECESSOR_SHA256}"
    assert out.resolve() != old_p.resolve() and out.resolve().parent == old_p.resolve().parent, \
        "written next to (never over) the predecessor"
    new = rebind(json.loads(old_p.read_text(encoding="utf-8")), old_rel=PREDECESSOR_NAME,
                 old_sha256=PREDECESSOR_SHA256)
    out.write_bytes((json.dumps(new, indent=1) + "\n").encode("utf-8"))
    assert sha(old_p) == PREDECESSOR_SHA256, "the predecessor plan is untouched"
    assert drv.plan_pin_problems(json.loads(out.read_text(encoding="utf-8")), out) == [], "the pins hold"
    print(json.dumps({"old": str(old_p), "old_sha256": PREDECESSOR_SHA256, "out": str(out), "sha256": sha(out),
                      "driver_sha256": new["driver"]["sha256"],
                      "timeout_policy_sha256": new["timeout_policy"]["sha256"],
                      "changed": list(CHANGED_TOP) + [f"{k}.{v}" for k, vs in CHANGED_NESTED.items() for v in vs]},
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
