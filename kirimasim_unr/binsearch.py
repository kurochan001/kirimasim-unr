"""Bounded search for explicitly mapped functional bins (U5, C14).

Conditions are search hints. Only the original bench can attest to the
instance, sampling event and hit count. Check its measurements on both
sides of the witness, including the empty prefix for sample zero. No
proof or exclusion follows from a miss of these generated covers.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import coverage, procs, replay, rtl, vcd
from .errors import EXIT_FAILURE, EXIT_UNDECIDED, InputError
from .jsonutil import JsonError, load_json_strict, sha256_hex
from .plan import BinSearch, PlanFile, Target
from .replay import Finding, Witness
from .scan import Prepared

PREFIX = "unr_bin_"
SOURCE = "evidence/bins/search.sv"


def label(target: Target) -> str:
    return f"{PREFIX}{target.index}"


@dataclass(frozen=True)
class Goal:
    target: Target
    terms: tuple[tuple[str, int], ...]
    threshold: int
    widths: dict[str, int] = field(default_factory=dict)
    hits_per_match: int = 1

    @property
    def prior_matches(self) -> int:
        """Matching edges needed strictly before the first threshold crossing."""
        return (self.threshold - 1) // self.hits_per_match

    @property
    def counter(self) -> str:
        return f"{PREFIX}count_{self.target.index}"

    @property
    def condition(self) -> str:
        return " && ".join(f"({name} == {self.widths[name]}'d{value})" if self.widths.get(name, 1) > 1
                           else name if value else f"!{name}" for name, value in self.terms)

    def monitor(self, clock: str) -> list[str]:
        # Count matching edges, not individual calls. A cover sees the
        # counter before the update. No state for a first-edge threshold.
        hit = f"({self.condition})"
        lines = []
        if self.prior_matches:
            width = self.prior_matches.bit_length()
            size = f" [{width - 1}:0]" if width > 1 else ""
            last = f"{width}'d{self.prior_matches}"
            update = "1'b1" if width == 1 else f"{self.counter} + {width}'d1"
            lines += [f"logic{size} {self.counter} = {width}'d0;",
                      f"always_ff @(posedge {clock}) if ({hit} && ({self.counter} != {last})) "
                      f"{self.counter} <= {update};"]
            hit = f"({self.counter} == {last}) && {hit}"
        lines.append(f"{label(self.target)}: cover property (@(posedge {clock}) ({hit}));")
        return lines


@dataclass(frozen=True)
class Model:
    prep: Prepared
    spec: BinSearch
    source: bytes
    goals: dict[str, Goal]
    sampling: dict[str, Any] = field(default_factory=dict)
    hits_per_match: int | dict[str, int] = 1

    def increment(self, key: str) -> int:
        steps = self.hits_per_match
        return steps[key] if isinstance(steps, dict) else steps

    @property
    def line_sites(self) -> dict | None:
        site = self.sampling.get("repeated") or self.sampling.get("guarded") or self.sampling
        return site.get("line_sites")

    @property
    def labels(self) -> set[str]:
        return {label(g.target) for g in self.goals.values()}


def build(prep: Prepared, text: str, points: list[coverage.PointResult], *, sampling: dict | None = None) -> Model:
    plan = prep.plan
    spec = plan.bin_search
    assert spec is not None
    # An item with no bins has no counter to predict or to compare.
    empty = {p.target.id for p in prep.points if p.empty_item is not None}
    spec = replace(spec, conditions={k: v for k, v in spec.conditions.items() if k not in empty},
                   crosses={k: v for k, v in spec.crosses.items() if k not in empty})
    sampling = sampling or {}
    hits_per_match: int | dict[str, int] = 1
    if guarded := sampling.get("guarded"):
        if guarded["status"] != "CHECKED" or not guarded.get("line_sites"):
            raise InputError(plan.display, "bin_search", "独立した分岐ごとの採取条件か各行の実測を確認できません")
    if repeated := sampling.get("repeated"):
        if repeated["status"] != "CHECKED" or not repeated.get("line_sites"):
            raise InputError(plan.display, "bin_search", "同一インスタンスの採取条件か各行の実測を確認できません")
        if "matching_calls_by_bin" in repeated:
            # The replay also measures already covered bins and cross members
            # for which there is no generated goal.
            sites = repeated["matching_calls_by_bin"]
            if sites.keys() != spec.conditions.keys() | spec.crosses.keys() or not all(sites.values()):
                raise InputError(plan.display, "bin_search", "各 bin の採取箇所を確認できません")
            hits_per_match = {key: len(indices) for key, indices in sites.items()}
        else:
            hits_per_match = len(repeated.get("matching_calls", repeated["calls"]))
    try:
        module = rtl.Module(text, plan.formal_top)
    except rtl.ReadError as error:
        raise InputError(plan.display, "bin_search", str(error)) from None
    words = {word for word, _ in module.tokens[module.header[0]:module.last]}
    if any(word.startswith(PREFIX) for word in words):
        raise InputError(plan.display, "bin_search", f"DUT の名前が探索用の接頭辞 {PREFIX} と衝突します")
    for key, terms in spec.conditions.items():
        for name, _ in terms:
            if name not in words:
                raise InputError(plan.display, f"bin_search.conditions.{key}", f"DUT に {name} がありません")
    goals = {}
    lines = []
    widths = {item.name: item.width for item in plan.inputs}
    for point in points:
        target = point.target
        assert point.bin_row is not None
        step = hits_per_match[target.id] if isinstance(hits_per_match, dict) else hits_per_match
        goal = Goal(target, spec.terms(target.id), point.bin_row.ref.at_least, widths, step)
        goals[target.id] = goal
        lines.extend(goal.monitor(plan.clock))
    end = module.tokens[module.last][1]
    source = text[:end] + "\n".join(lines) + "\n" + text[end:]
    return Model(prep, spec, source.encode(), goals, sampling, hits_per_match)


def _failure(message: str, reason: str = "REPLAY_FAILED") -> Finding:
    return Finding("ERROR", reason, EXIT_FAILURE, message)


def measure(model: Model, simulator: Path, stimulus: str, edges: int,
            directory: Path) -> tuple[dict[str, int], vcd.Vcd, dict]:
    """Use the measured run's arguments, seed, directory and unchanged sources."""
    directory.mkdir()
    prep, spec = model.prep, model.spec
    run = prep.run
    result_path, cov_path, wave_path = (directory / name for name in ("result.json", "coverage.json", "wave.vcd"))
    args = [a for a in run.args if not a.startswith(("--coverage=", "--result=", "+stim=", "+edges="))]
    args = [f"--wave-scope={prep.plan.instance}", *args, f"+stim={stimulus}", f"+edges={edges}"]
    outputs = [f"--coverage={cov_path}", f"--result={result_path}", f"--wave={wave_path}"]
    display = ["kirimasim", "--coverage=coverage.json", "--result=result.json", "--wave=wave.vcd", *args]
    execution = procs.run([str(simulator), *outputs, *args], run.directory or directory, replay.REPLAY_TIMEOUT_S,
                          directory / "stdout.txt", directory / "stderr.txt", display)
    if execution.timed_out:
        raise _failure(f"{edges} 回の再生が時間内に終わりませんでした")
    try:
        result = load_json_strict(result_path.read_bytes())
        if (not coverage.successful_rerun(result, execution.returncode)
                or type(result.get("seed")) is not int or result["seed"] != run.seed
                or result.get("args") != outputs + args or "first_error" in result
                or not isinstance(result.get("files"), dict) or result["files"].get("waveforms") != [str(wave_path)]):
            raise _failure(f"{edges} 回の再生で同じ引数・種での正常終了を確認できません")
        replay.check_diagnostics(result, (directory / "stderr.txt").read_text(encoding="utf-8", errors="replace"))
        file = coverage.read_input("coverage", "再生", PlanFile(str(cov_path), cov_path))
        if not coverage.verify_coverage_digest(result, str(cov_path), file.sha256):
            raise _failure("再生のカバレッジに対応する SHA-256 がありません")
        measured = coverage.check_coverage(file)
        coverage.check_code_selection(run, measured, f"再生 {edges}")
        wave = vcd.parse(wave_path.read_text(encoding="utf-8"))
        changed = any(sha256_hex(s.path.read_bytes()) != s.sha256 for s in prep.sources)
    except (OSError, UnicodeDecodeError, JsonError, InputError, vcd.VcdError) as error:
        raise _failure(f"再生の結果・カバレッジ・波形を確かめられません（{error}）") from None
    if measured.design != prep.coverage.design or measured.sources != prep.coverage.sources or changed:
        raise _failure("元の測定と再生で設計かソースが異なります", "REPLAY_MISMATCH")
    points, _ = coverage.classify(prep.plan, measured)
    hits = {}
    for point, original in zip(points, prep.points, strict=True):
        key = point.target.id
        if key not in spec.conditions and key not in spec.crosses:
            continue
        row = point.bin_row
        if (row is None or original.bin_row is None or row.bins != original.bin_row.bins
                or row.weight != original.bin_row.weight):
            raise _failure(f"{key} の bin を元の測定と照合できません", "REPLAY_MISMATCH")
        hits[key] = row.hits
    record = execution.record()
    if model.line_sites:
        record["sample_lines"] = check_sample_lines(model, measured, wave)
    return hits, wave, record


