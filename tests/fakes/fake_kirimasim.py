"""A stand-in for kirimasim 0.6.1 in the U1 tests: no build needed.

Two uses, told apart by --top:

- Replay (top kirimasim_unr_replay or kirimasim_unr_replay_tb): reads the
  generated tb.sv and runs a hand-written model of the example FSM
  (docs/example/fsm.sv). A DUT without the two initial values starts at X;
  ``1'bx`` on hi makes its update X. Writes result.json, coverage.json and
  wave.vcd in kirimasim's formats.
- Baseline re-run (any other top): copies the fixed L0 coverage for +idle
  or +drive. The design value changes when the sources differ from the
  repository's example, as a real design hash would.
- ``inspect`` (P8 M1): reads the ANSI port lists of the modules in the
  sources and writes ``kirimasim.introspect/1`` for the selected instance:
  the module that is not the top, or the top itself.

Code coverage (U3): the U3 base circuit (docs/example-u3/fsm_seen.sv, the
same FSM) is told apart by its module name. Its baseline copies the fixed
U3a coverage; the example's baseline with --code-coverage copies the fixed
U3 coverage. A copy with the monitors of a target table also gets one
directive per monitor, its condition evaluated on the FSM's samples. A
replay with --code-coverage writes the code points of the always_ff block.
Toggles (U4a): the base circuit's baseline with --code-coverage=toggle
copies the fixed U4a coverage; a toggle monitor's shadow registers are
evaluated on consecutive samples; a replay counts the registers' rises and
falls between samples, the last edge's included.

The environment variable FAKE_KIRIMASIM names a JSON file of changes that
the tests use to break one thing at a time (see ``SCENARIO``). Every call
is logged in FAKE_KIRIMASIM_LOG when that is set.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
L0 = REPO / "tests" / "fixtures" / "l0"
U3 = REPO / "tests" / "fixtures" / "u3"
U3A = REPO / "tests" / "fixtures" / "u3a"
U4A = REPO / "tests" / "fixtures" / "u4a"
REGISTERS = (("hi", 2), ("lo", 3), ("seen10", 4), ("seen11", 5))  # The base circuit's registers, by line.
REPLAY_TOPS = ("kirimasim_unr_replay", "kirimasim_unr_replay_tb")
COMMIT = "2772e55f5980"
SCENARIO = {
    "successes_delta": {},   # label -> added to successes, for every replay
    "successes_by_edges": {},  # "edges" -> {label: successes}, replaces the count
    "attempts_delta": 0,
    "flip": [],              # [{"sample": t, "signal": "hi", "value": "x"}]: the wave shows this value
    "warning": None,         # "unconnected" or "other": one diagnostics warning
    "assert_fail_line": None,  # every sample where hi && !lo is true fails this line of dut.sv
    "no_wave": False,
    "sleep": 0,
    "baseline_successes_delta": 0,  # baseline: added to the first directive's successes
    "baseline_process_exit": 0,   # exit after writing a successful result.json
    "baseline_reports": {},       # non-replay run, including an added monitor
    "wrong_digest": False,   # result claims a different coverage file
    "baseline_flip": [],     # baseline with --wave: [{"sample": t, "signal": "hi", "value": "1"}]
    "baseline_wave_text": None,  # baseline with --wave: write this text instead of the waveform
    "inspect_exit": 0,       # inspect: a non-zero exit, as a kirimasim without the subcommand
    "inspect_definition": None,  # inspect of the simulated instance: another definition
    "inspect_file": None,    # inspect of the simulated instance: another definition file
    "inspect_ports": None,   # inspect of the simulated instance: these ports instead
    "inspect_parameters": {},  # "simulation" or "dut" -> the parameters of that query
    "inspect_children": {},  # "simulation" or "dut" -> instances below the queried one (path relative to it)
    "sir": "sir 1 design{slots=[];constants=[];subroutines=[];processes=[];}\n",  # the answer to --dump-sir=1
    "sir_exit": 0,           # --dump-sir=1: a non-zero exit, as a kirimasim without the option
    "code_count_by_edges": {},  # replay of the base circuit: "edges" -> {"kind:line:column:ordinal": count}
    "code_duplicate": None,  # replay of the base circuit: "kind:line:column:ordinal" written twice
    "code_arm": {},          # replay of the base circuit: "kind:line:column:ordinal" -> another arm
}
MONITOR = re.compile(r"(unr_[tx]_\w+): cover property \(@\(posedge clk\) (.*?)\);(?= |$)")
SHADOW = re.compile(r"always_ff @\(posedge clk\) begin unr_v_(\w+) <= 1'b1; unr_p_\1 <= \((.*?)\); "
                    r"unr_s_\1 <= \(\((.*?)\) != 1'b0\); end")


def holds(condition: str, sample: dict) -> bool:
    """A target condition of the example table on one sample (only !, &&, ||, != and 1'b0/1'b1 appear)."""
    expression = (condition.replace("1'b1", "1").replace("1'b0", "0").replace("!=", " ^ ")
                  .replace("&&", " and ").replace("||", " or ").replace("!", " not "))
    values = {name: int(sample[name]) if sample.get(name, "0") in "01" else 0
              for name in ("en", "hi", "lo", "seen10", "seen11")}
    return bool(eval(expression, {"__builtins__": {}}, values))


def monitor_successes(text: str, label: str, condition: str, samples: list[dict]) -> int:
    """A monitor's successes: a toggle monitor compares the target one sample earlier with the bit's change."""
    shadow = {m.group(1): m for m in SHADOW.finditer(text)}
    target = label[len("unr_x_"):]
    if label.startswith("unr_x_") and target in shadow:
        bit, before = shadow[target].group(2), shadow[target].group(3)
        rise = f"!unr_p_{target} && ({bit})" in condition
        # The bit as UNR reads it, by offset: the base circuit's registers are scalars (bit 0).
        signal = re.fullmatch(r"\(\(\((\w+)\) >> 0\) & 1'b1\)", bit).group(1)
        count = 0
        for previous, current in zip(samples, samples[1:]):
            changed = (previous[signal], current[signal]) == (("0", "1") if rise else ("1", "0"))
            count += holds(before, previous) != changed
        return count
    return sum(holds(condition, s) for s in samples)


def toggle_points(instance: str, states: list[dict]) -> list[dict]:
    """The base circuit's register toggles over consecutive states (the first one is the baseline)."""
    rows = []
    for name, line in REGISTERS:
        pairs = list(zip(states, states[1:]))
        for ordinal, (arm, change) in enumerate((("rise@0", ("0", "1")), ("fall@0", ("1", "0")))):
            rows.append({"kind": "toggle", "instance": instance, "source": [0, line, 9], "ordinal": ordinal,
                         "arm": arm, "count": sum((a[name], b[name]) == change for a, b in pairs)})
    return rows


