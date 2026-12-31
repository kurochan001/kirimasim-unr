"""Checking a witness and replaying it on the original DUT (spec BMC-02).

1. Structural check: the fork's VCD becomes a list of samples; every planned
   input is there with its width, every value is 0 or 1, and the sample count
   is ``sample + 1``.
2. Replay: a generated testbench drives the inputs of each sample before the
   rising edge, and kirimasim runs the unchanged DUT in four-state mode.
3. State match: the replay's value of every witness signal just before each
   rising edge equals the witness, bit by bit. An x or z at sample 0 is
   allowed if later values and reach time agree. Only a confirmed write-only
   memory word may keep its initial all-X value for several samples.
4. Reach time: the target has no success in the replay cut after ``sample``
   rising edges and exactly one after ``sample + 1``.

Each check that fails ends in a Finding with the verdict of the BMC-02 table.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from . import procs, rtl, screen, vcd
from .backends import MEMORY_WORD
from .coverage import read_measurement
from .errors import EXIT_FAILURE, EXIT_INPUT, EXIT_OK, EXIT_UNDECIDED
from .jsonutil import JsonError, load_json_strict
from .plan import FormalInput

REPLAY_TIMEOUT_S = 120
TB_NAMES = ("kirimasim_unr_replay", "kirimasim_unr_replay_tb")
INSTANCE = "dut"
TRACE_COMMENT = re.compile(r"informal trace of (?P<name>\S+): (?P<cycles>\d+) cycles")
FAILED_LINE = re.compile(r"^(?P<file>[^:\s]+):(?P<line>\d+): error: Assertion failed "
                         r"\[(?P<scope>\S+) @")  # The scope may hold indices: tb.dut.slot[0].
UNCONNECTED = "[-Wunconnected-input-port]"
UNCONNECTED_OUTPUT = "unconnected-output-port"
MISSING_PORT = re.compile(r"port '([^']+)' does not exist")


class Finding(Exception):
    """A check that decides the point: verdict, reason and exit code (spec BMC-02)."""

    def __init__(self, verdict: str, reason: str, exit_code: int, message: str):
        super().__init__(message)
        self.verdict, self.reason, self.exit_code, self.message = verdict, reason, exit_code, message


def _error(reason: str, message: str) -> Finding:
    return Finding("ERROR", reason, EXIT_FAILURE, message)


def _plan_mismatch(message: str) -> Finding:
    return Finding("MAPPING_ERROR", "FORMAL_INPUTS_MISMATCH", EXIT_INPUT, message)


# ------------------------------------------------------------- structural check


@dataclass
class Witness:
    sample: int
    signals: list[tuple[str, int]]  # Witness signals relative to the DUT, excluding the clock.
    rows: list[dict[str, str]]  # Sample t: signal name -> bits.
    inputs: list[FormalInput]
    word_probes: dict[str, str] = field(default_factory=dict)


def read_witness(run_dir: Path, vcd_text: str, top: str, label: str, sample: int,
                 clock: str, inputs: tuple[FormalInput, ...]) -> Witness:
    """Check the fork's witness VCD for ``label`` and turn it into samples."""
    root = run_dir.resolve()
    path = (run_dir / vcd_text)
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError):
        raise _error("WITNESS_MISSING", f"到達例 {vcd_text} がありません") from None
    if not resolved.is_relative_to(root):
        raise _error("WITNESS_OUTSIDE", f"到達例 {vcd_text} が検証器の出力先の外を指しています")
    try:
        dump = vcd.parse(resolved.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, vcd.VcdError) as error:
        raise _error("WITNESS_INVALID", f"到達例 {vcd_text} を読めません（{error}）") from None

    cycles = [m for m in (TRACE_COMMENT.search(c) for c in dump.comments) if m]
    if len(cycles) != 1 or cycles[0]["name"] != f"{top}.{label}":
        raise _error("WITNESS_INVALID", f"到達例 {vcd_text} に {top}.{label} の周期数の注記がありません")
    if int(cycles[0]["cycles"]) != sample + 1:
        raise _error("WITNESS_INVALID",
                     f"到達例の周期数 {cycles[0]['cycles']} が sample+1（{sample + 1}）と違います")

    by_name: dict[str, list[vcd.Var]] = {}
    for var in dump.scope_vars((top,)):
        by_name.setdefault(var.name, []).append(var)
    signals: list[tuple[str, int]] = []
    codes: dict[str, str] = {}
    for name, found in by_name.items():
        if name == clock:
            continue
        if len(found) != 1:
            raise _error("WITNESS_INVALID", f"到達例に信号 {name} が {len(found)} 個あります")
        signals.append((name, found[0].width))
        codes[name] = found[0].code
    widths = dict(signals)
    for item in inputs:
        if item.name not in widths:
            raise _plan_mismatch(f"計画の入力 {item.name} が検証器の到達例にありません。"
                                 "formal.inputs が DUT の入力ポートと合っているか確かめてください")
        if widths[item.name] != item.width:
            raise _plan_mismatch(f"計画の入力 {item.name} の幅 {item.width} が、到達例の幅 "
                                 f"{widths[item.name]} と違います")

    flags = [v for v in dump.scope_vars(("informal",)) if v.name == f"{top}.{label}"]
    if len(flags) != 1 or flags[0].width != 1:
        raise _error("WITNESS_INVALID", f"到達例に {top}.{label} の到達フラグがありません")
    if dump.end_time < 10 * sample:
        raise _error("WITNESS_INVALID", f"到達例がサンプル {sample} の時刻 {10 * sample} まで続いていません")
    rows = []
    for t in range(sample + 1):
        row = {}
        for name, _ in signals:
            value = dump.value_at(codes[name], 10 * t)
            if value is None or set(value) - {"0", "1"}:
                raise _error("WITNESS_INVALID", f"到達例のサンプル {t} の {name} が0か1ではありません（{value}）")
            row[name] = value
        rows.append(row)
        flag = dump.value_at(flags[0].code, 10 * t)
        if flag != ("1" if t == sample else "0"):
            raise _error("WITNESS_INVALID",
                         f"到達例の到達フラグがサンプル {t} で {flag} です（サンプル {sample} で初めて1のはず）")
    return Witness(sample, signals, rows, list(inputs))


