"""A stand-in for ``kirimasim-formal-native TOP DEPTH SOURCE.sv NEW_DIR`` in the U1 tests.

Without changes it answers like the native checker does for
docs/example/fsm.sv: from depth 3 cp_10 is COVERED at sample 2 with the
trace the real checker gives (en is free at the last sample and comes out
0), cp_11 is NOT_REACHED, and the run exits 4. Below depth 3 both covers
are NOT_REACHED. Like the real checker, an input error (FAKE_NATIVE's
``reject``) exits 2 without creating NEW_DIR.

The monitor covers of a target table (U3b) are reported like the fake
fork does (its ``COVERED``, and ``covered`` here), with the first samples
of the same trace; every other monitor is NOT_REACHED. The U3 base circuit
has no cp_10 or cp_11.

The environment variable FAKE_NATIVE names a JSON file of changes (see
``SCENARIO``). Every call is logged in FAKE_NATIVE_LOG when that is set.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

TRACE = [{"en": 1, "hi": 0, "lo": 0}, {"en": 1, "hi": 0, "lo": 1}, {"en": 0, "hi": 1, "lo": 0}]
SCENARIO = {
    "exit_code": None,       # Overrides the exit code.
    "reject": False,         # Exit 2 without an output directory, as for an unsupported design.
    "report": None,          # Replaces the whole report; false writes none.
    "report_patch": {},      # Merged into the report.
    "property_patch": {},    # id -> fields merged into that property; null removes it.
    "extra_properties": [],  # Added to the properties.
    "sleep": 0,
    "covered": {},           # Monitor label -> the sample it is COVERED at, besides fake_fork.COVERED.
}
COVERED = {"unr_t_if_10_true": 2, "unr_t_seen10_set": 2, "unr_t_seen10_rise": 2,
           "unr_t_if_en_true": 0, "unr_t_hi_update": 0, "unr_t_lo_update": 0}
MONITOR = re.compile(r"(unr_[tx]_\w+): cover property")


def scenario() -> dict:
    data = dict(SCENARIO)
    path = os.environ.get("FAKE_NATIVE")
    if path:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return data


def induct(argv: list[str], data: dict) -> int:
    if data["sleep"]:
        time.sleep(data["sleep"])
    if data["reject"]:
        return 2
    out = Path(argv[-1])
    out.mkdir()
    report = {
        "schema": "kirimasim-formal/induction/1", "backend": "native", "top": argv[-3],
        "target": {"id": argv[1], "kind": "cover"}, "assumptions": [], "invariant": "!(hi && lo)",
        "signals": {k: {"kind": ("input" if k == "en" else "state"), "width": 1,
                        "signed": False, "left": 0, "right": 0} for k in TRACE[0]},
        "checks": {k: {"status": "UNSAT"} for k in ("initiation", "closure", "exclusion")},
        "status": "ALL_UNSAT",
        "versions": {"native": "fake", "slang": "fake", "z3": "fake"},
        "budget": {"query_timeout_ms": 3000, "total_timeout_s": None},
    }
    report.update(data["report_patch"])
    if data["report"] is not False:
        (out / "induction.json").write_text(json.dumps(report), encoding="utf-8")
    return data["exit_code"] or 0


def main() -> int:
    argv = sys.argv[1:]
    log = os.environ.get("FAKE_NATIVE_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv) + "\n")
    if argv[:1] == ["--induct"]:
        return induct(argv, scenario())
    limits = None
    if argv[4:5] in (["--details"], ["--antecedents"]):
        limits = {"query_timeout_ms": 3000, "total_timeout_s": None}
        for opt, value in zip(argv[5::2], argv[6::2], strict=True):
            limits[opt[2:].replace("-", "_")] = int(value)
        argv = argv[:4]
    if len(argv) != 4:
        print("usage: kirimasim-formal-native TOP DEPTH SOURCE.sv NEW_DIR", file=sys.stderr)
        return 2
    top, depth_text, source, new_dir = argv
    depth = int(depth_text)
    data = scenario()
    if data["sleep"]:
        time.sleep(data["sleep"])
    if data["reject"]:
        print("invalid or unsupported: X/Z or non-scalar literal", file=sys.stderr)
        return 2
    out = Path(new_dir)
    out.mkdir()
    if depth >= 3:
        cover = {"id": "cp_10", "kind": "cover", "status": "COVERED", "sample": 2, "trace": TRACE}
    else:
        cover = {"id": "cp_10", "kind": "cover", "status": "NOT_REACHED"}
    properties = [cover, {"id": "cp_11", "kind": "cover", "status": "NOT_REACHED"}]
    text = Path(source).read_text(encoding="utf-8")
    if "module fsm_seen" in text:
        properties = []
    covered = {**COVERED, **data["covered"]}
    for label in MONITOR.findall(text):
        sample = covered.get(label)
        if sample is not None and sample < depth:
            properties.append({"id": label, "kind": "cover", "status": "COVERED", "sample": sample,
                               "trace": TRACE[:sample + 1]})
        else:
            properties.append({"id": label, "kind": "cover", "status": "NOT_REACHED"})
    patched = []
    for prop in properties:
        if limits:
            if "sample" in prop:
                prop.update(reason="witness", checked_samples=prop["sample"] + 1)
            else:
                prop.update(reason="bound_exhausted", checked_samples=depth)
        if prop["id"] in data["property_patch"]:
            change = data["property_patch"][prop["id"]]
            if change is None:
                continue
            prop = {k: v for k, v in {**prop, **change}.items() if v is not None}
        patched.append(prop)
    patched += data["extra_properties"]
    statuses = [p["status"] for p in patched]
    status = ("FAILED" if "FAILED" in statuses else
              "INCONCLUSIVE" if set(statuses) & {"INCONCLUSIVE", "NOT_REACHED"} else "COVERED")
    report = {"schema": "kirimasim-formal/1", "backend": "native", "top": top, "depth": depth,
              "assumptions": [], "properties": patched, "status": status}
    if limits:
        report.update(budget=limits, versions={"native": "fake", "slang": "fake", "z3": "fake"},
                      signals={k: {"kind": ("input" if k == "en" else "state"), "width": 1,
                                   "signed": False, "left": 0, "right": 0} for k in TRACE[0]})
    report.update(data["report_patch"])
    if data["report"] is not None:
        report = data["report"]
    if report is not False:
        (out / "report.json").write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    code = data["exit_code"]
    if code is None:
        code = {"COVERED": 0, "BOUNDED_SAFE": 0, "FAILED": 1, "INCONSISTENT": 2,
                "INCONCLUSIVE": 4}.get(report["status"] if report else "", 2)
    return code


if __name__ == "__main__":
    sys.exit(main())
