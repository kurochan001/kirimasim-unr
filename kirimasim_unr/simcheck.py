"""A proven invariant against the states the four-valued simulation went through (spec PR-02).

A checked certificate of an unreachable cover holds an invariant: no state
that the two-valued model reaches under the assumptions makes its bad output
1. The simulation that the coverage came from (the baseline re-run, with a
waveform of the DUT) and the replays of other points' witnesses go through
states of the same DUT. Just before each rising edge of the clock, this
module reads the model's inputs and states from the waveform, by their Btor2
names in InFormal's bit order, and evaluates the model's constraints and the
certificate's bad output in three values (0, 1, X).

- VIOLATED: the bad output is 1 while every constraint so far was 1. The
  simulation reached a state the proof calls unreachable, so InFormal's model
  and kirimasim's reading of the DUT differ, or the names sit on the wrong bits.
- UNDETERMINED: the bad output or a constraint is X (a Z, an X, or a bit the
  waveform does not have). The two-valued invariant cannot judge that state.
- A constraint is 0: the simulation left what the assumptions allow, and the
  states after it are not checked (``left_scope``).

Nothing here shows a cover unreachable; it can only hold a candidate back.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import vcd
from .invariant import Aiger, Certificate

CONSISTENT = "CONSISTENT"
VIOLATED = "VIOLATED"
UNDETERMINED = "UNDETERMINED"
NOT_RUN = "NOT_RUN"
X_AFTER_RESET = "X_AFTER_RESET"
LISTED = 5  # Frames listed per wave and kind; the counts cover all of them.


@dataclass
class Wave:
    path: str               # Relative to the output, for the record.
    dump: vcd.Vcd
    scope: tuple[str, ...]  # The DUT instance in the dump.


def _and(a: str, b: str) -> str:
    if a == "0" or b == "0":
        return "0"
    return "1" if a == "1" and b == "1" else "x"


def _not(a: str) -> str:
    return {"0": "1", "1": "0"}.get(a, "x")


def _evaluate(aig: Aiger, literal: int, leaf, memo: dict[int, str]) -> str:
    """The value of literal in three values; leaf(var) gives inputs and latches. No recursion."""
    stack, entered = [literal & ~1], set()
    while stack:
        var = stack[-1]
        if var in memo:
            stack.pop()
            continue
        if var == 0:
            memo[0] = "0"
        elif var in aig.ands:
            left, right = aig.ands[var]
            waiting = [x & ~1 for x in (left, right) if x & ~1 not in memo]
            if waiting and var not in entered:
                entered.add(var)
                stack.extend(waiting)
                continue
            # A cycle (not AIGER) leaves a child unknown; it counts as X.
            values = [memo.get(x & ~1, "x") for x in (left, right)]
            values = [_not(v) if x & 1 else v for v, x in zip(values, (left, right))]
            memo[var] = _and(*values)
        else:
            memo[var] = leaf(var)
        stack.pop()
    value = memo[literal & ~1]
    return _not(value) if literal & 1 else value


def _support(aig: Aiger, literals: list[int]) -> set[int]:
    """The inputs and latches that literals depend on."""
    seen: set[int] = set()
    leaves: set[int] = set()
    stack = [lit & ~1 for lit in literals]
    while stack:
        var = stack.pop()
        if var in seen or var == 0:
            continue
        seen.add(var)
        if var in aig.ands:
            stack += [x & ~1 for x in aig.ands[var]]
        else:
            leaves.add(var)
    return leaves


def _edges(dump: vcd.Vcd, code: str) -> list[int]:
    """Times of the rising edges as SystemVerilog counts them: 0 to 1, X or Z, and X or Z to 1."""
    edges = []
    previous = None
    for time, value in zip(dump.times.get(code, []), dump.values.get(code, [])):
        if previous is not None and ((previous == "0" and value != "0") or (previous in "xz" and value == "1")):
            edges.append(time)
        previous = value
    return edges


class _Reader:
    """Bits of the DUT's variables just before a time, by Btor2 name and bit."""

    def __init__(self, wave: Wave, widths: dict[str, int]) -> None:
        self.wave = wave
        self.widths = widths
        self.vars: dict[str, vcd.Var | None] = {}
        self.missing: set[str] = set()

    def var(self, name: str) -> vcd.Var | None:
        if name not in self.vars:
            parts = name.split(".")
            scope = (*self.wave.scope, *parts[:-1])
            found = [v for v in self.wave.dump.scope_vars(scope) if v.name == parts[-1]]
            var = found[0] if found else None
            descending = var is not None and (not var.range or _descending(var.range))
            if var is None or var.width != self.widths.get(name) or not descending:
                var = None
                self.missing.add(name)
            self.vars[name] = var
        return self.vars[name]

    def bit(self, name: str, bit: int, time: int) -> str:
        var = self.var(name)
        if var is None:
            return "x"
        value = self.wave.dump.value_before(var.code, time)
        if value is None:
            return "x"
        char = value[var.width - 1 - bit]
        return char if char in "01" else "x"


def _descending(bit_range: str) -> bool:
    left, _, right = bit_range.strip("[]").partition(":")
    try:
        return int(left) >= int(right)
    except ValueError:
        return False