def witness_from_trace(trace: list[dict[str, int | str]], sample: int,
                       inputs: tuple[FormalInput, ...], signals: dict[str, Any] | None = None) -> Witness:
    """The native checker's ``trace`` as a witness (its shape is checked with the report).

    Legacy traces have only scalars. Native vectors are raw bits in declaration
    order (leftmost bit first), even for signed or ascending declarations.
    """
    names = list(trace[0])
    widths = {name: signals[name]["width"] if signals is not None else 1 for name in names}
    for item in inputs:
        if item.name not in names:
            raise _plan_mismatch(f"計画の入力 {item.name} が検証器の到達例（trace）にありません。"
                                 "formal.inputs が DUT の入力ポートと合っているか確かめてください")
        if item.width != widths[item.name]:
            raise _plan_mismatch(f"計画の入力 {item.name} の幅 {item.width} が、到達例の幅 {widths[item.name]} と違います")
    rows = [{name: str(row[name]) for name in names} for row in trace]
    words = [n for n in names if signals and signals[n].get("kind") == "state" and MEMORY_WORD.fullmatch(n)]
    return Witness(sample, list(widths.items()), rows, list(inputs), _probes(words, set(names)))


def without_marker(witness: Witness, marker: str) -> Witness:
    """Check the retry's single extra register before replaying just the DUT."""
    if (witness.sample < 1 or (marker, 1) not in witness.signals
            or any(row.get(marker) != ("1" if t else "0") for t, row in enumerate(witness.rows))):
        raise _error("WITNESS_INVALID", f"再探索の到達例で {marker} が初回だけ0になることを確認できません")
    return replace(witness, signals=[s for s in witness.signals if s[0] != marker],
                   rows=[{n: value for n, value in row.items() if n != marker} for row in witness.rows])


def _probes(words: list[str], occupied: set[str]) -> dict[str, str]:
    probes: dict[str, str] = {}
    for name in words:
        probe = f"unr_word_{len(probes)}"
        while probe in occupied:
            probe += "_"
        probes[name] = probe
        occupied.add(probe)
    return probes


# ---------------------------------------------------------------------- replay


def testbench_name(formal_top: str) -> str:
    return next(name for name in TB_NAMES if name != formal_top)


def enum_inputs(text: str, aliases: tuple[tuple[str, str], ...]) -> dict[str, str]:
    """Only a typedef before the module, visible to a following bench in the same unit."""
    if not aliases:
        return {}
    prefix = re.split(r"\b(?:module|interface|package|program|class)\b", rtl.blank(text), maxsplit=1)[0]
    declared = set(re.findall(r"\btypedef\s+enum\b[^;{}]*\{[^;{}]*\}\s*([A-Za-z_]\w*)\s*;", prefix))
    return {port: alias for port, alias in aliases if alias in declared}


