"""Checking the upstream shell's certificates with independent tools (spec PR-01, route A).

A certificate proves its claim about the bit-level model that InFormal wrote
next to it (``*.model.aig``):

- an unreachable cover comes with a witness circuit (``*.cert.aig``).
  Certifaiger turns the model and the circuit into conditions; each one is
  split off with ``aigsplit``, made a CNF with ``aigtocnf``, and Kissat must
  find it unsatisfiable (exit 20);
- a covered cover comes with a trace, and ``aigsim`` must say that the
  trace reaches the bad output.

These tools share no code with InFormal. What they cannot check is that the
bit-level model is the SystemVerilog design: svlang's elaboration, the
Btor2 translation and the bit-blasting stay trusted. UNR checks what it can
of that link: the Btor2 model names the target as its only bad property and
the plan's assumptions as its constraints, and the bit-level model has the
same number of inputs, latches, bad properties and constraints.

The tools are the pinned versions of the fork's docs/third-party.md, found
in one directory with the layout of that document (``PROOF_TOOLS``).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import procs
from .errors import InputError
from .jsonutil import sha256_hex

# Paths under the tools directory, as in the fork's scripts/certificate_check.py.
TOOL_LAYOUT = {
    "certifaiger": "certifaiger/bin/certifaiger",
    "aigsim": "aiger/aigsim",
    "aigsplit": "aiger/aigsplit",
    "aigtocnf": "aiger/aigtocnf",
    "kissat": "kissat/build/kissat",
}
VALID, INVALID, TIMEOUT = "VALID", "INVALID", "TIMEOUT"
SAT_UNSAT = 20
TRACE_CONFIRMED = re.compile(r"Trace is a witness for: \{ b[0-9]+( |\})")


@dataclass(frozen=True)
class CheckTools:
    directory: Path
    paths: dict[str, Path]

    def hashes(self) -> dict[str, str]:
        return {name: sha256_hex(path.read_bytes()) for name, path in sorted(self.paths.items())}


def find_tools(directory_text: str, display: str) -> CheckTools:
    directory = Path(directory_text).resolve()
    if not directory.is_dir():
        raise InputError(display, None, "ディレクトリではありません")
    paths = {}
    for name, relative in TOOL_LAYOUT.items():
        path = directory / relative
        if not path.is_file() or not path.stat().st_mode & 0o111:
            raise InputError(display, None, f"{relative} がないか、実行できません（{name}）")
        paths[name] = path
    return CheckTools(directory, paths)


@dataclass(frozen=True)
class Btor2Model:
    """What UNR reads of a Btor2 model: bit counts and the names it needs."""

    input_bits: int
    state_bits: int
    bad: tuple[str, ...]
    constraints: tuple[str, ...]
    states: tuple[tuple[str, int], ...]
    inputs: tuple[tuple[str, int], ...]
    # States without an init line: free at time 0 in the two-valued model,
    # X in kirimasim's four-valued simulation until something assigns them.
    uninitialized: tuple[str, ...] = ()
    # Those of them that neither bad nor a constraint depends on, at any clock.
    unrelated: tuple[str, ...] = ()
    # An unused port (typically the clock) survives in an unpruned model.
    unused_inputs: tuple[str, ...] = ()

    def needs_inventory(self, ports: set[str]) -> bool:
        """A cone projection never retains an unused port. Missing any port is also suspect."""
        names = {name for name, _ in self.inputs}
        return not ports <= names or not ports.intersection(self.unused_inputs)


class ModelError(Exception):
    pass


# Operators whose later fields are not all nodes: numbers after the operand, or a value alone.
ONE_OPERAND = ("slice", "uext", "sext")
VALUES = ("const", "constd", "consth", "zero", "one", "ones")


def _cone(roots: list[str], operands: dict[str, list[str]]) -> set[str] | None:
    """The nodes that ``roots`` depend on, through the states' init and next too; None when one is not defined."""
    seen: set[str] = set()
    waiting = list(roots)
    while waiting:
        node = waiting.pop().removeprefix("-")  # Btor2 writes a negated operand as -node.
        if node in seen:
            continue
        if node not in operands:
            return None
        seen.add(node)
        waiting.extend(operands[node])
    return seen


