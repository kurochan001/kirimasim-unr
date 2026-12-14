"""The analyze command (U1): search the missed covers with the checkers and replay the witnesses.

The input stage is scan's. Then, for every MISS point whose cover U1 can
handle, each checker of ``formal.backends`` searches the DUT once up to the
plan's depth. UNR checks every report against the plan and the simulation,
checks and replays every witness of a selected cover on the unchanged DUT
with kirimasim (spec BMC-01, BMC-02), and combines the checkers' answers per
point. Nothing is proven unreachable by the searches.

With a ``proof`` section in the plan (U2b), the upstream shell then proves
every cover of the DUT once, writing certificates that independent tools
check (spec PR-01, route A); ``unreachable`` combines that with the
searches and builds the review candidates.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import __version__, backends, baseline, certificates, design, proof, regress, replay, screen, simcheck, unreachable
from .backends import Backend, BackendRun, Problem
from .coverage import HIT, MAPPING_ERROR, MISS, NO_ATTEMPT, UNSUPPORTED, PointResult
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED, InputError
from .jsonutil import dump_document, load_json, sha256_hex
from .keys import proof_key, search_key
from .replay import Finding, ReplayContext, read_witness, replay_witness, witness_from_trace
from .report import OutputDirectory, build_documents, publish, write_file
from .scan import Prepared, manifest_base, point_rows, prepare, simulation_record

COMMAND = "analyze"
# OUT-02: when several problems remain, 3 wins over 2, 2 over 4, and 4 over 0.
EXIT_PRIORITY = (EXIT_FAILURE, EXIT_INPUT, EXIT_UNDECIDED, EXIT_OK)
FINDING_NOTE = "設計上の所見です。到達例の判定や到達不能の根拠には使いません"


@dataclass(frozen=True)
class Executables:
    """Paths given on the command line, or None to use the environment variable."""

    informal: str | None = None
    native: str | None = None
    kirimasim: str | None = None
    rerun_baseline: bool = False
    proof_tools: str | None = None
    regress_out: str | None = None  # U1d: the attempt's out/ of kirimasim-regress; write formal.json.

    def given(self, backend: Backend) -> str | None:
        return getattr(self, backend.name)


@dataclass(frozen=True)
class AnalyzeOutcome:
    exit_code: int
    out: str
    report: dict
    candidates: int = 0


@dataclass
class Search:
    """One checker's run and what it says about each searched point."""

    backend: Backend
    executable: Path
    run: BackendRun | None = None
    problem: Problem | None = None
    evidence: str = ""
    points: dict[str, dict[str, Any]] = field(default_factory=dict)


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


def _covers_in_instance(prep: Prepared, hit: bool = False) -> set[str]:
    """Labels of every cover directly in the DUT instance, selected or not; with ``hit`` only those with successes."""
    prefix = prep.plan.instance + "."
    labels = set()
    for d in prep.coverage.directives:
        if d.name.startswith(prefix) and "." not in d.name[len(prefix):]:
            if not hit or d.counts.get("successes", 0) > 0:
                labels.add(d.name[len(prefix):])
    return labels


def _write_json(path: Path, document: Any) -> None:
    write_file(path, dump_document(document))