def testbench(tb: str, top: str, clock: str, witness: Witness, edges: int, version: str,
              dut_text: str = "", casts: dict[str, str] | None = None) -> str:
    """A testbench that drives the witness inputs of samples 0..edges-1."""
    # SystemVerilog requires all design elements to specify a time scale if any do.
    # Only the replay clock uses delays. Do not copy directives from the DUT.
    timed = re.search(r"`timescale\b|\btime(?:unit|precision)\b", rtl.blank(dut_text))
    lines = [
        f"// Generated by kirimasim-unr {version} to replay a witness on the unchanged DUT.",
        *(["`timescale 1ns/1ps"] if timed else []),
        f"module {tb};",
        f"  logic {clock};",
    ]
    # The instance name is part of the coverage and VCD lookup paths.
    # When a port shares that name, rename only its local driver.
    drivers = {item.name: item.name for item in witness.inputs}
    if INSTANCE in drivers:
        alias = f"unr_input_{INSTANCE}"
        while alias in drivers or alias == clock:
            alias += "_"
        drivers[INSTANCE] = alias
    for item in witness.inputs:
        width = f"[{item.width - 1}:0] " if item.width > 1 else ""
        lines.append(f"  logic {width}{drivers[item.name]};")
    connections = dict(drivers)
    for name, alias in (casts or {}).items():
        connections[name] = f"$unit::{alias}'({drivers[name]})"
    ports = ", ".join(f".{port}({wire})" for port, wire in [(clock, clock), *connections.items()])
    lines.append(f"  {top} {INSTANCE}({ports});")
    for name, width in witness.signals:
        if name in witness.word_probes:
            lines.append(f"  wire [{width - 1}:0] {witness.word_probes[name]} = {INSTANCE}.{name};")
    lines += ["  initial begin", f"    {clock} = 1'b0;"]
    for t in range(edges):
        for item in witness.inputs:
            lines.append(f"    {drivers[item.name]} = {item.width}'b{witness.rows[t][item.name]};")
        lines += [f"    #5 {clock} = 1'b1;", f"    #5 {clock} = 1'b0;"]
    lines += ["    $finish;", "  end", "endmodule", ""]
    return "\n".join(lines)


@dataclass
class ReplayRun:
    edges: int
    directory: Path
    execution: procs.Execution | None = None
    result: dict[str, Any] | None = None
    coverage: dict[str, Any] | None = None
    wave: vcd.Vcd | None = None
    assert_failures: list[dict[str, Any]] = field(default_factory=list)

    def summary(self, root: Path) -> dict[str, Any]:
        return {
            "edges": self.edges,
            "directory": self.directory.relative_to(root).as_posix(),
            "execution": self.execution.record() if self.execution else None,
            "assert_failures": self.assert_failures,
        }


@dataclass(frozen=True)
class CodeGoal:
    """A code point whose first count the replay confirms (U3b, spec section 7).

    The point is named inside the DUT (``instance`` is relative, empty for
    the DUT itself), as the replay's testbench differs from the test's.
    ``kinds`` is the ``--code-coverage`` list of the replay.
    """

    kind: str
    instance: str
    line: int
    column: int
    ordinal: int
    arm: str
    kinds: tuple[str, ...]
    source_name: str = ""


@dataclass(frozen=True)
class ReplayContext:
    simulator: Path
    dut_bytes: bytes
    dut_text: str
    formal_top: str
    clock: str
    asserts: frozenset[str]
    assumptions: frozenset[str]
    version: str
    enum_inputs: dict[str, str] = field(default_factory=dict)
    sources: tuple[tuple[str, bytes], ...] = ()
    compilation: str | None = None


def _replay(ctx: ReplayContext, witness: Witness, edges: int, directory: Path,
            code: CodeGoal | None = None) -> ReplayRun:
    tb = testbench_name(ctx.formal_top)
    directory.mkdir()
    sources = ctx.sources or (("dut.sv", ctx.dut_bytes),)
    for name, data in sources:
        (directory / name).write_bytes(data)
    if ctx.enum_inputs and ctx.compilation == "file-units":
        raise Finding("UNSUPPORTED", "REPLAY_UNIT_MISMATCH", EXIT_UNDECIDED,
                      "列挙型の入力の再生には単一コンパイル単位が必要です")
    single_unit = ctx.compilation == "single-unit" or ctx.enum_inputs
    (directory / "tb.sv").write_text(
        testbench(tb, ctx.formal_top, ctx.clock, witness, edges, ctx.version, ctx.dut_text, ctx.enum_inputs),
        encoding="utf-8")
    # The generated testbench leaves the DUT's outputs open; only that warning is turned off.
    # Every other warning, an open input among them, still fails the replay.
    measure = [f"--code-coverage={','.join(code.kinds)}"] if code is not None else []
    argv = [f"--top={tb}", "--state=4", "--fail-on-error", f"-Wno-{UNCONNECTED_OUTPUT}", *measure, "--wave=wave.vcd",
            "--coverage=coverage.json", "--result=result.json",
            *(["--single-unit"] if single_unit else []), *(name for name, _ in sources), "tb.sv"]
    run = ReplayRun(edges, directory)
    run.execution = procs.run([str(ctx.simulator), *argv], directory, REPLAY_TIMEOUT_S,
                              directory / "stdout.txt", directory / "stderr.txt", ["kirimasim", *argv])
    _check_replay(ctx, run, tb, witness)
    if ctx.sources and (run.result.get("args") != argv or any(
            (directory / name).read_bytes() != data for name, data in sources)):
        raise _error("REPLAY_FAILED", "再生のファイル・引数が元の入力と一致しません")
    return run


