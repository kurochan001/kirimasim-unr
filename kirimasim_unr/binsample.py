"""Match a simple explicit sample in an elaborated testbench (SIR format 1).

The check covers a static constructor and direct port connections in its
initial process. Recognize one direct call, or inspect the two paths of
an if before the clock write. Only compare a predicate across alternatives
when both paths call sample with the same predicate. Separately recognize
a low-initialized clock with one high/low pulse around the active site.
Several distinct handles may each receive one call in an uninterrupted
sequence, around a single branch, or under successive independent guards.
Resolve them by construction site and flow.
For multiple calls on the same handle, require matching predicates, a fixed
set of contributing sites and a counter for each call and clock write.
Keep the waveform and real counter checks even for a successful match.
"""

from __future__ import annotations

from .errors import InputError
from .modelgap import Unreadable
from .plan import BinSearch
from .scan import Prepared

Term = tuple[str, int]
UNSUPPORTED = (Unreadable, KeyError, IndexError, TypeError, ValueError, AttributeError, StopIteration)


def _require(ok: bool, message: str = "") -> None:
    if not ok:
        raise Unreadable(message)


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


def _sites(design: dict, instance: tuple[int, ...], *, multiple: bool = False) -> tuple[list, dict[int, dict]]:
    kind, body, block, index, serial = instance
    _require(kind == serial == 0 and block == 0)
    proc = design["processes"][body]
    _require(proc["kind"] == "Initial")
    blocks = proc["blocks"]
    new = blocks[block]["instrs"][index]  # already checked by the constructor reader
    # Only after resolving the construction site in the original instruction
    # stream may we ignore passive counters for the control-flow checks.
    if design.get("codeKinds"):
        blocks = [dict(b, instrs=[x for x in b["instrs"] if x["op"] != "code.hit"]) for b in blocks]
    instructions = [x for b in blocks for x in b["instrs"]]
    save, = [x for x in instructions if x["op"] == "store"
             and x["operands"][1] == {"": "temp", "id": new["result"]}]
    slot = _slot(save["operands"][0])
    # No other association, including another write or a handle copy.
    uses = [x for p in design["processes"] for b in p["blocks"] for x in b["instrs"]
            if any(a[""] == "slot" and a["id"] == slot for a in x["operands"])]
    loads = [x for x in uses if x["op"] == "load"]
    _require(bool(loads) and (multiple or len(loads) <= 2) and len(uses) == len(loads) + 1)
    sites = {}
    for load in loads:
        handle = {"": "temp", "id": load["result"]}
        entry, = [i for i, b in enumerate(blocks) if b["instrs"] and b["instrs"][0] is load]
        sample, = [x for x in instructions if x["op"] == "syscall"
                   and x["operands"][:2] == [{"": "text", "text": "$coverage.sample"}, handle]]
        _require(sum(handle in x["operands"] for x in instructions) == 2)  # active and sample only
        sites[entry] = sample
    return blocks, sites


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


def _pulse(design: dict, owner: dict, blocks: list, entry: dict, path: set[int], high: int) -> dict:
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
        _require(len(writers) == 2 and any(p is owner for p in writers))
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


def _call(design: dict, ports: dict[int, str], blocks: list, entry: int, sample: dict, items: list) -> tuple:
    """Read one call's guarded matches and the join of its active and inactive paths."""
    load, *inputs, active, branch = blocks[entry]["instrs"]
    _require(active["op"] == "syscall" and active["operands"] == [
        {"": "text", "text": "$coverage.active"}, {"": "temp", "id": load["result"]}])
    test, yes, no = branch["operands"]
    _require(branch["op"] == "br.if" and _temp(test) == active["result"])
    _require(yes[""] == no[""] == "block")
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
    visited = {entry}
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
    return conditions, visited, no["id"]


def _jump(blocks: list, index: int) -> int:
    """A branch with no intervening signal change, wait or second sample."""
    branch, = blocks[index]["instrs"]
    target, = branch["operands"]
    _require(branch["op"] == "br" and target[""] == "block" and not target["count"])
    return target["id"]


