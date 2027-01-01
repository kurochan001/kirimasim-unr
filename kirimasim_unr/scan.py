"""The scan command: read one simulation run and classify the planned points.

``prepare`` is the input stage that analyze shares: it reads the plan, the
result file, the coverage and the sources, checks them, and classifies the
targets. It writes nothing.
"""

from __future__ import annotations

import platform
from dataclasses import dataclass
from typing import Any

from . import __version__, targets as tables
from .errors import InputError
from .coverage import (
    MAPPING_ERROR,
    NO_ATTEMPT,
    UNSUPPORTED,
    Coverage,
    InputFile,
    PointResult,
    SimulationRun,
    check_code_selection,
    check_coverage,
    check_result,
    classify,
    read_input,
)
from .keys import KEY_VERSION, model_key, point_key, run_key
from .plan import Plan, load_plan
from .report import (
    MANIFEST_SCHEMA,
    OutputDirectory,
    build_documents,
    exit_code_of,
    publish,
)

COMMAND = "scan"


@dataclass(frozen=True)
class Prepared:
    plan_text: str
    plan: Plan
    result: InputFile
    coverage_file: InputFile
    sources: list[InputFile]
    dut: InputFile
    run: SimulationRun
    coverage: Coverage
    points: list[PointResult]
    unselected: dict
    # Instances that a testbench bind adds inside the DUT, by path (kirimasim inspect, analyze only).
    bound: tuple[str, ...] = ()
    input_aliases: tuple[tuple[str, str], ...] = ()  # Input typedefs confirmed by both elaborations.
    multi_table: tables.Table | None = None

    @property
    def dut_files(self) -> list[InputFile]:
        return self.sources[:len(self.plan.formal_sources)] if self.plan.formal_sources else [self.dut]

    def staged_sources(self, parent: bytes) -> tuple[tuple[str, bytes], ...]:
        """Keep file boundaries and order. Never use a user path as an evidence destination."""
        return tuple(("dut.sv", parent) if i == self.plan.top_index else (f"source-{i}.sv", item.data)
                     for i, item in enumerate(self.dut_files))

    @property
    def inputs(self) -> list[InputFile]:
        return [self.result, self.coverage_file, *self.sources, self.dut]

    @property
    def input_hashes(self) -> list[dict[str, str]]:
        return [{"role": f.role, "sha256": f.sha256} for f in self.inputs]


@dataclass(frozen=True)
class ScanOutcome:
    exit_code: int
    out: str
    points: list[PointResult]
    report: dict


def prepare(plan_text: str) -> Prepared:
    plan = load_plan(plan_text)
    result = read_input("result", "結果ファイル", plan.result)
    coverage_file = read_input("coverage", "カバレッジ", plan.coverage)
    sources = [read_input("simulation-source", "ソース", s) for s in plan.sources]
    dut = read_input("formal-source", "DUT ソース", plan.formal_source)
    run = check_result(plan, result, coverage_file)
    coverage = check_coverage(coverage_file)
    check_code_selection(run, coverage, f"カバレッジ {coverage_file.text}")
    multi_table = None
    if plan.formal_sources:
        assert plan.code_targets and plan.compilation
        ordered = tuple((s.text, s.sha256) for s in sources[:len(plan.formal_sources)])
        if ordered[plan.top_index][1] != dut.sha256:
            raise InputError(plan.display, "formal.source", "読み込み中に親のソースが変わりました")
        identity = tables.SourceSet(ordered, plan.compilation, plan.top_index)
        multi_table = tables.load(plan.code_targets.path, plan.code_targets.text, source_set=identity)
        if multi_table.top != plan.formal_top or multi_table.clock != plan.clock:
            raise InputError(plan.display, "code_targets", "対応表の親またはクロックが計画と違います")
        names = plan.source_names if plan.source_names is not None else coverage.sources
        if (not coverage.sources or coverage.sources.count(run.dut_name) != 1
                or not names or names.count(run.dut_name) != 1 or any(
                    t.source[0] >= len(names) or names[t.source[0]] != run.dut_name for t in plan.targets)):
            raise InputError(plan.display, "targets", "測定の sources で親のファイル名を一意に照合できません")
        if any(p.instance == plan.instance and p.source_name != run.dut_name for p in coverage.code or ()):
            raise InputError(plan.display, "targets", "親の測定点が formal.source と一致しません")
    points, unselected = classify(plan, coverage, run.dut_name)
    return Prepared(plan_text, plan, result, coverage_file, sources, dut, run, coverage, points, unselected,
                    multi_table=multi_table)