def step(sample: dict, en: str) -> dict:
    """The base circuit's next state (the example FSM ignores seen10 and seen11)."""
    hi, lo = sample["hi"], sample["lo"]
    new = dict(sample)
    if en == "1":
        new["hi"], new["lo"] = and_(not_(hi), lo), and_(not_(hi), not_(lo))
    ten, eleven = and_(hi, not_(lo)), and_(hi, lo)
    new["seen10"] = "1" if ten == "1" else sample.get("seen10", "0")
    new["seen11"] = "1" if eleven == "1" else sample.get("seen11", "0")
    return new


def code_points(instance: str, samples: list[dict], seen: bool) -> list[dict]:
    """The code points inside the always_ff block, counted on the samples like kirimasim.

    The example (fsm.sv) has the if (en) statement on line 6; the base circuit has it on line 8,
    and the two if statements of states 10 and 11 on lines 12 and 13.
    """
    def count(test) -> int:
        return sum(1 for s in samples if test(s))

    on = lambda s, name: s[name] == "1"
    ten = lambda s: on(s, "hi") and s["lo"] == "0"
    eleven = lambda s: on(s, "hi") and on(s, "lo")
    first = 8 if seen else 6
    rows = [("line", first, 5, 0, "", count(lambda s: True)),
            ("branch", first, 5, 0, "true", count(lambda s: on(s, "en"))),
            ("branch", first, 5, 1, "false", count(lambda s: not on(s, "en"))),
            ("line", first + 1, 7, 0, "", count(lambda s: on(s, "en"))),
            ("line", first + 2, 7, 0, "", count(lambda s: on(s, "en")))]
    if not seen:
        return [{"kind": k, "instance": instance, "source": [0, line, column], "ordinal": o, "arm": arm, "count": n}
                for k, line, column, o, arm, n in rows]
    rows += [("line", 12, 5, 0, "", count(lambda s: True)), ("branch", 12, 5, 0, "true", count(ten)),
            ("branch", 12, 5, 1, "false", count(lambda s: not ten(s))), ("line", 12, 20, 0, "", count(ten)),
            ("line", 13, 5, 0, "", count(lambda s: True)), ("branch", 13, 5, 0, "true", count(eleven)),
            ("branch", 13, 5, 1, "false", count(lambda s: not eleven(s))), ("line", 13, 19, 0, "", count(eleven))]
    return [{"kind": k, "instance": instance, "source": [0, line, column], "ordinal": o, "arm": arm, "count": n}
            for k, line, column, o, arm, n in rows]