def _branch(design: dict, ports: dict[int, str], block: dict) -> tuple[dict, int, int]:
    *inputs, branch = block["instrs"]
    test, yes, no = branch["operands"]
    _require(branch["op"] == "br.if" and yes[""] == no[""] == "block" and yes["id"] != no["id"])
    _, tests = _inputs(design, ports, inputs)
    signal, value = tests[_temp(test)]
    return {"branch": _position(branch), "if_true": {signal: value}}, yes["id"], no["id"]


def _clock_after(design: dict, ports: dict[int, str], clock: str, owner: int, blocks: list,
                 begin: int, visited: set[int], high: int) -> tuple[list[int], dict]:
    write = blocks[high]["instrs"][0]
    _require(write["op"] == "store" and ports[_slot(write["operands"][0])] == clock
             and _number(design, write["operands"][1]) == 1)
    pulse = _pulse(design, design["processes"][owner], blocks, blocks[begin], visited, high)
    return _position(write), pulse


def _selectors(blocks: list, calls: dict, visited: set[int]) -> list[int]:
    return [i for i, block in enumerate(blocks) if i not in visited and block["instrs"]
            and block["instrs"][-1]["op"] == "br.if"
            and any(a[""] == "block" and a["id"] in calls for a in block["instrs"][-1]["operands"])]


def _per_bin_sites(calls: list[dict], crosses: dict[str, tuple[str, ...]]) -> tuple[dict, dict]:
    """Find the fixed set of sites contributing to each bin on a matching edge.

    A contradictory guard can never contribute. Two possible sites with
    different conditions could produce a variable increment. Cross members
    must be sampled together at the very same call.
    """
    conditions = {}
    sites = {}
    # One target belongs to exactly one constructor. Keep the indices in
    # process order, including calls to other handles between these sites.
    candidates: dict[str, list[int]] = {}
    for i, call in enumerate(calls):
        for key in call["conditions"]:
            candidates.setdefault(key, []).append(i)
    for key, indices in candidates.items():
        matching = []
        for i in indices:
            call = calls[i]
            terms, guard = call["conditions"][key], call.get("if_true", {})
            if call.get("phase") == "else":
                # X and Z take the else arm as well. Only the sampled
                # predicate itself may establish a known selector value.
                _require(guard.keys() <= terms.keys(),
                         f"{key} の条件から call_{i} の else 分岐の選択を確定できません")
                if guard.items() <= terms.items():
                    continue
                predicate = terms
            else:
                if any(name in terms and terms[name] != value for name, value in guard.items()):
                    continue
                predicate = terms | guard
            if key in conditions:
                _require(conditions[key] == predicate,
                         f"{key} の成立条件が call_{matching[0]} と call_{i} で異なり、増分を確定できません")
            conditions[key] = predicate
            matching.append(i)
        _require(bool(matching), f"{key} の条件と両立する採取箇所を確認できません")
        sites[key] = matching
    for key, members in crosses.items():
        common = set.intersection(*(set(sites[m]) for m in members))
        _require(bool(common), f"{key} の全項目を同時に採取できる箇所を確認できません")
        sites[key] = sorted(common)
    return sites, conditions


def _matching_sites(calls: list[dict]) -> tuple[list[int], dict]:
    """The default model uses the same sites for all bins and crosses."""
    sites, conditions = _per_bin_sites(calls, {})
    common, = {tuple(indices) for indices in sites.values()}
    return list(common), conditions


