"""The analyze command (U1): search the missed covers with the checkers and replay the witnesses.

The input stage is scan's. Then, for every MISS point whose cover U1 can
handle, each checker of ``formal.backends`` searches the DUT up to the
plan's depth. A toggle from an arbitrary initial value can trigger one
more search after the first edge. UNR checks every report against the plan and the simulation,
checks and replays every witness of a selected cover on the unchanged DUT
with kirimasim (spec BMC-01, BMC-02), and combines the checkers' answers per
point. Nothing is proven unreachable by the searches.

With a ``proof`` section in the plan (U2b), the upstream shell then proves
every cover of the DUT once, writing certificates that independent tools
check (spec PR-01, route A); ``unreachable`` combines that with the
searches and builds the review candidates.

With a target table in the plan (``code_targets``, U3b), the missed lines
and branches are searched too: the table is checked against the
measurement (``targets``), each target becomes a cover in a copy of the
DUT that the checkers search, and a witness is replayed on the unchanged
DUT, where the point's own count must first rise at the witness's sample.
With a proof (U3c) the shell proves the monitored copy: a code point is
unreachable only when its target's certificate and those of the structure
monitors from its statement up to a root statement are checked.

With bin_search (U5), the checker searches explicit conditions sampled
before each edge. The original testbench measures the candidate input and
its prefix. No certificate or exclusion is derived from these conditions.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import __version__, backends, baseline, certificates, design, induction, modelgap, proof, regress, replay
from . import bincatalog, binsearch, screen, simcheck, unreachable
from . import targets as tables
from .backends import Backend, BackendRun, Problem
from .coverage import (HIT, MAPPING_ERROR, MISS, NO_ATTEMPT, UNSUPPORTED, InputFile, PointResult, check_code_selection,
                       check_coverage, check_result, read_input)
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED, InputError
from .jsonutil import dump_document, load_json, sha256_hex
from .keys import proof_key, search_key
from .replay import CodeGoal, Finding, ReplayContext, read_witness, replay_witness, witness_from_trace
from .report import OutputDirectory, build_documents, publish, write_file
from .scan import Prepared, manifest_base, point_rows, prepare, simulation_record

COMMAND = "analyze"
# OUT-02: when several problems remain, 3 wins over 2, 2 over 4, and 4 over 0.
EXIT_PRIORITY = (EXIT_FAILURE, EXIT_INPUT, EXIT_UNDECIDED, EXIT_OK)
FINDING_NOTE = "設計上の所見です。到達例の判定や到達不能の根拠には使いません"
TARGETS_EVIDENCE = "evidence/targets/"


@dataclass(frozen=True)
class Executables:
    """Paths given on the command line, or None to use the environment variable."""

    informal: str | None = None
    native: str | None = None
    kirimasim: str | None = None
    rerun_baseline: bool = False
    proof_tools: str | None = None
    regress_out: str | None = None  # U1d: the attempt's out/ of kirimasim-regress; write formal.json.
    per_bin_hits: bool = False

    def given(self, backend: Backend) -> str | None:
        return getattr(self, backend.name)


@dataclass(frozen=True)
class AnalyzeOutcome:
    exit_code: int
    out: str
    report: dict
    candidates: int = 0
    proof_planned: bool = False


@dataclass
class Search:
    """One checker's run and what it says about each searched point."""

    backend: Backend
    executable: Path | None
    run: BackendRun | None = None
    problem: Problem | None = None
    evidence: str = ""
    points: dict[str, dict[str, Any]] = field(default_factory=dict)
    retry_seconds: float = 0


@dataclass
class Generated:
    """U3b: the target table of the missed code points and the monitored DUT the checkers search (spec section 7)."""

    table: tables.Table
    goals: dict[str, tables.Target]  # Plan point ID → the table's target for it.
    work: Path | None = None  # The monitor run, until the output directory exists.
    check: tables.Check | None = None
    source: bytes = b""  # The monitored DUT, when code points are searched.
    structure_source: bytes = b""  # With the toggle monitors too, as the test ran it (U4a).
    toggle_run: Any = None  # The proof of the toggle monitors on that copy (proof.ProofRun).
    path: Path | None = None  # Where the checkers read it, in the evidence.
    # The ID of a target with a structure monitor → where a checker reached the monitor.
    decisions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    hit: set[str] = field(default_factory=set)  # Targets whose point the simulation hit.
    more: list[tuple[str, Any, Any, InputFile, InputFile]] = field(default_factory=list)  # code_target_runs.
    plan_hits: dict[str, PointResult] = field(default_factory=dict)  # Target label → the plan's hit code point.

    def labels(self) -> set[str]:
        """Every cover the monitors add to the searched copy (no toggle monitors: U4a)."""
        return {t.label for t in self.table.targets if t.searchable} | set(self.table.monitor_labels(toggles=False))

    def toggle_labels(self) -> list[str]:
        """The toggle monitors, proven on their own copy with the shadow registers (U4a)."""
        return [tables.DECISION_PREFIX + t.id for t in self.table.shadowed()]

    def code_goal(self, point_id: str) -> CodeGoal | None:
        goal = self.goals.get(point_id)
        if goal is None:
            return None
        return CodeGoal(goal.kind, goal.instance, goal.line, goal.column, goal.ordinal, goal.arm, (goal.kind,),
                        "dut.sv" if self.table.source_set else "")


def _label(point: PointResult, generated: Generated | None) -> str:
    """The cover the checkers search for a point: its own, or the generated target's."""
    if point.target.label is not None:
        return point.target.label
    if point.bin_row is not None:
        return binsearch.label(point.target)
    assert generated is not None
    return generated.goals[point.target.id].label


def combine(codes: list[int]) -> int:
    for code in EXIT_PRIORITY:
        if code in codes:
            return code
    return EXIT_OK


def _executable(given: str | None, variable: str, option: str, what: str) -> Path:
    text = given or os.environ.get(variable, "")
    source = f"{option}" if given else f"環境変数 {variable}"
    if not text:
        raise InputError(f"{what}の実行ファイル", None,
                         f"指定されていません。{option} か環境変数 {variable} で指定してください")
    path = Path(os.path.abspath(text))
    if not path.is_file() or not os.access(path, os.X_OK):
        raise InputError(f"{what}の実行ファイル {text}（{source}）", None, "実行できるファイルではありません")
    return path


def _checker(backend: Backend, executables: Executables) -> Path:
    path = _executable(executables.given(backend), backend.variable, backend.option,
                       f"{backend.command}（{backend.name}）")
    for companion in backend.companions:
        if not (path.parent / companion).is_file():
            raise InputError(f"{backend.command} の実行ファイル {path}", None,
                             f"同じディレクトリに {companion} がありません。2つのバイナリを同じ場所に置いてください")
    return path


def _scan_outcome(point: PointResult) -> dict[str, Any]:
    """The analyze verdict of a point that is not searched (spec OUT-01)."""
    if point.scan == HIT:
        return _outcome("NOT_RUN", "ALREADY_HIT", EXIT_OK)
    if point.scan == NO_ATTEMPT:
        return _outcome("NOT_RUN", "NO_ATTEMPT", EXIT_UNDECIDED, point.detail)
    if point.scan == UNSUPPORTED:
        return _outcome("UNSUPPORTED", point.reason or "UNSUPPORTED", EXIT_UNDECIDED, point.detail)
    assert point.scan == MAPPING_ERROR
    return _outcome("MAPPING_ERROR", point.reason or "MAPPING_ERROR", EXIT_INPUT, point.detail)


def _outcome(verdict: str, reason: str, exit_code: int, message: str | None = None,
             **rest: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"verdict": verdict, "reason": reason, "exit_code": exit_code}
    if message:
        out["message"] = message
    out.update(rest)
    return out


def _covers(prep: Prepared, hit: bool = False) -> set[str]:
    """Labels of every cover of the DUT, selected or not; with ``hit`` only those with successes.

    A cover in a generate block or a lower instance goes by its path in the DUT
    (``counts[2].cp``), as the checkers and the shell name it. A cover in an
    instance that the testbench binds into the DUT is not one of the DUT's.
    """
    prefix = prep.plan.instance + "."
    outside = tuple(f"{prefix}{path}." for path in prep.bound)
    return {d.name[len(prefix):] for d in prep.coverage.directives
            if d.name.startswith(prefix) and not d.name.startswith(outside)
            and (not hit or d.counts.get("successes", 0) > 0)}


def _check_required(plan: Plan, covers: set[str]) -> None:
    unknown = [label for label in plan.required if label not in covers]
    if plan.proof is not None and unknown:
        raise InputError(plan.display, "formal.required", f"{', '.join(unknown)} は DUT の cover ではありません")


def _write_json(path: Path, document: Any) -> None:
    write_file(path, dump_document(document))