def run_analyze(plan_text: str, out_text: str, argv: list[str], executables: Executables) -> AnalyzeOutcome:
    out = OutputDirectory(out_text)
    out.check_absent()  # Stop before reading anything (CLI-01).
    regress_root = regress.root(executables.regress_out, out_text) if executables.regress_out is not None else None
    prep = prepare(plan_text)
    plan = prep.plan
    if regress_root is not None:
        regress.check_names([p.target.id for p in prep.points])

    outcomes: dict[str, dict[str, Any]] = {}
    try:
        dut_text = prep.dut.data.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError(f"DUT ソース {prep.dut.text}", None, "UTF-8 として読めません") from None
    targets: list[PointResult] = []
    clocks = screen.check_clocks(dut_text, plan.clock)
    for point in prep.points:
        if point.scan != MISS:
            outcomes[point.target.id] = _scan_outcome(point)
            continue
        target = point.target
        if point.code is not None:
            # U3 classifies lines and branches but has no formal target for them yet: the generator belongs
            # beside the simulator's slang (spec section 7, decision D6), and its checks are not in place.
            outcomes[target.id] = _outcome(
                "UNSUPPORTED", "NO_FORMAL_TARGET", EXIT_UNDECIDED,
                f"{target.kind} の点に対応するフォーマルの目標を作る生成器がまだありません（仕様 7 節、D6）。"
                "未達のまま残します")
            continue
        assert point.directive is not None
        if clocks:
            outcomes[target.id] = _outcome("UNSUPPORTED", "CLOCK_NOT_SUPPORTED", EXIT_UNDECIDED, clocks)
            continue
        _, line, column = point.directive.source
        check = screen.check_cover(dut_text, line, column, target.label, plan.clock)
        if not check.single_sample:
            outcomes[target.id] = _outcome("UNSUPPORTED", check.reason, EXIT_UNDECIDED, check.message)
            continue
        targets.append(point)

    covers = _covers_in_instance(prep)
    if plan.proof is not None:
        unknown = [label for label in plan.required if label not in covers]
        if unknown:
            raise InputError(plan.display, "formal.required",
                             f"{', '.join(unknown)} は DUT のインスタンス直下の cover ではありません")
    simulator = None
    searches: list[Search] = []
    tools: dict[str, Any] = {"kirimasim-unr": __version__, "simulator": prep.run.tool}
    shell = check_tools = None
    if targets:
        for name in plan.backends:
            backend = backends.BACKENDS[name]
            searches.append(Search(backend, _checker(backend, executables)))
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（再生用）")
        for search in searches:
            files = [search.executable] + [search.executable.parent / c for c in search.backend.companions]
            tools[search.backend.name] = {f.name: sha256_hex(f.read_bytes()) for f in files}
        tools["replay_simulator"] = sha256_hex(simulator.read_bytes())
        if plan.proof is not None:
            shell, check_tools = _proof_tools(executables)
            tools["proof"] = {"informal": sha256_hex(shell.read_bytes()), **check_tools.hashes()}

    inspection = None
    if targets:
        # kirimasim inspect (P8 M1): the plan against the simulated instance and the DUT alone.
        assert simulator is not None
        inspection = design.inspect(simulator, plan, prep.run)
        if inspection.unsupported is not None:
            reason, message = inspection.unsupported
            for point in targets:
                outcomes[point.target.id] = _outcome("UNSUPPORTED", reason, EXIT_UNDECIDED, message)
            targets = []

    if executables.rerun_baseline and simulator is None:
        simulator = _executable(executables.kirimasim, "KIRIMASIM", "--kirimasim", "kirimasim（基準再実行用）")
    rerun = None
    if executables.rerun_baseline:
        assert simulator is not None
        original = load_json(prep.coverage_file.data, f"カバレッジ {prep.coverage_file.text}")
        # With a proof, the re-run also writes a waveform of the DUT to check the invariants against.
        rerun = baseline.rerun(simulator, prep.run.args, prep.run.directory, prep.run.seed, original,
                               plan.instance if plan.proof is not None and targets else None)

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
    if inspection is not None:
        directory = out.path / unreachable.INSPECT_EVIDENCE
        directory.mkdir(parents=True)
        for name, data in inspection.files.items():
            write_file(directory / name, data)
        analysis["inspect"] = dict(inspection.record, evidence=unreachable.INSPECT_EVIDENCE)
    if targets:
        assert simulator is not None
        for search in searches:
            _search(prep, out, search, targets, dut_text, simulator, tools, run_keys, analysis)
        for point in targets:
            outcomes[point.target.id] = _decide(point, searches, plan.depth)
    review: list[dict[str, Any]] = []
    if targets and plan.proof is not None:
        assert shell is not None and check_tools is not None
        main = _prove(prep, out, shell, check_tools, tools["proof"], targets, covers, outcomes, analysis)
        required_ids = {p.target.id for p in prep.points if p.target.label in plan.required}
        confirmed = inspection is not None and inspection.parameters_confirmed
        unreachable.withhold(outcomes, rerun is not None, dut_text, plan.parameter_overrides, required_ids, main,
                             {p.target.id: p.target.label for p in prep.points},
                             "reset" in plan.assumption_roles.values(), confirmed)
        review = unreachable.candidates(outcomes, rows, out.path,
                                        unreachable.scope(plan.assumptions, plan.assumption_roles),
                                        plan.parameter_overrides, confirmed)

    exit_code = combine([o["exit_code"] for o in outcomes.values()])
    if regress_root is not None:
        seconds = {s.backend.name: s.run.execution.duration_s
                   for s in searches if s.run is not None and s.run.execution is not None}
        _write_json(out.path / regress.MANIFEST, regress.manifest(
            [p.target.id for p in prep.points], outcomes, out.path, regress_root, plan.depth,
            regress.tool_list(__version__, prep.run.tool, tools), seconds))
    documents = build_documents(COMMAND, exit_code, rows, prep.points, prep.unselected,
                                simulation_record(prep), outcomes, {"analysis": analysis}, review)
    conditions = {"executables": {
        **{s.backend.name: str(s.executable) for s in searches},
        "kirimasim": str(simulator) if simulator else None,
        **({"informal_shell": str(shell), "proof_tools": str(check_tools.directory)} if check_tools else {}),
    }}
    manifest = manifest_base(COMMAND, argv, prep, exit_code, conditions)
    publish(out, documents, manifest)
    return AnalyzeOutcome(exit_code, out_text, documents.report, len(review))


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
           tool_hashes: dict[str, Any], targets: list[PointResult], covers: set[str],
           outcomes: dict[str, dict[str, Any]], analysis: dict[str, Any]) -> proof.ProofRun:
    """Run the proof (and the runs without the environment assumptions) and fold it into ``outcomes``.

    With environment assumptions, one run disables them all (``without_environment``). With two or
    more, one more run per assumption disables only that one (``without_each``), so the review sees
    which assumption a proof leans on (spec PR-01). None of them is checked: reference only.
    """
    plan = prep.plan
    assert plan.proof is not None
    labels = [p.target.label for p in targets]
    ports = (plan.clock, *(i.name for i in plan.inputs))
    hits = _covers_in_instance(prep, hit=True)

    def run(disabled: tuple[str, ...], tools: certificates.CheckTools | None) -> proof.ProofRun:
        key = proof_key(plan, [prep.dut.sha256], tool_hashes, disabled)
        return proof.run(shell, tools, plan.formal_top, plan.clock, ports, prep.dut.data, plan.assumptions,
                         disabled, covers, labels, out.path / "evidence" / key, f"evidence/{key}/",
                         plan.proof.timeout_s)

    main = run((), check_tools)
    environment = plan.environment()
    relaxed = run(environment, None) if environment else None
    each = {label: run((label,), None) for label in environment} if len(environment) > 1 else {}
    if relaxed is not None and not each:
        each = {environment[0]: relaxed}  # One environment assumption: the same run.
    for point in targets:
        outcomes[point.target.id] = unreachable.combine(outcomes[point.target.id], main, relaxed,
                                                        point.target.label, each)
    waves = _waves(prep, out, outcomes)
    simulated = {}
    for point in targets:
        prop = main.properties.get(point.target.label) if main.problem is None else None
        if prop is not None and prop.certificate is not None:
            simulated[point.target.id] = simcheck.check(prop.certificate, waves, plan.clock)
    unreachable.apply_simulation(outcomes, simulated)
    if "reset" in plan.assumption_roles.values():
        # The states the reset must set: X at a clock after the reset, they hold a candidate back (PR-02).
        baseline = next((w for w in waves if w.path == "evidence/baseline/wave.vcd"), None)
        for point in targets:
            prop = main.properties.get(point.target.label) if main.problem is None else None
            outcome = outcomes[point.target.id]
            if prop is not None and prop.uninitialized and isinstance(outcome.get("proof"), dict):
                outcome["proof"]["states_after_reset"] = simcheck.states_after_reset(
                    baseline, plan.clock, prop.uninitialized, prop.widths, plan.formal_top)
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
    analysis["findings"].extend(unreachable.apply_hits(outcomes, prep.points, hits, main))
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