def not_(a: str) -> str:
    return {"0": "1", "1": "0"}.get(a, "x")


def and_(a: str, b: str) -> str:
    if "0" in (a, b):
        return "0"
    return "1" if a == b == "1" else "x"


def scenario() -> dict:
    data = dict(SCENARIO)
    path = os.environ.get("FAKE_KIRIMASIM")
    if path:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    return data


def parse(argv: list[str]) -> tuple[dict[str, str], list[str], list[str]]:
    options, sources, plusargs = {}, [], []
    for arg in argv:
        if arg.startswith("--"):
            name, _, value = arg[2:].partition("=")
            options[name] = value
        elif arg.startswith("+"):
            plusargs.append(arg)
        elif arg.startswith("-W"):
            options[arg] = ""
        else:
            sources.append(arg)
    return options, sources, plusargs


def write_json(path: str, document: dict) -> None:
    Path(path).write_text(json.dumps(document, separators=(",", ":")), encoding="utf-8")


def result_document(argv: list[str], options: dict, stage: str, exit_code: int, end_ns: int,
                    reports: dict, diagnostics: dict, first_error: dict | None, files: dict) -> dict:
    document = {
        "schema": "kirimasim.result/1",
        "tool": {"name": "kirimasim", "version": "0.6.1", "commit": COMMIT, "slang": "1340a98f"},
        "args": argv,
        "seed": int(options.get("seed", "0")),
        "stage": stage,
        "exit_code": exit_code,
    }
    if stage == "simulation":
        document["end"] = {"reason": "finish",
                           "time": {"steps": str(end_ns), "precision": "1ns", "text": f"{end_ns} ns"}}
        document["reports"] = reports
    document["diagnostics"] = diagnostics
    if first_error:
        document["first_error"] = first_error
    if files["coverage"]:
        files["coverage_sha256"] = [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files["coverage"]]
        if scenario()["wrong_digest"]:
            files["coverage_sha256"] = ["0" * 64]
    document["files"] = files
    document["timing"] = {"wall_s": 0, "cpu_s": 0}
    return document


