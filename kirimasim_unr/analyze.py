"""The analyze command (U1a): search the missed covers with the fork and replay the witnesses.

The input stage is scan's. Then, for every MISS point whose cover U1 can
handle, the kirimasim-formal fork searches the DUT once up to the plan's
depth, UNR checks the report against the plan and the simulation, and every
witness of a selected cover is checked and replayed on the unchanged DUT
with kirimasim (spec BMC-01, BMC-02). Nothing is proven unreachable here.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__, baseline, informal, screen
from .coverage import HIT, MAPPING_ERROR, MISS, NO_ATTEMPT, UNSUPPORTED, PointResult
from .errors import (
    EXIT_FAILURE,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_UNDECIDED,
    InputError,
    NotImplementedCommand,
)
from .jsonutil import dump_document, load_json, sha256_hex
from .keys import search_key
from .replay import Finding, ReplayContext, read_witness, replay_witness
from .report import OutputDirectory, build_documents, publish, write_file
from .scan import Prepared, manifest_base, point_rows, prepare, simulation_record

COMMAND = "analyze"
# OUT-02: when several problems remain, 3 wins over 2, 2 over 4, and 4 over 0.
EXIT_PRIORITY = (EXIT_FAILURE, EXIT_INPUT, EXIT_UNDECIDED, EXIT_OK)


@dataclass(frozen=True)
class Executables:
    """Paths given on the command line, or None to use the environment variable."""

    informal: str | None = None
    kirimasim: str | None = None
    rerun_baseline: bool = False


@dataclass(frozen=True)
class AnalyzeOutcome:
    exit_code: int
    out: str
    report: dict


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


def _covers_in_instance(prep: Prepared) -> set[str]:
    """Labels of every cover directly in the DUT instance, selected or not."""
    prefix = prep.plan.instance + "."
    labels = set()
    for d in prep.coverage.directives:
        if d.name.startswith(prefix) and "." not in d.name[len(prefix):]:
            labels.add(d.name[len(prefix):])
    return labels


def _write_json(path: Path, document: Any) -> None:
    write_file(path, dump_document(document))


def run_analyze(plan_text: str, out_text: str, argv: list[str], executables: Executables) -> AnalyzeOutcome:
    out = OutputDirectory(out_text)
    out.check_absent()  # Stop before reading anything (CLI-01).
    prep = prepare(plan_text)
    plan = prep.plan

    outcomes: dict[str, dict[str, Any]] = {}
    try:
        dut_text = prep.dut.data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError(f"DUT ソース {prep.dut.text}", None, "UTF-8 として読めません") from None
    search: list[PointResult] = []
    clocks = screen.check_clocks(dut_text, plan.clock)
    for point in prep.points:
        if point.scan != MISS:
            outcomes[point.target.id] = _scan_outcome(point)
            continue
        target = point.target
        assert point.directive is not None
        if clocks:
            outcomes[target.id] = _outcome("UNSUPPORTED", "CLOCK_NOT_SUPPORTED", EXIT_UNDECIDED, clocks)
            continue
        _, line, column = point.directive.source
        check = screen.check_cover(dut_text, line, column, target.label, plan.clock)
        if not check.single_sample:
            outcomes[target.id] = _outcome("UNSUPPORTED", check.reason, EXIT_UNDECIDED, check.message)
            continue
        search.append(point)

    simulator = fork = None
    tools: dict[str, Any] = {"kirimasim-unr": __version__, "simulator": prep.run.tool}
    if search:
        if "native" in plan.backends:
            raise NotImplementedCommand(
                "独自版（native）との接続は U1b で実装します。U1a では formal.backends を "
                '["informal"] にした計画を使ってください')
        fork = _executable(executables.informal, "FORK", "--informal", "kirimasim-formal（フォークの追加 CLI）")
        if not (fork.parent / "informal").is_file():
            raise InputError(f"kirimasim-formal の実行ファイル {fork}", None,
                             "同じディレクトリに informal がありません。フォークの2つのバイナリを同じ場所に置いてください")
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（再生用）")
        tools.update({
            "informal": {"kirimasim-formal": sha256_hex(fork.read_bytes()),
                         "informal": sha256_hex((fork.parent / "informal").read_bytes())},
            "replay_simulator": sha256_hex(simulator.read_bytes()),
        })

    if executables.rerun_baseline and simulator is None:
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（基準再実行用）")
    rerun = None
    if executables.rerun_baseline:
        assert simulator is not None
        original = load_json(prep.coverage_file.data, f"カバレッジ {prep.coverage_file.text}")
        rerun = baseline.rerun(simulator, prep.run.args, prep.run.directory, prep.run.seed, original)

    rows = point_rows(prep, COMMAND, tools)
    run_keys = {row["id"]: row["run_key"] for row in rows}
    try:
        out.create()
    except BaseException:
        if rerun:
            shutil.rmtree(rerun.directory, ignore_errors=True)
        raise
    analysis: dict[str, Any] = {"backends": {}, "findings": []}
    if rerun:
        (out.path / "evidence").mkdir()
        baseline.move_into(rerun, out.path / "evidence" / "baseline")
        analysis["baseline"] = dict(rerun.record, evidence="evidence/baseline/",
                                    message="元の実行を同じ引数と種で再実行し、design とカバレッジが一致しました")
    if search:
        assert fork is not None and simulator is not None
        _search(prep, out, search, dut_text, fork, simulator, tools, run_keys, outcomes, analysis)

    exit_code = combine([o["exit_code"] for o in outcomes.values()])
    documents = build_documents(COMMAND, exit_code, rows, prep.points, prep.unselected,
                                simulation_record(prep), outcomes, {"analysis": analysis})
    conditions = {"executables": {
        "informal": str(fork) if fork else None,
        "kirimasim": str(simulator) if simulator else None,
    }}
    manifest = manifest_base(COMMAND, argv, prep, exit_code, conditions)
    publish(out, documents, manifest)
    return AnalyzeOutcome(exit_code, out_text, documents.report)


def _search(prep: Prepared, out: OutputDirectory, search: list[PointResult], dut_text: str,
            fork: Path, simulator: Path, tools: dict[str, Any], run_keys: dict[str, str | None],
            outcomes: dict[str, dict[str, Any]], analysis: dict[str, Any]) -> None:
    plan = prep.plan
    key = search_key(plan, [prep.dut.sha256], informal.BACKEND, tools["informal"])
    evidence = out.path / "evidence" / key
    evidence.mkdir(parents=True)
    relative = f"evidence/{key}/"
    backend = informal.run(fork, plan.formal_top, plan.depth, plan.formal_source.path, evidence,
                           plan.timeout_s)
    problem = backend.problem
    copied = backend.directory / "design.sv"
    if problem is None and copied.is_file() and sha256_hex(copied.read_bytes()) != prep.dut.sha256:
        problem = informal.Problem("ERROR", "INPUT_CHANGED", EXIT_FAILURE,
                                   "検証器が読んだ DUT が、UNR が読んだ DUT と違います。実行中に書き換えられました")
    if problem is None or problem.verdict == "INCONSISTENT":
        inventory = informal.check_inventory(backend, plan.assumptions, _covers_in_instance(prep),
                                             [p.target.label for p in search])
        problem = inventory or problem
    summary = backend.summary()
    if problem is not None:
        summary["problem"] = {"verdict": problem.verdict, "reason": problem.reason, "message": problem.message}
    summary.update({"evidence": relative, "depth": plan.depth, "timeout_s": plan.timeout_s})
    analysis["backends"][informal.BACKEND] = summary
    _write_json(evidence / "invocation.json", {
        "backend": informal.BACKEND,
        "execution": backend.execution.record() if backend.execution else None,
        "executables": tools["informal"],
        "timeout_s": plan.timeout_s,
        "internal_budget": dict(informal.INTERNAL_BUDGET),
        "note": "timeout_s は外側からの打ち切りだけに使います。検証器の内部予算は延びません",
    })
    if backend.report is not None and (problem is None or problem.verdict == "INCONSISTENT"):
        for (kind, pid), prop in sorted(backend.properties.items()):
            if kind == "assert" and prop["status"] == "FAILED":
                analysis["findings"].append({
                    "backend": informal.BACKEND, "kind": "assert", "id": pid, "status": "FAILED",
                    "sample": prop["sample"], "vcd": relative + informal.BACKEND + "/" + prop["vcd"],
                    "message": "設計上の所見です。到達例の判定や到達不能の根拠には使いません",
                })

    ctx = ReplayContext(
        simulator=simulator,
        dut_bytes=prep.dut.data,
        dut_text=dut_text,
        formal_top=plan.formal_top,
        clock=plan.clock,
        asserts=frozenset(pid for kind, pid in backend.properties if kind == "assert"),
        assumptions=frozenset(plan.assumptions),
        version=__version__,
    )
    for point in search:
        target = point.target
        prop = backend.properties.get(("cover", target.label))
        status = prop["status"] if prop else None
        backends: dict[str, Any] = {informal.BACKEND: {"depth": plan.depth, "status": status}}
        evidence_paths = [relative]
        if problem is not None and problem.verdict != "INCONSISTENT":
            outcomes[target.id] = _outcome(problem.verdict, problem.reason, problem.exit_code,
                                           problem.message, backends=backends, evidence=evidence_paths)
            continue
        if status == "COVERED":
            assert prop is not None and point.directive is not None
            backends[informal.BACKEND]["sample"] = prop["sample"]
            r_key = run_keys[target.id]
            point_dir = out.path / "evidence" / str(r_key)
            evidence_paths.append(f"evidence/{r_key}/")
            outcome = _check_witness(ctx, backend.directory, prop, target.label, point.directive.source,
                                     point_dir, plan)
            backends[informal.BACKEND]["witness"] = outcome["reason"] if outcome["verdict"] != "REACHABLE" else "REPLAYED"
            if problem is not None and outcome["exit_code"] in (EXIT_OK, EXIT_UNDECIDED):
                outcome = _outcome(problem.verdict, problem.reason, problem.exit_code, problem.message)
            outcomes[target.id] = dict(outcome, backends=backends, evidence=evidence_paths)
        elif problem is not None:
            outcomes[target.id] = _outcome(problem.verdict, problem.reason, problem.exit_code,
                                           problem.message, backends=backends, evidence=evidence_paths)
        else:
            outcomes[target.id] = _outcome(
                "INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET", EXIT_UNDECIDED,
                f"深さ {plan.depth}（サンプル0〜{plan.depth - 1}）までに到達例が見つかりませんでした。"
                "フォークは探索を終えた未達と内部予算の打ち切りを区別しません。到達不能の根拠にはなりません",
                backends=backends, evidence=evidence_paths)


def _check_witness(ctx: ReplayContext, run_dir: Path, prop: dict[str, Any], label: str,
                   source: tuple[int, int, int], point_dir: Path, plan: Any) -> dict[str, Any]:
    point_dir.mkdir(parents=True)
    record: dict[str, Any] = {"backend": informal.BACKEND, "label": label, "sample": prop["sample"],
                              "vcd": prop["vcd"]}
    try:
        witness = read_witness(run_dir, prop["vcd"], plan.formal_top, label, prop["sample"], plan.clock,
                               plan.inputs)
        record["witness"] = {"signals": [{"name": n, "width": w} for n, w in witness.signals],
                             "samples": witness.rows}
        record.update(replay_witness(ctx, witness, label, source[1], source[2], point_dir / "replay"))
        outcome = _outcome("REACHABLE", "WITNESS_REPLAYED", EXIT_OK,
                           f"到達例を元の DUT で再生し、サンプル {prop['sample']} で初めて成り立つことを確かめました")
    except Finding as finding:
        outcome = _outcome(finding.verdict, finding.reason, finding.exit_code, finding.message)
    record["verdict"] = {k: outcome[k] for k in ("verdict", "reason", "exit_code")}
    record["message"] = outcome.get("message", "")
    _write_json(point_dir / "check.json", record)
    return outcome


def summary_lines(report: dict[str, Any]) -> list[str]:
    counts = "、".join(f"{name} {n}" for name, n in report["verdict_counts"].items() if n)
    lines = [f"  対象 {report['selected']} 点: {counts}"]
    for row in report["results"]:
        if row["verdict"] not in ("NOT_RUN", "REACHABLE") or row["reason"] == "NO_ATTEMPT":
            detail = f": {row['message']}" if row.get("message") else ""
            lines.append(f"  {row['id']}: {row['verdict']}（{row['reason']}）{detail}")
    for finding in report.get("analysis", {}).get("findings", []):
        lines.append(f"  所見: assert {finding['id']} がサンプル {finding['sample']} で破れます（{finding['vcd']}）")
    return lines