def check_wave(certificate: Certificate, wave: Wave, clock: str) -> dict[str, Any]:
    """The invariant at every rising edge of one waveform."""
    model, cert = certificate.model, certificate.cert
    record: dict[str, Any] = {"wave": wave.path, "edges": 0, "checked": 0, "violations": [], "undetermined": []}
    clock_vars = [v for v in wave.dump.scope_vars(wave.scope) if v.name == clock and v.width == 1]
    if not clock_vars:
        record["state"] = NOT_RUN
        record["detail"] = f"波形の {'.'.join(wave.scope)} にクロック {clock} がありません"
        return record
    edges = _edges(wave.dump, clock_vars[0].code)
    record["edges"] = len(edges)
    reader = _Reader(wave, certificate.widths)
    cert_leaves = _support(cert, [cert.bad[0]])
    model_leaves = _support(model, [*model.constraints,
                                    *(lit for v in cert_leaves if (lit := certificate.links.get(v)) is not None)])
    violations: list[int] = []
    undetermined: list[int] = []
    certain = True
    for frame, time in enumerate(edges):
        sample = {var: reader.bit(*certificate.bits[var], time) if var in certificate.bits else "x"
                  for var in model_leaves}
        model_memo: dict[int, str] = {}
        cert_memo: dict[int, str] = {}

        def model_leaf(var: int) -> str:
            return sample.get(var, "x")

        def cert_leaf(var: int) -> str:
            link = certificate.links.get(var)
            return "x" if link is None else _evaluate(model, link, model_leaf, model_memo)

        constraints = [_evaluate(model, lit, model_leaf, model_memo) for lit in model.constraints]
        if "0" in constraints:
            record["left_scope"] = frame
            break
        if "x" in constraints:
            certain = False
        record["checked"] = frame + 1
        bad = _evaluate(cert, cert.bad[0], cert_leaf, cert_memo)
        if bad == "1" and certain:
            violations.append(frame)
        elif bad != "0":
            undetermined.append(frame)
    record["violations"] = violations[:LISTED]
    record["undetermined"] = undetermined[:LISTED]
    record["counts"] = {"violations": len(violations), "undetermined": len(undetermined)}
    if reader.missing:
        record["missing"] = sorted(reader.missing)
    if violations:
        record["state"] = VIOLATED
    elif undetermined:
        record["state"] = UNDETERMINED
    elif record["checked"]:
        record["state"] = CONSISTENT
    else:
        record["state"] = NOT_RUN
        record["detail"] = ("最初のクロックで仮定の外に出たので照らしていません" if edges else
                            "クロックの立ち上がりがありません")
    return record


def check(certificate: Certificate, waves: list[Wave], clock: str) -> dict[str, Any]:
    """The invariant against every waveform; the worst state wins."""
    if not waves:
        return {"state": NOT_RUN, "waves": [], "detail": "照らす波形がありません（基準再実行をしていない）"}
    records = [check_wave(certificate, wave, clock) for wave in waves]
    states = {r["state"] for r in records}
    state = next((s for s in (VIOLATED, UNDETERMINED, CONSISTENT) if s in states), NOT_RUN)
    return {"state": state, "waves": records}


def states_after_reset(wave: Wave | None, clock: str, states: list[str], widths: dict[str, int],
                       top: str) -> dict[str, Any]:
    """The model states without an initial value, at every clock after the reset took effect (spec PR-02).

    With a reset assumption, the two-valued model leaves a state free until the reset assigns it, and
    the four-valued simulation leaves it X. The reset took effect at the first rising edge where one of
    these states is no longer X; from there to the end of the test, a state that is X (or Z) just before
    a rising edge was not set by the reset, so X can travel through it where the proof cannot follow
    (X_AFTER_RESET), even if the test loads it later. So do a state not in the waveform and a state
    InFormal made itself (``informal_*``, for ``$past``): nothing shows what the simulation holds there.
    A wave with no clock edge, or no state ever set, cannot show the reset worked: also X_AFTER_RESET.
    """
    if wave is None:
        return {"state": NOT_RUN, "detail": "基準再実行の波形を読めません"}
    clock_vars = [v for v in wave.dump.scope_vars(wave.scope) if v.name == clock and v.width == 1]
    edges = _edges(wave.dump, clock_vars[0].code) if clock_vars else []
    if not edges:
        return {"state": NOT_RUN, "wave": wave.path,
                "detail": f"波形の {'.'.join(wave.scope)} にクロック {clock} の立ち上がりがありません"}
    internal = sorted(n for n in states if not n.startswith(top + ".") and n.startswith("informal_"))
    design = [n for n in states if n not in internal]
    short = {name: name[len(top) + 1:] if name.startswith(top + ".") else name for name in design}
    reader = _Reader(wave, {short[n]: widths.get(n, 0) for n in design})
    found = [n for n in design if reader.var(short[n]) is not None]
    missing = sorted(n for n in design if short[n] in reader.missing)

    def unknown(name: str, time: int) -> bool:
        return any(reader.bit(short[name], bit, time) == "x" for bit in range(widths.get(name, 0)))

    start = next((i for i, time in enumerate(edges) if any(not unknown(n, time) for n in found)), None)
    record: dict[str, Any] = {"wave": wave.path, "missing": missing, "internal": internal}
    if start is None:
        # Not one state was ever set: the test may have ended in the reset.
        record.update(state=X_AFTER_RESET, x=sorted(found), detail="どの状態もリセットで決まりませんでした")
        return record
    first_x = {}
    for name in found:
        time = next((t for t in edges[start:] if unknown(name, t)), None)
        if time is not None:
            first_x[name] = time
    record.update(state=X_AFTER_RESET if first_x or missing or internal else CONSISTENT,
                  reset_edge=edges[start], last_edge=edges[-1], x=sorted(first_x), first_x=first_x)
    return record


def load_wave(root: Path, relative: str, scope: tuple[str, ...]) -> Wave | None:
    """A waveform of the output, or None when it is missing or unreadable."""
    try:
        dump = vcd.parse((root / relative).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, vcd.VcdError):
        return None
    return Wave(relative, dump, scope)


__all__ = ["CONSISTENT", "NOT_RUN", "UNDETERMINED", "VIOLATED", "X_AFTER_RESET", "Wave", "check", "check_wave",
           "load_wave", "states_after_reset"]