def _load(path: Path, what: str) -> Any:
    try:
        return load_json_strict(path.read_bytes())
    except FileNotFoundError:
        raise _error("REPLAY_FAILED", f"再生の{what}がありません（{path.name}）") from None
    except (OSError, JsonError) as error:
        raise _error("REPLAY_FAILED", f"再生の{what}を読めません（{error}）") from None


def _count(doc: dict, *keys: str) -> int:
    value: Any = doc
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            raise _error("REPLAY_FAILED", f"再生の結果ファイルに {'.'.join(keys)} がありません")
        value = value[key]
    if type(value) is not int or value < 0:
        raise _error("REPLAY_FAILED", f"再生の結果ファイルの {'.'.join(keys)} が整数ではありません")
    return value


def check_diagnostics(result: dict, stderr: str) -> None:
    """Check elaboration before interpreting a waveform or a counter."""
    if _count(result, "diagnostics", "errors"):
        raise _error("REPLAY_FAILED", "再生でエラボレーションのエラーがありました")
    if _count(result, "diagnostics", "warnings"):
        if UNCONNECTED in stderr:
            raise _plan_mismatch("再生で未接続の入力ポートの警告が出ました。formal.inputs に書き漏らした"
                                 "入力があります（stderr.txt）")
        raise _error("REPLAY_WARNINGS", "再生で警告が出ました（stderr.txt）。警告0の再生だけを根拠にします")


def _check_replay(ctx: ReplayContext, run: ReplayRun, tb: str, witness: Witness) -> None:
    execution = run.execution
    assert execution is not None
    if execution.timed_out:
        raise _error("REPLAY_FAILED", f"再生が {REPLAY_TIMEOUT_S} 秒で終わりませんでした")
    stderr = (run.directory / "stderr.txt").read_text(encoding="utf-8", errors="replace")
    result = _load(run.directory / "result.json", "結果ファイル")
    run.result = result
    if not isinstance(result, dict) or result.get("schema") != "kirimasim.result/1":
        raise _error("REPLAY_FAILED", "再生の結果ファイルが kirimasim.result/1 ではありません")
    if result.get("stage") != "simulation":
        first = result.get("first_error") or {}
        missing = MISSING_PORT.search(str(first.get("message", "")))
        if missing:
            raise _plan_mismatch(f"計画の入力 {missing.group(1)} が DUT のポートにありません")
        raise _error("REPLAY_FAILED", f"再生がシミュレーションまで進みませんでした（{result.get('stage')!r}: "
                                      f"{first.get('message', '')}）")
    check_diagnostics(result, stderr)
    end = result.get("end")
    if not isinstance(end, dict) or end.get("reason") != "finish":
        raise _error("REPLAY_FAILED", "再生が $finish で終わっていません")
    if _count(result, "reports", "fatal"):
        raise _error("REPLAY_FAILED", "再生で致命的なエラーがありました")
    failures = _count(result, "reports", "assertion_failures")
    if _count(result, "reports", "error") != failures:
        raise _error("REPLAY_FAILED", "再生でアサーション以外のエラーがありました（stderr.txt）")
    expected = 1 if failures else 0
    if execution.returncode != expected or result.get("exit_code") != expected:
        raise _error("REPLAY_FAILED", f"再生の終了値 {execution.returncode} が想定（{expected}）と違います")
    try:
        run.coverage = read_measurement(run.directory / "coverage.json", result, "coverage.json")
    except (OSError, JsonError) as error:
        raise _error("REPLAY_FAILED", f"再生のカバレッジを読めません（{error}）") from None
    try:
        run.wave = vcd.parse((run.directory / "wave.vcd").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise _error("REPLAY_FAILED", "再生の波形 wave.vcd がありません") from None
    except (OSError, UnicodeDecodeError, vcd.VcdError) as error:
        raise _error("REPLAY_FAILED", f"再生の波形を読めません（{error}）") from None
    _classify_failures(ctx, run, stderr, failures, tb, witness)


def _classify_failures(ctx: ReplayContext, run: ReplayRun, stderr: str, failures: int, tb: str,
                       witness: Witness | None = None) -> None:
    """Allow failures of the DUT's asserts (spec B10); refuse failed assumptions.

    An assertion in a generate block or a lower instance goes by its path in
    the DUT (``slot[0].ap_write``), as the native checker reports it.
    """
    dut = f"{tb}.{INSTANCE}"
    lines = [m for m in (FAILED_LINE.match(line) for line in stderr.splitlines()) if m]
    if len(lines) != failures:
        raise _error("REPLAY_FAILED", f"再生のアサーション失敗 {failures} 件のうち、"
                                      f"場所を読めたのは {len(lines)} 件です")
    if not lines:
        return
    # From 0.7.5 the diagnostic includes the assertion label. A suffix
    # comparison alone would lose an older instance with the same name.
    tool = (run.result or {}).get("tool")
    version = tool.get("version") if isinstance(tool, dict) else None
    release = re.fullmatch(r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})(?:[-+].*)?", str(version))
    if release is None:
        raise _error("REPLAY_FAILED", "再生に使った kirimasim の版を特定できません")
    labelled = tuple(map(int, release.groups())) >= (0, 7, 5)
    for match in lines:
        where = f"{match['file']}:{match['line']}"
        scope = match["scope"]
        if match["file"] != "dut.sv" or (scope != dut and not scope.startswith(dut + ".")):
            raise _error("REPLAY_FAILED", f"再生で DUT 以外のアサーションが失敗しました（{where}）")
        found = screen.assertion_label(ctx.dut_text, int(match["line"]))
        if found is None:
            raise _error("REPLAY_FAILED", f"再生で失敗したアサーション（{where}）のラベルを特定できません")
        label, kind = found
        if labelled:
            if scope == dut or not scope.endswith("." + label):
                raise _error("REPLAY_FAILED", f"再生のスコープ {scope} が {label}（{where}）と合いません")
            scope = scope.rpartition(".")[0]
        label = scope[len(dut) + 1:] + "." + label if scope != dut else label
        if kind == "assume" or label in ctx.assumptions:
            if (kind == "assume" and label in ctx.assumptions and scope == dut and failures == 1
                    and witness is not None and witness.sample == 0):
                initial = _initial_assumption(ctx, run, witness, tb, label, int(match["line"]))
                if initial:
                    raise Finding("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE", EXIT_UNDECIDED,
                                  f"再生のサンプル0で {', '.join(initial)} が X または Z のため、"
                                  f"仮定 {label}（{where}）が X になります。リセットが済んだことを示す"
                                  "レジスタを cover の条件に加えてください")
            raise _error("WITNESS_VIOLATES_ASSUMPTION",
                         f"到達例を再生すると仮定 {label} が成り立ちません（{where}）。到達例は合法な経路ではありません")
        if label not in ctx.asserts:
            raise _error("REPLAY_FAILED", f"再生で失敗した {label}（{where}）が検証器の assert の一覧にありません")
        run.assert_failures.append({"label": label, "line": int(match["line"])})