def _collect_calls(design: dict, ports: dict[int, str], groups: dict, selected: dict,
                   separate: bool) -> tuple[list, dict, set[int], bool]:
    """Bind a site to its constructor before comparing predicates within each handle."""
    paths, visited = {}, set()
    same_predicates = True
    for instance, items in groups.items():
        blocks, sites = _sites(design, instance, multiple=separate)
        if len(groups) > 1 and not separate:
            _require(len(sites) == 1)
        first_terms = None
        for entry, sample in sites.items():
            predicates, region, end = _call(design, ports, blocks, entry, sample, items)
            if first_terms is None:
                first_terms = predicates
            elif predicates != first_terms:
                same_predicates = False
            _require(not visited.intersection(region) and end not in region)
            visited.update(region)
            conditions = {key: predicates[pair] for key, pair in selected[instance].items()}
            call = {"sample": _position(sample), "conditions": conditions}
            if len(groups) > 1:
                call["instance"] = list(instance)
            paths[entry] = end, call
    return blocks, paths, visited, same_predicates


def _read(design: dict, ports: dict[int, str], clock: str, groups: dict, selected: dict, *,
          per_bin_crosses: dict | None = None) -> dict:
    separate = per_bin_crosses is not None
    owner, = {instance[1] for instance in groups}
    blocks, paths, visited, same_predicates = _collect_calls(design, ports, groups, selected, separate)
    branches = _selectors(blocks, paths, visited)
    if len(groups) > 1 and not separate:
        return _group_calls(design, ports, clock, owner, blocks, paths, visited, branches)
    if separate:
        _require(len(paths) > len(groups), "--per-bin-hits は同じインスタンスに複数の採取箇所があるときに使います")
        _require(same_predicates, "同じインスタンスの採取箇所で bin の条件が異なります。未選択の bin も照合します")
    instance = next(iter(groups))

    # A second call on the same handle is different from a choice between
    # two sites. Both the active and inactive paths must join directly at
    # the next load. Require identical predicates even for unselected bins.
    if not separate and len(paths) == 2 and any(end in paths for end, _ in paths.values()):
        begin, = paths.keys() - {end for end, _ in paths.values()}
        second, first_call = paths[begin]
        high, second_call = paths[second]
        _require(high not in visited)
        position, pulse = _clock_after(design, ports, clock, owner, blocks, begin, visited, high)
        return {"status": "UNAVAILABLE", "message": "同じインスタンスへの2回の採取を別に記録しました",
                "repeated": {"instance": list(instance), "calls": [first_call, second_call],
                             "same_predicates": same_predicates,
                             "clock_write": position, "pulse": pulse}}

    if separate or len(paths) == len(branches) == 2:
        ordered, begin, high = _guarded_calls(design, ports, blocks, paths, visited, branches)
        if not separate:
            _require(all(call["phase"] == "then" for call in ordered))
        position, pulse = _clock_after(design, ports, clock, owner, blocks, begin, visited, high)
        _require(pulse["status"] == "CHECKED" and same_predicates)
        if per_bin_crosses is None:
            matching, conditions = _matching_sites(ordered)
            sites = {"matching_calls": matching}
        else:
            by_bin, conditions = _per_bin_sites(ordered, per_bin_crosses)
            sites = {"matching_calls_by_bin": by_bin}
        identity = ({"instance": list(instance)} if len(groups) == 1
                    else {"instances": [list(group) for group in groups]})
        return {"status": "UNAVAILABLE", "message": "同じインスタンスへの複数回の採取を別に記録しました",
                "repeated": {**identity, "calls": ordered, "same_predicates": True,
                             **sites, "conditions": conditions,
                             "clock_write": position, "pulse": pulse}}

    first = next(iter(paths))
    high, direct = paths[first]
    split = None
    if len(paths) == 1 and blocks[high]["instrs"][0]["op"] == "store":
        begin = first
    else:
        # A single if with two arms. Never infer the else guard by inverting
        # the condition: the else arm also takes X and Z.
        begin, = branches
        split, yes, no = _branch(design, ports, blocks[begin])
        _require(paths.keys() <= {yes, no} and begin not in visited)
        high = _jump(blocks, high)
        for arm, index in (("then", yes), ("else", no)):
            end, call = paths.get(index, (index, None))
            _require(end not in visited and _jump(blocks, end) == high)
            visited.add(end)
            split[arm] = call

    position, pulse = _clock_after(design, ports, clock, owner, blocks, begin, visited, high)
    if split is None:
        return {"status": "CHECKED", **direct, "clock_write": position, "pulse": pulse}

    # Preserve the single-site result. A path comparison is separate evidence
    # and cannot substitute for a pulse check or a replay on the actual bench.
    _require(pulse["status"] == "CHECKED")
    common = []
    if len(paths) == 2:
        left, right = split["then"]["conditions"], split["else"]["conditions"]
        common = [key for key in left if left[key] == right[key]]
    return {"status": "UNAVAILABLE", "message": "単一の採取箇所ではないため分岐ごとの採取を別に記録しました",
            "paths": {**split, "clock_write": position, "pulse": pulse, "common": common}}


