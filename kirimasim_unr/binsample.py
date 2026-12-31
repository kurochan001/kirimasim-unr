"""Match a simple explicit sample in an elaborated testbench (SIR format 1).

The check covers a static constructor, a single call site in its initial
process and direct port connections. It compares predicates and
the order of the sample and the clock write. Separately recognize a
low-initialized clock with one high/low pulse around the active site.
Keep the waveform and real counter checks even for a successful match.
"""

from __future__ import annotations

from .errors import InputError
from .modelgap import Unreadable
from .plan import BinSearch
from .scan import Prepared

Term = tuple[str, int]
UNSUPPORTED = (Unreadable, KeyError, IndexError, TypeError, ValueError, AttributeError, StopIteration)


def _require(ok: bool) -> None:
    if not ok:
        raise Unreadable


def _position(x: dict) -> list[int]:
    return [x["loc"][k] for k in ("file", "line", "column")]


def _slot(arg: dict) -> int:
    _require(arg[""] == "slot" and not arg["width"] and not arg["numElems"])
    return arg["id"]


def _temp(arg: dict) -> int:
    _require(arg[""] == "temp")
    return arg["id"]


def _number(design: dict, arg: dict, width: int = 1) -> int:
    _require(arg[""] == "const")
    c = design["constants"][arg["id"]]
    _require(c["type"]["kind"] in ("U2", "U4") and c["type"]["width"] == width and not any(c["bWords"]))
    value, = c["aWords"]
    return value


def _ports(design: dict, instance: str, widths: dict[str, int]) -> dict[int, str]:
    """Bind the bench slots by actual direct port transfers, never by spelling alone."""
    ports = {}
    for p in design["processes"]:
        if p["kind"] != "Cont" or not p["name"].startswith(instance + ".$port."):
            continue
        block, = p["blocks"]
        load, store, ret = block["instrs"]
        _require((load["op"], store["op"], ret["op"]) == ("load", "store", "ret"))
        _require(load["result"] == _temp(store["operands"][1]))
        pair = [_slot(x["operands"][0]) for x in (load, store)]
        port = p["name"].removeprefix(instance + ".$port.")
        width = widths.get(port, 1)
        for index in pair:
            slot = design["slots"][index]
            _require(slot["type"]["kind"] == "U4" and slot["type"]["width"] == width and not slot["dims"])
        inner, = [i for i in pair if design["slots"][i]["name"] == instance + "." + port]
        outer, = [i for i in pair if i != inner]
        _require(outer not in ports)
        ports[outer] = port
    return ports


def _site(design: dict, instance: tuple[int, ...]) -> tuple[list, dict, dict]:
    kind, body, block, index, serial = instance
    _require(kind == serial == 0 and block == 0)
    proc = design["processes"][body]
    _require(proc["kind"] == "Initial")
    blocks = proc["blocks"]
    new = blocks[block]["instrs"][index]  # already checked by the constructor reader
    instructions = [x for b in blocks for x in b["instrs"]]
    save, = [x for x in instructions if x["op"] == "store"
             and x["operands"][1] == {"": "temp", "id": new["result"]}]
    slot = _slot(save["operands"][0])
    # No other association, including another write or a handle copy.
    uses = [x for x in instructions if any(a[""] == "slot" and a["id"] == slot for a in x["operands"])]
    load, = [x for x in uses if x["op"] == "load"]
    _require(len(uses) == 2)
    handle = {"": "temp", "id": load["result"]}
    active, = [b for b in blocks if b["instrs"] and b["instrs"][0] is load]
    sample, = [x for x in instructions if x["op"] == "syscall"
               and x["operands"][:2] == [{"": "text", "text": "$coverage.sample"}, handle]]
    return blocks, active, sample