def _initial_assumption(ctx: ReplayContext, run: ReplayRun, witness: Witness, tb: str,
                        label: str, line: int) -> list[str]:
    """Distinguish X from false at the only edge, without writing any initial state.

    Let kirimasim compare the sampled expression with its two-state counterpart
    in a separate module containing only literals. A failed diagnostic never
    excuses an assumption failure. Only simple unsigned expressions qualify.
    """
    assert run.wave is not None
    states = match_states(run.wave, tb, ctx.clock, witness)
    if states.problem or not states.initial_unknown or set(states.initial_unknown) & {i.name for i in witness.inputs}:
        return []
    source = rtl.blank(ctx.dut_text)
    if re.search(r"\b(?:signed|integer|int|byte|shortint|longint)\b|\\|`(?!timescale\b)", source):
        return []
    found = re.fullmatch(rf"\s*{re.escape(label)}\s*:\s*assume\s+property\s*\(\s*@\s*\(\s*posedge\s+"
                         rf"{re.escape(ctx.clock)}\s*\)\s*([^;]+)\)\s*;\s*", source.split("\n")[line - 1])
    if not found:
        return []
    guard, _, consequence = found[1].rpartition("|->")
    # Compare both guards as well: an implication whose antecedent never
    # matched the witness cannot explain an X in the consequent.
    names = set()
    expressions = []
    observed = states.rows[0]["values"]
    for part in (guard or "1'b1", consequence):
        for values in (observed, witness.rows[0]):
            tokens = []
            for token, _ in rtl.tokens(part):
                if token in values and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
                    bits = values[token]
                    if not bits or not re.fullmatch("[01xz]+", bits):
                        return []
                    tokens.append(f"{len(bits)}'b{bits}")
                    names.add(token)
                elif token in ("!", "(", ")", "&&", "||", "==", "!=", "<", "<=", ">", ">=") or re.fullmatch(
                        r"[0-9]+(?:'[bBdDhHoO][0-9a-fA-F_]+)?", token):
                    tokens.append(token)
                else:
                    return []
            expressions.append("|(" + " ".join(tokens) + ")")
    unknown = sorted(names.intersection(states.initial_unknown))
    if not unknown:
        return []
    directory = run.directory / "assumption"
    directory.mkdir()
    (directory / "check.sv").write_text(
        'module check_initial; initial begin $display("%b%b%b%b", ' + ", ".join(expressions)
        + '); $finish; end endmodule\n', encoding="utf-8")
    stdout = directory / "stdout.txt"
    check = procs.run([str(ctx.simulator), "--top=check_initial", "--state=4", "check.sv"], directory,
                      REPLAY_TIMEOUT_S, stdout, directory / "stderr.txt")
    # Both antecedents hold. The actual consequent is X, the solver's is true.
    return unknown if check.returncode == 0 and stdout.read_bytes().strip() == b"11x1" else []


