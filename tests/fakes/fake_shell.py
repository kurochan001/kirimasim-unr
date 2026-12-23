"""A stand-in for the fork's upstream shell ``informal shell prove.tcl ...`` in the U2b tests.

Called as UNR calls it: ``shell prove.tcl --workdir work --report-json
probe.json --certificate certs`` in the run's directory. It reads the top and
the disabled assumptions from prove.tcl and the labels of the assumptions
and covers from dut.sv. Without changes it answers like the real shell for
docs/example/fsm.sv: cp_10 covered at depth 2 with a trace, cp_11
unreachable with an invariant certificate, every other cover covered.
The monitors of a target table (U3, on the endmodule line) are covers
too: by default the structure monitors (unr_x_) and the targets of state
11 of the U3 base circuit are unreachable, as the real shell answers.

Each certificate and trace file holds ``label=<cover>``, so that the fake
checkers of fake_checker.py can answer per cover.

The environment variable FAKE_SHELL names a JSON file of changes (see
``SCENARIO``). Every call is logged in FAKE_SHELL_LOG when that is set.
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
    "exit_code": 0,
    "statuses": {},          # label -> shell status (covered, unreachable, undetermined, ...).
    "disabled_statuses": {},  # label -> status when any assumption is disabled.
    "disabled_by": {},       # assumption -> {label -> status} when that assumption is disabled (after the above).
    "no_certificate": [],    # Labels whose summary has file null (k-induction with k >= 2).
    "no_summary": [],        # Labels without a summary.
    "bad_name": {},          # label -> the name of the bad property in its Btor2 model.
    "constraints": None,     # Replaces the constraint names of every model.
    "header": None,          # Replaces the bit-level model header.
    "summary_patch": {},     # label -> fields merged into its summary.
    "probe": None,           # Replaces probe.json; false writes none.
    "probe_patch": {},       # Merged into probe.json.
    "drop_marks": [],        # UNR- lines not to print.
    "assumptions": None,     # Replaces the listed assumptions (without the top).
    "dut_suffix": "",        # Appended to dut.sv.
    "free_inputs": [],       # Extra model inputs that are not DUT ports (informal_x_0, fsm.s_undriven).
    "uninitialized": False,  # Leave out the init lines of hi and lo.
    "history": {},           # informal_past_N -> "assertion" or "assumption", the property that reads it.
    "no_certs": False,       # Write no certs/ directory at all.
    "cert_bad": {},          # label -> "hi", "lo" or "hi&lo" (the default): the invariant's bad output.
    "covers": [],            # Further covers by path (counts[2].cp), which COVER does not see in dut.sv.
    "sleep": 0,
}
COVER = re.compile(r"(?:^\s*|; |\bend )([A-Za-z_][A-Za-z0-9_]*)\s*:\s*cover\s+property\b", re.M)
ASSUME = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*assume\s+property\b", re.M)
DEFAULT = {"cp_11": "unreachable", "unr_t_if_11_true": "unreachable", "unr_t_seen11_set": "unreachable",
           # The base circuit's toggles (U4a): seen10 never falls, seen11 never changes.
           "unr_t_seen10_fall": "unreachable", "unr_t_seen11_rise": "unreachable", "unr_t_seen11_fall": "unreachable"}


def default_status(label: str) -> str:
    return "unreachable" if label.startswith("unr_x_") else DEFAULT.get(label, "covered")


def scenario() -> dict:
    data = dict(SCENARIO)
    path = os.environ.get("FAKE_SHELL")
    if path:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return data


def main() -> int:
    argv = sys.argv[1:]
    log = os.environ.get("FAKE_SHELL_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv) + "\n")
    s = scenario()
    if argv[:2] != ["shell", "prove.tcl"]:
        print("fake shell: unexpected arguments", argv, file=sys.stderr)
        return 3
    options = dict(zip(argv[2::2], argv[3::2]))
    work, certs, probe = Path(options["--workdir"]), Path(options["--certificate"]), options["--report-json"]
    tcl = Path("prove.tcl").read_text(encoding="utf-8")
    top = re.search(r"^elaborate -top (\S+)", tcl, re.M).group(1)
    disabled = re.findall(r"^assume -disable \{(\S+)\}$", tcl, re.M)
    dut = Path("dut.sv").read_text(encoding="utf-8")
    covers, assumes = COVER.findall(dut) + s["covers"], ASSUME.findall(dut)
    if s["dut_suffix"]:
        with open("dut.sv", "a", encoding="utf-8") as handle:
            handle.write(s["dut_suffix"])
    if s["sleep"]:
        time.sleep(s["sleep"])
    listed = [f"{top}.{a}" for a in (s["assumptions"] if s["assumptions"] is not None else assumes)]
    enabled = [a for a in listed if a not in disabled]
    marks = {"PROPERTIES": listed + [f"{top}.{c}" for c in covers], "ASSUMPTIONS": listed, "ENABLED": enabled}
    for key, names in marks.items():
        if key not in s["drop_marks"]:
            print(f"UNR-{key} {' '.join(names)}")
    work.mkdir()
    certs.mkdir()
    properties = []
    for n, label in enumerate(covers, 1):
        status = s["statuses"].get(label, default_status(label))
        if disabled:
            status = s["disabled_statuses"].get(label, status)
        for assumption in disabled:
            status = s["disabled_by"].get(assumption.rpartition(".")[2], {}).get(label, status)
        prop = {"name": f"{top}.{label}", "kind": "cover", "status": status, "engine": "informal-ic3", "ms": 1}
        if status == "covered":
            prop["depth"] = 2
        properties.append(prop)
        stem = f"prop_{n}.btor2"
        constraints = s["constraints"] if s["constraints"] is not None else enabled
        # As the real model of fsm.sv: the clock and en are inputs, hi and lo states with initial value 0.
        lines = ["1 sort bitvec 1", f"2 input 1 {top}.clk", f"3 input 1 {top}.en", f"4 state 1 {top}.hi",
                 f"5 state 1 {top}.lo", "6 zero 1"]
        if not s["uninitialized"]:
            lines += ["7 init 1 4 6", "8 init 1 5 6"]
        lines += [f"{30 + k} input 1 {name}" for k, name in enumerate(s["free_inputs"])]
        # InFormal's registers for $past: states without an initial value. Every constraint reads an assumption's.
        node = 3
        for k, (name, user) in enumerate(s["history"].items()):
            lines += [f"{40 + k} state 1 {name}", f"{60 + k} next 1 {40 + k} 3", f"{80 + k} and 1 {node} {40 + k}"]
            if user == "assumption":
                node = 80 + k
        lines += [f"{10 + k} constraint {node} {name}" for k, name in enumerate(constraints)]
        lines.append(f"20 bad 3 {s['bad_name'].get(label, f'{top}.{label}')}")
        (work / stem).write_text("\n".join(lines) + "\n", encoding="utf-8")
        if label in s["no_summary"] or status not in ("covered", "unreachable"):
            continue
        safe = status == "unreachable"
        inputs = 2 + len(s["free_inputs"])
        # A bit-level model in binary AIGER without AND gates: inputs clk, en and the free ones,
        # latches hi, lo and the history that hold, bad hi, every constraint !en (as the en=0 assumption of the tests).
        hi, lo = 2 * (inputs + 1), 2 * (inputs + 2)
        latches = 2 + len(s["history"])
        body = "".join(f"{hi + 2 * k}\n" for k in range(latches)) + f"{hi}\n" + "".join("5\n" for _ in constraints)
        header = s["header"] or f"aig {inputs + latches} {inputs} {latches} 0 0 1 {len(constraints)}"
        model_text = header + "\n" + (body if not s["header"] else "") + f"c\nlabel={label}\n"
        (certs / f"{stem}.model.aig").write_text(model_text, encoding="utf-8")
        cert = f"{stem}.cert.aig" if safe else f"{stem}.trace"
        if safe:
            # An invariant certificate as InFormal writes it: latches mapped onto hi and lo of the model.
            bad = {"hi": "2", "lo": "4"}.get(s["cert_bad"].get(label, "hi&lo"), "6")
            gates = "6 2 4\n" if bad == "6" else ""
            text = (f"aag 3 0 2 0 {1 if gates else 0} 1\n2 2\n4 4\n{bad}\n{gates}"
                    f"l0 = {hi}\nl1 = {lo}\nc\nlabel={label}\n")
        else:
            text = f"label={label}\n"
        if safe and s.get("broken_link"):
            text = text.replace(f"l0 = {hi}", "l0 unknown")
        (certs / cert).write_text(text, encoding="utf-8")
        summary = {
            "informal_certificate": 1,
            "model": str((work / stem).resolve()),
            "verdict": "safe" if safe else "unsafe",
            "engine": "informal-ic3",
            "evidence": "invariant" if safe else "trace",
            "file": None if label in s["no_certificate"] else cert,
            "checker": "certifaiger" if safe else "aigsim",
            "bit_level_model": f"{stem}.model.aig",
            "note": "checked at bit level: the bit-blaster is trusted",
        }
        summary.update(s["summary_patch"].get(label, {}))
        (certs / f"{stem}.cert.json").write_text(json.dumps(summary), encoding="utf-8")
    if s["no_certs"]:
        shutil.rmtree(certs)
    report = {"schema": "informal.shell/1", "top": top, "properties": properties, "summary": {}}
    report.update(s["probe_patch"])
    if s["probe"] is not None:
        report = s["probe"]
    if report is not False:
        Path(probe).write_text(json.dumps(report), encoding="utf-8")
    return s["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