def run_analyze(plan_text: str, out_text: str, argv: list[str], executables: Executables) -> AnalyzeOutcome:
    out = OutputDirectory(out_text)
    out.check_absent()  # Stop before reading anything (CLI-01).
    regress_root = regress.root(executables.regress_out, out_text) if executables.regress_out is not None else None
    prep = prepare(plan_text)
    plan = prep.plan
    if executables.per_bin_hits and not (executables.rerun_baseline and plan.bin_search):
        raise InputError(plan.display, "--per-bin-hits", "bin_search と --rerun-baseline が必要です")
    if regress_root is not None:
        regress.check_names([p.target.id for p in prep.points])

    outcomes: dict[str, dict[str, Any]] = {}
    try:
        dut_text = prep.dut.data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError(f"DUT ソース {prep.dut.text}", None, "UTF-8 として読めません") from None
    targets: list[PointResult] = []
    code_points: list[PointResult] = []
    clocks = screen.check_clocks(dut_text, plan.clock)
    partial = screen.check_self_contained(dut_text)
    if plan.formal_sources:
        for file in prep.dut_files:
            try:
                text = file.data.decode("utf-8")
            except UnicodeDecodeError:
                raise InputError(file.text, None, "UTF-8 として読めません") from None
            clocks = clocks or screen.check_clocks(text, plan.clock)
            if screen.check_self_contained(text):
                partial = f"{file.text} が `include で計画にないテキストを読み込むおそれがあります"
            if any(token in text for token in ("`__FILE__", "`line")):
                partial = f"{file.text} のファイル名や行番号を変更せずに再生できません"
    for point in prep.points:
        if point.scan != MISS:
            outcomes[point.target.id] = _scan_outcome(point)
            continue
        if point.bin_row is not None:
            row = point.bin_row
            spec = plan.bin_search
            if spec and (point.target.id in spec.conditions or point.target.id in spec.crosses):
                if partial or clocks:
                    reason = "SOURCE_NOT_SELF_CONTAINED" if partial else "CLOCK_NOT_SUPPORTED"
                    outcomes[point.target.id] = _outcome("UNSUPPORTED", reason, EXIT_UNDECIDED, partial or clocks)
                else:
                    targets.append(point)
                continue
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "NO_FORMAL_TARGET", EXIT_UNDECIDED,
                f"{row.ref.label} の bin {row.ref.name} は {row.hits}/{row.ref.at_least} 回です。"
                "サンプルの条件と必要回数を再現するフォーマルの目標がありません")
            continue
        if partial:
            outcomes[point.target.id] = _outcome("UNSUPPORTED", "SOURCE_NOT_SELF_CONTAINED", EXIT_UNDECIDED, partial)
            continue
        target = point.target
        row = point.code or point.directive
        assert row is not None
        if prep.coverage.sources is not None:
            name = prep.coverage.sources[row.source[0]]
            if name and name != prep.run.dut_name:
                outcomes[target.id] = _outcome(
                    "UNSUPPORTED", "SOURCE_NOT_IN_DUT", EXIT_UNDECIDED,
                    f"{name} の位置を単一の formal.source に対応付けられません")
                continue
        if point.code is not None:
            # A line, branch or toggle is searched through a generated target (U3b, U4a). Without a table
            # there is none: the generator belongs beside the simulator's slang (spec section 7, decision D6).
            kinds = (plan.code_target_kind,) if plan.code_target_kind else tables.KINDS
            if plan.code_targets is None or target.kind not in kinds:
                outcomes[target.id] = _outcome(
                    "UNSUPPORTED", "NO_FORMAL_TARGET", EXIT_UNDECIDED,
                    f"{target.kind} の点に対応するフォーマルの目標がありません（仕様 7 節、D6）。"
                    "この点を扱える対応表（code_targets）がありません。未達のまま残します")
                continue
            if clocks:
                outcomes[target.id] = _outcome("UNSUPPORTED", "CLOCK_NOT_SUPPORTED", EXIT_UNDECIDED, clocks)
                continue
            code_points.append(point)
            continue
        assert point.directive is not None
        if clocks:
            outcomes[target.id] = _outcome("UNSUPPORTED", "CLOCK_NOT_SUPPORTED", EXIT_UNDECIDED, clocks)
            continue
        _, line, column = point.directive.source
        check = screen.check_cover(dut_text, line, column, target.label, plan.clock, plan.formal_top)
        if not check.single_sample:
            outcomes[target.id] = _outcome("UNSUPPORTED", check.reason, EXIT_UNDECIDED, check.message)
            continue
        targets.append(point)
    generated = None
    bins = None
    if plan.bin_search and targets:
        mapped = plan.bin_search.conditions.keys() | plan.bin_search.crosses.keys()
        empty = {p.target.id for p in prep.points if p.empty_item is not None}
        missing = any(p.target.id in mapped and p.scan == MAPPING_ERROR for p in prep.points)
        broken_cross = any(key not in empty and empty.intersection(members)
                           for key, members in plan.bin_search.crosses.items())
        if missing or broken_cross:
            for point in targets:
                outcomes[point.target.id] = _outcome("MAPPING_ERROR", "BIN_DEFINITION_MISMATCH", EXIT_INPUT,
                                                     "探索条件に含まれる bin と元の測定を照合できません")
            targets = []
        else:
            bins = binsearch.build(prep, dut_text, targets)
    if code_points or prep.multi_table:
        generated = _generated(prep, dut_text, code_points, outcomes)
        targets += [p for p in code_points if p.target.id in generated.goals]

    _check_required(plan, _covers(prep))
    simulator = None
    searches: list[Search] = []
    tools: dict[str, Any] = {"kirimasim-unr": __version__, "simulator": prep.run.tool}
    shell = check_tools = inductor = None
    if targets or plan.formal_sources:
        for name in (plan.backends if targets else ()):
            backend = backends.BACKENDS[name]
            executable = None if plan.formal_sources and name != "native" else _checker(backend, executables)
            searches.append(Search(backend, executable))
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（再生用）")
        for search in searches:
            if search.executable is None:
                tools[search.backend.name] = {}
                continue
            files = [search.executable] + [search.executable.parent / c for c in search.backend.companions]
            tools[search.backend.name] = {f.name: sha256_hex(f.read_bytes()) for f in files}
        tools["replay_simulator"] = sha256_hex(simulator.read_bytes())
        if generated is not None:
            tools["code_targets"] = {"sha256": generated.table.sha256, "generator": dict(generated.table.generator),
                                     "runs": [{"result": r.sha256, "coverage": c.sha256}
                                              for _, _, _, r, c in generated.more]}
        if plan.proof is not None:
            shell, check_tools = _proof_tools(executables)
            tools["proof"] = {"informal": sha256_hex(shell.read_bytes()), **check_tools.hashes()}
            if "induction" in plan.proof.routes:
                inductor = _checker(backends.NATIVE, executables)
                tools["proof"]["induction"] = sha256_hex(inductor.read_bytes())

    inspection = None
    if targets or plan.formal_sources:
        # kirimasim inspect (P8 M1): the plan against the simulated instance and the DUT alone.
        assert simulator is not None
        inspection = design.inspect(simulator, plan, prep.run)
        if plan.formal_sources and not inspection.checked:
            raise InputError(plan.display, "formal.sources", "複数ファイルの DUT の階層を確認できません")
        prep = replace(prep, bound=inspection.bound, input_aliases=inspection.input_aliases)
        _check_required(plan, _covers(prep))
        if bins and not inspection.checked and inspection.unsupported is None:
            for point in targets:
                outcomes[point.target.id] = _outcome("UNSUPPORTED", "BIN_INSTANCE_UNCONFIRMED", EXIT_UNDECIDED,
                                                     "kirimasim inspect で元の回路のインスタンスを確認できません")
            targets = []
        elif inspection.unsupported is not None:
            reason, message = inspection.unsupported
            for point in targets:
                outcomes[point.target.id] = _outcome("UNSUPPORTED", reason, EXIT_UNDECIDED, message)
            targets = []
        elif (generated is not None and generated.table.default_parameters
              and (not inspection.parameters_confirmed or inspection.defaults != generated.table.default_parameters)):
            # The conditions contain elaborated constants. Leave independent named covers on the original DUT.
            for key in generated.goals:
                outcomes[key] = _outcome(
                    "UNSUPPORTED", "TARGET_PARAMETERS_UNCONFIRMED", EXIT_UNDECIDED,
                    "対応表の default_parameters と DUT 単独・測定時のパラメーターが一致し、上書きもないことを"
                    "確認できません。kirimasim inspect と生成器に使った DUT を確かめてください")
            targets = [p for p in targets if p.target.id not in generated.goals]
            generated = None

    # Even if all selected points were hit, verify the multi-file inputs and counts.
    check_multi = prep.multi_table and not partial and not clocks and inspection and not inspection.unsupported
    if generated is not None and (check_multi or any(p.target.id in generated.goals for p in targets)):
        # The table against the measurement and a re-run with the monitors (U3a), before any search.
        assert simulator is not None and inspection is not None
        generated.work = tables.temporary_directory()
        try:
            generated.check = tables.check(generated.table, prep, simulator, generated.work / "monitors",
                                           tuple((name, run, cov.code) for name, run, cov, _, _ in generated.more),
                                           modules=inspection.modules)
            if plan.code_target_kind and plan.proof:
                reproduced = tables.regenerate(generated.table, plan.code_target_kind, prep.dut.data,
                                               generated.work / "regenerated")
                generated.check.record["regeneration"] = reproduced
            if "regeneration" in generated.check.record:
                tools["code_targets"]["producer"] = generated.check.record["regeneration"].get("sha256")
        except BaseException:
            tables.remove(generated.work)
            raise
        targets = _apply_table_check(generated, targets, outcomes)

    if executables.rerun_baseline and simulator is None:
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（基準再実行用）")
    rerun = None
    if executables.rerun_baseline or plan.formal_sources:
        assert simulator is not None
        original = load_json(prep.coverage_file.data, f"カバレッジ {prep.coverage_file.text}")
        # Compare invariants or explicit bin conditions with the DUT's waveform.
        try:
            rerun = baseline.rerun(simulator, prep.run.args, prep.run.directory, prep.run.seed, original,
                                   plan.instance if (plan.proof or bins) and targets else None,
                                   check_args=bool(plan.formal_sources))
            if plan.formal_sources:
                if generated:
                    for i, (_, run, _, _, coverage) in enumerate(generated.more, 2):
                        extra = baseline.rerun(simulator, run.args, run.directory, run.seed,
                                               load_json(coverage.data, coverage.text), check_args=True)
                        baseline.move_into(extra, rerun.directory / f"run-{i}")
                        rerun.record.setdefault("more_runs", []).append(dict(extra.record, evidence=f"run-{i}/"))
                for file in prep.sources:
                    if sha256_hex(file.path.read_bytes()) != file.sha256:
                        raise InputError(plan.display, "simulation.sources", f"照合中に {file.text} が変わりました")
            if bins and targets:
                bins = _bin_baseline(bins, simulator, rerun, targets, dut_text, per_bin_hits=executables.per_bin_hits)
                if bins is None:
                    message = rerun.record["bin_search"].get("message", "複数の採取箇所の条件と各行の実測を確認できません")
                    for point in targets:
                        outcomes[point.target.id] = _outcome(
                            "UNSUPPORTED", "SAMPLE_COUNT_UNCONFIRMED", EXIT_UNDECIDED, message)
                    targets = []
        except BaseException:
            if rerun:
                shutil.rmtree(rerun.directory, ignore_errors=True)
            if generated is not None and generated.work is not None:
                tables.remove(generated.work)
            raise

    if bins:
        # Hash the exact monitors sent to the checkers after resolving sample counts.
        tools["bin_search"] = {"sha256": sha256_hex(bins.source)}
    rows = point_rows(prep, COMMAND, tools, bin_hits_per_match=bins.hits_per_match if bins else 1)
    run_keys = {row["id"]: row["run_key"] for row in rows}
    try:
        out.create()
    except BaseException:
        if rerun:
            shutil.rmtree(rerun.directory, ignore_errors=True)
        if generated is not None and generated.work is not None:
            tables.remove(generated.work)
        raise
    analysis: dict[str, Any] = {"backends": {}, "findings": []}
    if generated is not None and generated.work is not None:
        _place_generated(generated, prep, out, targets, analysis)
    if rerun:
        (out.path / "evidence").mkdir(exist_ok=True)
        baseline.move_into(rerun, out.path / "evidence" / "baseline")
        analysis["baseline"] = dict(rerun.record, evidence="evidence/baseline/",
                                    message="元の実行を同じ引数と種で再実行し、design とカバレッジが一致しました")
    if inspection is not None:
        directory = out.path / unreachable.INSPECT_EVIDENCE
        directory.mkdir(parents=True)
        for name, data in inspection.files.items():
            write_file(directory / name, data)
        analysis["inspect"] = dict(inspection.record, evidence=unreachable.INSPECT_EVIDENCE)
    if targets:
        assert simulator is not None
        if bins:
            path = out.path / binsearch.SOURCE
            path.parent.mkdir(parents=True)
            write_file(path, bins.source)
            analysis["bin_search"] = {"source": binsearch.SOURCE, "sha256": sha256_hex(bins.source),
                                      "inputs": [{"name": i.name, "width": i.width} for i in plan.inputs],
                                      "mapping": plan.data["bin_search"], "proof": False}
            if isinstance(bins.hits_per_match, dict):
                analysis["bin_search"]["hits_per_match_by_bin"] = bins.hits_per_match
            elif bins.hits_per_match > 1:
                analysis["bin_search"]["hits_per_match"] = bins.hits_per_match
        for search in searches:
            _search(prep, out, search, targets, dut_text, simulator, tools, run_keys, analysis, generated, bins=bins)
            if generated is not None and "reset" in plan.assumption_roles.values():
                _retry_toggles(prep, out, search, targets, dut_text, simulator, tools, run_keys, analysis, generated)
        for point in targets:
            outcomes[point.target.id] = _decide(point, searches, plan.depth)
            if bins:
                goal = bins.goals[point.target.id]
                outcomes[point.target.id]["bin_target"] = {
                    "label": binsearch.label(point.target), "condition": goal.condition, "at_least": goal.threshold}
        if generated is not None:
            _decision_violations(generated, targets, outcomes)
    if generated is not None:
        for point_id, goal in generated.goals.items():
            outcomes[point_id]["generated_target"] = {"id": goal.id, "label": goal.label,
                                                      "condition": goal.condition}
            if goal.instance:
                outcomes[point_id]["generated_target"]["instance"] = goal.instance
    review: list[dict[str, Any]] = []
    if targets and plan.proof is not None:
        assert shell is not None and check_tools is not None
        # A generated target's proof belongs to its table: a new table (or generator) never reuses the location.
        proof_tools = {**tools["proof"], **({"code_targets": tools["code_targets"]} if generated else {})}
        main = _prove(prep, out, shell, check_tools, proof_tools, targets, outcomes, analysis, generated)
        required_ids = {p.target.id for p in prep.points if p.target.label in plan.required}
        confirmed = inspection is not None and inspection.parameters_confirmed
        labels = {p.target.id: _label(p, generated) for p in prep.points
                  if p.target.label is not None or (generated is not None and p.target.id in generated.goals)}
        if inductor is not None:
            model = generated.source if generated is not None and generated.path is not None else prep.dut.data
            for point_id, outcome in outcomes.items():
                if outcome["verdict"] == "UNREACHABLE":
                    induction.confirm(outcome, out.path, run_keys[point_id], plan, point_id, labels[point_id],
                                      model, inductor, tools["proof"]["induction"],
                                      main.properties[labels[point_id]].certificate)
        constructs = tables.four_state_constructs(dut_text) if generated is not None else []
        # A generated condition may hide an X item of the DUT: no model input shows it (spec PR-02).
        code_gaps = {i: f"DUT に4値の書き方（{', '.join(constructs)}）があり、生成した目標の2値の条件が"
                        "X・Z の場合を取りこぼしていないことを確かめられません" for i in (generated.goals if constructs else {})}
        if generated is not None:
            for point_id, goal in generated.goals.items():
                if goal.expression and goal.expression.needs_four_state_proof(goal.ordinal):
                    code_gaps.setdefault(point_id, f"{goal.arm} は他方の項が X・Z でも生じるため、"
                                                   "2値での到達不能だけでは判定できません")
        model_gaps: tuple[modelgap.Gap, ...] = ()
        if any(outcome["verdict"] == "UNREACHABLE" for outcome in outcomes.values()):
            # The elaborated DUT, for what the equations of the proof do not show (spec PR-02).
            assert simulator is not None
            directory = out.path / modelgap.EVIDENCE
            directory.mkdir(parents=True)
            elaboration = modelgap.check(simulator, plan.formal_top, prep.dut.data, directory)
            analysis["elaboration"] = dict(elaboration.record, evidence=modelgap.EVIDENCE)
            model_gaps = elaboration.gaps
        unreachable.withhold(outcomes, rerun is not None, dut_text, plan.parameter_overrides, required_ids, main,
                             labels, "reset" in plan.assumption_roles.values(), confirmed, code_gaps, model_gaps)
        review = unreachable.candidates(outcomes, rows, out.path,
                                        unreachable.scope(plan.assumptions, plan.assumption_roles),
                                        plan.parameter_overrides, confirmed,
                                        _code_candidates(generated, main, outcomes, plan.result.text)
                                        if generated else None)

    exit_code = combine([o["exit_code"] for o in outcomes.values()])
    if regress_root is not None:
        seconds = {s.backend.name: s.run.execution.duration_s + s.retry_seconds
                   for s in searches if s.run is not None and s.run.execution is not None}
        _write_json(out.path / regress.MANIFEST, regress.manifest(
            [p.target.id for p in prep.points], outcomes, out.path, regress_root, plan.depth,
            regress.tool_list(__version__, prep.run.tool, tools), seconds))
    documents = build_documents(COMMAND, exit_code, rows, prep.points, prep.unselected,
                                simulation_record(prep), outcomes, {"analysis": analysis}, review)
    conditions = {"executables": {
        **{s.backend.name: str(s.executable) for s in searches if s.executable is not None},
        "kirimasim": str(simulator) if simulator else None,
        **({"informal_shell": str(shell), "proof_tools": str(check_tools.directory)} if check_tools else {}),
        **({"induction": str(inductor)} if inductor else {}),
    }}
    manifest = manifest_base(COMMAND, argv, prep, exit_code, conditions)
    if generated is not None:
        assert plan.code_targets is not None
        manifest["inputs"] += [{"role": "code-targets", "path": plan.code_targets.text,
                                "sha256": generated.table.sha256}]
        manifest["inputs"] += [{"role": f.role, "path": f.text, "sha256": f.sha256}
                               for _, _, _, r, c in generated.more for f in (r, c)]
    publish(out, documents, manifest)
    return AnalyzeOutcome(exit_code, out_text, documents.report, len(review), plan.proof is not None)