def read_btor2(path: Path, *, assumptions_only: bool = False) -> Btor2Model:
    sorts: dict[str, int | None] = {}
    inputs: list[tuple[str, int]] = []
    input_ids: dict[str, str] = {}
    states: list[tuple[str, int]] = []
    state_ids: dict[str, str] = {}
    initialized: set[str] = set()
    bad: list[str] = []
    constraints: list[str] = []
    operands: dict[str, list[str]] = {}
    roots: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        fields = line.split(";", 1)[0].split()
        if len(fields) < 2:
            continue
        nid, op = fields[0], fields[1]
        if op == "sort":
            if len(fields) >= 4 and fields[2] == "bitvec":
                sorts[nid] = int(fields[3])
            else:
                sorts[nid] = None  # Arrays: no bit count.
        elif op in ("input", "state"):
            if len(fields) < 3 or sorts.get(fields[2]) is None:
                raise ModelError(f"{path.name}:{number}: {op} の幅が分かりません")
            width = sorts[fields[2]]
            assert width is not None
            name = fields[3] if len(fields) > 3 else ""
            (inputs if op == "input" else states).append((name, width))
            operands.setdefault(nid, [])
            if op == "state":
                state_ids[nid] = name
            else:
                input_ids[nid] = name
        elif op == "init":
            if len(fields) < 5:
                raise ModelError(f"{path.name}:{number}: init の形が想定と違います")
            initialized.add(fields[3])
            operands.setdefault(fields[3], []).append(fields[4])
        elif op == "next":
            if len(fields) < 5:
                raise ModelError(f"{path.name}:{number}: next の形が想定と違います")
            operands.setdefault(fields[3], []).append(fields[4])
        elif op in ("bad", "constraint"):
            name = fields[3] if len(fields) > 3 else ""
            (bad if op == "bad" else constraints).append(name)
            if op == "constraint" or not assumptions_only:
                roots.append(fields[2] if len(fields) > 2 else "")
        elif op in ("fair", "justice", "output"):
            raise ModelError(f"{path.name}:{number}: {op} は想定していません")
        elif op in VALUES:
            operands[nid] = []
        else:
            # A symbol may follow the operands; one that looks like a node only makes the cone larger.
            nodes = [f for f in fields[3:] if f.removeprefix("-").isdigit()]
            operands[nid] = nodes[:1] if op in ONE_OPERAND else nodes
    unknown = initialized - set(state_ids)
    if unknown:
        raise ModelError(f"{path.name}: init が状態でない節点 {sorted(unknown)} を指しています")
    uninitialized = tuple(name for nid, name in state_ids.items() if nid not in initialized)
    cone = _cone(roots, operands)
    # Every state counts as related when the model cannot be followed.
    related = {name for nid, name in state_ids.items() if cone is None or nid in cone}
    return Btor2Model(sum(w for _, w in inputs), sum(w for _, w in states), tuple(bad),
                      tuple(constraints), tuple(states), tuple(inputs), uninitialized,
                      tuple(name for name in uninitialized if name not in related),
                      tuple(name for nid, name in input_ids.items() if cone is not None and nid not in cone))


@dataclass(frozen=True)
class AigerHeader:
    inputs: int
    latches: int
    outputs: int
    ands: int
    bad: int
    constraints: int


def read_aiger_header(path: Path) -> AigerHeader:
    with open(path, "rb") as handle:
        line = handle.readline(256).decode("ascii", "replace").split()
    if len(line) < 6 or line[0] not in ("aig", "aag") or not all(f.isdigit() for f in line[1:]):
        raise ModelError(f"{path.name} は AIGER の見出しで始まりません")
    numbers = [int(f) for f in line[1:]] + [0, 0, 0, 0]
    _, i, l, o, a, b, c = numbers[:7]
    return AigerHeader(i, l, o, a, b, c)