def _chain(calls: dict, start: int) -> tuple[list, int]:
    """Consume each site at most once, following its active/inactive join."""
    ordered = []
    while start in calls:
        start, call = calls.pop(start)
        ordered.append(call)
    return ordered, start


def _branch_arms(design: dict, ports: dict[int, str], blocks: list, calls: dict, visited: set[int],
                 branch: int) -> tuple[dict, dict, int]:
    """Both arms must rejoin directly, without an intervening write or wait."""
    _require(branch not in visited)
    paths, yes, no = _branch(design, ports, blocks[branch])
    visited.add(branch)
    chains = {}
    joins = set()
    for arm, start in (("then", yes), ("else", no)):
        chains[arm], end = _chain(calls, start)
        _require(end not in visited)
        joins.add(_jump(blocks, end))
        visited.add(end)
    join, = joins
    return paths, chains, join


def _group_paths(design: dict, ports: dict[int, str], blocks: list, calls: dict, visited: set[int],
                 branch: int) -> tuple[dict, int, int]:
    """One branch with back-to-back calls before, inside or after it."""
    paths, chains, join = _branch_arms(design, ports, blocks, calls, visited, branch)
    chains["after"], high = _chain(calls, join)
    begin = branch
    chains["before"] = []
    if calls:
        begin, = calls.keys() - {end for end, _ in calls.values()}
        chains["before"], end = _chain(calls, begin)
        _require(end == branch and not calls)
    _require(high not in visited)

    # All handles are distinct. Preserve each physical site once for
    # counters, and expose the predicates executed along each whole path.
    paths["calls"] = [dict(call, phase=phase) for phase in ("before", "then", "else", "after")
                      for call in chains[phase]]
    paths["common"] = [key for call in chains["before"] + chains["after"] for key in call["conditions"]]
    for arm in ("then", "else"):
        executed = chains["before"] + chains[arm] + chains["after"]
        paths[arm] = {"conditions": {k: v for call in executed for k, v in call["conditions"].items()}}
    return paths, begin, high


def _guarded_calls(design: dict, ports: dict[int, str], blocks: list, calls: dict, visited: set[int],
                   branches: list[int]) -> tuple[list, int, int]:
    """Order independent branches by their joins and retain each physical site."""
    guarded = {}
    for branch in branches:
        test, arms, join = _branch_arms(design, ports, blocks, calls, visited, branch)
        guarded[branch] = join, [{**test, **call, "phase": arm}
                                 for arm in ("then", "else") for call in arms[arm]]
    # Collapse each branch to one step, then follow the same joins for
    # unconditional calls before, between or after independent tests.
    guarded.update({start: (end, [call]) for start, (end, call) in calls.items()})
    begin, = guarded.keys() - {join for join, _ in guarded.values()}
    ordered, high = _chain(guarded, begin)
    _require(not guarded and high not in visited)
    return [call for step in ordered for call in step], begin, high