def _bin_baseline(model: binsearch.Model, simulator: Path, rerun: baseline.Baseline,
                  targets: list[PointResult], text: str, *, per_bin_hits: bool = False) -> binsearch.Model | None:
    """Resolve the number of calls before comparing with any measured hit count."""
    catalog = None
    if model.spec.conditions:
        try:
            catalog = bincatalog.check(simulator, model.prep, model.spec, rerun.directory, per_bin_hits=per_bin_hits)
        except InputError as error:
            raise InputError("基準再実行", None, str(error)) from None
        sampling = catalog.get("sampling", {})
        sites = sampling.get("repeated") or sampling.get("guarded")
        problem = bincatalog.repeated_problem(catalog) if per_bin_hits else None
        if problem or (sites and sites["status"] != "CHECKED"):
            # Neither repeated visits nor independent selectors can use a
            # single-call fallback, even when the baseline has zero edges.
            rerun.record["bin_search"] = {"status": "UNAVAILABLE", "catalog": catalog}
            if problem:
                rerun.record["bin_search"]["message"] = problem
            return None
        if sampling.get("repeated"):
            model = binsearch.build(model.prep, text, targets, sampling=sampling)
        else:
            model = replace(model, sampling=sampling)
    record = binsearch.check_baseline(model, rerun.directory)
    if catalog is not None:
        record["catalog"] = catalog
    rerun.record["bin_search"] = record
    return model


