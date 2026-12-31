"""C14. Compare both checkers with an independent enumerator on 96 small circuits.

Run from the repository root with KIRIMASIM, FORK and NATIVE. Use a new output
directory. The same example is elaborated with different initial states, iff
guards, second coverpoints and thresholds. Keep every plan and witness replay.
"""

from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "docs/example-u5"


def run(directory, command, expected=0):
    process = subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1"))
    if process.returncode != expected:
        raise RuntimeError(f"{directory}: exit {process.returncode}\n{process.stderr}\n{process.stdout}")


def reference(bits, initial, enable, invert):
    """Count just the current sample, before updating the register."""
    state = initial
    hits = [0] * 8
    for en in bits:
        second = state ^ invert
        hits[2 + second] += 1
        if en == enable:
            hits[state] += 1
            hits[4 + 2 * state + second] += 1
        state ^= en
    return hits


def compare(directory, initial, enable, invert, gated_limit, cross_limit):
    design = directory / "docs/example-u5"
    design.mkdir(parents=True)
    (directory / "runs/example-u5").mkdir(parents=True)
    source = (EXAMPLE / "pulse.sv").read_text().replace("state = 1'b0;", f"state = 1'b{initial};")
    bench = (EXAMPLE / "tb.sv").read_text().replace("option.at_least = 2;", f"option.at_least = {gated_limit};")
    bench = bench.replace("pairs: cross gated, inverse;",
                          f"pairs: cross gated, inverse {{ option.at_least = {cross_limit}; }}")
    bench = bench.replace("sample(en, q, !q)", f"sample({'en' if enable else '!en'}, q, {'!q' if invert else 'q'})")
    (design / "pulse.sv").write_text(source)
    (design / "tb.sv").write_text(bench)
    plan = json.loads((EXAMPLE / "plan-search.json").read_text())
    limits = [gated_limit] * 2 + [1] * 2 + [cross_limit] * 4
    terms = plan["bin_search"]["conditions"]
    for key in ("gated_low", "gated_high"):
        terms[key]["en"] = enable
    terms["inverse_low"]["q"] = invert
    terms["inverse_high"]["q"] = 1 - invert
    first = [None] * 8
    for length in range(5):
        for bits in product((0, 1), repeat=length):
            word = "".join(map(str, bits)).ljust(4, "0")
            counts = reference(bits, initial, enable, invert)
            # The zero-edge run is the baseline, so all eight bins are missed.
            base = "runs/example-u5/" + ("once" if not length else "trial")
            run(directory, [os.environ["KIRIMASIM"], "--top=tb", "--state=4", f"--coverage={base}.json",
                            f"--result={base}-result.json", "docs/example-u5/pulse.sv", "docs/example-u5/tb.sv",
                            f"+stim={word}", f"+edges={length}"])
            doc = json.loads((directory / f"{base}.json").read_text())
            if ([r["hits"] for r in doc["points"]] != counts or [r["at_least"] for r in doc["points"]] != limits):
                raise ValueError(f"{directory}: unexpected counters for {bits}, expected {counts}, {limits}")
            for i, (hits, limit) in enumerate(zip(counts, limits, strict=True)):
                if hits >= limit and first[i] is None:
                    first[i] = length
                if not length:
                    plan["targets"][i]["bin"].update(instance=doc["instances"][0]["id"], at_least=limit)
    (design / "plan-search.json").write_text(json.dumps(plan, indent=2) + "\n")
    run(directory, [sys.executable, "-m", "kirimasim_unr", "analyze", "docs/example-u5/plan-search.json",
                    "--rerun-baseline", "--out", "analysis"], expected=4)
    analysis = directory / "analysis"
    report = json.loads((analysis / "report.json").read_text())
    results = report["results"]
    catalog = report["analysis"]["baseline"]["bin_search"]["catalog"]
    expected = {t["id"]: {"points": [0, 1], "index": i} for i, t in enumerate(plan["targets"][4:])}
    if catalog["status"] != "CHECKED" or catalog["crosses"] != expected:
        raise ValueError(f"{directory}: missing or wrong automatic cross mapping: {catalog}")
    if json.loads((analysis / "review-candidates.json").read_text())["candidates"]:
        raise ValueError(f"{directory}: a bin became a candidate")
    replays = 0
    for row, target, edges, limit in zip(results, plan["targets"], first, limits, strict=True):
        verdict = "REACHABLE" if edges is not None else "INCONCLUSIVE"
        if row["id"] != target["id"] or row["verdict"] != verdict:
            raise ValueError(f"{directory}: expected {target['id']} {verdict}, got {row}")
        for backend in ("native", "informal"):
            info = row["backends"][backend]
            if edges is None:
                expected = "NOT_REACHED" if backend == "native" else "INCONCLUSIVE"
                if info["status"] != expected:
                    raise ValueError(f"{directory}: {backend} did not report {expected} for {row['id']}")
                continue
            check = json.loads((analysis / info["check"] / "check.json").read_text())
            if (info["sample"] + 1 != edges or info["witness"] != "REPLAYED"
                    or check["reach_time"] != {"before": limit - 1, "through": limit, "at_least": limit}):
                raise ValueError(f"{directory}: {backend} {row['id']} should reach {limit} at edge {edges}")
            replays += 1
    return replays


def main(out):
    for tool in ("KIRIMASIM", "FORK", "NATIVE"):
        if not os.access(os.environ.get(tool, ""), os.X_OK):
            raise SystemExit(f"Set {tool} to the executable")
        os.environ[tool] = os.path.abspath(os.environ[tool])
    out.mkdir(parents=True)
    cases = []
    for parameters in product(range(2), range(2), range(2), range(1, 5), range(1, 4)):
        name = "case-" + "-".join(map(str, parameters))
        count = compare(out / name, *parameters)
        cases.append({"name": name, "replays": count})
        print(f"{name}  {count} replays", flush=True)
    summary = {"cases": cases, "runs": 31 * len(cases), "points": 8 * len(cases),
               "replays": sum(c["replays"] for c in cases)}
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{len(cases)} designs, {summary['runs']} runs, {summary['points']} points, {summary['replays']} replays")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 tests/run_bin_matrix.py NEW_DIRECTORY")
    main(Path(sys.argv[1]))
