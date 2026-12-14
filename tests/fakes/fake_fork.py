"""A stand-in for the fork's ``kirimasim-formal TOP DEPTH SOURCE.sv NEW_DIR`` in the U1 tests.

Without changes it answers like the fork does for docs/example/fsm.sv (the
values of the reproduction record): from depth 3 cp_10 is COVERED at sample
2 with a synthetic three-cycle witness from fsm_witness_vcd, cp_11 stays
INCONCLUSIVE, and the run exits 4.

The environment variable FAKE_FORK names a JSON file of changes (see
``SCENARIO``). Every call is logged in FAKE_FORK_LOG when that is set.
"""

from __future__ import annotations

import json
import os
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
}


def fsm_witness_vcd() -> str:
    """Build the public L0 witness independently of the simulator and VCD reader."""
    # Values before each rising edge: en, hi, lo and the cp_10 flag.
    samples = [(1, 0, 0, 0), (1, 0, 1, 0), (1, 1, 0, 1)]
    lines = [
        "$timescale 1ns $end",
        f"$comment informal trace of fsm.cp_10: {len(samples)} cycles $end",
        "$scope module fsm $end",
        "$var wire 1 ! clk $end",
        '$var reg 1 " clk $end',
        "$var reg 1 # en $end",
        "$var reg 1 $ hi $end",
        "$var reg 1 % lo $end",
        "$upscope $end",
        "$scope module informal $end",
        "$var wire 1 & fsm.cp_10 $end",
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
    if depth >= 3:
        vcd = fsm_witness_vcd()
        for old, new in data["vcd_replace"]:
            if old not in vcd:
                print(f"fake: {old!r} is not in the witness", file=sys.stderr)
                return 3
            vcd = vcd.replace(old, new)
        (out / "work" / f"{top}.cp_10.vcd").write_text(vcd, encoding="utf-8")
        properties.append({"id": "cp_10", "kind": "cover", "sample": 2, "status": "COVERED",
                           "vcd": f"work/{top}.cp_10.vcd"})
    else:
        properties.append({"id": "cp_10", "kind": "cover", "status": "INCONCLUSIVE"})
    properties.append({"id": "cp_11", "kind": "cover", "status": "INCONCLUSIVE"})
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