def _proof_tools(executables: Executables) -> tuple[Path, certificates.CheckTools]:
    """The upstream shell next to the fork's CLI, and the independent checkers."""
    fork = _checker(backends.INFORMAL, executables)
    shell = fork.parent / "informal"
    if not os.access(shell, os.X_OK):
        raise InputError(f"上流シェル {shell}", None, "実行できるファイルではありません（証明に使います）")
    given = executables.proof_tools
    text = given or os.environ.get("PROOF_TOOLS", "")
    display = f"証明書の検査器 {text}（{'--proof-tools' if given else '環境変数 PROOF_TOOLS'}）"
    if not text:
        raise InputError("証明書の検査器", None,
                         "指定されていません。--proof-tools か環境変数 PROOF_TOOLS で、Certifaiger・AIGER ツール・"
                         "Kissat を置いたディレクトリを指定してください")
    return shell, certificates.find_tools(text, display)


def _prove(prep: Prepared, out: OutputDirectory, shell: Path, check_tools: certificates.CheckTools,
           tool_hashes: dict[str, Any], targets: list[PointResult],
           outcomes: dict[str, dict[str, Any]], analysis: dict[str, Any],
           generated: Generated | None = None) -> proof.ProofRun:
    """Run the proof (and the runs without the environment assumptions) and fold it into ``outcomes``.

    With environment assumptions, one run disables them all (``without_environment``). With two or
    more, one more run per assumption disables only that one (``without_each``), so the review sees
    which assumption a proof leans on (spec PR-01). None of them is checked: reference only.

    With generated targets (U3c) the shell proves the monitored copy of the DUT, and a code point
    keeps UNREACHABLE only when its target is anchored (``_anchor``).
    """
    plan = prep.plan
    assert plan.proof is not None
    labels = [_label(p, generated) for p in targets]
    ports = (plan.clock, *(i.name for i in plan.inputs))
    covers, hits = _covers(prep), _covers(prep, hit=True)
    model, monitors = prep.dut.data, set()
    if generated is not None and generated.path is not None:
        model, monitors = generated.source, generated.labels()
        assert generated.check is not None
        # The targets whose point the test hit must stay reachable, like the hit covers (rules 1 and 3).
        hits |= {generated.table.by_id()[i].label for i in generated.hit if i not in generated.check.problems}
    code_points = {_label(p, generated): p for p in targets if p.code is not None}

    def run(disabled: tuple[str, ...], tools: certificates.CheckTools | None) -> proof.ProofRun:
        key = proof_key(plan, [sha256_hex(model)], tool_hashes, disabled)
        return proof.run(shell, tools, plan.formal_top, plan.clock, ports, model, plan.assumptions,
                         disabled, covers | monitors, labels, out.path / "evidence" / key, f"evidence/{key}/",
                         plan.proof.timeout_s)

    main = run((), check_tools)
    environment = plan.environment()
    relaxed = run(environment, None) if environment else None
    each = {label: run((label,), None) for label in environment} if len(environment) > 1 else {}
    if relaxed is not None and not each:
        each = {environment[0]: relaxed}  # One environment assumption: the same run.
    for point in targets:
        outcomes[point.target.id] = unreachable.combine(outcomes[point.target.id], main, relaxed,
                                                        _label(point, generated), each)
    toggles = None
    if generated is not None and generated.path is not None and any(
            p.target.kind in ("toggle", "fsm") and p.target.id in generated.goals for p in targets):
        # The toggle monitors need shadow registers, so the shell proves them on the copy the test ran (U4a).
        whole = generated.structure_source
        key = proof_key(plan, [sha256_hex(whole)], tool_hashes, ())
        toggles = proof.run(shell, check_tools, plan.formal_top, plan.clock, ports, whole, plan.assumptions, (),
                            covers | monitors | set(generated.toggle_labels()), generated.toggle_labels(),
                            out.path / "evidence" / key, f"evidence/{key}/", plan.proof.timeout_s)
        generated.toggle_run = toggles
    structure = (_anchor(generated, main, targets, outcomes, toggles)
                 if generated is not None and monitors else None)
    waves = _waves(prep, out, outcomes)
    simulated = {}
    for point in targets:
        prop = main.properties.get(_label(point, generated)) if main.problem is None else None
        if prop is not None and prop.certificate is not None:
            simulated[point.target.id] = simcheck.check(prop.certificate, waves, plan.clock)
    unreachable.apply_simulation(outcomes, simulated)
    if "reset" in plan.assumption_roles.values():
        # The states the reset must set: X at a clock after the reset, they hold a candidate back (PR-02).
        baseline = next((w for w in waves if w.path == "evidence/baseline/wave.vcd"), None)
        for point in targets:
            prop = main.properties.get(_label(point, generated)) if main.problem is None else None
            outcome = outcomes[point.target.id]
            if prop is not None and prop.open_states() and isinstance(outcome.get("proof"), dict):
                outcome["proof"]["states_after_reset"] = simcheck.states_after_reset(
                    baseline, plan.clock, prop.open_states(), prop.widths, plan.formal_top)
    states = unreachable.required_state(main, plan.required)
    confirmed = unreachable.required_state(main, tuple(sorted(hits))) if plan.assumptions else {}
    unreachable.apply_required(outcomes, {**confirmed, **states}, plan.assumptions, hits)
    if not plan.assumptions:
        for label, state in states.items():
            if state == "UNREACHABLE":
                analysis["findings"].append({
                    "kind": "required", "id": label, "status": state,
                    "message": "必須の動作に、仮定なしで到達できないと上流シェルが答えました。"
                               "RTL の不具合の候補です（仕様 PR-02）。対象の点の除外には使いません"})
    if generated is not None and monitors:
        # The plan's hit code points too, by their targets' labels.
        code_points.update(generated.plan_hits)
    analysis["findings"].extend(unreachable.apply_hits(outcomes, prep.points, hits, main, code_points))
    record: dict[str, Any] = {
        "route": unreachable.ROUTE,
        "engines": list(proof.ENGINES),
        "timeout_s": plan.proof.timeout_s,
        "run": main.summary(),
        "required": states,
        "hits": confirmed,
        "scope": unreachable.scope(plan.assumptions, plan.assumption_roles),
        "checked_scope": unreachable.CHECKED_SCOPE,
    }
    if structure is not None:
        record["structure"] = structure
    if toggles is not None:
        record["fsm" if plan.code_target_kind == "fsm" else "toggles"] = toggles.summary()
    if relaxed is not None:
        record["without_environment"] = relaxed.summary()
        record["without_each"] = {label: item.summary() for label, item in each.items()}
    analysis["proof"] = record
    for item in {id(i): i for i in (main, relaxed, *each.values()) if i is not None}.values():
        _write_json(item.directory / "proof.json", item.summary())
    return main


def _waves(prep: Prepared, out: OutputDirectory, outcomes: dict[str, dict[str, Any]]) -> list[simcheck.Wave]:
    """The simulated runs of the DUT in the output: the baseline re-run and the witness replays."""
    plan = prep.plan
    found = []
    wave = simcheck.load_wave(out.path, "evidence/baseline/wave.vcd", tuple(plan.instance.split(".")))
    if wave is not None:
        found.append(wave)
    scope = (replay.testbench_name(plan.formal_top), replay.INSTANCE)
    checks = sorted({record["check"] for outcome in outcomes.values()
                     for record in (outcome.get("backends") or {}).values()
                     if record.get("witness") == "REPLAYED" and record.get("check")})
    for check in checks:
        for path in sorted((out.path / check / "replay").glob("replay-*/wave.vcd")):
            wave = simcheck.load_wave(out.path, path.relative_to(out.path).as_posix(), scope)
            if wave is not None:
                found.append(wave)
    return found


def _retry_toggles(prep: Prepared, out: OutputDirectory, search: Search, targets: list[PointResult],
                   dut_text: str, simulator: Path, tools: dict[str, Any], run_keys: dict[str, str | None],
                   analysis: dict[str, Any], generated: Generated) -> None:
    """One extra search per backend for changes from a free state at the first reset.

    A miss on the restricted model says nothing about the original target.
    Keep both searches and only accept a later hit after replay on the original DUT.
    """
    retry = [p for p in targets if p.target.kind == "toggle"
             and search.points[p.target.id]["reason"] == "WITNESS_NEEDS_INITIAL_STATE"
             and search.points[p.target.id]["backend"].get("sample") == 0]
    if not retry:
        return
    labels = frozenset(generated.goals[p.target.id].label for p in retry)
    source = tables.monitor_source(dut_text, generated.table, prep.plan.clock, simulation=False,
                                   after_first=labels)[0].encode("utf-8")
    name = search.backend.name
    path = f"{TARGETS_EVIDENCE}after-first-{name}.sv"
    write_file(out.path / path, source)
    model = replace(generated, path=out.path / path, source=source)
    other = Search(search.backend, search.executable)
    detail: dict[str, Any] = {"backends": {}, "findings": []}
    _search(prep, out, other, retry, dut_text, simulator, tools, run_keys, detail, model, after_first=True)
    if other.run and other.run.execution:
        search.retry_seconds = other.run.execution.duration_s
    analysis["backends"][name]["after_first"] = dict(
        detail["backends"][name], dut=path, sha256=sha256_hex(source), labels=sorted(labels),
        findings=detail["findings"])
    for p in retry:
        key = p.target.id
        first, second = search.points[key], other.points[key]
        if second["verdict"] == "REACHABLE" or second["exit_code"] in (EXIT_INPUT, EXIT_FAILURE):
            second["backend"]["first_attempt"] = first["backend"]
            search.points[key] = second
        else:
            first["backend"]["after_first"] = dict(second["backend"], outcome=second["reason"])