def _group_calls(design: dict, ports: dict[int, str], clock: str, body: int, blocks: list,
                 calls: dict, visited: set[int], branches: list[int]) -> dict:
    """Order a single static call site per distinct handle in one process."""
    # The plan's order and the construction order do not determine execution order.
    if len(branches) > 1:
        ordered, begin, high = _guarded_calls(design, ports, blocks, calls, visited, branches)
    elif branches:
        branch, = branches
        paths, begin, high = _group_paths(design, ports, blocks, calls, visited, branch)
    else:
        begin, = calls.keys() - {end for end, _ in calls.values()}
        ordered, high = _chain(calls, begin)
        _require(not calls and high not in visited)
    position, pulse = _clock_after(design, ports, clock, body, blocks, begin, visited, high)
    _require(pulse["status"] == "CHECKED")
    if len(branches) > 1:
        return {"status": "UNAVAILABLE", "message": "独立した分岐ごとに採取を記録しました",
                "guarded": {"calls": ordered, "clock_write": position, "pulse": pulse}}
    if branches:
        return {"status": "UNAVAILABLE", "message": "複数のインスタンスの採取を分岐ごとに記録しました",
                "paths": {**paths, "clock_write": position, "pulse": pulse}}
    return {"status": "UNAVAILABLE", "message": "複数のインスタンスの連続した採取を呼び出し順に記録しました",
            "sequence": {"status": "CHECKED", "calls": ordered, "clock_write": position, "pulse": pulse}}


def _multiple_selectors(blocks: list) -> bool:
    """Detect separate selectors even if a write or delay prevents site validation.

    This weaker check can only veto the single-call fallback. Count selectors,
    not arms, so an if/else guarding two calls is still one selector.
    """
    active = {i for i, block in enumerate(blocks) for x in block["instrs"]
              if x["op"] == "syscall" and x["operands"][0].get("text") == "$coverage.active"}
    selectors = set()
    for i, block in enumerate(blocks):
        branch = block["instrs"][-1]
        if branch["op"] != "br.if" or i in active:
            continue
        for arm in branch["operands"]:
            if arm[""] != "block":
                continue
            target = arm["id"]
            seen = set()
            while target not in seen:
                if target in active:
                    selectors.add(i)
                    break
                seen.add(target)
                end = blocks[target]["instrs"][-1]
                if end["op"] != "wait.delay":
                    break
                target = end["operands"][1]["id"]
    return len(selectors) > 1


def _line_sites(design: dict, owner: dict, sampling: dict) -> dict:
    """Bind each call and clock store to the counter immediately preceding it.

    A line counter at sample() counts calls, including a call on an inactive
    covergroup. It cannot by itself show that a bin was sampled or hit.
    """
    paths = sampling.get("paths")
    site = paths or sampling.get("sequence") or sampling
    _require(site["pulse"]["status"] == "CHECKED")
    places = {"rise": site["clock_write"], "fall": site["pulse"]["low_write"]}
    if "calls" in site:
        places.update({f"call_{i}": call["sample"] for i, call in enumerate(site["calls"])})
    elif paths:
        places.update({arm: paths[arm]["sample"] for arm in ("then", "else") if paths[arm]})
    else:
        places["call"] = site["sample"]
    _require(len({tuple(p) for p in places.values()}) == len(places))
    found = {}
    for block in owner["blocks"]:
        code = block["instrs"]
        for hit, instruction in zip(code, code[1:]):
            if hit["op"] != "code.hit" or len(hit["operands"]) != 1:
                continue
            arg, = hit["operands"]
            point = design["codePoints"][_number(design, arg, 32)]
            if point["kind"] != "line" or point["reason"]:
                continue
            for key, position in places.items():
                if _position(point) != position:
                    continue
                op = "store" if key in ("rise", "fall") else "load"
                _require(instruction["op"] == op and _position(instruction) == position and key not in found)
                found[key] = {"source": position, "instance": point["instance"], "ordinal": point["ordinal"]}
    _require(found.keys() == places.keys())
    return found