def check_model_link(btor2: Btor2Model, aiger: AigerHeader) -> str | None:
    """The counts that the bit-blasted model must share with the Btor2 model; None when they do."""
    expected = {"入力のビット": (btor2.input_bits, aiger.inputs),
                "状態のビット": (btor2.state_bits, aiger.latches),
                "bad": (len(btor2.bad), aiger.bad),
                "制約": (len(btor2.constraints), aiger.constraints)}
    wrong = [f"{name} {want} と {got}" for name, (want, got) in expected.items() if want != got]
    if aiger.outputs:
        wrong.append(f"出力 {aiger.outputs}（0 のはず）")
    return "、".join(wrong) or None


@dataclass
class CheckResult:
    state: str  # VALID, INVALID or TIMEOUT
    detail: str
    steps: list[dict]


def check_invariant(tools: CheckTools, model: Path, certificate: Path, work: Path,
                    timeout_s: float) -> CheckResult:
    """Certifaiger, then every condition unsatisfiable by Kissat."""
    work.mkdir(parents=True)
    steps: list[dict] = []

    def call(name: str, *args: str) -> procs.Execution:
        n = len(steps)
        execution = procs.run([str(tools.paths[name]), *args], work, timeout_s,
                              work / f"{n:02d}-{name}.out.txt", work / f"{n:02d}-{name}.err.txt",
                              [name, *args])
        steps.append(execution.record())
        return execution

    run = call("certifaiger", os.path.relpath(model, work), os.path.relpath(certificate, work), "check.aig")
    if run.timed_out:
        return CheckResult(TIMEOUT, "Certifaiger が時間内に終わりませんでした", steps)
    if run.returncode != 0:
        return CheckResult(INVALID, f"Certifaiger が証明回路を受け付けません（終了値 {run.returncode}）", steps)
    run = call("aigsplit", "-n", "check.aig", "split_")
    if run.timed_out:
        return CheckResult(TIMEOUT, "aigsplit が時間内に終わりませんでした", steps)
    if run.returncode != 0:
        return CheckResult(INVALID, f"aigsplit が失敗しました（終了値 {run.returncode}）", steps)
    # With -n the parts are named after Certifaiger's conditions (Reset.aig, Closure.aig, ...).
    parts = sorted(p.name for p in work.iterdir() if p.suffix == ".aig" and p.name != "check.aig")
    if not parts:
        return CheckResult(INVALID, "Certifaiger の条件が1つもありません", steps)
    for part in parts:
        run = call("aigtocnf", part, part + ".cnf")
        if run.timed_out:
            return CheckResult(TIMEOUT, f"aigtocnf が {part} で時間内に終わりませんでした", steps)
        if run.returncode != 0:
            return CheckResult(INVALID, f"aigtocnf が {part} で失敗しました（終了値 {run.returncode}）", steps)
        run = call("kissat", "-q", "--unsat", part + ".cnf")
        if run.timed_out:
            return CheckResult(TIMEOUT, f"Kissat が条件 {part} を時間内に決めませんでした", steps)
        if run.returncode != SAT_UNSAT:
            return CheckResult(INVALID, f"条件 {part} が成り立ちません（Kissat の終了値 {run.returncode}）", steps)
    return CheckResult(VALID, f"Certifaiger の {len(parts)} 個の条件がすべて充足不能でした", steps)


def check_trace(tools: CheckTools, model: Path, trace: Path, work: Path, timeout_s: float) -> CheckResult:
    """aigsim must say that the trace reaches the model's bad output."""
    work.mkdir(parents=True)
    out, err = work / "00-aigsim.out.txt", work / "00-aigsim.err.txt"
    args = ["-w", "-2", os.path.relpath(model, work), os.path.relpath(trace, work)]
    run = procs.run([str(tools.paths["aigsim"]), *args], work, timeout_s, out, err, ["aigsim", *args])
    steps = [run.record()]
    if run.timed_out:
        return CheckResult(TIMEOUT, "aigsim が時間内に終わりませんでした", steps)
    text = out.read_text(encoding="utf-8", errors="replace") + err.read_text(encoding="utf-8", errors="replace")
    if run.returncode != 0 or not TRACE_CONFIRMED.search(text):
        return CheckResult(INVALID, "aigsim がトレースで bad に届くことを確かめられません", steps)
    return CheckResult(VALID, "aigsim がトレースで bad に届くことを確かめました", steps)