def _search(prep: Prepared, out: OutputDirectory, search: Search, targets: list[PointResult], dut_text: str,
            simulator: Path, tools: dict[str, Any], run_keys: dict[str, str | None],
            analysis: dict[str, Any], generated: Generated | None = None, *, after_first: bool = False,
            bins: binsearch.Model | None = None) -> None:
    """Run one checker and decide what it says about each target (``search.points``).

    With generated targets, the checker searches the monitored copy of the DUT;
    the witnesses are still replayed on the unchanged DUT.
    """
    plan = prep.plan
    backend = search.backend
    model_path, model_sha, monitors = plan.formal_source.path, prep.dut.sha256, set()
    if generated is not None and generated.path is not None:
        model_path, model_sha, monitors = generated.path, sha256_hex(generated.source), generated.labels()
    elif bins:
        model_path, model_sha, monitors = out.path / binsearch.SOURCE, sha256_hex(bins.source), bins.labels
    staged = ()
    if plan.formal_sources:
        assert generated is not None and generated.path is not None
        staged = prep.staged_sources(generated.source)
    hashes = [sha256_hex(data) for _, data in staged] if staged else [model_sha]
    key = search_key(plan, hashes, backend.name, tools[backend.name])
    evidence = out.path / "evidence" / key
    evidence.mkdir(parents=True)
    search.evidence = f"evidence/{key}/"
    if search.executable is None:
        run = BackendRun(backend, evidence / backend.name, problem=Problem(
            "UNSUPPORTED", "MULTIPLE_SOURCES_UNSUPPORTED", EXIT_UNDECIDED,
            "この検証器では複数ファイルのコンパイル単位を保持できません"))
    else:
        for name, data in staged:
            write_file(evidence / name, data)
        run = backends.run(backend, search.executable, plan.formal_top, plan.depth, model_path,
                           evidence, plan.timeout_s, plan.native_budget if backend.name == "native" else None,
                           sources=tuple(name for name, _ in staged), compilation=plan.compilation)
        if staged and any((evidence / name).read_bytes() != data for name, data in staged):
            run.problem = Problem("ERROR", "INPUT_CHANGED", EXIT_FAILURE, "探索中に DUT が変わりました")
    search.run = run
    problem = run.problem
    copied = run.directory / "design.sv"
    if problem is None and copied.is_file() and sha256_hex(copied.read_bytes()) != model_sha:
        problem = Problem("ERROR", "INPUT_CHANGED", EXIT_FAILURE,
                          "検証器が読んだ DUT が、UNR が読んだ DUT と違います。実行中に書き換えられました")
    if problem is None or problem.verdict == "INCONSISTENT":
        inventory = backends.check_inventory(run, plan.assumptions, _covers(prep) | monitors,
                                             [_label(p, generated) for p in targets])
        problem = inventory or problem
        if inventory is None and backend.witness == "trace" and run.report and "signals" in run.report:
            # Also check a completed miss with no trace: an input classified
            # as state would change the model on which the bound was checked.
            signals = run.report["signals"]
            planned = {i.name: i.width for i in plan.inputs}
            if not backends.inputs_match(signals, plan.clock, planned):
                problem = Problem("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH", EXIT_INPUT,
                                  "独自版の signals が計画の入力の名前、幅またはクロックと一致しません")
    search.problem = problem
    summary = run.summary()
    if problem is not None:
        summary["problem"] = {"verdict": problem.verdict, "reason": problem.reason, "message": problem.message}
    summary.update({"evidence": search.evidence, "depth": plan.depth, "timeout_s": plan.timeout_s})
    analysis["backends"][backend.name] = summary
    _write_json(evidence / "invocation.json", {
        "backend": backend.name,
        **({"compilation": plan.compilation, "sources": [
            {"path": file.text, "staged": name, "original_sha256": file.sha256, "sha256": sha}
            for file, (name, _), sha in zip(prep.dut_files, staged, hashes, strict=True)]} if staged else {}),
        "execution": run.execution.record() if run.execution else None,
        "executables": tools[backend.name],
        "timeout_s": plan.timeout_s,
        "internal_budget": summary["internal_budget"],
        "note": "timeout_s は外側からの打ち切りだけに使います。検証器の内部予算は延びません",
    })
    usable = run.report is not None and (problem is None or problem.verdict == "INCONSISTENT")
    if usable:
        for (kind, pid), prop in sorted(run.properties.items()):
            if kind == "assert" and prop["status"] == "FAILED":
                finding = {"backend": backend.name, "kind": "assert", "id": pid, "status": "FAILED",
                           "sample": prop["sample"], "message": FINDING_NOTE}
                if backend.witness == "vcd":
                    finding["vcd"] = f"{search.evidence}{backend.name}/{prop['vcd']}"
                else:
                    finding["trace"] = prop["trace"]
                    if "unknown_reads" in prop:
                        finding["unknown_reads"] = prop["unknown_reads"]
                        finding["message"] = "不定な値や実行順序に依存する所見です。再生で確認していません"
                analysis["findings"].append(finding)

    ctx = ReplayContext(
        simulator=simulator,
        dut_bytes=prep.dut.data,
        dut_text=dut_text,
        formal_top=plan.formal_top,
        clock=plan.clock,
        asserts=frozenset(pid for kind, pid in run.properties if kind == "assert"),
        assumptions=frozenset(plan.assumptions),
        version=__version__,
        enum_inputs=replay.enum_inputs(dut_text, prep.input_aliases),
        sources=prep.staged_sources(prep.dut.data) if staged else (),
        compilation=plan.compilation,
    )
    for point in targets:
        target = point.target
        label = _label(point, generated)
        code = generated.code_goal(target.id) if generated is not None else None
        prop = run.properties.get(("cover", label)) if usable else None
        status = prop["status"] if prop else None
        record: dict[str, Any] = {"depth": plan.depth, "status": status, "search": search.evidence}
        if run.native_budget and prop:
            record.update(reason=prop["reason"], checked_samples=prop["checked_samples"])
        if problem is not None and problem.verdict != "INCONSISTENT":
            search.points[target.id] = _outcome(problem.verdict, problem.reason, problem.exit_code,
                                                problem.message, backend=record)
            continue
        if status == "COVERED":
            assert prop is not None
            record["sample"] = prop["sample"]
            check = f"evidence/{run_keys[target.id]}/{backend.name}/"
            if after_first:
                check += "after-first/"
            record["check"] = check
            if code is not None:
                source = (0, code.line, code.column)
            elif point.bin_row is not None:
                source = point.bin_row.source
            else:
                assert point.directive is not None
                source = point.directive.source
            outcome = _check_witness(ctx, run, prop, label, source, out.path / check, plan, code,
                                     after_first=after_first, bin_goal=(bins, target.id) if bins else None)
            record["witness"] = "REPLAYED" if outcome["verdict"] == "REACHABLE" else outcome["reason"]
            if problem is not None and outcome["exit_code"] in (EXIT_OK, EXIT_UNDECIDED):
                outcome = _outcome(problem.verdict, problem.reason, problem.exit_code, problem.message)
        elif problem is not None:
            outcome = _outcome(problem.verdict, problem.reason, problem.exit_code, problem.message)
        elif status == backend.complete_miss:
            outcome = _outcome(
                "INCONCLUSIVE", "NOT_REACHED_WITHIN_DEPTH", EXIT_UNDECIDED,
                f"{backend.name} は深さ {plan.depth}（サンプル0〜{plan.depth - 1}）のすべてを調べ、"
                "到達例はありませんでした。それより先は調べていないので、到達不能の根拠にはなりません")
        elif run.native_budget and prop:
            outcome = _outcome(
                "INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET", EXIT_UNDECIDED,
                f"native は深さ {plan.depth} のうち先頭 {prop['checked_samples']} サンプルを調べ、"
                f"{prop['reason']} で打ち切りました。到達不能の根拠にはなりません")
        else:
            outcome = _outcome(
                "INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET", EXIT_UNDECIDED,
                f"{backend.name} は深さ {plan.depth}（サンプル0〜{plan.depth - 1}）までに到達例を見つけられませんでした。"
                + ("フォークは探索を終えた未達と内部予算の打ち切りを区別しません。" if backend.complete_miss is None
                   else "未決着です。") + "到達不能の根拠にはなりません")
        search.points[target.id] = dict(outcome, backend=record)
    if generated is not None and generated.path is not None and usable:
        # A reached structure monitor shows arms that miss executions of their statement or overlap,
        # or a statement that leaves its parent arm. (The toggle monitors are not in the searched copy.)
        for label in generated.table.monitor_labels(toggles=False):
            prop = run.properties.get(("cover", label))
            if prop is None or prop["status"] != "COVERED":
                continue
            entry: dict[str, Any] = {"backend": backend.name, "label": label, "sample": prop["sample"]}
            if backend.witness == "vcd":
                entry["vcd"] = f"{search.evidence}{backend.name}/{prop['vcd']}"
            else:
                entry["trace"] = prop["trace"]
            generated.decisions.setdefault(label[len(tables.DECISION_PREFIX):], []).append(entry)