# ---------------------------------------------------------- matching and time


def rising_edges(wave: vcd.Vcd, tb: str, clock: str) -> list[int]:
    clocks = [v for v in wave.scope_vars(tuple(tb.split("."))) if v.name == clock]
    if len(clocks) != 1:
        raise _error("REPLAY_FAILED", f"再生の波形にクロック {tb}.{clock} がありません")
    code = clocks[0].code
    edges, previous = [], None
    for time in wave.change_times(code):
        value = wave.value_at(code, time)
        if previous == "0" and value == "1":
            edges.append(time)
        previous = value
    return edges


def compare_bits(got: str | None, want: str) -> str:
    """``same``, ``differ`` (some bit is 0 in one and 1 in the other) or ``unknown``.

    Bits are compared one by one: a definite 0/1 difference anywhere wins
    over x or z elsewhere; otherwise an x or z bit where the witness has 0 or
    1 makes the value ``unknown``. No value at all is ``unknown``.
    """
    if got is None:
        return "unknown"
    if len(got) != len(want):
        return "differ"
    unknown = False
    for g, w in zip(got, want):
        if g in "xz":
            unknown = True
        elif g != w:
            return "differ"
    return "unknown" if unknown else "same"


@dataclass
class StateMatch:
    rows: list[dict[str, Any]]
    initial_unknown: list[str]  # Signals that are x or z in the replay at sample 0.
    problem: Finding | None  # The first difference after sample 0.
    unwritten: dict[str, int] = field(default_factory=dict)  # Word -> last sample of its initial X prefix.


def match_states(wave: vcd.Vcd, tb: str, clock: str, witness: Witness, *,
                 write_only: frozenset[str] = frozenset(), instance: str | None = None) -> StateMatch:
    """Compare every witness signal at every sample with the replay (spec BMC-02.3).

    An x or z at sample 0 is kept aside: when a reset overwrites the free
    initial value, the rest of the replay still matches the witness. Later
    differences are classified by their first occurrence.
    """
    # U5 replays the original bench. Its clock can have a different name
    # above the instance, so read the DUT's own clock port in that case.
    edges = rising_edges(wave, instance or tb, clock)
    scope = tuple(instance.split(".")) if instance else (tb, INSTANCE)
    if len(edges) != witness.sample + 1:
        raise _error("REPLAY_FAILED", f"再生の立ち上がりが {len(edges)} 回で、{witness.sample + 1} 回ではありません")
    # Keep scope components separate. A leaf called "u.q" is not q under u.
    paths: dict[tuple[str, ...], list[vcd.Var]] = {}
    for var in wave.vars:
        paths.setdefault((*var.scope, var.name), []).append(var)
    signals = {}
    for name, width in witness.signals:
        wire = witness.word_probes.get(name)
        path = (tb, wire) if wire else (*scope, *name.split("."))
        found = paths.get(path, [])
        if not found:
            raise _error("REPLAY_SIGNAL_MISSING", f"再生の波形に {'.'.join(path)} がありません（{name}）")
        if len(found) != 1 or found[0].width != width:
            raise _error("REPLAY_MISMATCH", f"再生の波形で {name}（幅 {width}）を1つに特定できません")
        signals[name] = found[0]
    rows: list[dict[str, Any]] = []
    initial: list[str] = []
    unwritten: dict[str, int] = {}
    problem: Finding | None = None
    for t, edge in enumerate(edges):
        row: dict[str, Any] = {"sample": t, "time": edge, "values": {}}
        for name, var in signals.items():
            got = wave.value_before(var.code, edge)
            want = witness.rows[t][name]
            row["values"][name] = got
            state = compare_bits(got, want)
            if name in write_only and got == "x" * var.width and unwritten.get(name, -1) == t - 1:
                unwritten[name] = t
                if t:
                    continue
            if state == "same":
                continue
            if t == 0 and state == "unknown":
                initial.append(name)
            elif problem is None and state == "unknown":
                problem = Finding("UNSUPPORTED", "FOUR_STATE_DIFFERENCE", EXIT_UNDECIDED,
                                  f"再生のサンプル {t} で {name} が {got} で、到達例は {want} です。"
                                  "2値のモデルが4値の動作を表せていません")
            elif problem is None:
                problem = _error("REPLAY_MISMATCH",
                                 f"再生のサンプル {t} で {name} が {got} で、到達例の {want} と違います")
        rows.append(row)
    return StateMatch(rows, initial, problem, unwritten)