def _taken(model: Model, wave: vcd.Vcd, edges: list[int], guard: dict[str, int]) -> int:
    """Only a known match takes the true arm, including for a negated signal."""
    plan = model.prep.plan
    (signal, wanted), = guard.items()
    variables = [v for v in wave.scope_vars(tuple(plan.instance.split("."))) if v.name == signal]
    width = next((p.width for p in plan.inputs if p.name == signal), 1)
    if len(variables) != 1 or variables[0].width != width:
        raise _failure(f"採取の分岐条件 {signal} を特定できません", "REPLAY_SIGNAL_MISSING")
    taken = 0
    for edge in edges:
        bits = wave.value_before(variables[0].code, edge)
        if bits is None:
            raise _failure(f"時刻 {edge} の直前の {signal} がありません")
        if bits == f"{wanted:0{width}b}":
            taken += 1
    return taken


def check_sample_lines(model: Model, measured: coverage.Coverage, wave: vcd.Vcd) -> dict[str, Any]:
    """Compare call-site and clock-write counts with independent pre-edge values.

    These are statement executions, not successful bins. An inactive
    covergroup can receive a call. An absent arm makes no call at all.
    """
    plan, sampling = model.prep.plan, model.sampling
    if measured.design != model.prep.coverage.design or measured.sources != model.prep.coverage.sources:
        raise _failure("採取の行と元の測定で設計かファイル名が異なります", "REPLAY_MISMATCH")
    edges = replay.rising_edges(wave, plan.instance, plan.clock)
    sites = model.line_sites
    assert sites is not None
    expected = dict.fromkeys(sites, len(edges))
    per_edge = len(sampling["sequence"]["calls"]) if "sequence" in sampling else 1
    if group := sampling.get("guarded") or sampling.get("repeated"):
        per_edge = len(group["calls"])
        for i, call in enumerate(group["calls"]):
            if "if_true" in call:
                taken = _taken(model, wave, edges, call["if_true"])
                expected[f"call_{i}"] = len(edges) - taken if call["phase"] == "else" else taken
    elif paths := sampling.get("paths"):
        taken = _taken(model, wave, edges, paths["if_true"])
        arm_counts = {"then": taken, "else": len(edges) - taken}
        if "calls" in paths:
            per_edge = len(paths["calls"])
            for i, call in enumerate(paths["calls"]):
                expected[f"call_{i}"] = arm_counts.get(call["phase"], len(edges))
        else:
            expected.update({arm: count for arm, count in arm_counts.items() if arm in sites})
    observed = {}
    for key, site in sites.items():
        rows = [p for p in measured.code or () if p.kind == "line" and p.instance == site["instance"]
                and p.source == tuple(site["source"]) and p.ordinal == site["ordinal"] and p.arm == ""]
        if (len(rows) != 1 or rows[0].count is None or not rows[0].source_name or not measured.sources
                or measured.sources[site["source"][0]] != rows[0].source_name):
            raise _failure(f"採取の {key} に対応する行を特定できません", "REPLAY_MISMATCH")
        observed[key] = rows[0].count
        if observed[key] != expected[key]:
            raise _failure(f"採取の {key} の実測 {observed[key]} 回と波形から求めた {expected[key]} 回が違います",
                           "REPLAY_MISMATCH")
    calls = sum(v for k, v in observed.items() if k not in ("rise", "fall"))
    return {"status": "CHECKED", "edges": len(edges), "calls": calls,
            "skipped": len(edges) * per_edge - calls, "counts": observed}