def _condition_difference(planned: dict[str, int], actual: dict[str, int]) -> str:
    details = []
    missing = [f"{name}={actual[name]}" for name in sorted(actual.keys() - planned.keys())]
    extra = [f"{name}={planned[name]}" for name in sorted(planned.keys() - actual.keys())]
    changed = [f"{name} は計画 {planned[name]}、展開後 {actual[name]}"
               for name in sorted(planned.keys() & actual.keys()) if planned[name] != actual[name]]
    for label, terms in (("計画に不足", missing), ("計画に余分", extra), ("値の違い", changed)):
        if terms:
            details.append(f"{label}（{'、'.join(terms)}）")
    return "。".join(details)


def check(design: dict, prep: Prepared, spec: BinSearch, groups: dict, *, per_bin_hits: bool = False) -> dict:
    try:
        instance = next(iter(groups))
        widths = {i.name: i.width for i in prep.plan.inputs}
        ports = _ports(design, prep.plan.instance, widths)
        rows = {p.target.id: p.bin_row for p in prep.points if p.bin_row}
        selected = {group: {} for group in groups}
        for key, terms in spec.conditions.items():
            ref = rows[key].ref
            _require(all(name in ports.values() for name, _ in terms))
            selected[ref.instance][key] = ref.point, ref.index
        try:
            result = _read(design, ports, prep.plan.clock, groups, selected,
                           per_bin_crosses=spec.crosses if per_bin_hits else None)
        except UNSUPPORTED as error:
            if per_bin_hits:
                detail = str(error) if isinstance(error, Unreadable) else ""
                return {"status": "UNAVAILABLE",
                        "message": detail or "各採取箇所からクロック代入までの経路と採取条件を確認できません"}
            owner, = {group[1] for group in groups}
            if not _multiple_selectors(design["processes"][owner]["blocks"]):
                raise
            return {"status": "UNAVAILABLE", "message": "各分岐の採取回数かクロック代入までの順序を確認できません",
                    "guarded": {"status": "UNAVAILABLE"}}
    except UNSUPPORTED:
        return {"status": "UNAVAILABLE", "message": "直結ポートの採取条件と、単一の採取箇所の直後のクロック代入を確認できません"}
    paths = result.get("paths")
    repeated = result.get("repeated")
    guarded = result.get("guarded")
    if "sequence" in result:
        calls = result["sequence"]["calls"]
    elif repeated:
        calls = [repeated] if "conditions" in repeated else repeated["calls"]
    elif guarded:
        # Check unconditional sites even on a zero-edge baseline. The
        # remaining predicates apply only on edges taking their own branch.
        calls = [c for c in guarded["calls"] if "if_true" not in c]
    elif paths:
        calls = [{"conditions": {key: paths["then"]["conditions"][key] for key in paths["common"]}}]
    else:
        calls = [result]
    for call in calls:
        for key, condition in call["conditions"].items():
            planned = dict(spec.conditions[key])
            if condition != planned:
                difference = _condition_difference(planned, condition)
                raise InputError(prep.plan.display, f"bin_search.conditions.{key}",
                                 f"展開した採取条件と一致しません。{difference}")
    # Repeated or independently guarded sites require individual counters.
    site = repeated or guarded or result
    if "line" in prep.run.code_kinds:
        try:
            site["line_sites"] = _line_sites(design, design["processes"][instance[1]], site)
        except UNSUPPORTED:
            # The code coverage scope can omit the testbench.
            site["line_sites"] = None
    if repeated:
        verified = repeated["same_predicates"] and repeated.get("line_sites")
        repeated["status"] = "CHECKED" if verified else "UNAVAILABLE"
        if per_bin_hits and not verified:
            result["message"] = ("採取とクロック代入の各行を特定できません。テストベンチの測定範囲を確認してください"
                                 if "line" in prep.run.code_kinds else
                                 "採取回数の照合にはテストベンチの行の実測が必要です。--code-coverage=line を指定してください")
    if guarded:
        guarded["status"] = "CHECKED" if guarded.get("line_sites") else "UNAVAILABLE"
    return result
