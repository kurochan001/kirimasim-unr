"""Reproduce the F8 comparison on C01, C02 and C03/C04. No exclusion is issued.

Run from the repository root with PYTHONPATH=., KIRIMASIM, FORK and PROOF_TOOLS.
The output directory must be new. Keep the two shell runs and the original
measurement separate: a formal success must never become a simulation hit.
"""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from kirimasim_unr import certificates

ROOT = Path(__file__).resolve().parents[1]
# Only these registers are matched. Pin both the declaration and the bit
# offset. check_cov reports the assignment line for toggles, not the declaration.
EXAMPLES = (
    ("c01", "tests/fixtures/u3a/c01", "st", "2'd0"),
    ("toggles", "tests/fixtures/u4a/c02", "q", "2'b01"),
    ("ring", "docs/example-u4", "q", "2'd0"),
)


def run(cwd, stem, command):
    start = time.monotonic()
    with (cwd / (stem + ".log")).open("wb") as log:
        subprocess.run(command, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=180, check=True)
    return round(time.monotonic() - start, 3)


def measure(cwd, mode):
    run(cwd, mode, [os.environ["KIRIMASIM"], "--state=4", "--top=tb", "--coverage-scope=tb.dut",
                    "--code-coverage=line,branch,toggle,expression,fsm", f"--coverage={mode}.json",
                    f"--result={mode}-result.json", "dut.sv", "tb.sv", "+" + mode])
    doc = json.loads((cwd / (mode + ".json")).read_bytes())
    if doc["code"]["definitions"] != "code-4" or doc["sources"].count("dut.sv") != 1:
        raise ValueError("expected code-4 and a unique DUT source")
    source = doc["sources"].index("dut.sv")
    return [p for p in doc["code"]["points"]
            if p["instance"] == "tb.dut" and p["source"][0] == source and "count" in p]


def check_cov(cwd, top, imported):
    work = cwd / ("imported" if imported else "base")
    work.mkdir()
    (work / "dut.sv").write_bytes((cwd / "dut.sv").read_bytes())
    commands = ["analyze -sv12 dut.sv", f"elaborate -top {top} -disable_auto_bbox", "clock clk", "reset -none",
                "set_prove_cache off", "check_cov -init -model {statement branch condition expression toggle fsm}"]
    if imported:
        commands.append("check_cov -import_coverage ../hits.json")
    commands.extend(["check_cov -measure -time_limit 2s", "check_cov -report", "check_cov -export_unr mask.json -force"])
    (work / "run.tcl").write_text("\n".join(commands) + "\n")
    elapsed = run(work, "shell", [str(Path(os.environ["FORK"]).resolve().with_name("informal")),
                                  "shell", "run.tcl", "--workdir", "work", "--report-json", "report.json",
                                  "--certificate", "certs"])
    mask = json.loads((work / "mask.json").read_bytes())
    if mask["schema_version"] != "svfault.cov_mask/1" or mask["top_module"] != top:
        raise ValueError("unexpected coverage export")
    return mask, elapsed


def select(cwd, top, reg, init, measured, mask):
    # These three fixtures deliberately use identical descending 2-bit declarations.
    decl = f"  logic [1:0] {reg} = {init};"
    if (cwd / "dut.sv").read_text().splitlines()[1] != decl:
        raise ValueError("the reference declaration moved")
    matches = []
    for row in measured:
        if row["kind"] != "toggle" or row["source"][1:] != [2, decl.index("] ") + 3] or not row["count"]:
            continue
        direction, bit = row["arm"].split("@")
        path = f"{top}.{reg}._cov_toggle_{bit}_{direction}"
        same = [r for r in mask["entries"] if r["metric"] == "toggle" and r["canonical_path"] == path]
        if len(same) != 1 or Path(same[0]["file"]).resolve() != (cwd / "base/dut.sv").resolve():
            continue
        if direction not in ("rise", "fall") or bit not in ("0", "1") or (
                row["ordinal"] != 2 * int(bit) + int(direction == "fall")):
            raise ValueError(f"unexpected bit or direction in {row}")
        # Transfer identity and measured count only. Drop the previous formal verdict.
        hits = {k: same[0][k] for k in ("id", "canonical_path", "metric", "line")}
        matches.append(dict(hits, file="dut.sv", sim_hits=row["count"], status="covered",
                            unr_status="unknown", provenance="sim"))
    if len(matches) != 4 or len({r["canonical_path"] for r in matches}) != 4:
        raise ValueError("expected two directions of each bit of the 2-bit register")
    return matches