def _needs_initial_state(initial: list[str], later: Finding) -> Finding:
    return Finding("INCONCLUSIVE", "WITNESS_NEEDS_INITIAL_STATE", EXIT_UNDECIDED,
                   f"再生の時点0で {', '.join(initial)} が X か Z で、到達例は0か1と置いています。"
                   f"その後の再生が到達例と合いません（{later.message}）。初期値のない状態に到達例が"
                   "依存しています。リセットや初期値をモデルの仮定に加えて再実行してください")


def _target_counts(coverage: Any, tb: str, label: str, line: int, column: int) -> tuple[int, int]:
    name = f"{tb}.{INSTANCE}.{label}"
    rows = coverage.get("directives") if isinstance(coverage, dict) else None
    if not isinstance(rows, list):
        raise _error("REPLAY_FAILED", "再生のカバレッジに directives がありません")
    found = [r for r in rows if isinstance(r, dict) and r.get("kind") == "cover-property"
             and r.get("name") == name and isinstance(r.get("source"), list)
             and r["source"][1:] == [line, column]]
    if len(found) != 1:
        raise _error("REPLAY_FAILED", f"再生のカバレッジで {name}（{line} 行 {column} 列）を1つに特定できません")
    attempts, successes = found[0].get("attempts"), found[0].get("successes")
    if type(attempts) is not int or type(successes) is not int:
        raise _error("REPLAY_FAILED", f"再生のカバレッジの {name} の件数が整数ではありません")
    return attempts, successes


def check_reach_time(runs: list[ReplayRun], tb: str, label: str, line: int, column: int,
                     sample: int) -> dict[str, Any]:
    """The target first succeeds at ``sample`` (spec BMC-02.4)."""
    counts = []
    for run in runs:
        attempts, successes = _target_counts(run.coverage, tb, label, line, column)
        if attempts != run.edges:
            raise _error("REACH_TIME_MISMATCH", f"立ち上がり {run.edges} 回の再生で attempts が {attempts} です")
        counts.append({"edges": run.edges, "attempts": attempts, "successes": successes})
    if sample == 0:
        ok = counts[0]["successes"] == 1
    else:
        # An earlier success on a replay whose states match the witness means that the checker and
        # kirimasim read the cover's condition differently, so a difference of one is not enough.
        ok = counts[0]["successes"] == 0 and counts[1]["successes"] == 1
    if not ok:
        raise _error("REACH_TIME_MISMATCH",
                     f"到達時点を確かめられません。successes が、立ち上がり {sample} 回までで0、{sample + 1} 回までで"
                     f"1ではありません（{counts}）")
    return {"counts": counts}


def _code_count(run: ReplayRun, tb: str, goal: CodeGoal) -> int:
    """The count of ``goal`` in a replay, found by its place in the DUT (spec section 7, U3b)."""
    code = run.coverage.get("code") if isinstance(run.coverage, dict) else None
    rows = code.get("points") if isinstance(code, dict) else None
    if not isinstance(rows, list):
        raise _error("REPLAY_FAILED", "再生のカバレッジにコードの点（code.points）がありません")
    instance = f"{tb}.{INSTANCE}" + (f".{goal.instance}" if goal.instance else "")
    where = f"{instance} の {goal.kind}（{goal.line} 行 {goal.column} 列、番号 {goal.ordinal}）"
    found = [r for r in rows if isinstance(r, dict) and r.get("kind") == goal.kind and r.get("instance") == instance
             and isinstance(r.get("source"), list) and r["source"][1:] == [goal.line, goal.column]
             and r.get("ordinal") == goal.ordinal]
    if not found:
        raise Finding("MAPPING_ERROR", "REPLAY_POINT_NOT_FOUND", EXIT_INPUT,
                      f"再生のカバレッジに {where} がありません。元の測定点に対応付けられません")
    if len(found) > 1:
        raise Finding("MAPPING_ERROR", "REPLAY_POINT_AMBIGUOUS", EXIT_INPUT,
                      f"再生のカバレッジに {where} が {len(found)} 個あります。元の測定点を1つに対応付けられません")
    row = found[0]
    if goal.source_name:
        names, source = run.coverage.get("sources"), row["source"]
        if (not isinstance(names, list) or names.count(goal.source_name) != 1
                or any(type(x) is not int for x in source) or type(row["ordinal"]) is not int
                or source[0] != names.index(goal.source_name)):
            raise Finding("MAPPING_ERROR", "REPLAY_SOURCE_MISMATCH", EXIT_INPUT,
                          f"再生の {where} のソースが親のファイルと一致しません")
    if row.get("arm") != goal.arm:
        raise Finding("MAPPING_ERROR", "REPLAY_ARM_MISMATCH", EXIT_INPUT,
                      f"再生の {where} の向きが {row.get('arm')!r} で、元の測定点の {goal.arm!r} と違います")
    count = row.get("count")
    if type(count) is not int or count < 0:
        raise _error("REPLAY_FAILED", f"再生のカバレッジの {where} の count が整数ではありません")
    return count


