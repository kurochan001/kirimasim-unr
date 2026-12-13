"""The scan command: read one simulation run and classify the planned points."""

from __future__ import annotations

import platform
from dataclasses import dataclass

from . import __version__
from .coverage import (
    MAPPING_ERROR,
    NO_ATTEMPT,
    UNSUPPORTED,
    PointResult,
    check_coverage,
    check_result,
    classify,
    read_input,
)
from .keys import KEY_VERSION, model_key, point_key, run_key
from .plan import load_plan
from .report import (
    MANIFEST_SCHEMA,
    OutputDirectory,
    build_documents,
    exit_code_of,
    publish,
)

COMMAND = "scan"


@dataclass(frozen=True)
class ScanOutcome:
    exit_code: int
    out: str
    points: list[PointResult]
    report: dict


def run_scan(plan_text: str, out_text: str, argv: list[str]) -> ScanOutcome:
    out = OutputDirectory(out_text)
    out.check_absent()  # Stop before reading anything (CLI-01).

    plan = load_plan(plan_text)
    result = read_input("result", "結果ファイル", plan.result)
    coverage_file = read_input("coverage", "カバレッジ", plan.coverage)
    sources = [read_input("simulation-source", "ソース", s) for s in plan.sources]
    dut = read_input("formal-source", "DUT ソース", plan.formal_source)

    run = check_result(plan, result)
    coverage = check_coverage(coverage_file)
    points, unselected = classify(plan, coverage)
    exit_code = exit_code_of(points)

    inputs = [result, coverage_file, *sources, dut]
    input_hashes = [{"role": f.role, "sha256": f.sha256} for f in inputs]
    tools = {"kirimasim-unr": __version__, "simulator": run.tool}
    point_rows = []
    for point in points:
        target = point.target
        row = point.directive
        p_key = point_key(coverage.design, target.kind, target.name, row.source) if row else None
        m_key = model_key(plan, target, [dut.sha256])
        r_key = (run_key(p_key, m_key, COMMAND, input_hashes, plan.canonical_sha256, tools, plan)
                 if p_key else None)
        point_rows.append({
            "id": target.id,
            "kind": target.kind,
            "name": target.name,
            "label": target.label,
            "source": {"plan": list(target.source), "coverage": list(row.source) if row else None},
            "counters": dict(row.counts) if row else None,
            "scan": point.scan,
            "reason": point.reason,
            "message": point.detail,
            "warnings": point.warnings,
            "point_key": p_key,
            "model_key": m_key,
            "run_key": r_key,
        })

    simulation = {
        "tool": run.tool,
        "seed": run.seed,
        "options": list(run.options),
        "plusargs": list(run.plusargs),
        "end_reason": run.end_reason,
        "design": coverage.design,
        "warnings": {"diagnostics": run.diagnostics_warnings, "reports": run.report_warnings},
    }
    documents = build_documents(COMMAND, exit_code, point_rows, points, unselected, simulation)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "complete": True,
        "command": COMMAND,
        "argv": list(argv),
        "tool": {"name": "kirimasim-unr", "version": __version__},
        "key_version": KEY_VERSION,
        "conditions": {
            "python": platform.python_version(),
            "simulation_directory": "--result の引数と結果ファイルの場所から復元",
        },
        "plan": {"path": plan_text, "sha256": plan.sha256},
        "input_path_base": "plan_directory",
        "inputs": [{"role": f.role, "path": f.text, "sha256": f.sha256} for f in inputs],
        "exit_code": exit_code,
    }

    out.create()
    publish(out, documents, manifest)
    return ScanOutcome(exit_code, out_text, points, documents.report)


def problem_lines(points: list[PointResult]) -> list[str]:
    """One line per point that keeps the exit code from being 0."""
    lines = []
    for point in points:
        if point.scan in (MAPPING_ERROR, NO_ATTEMPT, UNSUPPORTED):
            detail = f": {point.detail}" if point.detail else ""
            lines.append(f"{point.target.id}: {point.scan}（{point.reason}）{detail}")
    return lines