def _inputs(design: dict, ports: dict[int, str], inputs: list) -> tuple[dict[int, Term], dict[int, Term]]:
    # A term denotes the value that makes a one-bit expression true.
    # Only invert four-state reads, never the two-state result of a match.
    signals: dict[int, Term] = {}
    words: dict[int, tuple[str, int]] = {}
    equal: dict[int, Term] = {}
    for x in inputs:
        width = x["type"]["width"]
        _require(x["type"]["kind"] == "U4" and 1 <= width <= 64)
        args, result = x["operands"], x["result"]
        if x["op"] == "load":
            name = ports[_slot(args[0])]
            words[result] = name, width
            if width == 1:
                signals[result] = name, 1
        elif x["op"] == "eq":
            # A full-width equality can be a guard. Its complement on
            # a vector cannot be represented by a single equality.
            _require(width == 1)
            word, constant = args if args[0][""] == "temp" else reversed(args)
            name, bits = words[_temp(word)]
            equal[result] = name, _number(design, constant, bits)
        else:
            _require(x["op"] == "lnot" and width == 1)
            name, bit = signals[_temp(args[0])]
            signals[result] = name, 1 - bit
    return signals, signals | equal


def _pulse(design: dict, blocks: list, entry: dict, path: set[int], high: int) -> dict:
    """Inspect the clock driver's pulse separately from the sampling predicates.

    An active or inactive sample rejoins at high. The clock must start
    low and have just these two stores, with positive delays before both.
    No path from outside can jump to a store or into the middle of a sample.
    """
    try:
        rise, delay = blocks[high]["instrs"]
        clock = _slot(rise["operands"][0])
        writers = [p for p in design["processes"] if any(w["slot"] == clock for w in p["writes"])]
        init, = [p for p in writers if p["kind"] == "StaticInit"]
        _require(len(writers) == 2 and any(p["blocks"] is blocks for p in writers))
        first, = init["blocks"]
        start, ret = first["instrs"]
        _require(start["op"] == "store" and _slot(start["operands"][0]) == clock and ret["op"] == "ret"
                 and _number(design, start["operands"][1]) == 0)
        _require(delay["op"] == "wait.delay")
        time, target = delay["operands"]
        high_ticks = _number(design, time, 64)
        low = target["id"]
        fall = blocks[low]["instrs"][0]
        _require(high_ticks > 0 and fall["op"] == "store" and _slot(fall["operands"][0]) == clock
                 and _number(design, fall["operands"][1]) == 0)

        begin, = [i for i, block in enumerate(blocks) if block is entry]
        region = path | {begin, high}
        _require(0 not in region and low != 0 and low not in region)
        before = []
        for index, block in enumerate(blocks):
            for x in block["instrs"]:
                for a in x["operands"]:
                    if a[""] == "slot" and a["id"] == clock:
                        _require(x is rise or x is fall)
                    if a[""] != "block":
                        continue
                    if a["id"] == begin:
                        before.append(x)
                    elif a["id"] in region:
                        _require(index in region)
                    elif a["id"] == low:
                        _require(x is delay)
        wait, = before
        _require(wait["op"] == "wait.delay")
        before_ticks = _number(design, wait["operands"][0], 64)
        _require(before_ticks > 0)
        return {"status": "CHECKED", "initial_low": _position(start), "before_ticks": before_ticks,
                "high_ticks": high_ticks, "low_write": _position(fall)}
    except UNSUPPORTED:
        return {"status": "UNAVAILABLE", "message": "初期値0と前後の待ち時間を持つ単一のクロック駆動を確認できません"}