def _search(prep: Prepared, out: OutputDirectory, search: Search, targets: list[PointResult], dut_text: str,
            simulator: Path, tools: dict[str, Any], run_keys: dict[str, str | None],
            analysis: dict[str, Any]) -> None:
    """Run one checker and decide what it says about each target (``search.points``)."""
    plan = prep.plan
    backend = search.backend
    key = search_key(plan, [prep.dut.sha256], backend.name, tools[backend.name])
    evidence = out.path / "evidence" / key
    evidence.mkdir(parents=True)
    search.evidence = f"evidence/{key}/"
    run = backends.run(backend, search.executable, plan.formal_top, plan.depth, plan.formal_source.path,
                       evidence, plan.timeout_s)
    search.run = run
    problem = run.problem
    copied = run.directory / "design.sv"
    if problem is None and copied.is_file() and sha256_hex(copied.read_bytes()) != prep.dut.sha256:
        problem = Problem("ERROR", "INPUT_CHANGED", EXIT_FAILURE,
                          "検証器が読んだ DUT が、UNR が読んだ DUT と違います。実行中に書き換えられました")
    if problem is None or problem.verdict == "INCONSISTENT":
        inventory = backends.check_inventory(run, plan.assumptions, _covers_in_instance(prep),
                                             [p.target.label for p in targets])
        problem = inventory or problem
    search.problem = problem
    summary = run.summary()
    if problem is not None:
        summary["problem"] = {"verdict": problem.verdict, "reason": problem.reason, "message": problem.message}
    summary.update({"evidence": search.evidence, "depth": plan.depth, "timeout_s": plan.timeout_s})
    analysis["backends"][backend.name] = summary
    _write_json(evidence / "invocation.json", {
        "backend": backend.name,
        "execution": run.execution.record() if run.execution else None,
        "executables": tools[backend.name],
        "timeout_s": plan.timeout_s,
        "internal_budget": dict(backend.internal_budget),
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
    )
    for point in targets:
        target = point.target
        prop = run.properties.get(("cover", target.label)) if usable else None
        status = prop["status"] if prop else None
        record: dict[str, Any] = {"depth": plan.depth, "status": status, "search": search.evidence}
        if problem is not None and problem.verdict != "INCONSISTENT":
            search.points[target.id] = _outcome(problem.verdict, problem.reason, problem.exit_code,
                                                problem.message, backend=record)
            continue
        if status == "COVERED":
            assert prop is not None and point.directive is not None
            record["sample"] = prop["sample"]
            check = f"evidence/{run_keys[target.id]}/{backend.name}/"
            record["check"] = check
            outcome = _check_witness(ctx, run, prop, target.label, point.directive.source,
                                     out.path / check, plan)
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
        else:
            outcome = _outcome(
                "INCONCLUSIVE", "NO_WITNESS_WITHIN_BUDGET", EXIT_UNDECIDED,
                f"{backend.name} は深さ {plan.depth}（サンプル0〜{plan.depth - 1}）までに到達例を見つけられませんでした。"
                + ("フォークは探索を終えた未達と内部予算の打ち切りを区別しません。" if backend.complete_miss is None
                   else "未決着です。") + "到達不能の根拠にはなりません")
        search.points[target.id] = dict(outcome, backend=record)


def _check_witness(ctx: ReplayContext, run: BackendRun, prop: dict[str, Any], label: str,
                   source: tuple[int, int, int], point_dir: Path, plan: Any) -> dict[str, Any]:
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
            witness = witness_from_trace(prop["trace"], prop["sample"], plan.inputs)
        record["witness"] = {"signals": [{"name": n, "width": w} for n, w in witness.signals],
                             "samples": witness.rows}
        record.update(replay_witness(ctx, witness, label, source[1], source[2], point_dir / "replay"))
        outcome = _outcome("REACHABLE", "WITNESS_REPLAYED", EXIT_OK,
                           f"{backend.name} の到達例を元の DUT で再生し、サンプル {prop['sample']} で"
                           "初めて成り立つことを確かめました")
    except Finding as finding:
        outcome = _outcome(finding.verdict, finding.reason, finding.exit_code, finding.message)
    record["verdict"] = {k: outcome[k] for k in ("verdict", "reason", "exit_code")}
    record["message"] = outcome.get("message", "")
    _write_json(point_dir / "check.json", record)
    return outcome


def _decide(point: PointResult, searches: list[Search], depth: int) -> dict[str, Any]:
    """Combine the checkers' answers for one point (spec BMC-02, the paragraphs after the table).

    Contradicting assumptions come first. A replayed witness decides the
    point; a complete bounded miss of the other checker at the same depth
    contradicts it (DISAGREEMENT), a timeout or an unfinished search does
    not, but the other checker's failures still raise the exit code.
    Without a witness the worst problem decides, by the exit code priority.
    """
    answers = {s.backend.name: s.points[point.target.id] for s in searches}
    records = {name: answer["backend"] for name, answer in answers.items()}
    evidence = sorted({path for r in records.values() for path in (r["search"], r.get("check")) if path})
    extra = {"backends": records, "evidence": evidence}

    def chosen(answer: dict[str, Any], **more: Any) -> dict[str, Any]:
        result = {k: v for k, v in answer.items() if k != "backend"}
        result.update(extra, **more)
        return result

    by_verdict: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for name, answer in answers.items():
        by_verdict.setdefault(answer["verdict"], []).append((name, answer))
    if "INCONSISTENT" in by_verdict:
        return chosen(by_verdict["INCONSISTENT"][0][1])
    if "REACHABLE" in by_verdict:
        name, answer = by_verdict["REACHABLE"][0]
        sample = records[name]["sample"]
        misses = [n for n, a in answers.items() if a["reason"] == "NOT_REACHED_WITHIN_DEPTH" and sample < depth]
        if misses:
            return _outcome(
                "DISAGREEMENT", "WITNESS_AGAINST_BOUNDED_MISS", EXIT_FAILURE,
                f"{name} の到達例はサンプル {sample} で再生できましたが、{', '.join(misses)} は同じ深さ {depth} の"
                "探索を終えて到達しないと報告しました。どちらかの検証器のモデルが違います。証拠を残して調べてください",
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