def compare(before, after, hits):
    def indexed(doc):
        items = {(r["metric"], r["canonical_path"]): r for r in doc["entries"]}
        if len(items) != len(doc["entries"]):
            raise ValueError("duplicate coverage name")
        return items

    first, second = indexed(before), indexed(after)
    if first.keys() != second.keys() or any(
            (row.get("line"), row["id"]) != (second[k].get("line"), second[k]["id"]) for k, row in first.items()):
        raise ValueError("formal points changed")
    expected = {(r["metric"], r["canonical_path"]): r["sim_hits"] for r in hits}
    actual = {k: r["sim_hits"] for k, r in second.items() if r["sim_hits"] or r["provenance"] == "sim_imported"}
    changed = [k for k, r in first.items() if k not in expected
               and (r["unr_status"], r["status"]) != (second[k]["unr_status"], second[k]["status"])]
    if (expected != actual or changed or any(
            second[k]["provenance"] != "sim_imported" or second[k]["status"] != "covered"
            or first[k]["unr_status"] != "reachable" for k in expected)):
        raise ValueError((expected, actual, changed))
    return len(expected)


def check_bit_models(work, tools, mask):
    # These pairs check the exported bit models only. No shell property ID
    # in this experiment establishes a link back to a measured RTL point.
    # The log connects a certificate to a shell property. Report any gap explicitly.
    reported = {stem: path for path, stem in re.findall(
        r"^informal: (\S+): certificate: (\S+\.btor2)\.cert\.aig ", (work / "shell.log").read_text(), re.M)}
    results = {}
    for model in sorted((work / "certs").glob("*.btor2.model.aig")):
        stem = model.name.removesuffix(".model.aig")
        proof = model.with_name(stem + ".cert.aig")
        result = certificates.check_invariant(tools, model, proof, work / "checked" / stem, 30)
        results[stem] = {"state": result.state, "detail": result.detail, "shell_point": reported.get(stem)}
    (work / "checked.json").write_text(json.dumps(results, indent=2, ensure_ascii=False))
    states = Counter(r["state"] for r in results.values())
    if set(results) != set(reported) or any(state != certificates.VALID for state in states):
        raise ValueError(f"see {work / 'checked.json'} for failed model checks")
    strict = {row["canonical_path"] for row in mask["entries"] if row["unr_status"] == "unr_strict"}
    return dict(states), sorted(strict - set(reported.values()))


def main(out):
    out.mkdir(parents=True)
    tools = certificates.find_tools(os.environ["PROOF_TOOLS"], "PROOF_TOOLS")
    binaries = [Path(os.environ["KIRIMASIM"]), Path(os.environ["FORK"]).resolve().with_name("informal")]
    (out / "tools.json").write_text(json.dumps({p.name: sha256(p.read_bytes()).hexdigest() for p in binaries}, indent=2))
    for top, folder, reg, init in EXAMPLES:
        cwd = out / top
        cwd.mkdir()
        for src, dest in ((top, "dut"), ("tb", "tb")):
            (cwd / f"{dest}.sv").write_bytes((ROOT / folder / f"{src}.sv").read_bytes())
        idle = measure(cwd, "idle")
        drive = measure(cwd, "drive")
        if top == "ring":
            measure(cwd, "unknown")
        base, t1 = check_cov(cwd, top, False)
        hits = select(cwd, top, reg, init, drive, base)
        (cwd / "hits.json").write_text(json.dumps(dict(schema_version="svfault.cov_mask/1",
                                                      top_module=top, entries=hits), indent=2))
        after, t2 = check_cov(cwd, top, True)
        count = compare(base, after, hits)
        models, missing = check_bit_models(cwd / "base", tools, base)
        summary = dict(simulated=dict(Counter(r["kind"] for r in drive)), idle_hits=sum(r["count"] > 0 for r in idle),
                       formal=dict(Counter(r["metric"] for r in base["entries"])),
                       verdicts=dict(Counter(r["unr_status"] for r in base["entries"])),
                       imported=count, seconds=[t1, t2], vcd=len(list((cwd / "base").rglob("*.vcd"))),
                       models=models, strict_without_own_certificate=missing)
        (cwd / "summary.json").write_text(json.dumps(summary, indent=2))
        print(top, summary, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