def _codes(model: Model, wave: vcd.Vcd, *, include_inputs: bool = False) -> dict[str, str]:
    variables = wave.scope_vars(tuple(model.prep.plan.instance.split(".")))
    widths = {item.name: item.width for item in model.prep.plan.inputs}
    codes = {}
    names = {name for terms in model.spec.conditions.values() for name, _ in terms}
    # A hint need not mention every selector or signal read by the bench.
    if guarded := model.sampling.get("guarded") or model.sampling.get("repeated"):
        calls = guarded["calls"]
        for call in calls:
            names.update(call.get("if_true", {}))
    elif paths := model.sampling.get("paths"):
        names.update(paths["if_true"])
        calls = [paths[arm] for arm in ("then", "else") if paths[arm]]
    else:
        calls = []
    for call in calls:
        for condition in call["conditions"].values():
            names.update(condition)
    if include_inputs:
        names.update(widths)
    for name in sorted(names):
        matches = [var for var in variables if var.name == name]
        width = widths.get(name, 1)
        if len(matches) != 1 or matches[0].width != width:
            raise _failure(f"条件の {name} を幅 {width} の信号に特定できません", "REPLAY_SIGNAL_MISSING")
        codes[name] = matches[0].code
    return codes


def _executes(call: dict, known: dict[str, int]) -> bool:
    taken = call.get("if_true", {}).items() <= known.items()
    return not taken if call.get("phase") == "else" else taken