def check_code_reach_time(runs: list[ReplayRun], tb: str, goal: CodeGoal, sample: int) -> dict[str, Any]:
    """The code point counts 0 up to edge ``sample`` and 1 at edge ``sample + 1`` (spec section 7, U3b)."""
    expected = [1] if sample == 0 else [sample, sample + 1]
    if [run.edges for run in runs] != expected:
        raise _error("REPLAY_FAILED", f"到達時点の確認に必要な再生（立ち上がり回数 {expected}）がそろっていません")
    counts = [{"edges": run.edges, "count": _code_count(run, tb, goal)} for run in runs]
    if sample == 0:
        ok = counts[0]["count"] == 1
    else:
        ok = counts[0]["count"] == 0 and counts[1]["count"] == 1
    if not ok:
        raise _error("REACH_TIME_MISMATCH",
                     f"到達時点を確かめられません。元の測定点の count が、立ち上がり {sample} 回までで0、"
                     f"{sample + 1} 回までで1ではありません（{counts}）")
    return {"code_counts": counts}


def replay_witness(ctx: ReplayContext, witness: Witness, label: str, line: int, column: int,
                   directory: Path, code: CodeGoal | None = None) -> dict[str, Any]:
    """Run the replays for one witness and return the record of every check.

    Raises Finding when a check decides the point. ``directory`` must not exist.
    With ``code``, the replays measure code coverage and the reach time is
    read from the code point's count instead of the cover ``label``.
    """
    directory.mkdir()
    tb = testbench_name(ctx.formal_top)
    # Unpacked arrays do not appear in the DUT dump. For the fork, only
    # turn a VCD name into a read-only probe after checking the declaration.
    words = {n: w for n, w in witness.signals if MEMORY_WORD.fullmatch(n)}
    confirmed = screen.memory_words(ctx.dut_text, ctx.formal_top, words)
    probes = [n for n in words if n in witness.word_probes or n in confirmed]
    if probes:
        occupied = {ctx.clock, *(n for n, _ in witness.signals)}
        witness = replace(witness, word_probes=_probes(probes, occupied))
    write_only = frozenset(n for n, never_read in confirmed.items() if never_read and code is None)
    record: dict[str, Any] = {"testbench_top": tb, "instance": f"{tb}.{INSTANCE}", "replays": []}
    full = _replay(ctx, witness, witness.sample + 1, directory / f"replay-{witness.sample + 1}", code)
    record["replays"].append(full.summary(directory))
    assert full.wave is not None
    states = match_states(full.wave, tb, ctx.clock, witness, write_only=write_only)
    record["states"] = states.rows
    if states.initial_unknown:
        record["initial_unknown"] = states.initial_unknown
    if states.unwritten:
        record["write_only_x_through"] = states.unwritten
    runs = [full]
    if witness.sample > 0:
        cut = _replay(ctx, witness, witness.sample, directory / f"replay-{witness.sample}", code)
        record["replays"].insert(0, cut.summary(directory))
        runs = [cut, full]
    try:
        if states.problem is not None:
            raise states.problem
        if code is not None:
            record["reach_time"] = check_code_reach_time(runs, tb, code, witness.sample)
            if code.instance:
                record["reach_time"]["instance"] = f"{tb}.{INSTANCE}.{code.instance}"
        else:
            record["reach_time"] = check_reach_time(runs, tb, label, line, column, witness.sample)
    except Finding as finding:
        if states.initial_unknown and finding.reason in (
                "FOUR_STATE_DIFFERENCE", "REPLAY_MISMATCH", "REACH_TIME_MISMATCH"):
            raise _needs_initial_state(states.initial_unknown, finding) from None
        raise
    record["assert_failures"] = full.assert_failures
    return record


__all__ = ["EXIT_OK", "CodeGoal", "Finding", "ReplayContext", "Witness", "read_witness", "replay_witness"]
