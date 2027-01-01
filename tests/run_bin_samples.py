"""Check the bin hints of a small U5 plan against actual four-state measurements.

Run with PYTHONPATH=. and KIRIMASIM. No checker or proof tools are needed.
Keep every trial, including the shortest counterexample, in a new directory.
This only tests the selected inputs, initial state, bench and seed.
"""

import argparse
from itertools import product
import json
import os
from pathlib import Path
import sys

from kirimasim_unr import bincatalog, binsearch, replay
from kirimasim_unr.errors import InputError, UnrError
from kirimasim_unr.scan import prepare


def compare(plan: str, directory: Path, simulator: Path, depth: int | None, four_state: bool, *,
            per_bin_hits: bool = False) -> dict:
    prep = prepare(plan)
    spec = prep.plan.bin_search
    if spec is None:
        raise ValueError("bin_search を指定した計画が必要です")
    selected = spec.conditions.keys() | spec.crosses.keys()
    if any(p.bin_row is None for p in prep.points if p.target.id in selected):
        raise ValueError("指定したすべての bin に実測が必要です")
    depth = prep.plan.depth if depth is None else depth
    if not 0 <= depth <= prep.plan.depth:
        raise ValueError("深さは0から計画の深さまでです")
    alphabet = "01xz" if four_state else "01"
    bits = sum(i.width for i in prep.plan.inputs)
    if bits * depth * (2 if four_state else 1) > 9:
        raise ValueError("入力列が1,024通りを超えます。--depth で深さを指定してください")
    directory.mkdir(parents=True)
    report = {"design": prep.coverage.design, "seed": prep.run.seed, "depth": depth, "alphabet": alphabet,
              "bins": sorted(selected), "trials": 0, "first": {}}
    try:
        report["catalog"] = bincatalog.check(simulator, prep, spec, directory, per_bin_hits=per_bin_hits)
    except InputError as error:
        if per_bin_hits or not (error.field or "").startswith("bin_search.conditions."):
            raise
        # This diagnostic sweep can still find the shortest real stimulus
        # exposing the difference. Even an empty sweep must report it.
        report["catalog"] = {"status": "MISMATCH", "message": str(error)}
    sampling = report["catalog"].get("sampling", {})
    if per_bin_hits and (problem := bincatalog.repeated_problem(report["catalog"])):
        raise ValueError(problem)
    model = binsearch.build(prep, prep.dut.data.decode(), [], sampling=sampling)
    if isinstance(model.hits_per_match, dict):
        report["hits_per_match_by_bin"] = model.hits_per_match
    if model.line_sites:
        report["sample_lines"] = {"trials": 0, "edges": 0, "calls": 0, "skipped": 0}
    limits = {p.target.id: p.bin_row.ref.at_least for p in prep.points if p.target.id in selected}
    for length in range(depth + 1):
        for word in product(alphabet, repeat=length * bits):
            pattern = "".join(word)
            stimulus = pattern.ljust(spec.stimulus_width, "0")
            trial = directory / f"trial-{report['trials']:04d}"
            record = {"directory": trial.name, "stimulus": stimulus, "edges": length}
            report["trials"] += 1
            try:
                actual, wave, execution = binsearch.measure(model, simulator, stimulus, length, trial)
                _, expected = binsearch.sample_counts(model, wave, pattern)
                if "sample_lines" in report:
                    totals = report["sample_lines"]
                    totals["trials"] += 1
                    for key in ("edges", "calls", "skipped"):
                        totals[key] += execution["sample_lines"][key]
            except replay.Finding as error:
                report["failure"] = {**record, "reason": error.reason, "message": error.message}
                return report
            if actual != expected:
                report["failure"] = {**record, "reason": "COUNT_MISMATCH", "measured": actual, "predicted": expected}
                return report
            for key, count in actual.items():
                if count >= limits[key]:
                    report["first"].setdefault(key, record)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--depth", type=int)
    parser.add_argument("--four-state", action="store_true")
    parser.add_argument("--per-bin-hits", action="store_true")
    args = parser.parse_args()
    if not os.access(os.environ.get("KIRIMASIM", ""), os.X_OK):
        parser.error("KIRIMASIM に本体を指定してください")
    try:
        report = compare(args.plan, args.directory.resolve(), Path(os.environ["KIRIMASIM"]).resolve(),
                         args.depth, args.four_state, per_bin_hits=args.per_bin_hits)
        (args.directory / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                     encoding="utf-8")
    except (OSError, UnrError, ValueError) as error:
        parser.error(str(error))
    if "failure" in report:
        failure = report["failure"]
        print(f"{failure['reason']}  +stim={failure['stimulus']} +edges={failure['edges']}  "
              f"{args.directory / failure['directory']}", file=sys.stderr)
        return 1
    if report["catalog"]["status"] == "MISMATCH":
        print(report["catalog"]["message"], file=sys.stderr)
        return 2
    print(f"{report['trials']} 通りで {len(report['bins'])} 点の回数が一致しました")
    return 0


if __name__ == "__main__":
    sys.exit(main())