def _check_witness(ctx: ReplayContext, run: BackendRun, prop: dict[str, Any], label: str,
                   source: tuple[int, int, int], point_dir: Path, plan: Any,
                   code: CodeGoal | None = None, *, after_first: bool = False,
                   bin_goal: tuple[binsearch.Model, str] | None = None) -> dict[str, Any]:
    backend = run.backend
    point_dir.mkdir(parents=True)
    record: dict[str, Any] = {"backend": backend.name, "label": label, "sample": prop["sample"]}
    try:
        if backend.witness == "vcd":
            record["vcd"] = prop["vcd"]
            witness = read_witness(run.directory, prop["vcd"], plan.formal_top, label, prop["sample"],
                                   plan.clock, plan.inputs)
        else:
            record["trace"] = "report.json"
            assert run.report is not None
            witness = witness_from_trace(prop["trace"], prop["sample"], plan.inputs, run.report.get("signals"))
        record["witness"] = {"signals": [{"name": n, "width": w} for n, w in witness.signals],
                             "samples": witness.rows}
        if after_first:
            witness = replay.without_marker(witness, tables.AFTER_FIRST)
            record["checked_marker"] = tables.AFTER_FIRST
        if "unknown_reads" in prop:
            record["unknown_reads"] = prop["unknown_reads"]
            raise Finding("UNSUPPORTED", "FOUR_STATE_DIFFERENCE", EXIT_UNDECIDED,
                          "独自版の到達例が不定な値や実行順序に依存しています（unknown_reads）。"
                          "入力だけで再現できる到達例としては使いません")
        if bin_goal:
            model, key = bin_goal
            record.update(binsearch.check(model, key, ctx.simulator, witness, point_dir / "replay"))
            message = (f"{backend.name} の到達例を元のテストベンチで再生し、サンプル {witness.sample} で "
                       f"{key} が初めて {model.goals[key].threshold} 回に達しました")
            outcome = _outcome("REACHABLE", "WITNESS_REPLAYED", EXIT_OK, message,
                               bin_replay={"backend": backend.name, "stimulus": record["stimulus"],
                                           "edges": witness.sample + 1, **record["reach_time"]})
        else:
            record.update(replay_witness(ctx, witness, label, source[1], source[2], point_dir / "replay", code))
            what = "初めて成り立つ" if code is None else f"{code.kind} の点の count が初めて増える"
            outcome = _outcome("REACHABLE", "WITNESS_REPLAYED", EXIT_OK,
                               f"{backend.name} の到達例を元の DUT で再生し、サンプル {prop['sample']} で"
                               f"{what}ことを確かめました")
    except Finding as finding:
        outcome = _outcome(finding.verdict, finding.reason, finding.exit_code, finding.message)
    record["verdict"] = {k: outcome[k] for k in ("verdict", "reason", "exit_code")}
    record["message"] = outcome.get("message", "")
    _write_json(point_dir / "check.json", record)
    return outcome


def _generated(prep: Prepared, dut_text: str, points: list[PointResult],
               outcomes: dict[str, dict[str, Any]]) -> Generated:
    """Read the plan's target table and find the target of each missed code point (U3b)."""
    plan = prep.plan
    assert plan.code_targets is not None
    table = prep.multi_table or tables.load(plan.code_targets.path, plan.code_targets.text)
    tables.check_table(table, plan.formal_top, plan.clock, prep.dut.sha256, dut_text)

    def check_kinds(kinds: tuple[str, ...]) -> None:
        if plan.code_target_kind:
            selected = plan.code_target_kind
            if selected not in kinds:
                raise InputError(table.display, "definitions", f"{selected} の対応表には {selected} の測定が必要です")
            tables.check_definitions(table, "code-3" if selected == "expression" else "code-4")
        else:
            tables.check_definitions(table, "code-2" if "toggle" in kinds else "code-1")

    check_kinds(prep.coverage.code_kinds)
    more = []
    for result_file, coverage_file in plan.code_target_runs:
        # Another run of the same design for the table's counts (spec section 7, U3a: several runs).
        result_input = read_input("code-target-result", "結果ファイル", result_file)
        coverage_input = read_input("code-target-coverage", "カバレッジ", coverage_file)
        run = check_result(replace(plan, result=result_file, coverage=coverage_file), result_input, coverage_input)
        measured = check_coverage(coverage_input)
        display = f"カバレッジ {coverage_file.text}"
        check_code_selection(run, measured, display)
        if measured.design != prep.coverage.design:
            raise InputError(display, "design", "計画のシミュレーションと違う設計の実行です"
                                                "（code_target_runs には同じ設計の別の実行を書きます）")
        if measured.code is None:
            raise InputError(display, "code", "--code-coverage を付けていない実行です")
        if plan.formal_sources and (not measured.sources or measured.sources.count(run.dut_name) != 1
                                    or any(p.instance == plan.instance and p.source_name != run.dut_name
                                           for p in measured.code)):
            raise InputError(display, "sources", "追加測定で親のファイル名を一意に照合できません")
        check_kinds(measured.code_kinds)
        more.append((result_file.text, run, measured, result_input, coverage_input))
    by_key = {t.key: t for t in table.targets}
    hit = set()
    # A target whose point any of the runs hit (the plan's and code_target_runs): it must stay reachable.
    for measured in [*(prep.coverage.code or ()), *(m for _, _, c, _, _ in more for m in c.code or ())]:
        relative = tables.relative(measured.instance, plan.instance)
        target = by_key.get((measured.kind, relative, measured.source[1], measured.source[2], measured.ordinal))
        if target is not None and target.searchable and not target.starts_here and measured.count:
            hit.add(target.id)
    goals: dict[str, tables.Target] = {}
    for point in points:
        measured = point.code
        assert measured is not None
        relative = tables.relative(measured.instance, plan.instance)
        goal = by_key.get((measured.kind, relative, measured.source[1], measured.source[2], measured.ordinal)) \
            if relative is not None else None
        if goal is None:
            if ((relative == "" or (relative is not None and table.with_children))
                    and measured.kind == "branch" and measured.arm in ("true", "false")
                    and tables.conditional_at(dut_text, *measured.source[1:])):
                outcomes[point.target.id] = _outcome(
                    "UNSUPPORTED", "CONDITIONAL_NOT_SUPPORTED", EXIT_UNDECIDED,
                    f"DUT の {measured.source[1]} 行 {measured.source[2]} 列の ?: は条件が X・Z のとき"
                    "両方の向きを数えうるので、分岐先の網羅と排他の検査から外します")
                continue
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "NO_FORMAL_TARGET", EXIT_UNDECIDED,
                f"対応表 {plan.code_targets.text} にこの点の目標がありません。未達のまま残します")
            continue
        if goal.event and not goal.searchable:
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "FSM_UNCLASSIFIED", EXIT_UNDECIDED,
                f"{goal.arm} は具体的な状態・遷移を特定できないため、2値の目標を作りません")
            continue
        if not goal.searchable:
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "FOUR_STATE_ONLY", EXIT_UNDECIDED,
                f"{goal.arm} は X・Z があるときだけ生じるため、2値の検証器では判定できません")
            continue
        problem = tables.register_problem(goal, dut_text, plan.formal_top, plan.clock) \
            if goal.shadowed else None
        if problem is not None:
            if goal.event:
                outcomes[point.target.id] = _outcome(
                    "UNSUPPORTED", "FSM_NOT_EDGE_SAMPLED", EXIT_UNDECIDED,
                    f"目標 {goal.id}: {problem}。立ち上がりの間の状態変化を再現できません")
                continue
            # Only a register of the clock changes at the edges alone (spec section 7: toggles, U4a).
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "TOGGLE_NOT_EDGE_SAMPLED", EXIT_UNDECIDED,
                f"目標 {goal.id}: {problem}。クロックの立ち上がりの観測で、本体が時刻スロットの終わりごとに数える"
                "トグルを再現できないので、未達のまま残します")
            continue
        problem = tables.branch_problem(goal, dut_text) if goal.kind == "branch" else None
        if problem is not None:
            outcomes[point.target.id] = _outcome(
                "UNSUPPORTED", "CONDITIONAL_NOT_SUPPORTED", EXIT_UNDECIDED,
                f"目標 {goal.id}: {problem}。未達のまま残します")
            continue
        if not goal.shadowed and not goal.instance:
            # Child scopes are checked against the inspected module definitions in tables.check.
            # The monitors read the module's names: every statement of the chain must see the same ones.
            statements = [goal, *table.chain(goal)]
            problem = next((f"目標 {s.id}: {found}" for s in statements
                            if (found := tables.scope_problem(s, dut_text, plan.formal_top, plan.clock)) is not None), None)
            if problem is not None:
                outcomes[point.target.id] = _outcome("UNSUPPORTED", "SCOPE_NOT_SUPPORTED", EXIT_UNDECIDED,
                                                     f"{problem}。未達のまま残します")
                continue
        goals[point.target.id] = goal
    plan_hits = {}
    for point in prep.points:
        measured = point.code
        if measured is None or point.scan != HIT:
            continue
        relative = tables.relative(measured.instance, plan.instance)
        target = by_key.get((measured.kind, relative, measured.source[1], measured.source[2], measured.ordinal))
        if target is not None and target.searchable and not target.starts_here:
            plan_hits[target.label] = point
    return Generated(table, goals, hit=hit, plan_hits=plan_hits, more=more)


def _apply_table_check(generated: Generated, points: list[PointResult],
                       outcomes: dict[str, dict[str, Any]]) -> list[PointResult]:
    """The points whose target failed the table checks are MAPPING_ERROR; the rest are searched."""
    assert generated.check is not None
    remaining = []
    for point in points:
        goal = generated.goals.get(point.target.id)
        if goal is not None and goal.id in generated.check.problems:
            reason, message = generated.check.problems[goal.id]
            outcomes[point.target.id] = _outcome("MAPPING_ERROR", reason, EXIT_INPUT,
                                                 f"目標 {goal.id}: {message}", evidence=[TARGETS_EVIDENCE])
        else:
            remaining.append(point)
    return remaining


def _place_generated(generated: Generated, prep: Prepared, out: OutputDirectory, points: list[PointResult],
                     analysis: dict[str, Any]) -> None:
    """Move the table checks into the evidence and keep the monitored DUT for the searches."""
    assert generated.work is not None and generated.check is not None
    directory = out.path / TARGETS_EVIDENCE
    directory.mkdir(parents=True)
    for monitors in sorted(generated.work.iterdir()):
        shutil.move(str(monitors), str(directory / monitors.name))
    tables.remove(generated.work)
    generated.work = None
    plan = prep.plan
    assert plan.code_targets is not None
    write_file(directory / "table.json", generated.table.data)  # The bytes that were checked.
    record: dict[str, Any] = {"table": plan.code_targets.text, **generated.table.record(),
                              "check": generated.check.record, "evidence": TARGETS_EVIDENCE,
                              "model": None, "decisions": generated.decisions,
                              "runs": [{"result": r.text, "result_sha256": r.sha256, "coverage": c.text,
                                        "coverage_sha256": c.sha256} for _, _, _, r, c in generated.more]}
    if any(p.target.id in generated.goals for p in points):
        # The searched copy has the targets and the statement monitors; the test ran with every monitor.
        generated.structure_source = (directory / "monitors" / "dut.sv").read_bytes()
        generated.source = tables.monitor_source(prep.dut.data.decode("utf-8"), generated.table, plan.clock,
                                                 simulation=False)[0].encode("utf-8")
        generated.path = directory / "dut.sv"
        write_file(generated.path, generated.source)
        record["model"] = {"dut": f"{TARGETS_EVIDENCE}dut.sv", "sha256": sha256_hex(generated.source)}
        if generated.table.toggles() or plan.code_target_kind:
            record["model"]["structure"] = {"dut": f"{TARGETS_EVIDENCE}monitors/dut.sv",
                                            "sha256": sha256_hex(generated.structure_source)}
    analysis["targets"] = record