def baseline(argv: list[str], options: dict, sources: list[str], plusargs: list[str], data: dict) -> int:
    mode = "drive" if "+drive" in plusargs else "idle"
    texts = [Path(s).read_text(encoding="utf-8") for s in sources]
    seen = any("module fsm_seen" in text for text in texts)
    if seen and "toggle" in options.get("code-coverage", ""):
        coverage = json.loads((U4A / f"{mode}-toggle.json").read_text(encoding="utf-8"))
    elif seen:
        coverage = json.loads((U3A / f"{mode}.json").read_text(encoding="utf-8"))
    elif "code-coverage" in options:
        coverage = json.loads((U3 / f"{mode}-code.json").read_text(encoding="utf-8"))
    else:
        coverage = json.loads((L0 / f"{mode}.json").read_text(encoding="utf-8"))
    example = REPO / "docs" / ("example-u3" if seen else "example")
    same = all((example / Path(s).name).is_file() and Path(s).read_bytes() == (example / Path(s).name).read_bytes()
               for s in sources)
    if not same:
        coverage["design"] = hashlib.sha256(b"".join(Path(s).read_bytes() for s in sources)).hexdigest()
    if coverage["directives"]:
        coverage["directives"][0]["successes"] += data["baseline_successes_delta"]
    # The example's four clocks: en is 1 with +drive, and hi, lo follow the FSM from 0.
    en = "1" if mode == "drive" else "0"
    state, samples = {"en": en, "hi": "0", "lo": "0", "seen10": "0", "seen11": "0"}, []
    for _ in range(4):
        samples.append(state)
        state = step(state, en)
    hi, lo = state["hi"], state["lo"]
    for text in texts:
        for match in MONITOR.finditer(text):
            line = text[:match.start()].count("\n") + 1
            column = match.start() - text.rfind("\n", 0, match.start())
            coverage["directives"].append({
                "kind": "cover-property", "name": f"tb.dut.{match.group(1)}", "source": [0, line, column],
                "attempts": len(samples), "successes": monitor_successes(text, match.group(1), match.group(2), samples),
                "vacuous": 0})
    write_json(options["coverage"], coverage)
    reports = {"info": 0, "warning": 0, "error": 0, "fatal": 0, "assertion_failures": 0}
    reports.update(data["baseline_reports"])
    files = {"coverage": [options["coverage"]]}
    if "wave" in options:
        for flip in data["baseline_flip"]:
            samples[flip["sample"]][flip["signal"]] = flip["value"]
        write_wave(options["wave"], "tb", samples, {"hi": hi, "lo": lo}, ["clk", "en"])
        if data["baseline_wave_text"] is not None:
            Path(options["wave"]).write_text(data["baseline_wave_text"], encoding="utf-8")
        files["waveforms"] = [options["wave"]]
    write_json(options["result"], result_document(
        argv, options, "simulation", 0, 40, reports, {"errors": 0, "warnings": 0}, None, files))
    return data["baseline_process_exit"]