def _active(model: Model, values: dict[str, str | None], sample: int) -> set[str]:
    """A cross uses this sample's hits, even before a member's own threshold."""
    spec = model.spec
    known = {name: int(bits, 2) for name, bits in values.items() if bits and not set(bits) - {"0", "1"}}
    hits = {key for key, terms in spec.conditions.items() if all(known.get(n) == b for n, b in terms)}
    repeated = model.sampling.get("repeated", {})
    if sites := repeated.get("matching_calls_by_bin"):
        # Evaluate the unfolded calls independently of the monitor. A
        # reassignment to a different site can preserve the total count.
        for i, call in enumerate(repeated["calls"]):
            taken = _executes(call, known)
            actual = {key for key, terms in call["conditions"].items() if taken and terms.items() <= known.items()}
            planned = {key for key in hits if i in sites[key]}
            if actual != planned:
                key = min(actual ^ planned)
                raise _failure(f"サンプル {sample} の call_{i} で {key} の採取箇所が異なります",
                               "REACH_TIME_MISMATCH")
    elif guarded := model.sampling.get("guarded"):
        for i, call in enumerate(guarded["calls"]):
            taken = _executes(call, known)
            for key, terms in call["conditions"].items():
                actual = taken and all(known.get(n) == b for n, b in terms.items())
                if (key in hits) != actual:
                    action = "実行" if taken else "省略"
                    raise _failure(f"サンプル {sample} の call_{i}（{action}）で {key} の採取条件が異なります"
                                   f"（計画 {int(key in hits)}、展開した回路 {int(actual)}）",
                                   "REACH_TIME_MISMATCH")
    elif paths := model.sampling.get("paths"):
        # Counts alone cannot detect a missed hit followed by a spurious
        # one. Evaluate the actual call selected on this edge. An unknown
        # selector takes the else branch, including for a negated guard.
        (signal, wanted), = paths["if_true"].items()
        arm = "then" if known.get(signal) == wanted else "else"
        call = paths[arm]
        conditions = call["conditions"] if call else {}
        selected = {key for key, terms in conditions.items() if all(known.get(n) == b for n, b in terms.items())}
        if hits != selected:
            key = min(hits ^ selected)
            raise _failure(f"サンプル {sample} の {arm} 経路で {key} の採取条件が異なります"
                           f"（計画 {int(key in hits)}、展開した回路 {int(key in selected)}）",
                           "REACH_TIME_MISMATCH")
    return hits | {key for key, members in spec.crosses.items() if all(m in hits for m in members)}


