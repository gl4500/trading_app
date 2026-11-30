"""A3 Task 15c-P3 fix round 3 (Codex review d790204 R2 + ruling c33b0e84 "Plan binding"): the policy/2 prospective
calibration plan plans/sampling_v2p2.json, REBOUND from the historical plan - never resampled.

The historically referenced plan plans/sampling_v2.json (schema a3-t15cp2-sampling/2, sha256 89457cfa...; the blob
of base 7ddcaf5) stays IMMUTABLE at its original path: the legacy bridge (cr_timeout_policy.LEGACY_BRIDGES) and the
s1_journal / s1_locks reports reference exactly those bytes there. The policy/2 driver needs a plan that binds ITS
code, including the timeout-policy module, so this tool writes a NEW, distinctly identified plan:

 * changed (bindings only): schema (cr_calibrate.P2_PLAN_SCHEMA), plan_version (cr_calibrate.P2_PLAN_VERSION), status,
   driver (the policy/2 driver sha256 / policy version), timeout_policy (cr_timeout_policy.py rel + sha256 +
   versions), rebinder (this file's sha256), supersedes (the historical path + sha256 + why);
 * frozen (asserted byte-for-byte equal as JSON values): every config entry (sample ids and order, eligibility,
   strata counts / allocations, kept order, inventory / filtered / source hashes, pre-flight records), the
   selection rule (no randomness: there is no seed), the classifier, scope, source, bounds, predecessor, planned
   root and the original builder identity. The probe binding is restated and asserted equal.

Read-only on its input (the historical plan's bytes); it reads nothing under C:/cr15c. The driver's validate_plan
still recomputes every frozen field from the --src-root at each session.

usage:  build_sampling_v2p2.py --old plans/sampling_v2.json --out plans/sampling_v2p2.json
"""
import argparse
import copy
import hashlib
import json
import sys
from pathlib import Path

import cr_calibrate as drv

HISTORICAL_REL = "research/s1/cr_tools/plans/sampling_v2.json"
HISTORICAL_SHA256 = "89457cfac0f80560b5dd670318f6eb3de9210eb03df5c57f844032efa8a39d8c"
REBINDER_REL = "research/s1/cr_tools/build_sampling_v2p2.py"
REASON = ("policy/2 (TIMEOUT_NONKILL, 15c-P3) changes the driver bytes and adds the timeout-policy module, which the "
          "historical plan cannot bind; Codex review d790204 R2 and ruling c33b0e84 (Plan binding) require a "
          "distinctly identified prospective plan pinning cr_timeout_policy.py as well as the driver / probe / "
          "classifier, with the historical plan kept immutable at its original path. Bindings only: the frozen "
          "sample ids / order / eligibility / strata / selection rule are unchanged (no resampling, top-up or "
          "reselection)")
CHANGED = ("schema", "plan_version", "status", "driver", "timeout_policy", "rebinder", "supersedes")
FROZEN = ("algorithm_revision", "purpose", "scope", "source", "classifier", "selection", "configs", "eligible_total",
          "diagnostic_children_ceiling", "eligibility", "probe", "builder", "bounds", "predecessor", "planned_root")


def sha(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rebind(old: dict, *, old_rel: str, old_sha256: str) -> dict:
    """The policy/2 plan from a historical a3-t15cp2-sampling/2 plan: only CHANGED differ; FROZEN are asserted equal."""
    assert old.get("schema") == drv.PLAN_SCHEMA and old.get("plan_version") == 2, "a historical v2 plan"
    new = copy.deepcopy(old)
    new["schema"], new["plan_version"] = drv.P2_PLAN_SCHEMA, drv.P2_PLAN_VERSION
    new["status"] = ("PLAN FOR REVIEW (policy/2 rebinding of the historical plan; bindings only) - no calibration, "
                     "resume, retry or new-root execution GO is implied")
    new["driver"] = {"rel": "research/s1/cr_tools/cr_calibrate.py", "sha256": sha(drv.__file__),
                     "policy_version": drv.POLICY_VERSION, "schema": drv.SCHEMA}
    new["timeout_policy"] = drv.policy_module_pin()
    new["rebinder"] = {"rel": REBINDER_REL, "sha256": sha(__file__)}
    new["supersedes"] = {"path": old_rel, "sha256": old_sha256, "schema": old["schema"], "kept_immutable": True,
                         "changed": list(CHANGED), "reason": REASON}
    probe = {"rel": "research/s1/cr_tools/cr_import_probe.py", "sha256": sha(drv.PROBE_PATH),
             "schema": drv.PROBE_SCHEMA}
    assert old.get("probe") == probe, "the probe bytes are unchanged (it is restated, not rebound)"
    assert (old.get("classifier") or {}).get("source_sha256") == drv.classifier_source_sha256(), "classifier unchanged"
    for k in FROZEN:
        assert json.dumps(new.get(k), sort_keys=True) == json.dumps(old.get(k), sort_keys=True), k
    assert {k for k in set(old) | set(new) if old.get(k) != new.get(k)} <= set(CHANGED)
    return new


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="build_sampling_v2p2.py")
    ap.add_argument("--old", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    old_p, out = Path(a.old), Path(a.out)
    assert sha(old_p) == HISTORICAL_SHA256, f"{old_p} is not the historical plan blob {HISTORICAL_SHA256}"
    assert out.resolve() != old_p.resolve(), "never written over the historical plan"
    new = rebind(json.loads(old_p.read_text(encoding="utf-8")), old_rel=HISTORICAL_REL, old_sha256=HISTORICAL_SHA256)
    out.write_bytes((json.dumps(new, indent=1) + "\n").encode("utf-8"))
    assert sha(old_p) == HISTORICAL_SHA256, "the historical plan is untouched"
    print(json.dumps({"old": str(old_p), "old_sha256": HISTORICAL_SHA256, "out": str(out), "sha256": sha(out),
                      "driver_sha256": new["driver"]["sha256"],
                      "timeout_policy_sha256": new["timeout_policy"]["sha256"],
                      "changed": list(CHANGED)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
