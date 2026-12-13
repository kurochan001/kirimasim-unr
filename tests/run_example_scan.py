"""Scan the example plan for the idle and drive runs (used by check.sh).

Uses the real outputs in runs/example when step 1 of docs/example/README.md
has been run there; otherwise builds a copy of the example with the fixed
inputs of tests/fixtures/l0. Expects S01 (two misses) and S02 (one hit, one
miss), and exits with a non-zero code if either differs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs" / "example"
NAMES = ("idle.json", "idle-result.json", "drive.json", "drive-result.json")
EXPECTED = {"idle": {"state_10": "MISS", "state_11": "MISS"},
            "drive": {"state_10": "HIT", "state_11": "MISS"}}


def drive_plan(plan: Path, destination: Path, absolute: bool) -> None:
    doc = json.loads(plan.read_text(encoding="utf-8"))
    for key, name in (("result", "drive-result.json"), ("coverage", "drive.json")):
        doc["simulation"][key] = str(RUNS / name) if absolute else f"../../runs/example/{name}"
    if absolute:
        doc["simulation"]["sources"] = [str(plan.parent / s) for s in doc["simulation"]["sources"]]
        doc["formal"]["source"] = str(plan.parent / doc["formal"]["source"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")


def shown(path: Path) -> str:
    """A path relative to the repository when it is inside it."""
    relative = os.path.relpath(path, REPO)
    return str(path) if relative.startswith("..") else relative


def main() -> int:
    if len(sys.argv) != 2:
        print("使い方: run_example_scan.py 出力先", file=sys.stderr)
        return 2
    out = Path(os.path.abspath(sys.argv[1]))
    out.mkdir(parents=True)
    real = all((RUNS / name).is_file() for name in NAMES)
    if real:
        kind = "runs/example の実出力"
        plans = {"idle": REPO / "docs/example/plan.json", "drive": out / "plans" / "drive.json"}
        drive_plan(plans["idle"], plans["drive"], absolute=True)
    else:
        kind = "固定入力 tests/fixtures/l0（runs/example に実出力がありません）"
        tree = out / "fixture-tree"
        shutil.copytree(REPO / "docs" / "example", tree / "docs" / "example")
        shutil.copytree(REPO / "tests" / "fixtures" / "l0", tree / "runs" / "example")
        plans = {"idle": tree / "docs/example/plan.json", "drive": tree / "docs/example/plan-drive.json"}
        drive_plan(plans["idle"], plans["drive"], absolute=False)

    print(f"例題の scan: {kind}")
    environment = dict(os.environ, PYTHONPATH=str(REPO), PYTHONDONTWRITEBYTECODE="1")
    failed = False
    for mode, plan in plans.items():
        target = out / f"scan-{mode}"
        process = subprocess.run(
            [sys.executable, "-m", "kirimasim_unr", "scan", shown(plan), "--out", shown(target)],
            cwd=REPO, env=environment, capture_output=True, text=True, encoding="utf-8",
        )
        sys.stdout.write(process.stdout)
        sys.stderr.write(process.stderr)
        scans = {}
        if process.returncode == 0:
            report = json.loads((target / "report.json").read_text(encoding="utf-8"))
            scans = {r["id"]: r["scan"] for r in report["results"]}
        ok = process.returncode == 0 and scans == EXPECTED[mode]
        failed |= not ok
        test_id = "S01" if mode == "idle" else "S02"
        print(f"  {test_id} {mode}: {'合格' if ok else '不合格'} 終了値 {process.returncode} {scans}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