def _read(design: dict, ports: dict[int, str], clock: str, instance: tuple[int, ...], items: list) -> tuple:
    blocks, entry, sample = _site(design, instance)
    load, *inputs, active, branch = entry["instrs"]
    _require(active["op"] == "syscall" and active["operands"] == [
        {"": "text", "text": "$coverage.active"}, {"": "temp", "id": load["result"]}])
    test, yes, no = branch["operands"]
    _require(branch["op"] == "br.if" and _temp(test) == active["result"])
    # Both the inactive and the sampled path must continue immediately
    # at the blocking assignment of a known 1 to the DUT clock's driver.
    write = blocks[no["id"]]["instrs"][0]
    _require(write["op"] == "store" and ports[_slot(write["operands"][0])] == clock
             and _number(design, write["operands"][1]) == 1)
    signals, tests = _inputs(design, ports, inputs)

    guards: dict[int, Term] = {}
    matches: dict[int, Term] = {}
    gated: dict[int, int] = {}

    def evaluate(x: dict) -> None:
        result, args = x["result"], x["operands"]
        _require(x["type"]["kind"] == "U2" and x["type"]["width"] == 1)
        if x["op"] == "to2":
            guards[result] = tests[_temp(args[0])]
        elif x["op"] == "ceq":
            name, bit = signals[_temp(args[0])]
            matches[result] = name, bit if _number(design, args[1]) else 1 - bit
        else:
            _require(x["op"] == "or" and _number(design, args[0]) == 0)
            matches[result] = matches[_temp(args[1])]

    # A guarded point is a diamond. Its false edge passes zeroes and
    # its true edge passes the matches to the same block parameters.
    current = yes["id"]
    visited = set()
    while True:
        _require(current not in visited)
        visited.add(current)
        code = blocks[current]["instrs"]
        if len(code) >= 2 and code[-2] is sample:
            for x in code[:-2]:
                evaluate(x)
            _require(code[-1]["op"] == "br" and code[-1]["operands"] == [no])
            break
        for x in code[:-1]:
            evaluate(x)
        _require(code[-1]["op"] == "br.if")
        guard, taken, join, *zeros = code[-1]["operands"]
        gate = _temp(guard)
        _require(gate in guards and all(_number(design, a) == 0 for a in zeros))
        _require(taken["id"] not in visited)
        visited.add(taken["id"])
        *body, end = blocks[taken["id"]]["instrs"]
        for x in body:
            evaluate(x)
        target, *values = end["operands"]
        _require(end["op"] == "br" and target == join and len(values) == len(zeros))
        current = join["id"]
        for param, value in zip(blocks[current]["params"], values, strict=True):
            matches[param["temp"]] = matches[_temp(value)]
            gated[param["temp"]] = gate

    args = iter(sample["operands"][2:])
    conditions = {}
    for i, item in enumerate(items):
        count = _number(design, next(args), 32)
        _require(count == (0 if item.points else item.bins))
        guard = next(args)
        gate = None
        if guard[""] == "const":
            _require(_number(design, guard) == 1)
        else:
            gate = _temp(guard)
            _require(not item.points and gate in guards)
        for j in range(count):
            match = _temp(next(args))
            _require(gated.get(match) == gate)
            terms = [matches[match]] if gate is None else [guards[gate], matches[match]]
            condition = dict(terms)
            _require(all(condition[k] == v for k, v in terms))
            conditions[i, j] = condition
    _require(next(args, None) is None)
    pulse = _pulse(design, blocks, entry, visited, no["id"])
    return conditions, _position(sample), _position(write), pulse


def check(design: dict, prep: Prepared, spec: BinSearch, groups: dict) -> dict:
    try:
        instance, = groups
        widths = {i.name: i.width for i in prep.plan.inputs}
        ports = _ports(design, prep.plan.instance, widths)
        predicates, sample, write, pulse = _read(design, ports, prep.plan.clock, instance, groups[instance])
        rows = {p.target.id: p.bin_row for p in prep.points if p.bin_row}
        conditions = {}
        for key, terms in spec.conditions.items():
            ref = rows[key].ref
            _require(ref.instance == instance and all(name in ports.values() for name, _ in terms))
            conditions[key] = predicates[ref.point, ref.index]
    except UNSUPPORTED:
        return {"status": "UNAVAILABLE", "message": "直結ポートの採取条件と、単一の採取箇所の直後のクロック代入を確認できません"}
    for key, condition in conditions.items():
        if condition != dict(spec.conditions[key]):
            raise InputError(prep.plan.display, f"bin_search.conditions.{key}",
                             f"展開した採取条件 {condition} と一致しません")
    return {"status": "CHECKED", "conditions": conditions, "sample": sample, "clock_write": write, "pulse": pulse}