def sample_counts(model: Model, wave: vcd.Vcd, inputs: str | None = None) -> tuple[int, dict[str, int]]:
    """Count the hints on a four-state waveform, optionally checking the unpadded input bits."""
    plan, spec = model.prep.plan, model.spec
    counts = dict.fromkeys((*spec.conditions, *spec.crosses), 0)
    edges = replay.rising_edges(wave, plan.instance, plan.clock)
    codes = _codes(model, wave, include_inputs=inputs is not None)
    observed = []
    for sample, edge in enumerate(edges):
        values = {name: wave.value_before(code, edge) for name, code in codes.items()}
        if None in values.values():
            raise _failure(f"時刻 {edge} の直前の値がありません")
        if inputs is not None:
            observed.extend(values[i.name] for i in plan.inputs)
        # An X or Z matches neither binary value. Witnesses below are stricter.
        for key in _active(model, values, sample):
            counts[key] += model.increment(key)
    if inputs is not None and "".join(observed) != inputs:
        raise _failure("入力列か立ち上がり回数が指定と異なります", "REPLAY_MISMATCH")
    return len(edges), counts


def check_baseline(model: Model, directory: Path) -> dict[str, Any]:
    """A bad hint can hide a witness. Test it on the original stimulus as well."""
    plan = model.prep.plan
    try:
        wave = vcd.parse((directory / "wave.vcd").read_text(encoding="utf-8"))
        edges, counts = sample_counts(model, wave)
    except (OSError, UnicodeDecodeError, vcd.VcdError, Finding) as error:
        raise InputError(plan.display, "bin_search", f"基準再実行の波形を確認できません（{error}）") from None
    for point in model.prep.points:
        key, row = point.target.id, point.bin_row
        if key in counts and row and counts[key] != row.hits:
            raise InputError(plan.display, "bin_search", f"基準再実行で {key} の実測 {row.hits} 回と"
                             f"立ち上がり直前の条件の {counts[key]} 回が異なります")
    result = {"edges": edges, "hits": counts}
    if model.line_sites:
        try:
            result["sample_lines"] = check_sample_lines(model, model.prep.coverage, wave)
        except Finding as error:
            raise InputError(plan.display, "bin_search", f"基準再実行で {error.message}") from None
    return result