def replay(argv: list[str], options: dict, sources: list[str], data: dict) -> int:
    tb_text = Path("tb.sv").read_text(encoding="utf-8")
    dut_text = Path("dut.sv").read_text(encoding="utf-8")
    top = options["top"]
    instance = re.search(r"^\s*(\w+) dut\((.*)\);$", tb_text, re.M)
    ports = re.findall(r"\.(\w+)\(", instance.group(2))
    diagnostics = {"errors": 0, "warnings": 0}
    reports = {"info": 0, "warning": 0, "error": 0, "fatal": 0, "assertion_failures": 0}
    files = {"waveforms": [], "coverage": []}
    unknown = [p for p in ports if p not in ("clk", "en")]
    if unknown:
        print(f"tb.sv:3:7: error: port '{unknown[0]}' does not exist in 'fsm'", file=sys.stderr)
        diagnostics["errors"] = 1
        error = {"kind": "error", "message": f"port '{unknown[0]}' does not exist in 'fsm'",
                 "file": "tb.sv", "line": 3, "column": 7}
        write_json(options["result"], result_document(argv, options, "elaboration", 2, 0, reports,
                                                      diagnostics, error, files))
        return 2
    if "en" not in ports or data["warning"] == "unconnected":
        print("tb.sv:3:7: warning: input port 'en' has no connection [-Wunconnected-input-port]",
              file=sys.stderr)
        diagnostics["warnings"] = 1
    elif data["warning"] == "other":
        print("dut.sv:1:1: warning: something else [-Wother]", file=sys.stderr)
        diagnostics["warnings"] = 1

    drives = [m.group(1) for m in re.finditer(r"^\s*en = 1'b([01]);$", tb_text, re.M)]
    edges = tb_text.count("#5 clk = 1'b1;")
    free = re.search(r"logic hi\s*;", dut_text) is not None
    x_update = "hi <= 1'bx" in dut_text
    hi, lo = ("x", "x") if free else ("0", "0")
    samples = []
    for k in range(edges):
        en = drives[k] if k < len(drives) else "x"
        samples.append({"en": en, "hi": hi, "lo": lo})
        new_hi, new_lo = "x" if x_update else and_(not_(hi), lo), and_(not_(hi), not_(lo))
        if en == "1":
            hi, lo = new_hi, new_lo
        elif en != "0":
            hi, lo = (h if h == n else "x" for h, n in ((hi, new_hi), (lo, new_lo)))
    after = {"hi": hi, "lo": lo}

    seen = "module fsm_seen" in dut_text
    # The base circuit's flags, sample by sample, and the state after the last edge (for the toggles).
    states, flags = [], {"seen10": "0", "seen11": "0"}
    for s in [*samples, after]:
        states.append(dict(s, **flags))
        flags = {"seen10": "1" if and_(s["hi"], not_(s["lo"])) == "1" else flags["seen10"],
                 "seen11": "1" if and_(s["hi"], s["lo"]) == "1" else flags["seen11"]}
    covers = {} if seen else {
        "cp_10": sum(1 for s in samples if s["hi"] == "1" and s["lo"] == "0"),
        "cp_11": sum(1 for s in samples if s["hi"] == "1" and s["lo"] == "1"),
    }
    failures = []
    if data["assert_fail_line"]:
        failures = [k for k, s in enumerate(samples) if s["hi"] == "1" and s["lo"] == "0"]
    for k in failures:
        print(f"dut.sv:{data['assert_fail_line']}: error: Assertion failed [{top}.dut @ {10 * k + 5}ns]",
              file=sys.stderr)
    reports["error"] = reports["assertion_failures"] = len(failures)
    exit_code = 1 if failures and "fail-on-error" in options else 0

    for flip in data["flip"]:
        if flip["sample"] < len(samples):
            samples[flip["sample"]][flip["signal"]] = flip["value"]
    if not data["no_wave"] and "wave" in options:
        write_wave(options["wave"], top, samples, after, ports)
        files["waveforms"].append(options["wave"])

    directives = []
    for number, label in ((12, "cp_10"), (13, "cp_11")) if not seen else ():
        successes = covers[label] + data["successes_delta"].get(label, 0)
        successes = data["successes_by_edges"].get(str(edges), {}).get(label, successes)
        directives.append({"kind": "cover-property", "name": f"{top}.dut.{label}", "source": [0, number, 3],
                           "attempts": edges + data["attempts_delta"], "successes": successes, "vacuous": 0})
    design = hashlib.sha256((dut_text + tb_text).encode()).hexdigest()
    document = {"schema": "kirimasim.coverage/1", "definitions": "functional-1", "design": design,
                "instances": [], "points": [], "unmeasured": [], "directives": directives}
    if "code-coverage" in options:
        kinds = options["code-coverage"].split(",")
        rows = code_points(f"{top}.dut", samples, seen) + (toggle_points(f"{top}.dut", states) if seen else [])
        rows = [row for row in rows if row["kind"] in kinds]
        for row in list(rows):
            name = f"{row['kind']}:{row['source'][1]}:{row['source'][2]}:{row['ordinal']}"
            row["count"] = data["code_count_by_edges"].get(str(edges), {}).get(name, row["count"])
            row["arm"] = data["code_arm"].get(name, row["arm"])
            if name == data["code_duplicate"]:
                rows.append(dict(row, source=[1, *row["source"][1:]]))
        document["code"] = {"definitions": "code-2" if "toggle" in kinds else "code-1", "kinds": kinds,
                            "scopes": [top], "points": rows, "unmeasured": []}
    write_json(options["coverage"], document)
    files["coverage"].append(options["coverage"])
    write_json(options["result"], result_document(argv, options, "simulation", exit_code, 10 * edges, reports,
                                                  diagnostics, None, files))
    return exit_code


