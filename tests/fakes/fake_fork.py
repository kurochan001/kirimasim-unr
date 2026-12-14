"""A stand-in for the fork's ``kirimasim-formal TOP DEPTH SOURCE.sv NEW_DIR`` in the U1 tests.

Without changes it answers like the fork does for docs/example/fsm.sv (the
values of the reproduction record): from depth 3 cp_10 is COVERED at sample
2 with a synthetic three-cycle witness from fsm_witness_vcd, cp_11 stays
INCONCLUSIVE, and the run exits 4.

A DUT with the monitors of a target table (U3b) gets every monitor cover
too, and the U3 base circuit (docs/example-u3) has no cp_10 or cp_11. The
monitors of ``COVERED`` are reached at the given sample, with the first
samples of the same witness, when the depth covers it; ``covered`` adds
more. Every other monitor stays INCONCLUSIVE.

The environment variable FAKE_FORK names a JSON file of changes (see
``SCENARIO``). Every call is logged in FAKE_FORK_LOG when that is set.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

SCENARIO = {
    "exit_code": None,       # Overrides the exit code.
    "report": None,          # Replaces the whole report; false writes none.
    "report_patch": {},      # Merged into the report.
    "property_patch": {},    # id -> fields merged into that property; null removes it.
    "extra_properties": [],  # Added to the properties.
    "vcd_replace": [],       # [[old, new], ...] applied to the witness text.
    "remove": [],            # Paths under NEW_DIR to delete at the end.
    "files": {},             # Paths under NEW_DIR to write.
    "symlinks": {},          # Paths under NEW_DIR to replace with a link to the given target.
    "design_suffix": "",     # Appended to the copied design.sv.
    "sleep": 0,
    "covered": {},           # Monitor label -> the sample it is COVERED at, besides COVERED.
}
# The monitors of the example tables a real checker reaches, with the witness of fsm_witness_vcd.
COVERED = {"unr_t_if_10_true": 2, "unr_t_seen10_set": 2, "unr_t_seen10_rise": 2,
           "unr_t_if_en_true": 0, "unr_t_hi_update": 0, "unr_t_lo_update": 0}
MONITOR = re.compile(r"(unr_[tx]_\w+): cover property")


def fsm_witness_vcd(cycles: int = 3, top: str = "fsm", label: str = "cp_10") -> str:
    """Build the public L0 witness independently of the simulator and VCD reader.

    The first ``cycles`` samples, with the flag of ``top.label`` set at the last one.
    """
    # Values before each rising edge: en, hi, lo and the cover's flag.
    samples = [(1, 0, 0), (1, 0, 1), (1, 1, 0)][:cycles]
    samples = [(*s, int(i == cycles - 1)) for i, s in enumerate(samples)]
    lines = [
        "$timescale 1ns $end",
        f"$comment informal trace of {top}.{label}: {len(samples)} cycles $end",
        f"$scope module {top} $end",
        "$var wire 1 ! clk $end",
        '$var reg 1 " clk $end',
        "$var reg 1 # en $end",
        "$var reg 1 $ hi $end",
        "$var reg 1 % lo $end",
        "$upscope $end",
        "$scope module informal $end",
        f"$var wire 1 & {top}.{label} $end",
        "$upscope $end",
        "$enddefinitions $end",
    ]
    # Preserve the fork's two clock declarations and emit only changed data.
    # The negative tests mutate individual records by their VCD identifier.
    for i, values in enumerate(samples):
        lines.extend([f"#{10 * i}", "1!"])
        if i == 0:
            lines.append('0"')
        for j, code in enumerate("#$%&"):
            if i == 0 or values[j] != samples[i - 1][j]:
                lines.append(f"{values[j]}{code}")
        lines.extend([f"#{10 * i + 5}", "0!"])
    lines.append(f"#{10 * len(samples)}")
    return "\n".join(lines) + "\n"


def scenario() -> dict:
    data = dict(SCENARIO)
    path = os.environ.get("FAKE_FORK")
    if path:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return data


def main() -> int:
    argv = sys.argv[1:]
    log = os.environ.get("FAKE_FORK_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv) + "\n")
    if len(argv) != 4:
        print("usage: kirimasim-formal TOP DEPTH SOURCE.sv NEW_DIR", file=sys.stderr)
        return 2
    top, depth_text, source, new_dir = argv
    depth = int(depth_text)
    data = scenario()
    out = Path(new_dir)
    out.mkdir()
    (out / "work").mkdir()
    shutil.copyfile(source, out / "design.sv")
    if data["design_suffix"]:
        with open(out / "design.sv", "a", encoding="utf-8") as handle:
            handle.write(data["design_suffix"])
    if data["sleep"]:
        time.sleep(data["sleep"])

    properties = []
    text = Path(source).read_text(encoding="utf-8")
    seen = "module fsm_seen" in text  # The U3 base circuit has no cover of its own.
    if not seen and depth >= 3:
        vcd = fsm_witness_vcd()
        for old, new in data["vcd_replace"]:
            if old not in vcd:
                print(f"fake: {old!r} is not in the witness", file=sys.stderr)
                return 3
            vcd = vcd.replace(old, new)
        (out / "work" / f"{top}.cp_10.vcd").write_text(vcd, encoding="utf-8")
        properties.append({"id": "cp_10", "kind": "cover", "sample": 2, "status": "COVERED",
                           "vcd": f"work/{top}.cp_10.vcd"})
    elif not seen:
        properties.append({"id": "cp_10", "kind": "cover", "status": "INCONCLUSIVE"})
    if not seen:
        properties.append({"id": "cp_11", "kind": "cover", "status": "INCONCLUSIVE"})
    covered = {**COVERED, **data["covered"]}
    for label in MONITOR.findall(text):
        sample = covered.get(label)
        if sample is not None and sample < depth:
            vcd = fsm_witness_vcd(sample + 1, top, label)
            (out / "work" / f"{top}.{label}.vcd").write_text(vcd, encoding="utf-8")
            properties.append({"id": label, "kind": "cover", "sample": sample, "status": "COVERED",
                               "vcd": f"work/{top}.{label}.vcd"})
        else:
            properties.append({"id": label, "kind": "cover", "status": "INCONCLUSIVE"})
    patched = []
    for prop in properties:
        if prop["id"] in data["property_patch"]:
            change = data["property_patch"][prop["id"]]
            if change is None:
                continue
            prop = {k: v for k, v in {**prop, **change}.items() if v is not None}
        patched.append(prop)
    patched += data["extra_properties"]
    statuses = [p["status"] for p in patched]
    status = ("FAILED" if "FAILED" in statuses else "INCONCLUSIVE" if "INCONCLUSIVE" in statuses
              else "COVERED")
    report = {"assumption_depth_raw": depth - 1, "assumptions": [], "backend": "informal", "depth": depth,
              "properties": patched, "schema": "kirimasim-formal/1", "status": status, "top": top}
    report.update(data["report_patch"])
    if data["report"] is not None:
        report = data["report"]
    if report is not False:
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for relative, text in data["files"].items():
        (out / relative).parent.mkdir(parents=True, exist_ok=True)
        (out / relative).write_text(text, encoding="utf-8")
    for relative in data["remove"]:
        (out / relative).unlink()
    for relative, target in data["symlinks"].items():
        (out / relative).unlink(missing_ok=True)
        (out / relative).symlink_to(target)
    code = data["exit_code"]
    if code is None:
        code = {"COVERED": 0, "BOUNDED_SAFE": 0, "FAILED": 1, "INCONSISTENT": 2,
                "INCONCLUSIVE": 4}.get(report["status"] if report else "", 2)
    return code


if __name__ == "__main__":
    sys.exit(main())