def point_rows(prep: Prepared, command: str, tools: dict[str, Any], *,
               bin_hits_per_match: int | dict[str, int] = 1) -> list[dict[str, Any]]:
    rows = []
    for point in prep.points:
        target = point.target
        row = point.directive or point.code or point.bin_row
        p_key = (point_key(prep.coverage.design, target.kind, target.name, row.source,
                           target.ordinal, target.arm, target.bin_ref)
                 if row else None)
        step = bin_hits_per_match.get(target.id, 1) if isinstance(bin_hits_per_match, dict) else bin_hits_per_match
        m_key = model_key(prep.plan, target, [f.sha256 for f in prep.dut_files], bin_hits_per_match=step)
        r_key = (run_key(p_key, m_key, command, prep.input_hashes, prep.plan.canonical_sha256, tools,
                         prep.plan) if p_key else None)
        rows.append({
            "id": target.id,
            "kind": target.kind,
            "name": target.name,
            "label": target.label,
            "source": {"plan": list(target.source), "coverage": list(row.source) if row else None},
            **({"source_name": prep.coverage.sources[row.source[0]]}
               if row and prep.coverage.sources is not None else {}),
            **({"ordinal": target.ordinal, "arm": target.arm} if target.ordinal is not None else {}),
            **({"bin": target.bin_ref.record()} if target.bin_ref else {}),
            "counters": (dict(point.directive.counts) if point.directive else
                         {"hits": point.bin_row.hits, "at_least": point.bin_row.ref.at_least,
                          "bins": point.bin_row.bins, "weight": point.bin_row.weight} if point.bin_row else
                         {"count": point.code.count} if point.code and point.code.count is not None else None),
            "scan": point.scan,
            "reason": point.reason,
            "message": point.detail,
            "warnings": point.warnings,
            "point_key": p_key,
            "model_key": m_key,
            "run_key": r_key,
        })
    return rows


def simulation_record(prep: Prepared) -> dict[str, Any]:
    run = prep.run
    return {
        **({"dut": prep.multi_table.source_set.record()} if prep.multi_table and prep.multi_table.source_set else {}),
        "tool": run.tool,
        "seed": run.seed,
        "options": list(run.options),
        "plusargs": list(run.plusargs),
        "end_reason": run.end_reason,
        "design": prep.coverage.design,
        "coverage_sha256_verified": run.coverage_sha256_verified,
        "warnings": {"diagnostics": run.diagnostics_warnings, "reports": run.report_warnings},
    }


def manifest_base(command: str, argv: list[str], prep: Prepared, exit_code: int,
                  conditions: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "schema": MANIFEST_SCHEMA,
        "complete": True,
        "command": command,
        "argv": list(argv),
        "tool": {"name": "kirimasim-unr", "version": __version__},
        "key_version": KEY_VERSION,
        "conditions": {
            "python": platform.python_version(),
            "simulation_directory": "--result の引数と結果ファイルの場所から復元",
            **(conditions or {}),
        },
        "plan": {"path": prep.plan_text, "sha256": prep.plan.sha256},
        "input_path_base": "plan_directory",
        "inputs": [{"role": f.role, "path": f.text, "sha256": f.sha256} for f in prep.inputs],
        "exit_code": exit_code,
    }


def run_scan(plan_text: str, out_text: str, argv: list[str]) -> ScanOutcome:
    out = OutputDirectory(out_text)
    out.check_absent()  # Stop before reading anything (CLI-01).

    prep = prepare(plan_text)
    exit_code = exit_code_of(prep.points)
    tools = {"kirimasim-unr": __version__, "simulator": prep.run.tool}
    rows = point_rows(prep, COMMAND, tools)
    documents = build_documents(COMMAND, exit_code, rows, prep.points, prep.unselected,
                                simulation_record(prep))
    manifest = manifest_base(COMMAND, argv, prep, exit_code)
    if prep.multi_table:
        manifest["inputs"].append({"role": "code-targets", "path": prep.multi_table.display,
                                   "sha256": prep.multi_table.sha256})

    out.create()
    publish(out, documents, manifest)
    return ScanOutcome(exit_code, out_text, prep.points, documents.report)


def problem_lines(points: list[PointResult]) -> list[str]:
    """One line per point that keeps the exit code from being 0."""
    lines = []
    for point in points:
        if point.scan in (MAPPING_ERROR, NO_ATTEMPT, UNSUPPORTED):
            detail = f": {point.detail}" if point.detail else ""
            lines.append(f"{point.target.id}: {point.scan}（{point.reason}）{detail}")
    return lines
