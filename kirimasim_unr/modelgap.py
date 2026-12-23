"""Where the elaborated DUT may behave in a way that the two-valued proof does not see (spec PR-02).

InFormal reads the RTL as equations over two-valued signals, one step per
clock. The simulator runs processes. With known values everywhere, the two
still differ when

- a combinational loop leaves X or an old value behind, although the
  equations have one solution (``assign a = b ^ b ^ en; assign b = a;``),
- a process is not run again when a signal it reads changes: the signal is
  not in its sensitivity list, or the process reads it before assigning it,
- an ``always @(...)`` waits for a change that need not come (two of them may
  wait for each other), so its outputs stay X from time zero,
- a clocked process writes with a blocking assignment what another clocked
  process reads: the order of the two decides the value,
- an initial value is taken from another signal,
- the action of an assertion writes a signal, which InFormal leaves out,
- ``/``, ``%`` or ``**`` makes X (a zero divisor).

The reader works on kirimasim's own elaboration, the interchange text of
``--dump-sir=1`` (SIR_SPEC section 9), so no SystemVerilog is parsed here.
Each process is run once with symbolic values: loops with constant bounds
are unrolled, both arms of an unknown condition are followed and merged,
and every written bit collects the bits it was computed from. Anything
the reader does not know is itself a gap: silence would mean "checked".

A finding never changes a verdict. It only keeps a point from becoming a
review candidate (unreachable.withhold).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Iterable, NamedTuple

from . import procs

EVIDENCE = "evidence/elaboration/"
DESIGN = "design.sir"
SOURCE = "dut.sv"
FILES = (SOURCE, DESIGN)  # What a candidate cites.
TIMEOUT_S = 120
CHECKED = "CHECKED"
UNAVAILABLE = "UNAVAILABLE"

STEP_LIMIT = 1_000_000  # Instructions run over the whole design, unrolled loops included.
FINE_BITS = 1 << 16  # A larger slot (a memory) counts as one piece.
SHOWN = 6  # Names in one message.
EXIT = -1

INTEGRAL = ("U2", "S2", "U4", "S4")
LEVEL = ("Cont", "Comb", "Latch", "CombAt")
# No effect on a design signal: coverage and X instrumentation, unique/priority reports, named blocks.
SILENT = ("code.hit", "code.expr", "cond.x", "report.defer", "report.cancel", "scope.enter", "scope.leave",
          "activation.enter", "activation.leave")
BITWISE = ("and", "or", "xor", "xnor", "not", "to2", "to4", "trunc", "zext")
PURE = BITWISE + ("add", "sub", "mul", "div", "mod", "pow", "neg", "lt", "le", "gt", "ge", "eq", "ne", "ceq", "cne",
                  "weq", "wne", "match.mask", "lnot", "land", "lor", "limp", "leqv", "truth", "rand", "rnand", "ror",
                  "rnor", "rxor", "rxnor", "shl", "shr", "ashr", "select", "bitsel", "partsel", "idxpartsel",
                  "concat", "repl", "sext")
SYSTEM_VALUES = ("$countbits", "$clog2", "$assert.site")
SYSTEM_TASKS = ("$assert.property", "$display", "$write", "$error", "$warning", "$info", "$fatal", "$finish", "$stop")


class Unreadable(Exception):
    """The dump, or one process of it, holds something this reader does not know."""


# --- the interchange text -------------------------------------------------------------------------------------------

TOKEN = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|([A-Za-z_$][\w.$]*)|(-?\d+)|([{}\[\]=;,]))', re.S)


def parse(text: str) -> dict[str, Any]:
    """The design record of ``sir 1 design{...}``: records as dicts (the tag under ""), lists, strings, integers."""
    tokens: list[tuple[int, str]] = []
    position, end = 0, len(text.rstrip())
    while position < end:
        match = TOKEN.match(text, position)
        if match is None:
            raise Unreadable(f"{position} 文字目を読めません")
        tokens.append((match.lastindex or 0, match.group(match.lastindex or 0)))
        position = match.end()
    index = 0

    def take(expected: str | None = None) -> tuple[int, str]:
        nonlocal index
        if index >= len(tokens):
            raise Unreadable("途中で終わっています")
        token = tokens[index]
        if expected is not None and token != (4, expected):
            raise Unreadable(f"{expected!r} があるはずの所に {token[1]!r} があります")
        index += 1
        return token

    def value() -> Any:
        kind, word = take()
        if kind == 1:
            return word
        if kind == 3:
            return int(word)
        if kind == 2:
            if index >= len(tokens) or tokens[index] != (4, "{"):
                return word
            take("{")
            record: dict[str, Any] = {"": word}
            while tokens[index:index + 1] != [(4, "}")]:
                _, key = take()
                take("=")
                record[key] = value()
                take(";")
            take("}")
            return record
        if word != "[":
            raise Unreadable(f"値があるはずの所に {word!r} があります")
        items = []
        while tokens[index:index + 1] != [(4, "]")]:
            items.append(value())
            if tokens[index:index + 1] != [(4, "]")]:
                take(",")
        take("]")
        return items

    if tokens[:2] != [(2, "sir"), (3, "1")]:
        raise Unreadable("sir 1 の形式ではありません")
    index = 2
    design = value()
    if index != len(tokens) or not isinstance(design, dict) or design[""] != "design":
        raise Unreadable("design のレコードではありません")
    return design


# --- symbolic values ------------------------------------------------------------------------------------------------

Bits = dict  # slot index -> bit mask; never changed in place.


def _join(*parts: Bits) -> Bits:
    result: Bits = {}
    for part in parts:
        for slot, mask in part.items():
            result[slot] = result.get(slot, 0) | mask
    return result


def _mask(lo: int, width: int) -> int:
    return ((1 << width) - 1) << lo


class Seg(NamedTuple):
    """Bits [lo, lo + width) of a value, and the outside bits they were computed from.

    ``links`` are positional (bit i comes from bit base + i of a slot), ``deps`` are not. ``held``: on some
    path the bits were not written and keep their old value. ``tag`` tells one assignment from another.
    """
    lo: int
    width: int
    deps: Bits
    links: tuple[tuple[int, int], ...] = ()
    held: bool = False
    tag: int = 0


class Value(NamedTuple):
    kind: str
    width: int
    const: int | None = None
    segs: tuple[Seg, ...] = ()


def _slice(segs: Iterable[Seg], lo: int, width: int, to: int = 0) -> tuple[Seg, ...]:
    """The part [lo, lo + width) of ``segs``, moved so that it starts at ``to``."""
    result = []
    for seg in segs:
        start, end = max(lo, seg.lo), min(lo + width, seg.lo + seg.width)
        if start < end:
            result.append(seg._replace(lo=start - lo + to, width=end - start,
                                       links=tuple((slot, base + start - seg.lo) for slot, base in seg.links)))
    return tuple(result)


def _sources(segs: Iterable[Seg]) -> Bits:
    result: Bits = {}
    for seg in segs:
        for slot, mask in seg.deps.items():
            result[slot] = result.get(slot, 0) | mask
        for slot, base in seg.links:
            result[slot] = result.get(slot, 0) | _mask(base, seg.width)
    return result


def _pieces(groups: list[tuple[Seg, ...]]) -> Iterable[tuple[int, int, list[Seg | None]]]:
    """Cut the groups at every boundary: (lo, width, the piece of each group or None)."""
    cuts = sorted({edge for group in groups for seg in group for edge in (seg.lo, seg.lo + seg.width)})
    for lo, end in zip(cuts, cuts[1:]):
        found = [next(iter(_slice(group, lo, end - lo, lo)), None) for group in groups]
        if any(found):
            yield lo, end - lo, found


def _overlay(groups: list[tuple[Seg, ...]], extra: Bits, width: int) -> tuple[Seg, ...]:
    """Bit by bit, everything that the groups were computed from, plus ``extra`` on all ``width`` bits."""
    if extra:
        groups = [*groups, (Seg(0, width, extra),)]
    return tuple(Seg(lo, size, _join(*(s.deps for s in found if s)),
                     tuple(dict.fromkeys(link for s in found if s for link in s.links)))
                 for lo, size, found in _pieces(groups))


def _signed(value: Value) -> int:
    assert value.const is not None
    return value.const - (1 << value.width) if value.kind[0] == "S" and value.const >> (value.width - 1) & 1 \
        else value.const


def _fold(op: str, width: int, args: list[Value]) -> int | None:
    """The constant result, for the operators of loop counters, indexes and their bounds."""
    if not args or any(a.const is None for a in args):
        return None
    a = _signed(args[0])
    b = _signed(args[1]) if len(args) > 1 else 0
    results = {
        "add": lambda: a + b, "sub": lambda: a - b, "mul": lambda: a * b, "neg": lambda: -a, "not": lambda: ~a,
        "and": lambda: a & b, "or": lambda: a | b, "xor": lambda: a ^ b, "xnor": lambda: ~(a ^ b),
        "lt": lambda: a < b, "le": lambda: a <= b, "gt": lambda: a > b, "ge": lambda: a >= b,
        "eq": lambda: a == b, "ne": lambda: a != b, "ceq": lambda: a == b, "cne": lambda: a != b,
        "lnot": lambda: not a, "truth": lambda: bool(a), "land": lambda: bool(a and b), "lor": lambda: bool(a or b),
        "zext": lambda: args[0].const, "sext": lambda: a, "trunc": lambda: a, "to2": lambda: a, "to4": lambda: a,
        "shl": lambda: a << (args[1].const or 0) if (args[1].const or 0) <= width else 0,
        "bitsel": lambda: a >> b if 0 <= b < args[0].width else None,
        "partsel": lambda: a >> b if 0 <= b < args[0].width else None,
    }
    if op not in results:
        return None
    if op == "sext":
        a = args[0].const - (1 << args[0].width) if args[0].const >> (args[0].width - 1) & 1 else args[0].const
    result = results[op]()
    return None if result is None else int(result) & _mask(0, width)


# --- running one process --------------------------------------------------------------------------------------------

@dataclass
class State:
    slots: dict[int, tuple[Seg, ...]] = field(default_factory=dict)  # What this process has written, by slot.
    later: dict[int, tuple[Seg, ...]] = field(default_factory=dict)  # The same for ``<=``, which it cannot read back.
    frames: dict[int, Value] = field(default_factory=dict)  # The local variables, by number.
    locals: list[dict[str, Any]] = field(default_factory=list)  # Their declarations.

    def copy(self) -> State:
        return State(dict(self.slots), dict(self.later), dict(self.frames), self.locals)


@dataclass
class Summary:
    name: str
    kind: str
    line: int
    clocked: bool = False
    writes: dict[int, tuple[Seg, ...]] = field(default_factory=dict)  # Blocking assignments.
    later: dict[int, tuple[Seg, ...]] = field(default_factory=dict)  # Nonblocking ones, unless clocked.
    reads: Bits = field(default_factory=dict)  # Outside bits that decide anything the process does.
    makes_x: list[tuple[str, int]] = field(default_factory=list)  # (operator, line)
    actions: set[int] = field(default_factory=set)  # Slots that the action of an assertion writes.

    @property
    def shown(self) -> str:
        return f"{self.name}（{self.line} 行目）"

    @property
    def own(self) -> Bits:
        """Every bit it writes."""
        return _join(*({slot: _written(segs)} for part in (self.writes, self.later) for slot, segs in part.items()))


def _exits(blocks: list[dict[str, Any]]) -> list[int | None]:
    """For each block, the first block that every way out of it passes (its immediate post-dominator)."""
    following = []
    for block in blocks:
        last = block["instrs"][-1] if block["instrs"] else {"op": None, "operands": []}
        targets = [o["id"] for o in last["operands"] if isinstance(o, dict) and o[""] == "block"]
        following.append(targets if last["op"] in ("br", "br.if") else [len(blocks)])
    count = len(blocks)
    after = [(1 << (count + 1)) - 1] * count + [1 << count]
    changed = True
    while changed:
        changed = False
        for index in reversed(range(count)):
            common = -1
            for target in following[index]:
                common &= after[target]
            common |= 1 << index
            if common != after[index]:
                after[index], changed = common, True
    result: list[int | None] = []
    for index in range(count):
        rest = after[index] & ~(1 << index)
        best = max((i for i in range(count + 1) if rest >> i & 1), key=lambda i: after[i].bit_count(), default=None)
        result.append(EXIT if best == count else best)
    return result


class Reader:
    def __init__(self, design: dict[str, Any]):
        self.design = design
        self.slots = design["slots"]
        self.bodies: dict[int, tuple[list[dict[str, Any]], list[int | None]]] = {}
        self.steps = 0
        self.tags = 0
        self.summary = Summary("", "", 0)
        self.sizes = []
        for slot in self.slots:
            size = slot["type"]["width"]
            for dim in slot["dims"]:
                size *= abs(dim["left"] - dim["right"]) + 1 if isinstance(dim["left"], int) else 0
            self.sizes.append(size)

    # Places in slots ---------------------------------------------------------------------------------------------

    def coarse(self, slot: int) -> bool:
        return self.sizes[slot] > FINE_BITS or self.summary.kind in ("Initial", "StaticInit")

    def places(self, place: dict[str, Any], slot: int, element: int | None = None) -> list[tuple[int, int]]:
        """The (lo, width) runs of a slot range, with the elements of an array one after the other."""
        record = self.slots[slot]
        if record["viewOf"] != "none" or record["type"]["kind"] not in INTEGRAL or self.sizes[slot] <= 0:
            raise Unreadable(f"信号 {record['name']} の種類に対応していません")
        if self.coarse(slot):
            return [(0, 1)]
        each = record["type"]["width"]
        lsb, width = place["lsb"], place["width"] or each
        first, count = place["firstElem"], place["numElems"] or self.sizes[slot] // each
        if element is not None:
            first, count = element, 1
        if width == each:
            return [(first * each, count * each)]
        return [((first + i) * each + lsb, width) for i in range(count)]

    def mask(self, place: dict[str, Any], slot: int) -> int:
        result = 0
        for lo, width in self.places(place, slot):
            result |= _mask(lo, width)
        return result

    def element(self, slot: int, indexes: list[Value]) -> int | None:
        """The element that constant indexes choose; None when it is not known (or is outside)."""
        result = 0
        for dim, index in zip(self.slots[slot]["dims"], indexes, strict=True):
            if index.const is None:
                return None
            left, right = dim["left"], dim["right"]
            offset = _signed(index) - left if left <= right else left - _signed(index)
            if not 0 <= offset <= abs(left - right):
                return None
            result = result * (abs(left - right) + 1) + offset
        return result

    def load(self, state: State, slot: int, runs: list[tuple[int, int]], kind: str, width: int) -> Value:
        written = state.slots.get(slot, ())
        if self.coarse(slot):
            deps = _join({slot: 1} if not written or written[0].held else {}, _sources(written))
            return Value(kind, width, None, (Seg(0, width, deps),))
        segs: list[Seg] = []
        at = 0
        for lo, size in runs:
            inside = _slice(written, lo, size, at)
            covered = 0
            for seg in inside:
                link = ((slot, lo + seg.lo - at),) if seg.held else ()
                segs.append(Seg(seg.lo, seg.width, seg.deps, seg.links + link))
                covered |= _mask(seg.lo - at, seg.width)
            segs += [Seg(at + start, length, {}, ((slot, lo + start),))
                     for start, length in _runs(~covered & _mask(0, size))]
            at += size
        return Value(kind, width, None, tuple(sorted(segs, key=lambda s: s.lo)))

    def store(self, slots: dict[int, tuple[Seg, ...]], slot: int, runs: list[tuple[int, int]],
              value: tuple[Seg, ...], sure: bool = True, extra: Bits = {}) -> None:
        """Write ``value`` over ``runs`` in ``slots``. Unless ``sure``, the store may miss any of the bits."""
        self.tags += 1
        self.use(_sources(value), extra)
        written = slots.get(slot, ())
        if self.coarse(slot):
            deps = _join(_sources(value), extra, _sources(written))
            slots[slot] = (Seg(0, 1, deps, (), not sure and (not written or written[0].held), self.tags),)
            return
        at = 0
        for lo, size in runs:
            if sure:
                new = [Seg(p, w, _join(*(s.deps for s in found if s)), tuple(k for s in found if s for k in s.links))
                       for p, w, found in _pieces([(Seg(lo, size, extra),), _slice(value, at, size, lo)])]
            else:
                blob = Seg(lo, size, _join(_sources(value), extra))
                new = [Seg(p, w, _join(*(s.deps for s in found if s)), tuple(k for s in found if s for k in s.links),
                           found[1] is None or found[1].held)
                       for p, w, found in _pieces([(blob,), _slice(written, lo, size, lo)])]
            outside = _slice(written, 0, lo) + _slice(written, lo + size, self.sizes[slot], lo + size)
            written = tuple(sorted([*outside, *(s._replace(tag=self.tags) for s in new)], key=lambda s: s.lo))
            at += size
        slots[slot] = written

    def use(self, *parts: Bits) -> None:
        self.summary.reads = _join(self.summary.reads, *parts)

    # Merging the two arms of a condition ---------------------------------------------------------------------------

    def merge_values(self, a: Value | None, b: Value | None, control: Bits) -> Value:
        if a is b and a is not None:
            return a
        known = a or b
        assert known is not None
        const = known.const if a and b and a.const == b.const else None
        return Value(known.kind, known.width, const,
                     _overlay([v.segs for v in (a, b) if v], control, known.width))

    def merge(self, a: State, b: State, control: Bits) -> State:
        result = State(locals=a.locals)
        for frame in a.frames.keys() | b.frames.keys():
            result.frames[frame] = self.merge_values(a.frames.get(frame), b.frames.get(frame), control)
        result.slots = self.merge_slots(a.slots, b.slots, control)
        result.later = self.merge_slots(a.later, b.later, control)
        return result

    def merge_slots(self, a: dict[int, tuple[Seg, ...]], b: dict[int, tuple[Seg, ...]],
                    control: Bits) -> dict[int, tuple[Seg, ...]]:
        result = {}
        for slot in a.keys() | b.keys():
            one, two = a.get(slot, ()), b.get(slot, ())
            if one is two:
                result[slot] = one
                continue
            self.tags += 1
            merged = []
            for lo, size, (x, y) in _pieces([one, two]):
                if x and y and x.tag == y.tag:
                    merged.append(x)
                    continue
                found = [s for s in (x, y) if s]
                merged.append(Seg(lo, size, _join(control, *(s.deps for s in found)),
                                  tuple(dict.fromkeys(k for s in found for k in s.links)),
                                  len(found) < 2 or any(s.held for s in found), self.tags))
            result[slot] = tuple(merged)
        return result

    # Running --------------------------------------------------------------------------------------------------------

    def value(self, operand: Any, temps: dict[int, Value]) -> Value:
        if isinstance(operand, dict) and operand[""] == "temp":
            return temps[operand["id"]]
        if isinstance(operand, dict) and operand[""] == "const":
            record = self.design["constants"][operand["id"]]
            kind = record["type"]["kind"]
            if kind not in INTEGRAL:
                raise Unreadable(f"{kind} 型の定数に対応していません")
            words = lambda name: sum(word << 64 * i for i, word in enumerate(record[name]))
            return Value(kind, record["type"]["width"], None if words("bWords") else words("aWords"))
        raise Unreadable(f"被演算子 {operand[''] if isinstance(operand, dict) else operand} に対応していません")

    def body(self, key: int, owner: dict[str, Any]) -> tuple[list[dict[str, Any]], list[int | None]]:
        if key not in self.bodies:
            self.bodies[key] = (owner["blocks"], _exits(owner["blocks"]))
        return self.bodies[key]

    def run(self, body: tuple[list[dict[str, Any]], list[int | None]], block: int, args: list[Value], stop: int | None,
            state: State, temps: dict[int, Value]) -> list[Value]:
        """Run from ``block`` until ``stop``; the values passed to it (or returned, at the exit)."""
        blocks, exits = body
        while block != stop:
            if block == EXIT or stop is None:
                raise Unreadable("終わらない繰り返しがあります")
            for param, arg in zip(blocks[block]["params"], args, strict=True):
                temps[param["temp"]] = arg
            *instrs, last = blocks[block]["instrs"]
            for instr in instrs:
                self.step(instr, state, temps)
            operands = last["operands"]
            if last["op"] == "ret":
                block, args = EXIT, [self.value(o, temps) for o in operands]
            elif last["op"] == "br":
                block, args = operands[0]["id"], [self.value(o, temps) for o in operands[1:]]
            elif last["op"] == "br.if":
                condition, first = self.value(operands[0], temps), operands[1]
                split = 2 + first["count"]
                ways = [(first["id"], operands[2:split]), (operands[split]["id"], operands[split + 1:])]
                ways = [(target, [self.value(o, temps) for o in passed]) for target, passed in ways]
                if condition.const is not None:
                    block, args = ways[0 if condition.const else 1]
                    continue
                control = _sources(condition.segs)
                self.use(control)
                join = exits[block]
                other = state.copy()
                # An arm may run the rest of an unrolled loop: its temporaries are not the other arm's.
                one = self.run(body, *ways[0], join, state, dict(temps))
                two = self.run(body, *ways[1], join, other, dict(temps))
                merged = self.merge(state, other, control)
                state.slots, state.later, state.frames = merged.slots, merged.later, merged.frames
                block, args = join, [self.merge_values(a, b, control) for a, b in zip(one, two, strict=True)]
            else:
                raise Unreadable(f"命令 {last['op']} に対応していません（{last['loc']['line']} 行目）")
        return args

    def step(self, instr: dict[str, Any], state: State, temps: dict[int, Value]) -> None:
        self.steps += 1
        if self.steps > STEP_LIMIT:
            raise Unreadable(f"命令が {STEP_LIMIT} を超えました")
        op, operands, line = instr["op"], instr["operands"], instr["loc"]["line"]
        kind, width = instr["type"]["kind"], instr["type"]["width"]
        first = operands[0] if operands else None
        place = first if isinstance(first, dict) and first[""] == "slot" else None
        result: Value | None = None
        if op in SILENT:
            return
        if op in PURE:
            values = [self.value(o, temps) for o in operands if not (op == "match.mask" and o[""] == "text")]
            result = self.pure(op, kind, width, values, line)
        elif op == "load" and place:
            result = self.load(state, place["id"], self.places(place, place["id"]), kind, width)
        elif op == "load.elem" and place:
            indexes = [self.value(o, temps) for o in operands[1:]]
            element = self.element(place["id"], indexes)
            result = self.load(state, place["id"], self.places(place, place["id"], element), kind, width)
            if element is None:
                result = self.blob(kind, width, _join(_sources(result.segs), *(_sources(i.segs) for i in indexes)))
        elif op in ("store", "store.elem", "store.bits") and place:
            self.assign(op, place, [self.value(o, temps) for o in operands[1:]], state.slots)
        elif op in ("nba", "nba.elem", "nba.bits") and place:
            values = [self.value(o, temps) for o in operands[1:]]
            if self.summary.clocked:  # An ordinary register: nothing here depends on when it is written.
                self.places(place, place["id"])
                self.use(*(_sources(v.segs) for v in values))
            else:
                self.assign(op.replace("nba", "store"), place, values, state.later)
        elif op == "fload":
            whole = self.local(state, first)
            result = whole if first["width"] == 0 else \
                Value(kind, width, None, _slice(whole.segs, first["lsb"], first["width"]))
        elif op == "fstore" and first["width"] == 0:
            state.frames[first["id"]] = self.value(operands[1], temps)
        elif op in ("fstore", "store.bits") and first[""] == "frame":
            self.assign_local(first, [self.value(o, temps) for o in operands[1:]], state)
        elif op == "call":
            result = self.call(operands, state, temps)
        elif op == "syscall" and first["text"] in (SYSTEM_TASKS if instr["result"] == "none" else SYSTEM_VALUES):
            values = [self.value(o, temps) for o in operands[1:] if isinstance(o, dict) and o[""] in ("temp", "const")]
            sources = _join(*(_sources(v.segs) for v in values))
            self.use(sources)
            result = self.blob(kind, width, sources)
            for o in operands[1:] if first["text"] == "$assert.property" else ():
                if isinstance(o, dict) and o[""] == "subroutine":
                    self.action(self.design["subroutines"][o["id"]], o["id"])
        else:
            name = first["text"] if op == "syscall" else op
            raise Unreadable(f"{name} に対応していません（{line} 行目）")
        if instr["result"] != "none":
            assert result is not None
            temps[instr["result"]] = result

    def blob(self, kind: str, width: int, deps: Bits) -> Value:
        return Value(kind, width, None, (Seg(0, width, deps),) if deps else ())

    def pure(self, op: str, kind: str, width: int, args: list[Value], line: int) -> Value:
        if op in ("div", "mod") and not args[1].const:
            self.summary.makes_x.append(("/" if op == "div" else "%", line))
        if op == "pow" and not (args[0].const or args[1].kind[0] == "U"
                                or args[1].const is not None and _signed(args[1]) >= 0):
            self.summary.makes_x.append(("**", line))
        const = _fold(op, width, args)
        position = args[1].const if len(args) > 1 else None
        segs: tuple[Seg, ...]
        if op in BITWISE:
            segs = _slice(_overlay([a.segs for a in args], {}, width), 0, width)
        elif op == "sext":
            sign = _sources(_slice(args[0].segs, args[0].width - 1, 1))
            segs = args[0].segs + ((Seg(args[0].width, width - args[0].width, sign),) if sign else ())
        elif op == "select":
            segs = _overlay([a.segs for a in args[1:]], _sources(args[0].segs), width)
        elif op in ("bitsel", "partsel") and position is not None and _signed(args[1]) >= 0:
            segs = _slice(args[0].segs, position, width)
        elif op == "shl" and position is not None:
            segs = _slice(args[0].segs, 0, width - position, position) if position < width else ()
        elif op == "concat":
            segs, at = (), 0
            for part in reversed(args):
                segs += _slice(part.segs, 0, part.width, at)
                at += part.width
        else:
            return self.blob(kind, width, _join(*(_sources(a.segs) for a in args)))._replace(const=const)
        return Value(kind, width, const, segs)

    def assign(self, op: str, place: dict[str, Any], values: list[Value],
               slots: dict[int, tuple[Seg, ...]]) -> None:
        slot, value = place["id"], values[-1]
        indexes = values[:len(self.slots[slot]["dims"])] if op != "store" else []
        extra = _join(*(_sources(v.segs) for v in values[:-1]))
        element = self.element(slot, indexes) if op == "store.elem" or indexes else None
        runs = self.places(place, slot, element)
        sure = not indexes or element is not None
        if op == "store.bits":
            position = values[-2]
            lo, size = runs[0]
            inside = position.const is not None and 0 <= _signed(position) <= size - value.width
            if inside and sure and len(runs) == 1:
                runs = [(lo + _signed(position), value.width)]
            else:
                sure = False
        if self.coarse(slot):
            sure = op == "store" and place["numElems"] == 0 and place["width"] == 0
        self.store(slots, slot, runs, value.segs, sure, extra)

    def local(self, state: State, operand: dict[str, Any]) -> Value:
        declared = state.locals[operand["id"]]
        if declared["dims"] or declared["type"]["kind"] not in INTEGRAL:
            raise Unreadable(f"変数 {declared['name']} の種類に対応していません")
        return state.frames.get(operand["id"], Value(declared["type"]["kind"], declared["type"]["width"]))

    def assign_local(self, operand: dict[str, Any], values: list[Value], state: State) -> None:
        """Write a part of a local variable: ``values`` is [value], or [position, value]."""
        old, value = self.local(state, operand), values[-1]
        lo, size = operand["lsb"], operand["width"] or old.width
        position = _signed(values[0]) if len(values) > 1 and values[0].const is not None else None
        if len(values) == 1 or position is not None and 0 <= position <= size - value.width:
            lo += position or 0
            end = lo + value.width
            segs = _slice(old.segs, 0, lo) + _slice(value.segs, 0, value.width, lo) \
                + _slice(old.segs, end, old.width - end, end)
        else:
            segs = _overlay([old.segs], _join(*(_sources(v.segs) for v in values)), old.width)
        state.frames[operand["id"]] = Value(old.kind, old.width, None, segs)

    def call(self, operands: list[Any], state: State, temps: dict[int, Value]) -> Value | None:
        number = operands[0]["id"]
        callee = self.design["subroutines"][number]
        inner = State(state.slots, state.later, {}, callee["frame"])
        whole = {"firstElem": 0, "numElems": 0, "lsb": 0, "width": 0}
        results = []
        for param, operand in zip(callee["params"], operands[1:], strict=True):
            if param["dir"] not in ("Input", "Output"):
                raise Unreadable(f"{callee['name']} の {param['dir']} の引数に対応していません")
            if param["dir"] == "Output":
                results.append((param, operand))
            elif param["slot"] != "none":
                self.store(inner.slots, param["slot"], self.places(whole, param["slot"]),
                           self.value(operand, temps).segs)
            else:
                inner.frames[param["frameVar"]] = self.value(operand, temps)
        returned = self.run(self.body(number, callee), 0, [], EXIT, inner, {})
        for param, operand in results:
            if param["slot"] != "none":
                size = self.sizes[param["slot"]]
                value = self.load(inner, param["slot"], [(0, size)], param["type"]["kind"], size)
            else:
                value = self.local(inner, {"id": param["frameVar"]})
            if operand[""] == "slot":
                self.store(inner.slots, operand["id"], self.places(operand, operand["id"]), value.segs)
            elif operand[""] == "frame":
                self.assign_local(operand, [value], state)
            else:
                raise Unreadable(f"{callee['name']} の出力の渡し先に対応していません")
        state.slots, state.later = inner.slots, inner.later
        return returned[0] if returned else None

    def action(self, routine: dict[str, Any], number: int) -> None:
        if routine["kind"] in ("Function", "Task"):  # The others only compute the conditions.
            inner = State(locals=routine["frame"])
            self.run(self.body(number, routine), 0, [], EXIT, inner, {})
            self.summary.actions |= inner.slots.keys() | inner.later.keys()

    def process(self, name: str, kind: str, line: int, key: int, owner: dict[str, Any],
                clocked: bool = False) -> Summary:
        self.summary = Summary(name, kind, line, clocked)
        state = State(locals=owner["frame"])
        try:
            returned = self.run(self.body(key, owner), 0, [], EXIT, state, {})
        except RecursionError:
            raise Unreadable("入れ子が深すぎます") from None
        self.use(*(_sources(v.segs) for v in returned))
        self.summary.writes, self.summary.later = state.slots, state.later
        return self.summary


def _runs(mask: int) -> Iterable[tuple[int, int]]:
    """The (start, length) of each run of ones."""
    at = 0
    while mask:
        skip = (mask & -mask).bit_length() - 1
        mask >>= skip
        length = (~mask & (mask + 1)).bit_length() - 1
        yield at + skip, length
        mask >>= length
        at += skip + length


# --- the findings ---------------------------------------------------------------------------------------------------

class Gap(NamedTuple):
    kind: str  # LOOP, STALE, NEVER_RUN, ORDER, INITIAL, ACTION, MAKES_X, UNREADABLE or UNAVAILABLE.
    message: str


def _shown(names: Iterable[str]) -> str:
    listed = list(dict.fromkeys(names))
    return "、".join(listed[:SHOWN]) + (f" など {len(listed)} 個" if len(listed) > SHOWN else "")


class Graph:
    """Which bits a combinational process computes from which: (slot, bit) -> (slot, bit)."""

    def __init__(self, levels: list[Summary]):
        self.segs: dict[int, list[Seg]] = {}
        for summary in levels:
            for slot, segs in [*summary.writes.items(), *summary.later.items()]:
                self.segs.setdefault(slot, []).extend(segs)
        self.next: dict[tuple, list[tuple]] = {}
        self.driven = {slot: _written(segs) for slot, segs in self.segs.items()}
        for slot, segs in self.segs.items():
            for number, seg in enumerate(segs):
                # One node stands for the bits a whole segment shares, or a wide adder would need width² edges.
                shared = ("shared", slot, number)
                self.next[shared] = [(s, bit) for s, mask in seg.deps.items()
                                     for start, length in _runs(mask & self.driven.get(s, 0))
                                     for bit in range(start, start + length)]
                for offset in range(seg.width):
                    self.next.setdefault((slot, seg.lo + offset), []).extend(
                        [shared, *((s, base + offset) for s, base in seg.links
                                   if self.driven.get(s, 0) >> (base + offset) & 1)])

    def loops(self) -> list[list[int]]:
        """The slots of each cycle (Tarjan's strongly connected components, without recursion)."""
        order: dict[tuple, int] = {}
        low: dict[tuple, int] = {}
        stack: list[tuple] = []
        waiting: set[tuple] = set()
        found = []
        for root in self.next:
            if root in order:
                continue
            work = [(root, iter(self.next[root]))]
            order[root] = low[root] = len(order)
            stack.append(root)
            waiting.add(root)
            while work:
                node, rest = work[-1]
                for target in rest:
                    if target not in order:
                        order[target] = low[target] = len(order)
                        stack.append(target)
                        waiting.add(target)
                        work.append((target, iter(self.next[target])))
                        break
                    if target in waiting:
                        low[node] = min(low[node], order[target])
                else:
                    work.pop()
                    if work:
                        low[work[-1][0]] = min(low[work[-1][0]], low[node])
                    if low[node] == order[node]:
                        members = []
                        while not members or members[-1] != node:
                            members.append(stack.pop())
                            waiting.discard(members[-1])
                        if len(members) > 1 or node in self.next[node]:
                            found.append(sorted({m[0] for m in members if m[0] != "shared"}))
        return found

    def behind(self, reads: Bits) -> Bits:
        """Every bit that ``reads`` are computed from through combinational processes."""
        todo = [(slot, bit) for slot, mask in reads.items()
                for start, length in _runs(mask & self.driven.get(slot, 0)) for bit in range(start, start + length)]
        seen = set(todo)
        result: Bits = {}
        while todo:
            node = todo.pop()
            if node[0] == "shared":
                for slot, mask in self.segs[node[1]][node[2]].deps.items():
                    result[slot] = result.get(slot, 0) | mask
            else:
                for seg in self.segs[node[0]]:
                    if seg.lo <= node[1] < seg.lo + seg.width:
                        for slot, base in seg.links:
                            result[slot] = result.get(slot, 0) | 1 << (base + node[1] - seg.lo)
            for target in self.next[node]:
                if target not in seen:
                    seen.add(target)
                    todo.append(target)
        return result


def _written(segs: Iterable[Seg]) -> int:
    result = 0
    for seg in segs:
        result |= _mask(seg.lo, seg.width)
    return result


def _asleep(levels: list[tuple[Summary, Bits]], four_state: set[int], initial: Bits, late: set[int]) -> list[Summary]:
    """The processes that may never run at time zero although an output of theirs has a value in the equations.

    ``levels``: each combinational process with the bits it waits for. ``initial``: the slots with a value
    before anything runs. ``late``: the slots that stay X until a clock edge.

    An ``always @(...)`` runs when a slot it waits for turns from X into a value, so follow the values from
    the inputs: a bit has one when its process runs and every bit it is computed from has one.
    """
    written = {slot for summary, _ in levels for part in (summary.writes, summary.later) for slot in part}
    known: Bits = {}
    readers: dict[int, list[int]] = {}
    for number, (summary, heard) in enumerate(levels):
        parts = [_sources(segs) for part in (summary.writes, summary.later) for segs in part.values()]
        for slot in _join(heard, *parts):
            readers.setdefault(slot, []).append(number)
            if slot not in written and slot not in late:
                known[slot] = -1  # An input, or a value from before time zero.
    awake = {number for number, (summary, _) in enumerate(levels) if summary.kind not in ("CombAt", "FfPlain")}
    todo = list(range(len(levels)))
    while todo:
        number = todo.pop()
        summary, heard = levels[number]
        # A slot with a value from the start need not change.
        if number not in awake and any(known.get(slot, 0) & mask and slot in four_state and slot not in initial
                                       for slot, mask in heard.items()):
            awake.add(number)
        if number not in awake:
            continue
        for slot, segs in [*summary.writes.items(), *summary.later.items()]:
            fresh = 0
            for seg in segs:
                if seg.held or any(mask & ~known.get(source, 0) for source, mask in seg.deps.items()):
                    continue
                bits = _mask(0, seg.width)
                for source, base in seg.links:
                    bits &= known.get(source, 0) >> base
                fresh |= bits << seg.lo
            if fresh & ~known.get(slot, 0):
                known[slot] = known.get(slot, 0) | fresh
                todo += readers.get(slot, ())
    # An output made only of bits that are X themselves is X in both views.
    return [summary for number, (summary, _) in enumerate(levels) if number not in awake and any(
        not (sources := {*seg.deps, *(source for source, _ in seg.links)})
        or any(source in initial or source not in four_state for source in sources)
        for part in (summary.writes, summary.later) for segs in part.values() for seg in segs)]


def gaps(design: dict[str, Any]) -> list[Gap]:
    """What the two-valued proof may miss; empty when the whole design was read and has none."""
    reader = Reader(design)
    names = [slot["name"] for slot in design["slots"]]
    found: list[Gap] = []

    def report(kind: str, message: str) -> None:
        found.append(Gap(kind, message))

    levels: list[Summary] = []
    clocked: list[Summary] = []
    waits: list[tuple[Summary, dict[str, Any]]] = []
    initial: Bits = {}  # Slots with a value before anything runs.
    moving: set[int] = set()  # Slots that something else than an initial value writes.
    begun: set[int] = set()  # Slots that an initial block writes.
    late: set[int] = set()  # Slots that a clocked process writes.
    everything: list[Summary] = []
    for number, process in enumerate(design["processes"]):
        kind, name, line = process["kind"], process["name"], process["loc"]["line"]
        if kind != "StaticInit":
            moving |= {place["slot"] for place in process["writes"]}
        if kind in ("Final", "Postponed"):
            continue
        try:
            edges = {trigger["edge"] for trigger in process["triggers"]}
            if any(t["guard"] != "none" or t["watch"] != "none" for t in process["triggers"]):
                raise Unreadable("イベントの式に対応していません")
            if kind not in (*LEVEL, "Ff", "FfPlain", "Initial", "StaticInit"):
                raise Unreadable(f"種類 {kind} に対応していません")
            if kind in ("Ff", "FfPlain") and (not edges or "Any" in edges and len(edges) > 1):
                raise Unreadable("イベントの組み合わせに対応していません")
            clock = kind in ("Ff", "FfPlain") and "Any" not in edges
            summary = reader.process(name, kind, line, -1 - number, process, clock)
            everything.append(summary)
            if kind in ("Initial", "StaticInit"):
                taken = [names[slot] for part in (summary.writes, summary.later) for slot, segs in part.items()
                         if _sources(segs)]
                if taken:
                    report("INITIAL", f"{_shown(taken)} の初期値が、ほかの信号の値で決まります。シミュレーションでは、"
                                      "その時点の X が入ることがあります")
                if summary.actions:
                    report("ACTION", f"{summary.shown}の動作文が {_shown(names[slot] for slot in summary.actions)} を"
                                     "書きます。証明のモデルは、アサーションの動作文を含みません")
                if kind == "Initial":
                    begun |= summary.writes.keys() | summary.later.keys()
                else:
                    initial = _join(initial, {slot: 1 for slot in summary.writes})
            elif clock:
                clocked.append(summary)
                late |= {place["slot"] for place in process["writes"]}
            else:
                levels.append(summary)
                waits.append((summary, process))
        except Unreadable as error:
            report("UNREADABLE", f"{name}（{line} 行目）を読み取れず、2値のモデルとの違いがないことを確かめられません"
                                 f"（{error}）")
    for number, routine in enumerate(design["subroutines"]):
        if routine["kind"] in ("Function", "Task"):
            continue  # Read where it is called.
        try:
            everything.append(reader.process(routine["name"], routine["kind"], routine["loc"]["line"], number, routine))
        except Unreadable as error:
            report("UNREADABLE", f"{routine['name']} を読み取れず、2値のモデルとの違いがないことを確かめられません"
                                 f"（{error}）")

    listening: list[tuple[Summary, Bits]] = []
    for summary, process in waits:
        heard: Bits = {}
        for trigger in process["triggers"]:
            slot = trigger["range"]["slot"]
            heard = _join(heard, {slot: reader.mask(trigger["range"], slot)})
        # While it runs, a procedure does not wait: it misses a change that it makes itself. An assign does not.
        own = {} if summary.kind == "Cont" else summary.own
        missed = [names[slot] for slot, mask in summary.reads.items()
                  if mask & (~heard.get(slot, 0) | own.get(slot, 0)) and (slot in moving or slot not in initial)]
        if missed:
            report("STALE", f"{summary.shown}は、{_shown(missed)} が変わっても再評価されません（感度リストにないか、"
                            "代入より先に読んでいます）。シミュレーションでは古い値が残ります")
        listening.append((summary, heard))
    four_state = {slot for slot, declared in enumerate(design["slots"]) if declared["type"]["kind"] in ("U4", "S4")}
    for summary in _asleep(listening, four_state, initial, late - begun - initial.keys()):
        report("NEVER_RUN", f"{summary.shown}は、待っている信号が変わるまで一度も実行されず、シミュレーションでは"
                            "出力が X のまま残ることがあります")
    graph = Graph(levels)
    for loop in graph.loops():
        report("LOOP", f"組み合わせループ（{_shown(names[slot] for slot in loop)}）があります。シミュレーションでは "
                       "X や古い値が残ることがあります")
    blocking = [summary for summary in clocked if summary.writes]
    for reading in clocked if blocking else ():
        # Its own assignment is no race: what others compute from it still has the old value when it reads.
        seen = _join(reading.reads, graph.behind(reading.reads))
        for writing in blocking:
            if writing is reading:
                continue
            shared = [names[slot] for slot, segs in writing.writes.items() if seen.get(slot, 0) & _written(segs)]
            if shared:
                report("ORDER", f"{writing.shown}がブロッキング代入で書く {_shown(shared)} を、{reading.shown}が"
                                "同じクロックで読みます。シミュレーションの値は、2つの実行順で決まります")
    for summary in everything:
        for op, line in dict.fromkeys(summary.makes_x):
            report("MAKES_X", f"{summary.name} の {op}（{line} 行目）は、既知の値から X を作ることがあります")
    return list(dict.fromkeys(found))


# --- the query ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Check:
    record: dict[str, Any]
    gaps: tuple[Gap, ...]


def check(simulator: Path, top: str, source: bytes, directory: Path) -> Check:
    """Elaborate the DUT alone in ``directory`` (kept as evidence) and look for the gaps."""
    (directory / SOURCE).write_bytes(source)
    args = ["--state=4", f"--top={top}", "--dump-sir=1", SOURCE]
    stdout = directory / DESIGN
    execution = procs.run([str(simulator), *args], directory, TIMEOUT_S, stdout, directory / "stderr.txt",
                          ["kirimasim", *args])
    problem = None
    found: list[Gap] = []
    if execution.timed_out:
        problem = f"{TIMEOUT_S} 秒で終わりませんでした"
    elif execution.returncode != 0:
        problem = f"終了値 {execution.returncode} でした"
    else:
        try:
            found = gaps(parse(stdout.read_text(encoding="utf-8", errors="surrogateescape")))
        except Unreadable as error:
            problem = f"出力を読めません（{error}）"
        except (KeyError, IndexError, TypeError, ValueError, AttributeError) as error:
            problem = f"出力の形が想定と違います（{type(error).__name__}: {error}）"
    if problem:
        found = [Gap("UNAVAILABLE", f"展開した設計（kirimasim --dump-sir=1）を調べられません: {problem}")]
    return Check({"status": UNAVAILABLE if problem else CHECKED, "query": execution.record(),
                  "gaps": [gap._asdict() for gap in found]}, tuple(found))