def _samples(model: Model, wave: vcd.Vcd, witness: Witness, edges: int) -> tuple[list[dict], dict[str, int]]:
    """Check real DUT signals and independently reconstruct each shadow counter."""
    plan = model.prep.plan
    spec = model.spec
    counters = {g.counter: g for g in model.goals.values() if g.prior_matches}
    signals = [(name, width) for name, width in witness.signals if name not in counters]
    prefix = replace(witness, sample=edges - 1, signals=signals, rows=witness.rows[:edges])
    states = replay.match_states(wave, plan.top, plan.clock, prefix, instance=plan.instance)
    if states.problem:
        raise states.problem
    if states.initial_unknown:
        raise Finding("UNSUPPORTED", "FOUR_STATE_DIFFERENCE", EXIT_UNDECIDED,
                      f"到達例の初期値を照合できません（{', '.join(states.initial_unknown)}）")
    # The native trace may omit combinational signals such as an output
    # port. Take the values of all hint terms directly from the DUT wave.
    codes = _codes(model, wave)
    counts = dict.fromkeys((*spec.conditions, *spec.crosses), 0)
    for t, row in enumerate(states.rows):
        for counter, goal in counters.items():
            value = witness.rows[t].get(counter)
            if value is not None:
                expected = min(counts[goal.target.id] // goal.hits_per_match, goal.prior_matches)
                if value != format(expected, f"0{goal.prior_matches.bit_length()}b"):
                    raise _failure(f"サンプル {t} で {counter} が実測と違います", "REPLAY_MISMATCH")
        values = {name: wave.value_before(code, row["time"]) for name, code in codes.items()}
        if any(not v or set(v) - {"0", "1"} for v in values.values()):
            raise Finding("UNSUPPORTED", "FOUR_STATE_DIFFERENCE", EXIT_UNDECIDED,
                          f"サンプル {t} で bin の条件に X または Z があります")
        row["values"].update(values)
        active = _active(model, values, t)
        row["hits"] = sorted(active)
        if isinstance(model.hits_per_match, dict):
            row["hits_per_match_by_bin"] = {key: model.increment(key) for key in sorted(active)}
        elif model.hits_per_match > 1:
            row["hits_per_match"] = model.hits_per_match
        for key in active:
            counts[key] += model.increment(key)
    return states.rows, counts


def check(model: Model, target_id: str, simulator: Path, witness: Witness, directory: Path) -> dict[str, Any]:
    plan = model.prep.plan
    goal = model.goals[target_id]
    # One word per edge, most significant sample first. Each port's bits
    # are already in declaration order, including ascending packed ranges.
    word = "".join(row[i.name] for row in witness.rows for i in plan.inputs)
    stimulus = word.ljust(model.spec.stimulus_width, "0")
    directory.mkdir()
    runs = []
    for edges in (witness.sample, witness.sample + 1):
        path = directory / f"replay-{edges}"
        hits, wave, execution = measure(model, simulator, stimulus, edges, path)
        states, predicted = _samples(model, wave, witness, edges)
        for key, count in predicted.items():
            if hits[key] != count:
                raise _failure(f"{edges} 回の再生で {key} の実測 {hits[key]} 回と条件の {count} 回が異なります",
                               "REACH_TIME_MISMATCH")
        lines = execution.pop("sample_lines", None)
        runs.append({"edges": edges, "directory": path.name, "execution": execution, "hits": hits,
                     **({"sample_lines": lines} if lines else {}),
                     "states": states, "assert_failures": []})
    if runs[0]["states"] != runs[1]["states"][:-1]:
        raise _failure("2回の再生で共通部分の波形か該当する bin が変わりました", "REPLAY_MISMATCH")
    before, through = (run["hits"][target_id] for run in runs)
    # Both exact prefix counts have already been checked independently.
    # A jump over the threshold still has to be exactly one matching edge.
    if not (before < goal.threshold <= through and through - before == goal.hits_per_match):
        raise _failure(f"{target_id} の再生で {before} → {through} 回です。必要な {goal.threshold} 回に"
                       "初めて達した時点と一致しません", "REACH_TIME_MISMATCH")
    return {"testbench_top": plan.top, "instance": plan.instance, "stimulus": stimulus, "replays": runs,
            "reach_time": {"before": before, "through": through, "at_least": goal.threshold},
            "assert_failures": []}