def _decision_violations(generated: Generated, points: list[PointResult],
                         outcomes: dict[str, dict[str, Any]]) -> None:
    """Every target a reached structure monitor makes unusable is MAPPING_ERROR (spec section 7, C06)."""
    for label in generated.table.monitor_labels():
        found = generated.decisions.get(label[len(tables.DECISION_PREFIX):])
        if found:
            where = "、".join(f"{f['backend']} のサンプル {f['sample']}" for f in found)
            _structure_violated(generated, label, points, outcomes, f"検証器（{where}）", found)


def _structure_violated(generated: Generated, label: str, points: list[PointResult],
                        outcomes: dict[str, dict[str, Any]], who: str, found: list[dict[str, Any]]) -> None:
    affected = generated.table.monitor_labels()[label]
    target_id = label[len(tables.DECISION_PREFIX):]
    for point in points:
        goal = generated.goals.get(point.target.id)
        if goal is None or goal.id not in affected:
            continue
        old = outcomes[point.target.id]
        outcomes[point.target.id] = _outcome(
            "MAPPING_ERROR", tables.DECISION_VIOLATED, EXIT_INPUT,
            f"{who}が目標 {target_id} の構造の監視 {label} に到達しました。"
            + ("状態への進入・遷移の目標が実際の状態変化と合いません（仕様 7 節）"
               if generated.table.by_id()[target_id].event else
               "式の目標が項の真理値表と合いません（仕様 7 節）" if generated.table.by_id()[target_id].expression else
               "トグルの目標の条件が、そのビットの実際の変化と合いません。この目標を使いません（仕様 7 節）"
               if generated.table.by_id()[target_id].kind == "toggle" else
               "分岐文の向きの条件が文を実行する条件を網羅・排他していないか、文の条件が親の向きの条件と違います。"
               "その文（親の向きがあれば親の文）の下の目標をすべて使いません（仕様 7 節）"),
            **{k: v for k, v in old.items() if k in ("backends", "evidence", "proof", "search")},
            decision=list(old.get("decision", [])) + found)


def _monitor_state(run: proof.ProofRun, label: str) -> str:
    """PROVEN (a checked certificate), COVERED (a checked trace), or what else the shell said."""
    if run.problem is not None:
        return "NOT_RUN"
    prop = run.properties.get(label)
    if prop is None:
        return "MISSING"
    if prop.status == "unreachable" and prop.check == certificates.VALID:
        return "PROVEN"
    if prop.status == "covered" and prop.check == certificates.VALID:
        return "COVERED"
    return prop.status.upper() if prop.status != "unreachable" else "NOT_CHECKED"


def _anchor(generated: Generated, run: proof.ProofRun, points: list[PointResult],
            outcomes: dict[str, dict[str, Any]], toggles: proof.ProofRun | None = None) -> dict[str, str]:
    """U3c: a code point is UNREACHABLE only when its target is anchored (spec section 7).

    Anchored: the table's counts were compared on two runs or more (spec
    section 7, U3a), no witness of a line or branch target failed its
    replay on the original DUT (a count against the target: the generator
    fails; line targets are tied to their parent arms, so both kinds go
    together), every line and branch target of the table is accounted for
    (its point counted in a run, a witness of it replayed, or its
    certificate checked: a target that the formal reaches but nothing
    confirms may carry another point's condition), every target of its chain (its statement, that
    statement's arms and parent arm, and so on up to a root statement)
    passed the table checks, every structure monitor on the chain is proven
    unreachable with a checked certificate, and the root's condition is
    1'b1. A toggle target (U4a) has no chain: its own monitor, proven on
    the copy with the shadow registers (``toggles``), ties it to the bit's
    change, and the counts and replays apply as above. A monitor the shell
    reaches with a checked trace makes the targets under it unusable, as a
    checker's witness does. Returns each monitor's state.
    """
    table = generated.table
    assert generated.check is not None
    failed = generated.check.problems
    toggle_labels = set(generated.toggle_labels())

    def run_of(label: str) -> proof.ProofRun | None:
        return toggles if label in toggle_labels else run

    states = {}
    for label in table.monitor_labels():
        source = run_of(label)
        states[label] = _monitor_state(source, label) if source is not None else "NOT_RUN"
        if states[label] == "COVERED":
            assert source is not None
            _structure_violated(generated, label, points, outcomes, "上流シェル",
                                [{"backend": "proof", "label": label, "evidence": source.evidence,
                                  "depth": source.properties[label].depth}])
    if toggles is not None and toggles.problem is not None:
        _toggle_run_failed(generated, toggles, points, outcomes)
    by_id = table.by_id()
    runs = generated.check.record.get("runs", 1)
    # A witness of a target whose replay on the original DUT does not count the point: the target holds
    # where the point does not run. The same generator made the other targets of that kind.
    replays: dict[str, list[str]] = {}
    replayed: set[str] = set()
    for point in points:
        goal = generated.goals.get(point.target.id)
        records = outcomes[point.target.id].get("backends") or {}
        for name, record in records.items():
            if goal is not None and isinstance(record, dict) and record.get("witness") in REPLAY_AGAINST_TARGET:
                replays.setdefault(tables.family(goal.kind), []).append(f"{goal.id}（{name}、{record['witness']}）")
            if goal is not None and isinstance(record, dict) and record.get("witness") == "REPLAYED":
                replayed.add(goal.id)
    # Every line and branch target: counted in a run, replayed, or proven unreachable with a checked
    # certificate. A toggle target needs none of that: its own monitor ties it to its bit (U4a).
    unconfirmed: dict[str, list[str]] = {}
    for target in table.targets:
        if target.kind in ("line", "branch") and target.id not in generated.hit and target.id not in replayed \
                and _monitor_state(run, target.label) != "PROVEN":
            unconfirmed.setdefault(tables.family(target.kind), []).append(
                f"{target.id}（{_monitor_state(run, target.label)}）")
    for point in points:
        goal = generated.goals.get(point.target.id)
        if goal is None:
            continue
        outcome = outcomes[point.target.id]
        # A toggle has no statement: its own monitor ties the target to the bit's change (U4a).
        family = tables.family(goal.kind)
        chain = table.chain(goal) if family == "statement" else []
        watched = [s.id for s in chain] if family == "statement" else [goal.id]
        record: dict[str, Any] = {
            "chain": [s.id for s in chain],
            "monitors": {tables.DECISION_PREFIX + i: states[tables.DECISION_PREFIX + i]
                         for i in watched if tables.DECISION_PREFIX + i in states},
            "root": chain[-1].id if chain else None,
            "root_condition": chain[-1].condition if chain else None,
        }
        used = {t.id for s in chain for t in (s, *table.arms(s))} | {s.parent for s in chain if s.parent} | {goal.id}
        problem = None
        regeneration = generated.check.record.get("regeneration", {})
        if "problem" in regeneration:
            problem = regeneration["problem"]
        elif goal.instance:
            problem = "子インスタンスの行・分岐は到達例の再生までが対象です。除外候補には使いません"
        elif runs < 2:
            problem = ("対応表の回数を1つの実行でしか確かめていません。仕様 7 節の U3a は、向きごとの実行回数が"
                       "異なる複数の実行で比べます（計画の code_target_runs）")
        elif family in replays:
            problem = (f"目標 {', '.join(replays[family])} の到達例を元の DUT で再生すると、"
                       "点の回数が目標と合いませんでした。この生成器は不合格です")
        elif family in unconfirmed:
            problem = (f"目標 {', '.join(unconfirmed[family][:LISTED_TARGETS])}"
                       + (" ほか" if len(unconfirmed[family]) > LISTED_TARGETS else "")
                       + " は、試験の実行でその点に到達せず、到達例の再生もなく、到達不能の証明書もありません。"
                       "別の点の条件を持っていないことを確かめられません（その点を計画に入れて到達例を再生させるか、"
                       "到達する試験を code_target_runs に加えてください）")
        elif generated.check.record["distinct_counts"].get(family, 0) < 2:
            problem = ("対応表のこの種類の目標が全実行で同じ回数です。刺激を変え、少なくとも1点の回数が"
                       "異なる実行を code_target_runs に加えてください")
        elif not chain and family == "statement":
            problem = f"目標 {goal.id} の文の line の目標がありません"
        elif sorted(used & set(failed)):
            problem = f"{', '.join(sorted(used & set(failed)))} が対応表の検査を通っていません"
        elif any(state != "PROVEN" for state in record["monitors"].values()):
            open_ = [f"{label}（{state}）" for label, state in record["monitors"].items() if state != "PROVEN"]
            problem = f"構造の監視 {', '.join(open_)} を、検査した証明書で到達不能と確かめられていません"
        elif chain and chain[-1].condition.strip() != "1'b1":
            problem = (f"根の文 {chain[-1].id} の条件が 1'b1 ではありません（クロックの立ち上がりごとに"
                       "実行する文だけを根にできます）")
        record["anchored"] = problem is None
        if problem is not None:
            record["problem"] = problem
        if isinstance(outcome.get("proof"), dict):
            outcome["proof"]["structure"] = record
        if outcome["verdict"] == "UNREACHABLE" and problem is not None:
            outcome.update(verdict="INCONCLUSIVE", reason="MAPPING_NOT_PROVEN", exit_code=EXIT_UNDECIDED,
                           message=f"目標 {goal.id}（{by_id[goal.id].label}）の到達不能の証明書は確かめましたが、"
                                   f"目標と元の測定点の対応を確かめられません: {problem}。証明は採用しません（仕様 7 節の U3c）")
    return states