def write_wave(path: str, top: str, samples: list[dict], after: dict, ports: list[str]) -> None:
    lines = ["$timescale", "\t1 ns", "$end", f"$scope module {top} $end",
             "$var reg 1 ! clk $end", "$var reg 1 \" en $end", "$scope module dut $end",
             "$var wire 1 # clk $end", "$var wire 1 $ en $end", "$var reg 1 % hi $end", "$var reg 1 & lo $end",
             "$upscope $end", "$upscope $end", "$enddefinitions $end"]
    connected = "en" in ports

    def state(k: int) -> dict:
        return samples[k] if k < len(samples) else dict(after, en=samples[-1]["en"] if samples else "x")

    first = state(0)
    en0 = first["en"] if connected else "z"
    lines += ["#0", "$dumpvars", "0!", f"{first['en']}\"", "0#", f"{en0}$", f"{first['hi']}%",
              f"{first['lo']}&", "$end"]
    for k in range(len(samples)):
        nxt = state(k + 1)
        lines += [f"#{10 * k + 5}", "1!", "1#", f"{nxt['hi']}%", f"{nxt['lo']}&"]
        lines += [f"#{10 * k + 10}", "0!", "0#"]
        if k + 1 < len(samples):
            lines += [f"{nxt['en']}\"", f"{nxt['en'] if connected else 'z'}$"]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


PORT = re.compile(r"(input|output|inout)?\s*(?:logic|wire|reg)?\s*(?:\[(\d+):(\d+)\])?\s*(\w+)\s*$")


def ports_of(header: str) -> list[dict]:
    ports, direction, width = [], "input", 1
    for index, item in enumerate(part.strip() for part in header.split(",")):
        match = PORT.match(item)
        if not match:
            raise SystemExit(f"fake inspect: cannot read the port {item!r}")
        if match.group(1):
            direction = match.group(1)
            width = int(match.group(2)) - int(match.group(3)) + 1 if match.group(2) else 1
        ports.append({"index": index, "kind": "data", "name": match.group(4), "direction": direction,
                      "size": width, "vector": width > 1,
                      "type": {"text": "logic", "size": width, "signed": False, "fourState": True,
                               "packed": [], "unpacked": []}})
    return ports


def inspect(argv: list[str], data: dict) -> int:
    if data["inspect_exit"]:
        sys.stderr.write("kirimasim: error: no such file: inspect\n")
        return data["inspect_exit"]
    options, sources, _ = parse(argv[1:])
    top, path = options["top"], options["instance"]
    modules = {}
    for source in sources:
        text = Path(source).read_text(encoding="utf-8")
        for match in re.finditer(r"module\s+(\w+)\s*(?:\((.*?)\))?\s*;", text, re.S):
            modules[match.group(1)] = (source, ports_of(match.group(2)) if match.group(2) else [])
    query = "dut" if path == top else "simulation"
    name = top if query == "dut" else next(m for m in modules if m != top)
    source, ports = modules[name]
    instance = {"path": path, "definition": name, "kind": "module", "location": {"file": source, "line": 1},
                "library": "work", "ports": ports, "parameters": data["inspect_parameters"].get(query, [])}
    if query == "simulation":
        instance["definition"] = data["inspect_definition"] or name
        instance["location"]["file"] = data["inspect_file"] or source
        if data["inspect_ports"] is not None:
            instance["ports"] = data["inspect_ports"]
    children = [{"kind": "module", "ports": [], "parameters": [], "library": "work", **child,
                 "path": f"{path}.{child['path']}"} for child in data["inspect_children"].get(query, [])]
    if options.get("depth") != "all":
        children = []
    sys.stdout.write(json.dumps({"schema": "kirimasim.introspect/1",
                                 "tool": {"name": "kirimasim", "version": "0.6.1", "slang": "1340a98f"},
                                 "instances": [instance, *children]}))
    return 0


def main() -> int:
    argv = sys.argv[1:]
    log = os.environ.get("FAKE_KIRIMASIM_LOG")
    dump = "--dump-sir=1" in argv
    if log and (argv[:1] == ["inspect"] or dump):
        # Queries apart from the simulations, which the tests count.
        log += "-elaboration" if dump else "-inspect"
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(argv) + "\n")
    data = scenario()
    if data["sleep"]:
        time.sleep(data["sleep"])
    if argv[:1] == ["inspect"]:
        return inspect(argv, data)
    if dump:
        sys.stdout.write(data["sir"])
        return data["sir_exit"]
    options, sources, plusargs = parse(argv)
    if options.get("top") in REPLAY_TOPS:
        return replay(argv, options, sources, data)
    return baseline(argv, options, sources, plusargs, data)


if __name__ == "__main__":
    sys.exit(main())