LISTED_TARGETS = 5


def _toggle_run_failed(generated: Generated, toggles: proof.ProofRun, points: list[PointResult],
                       outcomes: dict[str, dict[str, Any]]) -> None:
    """A failed proof of the toggle monitors: like a failed proof run, for the toggle points (U4a).

    A replayed point keeps REACHABLE with a notice; another point takes the
    run's problem when it is worse than its own answer.
    """
    problem = toggles.problem
    assert problem is not None
    for point in points:
        goal = generated.goals.get(point.target.id)
        if goal is None or not goal.shadowed:
            continue
        old = outcomes[point.target.id]
        if old["verdict"] == "REACHABLE":
            if problem.exit_code in (EXIT_FAILURE, EXIT_INPUT):
                old["notices"] = list(old.get("notices", [])) + [
                    {"backend": "proof-fsm" if goal.event else "proof-toggles", "verdict": problem.verdict, "reason": problem.reason}]
                old["exit_code"] = unreachable.worst_exit([old["exit_code"], problem.exit_code])
        elif unreachable.worse(problem.exit_code, old["exit_code"]):
            outcomes[point.target.id] = _outcome(
                problem.verdict, problem.reason, problem.exit_code,
                f"{'状態遷移' if goal.event else 'トグル'}の構造の監視の証明（{toggles.evidence}）で: {problem.message}",
                **{k: v for k, v in old.items() if k in ("backends", "evidence", "proof", "search")})


# Replays of a target's witness that count the original point against the target (U3b step 5).
REPLAY_AGAINST_TARGET = frozenset({"REACH_TIME_MISMATCH", "REPLAY_POINT_NOT_FOUND", "REPLAY_POINT_AMBIGUOUS",
                                   "REPLAY_ARM_MISMATCH"})


def _code_candidates(generated: Generated, run: proof.ProofRun, outcomes: dict[str, dict[str, Any]],
                     result_text: str) -> dict[str, dict[str, Any]]:
    """What a code point's candidate adds: the target, the table, the anchoring and their evidence."""
    found = {}
    for point_id, goal in generated.goals.items():
        outcome = outcomes[point_id]
        if outcome["verdict"] != "UNREACHABLE":
            continue
        structure = (outcome.get("proof") or {}).get("structure") or {}
        paths = [f"{TARGETS_EVIDENCE}table.json", f"{TARGETS_EVIDENCE}dut.sv"]
        if goal.kind in ("toggle", "expression", "fsm"):
            paths.append(f"{TARGETS_EVIDENCE}monitors/dut.sv")
        if goal.expression or goal.event or generated.table.with_children:
            paths.append(f"{TARGETS_EVIDENCE}regenerated/table.json")
        for label in structure.get("monitors", {}):
            source = generated.toggle_run if goal.shadowed else run
            paths += unreachable.evidence_paths(unreachable.proof_record(source, label))
        found[point_id] = {
            "fields": {
                "target": {"id": goal.id, "label": goal.label, "condition": goal.condition, "parent": goal.parent,
                           "instance": goal.instance, "line": goal.line, "column": goal.column,
                           "ordinal": goal.ordinal, "arm": goal.arm},
                "table": {"path": f"{TARGETS_EVIDENCE}table.json", "sha256": generated.table.sha256,
                          "generator": dict(generated.table.generator),
                          "definitions": generated.table.definitions,
                          # The runs whose counts the table matched (U3a), the plan's own first.
                          "count_runs": [result_text, *(name for name, _, _, _, _ in generated.more)]},
                "structure": structure,
                "checked_scope": unreachable.CHECKED_SCOPE + (unreachable.EXPRESSION_SCOPE if goal.expression else
                                                               unreachable.FSM_SCOPE if goal.event else
                                                               unreachable.TOGGLE_SCOPE if goal.kind == "toggle"
                                                               else unreachable.CODE_SCOPE),
            },
            "paths": paths,
        }
    return found


def _decide(point: PointResult, searches: list[Search], depth: int) -> dict[str, Any]:
    """Combine the checkers' answers for one point (spec BMC-02, the paragraphs after the table).

    Contradicting assumptions come first; another checker's failure stays a
    notice and raises the exit code (OUT-02). A replayed witness decides the
    point; a complete bounded miss of the other checker at the same depth
    contradicts it (DISAGREEMENT), a timeout or an unfinished search does
    not, but the other checker's failures still raise the exit code.
    Without a witness the worst problem decides, by the exit code priority.
    """
    answers = {s.backend.name: s.points[point.target.id] for s in searches}
    records = {name: answer["backend"] for name, answer in answers.items()}
    evidence = sorted({path for r in records.values() for attempt in (r, r.get("first_attempt"), r.get("after_first"))
                       if attempt for path in (attempt["search"], attempt.get("check")) if path})
    extra = {"backends": records, "evidence": evidence}

    def chosen(answer: dict[str, Any], **more: Any) -> dict[str, Any]:
        result = {k: v for k, v in answer.items() if k != "backend"}
        result.update(extra, **more)
        return result

    by_verdict: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, answer in answers.items():
        by_verdict.setdefault(answer["verdict"], []).append((name, answer))
    if "INCONSISTENT" in by_verdict:
        result = chosen(by_verdict["INCONSISTENT"][0][1])
        failures = [{"backend": n, "verdict": a["verdict"], "reason": a["reason"]}
                    for n, a in answers.items() if a["exit_code"] == EXIT_FAILURE]
        if failures:
            result.update(notices=failures, exit_code=EXIT_FAILURE)
        return result
    if "REACHABLE" in by_verdict:
        name, answer = by_verdict["REACHABLE"][0]
        sample = records[name]["sample"]
        misses = [n for n, a in answers.items()
                  if (a["reason"] == "NOT_REACHED_WITHIN_DEPTH" and sample < depth)
                  or (a["reason"] == "NO_WITNESS_WITHIN_BUDGET" and sample < records[n].get("checked_samples", 0))]
        if misses:
            return _outcome(
                "DISAGREEMENT", "WITNESS_AGAINST_BOUNDED_MISS", EXIT_FAILURE,
                f"{name} の到達例はサンプル {sample} で再生できましたが、{', '.join(misses)} はその時点までを"
                "調べて到達しないと報告しました。どちらかの検証器のモデルが違います。証拠を残して調べてください",
                **extra)
        notices = [{"backend": n, "verdict": a["verdict"], "reason": a["reason"]}
                   for n, a in answers.items()
                   if a["verdict"] not in ("REACHABLE", "INCONCLUSIVE") or a["reason"] == "TIMEOUT"]
        result = chosen(answer)
        if notices:
            result["notices"] = notices
            result["exit_code"] = combine([EXIT_OK] + [answers[n["backend"]]["exit_code"] for n in notices])
        return result
    for code in EXIT_PRIORITY:
        worst = [a for a in answers.values() if a["exit_code"] == code]
        if not worst:
            continue
        if code == EXIT_UNDECIDED:
            for verdict in ("UNSUPPORTED", "INCONCLUSIVE"):
                found = [a for a in worst if a["verdict"] == verdict]
                if found:
                    return chosen(_preferred(found))
        return chosen(worst[0])
    raise AssertionError("no answer")


def _preferred(answers: list[dict[str, Any]]) -> dict[str, Any]:
    """Among undecided answers, the one that says the most: a complete bounded miss first."""
    order = ("NOT_REACHED_WITHIN_DEPTH", "WITNESS_NEEDS_INITIAL_STATE", "FOUR_STATE_DIFFERENCE",
             "BACKEND_REJECTED_INPUT", "NO_WITNESS_WITHIN_BUDGET", "TIMEOUT")
    return min(answers, key=lambda a: order.index(a["reason"]) if a["reason"] in order else len(order))


def summary_lines(report: dict[str, Any]) -> list[str]:
    counts = "、".join(f"{name} {n}" for name, n in report["verdict_counts"].items() if n)
    lines = [f"  対象 {report['selected']} 点: {counts}"]
    for row in report["results"]:
        if row["verdict"] == "UNREACHABLE":
            state = ("レビュー候補" if row.get("candidate") else
                     "候補にしない: " + "、".join(w["code"] for w in row.get("withheld", [])))
            lines.append(f"  {row['id']}: UNREACHABLE（{row['reason']}）{state}")
        elif row["verdict"] == "REACHABLE" and "bin_replay" in row:
            hit = row["bin_replay"]
            lines.append(f"  {row['id']}: REACHABLE（{hit['before']} → {hit['through']} 回）"
                         f" +stim={hit['stimulus']} +edges={hit['edges']}")
        elif row["verdict"] not in ("NOT_RUN", "REACHABLE") or row["reason"] == "NO_ATTEMPT":
            detail = f": {row['message']}" if row.get("message") else ""
            lines.append(f"  {row['id']}: {row['verdict']}（{row['reason']}）{detail}")
        for notice in row.get("notices", []):
            lines.append(f"  {row['id']}: {notice['backend']} は {notice['verdict']}（{notice['reason']}）")
    for finding in report.get("analysis", {}).get("findings", []):
        if finding.get("kind") == "required":
            lines.append(f"  所見: 必須の動作 {finding['id']} は {finding['status']}。{finding['message']}")
            continue
        if finding.get("kind") == "disagreement":
            lines.append(f"  所見: {finding['id']} は DISAGREEMENT（{finding['reason']}）。{finding['message']}")
            continue
        where = finding.get("vcd", "report.json の trace")
        lines.append(f"  所見: {finding['backend']} の assert {finding['id']} がサンプル "
                     f"{finding['sample']} で破れます（{where}）")
    return lines
